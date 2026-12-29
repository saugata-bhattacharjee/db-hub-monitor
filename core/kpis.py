"""
KPI registry and calculations.

Every rate is a sum divided by a sum. Rates are never averaged, because a station with 10 trains
must not count as much as a station with 1,000 (course slide 17).
"""
import math

import pandas as pd

ON_TIME = 6        # minutes: DB counts a stop as on time when it is less than 6 minutes late
MIN_N = 30         # below this, a rate is shown as "too few trains"

KPIS = {
    "real": dict(
        name="Real punctuality", tile="Real punctuality", unit="%", better="high",
        question="If I plan to arrive at this hour, how often does that work out?",
        numerator="Arrivals less than 6 minutes late",
        denominator="All planned arrivals with a known outcome, including cancelled trains",
        excluded="Arrivals with no confirmed time. They are reported separately as unknown.",
        owner="Operations lead", action="Below 70% for two weeks: review the station's worst hours and trains."),
    "official": dict(
        name="Official-style punctuality", tile="As DB counts", unit="%", better="high",
        question="What would DB's own way of counting show?",
        numerator="Arrivals less than 6 minutes late",
        denominator="Arrivals that took place. Cancelled trains are left out.",
        excluded="Cancelled trains and arrivals with no confirmed time",
        owner="Operations lead", action="Compare with DB's monthly figure to check that our data is plausible."),
    "cancelled": dict(
        name="Cancellation rate", tile="Cancelled", unit="%", better="low",
        question="How often does the train not come at all?",
        numerator="Cancelled arrivals", denominator="All planned arrivals with a known outcome",
        excluded="Arrivals with no confirmed time",
        owner="Train operator", action="Above 5%: check staff and vehicle reasons first."),
    "avg_late": dict(
        name="Average lateness", tile="Average lateness", unit="min", better="low",
        question="How many minutes late is a typical arrival?",
        numerator="Sum of late minutes (early trains count as 0)", denominator="Arrivals that took place",
        excluded="Cancelled trains and arrivals with no confirmed time",
        owner="Operations lead", action="Use together with punctuality: a few very late trains can hide behind a good rate."),
    "added": dict(
        name="Delay added at the station", tile="Added here", unit="min", better="low",
        question="Does this station make trains later, or do they arrive late already?",
        numerator="Late minutes at departure minus late minutes at arrival",
        denominator="Trains that arrive and continue, with both times confirmed",
        excluded="Trains that start or end here",
        owner="Station manager", action="Above 1 minute in the peak: check dwell times and platform changes in those hours."),
    "claim": dict(
        name="60+ minutes late", tile="60+ min late", unit="%", better="low",
        question="How often would I be entitled to money back?",
        numerator="Arrivals 60 or more minutes late", denominator="Arrivals that took place",
        excluded="Cancelled trains and arrivals with no confirmed time",
        owner="Customer service", action="Expect refund requests: 25% of the fare from 60 minutes, 50% from 120."),
    "platform": dict(
        name="Platform changes", tile="Platform moved", unit="%", better="low",
        question="How often does the platform change?",
        numerator="Stops where the final platform differs from the planned one", denominator="All stops that took place",
        excluded="Cancelled stops",
        owner="Station manager", action="A high rate in one hour hints at a crowded station. It is a sign, not proof."),
}

COUNTS = f"""
  count(*) FILTER (arr_status <> 'none')                          AS planned,
  count(*) FILTER (arr_status = 'ran')                            AS ran,
  count(*) FILTER (arr_status = 'ran' AND delay_in < {ON_TIME})   AS on_time,
  count(*) FILTER (arr_status = 'cancelled')                      AS cancelled,
  count(*) FILTER (arr_status = 'unknown')                        AS unknown,
  count(*) FILTER (arr_status = 'ran' AND delay_in >= 60)         AS late60,
  coalesce(sum(greatest(delay_in, 0)), 0)                         AS late_minutes,
  count(added_here)                                               AS through_trains,
  coalesce(sum(added_here), 0)                                    AS added_minutes,
  count(*) FILTER (arr_status = 'ran' OR dep_status = 'ran')      AS stops_made,
  count(*) FILTER ((arr_status = 'ran' OR dep_status = 'ran') AND platform_changed) AS platform_moves
"""


