#!/usr/bin/env python3
"""
Hub monitor collector
=====================
Polls the official Deutsche Bahn Timetables API for the stations in stations.csv and
keeps everything in one SQLite file. Uses only the Python standard library, so there is
nothing to install on the server.

    python3 collector.py verify     check the API key and the station numbers
    python3 collector.py run        collect forever (this is what the server runs)
    python3 collector.py status     is it healthy? how much do I have?
    python3 collector.py export     write finished days to data/live/raw as .csv.gz

Settings come from environment variables (or a file named .env next to this script):
    DB_CLIENT_ID, DB_API_KEY    from developers.deutschebahn.com  (required)
    HUB_DB                      SQLite file         (default: ../data/collector.sqlite)
    HUB_EXPORT_DIR              export folder       (default: ../data/live/raw)
    HEALTHCHECK_URL             optional ping URL, for example from healthchecks.io

How it works
    /plan  is the timetable: one call per station and hour, available ~12 h ahead.
    /fchg  is every known change at a station (delay, platform, cancellation).
           An entry disappears within an hour after the train has left, so the last
           value seen around that time is the best available "actual" time.
"""
import csv
import gzip
import hashlib
import json
import os
import signal
import sqlite3
import sys
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
BERLIN = ZoneInfo("Europe/Berlin")


def load_env_file():
    f = HERE / ".env"
    if f.exists():
        for line in f.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip("'\""))


load_env_file()
API_BASE = os.environ.get(
    "HUB_API_BASE", "https://apis.deutschebahn.com/db-api-marketplace/apis/timetables/v1")
DB_PATH = Path(os.environ.get("HUB_DB", ROOT / "data" / "collector.sqlite"))
EXPORT_DIR = Path(os.environ.get("HUB_EXPORT_DIR", ROOT / "data" / "live" / "raw"))
RAW_XML_DIR = DB_PATH.parent / "raw_xml"
POLL_SECONDS = int(os.environ.get("HUB_POLL_SECONDS", "120"))
MIN_GAP = float(os.environ.get("HUB_MIN_GAP", "1.2"))      # 1.2 s = at most 50 calls/min (limit is 60)
PLAN_CALLS_PER_CYCLE = int(os.environ.get("HUB_PLAN_CALLS", "30"))
PLAN_BACK, PLAN_AHEAD = 4, 11                              # hours around now that /plan can serve
KEEP_XML_DAYS = int(os.environ.get("HUB_KEEP_XML_DAYS", "60"))

STOP_COLS = [
    "stop_id", "eva", "trip_key", "seq", "category", "line", "train_no", "operator", "trip_type",
    "type_flag", "ar_pt", "ar_ct", "ar_pp", "ar_cp", "ar_cs", "ar_hi", "ar_codes",
    "dp_pt", "dp_ct", "dp_pp", "dp_cp", "dp_cs", "dp_hi", "dp_codes",
    "origin", "destination", "prev_stop", "next_stop", "notice_cats",
    "in_plan", "first_seen", "last_live"]

SCHEMA = """
CREATE TABLE IF NOT EXISTS stop (
  stop_id TEXT PRIMARY KEY, eva TEXT, trip_key TEXT, seq INTEGER,
  category TEXT, line TEXT, train_no TEXT, operator TEXT, trip_type TEXT, type_flag TEXT,
  ar_pt TEXT, ar_ct TEXT, ar_pp TEXT, ar_cp TEXT, ar_cs TEXT, ar_hi INTEGER, ar_codes TEXT,
  dp_pt TEXT, dp_ct TEXT, dp_pp TEXT, dp_cp TEXT, dp_cs TEXT, dp_hi INTEGER, dp_codes TEXT,
  origin TEXT, destination TEXT, prev_stop TEXT, next_stop TEXT, notice_cats TEXT,
  in_plan INTEGER DEFAULT 0, first_seen TEXT, last_live TEXT, service_day TEXT);
CREATE INDEX IF NOT EXISTS stop_day ON stop(service_day);
CREATE TABLE IF NOT EXISTS forecast (
  stop_id TEXT, seen_at TEXT, ar_ct TEXT, dp_ct TEXT, ar_cs TEXT, dp_cs TEXT);
CREATE INDEX IF NOT EXISTS forecast_stop ON forecast(stop_id);
CREATE TABLE IF NOT EXISTS poll (
  eva TEXT, hour TEXT, ok INTEGER DEFAULT 0, failed INTEGER DEFAULT 0, last_ok TEXT,
  PRIMARY KEY (eva, hour));
CREATE TABLE IF NOT EXISTS plan_hour (
  eva TEXT, hour TEXT, status TEXT, tries INTEGER DEFAULT 0, trains INTEGER,
  PRIMARY KEY (eva, hour));
"""


