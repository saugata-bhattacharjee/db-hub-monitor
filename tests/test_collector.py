"""Runs the collector against a fake DB API with a fake clock."""
import csv, gzip, json, sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "collector"))
import collector as c


def ts(t):
    return t.strftime("%y%m%d%H%M")


class FakeDB:
    """A tiny railway: one train every 10 minutes at each station."""
    def __init__(self, clock):
        self.clock, self.calls, self.down = clock, 0, False

    def trains(self, eva, day):
        for i in range(0, 144):
            pt = day + timedelta(minutes=10 * i)
            yield i, f"-77{i}{eva[-2:]}-{ts(day)}-3", pt

    def final(self, i, pt):
        return {"cancel": i % 20 == 7, "delay": (i % 5) * 3, "platform": i % 9 == 4, "silent": i % 25 == 3}

    def get(self, path):
        self.calls += 1
        if self.down:
            raise c.ApiError(0, "network: down")
        kind, eva, *rest = path.strip("/").split("/")
        t = self.clock[0]
        if kind == "plan":
            day = datetime.strptime(rest[0], "%y%m%d")
            rows = [r for r in self.trains(eva, day) if r[2].hour == int(rest[1])]
            if rest[1] == "03":
                raise c.ApiError(404, "nothing found")
            return ("<timetable station='X'>" + "".join(
                f'<s id="{sid}"><tl f="N" t="p" o="03" c="RE" n="{9000+i}"/>'
                f'<ar pt="{ts(pt)}" pp="4" l="901" ppth="A|B &amp; C"/>'
                f'<dp pt="{ts(pt+timedelta(minutes=2))}" pp="4" l="901" ppth="D|E"/></s>'
                for i, sid, pt in rows) + "</timetable>").encode()
        out = []
        for off in (-1, 0, 1):
            day = t.replace(hour=0, minute=0, second=0) + timedelta(days=off)
            for i, sid, pt in self.trains(eva, day):
                f = self.final(i, pt)
                act = pt + timedelta(minutes=f["delay"])
                if f["silent"] or not (act - timedelta(hours=2) < t < act + timedelta(minutes=30)):
                    continue
                # the forecast starts out too optimistic and settles 20 minutes before arrival
                d = f["delay"] if act - t < timedelta(minutes=20) else f["delay"] // 2
                ct, plat = pt + timedelta(minutes=d), ' cp="7"' if f["platform"] else ""
                st = f' cs="c" clt="{ts(t)}" cpth=""' if f["cancel"] else ""
                msg = f'<m id="r{i}" t="d" c="31" ts="{ts(t)}"/>' if f["delay"] > 5 else ""
                out.append(f'<s id="{sid}" eva="{eva}"><ar ct="{ts(ct)}"{plat}{st}>{msg}</ar>'
                           f'<dp ct="{ts(ct+timedelta(minutes=2))}"{plat}{st}>{msg}</dp></s>')
        return ("<timetable station='X'>" + "".join(out) + "</timetable>").encode()


@pytest.fixture
def world(tmp_path, monkeypatch):
    clock = [datetime(2027, 1, 12, 0, 1)]
    monkeypatch.setattr(c, "now", lambda: clock[0])
    monkeypatch.setattr(c, "RAW_XML_DIR", tmp_path / "xml")
    monkeypatch.setattr(c, "EXPORT_DIR", tmp_path / "raw")
    monkeypatch.setattr(c, "DB_PATH", tmp_path / "t.sqlite")
    return clock, FakeDB(clock), c.Store(tmp_path / "t.sqlite"), tmp_path


def run(clock, api, store, hours, step=2, outage=None):
    end = clock[0] + timedelta(hours=hours)
    while clock[0] < end:
        api.down = bool(outage and outage[0] <= clock[0] < outage[1])
        c.cycle(api, store, ["8000207", "8000105"])
        clock[0] += timedelta(minutes=step)


def test_full_day_matches_truth(world):
    clock, api, store, tmp = world
    run(clock, api, store, 29)                       # one day plus the night after it
    c.cmd_export()
    man = json.loads((tmp / "raw" / "manifest_2027-01-12.json").read_text())
    rows = list(csv.DictReader(gzip.open(tmp / "raw" / "stops_2027-01-12.csv.gz", "rt")))
    assert man["stops"]["rows"] == len(rows)
    assert len({r["stop_id"] for r in rows}) == len(rows)
    by = {r["stop_id"]: r for r in rows}
    checked = 0
    for eva in ("8000207", "8000105"):
        for i, sid, pt in api.trains(eva, datetime(2027, 1, 12)):
            f = api.final(i, pt)
            if pt.hour == 3:                         # plan call answered 404; live feed has no planned time
                continue
            r = by[sid]
            assert r["ar_pt"] == c.iso(pt) and r["line"] == "901" and r["prev_stop"] == "B & C"
            if f["silent"]:
                assert not r["ar_ct"] and not r["last_live"]
            else:
                assert r["ar_ct"] == c.iso(pt + timedelta(minutes=f["delay"]))
                assert (r["ar_cs"] == "c") == f["cancel"]
                assert r["ar_cp"] == ("7" if f["platform"] else "")
                assert (r["ar_codes"] == "31") == (f["delay"] > 5)
                gap = datetime.fromisoformat(r["last_live"]) - datetime.fromisoformat(r["ar_ct"])
                assert gap >= timedelta(minutes=0)   # still watched when the train arrived
            checked += 1
    assert checked > 250


def test_forecast_history_is_kept(world):
    clock, api, store, _ = world
    run(clock, api, store, 6)
    n = store.db.execute("SELECT max(k) FROM (SELECT count(*) k FROM forecast GROUP BY stop_id)").fetchone()[0]
    assert n == 2                                    # optimistic first forecast, then the final one


def test_outage_is_recorded_and_timetable_heals(world):
    clock, api, store, _ = world
    gap = (datetime(2027, 1, 12, 2), datetime(2027, 1, 12, 5))
    run(clock, api, store, 9, outage=gap)
    ok, failed = store.db.execute("SELECT sum(ok),sum(failed) FROM poll").fetchone()
    assert failed == 2 * 90 and ok > 0
    assert store.db.execute("SELECT count(*) FROM stop WHERE in_plan=1 AND ar_pt LIKE '2027-01-12 08%'").fetchone()[0] == 12


def test_withdrawn_cancellation(world):
    _, _, store, _ = world
    t = datetime(2027, 1, 12, 8)
    x = lambda extra: c.parse(f'<timetable><s id="-1-2701120700-2"><ar pt="2701120830" ct="2701120835"{extra}/></s></timetable>'.encode(), "1")
    store.save_changes(x(' cs="c"'), t)
    assert store.db.execute("SELECT ar_cs FROM stop").fetchone()[0] == "c"
    store.save_changes(x(""), t + timedelta(minutes=2))
    assert store.db.execute("SELECT ar_cs, ar_ct FROM stop").fetchone() == (None, "2027-01-12 08:35:00")
