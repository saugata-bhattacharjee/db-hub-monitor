"""
Simulated data for building and demonstrating the app before real data exists.

    python -m pipeline.demo

Writes data/demo/raw in exactly the format the collector exports. Every number here is
invented: line numbers start with 90, train numbers are 5 digits starting with 9, and the app
shows a "Simulated data" banner whenever it is used. Never present it as a finding about DB.
"""
import csv
import gzip
import hashlib
import json
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "demo" / "raw"
START, DAYS = datetime(2026, 11, 16), 28
rng = np.random.default_rng(20261116)

MAIN_EVA = {"HH": "8002549", "B": "8011160", "H": "8000152", "DO": "8000080", "E": "8000098",
            "DU": "8000086", "D": "8000085", "K": "8000207", "KD": "8003368", "SU": "8005556",
            "MT": "8000667", "FFLF": "8070003", "F": "8000105", "S": "8000096", "N": "8000284",
            "M": "8000261"}
NAME = {"HH": "Hamburg Hbf", "B": "Berlin Hbf", "H": "Hannover Hbf", "DO": "Dortmund Hbf",
        "E": "Essen Hbf", "DU": "Duisburg Hbf", "D": "Düsseldorf Hbf", "K": "Köln Hbf",
        "KD": "Köln Messe/Deutz", "SU": "Siegburg/Bonn", "MT": "Montabaur",
        "FFLF": "Frankfurt(M) Flughafen Fernbf", "F": "Frankfurt(Main)Hbf", "S": "Stuttgart Hbf",
        "N": "Nürnberg Hbf", "M": "München Hbf"}
PLATFORMS = {"HH": 14, "B": 14, "H": 12, "DO": 16, "E": 13, "DU": 12, "D": 16, "K": 11, "KD": 10,
             "SU": 6, "MT": 3, "FFLF": 4, "F": 24, "S": 16, "N": 21, "M": 32}
# extra minutes a hub tends to add in the peak: invented
HUB_FRICTION = {"HH": 1.9, "K": 2.1, "F": 1.7, "DO": .8, "D": .9, "DU": .8, "E": .7, "H": 1.1, "M": 1.0,
                "B": .8, "S": 1.5, "N": .6, "KD": .7, "SU": .2, "MT": .2, "FFLF": .5}
# category, line, [(hub, minutes from start)], headway min, first h, last h, difficulty
LONG = [
    ("ICE", None, [("HH", 0), ("H", 76), ("F", 212), ("S", 292)], 120, 5, 19, 1.3),
    ("ICE", None, [("HH", 0), ("H", 78), ("N", 262), ("M", 330)], 120, 6, 18, 1.2),
    ("ICE", None, [("B", 0), ("H", 98), ("DO", 196), ("E", 218), ("DU", 231), ("D", 246), ("K", 270)], 60, 5, 19, 1.4),
    ("ICE", None, [("DO", 0), ("E", 22), ("DU", 35), ("D", 49), ("KD", 71), ("SU", 86), ("MT", 106), ("FFLF", 126), ("F", 140), ("N", 266), ("M", 334)], 60, 5, 18, 1.5),
    ("ICE", None, [("K", 0), ("SU", 16), ("MT", 36), ("FFLF", 56), ("F", 70), ("S", 160)], 120, 6, 20, 1.2),
    ("ICE", None, [("B", 0), ("N", 178), ("M", 246)], 60, 5, 20, .9),
    ("ICE", None, [("HH", 0), ("B", 112)], 60, 5, 21, .9),
    ("IC", None, [("HH", 0), ("DO", 172), ("E", 196), ("DU", 210), ("D", 225), ("K", 250)], 120, 6, 18, 1.6),
]
REGIONAL = [
    ("RE", "901", [("DO", 0), ("E", 24), ("DU", 39), ("D", 55), ("KD", 82), ("K", 86)], 30, 5, 22, 1.2),
    ("RE", "905", [("DU", 0), ("D", 16), ("K", 44)], 30, 5, 22, 1.1),
    ("RE", "909", [("K", 0), ("KD", 4), ("SU", 24)], 30, 5, 23, 1.0),
    ("RB", "927", [("K", 0), ("KD", 4)], 60, 5, 22, .9),
    ("RE", "910", [("DO", 0), ("E", 26)], 30, 5, 22, .8),
]
LOCAL = {"HH": 6, "B": 6, "H": 6, "F": 7, "S": 5, "N": 6, "M": 7, "K": 4, "D": 3, "DO": 3, "E": 2, "DU": 2, "MT": 1}
TOWN = ["Altstadt", "Neudorf", "Seeheim", "Waldau", "Bergen", "Lindental", "Talbach"]