def rates(df):
    """Turns additive counts into KPIs. Works on one row or many."""
    d = df.copy()
    known = d.ran + d.cancelled
    div = lambda a, b: (a / b.where(b > 0)).astype(float)
    d["known"] = known
    d["real"], d["official"] = div(d.on_time, known), div(d.on_time, d.ran)
    d["cancelled_rate"], d["claim"] = div(d.cancelled, known), div(d.late60, d.ran)
    d["avg_late"], d["added"] = div(d.late_minutes, d.ran), div(d.added_minutes, d.through_trains)
    d["platform"], d["unknown_rate"] = div(d.platform_moves, d.stops_made), div(d.unknown, d.planned)
    return d


VALUE = {"real": "real", "official": "official", "cancelled": "cancelled_rate", "avg_late": "avg_late",
         "added": "added", "claim": "claim", "platform": "platform"}
BASE = {"real": "known", "official": "ran", "cancelled": "known", "avg_late": "ran", "added": "through_trains",
        "claim": "ran", "platform": "stops_made"}
TOP = {"real": "on_time", "official": "on_time", "cancelled": "cancelled", "avg_late": "late_minutes",
       "added": "added_minutes", "claim": "late60", "platform": "platform_moves"}

DIMS = {"hub": "hub_id", "day": "day", "hour": "hour", "weekday": "weekday", "type": "train_group",
        "train": "train_label"}


def headline(con, f):
    w, p = f.where()
    return rates(con.execute(f"SELECT {COUNTS} FROM fact_stop WHERE {w}", p).df()).iloc[0]


def by(con, f, *dims):
    cols = ", ".join(DIMS[d] for d in dims)
    w, p = f.where()
    d = rates(con.execute(f"SELECT {cols}, {COUNTS} FROM fact_stop WHERE {w} GROUP BY ALL ORDER BY ALL", p).df())
    if "hub" in dims:
        hubs = con.execute("SELECT hub_id, hub_name, tier FROM dim_hub").df()
        d = d.merge(hubs, on="hub_id")
    return d


def sql_text(kpi, f, dim=None):
    """The calculation as readable SQL, for the 'how was this calculated' panel."""
    top, base = TOP[kpi], BASE[kpi]
    parts = {"on_time": f"count(*) FILTER (arr_status='ran' AND delay_in < {ON_TIME})",
             "known": "count(*) FILTER (arr_status IN ('ran','cancelled'))",
             "ran": "count(*) FILTER (arr_status='ran')",
             "cancelled": "count(*) FILTER (arr_status='cancelled')",
             "late_minutes": "sum(greatest(delay_in, 0))", "late60": "count(*) FILTER (delay_in >= 60)",
             "added_minutes": "sum(added_here)", "through_trains": "count(added_here)",
             "platform_moves": "count(*) FILTER ((arr_status='ran' OR dep_status='ran') AND platform_changed)",
             "stops_made": "count(*) FILTER (arr_status='ran' OR dep_status='ran')"}
    w, p = f.where()
    for v in p:
        w = w.replace("?", f"'{v}'" if not isinstance(v, int) else str(v), 1)
    g = f"\nGROUP BY {DIMS[dim]}" if dim else ""
    return (f"SELECT {DIMS[dim] + ', ' if dim else ''}\n  {parts[top]}\n  / {parts[base]}\n"
            f"FROM fact_stop\nWHERE {w}{g}")


def wilson(k, n, z=1.96):
    """95% range for a share. Honest about small samples."""
    if not n:
        return (0.0, 1.0)
    p, d = k / n, 1 + z * z / n
    m, r = p + z * z / (2 * n), z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return max(0.0, (m - r) / d), min(1.0, (m + r) / d)


