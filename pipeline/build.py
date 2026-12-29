"""
Batch build: raw day files -> checks -> star schema -> published files the app reads.

    python -m pipeline.build demo          simulated data
    python -m pipeline.build live          collected data
    python -m pipeline.build live --powerbi    also write one CSV per table for Power BI

Steps follow the course's load-and-publish slide: extract, validate, load, reconcile, publish.
If a critical check fails, nothing is published and the app keeps the last good version.
"""
import hashlib
import gzip
import json
import shutil
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import duckdb

ROOT = Path(__file__).resolve().parents[1]
# Changes whenever this file, the stations or the reason texts change, so every day is rebuilt then.
SCHEMA_VERSION = hashlib.sha256(b"".join(p.read_bytes() for p in (
    Path(__file__), ROOT / "stations.csv", ROOT / "reference" / "reason_codes.csv"))).hexdigest()[:12]
LONG_DISTANCE = ("ICE", "IC", "EC", "ECE", "RJ", "RJX", "NJ", "TGV", "THA", "EST", "FLX", "WB", "D", "EN")
COLS = {c: "VARCHAR" for c in (
    "stop_id eva trip_key seq category line train_no operator trip_type type_flag ar_pt ar_ct ar_pp "
    "ar_cp ar_cs ar_hi ar_codes dp_pt dp_ct dp_pp dp_cp dp_cs dp_hi dp_codes origin destination "
    "prev_stop next_stop notice_cats in_plan first_seen last_live").split()}


def read(con, table, raw, pattern, cols):
    spec = "{" + ",".join(f"'{k}':'{v}'" for k, v in cols.items()) + "}"
    con.execute(f"CREATE TABLE {table} AS SELECT * FROM read_csv('{raw}/{pattern}', header=true, "
                f"columns={spec}, filename=true, nullstr='')")