def now():
    """Current German local time without a zone, the way the API writes its times."""
    return datetime.now(BERLIN).replace(tzinfo=None, microsecond=0)


def iso(t):
    return t.strftime("%Y-%m-%d %H:%M:%S") if t else None


def api_time(v):
    """'2612281405' -> '2026-12-28 14:05:00'. Anything unreadable becomes None."""
    if not v:
        return None
    try:
        return iso(datetime.strptime(v[:10], "%y%m%d%H%M"))
    except ValueError:
        return None


def log(msg):
    print(f"{iso(now())}  {msg}", flush=True)


# ---------------------------------------------------------------- API access

class ApiError(Exception):
    def __init__(self, status, text):
        super().__init__(text)
        self.status = status


class Api:
    def __init__(self):
        self.client, self.key = os.environ.get("DB_CLIENT_ID"), os.environ.get("DB_API_KEY")
        if not (self.client and self.key):
            sys.exit("DB_CLIENT_ID and DB_API_KEY are not set. Put them in collector/.env "
                     "(see .env.example).")
        self.last = 0.0

    def get(self, path):
        for attempt in range(3):
            wait = self.last + MIN_GAP - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            self.last = time.monotonic()
            req = urllib.request.Request(API_BASE + path, headers={
                "DB-Client-Id": self.client, "DB-Api-Key": self.key,
                "Accept": "application/xml", "User-Agent": "hub-monitor (student project)"})
            try:
                with urllib.request.urlopen(req, timeout=30) as r:
                    return r.read()
            except urllib.error.HTTPError as e:
                if e.code in (401, 403):
                    raise ApiError(e.code, "key rejected. Is the app subscribed to 'Timetables'?")
                if e.code == 404:
                    raise ApiError(404, "nothing found")
                if e.code == 429:
                    time.sleep(20 * (attempt + 1))
                err = ApiError(e.code, f"HTTP {e.code}")
            except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
                err = ApiError(0, f"network: {e}")
            time.sleep(2 * (attempt + 1))
        raise err


def read_stations():
    with open(ROOT / "stations.csv", encoding="utf-8") as f:
        return list(csv.DictReader(f))


# ---------------------------------------------------------------- parsing

def _codes(node):
    """Delay-reason codes in time order, without repeats and without withdrawn messages."""
    ms = [m for m in node.findall("m")
          if m.get("t") == "d" and m.get("c") not in (None, "", "0") and m.get("del") != "1"]
    ms.sort(key=lambda m: m.get("ts") or "")
    return ",".join(dict.fromkeys(m.get("c") for m in ms)) or None