# ---------------------------------------------------------------- where delay is made

def hub_balance(con, f, dim=None):
    """Late minutes when trains arrive and when they leave, for trains that continue."""
    w, p = f.where()
    d = f"{DIMS[dim]}, " if dim else ""
    return con.execute(f"""
        SELECT {d} count(*) AS trains, avg(greatest(delay_in,0)) AS late_in, avg(greatest(delay_out,0)) AS late_out,
          avg(added_here) AS added
        FROM fact_stop WHERE {w} AND added_here IS NOT NULL GROUP BY ALL ORDER BY ALL""", p).df()


def segments(con, f, min_n=MIN_N):
    w, p = f.where(hub_col=None)
    d = con.execute(f"""
        SELECT from_hub, to_hub, count(added_on_way) AS trains, avg(added_on_way) AS added,
          sum(added_on_way) AS total_added, avg(plan_minutes) AS plan_minutes,
          avg(CASE WHEN added_on_way > 0 THEN 1.0 WHEN added_on_way IS NOT NULL THEN 0 END) AS share_losing
        FROM fact_segment WHERE {w} GROUP BY ALL HAVING count(added_on_way) >= {min_n}""", p).df()
    n = dict(con.execute("SELECT hub_id, hub_name FROM dim_hub").fetchall())
    d["from_name"], d["to_name"] = d.from_hub.map(n), d.to_hub.map(n)
    return d.sort_values("added", ascending=False).reset_index(drop=True)


def reasons(con, f):
    w, p = f.where("s")
    return con.execute(f"""
        SELECT coalesce(r.theme, 'Other') AS theme, coalesce(r.reason_en, 'Code ' || s.reason_code) AS reason,
          count(*) AS stops, sum(greatest(coalesce(s.delay_out, s.delay_in), 0)) AS late_minutes
        FROM fact_stop s LEFT JOIN dim_reason r ON r.code = s.reason_code
        WHERE {w} AND s.reason_code IS NOT NULL AND s.reason_code <> ''
        GROUP BY ALL ORDER BY stops DESC""", p).df()


def route_profile(con, f, a, b):
    """Average lateness along the way for trains that serve both ends, station by station."""
    w, p = f.where("x", hub_col=None)
    return con.execute(f"""
        WITH t AS (SELECT x.trip_key, x.seq s0, y.seq s1 FROM fact_stop x JOIN fact_stop y
                   ON x.trip_key=y.trip_key AND x.seq<y.seq
                   WHERE {w} AND x.hub_id=? AND y.hub_id=? AND x.dep_status='ran' AND y.arr_status='ran')
        SELECT s.hub_id, count(*) AS trips, avg(greatest(s.delay_in,0)) AS late_in, avg(greatest(s.delay_out,0)) AS late_out,
          avg(date_diff('minute', z.plan_dep, coalesce(s.plan_arr, s.plan_dep))) AS pos
        FROM t JOIN fact_stop s ON s.trip_key=t.trip_key AND s.seq BETWEEN t.s0 AND t.s1
          JOIN fact_stop z ON z.trip_key=t.trip_key AND z.seq=t.s0
        GROUP BY 1 HAVING count(*) >= .5*(SELECT count(*) FROM t) ORDER BY pos""", p + [a, b]).df()


# ---------------------------------------------------------------- traveller questions

def destinations(con, hub):
    return [r[0] for r in con.execute("""
        SELECT b.hub_id FROM fact_stop a JOIN fact_stop b ON a.trip_key=b.trip_key AND a.seq<b.seq
        WHERE a.hub_id=? AND b.hub_id<>a.hub_id GROUP BY 1 HAVING count(*)>=5 ORDER BY count(*) DESC""", [hub]).fetchall()]