def build(mode, powerbi=False, raw=None, out=None):
    raw = Path(raw or ROOT / "data" / mode / "raw")
    out = Path(out or ROOT / "data" / "published" / mode)
    manifests = {}
    for f in sorted(raw.glob("manifest_*.json")):
        m = json.loads(f.read_text(encoding="utf-8"))
        manifests[m["day"]] = m
    if not manifests:
        sys.exit(f"No day files in {raw}. For live data run ./sync_from_azure.sh first.")

    con = duckdb.connect()
    checks = []

    def check(name, ok, detail, critical=False):
        checks.append({"name": name, "ok": bool(ok), "critical": critical, "detail": detail})

    # ------------------------------------------------------------ 1 extract into staging
    read(con, "st_stop", raw, "stops_*.csv.gz", COLS)
    read(con, "st_cast", raw, "forecasts_*.csv.gz",
         {"stop_id": "VARCHAR", "seen_at": "TIMESTAMP", "ar_ct": "TIMESTAMP", "dp_ct": "TIMESTAMP",
          "ar_cs": "VARCHAR", "dp_cs": "VARCHAR"})
    read(con, "st_poll", raw, "polls_*.csv.gz",
         {"eva": "VARCHAR", "hour": "VARCHAR", "ok": "INTEGER", "failed": "INTEGER", "last_ok": "VARCHAR"})
    con.execute(f"CREATE TABLE stations AS SELECT * FROM read_csv('{ROOT}/stations.csv', header=true, "
                "types={'eva':'VARCHAR'})")
    con.execute(f"CREATE TABLE dim_reason AS SELECT * FROM read_csv('{ROOT}/reference/reason_codes.csv', "
                "header=true, types={'code':'VARCHAR'})")
    con.execute("CREATE TABLE dim_hub AS SELECT hub_id, any_value(hub_name) hub_name, any_value(tier) tier, "
                "avg(lat) lat, avg(lon) lon, any_value(map_x) map_x, any_value(map_y) map_y "
                "FROM stations GROUP BY 1")
    one = lambda sql, *a: con.execute(sql, a).fetchone()[0]

    # ------------------------------------------------------------ 2 validate the files
    want = sum(m["stops"]["rows"] for m in manifests.values())
    got = one("SELECT count(*) FROM st_stop")
    check("Every exported row arrived", want == got, f"{want:,} rows exported, {got:,} rows loaded", True)
    bad = [d for d, m in manifests.items()
           if hashlib.sha256(gzip.decompress((raw / f"stops_{d}.csv.gz").read_bytes())).hexdigest()
           != m["stops"]["sha256"]]
    check("Files are unchanged since export", not bad, f"{len(manifests) - len(bad)} of {len(manifests)} "
          "day files match their fingerprint", True)
    unknown_eva = one("SELECT count(*) FROM st_stop WHERE eva NOT IN (SELECT eva FROM stations)")
    check("Every row belongs to a known station", unknown_eva == 0, f"{unknown_eva:,} unmatched rows", True)

    # ------------------------------------------------------------ 3 transform
    # One row per stop_id. If a stop was exported twice, keep the most recently updated one.
    con.execute("""
        CREATE TABLE stop1 AS
        SELECT * EXCLUDE (rn) FROM (
          SELECT *, row_number() OVER (PARTITION BY stop_id ORDER BY last_live DESC NULLS LAST, filename DESC) rn
          FROM st_stop) WHERE rn = 1""")
    dupes = got - one("SELECT count(*) FROM stop1")
    con.execute(f"""
        CREATE TABLE typed AS
        SELECT s.stop_id, s.trip_key, try_cast(s.seq AS INTEGER) seq, st.hub_id,
          CASE WHEN type_flag='F' OR category IN {LONG_DISTANCE} THEN 'Long-distance'
               WHEN type_flag='S' OR category='S' THEN 'S-Bahn' ELSE 'Regional' END train_group,
          category, line, train_no,
          CASE WHEN type_flag='F' OR category IN {LONG_DISTANCE} OR line IS NULL THEN concat_ws(' ', category, train_no)
               WHEN starts_with(line, category) THEN line
               ELSE concat_ws(' ', category, line) END train_label,
          CASE WHEN ar_hi='1' THEN NULL ELSE try_cast(ar_pt AS TIMESTAMP) END plan_arr,
          CASE WHEN dp_hi='1' THEN NULL ELSE try_cast(dp_pt AS TIMESTAMP) END plan_dep,
          try_cast(ar_ct AS TIMESTAMP) live_arr, try_cast(dp_ct AS TIMESTAMP) live_dep,
          ar_cs, dp_cs, try_cast(last_live AS TIMESTAMP) last_live,
          coalesce(dp_pp, ar_pp) platform_plan, coalesce(dp_cp, ar_cp, dp_pp, ar_pp) platform_actual,
          coalesce(dp_codes, ar_codes) reason_codes, notice_cats, origin, destination, prev_stop, next_stop,
          in_plan <> '1' AS extra_train
        FROM stop1 s JOIN stations st USING (eva)""")
    con.execute("""
        CREATE TABLE judged AS
        SELECT *, date_diff('minute', plan_arr, live_arr) d_in, date_diff('minute', plan_dep, live_dep) d_out,
          -- A live time only counts if we were still watching when the train was due.
          CASE WHEN plan_arr IS NULL THEN 'none' WHEN ar_cs='c' THEN 'cancelled'
               WHEN live_arr IS NOT NULL AND last_live >= live_arr - INTERVAL 10 MINUTE THEN 'ran'
               ELSE 'unknown' END arr_status,
          CASE WHEN plan_dep IS NULL THEN 'none' WHEN dp_cs='c' THEN 'cancelled'
               WHEN live_dep IS NOT NULL AND last_live >= live_dep - INTERVAL 10 MINUTE THEN 'ran'
               ELSE 'unknown' END dep_status,
          CASE WHEN plan_arr IS NULL AND plan_dep IS NULL THEN 'No planned time'
               WHEN date_diff('minute', plan_arr, live_arr) NOT BETWEEN -30 AND 900
                 OR date_diff('minute', plan_dep, live_dep) NOT BETWEEN -30 AND 900 THEN 'Impossible delay'
               END reject_reason
        FROM typed""")
    con.execute("""
        CREATE TABLE fact_stop AS
        SELECT stop_id, trip_key, seq, hub_id, CAST(coalesce(plan_arr, plan_dep) AS DATE) AS day,
          hour(coalesce(plan_arr, plan_dep)) AS hour, isodow(coalesce(plan_arr, plan_dep)) AS weekday,
          train_group, category, train_label, train_no, plan_arr, plan_dep, arr_status, dep_status,
          CASE WHEN arr_status='ran' THEN d_in END AS delay_in,
          CASE WHEN dep_status='ran' THEN d_out END AS delay_out,
          CASE WHEN arr_status='ran' AND dep_status='ran' THEN greatest(d_out,0) - greatest(d_in,0) END AS added_here,
          platform_plan, platform_actual, coalesce(platform_plan <> platform_actual, false) AS platform_changed,
          split_part(reason_codes, ',', -1) AS reason_code, notice_cats, origin, destination, prev_stop, next_stop,
          extra_train
        FROM judged WHERE reject_reason IS NULL""")
    con.execute("CREATE TABLE rejects AS SELECT reject_reason, count(*) n FROM judged "
                "WHERE reject_reason IS NOT NULL GROUP BY 1")
    # One row per train and pair of neighbouring monitored stations, dated by the arrival.
    con.execute("""
        CREATE TABLE fact_segment AS
        WITH o AS (SELECT *, lag(hub_id) OVER w p_hub, lag(delay_out) OVER w p_out,
                     lag(plan_dep) OVER w p_dep, lag(stop_id) OVER w p_stop, lag(dep_status) OVER w p_status
                   FROM fact_stop WINDOW w AS (PARTITION BY trip_key ORDER BY seq))
        SELECT p_stop AS from_stop_id, stop_id AS to_stop_id, trip_key, day, hour(p_dep) AS hour, weekday,
          train_group, train_label, p_hub AS from_hub, hub_id AS to_hub, p_dep AS plan_dep, plan_arr,
          date_diff('minute', p_dep, plan_arr) AS plan_minutes, p_out AS delay_start, delay_in AS delay_end,
          CASE WHEN p_status='ran' AND arr_status='ran'
               THEN greatest(delay_in,0) - greatest(p_out,0) END AS added_on_way,
          arr_status
        FROM o WHERE p_hub IS NOT NULL AND p_hub <> hub_id AND p_dep IS NOT NULL AND plan_arr > p_dep""")
    # What the live feed promised 60 / 30 / 15 / 5 minutes before planned departure (or arrival).
    con.execute("""
        CREATE TABLE fact_forecast AS
        WITH ev AS (SELECT stop_id, day, hub_id, hour, weekday, train_group,
                      dep_status='ran' AS use_dep, coalesce(CASE WHEN dep_status='ran' THEN plan_dep END, plan_arr) pt,
                      CASE WHEN dep_status='ran' THEN delay_out ELSE delay_in END AS final_delay
                    FROM fact_stop WHERE dep_status='ran' OR (dep_status='none' AND arr_status='ran')),
             h AS (SELECT ev.*, m AS minutes_before, pt - to_minutes(m) AS at_time
                   FROM ev, (VALUES (60),(30),(15),(5)) v(m))
        SELECT h.stop_id, h.day, h.hub_id, h.hour, h.weekday, h.train_group, h.minutes_before,
          date_diff('minute', h.pt, CASE WHEN use_dep THEN c.dp_ct ELSE c.ar_ct END) AS promised_delay, h.final_delay
        FROM h ASOF JOIN st_cast c ON h.stop_id=c.stop_id AND h.at_time >= c.seen_at
        WHERE CASE WHEN use_dep THEN c.dp_ct ELSE c.ar_ct END IS NOT NULL""")
    secs = max(m.get("poll_seconds", 120) for m in manifests.values())
    # Start from every hour of every day, so an hour without any check counts as a gap, not as nothing.
    con.execute(f"""
        CREATE TABLE fact_coverage AS
        WITH grid AS (SELECT DISTINCT st.hub_id, st.eva, d.day, h.hour FROM stations st,
                        (SELECT DISTINCT day FROM fact_stop) d, (SELECT unnest(range(24)) AS hour) h),
             p AS (SELECT eva, CAST(substr(hour,1,10) AS DATE) AS day, CAST(substr(hour,12,2) AS INTEGER) AS hour,
                     sum(ok) AS ok FROM st_poll GROUP BY ALL),
             used AS (SELECT DISTINCT eva FROM st_poll)
        SELECT hub_id, day, CAST(hour AS INTEGER) AS hour,
          min(least(1.0, coalesce(p.ok,0) / (3600.0/{secs}) / 0.9)) AS coverage
        FROM grid LEFT JOIN p USING (eva, day, hour) WHERE eva IN (SELECT eva FROM used) GROUP BY ALL""")
    con.execute("""
        CREATE TABLE dim_date AS
        SELECT DISTINCT day, isodow(day) AS weekday, strftime(day,'%A') AS weekday_name, strftime(day,'%Y-%m') AS month,
          weekofyear(day) AS iso_week, isodow(day) >= 6 AS weekend,
          (month(day)=12 AND day(day)>=20) OR (month(day)=1 AND day(day)<=6) AS holiday_season,
          CASE WHEN day < DATE '2025-12-14' THEN '2025' WHEN day < DATE '2026-12-13' THEN '2026'
               ELSE '2027' END AS timetable_year
        FROM fact_stop""")

    # ------------------------------------------------------------ 4 reconcile
    n_fact, n_rej = one("SELECT count(*) FROM fact_stop"), one("SELECT coalesce(sum(n),0) FROM rejects")
    check("No row went missing on the way", got == n_fact + n_rej + dupes,
          f"{got:,} loaded = {n_fact:,} used + {n_rej:,} set aside + {dupes:,} duplicates", True)
    check("One row per train and stop", one("SELECT count(*)=count(DISTINCT stop_id) FROM fact_stop"),
          f"{n_fact:,} unique stops", True)
    check("Few rows had to be set aside", n_rej <= .02 * got, f"{n_rej:,} rows ({n_rej / got:.1%})")
    unk = one("SELECT avg(CAST(arr_status='unknown' AS INTEGER)) FROM fact_stop WHERE arr_status<>'none'")
    check("Most arrivals have a confirmed time", unk <= .10, f"{unk:.1%} of planned arrivals are unknown")
    cov = one("SELECT avg(coverage) FROM fact_coverage WHERE day=(SELECT max(day) FROM fact_coverage)")
    check("The latest day is complete", cov >= .9, f"{cov:.0%} of the expected checks succeeded")
    drops = con.execute("""
        WITH n AS (SELECT hub_id, day, isodow(day) wd, count(*) c FROM fact_stop GROUP BY ALL),
             l AS (SELECT * FROM n WHERE day=(SELECT max(day) FROM n)),
             e AS (SELECT hub_id, wd, median(c) m, count(*) k FROM n WHERE day<(SELECT max(day) FROM n) GROUP BY ALL)
        SELECT hub_name, c, m FROM l JOIN e USING (hub_id, wd) JOIN dim_hub USING (hub_id)
        WHERE k>=2 AND c < .6*m""").fetchall()
    check("No station lost volume on the latest day", not drops,
          "; ".join(f"{h}: {int(c)} stops, usually {int(m)}" for h, c, m in drops) or "all within the usual range")

    # ------------------------------------------------------------ 5 publish
    days = [str(d) for (d,) in con.execute("SELECT day FROM dim_date ORDER BY 1").fetchall()]
    meta = {"mode": mode, "simulated": mode == "demo", "schema": SCHEMA_VERSION,
            "built_at": datetime.now(ZoneInfo("Europe/Berlin")).strftime("%Y-%m-%d %H:%M"),
            "first_day": days[0], "last_day": days[-1], "n_days": len(days), "stops": n_fact,
            "poll_seconds": secs, "checks": checks,
            "rejects": dict(con.execute("SELECT * FROM rejects").fetchall()),
            "sources": {d: "".join(m[k]["sha256"][:12] for k in ("stops", "forecasts", "polls"))
                        for d, m in manifests.items()}}
    failed = [c for c in checks if c["critical"] and not c["ok"]]
    out.mkdir(parents=True, exist_ok=True)
    for c in checks:
        print(f"  {'ok  ' if c['ok'] else 'FAIL' if c['critical'] else 'warn'}  {c['name']}: {c['detail']}")
    if failed:
        (out / "BLOCKED.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
        print("\nNot published: a critical check failed. The app keeps showing the last good version.")
        return False
    (out / "BLOCKED.json").unlink(missing_ok=True)

    old = json.loads((out / "meta.json").read_text(encoding="utf-8")) if (out / "meta.json").exists() else {}
    same = old.get("schema") == SCHEMA_VERSION
    for t in ("fact_stop", "fact_segment", "fact_forecast", "fact_coverage"):
        folder = out / t
        folder.mkdir(exist_ok=True)
        for f in folder.glob("*.parquet"):
            if f.stem not in days:
                f.unlink()
        for d in days:                       # only new or changed days are rewritten, so git stays small
            f = folder / f"{d}.parquet"
            if same and f.exists() and old.get("sources", {}).get(d) == meta["sources"].get(d):
                continue
            con.execute(f"COPY (SELECT * FROM {t} WHERE day='{d}' ORDER BY ALL) TO '{f}' "
                        "(FORMAT parquet, COMPRESSION zstd)")
    for t in ("dim_hub", "dim_date", "dim_reason"):
        con.execute(f"COPY (SELECT * FROM {t} ORDER BY ALL) TO '{out}/{t}.parquet' (FORMAT parquet)")
    (out / "meta.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    if powerbi:
        pb = ROOT / "data" / "powerbi" / mode
        shutil.rmtree(pb, ignore_errors=True)
        pb.mkdir(parents=True)
        for t in ("fact_stop", "fact_segment", "fact_forecast", "fact_coverage", "dim_hub", "dim_date", "dim_reason"):
            con.execute(f"COPY {t} TO '{pb}/{t}.csv' (HEADER)")
        print(f"  Power BI tables: {pb}")
    print(f"\nPublished {mode}: {days[0]} to {days[-1]}, {n_fact:,} stops -> {out}")
    return True


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    sys.exit(0 if build(args[0] if args else "demo", "--powerbi" in sys.argv) else 1)