def parse(xml_bytes, eva):
    """One dictionary per <s> element. Works for both /plan and /fchg."""
    out = []
    for s in ET.fromstring(xml_bytes).findall("s"):
        sid = s.get("id")
        if not sid:
            continue
        trip, _, seq = sid.rpartition("-")
        row = {"stop_id": sid, "eva": eva, "trip_key": trip,
               "seq": int(seq) if seq.isdigit() else None}
        tl = s.find("tl")
        if tl is not None:
            row.update(category=tl.get("c"), train_no=tl.get("n"), operator=tl.get("o"),
                       trip_type=tl.get("t"), type_flag=tl.get("f"))
        for tag in ("ar", "dp"):
            e = s.find(tag)
            if e is None:
                continue
            row[f"{tag}_pt"], row[f"{tag}_ct"] = api_time(e.get("pt")), api_time(e.get("ct"))
            row[f"{tag}_pp"], row[f"{tag}_cp"] = e.get("pp"), e.get("cp")
            row[f"{tag}_cs"] = e.get("cs")
            row[f"{tag}_hi"] = 1 if e.get("hi") == "1" else None
            row[f"{tag}_codes"] = _codes(e)
            if e.get("l"):
                row["line"] = e.get("l")
            path = [p for p in (e.get("ppth") or "").split("|") if p]
            if path and tag == "ar":
                row["origin"], row["prev_stop"] = path[0], path[-1]
            elif path:
                row["destination"], row["next_stop"] = path[-1], path[0]
        cats = [m.get("cat") for m in s.iter("m") if m.get("cat") and m.get("del") != "1"]
        row["notice_cats"] = "|".join(dict.fromkeys(cats)) or None
        out.append(row)
    return out


# ---------------------------------------------------------------- storage

class Store:
    def __init__(self, path=None):
        path = path or DB_PATH
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, timeout=30)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=NORMAL")
        self.db.executescript(SCHEMA)
        self.cache = {}          # stop_id -> (signature, last time we wrote last_live)

    def save_plan(self, rows, seen):
        with self.db:
            for r in rows:
                self._upsert(r, seen, plan=True)

    def save_changes(self, rows, seen):
        """Write a stop only if something changed, or if the train is due right now."""
        written = 0
        with self.db:
            for r in rows:
                sig = tuple(r.get(k) for k in ("ar_ct", "dp_ct", "ar_cs", "dp_cs", "ar_cp", "dp_cp",
                                               "ar_codes", "dp_codes", "notice_cats"))
                old = self.cache.get(r["stop_id"])
                due = r.get("dp_ct") or r.get("ar_ct")
                near = due and abs(datetime.fromisoformat(due) - seen) < timedelta(minutes=75)
                if old and old[0] == sig and not (near and seen - old[1] >= timedelta(minutes=4)):
                    continue
                if not old or old[0][:4] != sig[:4]:
                    self._log_forecast(r, seen)
                self._upsert(r, seen, plan=False)
                self.cache[r["stop_id"]] = (sig, seen)
                written += 1
        if len(self.cache) > 60000:
            limit = seen - timedelta(hours=20)
            self.cache = {k: v for k, v in self.cache.items() if v[1] > limit}
        return written

    def _log_forecast(self, r, seen):
        vals = tuple(r.get(k) for k in ("ar_ct", "dp_ct", "ar_cs", "dp_cs"))
        if not any(vals):
            return
        last = self.db.execute("SELECT ar_ct,dp_ct,ar_cs,dp_cs FROM forecast WHERE stop_id=? "
                               "ORDER BY rowid DESC LIMIT 1", (r["stop_id"],)).fetchone()
        if last != vals:
            self.db.execute("INSERT INTO forecast VALUES (?,?,?,?,?,?)",
                            (r["stop_id"], iso(seen)) + vals)

    def _upsert(self, r, seen, plan):
        r = dict(r, first_seen=iso(seen), in_plan=int(plan), last_live=None if plan else iso(seen))
        cols = [c for c in STOP_COLS if r.get(c) is not None]
        # A cancellation or platform change can be withdrawn: the live feed then stops sending
        # cs / cp, so those two follow the latest message instead of keeping an old value.
        updates = []
        for c in cols:
            if c in ("stop_id", "first_seen"):
                continue
            if c == "in_plan":
                updates.append("in_plan=max(in_plan, excluded.in_plan)")
            elif not plan and c in ("ar_pt", "dp_pt", "ar_pp", "dp_pp", "origin", "destination"):
                updates.append(f"{c}=coalesce({c}, excluded.{c})")
            else:
                updates.append(f"{c}=excluded.{c}")
        if not plan:
            for tag in ("ar", "dp"):
                if f"{tag}_ct" in r:
                    updates += [f"{tag}_{x}=NULL" for x in ("cs", "cp") if f"{tag}_{x}" not in cols]
        sql = (f"INSERT INTO stop ({','.join(cols)}) VALUES ({','.join('?' * len(cols))}) "
               f"ON CONFLICT(stop_id) DO UPDATE SET {', '.join(updates)}")
        self.db.execute(sql, [r[c] for c in cols])
        self.db.execute("UPDATE stop SET service_day=substr(coalesce(ar_pt,dp_pt),1,10) "
                        "WHERE stop_id=? AND service_day IS NULL", (r["stop_id"],))

    def note_poll(self, eva, t, ok):
        with self.db:
            self.db.execute(
                "INSERT INTO poll VALUES (?,?,?,?,?) ON CONFLICT(eva,hour) DO UPDATE SET "
                "ok=ok+excluded.ok, failed=failed+excluded.failed, "
                "last_ok=coalesce(excluded.last_ok,last_ok)",
                (eva, t.strftime("%Y-%m-%d %H"), int(ok), int(not ok), iso(t) if ok else None))

    def missing_plan_hours(self, evas, t):
        done = {(e, h) for e, h, s, n in self.db.execute(
            "SELECT eva,hour,status,tries FROM plan_hour WHERE hour>=?",
            ((t - timedelta(hours=PLAN_BACK + 1)).strftime("%Y-%m-%d %H"),))
            if s == "ok" or n >= 3}
        hours = [t + timedelta(hours=h) for h in range(-PLAN_BACK, PLAN_AHEAD + 1)]
        return [(e, h) for h in hours for e in evas if (e, h.strftime("%Y-%m-%d %H")) not in done]

    def note_plan(self, eva, hour, status, trains):
        with self.db:
            self.db.execute(
                "INSERT INTO plan_hour VALUES (?,?,?,1,?) ON CONFLICT(eva,hour) DO UPDATE SET "
                "status=excluded.status, tries=tries+1, trains=excluded.trains",
                (eva, hour.strftime("%Y-%m-%d %H"), status, trains))