def arrive_by(con, f, a, b, target_minutes, look_back=180):
    """Each direct train from a to b that is planned to arrive before the target, with its track record."""
    w, p = f.where("a", hub_col=None)
    mins = "(hour({0})*60+minute({0}))"
    return con.execute(f"""
        WITH t AS (
          SELECT a.train_label, a.destination, strftime(a.plan_dep,'%H:%M') AS leaves, strftime(b.plan_arr,'%H:%M') AS due,
            {mins.format('b.plan_arr')} AS due_min, b.arr_status, a.dep_status, b.delay_in, a.platform_plan
          FROM fact_stop a JOIN fact_stop b ON a.trip_key=b.trip_key AND a.seq<b.seq
          WHERE {w} AND a.hub_id=? AND b.hub_id=? AND CAST(a.plan_dep AS DATE)=CAST(b.plan_arr AS DATE))
        SELECT train_label, leaves, due, mode(destination) AS destination, mode(platform_plan) AS platform,
          count(*) FILTER (arr_status IN ('ran','cancelled')) AS days,
          count(*) FILTER (arr_status='ran' AND due_min + delay_in <= ?) AS made_it,
          count(*) FILTER (arr_status='cancelled') AS cancelled,
          median(greatest(delay_in,0)) AS typical_delay, quantile_cont(greatest(delay_in,0), .9) AS bad_day_delay
        FROM t WHERE due_min BETWEEN ? AND ?
        GROUP BY train_label, leaves, due HAVING days > 0 ORDER BY leaves, train_label""",
        p + [a, b, target_minutes, target_minutes - look_back, target_minutes]).df()


def connections(con, f, hub, walk, arr_group="All trains", dep_group="All trains", max_gap=40):
    """Every real pair of an arriving and a departing train, grouped by the planned time to change."""
    w, p = f.but(group="All trains").where("a", hub_col=None)
    g = ""
    for col, v in (("a", arr_group), ("b", dep_group)):
        if v != "All trains":
            g += f" AND {col}.train_group='{v}'"
    d = con.execute(f"""
        SELECT date_diff('minute', a.plan_arr, b.plan_dep) AS gap,
          count(*) FILTER (a.arr_status='ran' AND b.dep_status='ran'
            AND date_diff('minute', a.plan_arr, b.plan_dep) + b.delay_out - a.delay_in >= ?) AS made,
          count(*) AS pairs
        FROM fact_stop a JOIN fact_stop b ON a.hub_id=b.hub_id AND a.trip_key<>b.trip_key
          AND b.plan_dep BETWEEN a.plan_arr + INTERVAL 2 MINUTE AND a.plan_arr + INTERVAL {max_gap + 1} MINUTE
        WHERE {w} AND a.hub_id=? AND a.arr_status IN ('ran','cancelled') AND b.dep_status IN ('ran','cancelled')
          AND coalesce(b.next_stop,'') <> coalesce(a.prev_stop,'-') {g}
        GROUP BY 1 ORDER BY 1""", [walk] + p + [hub]).df()
    # Pool each minute with its neighbours, so the curve does not jump on single trains.
    full = d.set_index("gap").reindex(range(2, max_gap + 2), fill_value=0)
    roll = full.rolling(3, center=True, min_periods=1).sum()
    roll["chance"] = roll.made / roll.pairs.where(roll.pairs > 0)
    return roll.reset_index().query(f"gap>=3 and gap<={max_gap}")


def trains_at(con, f, hub):
    w, p = f.but(hub=hub).where()
    return con.execute(f"""
        SELECT train_label, strftime(coalesce(plan_dep, plan_arr),'%H:%M') AS clock, mode(destination) AS destination,
          count(*) AS days
        FROM fact_stop WHERE {w} GROUP BY ALL HAVING count(*)>=3 ORDER BY clock, train_label""", p).df()


def train_history(con, f, hub, label, at):
    w, p = f.but(hub=hub).where()
    return con.execute(f"""
        SELECT day, coalesce(delay_out, delay_in) AS delay,
          CASE WHEN plan_dep IS NOT NULL THEN dep_status ELSE arr_status END AS status,
          platform_plan, platform_actual, platform_changed, r.reason_en AS reason
        FROM fact_stop s LEFT JOIN dim_reason r ON r.code=s.reason_code
        WHERE {w} AND train_label=? AND strftime(coalesce(plan_dep, plan_arr),'%H:%M')=? ORDER BY day""",
        p + [label, at]).df()


