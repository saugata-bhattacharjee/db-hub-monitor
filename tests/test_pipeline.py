"""Recomputes the app's numbers from the raw files in plain Python and tries to break the build."""
import csv, gzip, json, shutil, sys
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from core import ask, db, kpis as K
from pipeline import build as B

RAW = ROOT / "data" / "demo" / "raw"
DAYS = ["2026-11-24", "2026-11-25", "2026-11-26", "2026-11-27"]        # includes the simulated outage


def copy_raw(to, days=DAYS):
    to.mkdir(parents=True)
    for d in days:
        for f in RAW.glob(f"*_{d}*"):
            shutil.copy(f, to)
    return to


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    t = tmp_path_factory.mktemp("w")
    assert B.build("demo", raw=copy_raw(t / "raw"), out=t / "pub" / "demo")
    old, db.PUBLISHED = db.PUBLISHED, t / "pub"
    con, meta = db.load("demo")
    db.PUBLISHED = old
    return con, meta, db.Filters(date(2026, 11, 24), date(2026, 11, 27))


def raw_rows():
    hub = {r["eva"]: r["hub_id"] for r in csv.DictReader(open(ROOT / "stations.csv", encoding="utf-8"))}
    p = lambda v: datetime.fromisoformat(v) if v else None
    for d in DAYS:
        for r in csv.DictReader(gzip.open(RAW / f"stops_{d}.csv.gz", "rt", encoding="utf-8")):
            o = dict(id=r["stop_id"], trip=r["trip_key"], seq=int(r["seq"]), hub=hub[r["eva"]], day=d)
            live = p(r["last_live"])
            for t, n in (("ar", "in"), ("dp", "out")):
                plan, ct = p(r[t + "_pt"]), p(r[t + "_ct"])
                o["plan_" + n] = plan
                o[n] = None
                if not plan:
                    o["st_" + n] = "none"
                elif r[t + "_cs"] == "c":
                    o["st_" + n] = "cancelled"
                elif ct and live and live >= ct - timedelta(minutes=10):
                    o["st_" + n], o[n] = "ran", int((ct - plan).total_seconds() // 60)
                else:
                    o["st_" + n] = "unknown"
            yield o


def test_station_figures_match_a_plain_recount(built):
    con, _, f = built
    c = defaultdict(lambda: defaultdict(int))
    for r in raw_rows():
        h = c[r["hub"]]
        h[r["st_in"]] += 1
        if r["in"] is not None:
            h["ok"] += r["in"] < 6
            h["late"] += max(r["in"], 0)
            if r["out"] is not None:
                h["thru"] += 1
                h["added"] += max(r["out"], 0) - max(r["in"], 0)
    d = K.by(con, f, "hub").set_index("hub_id")
    assert set(d.index) == set(c)
    for h, x in c.items():
        r = d.loc[h]
        assert (r.ran, r.cancelled, r.unknown, r.on_time) == (x["ran"], x["cancelled"], x["unknown"], x["ok"])
        assert r.real == pytest.approx(x["ok"] / (x["ran"] + x["cancelled"]))
        assert r.official == pytest.approx(x["ok"] / x["ran"])
        assert r.avg_late == pytest.approx(x["late"] / x["ran"])
        assert r.added == pytest.approx(x["added"] / x["thru"])


def test_stretches_match_a_plain_recount(built):
    con, _, f = built
    trips = defaultdict(list)
    for r in raw_rows():
        trips[r["trip"]].append(r)
    s = defaultdict(list)
    for rows in trips.values():
        rows.sort(key=lambda r: r["seq"])
        for a, b in zip(rows, rows[1:]):
            if a["out"] is not None and b["in"] is not None:
                s[a["hub"], b["hub"]].append(max(b["in"], 0) - max(a["out"], 0))
    d = K.segments(con, f, min_n=1)
    assert len(d) == len(s) > 30
    for r in d.itertuples():
        v = s[r.from_hub, r.to_hub]
        assert r.trains == len(v) and r.added == pytest.approx(sum(v) / len(v))


def test_connections_match_a_plain_recount(built):
    con, _, f = built
    rows = [r for r in raw_rows() if r["hub"] == "D"]
    made = pairs = 0
    prev = dict(con.execute("SELECT stop_id, prev_stop FROM fact_stop").fetchall())
    nxt = dict(con.execute("SELECT stop_id, next_stop FROM fact_stop").fetchall())
    for a in rows:
        if a["st_in"] not in ("ran", "cancelled"):
            continue
        for b in rows:
            if b["trip"] == a["trip"] or b["st_out"] not in ("ran", "cancelled") or (nxt[b["id"]] or "") == (prev[a["id"]] or "-"):
                continue
            gap = int((b["plan_out"] - a["plan_in"]).total_seconds() // 60)
            if 9 <= gap <= 11:
                pairs += 1
                made += a["in"] is not None and b["out"] is not None and gap + b["out"] - a["in"] >= 4
    r = K.connections(con, f, "D", 4).set_index("gap").loc[10]
    assert (r.made, r.pairs) == (made, pairs) and pairs > 100


def test_arrival_promise(built):
    con, _, f = built
    d = K.arrive_by(con, f, "DO", "K", 9 * 60)
    trips = defaultdict(dict)
    for r in raw_rows():
        trips[r["trip"]][r["hub"]] = r
    for o in d.itertuples():
        hits = [t for t in trips.values() if "DO" in t and "K" in t and t["DO"]["seq"] < t["K"]["seq"]
                and f"{t['DO']['plan_out']:%H:%M}" == o.leaves and f"{t['K']['plan_in']:%H:%M}" == o.due
                and t["K"]["st_in"] in ("ran", "cancelled")]
        ok = sum(1 for t in hits if t["K"]["in"] is not None
                 and t["K"]["plan_in"] + timedelta(minutes=t["K"]["in"]) <= t["K"]["plan_in"].replace(hour=9, minute=0))
        assert o.made_it == ok and o.days <= len(hits)


def test_buffer_never_hurts_and_zero_changes_nothing(built):
    con, _, f = built
    r = [K.buffer_effect(con, f, "D", "K", b) for b in range(0, 11)]
    assert r[0].ok_before == r[0].ok_after and r[0].minutes_saved == 0
    assert all(b.ok_after >= a.ok_after for a, b in zip(r, r[1:]))


def test_outage_becomes_unknown_not_on_time(built):
    con, _, f = built
    q = f.but(start=date(2026, 11, 26), end=date(2026, 11, 26), hours=(10, 12))
    h = K.headline(con, q)
    assert h.unknown_rate > .95 and h.on_time <= h.known


@pytest.mark.parametrize("text,kpi,dim,hub", [
    ("Which station is the least reliable?", "real", "hub", None), ("Why are trains late at Köln?", "why", None, "K"),
    ("Cancellations in Munich on Mondays", "cancelled", None, "M"), ("which hour is worst in Hamburg", "real", "hour", "HH"),
    ("Where do trains lose time between stations?", "segment", "hub", None), ("How late is Frankfurt airport?", "avg_late", None, "FFLF"),
    ("Tell me about Berlin", None, None, "B"), ("Which station adds the most delay?", "added", "hub", None)])
def test_questions_are_understood(text, kpi, dim, hub):
    q = ask.understand(text, db.Filters(date(2026, 11, 24), date(2026, 11, 27)), date(2026, 11, 27))
    assert (q.kpi, q.dim, q.hub) == (kpi, dim, hub)


def rewrite(raw, day, change, fix_manifest):
    import hashlib
    f = raw / f"stops_{day}.csv.gz"
    text = change(gzip.decompress(f.read_bytes()).decode())
    f.write_bytes(gzip.compress(text.encode()))
    if fix_manifest:
        m = raw / f"manifest_{day}.json"
        j = json.loads(m.read_text())
        j["stops"] = {"rows": text.count("\n") - 1, "sha256": hashlib.sha256(text.encode()).hexdigest()}
        m.write_text(json.dumps(j))


def test_bad_files_are_not_published(tmp_path):
    raw, out = copy_raw(tmp_path / "raw"), tmp_path / "pub"
    assert B.build("demo", raw=raw, out=out)
    good = (out / "meta.json").read_text()
    rewrite(raw, DAYS[1], lambda t: "\n".join(t.split("\n")[:-50]) + "\n", False)      # 49 rows lost
    assert not B.build("demo", raw=raw, out=out)
    assert (out / "meta.json").read_text() == good and (out / "BLOCKED.json").exists()


def test_duplicates_and_unknown_stations(tmp_path):
    raw = copy_raw(tmp_path / "raw")
    rewrite(raw, DAYS[0], lambda t: t + "\n".join(t.split("\n")[1:21]) + "\n", True)
    assert B.build("demo", raw=raw, out=tmp_path / "a")
    assert "20 duplicates" in (tmp_path / "a" / "meta.json").read_text()
    rewrite(raw, DAYS[0], lambda t: t.replace(",8000207,", ",9999999,"), True)
    assert not B.build("demo", raw=raw, out=tmp_path / "b")


def test_rebuild_rewrites_only_new_days(tmp_path):
    raw, out = copy_raw(tmp_path / "raw", DAYS[:3]), tmp_path / "pub"
    B.build("demo", raw=raw, out=out)
    before = {f: f.stat().st_mtime_ns for f in (out / "fact_stop").iterdir()}
    for f in RAW.glob(f"*_{DAYS[3]}*"):
        shutil.copy(f, raw)
    B.build("demo", raw=raw, out=out)
    assert len(list((out / "fact_stop").iterdir())) == 4
    assert all(f.stat().st_mtime_ns == t for f, t in before.items())


def test_hours_without_any_check_count_as_a_gap(tmp_path):
    raw = copy_raw(tmp_path / "raw", DAYS[:1])
    f = raw / f"polls_{DAYS[0]}.csv.gz"
    lines = gzip.decompress(f.read_bytes()).decode().split("\n")
    f.write_bytes(gzip.compress("\n".join(x for x in lines if not any(f" {h:02d}," in x for h in range(12, 24))).encode()))
    assert B.build("demo", raw=raw, out=tmp_path / "a")
    c = [c for c in json.loads((tmp_path / "a" / "meta.json").read_text())["checks"] if c["name"] == "The latest day is complete"][0]
    assert not c["ok"] and c["detail"].startswith("50%")


def test_a_changed_calculation_rebuilds_every_day(tmp_path, monkeypatch):
    raw, out = copy_raw(tmp_path / "raw", DAYS[:2]), tmp_path / "pub"
    B.build("demo", raw=raw, out=out)
    before = {f: f.stat().st_mtime_ns for f in (out / "fact_stop").iterdir()}
    monkeypatch.setattr(B, "SCHEMA_VERSION", "something else")
    B.build("demo", raw=raw, out=out)
    assert all(f.stat().st_mtime_ns != t for f, t in before.items())


@pytest.mark.parametrize("kpi", list(K.KPIS))
def test_the_sql_we_show_gives_the_number_we_show(built, kpi):
    con, _, f = built
    q = f.but(hub="K", group="Regional", days="Weekdays", hours=(6, 9))
    assert con.execute(K.sql_text(kpi, q)).fetchone()[0] == pytest.approx(K.headline(con, q)[K.VALUE[kpi]])