def keep_raw(eva, t, data):
    """One compressed copy per station and hour, as insurance if the parser ever needs a fix."""
    folder = RAW_XML_DIR / t.strftime("%Y-%m-%d")
    f = folder / f"{eva}_{t.strftime('%H')}.xml.gz"
    if not f.exists():
        folder.mkdir(parents=True, exist_ok=True)
        f.write_bytes(gzip.compress(data, 6))
        old = (t - timedelta(days=KEEP_XML_DAYS)).strftime("%Y-%m-%d")
        for d in RAW_XML_DIR.iterdir():
            if d.is_dir() and d.name < old:
                for x in d.iterdir():
                    x.unlink()
                d.rmdir()


# ---------------------------------------------------------------- commands

def check_stations(api, stations, loud=True):
    """Ask the API for each number's name. Returns the numbers that are confirmed wrong."""
    wrong = set()
    for s in stations:
        try:
            nodes = ET.fromstring(api.get(f"/station/{s['eva']}")).findall("station")
            name = nodes[0].get("name", "") if nodes else ""
        except ApiError as e:
            if e.status in (401, 403):
                sys.exit(f"DB API: {e}")
            name = None
        if name is None:
            verdict = "no answer (will be polled anyway)"
        elif s["expect_name"].lower() in name.lower():
            verdict = "ok"
        else:
            verdict = f"WRONG STATION, expected {s['expect_name']}"
            wrong.add(s["eva"])
        if loud or verdict != "ok":
            log(f"  {s['eva']}  {name or '?':32} {verdict}")
    return wrong