def forecast_quality(con, f):
    """How much later the train really was than the live display said, by time before departure."""
    w, p = f.where()
    return con.execute(f"""
        SELECT minutes_before, count(*) AS trains, avg(final_delay - promised_delay) AS drift,
          avg(CASE WHEN abs(final_delay - promised_delay) <= 2 THEN 1.0 ELSE 0 END) AS within2,
          avg(CASE WHEN final_delay - promised_delay >= 5 THEN 1.0 ELSE 0 END) AS much_later,
          quantile_cont(final_delay - promised_delay, .9) AS p90
        FROM fact_forecast WHERE {w} GROUP BY 1 ORDER BY 1 DESC""", p).df()


def forecast_given(con, f, shown, before):
    """The display says +shown. What usually happens?"""
    w, p = f.where()
    return con.execute(f"""
        SELECT count(*) AS trains, median(final_delay) AS typical, quantile_cont(final_delay,.9) AS bad,
          quantile_cont(final_delay,.1) AS good
        FROM fact_forecast WHERE {w} AND minutes_before=? AND promised_delay BETWEEN ? AND ?""",
        p + [before, shown - 1, shown + 1]).df().iloc[0]


# ---------------------------------------------------------------- what if

def buffer_effect(con, f, a, b, buffer):
    """
    Adds `buffer` minutes to the timetable between a and b and replays every recorded trip.
    A late train gets back up to that many minutes. The minutes it gets back also help at every
    later monitored station of the same trip. An on-time train gains nothing.
    """
    w, p = f.where("g", hub_col=None)
    return con.execute(f"""
        WITH hit AS (SELECT g.trip_key, g.day, s.seq, least(greatest(g.delay_end,0), ?) AS gained
                     FROM fact_segment g JOIN fact_stop s ON s.stop_id=g.to_stop_id
                     WHERE {w} AND g.from_hub=? AND g.to_hub=? AND g.arr_status='ran'),
             later AS (SELECT s.seq=hit.seq AS here, s.delay_in AS before,
                         greatest(s.delay_in - hit.gained, least(s.delay_in,0)) AS after
                       FROM hit JOIN fact_stop s ON s.trip_key=hit.trip_key AND s.seq>=hit.seq
                       WHERE s.arr_status='ran')
        SELECT count(*) FILTER (here) AS trains, count(*) AS arrivals,
          count(*) FILTER (here AND before<{ON_TIME}) AS ok_before, count(*) FILTER (here AND after<{ON_TIME}) AS ok_after,
          count(*) FILTER (before<{ON_TIME}) AS all_before, count(*) FILTER (after<{ON_TIME}) AS all_after,
          coalesce(sum(greatest(before,0)-greatest(after,0)) FILTER (here),0) AS won_back,
          coalesce(sum(greatest(before,0)-greatest(after,0)),0) AS minutes_saved
        FROM later""", [buffer] + p + [a, b]).df().iloc[0]


def official_comparison(con, reference_csv):
    """Our monthly official-style figure beside DB's published one."""
    ours = con.execute(f"""
        SELECT strftime(day,'%Y-%m') AS month, train_group, count(DISTINCT day) AS days,
          count(*) FILTER (arr_status='ran' AND delay_in<{ON_TIME}) * 100.0
          / nullif(count(*) FILTER (arr_status='ran'),0) AS ours
        FROM fact_stop WHERE train_group IN ('Long-distance','Regional') GROUP BY ALL""").df()
    ref = pd.read_csv(reference_csv).melt("month", ["long_distance", "regional"], "train_group", "db")
    ref["train_group"] = ref.train_group.map({"long_distance": "Long-distance", "regional": "Regional"})
    return ours.merge(ref, on=["month", "train_group"], how="left").sort_values(["train_group", "month"])