REASONS = [("43", 24), ("31", 17), ("48", 13), ("36", 11), ("40", 7), ("34", 6), ("99", 6), ("49", 5),
           ("7", 4), ("64", 3), ("33", 2), ("68", 2)]
R_CODES, R_P = [r[0] for r in REASONS], np.array([r[1] for r in REASONS]) / sum(r[1] for r in REASONS)

STOP_COLS = [
    "stop_id", "eva", "trip_key", "seq", "category", "line", "train_no", "operator", "trip_type",
    "type_flag", "ar_pt", "ar_ct", "ar_pp", "ar_cp", "ar_cs", "ar_hi", "ar_codes",
    "dp_pt", "dp_ct", "dp_pp", "dp_cp", "dp_cs", "dp_hi", "dp_codes",
    "origin", "destination", "prev_stop", "next_stop", "notice_cats",
    "in_plan", "first_seen", "last_live"]


def iso(t):
    return t.strftime("%Y-%m-%d %H:%M:%S") if t else None


def peak(h):
    return 1 + .9 * np.exp(-((h - 7.7) / 1.3) ** 2) + 1.1 * np.exp(-((h - 17.2) / 1.8) ** 2)


def write_gz(path, header, rows):
    h = hashlib.sha256()
    with gzip.GzipFile(path, "wb", mtime=0) as gz:
        class W:
            def write(self, s):
                b = s.encode()
                h.update(b)
                gz.write(b)
        w = csv.writer(W(), lineterminator="\n")
        w.writerow(header)
        w.writerows([["" if v is None else v for v in r] for r in rows])
    return {"rows": len(rows), "sha256": h.hexdigest()}