def cycle(api, store, evas):
    """One round: live changes for every station, then any missing timetable hours."""
    ok = 0
    for eva in evas:
        t = now()
        try:
            data = api.get(f"/fchg/{eva}")
            store.save_changes(parse(data, eva), t)
            keep_raw(eva, t, data)
            store.note_poll(eva, t, True)
            ok += 1
        except (ApiError, ET.ParseError) as e:
            store.note_poll(eva, t, False)
            log(f"fchg {eva}: {e}")
            if getattr(e, "status", None) in (401, 403):
                time.sleep(300)
                return ok
    for eva, h in store.missing_plan_hours(evas, now())[:PLAN_CALLS_PER_CYCLE]:
        try:
            rows = parse(api.get(f"/plan/{eva}/{h.strftime('%y%m%d')}/{h.strftime('%H')}"), eva)
            store.save_plan(rows, now())
            store.note_plan(eva, h, "ok", len(rows))
        except ApiError as e:
            store.note_plan(eva, h, "empty" if e.status == 404 else "failed", 0)
        except ET.ParseError as e:
            store.note_plan(eva, h, "failed", 0)
            log(f"plan {eva} {h:%H}: {e}")
    return ok


def cmd_run():
    api, stations = Api(), read_stations()
    log(f"collector starting, {len(stations)} station numbers, one round every {POLL_SECONDS} s")
    wrong = check_stations(api, stations, loud=False)
    evas = [s["eva"] for s in stations if s["eva"] not in wrong]
    store, stop = Store(), []
    signal.signal(signal.SIGTERM, lambda *_: stop.append(1))
    signal.signal(signal.SIGINT, lambda *_: stop.append(1))
    n = 0
    while not stop:
        start = time.monotonic()
        try:
            ok = cycle(api, store, evas)
            if n % 15 == 0:
                log(f"round {n}: {ok}/{len(evas)} stations answered")
            ping = os.environ.get("HEALTHCHECK_URL")
            if ping and ok >= 0.8 * len(evas):
                try:
                    urllib.request.urlopen(ping, timeout=10).close()
                except OSError:
                    pass
        except sqlite3.OperationalError as e:
            log(f"database: {e}")
        n += 1
        while not stop and time.monotonic() - start < POLL_SECONDS:
            time.sleep(0.5)
    log("stopped cleanly")


def cmd_status():
    db, t = Store().db, now()
    q = lambda sql, *a: db.execute(sql, a).fetchone()[0]
    evas = [s["eva"] for s in read_stations()]
    last = q("SELECT max(last_ok) FROM poll")
    age = (t - datetime.fromisoformat(last)).total_seconds() / 60 if last else None
    state = "NEVER RUN" if age is None else "HEALTHY" if age < 10 else "STOPPED?"
    print(f"\n  {state}   last answer from DB: {last} ({age:.0f} min ago)" if last else f"\n  {state}")
    print(f"  stops stored: {q('SELECT count(*) FROM stop'):,}   "
          f"forecast changes: {q('SELECT count(*) FROM forecast'):,}   "
          f"file size: {DB_PATH.stat().st_size / 1e6:.0f} MB")
    print("\n  day          stops   with live info   time watched")
    for d, n, live in db.execute(
            "SELECT service_day, count(*), avg(coalesce(ar_ct,dp_ct) IS NOT NULL OR coalesce(ar_cs,dp_cs,'')='c')"
            " FROM stop WHERE coalesce(dp_pt,ar_pt)<? AND service_day IS NOT NULL "
            "GROUP BY 1 ORDER BY 1 DESC LIMIT 10", (iso(t),)):
        o = db.execute("SELECT coalesce(sum(ok),0) FROM poll WHERE substr(hour,1,10)=?", (d,)).fetchone()[0]
        day = datetime.fromisoformat(d)
        hours = min(24, (t - day).total_seconds() / 3600)
        due = max(1, len(evas) * hours * 3600 / POLL_SECONDS * .9)
        print(f"  {d}  {n:6,}   {live:13.0%}   {min(1, o / due):12.0%}")
    silent = [e for e in evas if not q(
        "SELECT count(*) FROM poll WHERE eva=? AND last_ok>?", e, iso(t - timedelta(minutes=30)))]
    if silent and age is not None and age < 10:
        print(f"\n  No answer in the last 30 min from: {', '.join(silent)}")
    print()