def trips():
    """The fixed daily timetable: the same trains run every day, some only on weekdays."""
    out, no = [], 90001
    for cat, line, stops, head, first, last, diff in LONG + REGIONAL:
        total = stops[-1][1]
        for rev in (False, True):
            path = [(h, total - m) for h, m in reversed(stops)] if rev else stops
            offset = int(rng.integers(0, head))
            for m in range(first * 60 + offset, last * 60 + 1, head):
                out.append((cat, line, no, path, m, diff, bool(rng.random() < .2), None))
                no += 1
    for hub, n in LOCAL.items():
        for k in range(n):
            cat, line = ("RE", f"9{40 + k}") if k % 2 == 0 else ("RB", f"9{40 + k}")
            offset, town = int(rng.integers(0, 60)), TOWN[k]
            for m in range(5 * 60 + offset, 23 * 60, 60):
                out.append((cat, line, no, [(hub, 0)], m, .8, bool(rng.random() < .15), town))
                no += 1
    return out


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    for f in OUT.iterdir():
        f.unlink()
    timetable = trips()
    plat = {}
    outage = (datetime(2026, 11, 26, 9), datetime(2026, 11, 26, 14))       # the collector was "down"
    for d in range(DAYS):
        day = START + timedelta(days=d)
        severity = float(np.clip(rng.lognormal(0, .28), .6, 2.2)) * (1.7 if d in (9, 18) else 1)
        stops, casts = [], []
        for cat, line, no, path, m0, diff, weekday_only, town in timetable:
            if weekday_only and day.weekday() >= 5:
                continue
            fern = cat in ("ICE", "IC")
            start = day + timedelta(minutes=m0)
            key = f"-9{no}{no % 97:02d}-{start:%y%m%d%H%M}"
            cancelled = rng.random() < (.028 if fern else .022) * severity
            cut_from = int(rng.integers(1, len(path))) if len(path) > 2 and rng.random() < .012 * severity else 99
            delay = float(rng.gamma(.45, 6.5 if fern else 3.2) * severity) if not town else float(rng.gamma(.5, 4.2) * severity)
            if rng.random() < (.022 if fern else .006) * severity:
                delay += float(rng.uniform(18, 80))                         # a real incident
            code = None
            prev_m = 0
            for i, (hub, m) in enumerate(path):
                pt = start + timedelta(minutes=m)
                h = pt.hour + pt.minute / 60
                if i:
                    run = m - prev_m
                    west = 1.5 if hub in ("DO", "E", "DU", "D", "K", "KD") else 1
                    add = rng.gamma(.6, 1.5 + run * .018) * diff * west * severity * (peak(h) ** .5)
                    delay = max(delay - (1 + run * .035) * rng.uniform(.4, 1.2), min(delay, -1.0)) + add
                prev_m = m
                arr_delay = int(round(max(delay, -2)))
                dwell_add = 0.0
                if i < len(path) - 1 or town:
                    dwell_add = rng.gamma(.7, HUB_FRICTION[hub] * 1.1) * peak(h) * severity ** .5 - .7
                dep_delay = max(delay + dwell_add, 0)
                if dep_delay > 4 and code is None or dwell_add > 5:
                    code = rng.choice(R_CODES, p=R_P)
                gone = cancelled or i >= cut_from
                eva = MAIN_EVA[hub]
                p0 = plat.setdefault((no, hub), str(int(rng.integers(1, PLATFORMS[hub] + 1))))
                moved = rng.random() < .03 + .05 * (dep_delay > 8) + .03 * (hub in ("K", "HH", "F"))
                p1 = str(int(rng.integers(1, PLATFORMS[hub] + 1))) if moved else None
                first, last = i == 0 and not town, i == len(path) - 1 and not town
                ar_pt = None if first else pt
                dp_pt = None if last else pt + timedelta(minutes=0 if first else (4 if town is None and fern else 3))
                ar_ct = ar_pt + timedelta(minutes=arr_delay) if ar_pt else None
                dp_ct = dp_pt + timedelta(minutes=int(round(dep_delay))) if dp_pt else None
                end = dp_ct or ar_ct
                silent = rng.random() < .012
                live = None if silent else end + timedelta(minutes=int(rng.integers(8, 30)))
                if live and outage[0] <= end <= outage[1]:
                    live = outage[0]
                if live and outage[0] < end - timedelta(minutes=90) and end - timedelta(minutes=90) < outage[1] and end < outage[1]:
                    silent, live = True, None
                sid = f"{key}-{i + 1}"
                cs = "c" if gone else None
                names = [NAME[x] for x, _ in path]
                origin = f"{town} Nord" if town else names[0]
                dest = f"{town} Süd" if town else names[-1]
                blank = silent
                stops.append([
                    sid, eva, key, i + 1, cat, line, str(no), "80" if fern else "R9", "p", "F" if fern else "N",
                    iso(ar_pt), None if blank else iso(ar_ct), p0 if ar_pt else None, None if blank or not ar_pt else p1,
                    None if blank or not ar_pt else cs, None, None if blank or not ar_pt else code,
                    iso(dp_pt), None if blank else iso(dp_ct), p0 if dp_pt else None, None if blank or not dp_pt else p1,
                    None if blank or not dp_pt else cs, None, None if blank or not dp_pt else code,
                    origin, dest, (names[i - 1] if i else (f"{town} Nord" if town else None)),
                    (names[i + 1] if i < len(path) - 1 else (f"{town} Süd" if town else None)),
                    "Bauarbeiten" if code == "31" else None, 1, iso(pt - timedelta(hours=11)), iso(live)])
                if not blank:
                    seen_prev = None
                    for hz in (100, 62, 31, 14, 4):            # the forecast is refined as the train approaches
                        know = {100: .25, 62: .45, 31: .65, 14: .85, 4: .97}[hz]
                        f = lambda x: int(round(max(x, 0) * min(1, know + rng.normal(0, .12))))
                        a = ar_pt + timedelta(minutes=f(arr_delay)) if ar_pt else None
                        b = dp_pt + timedelta(minutes=f(dep_delay)) if dp_pt else None
                        t = pt - timedelta(minutes=hz)
                        if (a, b) != seen_prev and not (outage[0] < t < outage[1]):
                            casts.append([sid, iso(t), iso(a), iso(b), None, None])
                            seen_prev = (a, b)
                    if not (outage[0] < end < outage[1]):
                        t_end = max(pt - timedelta(minutes=3), end - timedelta(minutes=2))
                        casts.append([sid, iso(t_end), iso(ar_ct), iso(dp_ct),
                                      cs if ar_pt else None, cs if dp_pt else None])
        ds = day.strftime("%Y-%m-%d")
        polls = []
        for eva in MAIN_EVA.values():
            for hour in range(24):
                down = outage[0] <= day + timedelta(hours=hour) < outage[1]
                bad = 30 if down else int(rng.random() < .04)
                polls.append([eva, f"{ds} {hour:02d}", 30 - bad, bad, None if down else f"{ds} {hour:02d}:58:00"])
        info = {"day": ds, "exported_at": iso(day + timedelta(days=1, hours=4, minutes=30)),
                "source": "SIMULATED, not real DB data", "poll_seconds": 120,
                "stops": write_gz(OUT / f"stops_{ds}.csv.gz", STOP_COLS, stops),
                "forecasts": write_gz(OUT / f"forecasts_{ds}.csv.gz",
                                      ["stop_id", "seen_at", "ar_ct", "dp_ct", "ar_cs", "dp_cs"], casts),
                "polls": write_gz(OUT / f"polls_{ds}.csv.gz", ["eva", "hour", "ok", "failed", "last_ok"], polls)}
        (OUT / f"manifest_{ds}.json").write_text(json.dumps(info, indent=1))
    print(f"simulated {DAYS} days in {OUT}")


if __name__ == "__main__":
    main()