def _write_gz(path, header, rows):
    tmp, h, n = path.with_suffix(".tmp"), hashlib.sha256(), 0
    with gzip.GzipFile(tmp, "wb", mtime=0) as gz:
        class W:
            def write(self, s):
                b = s.encode("utf-8")
                h.update(b)
                gz.write(b)
        w = csv.writer(W(), lineterminator="\n")
        w.writerow(header)
        for r in rows:
            w.writerow(["" if v is None else v for v in r])
            n += 1
    tmp.replace(path)
    return {"rows": n, "sha256": h.hexdigest()}


def cmd_export(force=False):
    """A day is finished at 04:00 the next morning, when trains delayed past midnight are in."""
    db, t = Store().db, now()
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    last = (t - timedelta(days=1 if t.hour >= 4 else 2)).strftime("%Y-%m-%d")
    days = [d for (d,) in db.execute("SELECT DISTINCT service_day FROM stop WHERE service_day<=? "
                                     "AND service_day>=? ORDER BY 1",
                                     (last, (db.execute("SELECT min(substr(hour,1,10)) FROM poll")
                                             .fetchone()[0] or "9999")))]
    done = 0
    for d in days:
        man = EXPORT_DIR / f"manifest_{d}.json"
        if man.exists() and not force:
            continue
        info = {"day": d, "exported_at": iso(t), "source": "DB Timetables API"}
        info["stops"] = _write_gz(EXPORT_DIR / f"stops_{d}.csv.gz", STOP_COLS, db.execute(
            f"SELECT {','.join(STOP_COLS)} FROM stop WHERE service_day=? ORDER BY stop_id", (d,)))
        info["forecasts"] = _write_gz(
            EXPORT_DIR / f"forecasts_{d}.csv.gz",
            ["stop_id", "seen_at", "ar_ct", "dp_ct", "ar_cs", "dp_cs"], db.execute(
                "SELECT f.* FROM forecast f JOIN stop s USING (stop_id) WHERE s.service_day=? "
                "ORDER BY f.stop_id, f.seen_at", (d,)))
        info["polls"] = _write_gz(
            EXPORT_DIR / f"polls_{d}.csv.gz", ["eva", "hour", "ok", "failed", "last_ok"],
            db.execute("SELECT * FROM poll WHERE substr(hour,1,10)=? ORDER BY 1,2", (d,)))
        info["poll_seconds"] = POLL_SECONDS
        man.write_text(json.dumps(info, indent=1), encoding="utf-8")
        log(f"exported {d}: {info['stops']['rows']:,} stops, {info['forecasts']['rows']:,} forecasts")
        done += 1
    log(f"{done} new day(s) in {EXPORT_DIR}" if done else "nothing new to export yet")


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "help"
    if cmd == "verify":
        wrong = check_stations(Api(), read_stations())
        log("All good, the key works." if not wrong else f"{len(wrong)} number(s) need fixing in stations.csv")
        sys.exit(bool(wrong))
    elif cmd == "run":
        cmd_run()
    elif cmd == "once":
        api, store = Api(), Store()
        evas = [s["eva"] for s in read_stations()]
        log(f"{cycle(api, store, evas)}/{len(evas)} stations answered")
    elif cmd == "status":
        cmd_status()
    elif cmd == "export":
        cmd_export("--force" in sys.argv)
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
