from datetime import time

import plotly.graph_objects as go
import streamlit as st

from core import kpis as K
from views import ui

con, meta = ui.data()
names = ui.hub_names(con)
ids = list(names)
ui.top("Plan a trip with the delays already in it",
       "Answers come from what really happened on earlier days, not from the timetable.")

MODES = ["Arrive on time", "Make my connection", "Check my train", "Trust the display"]
mode = st.segmented_control("What do you need?", MODES, default=ui.keep("trip", MODES[0]), key="trip_mode") or MODES[0]
ui.remember("trip", mode)


def pick_hub(label, key, default, options=None, col=st):
    options = options or ids
    cur = ui.keep(key, default)
    v = col.selectbox(label, options, index=options.index(cur) if cur in options else 0, format_func=names.get, key=f"w_{key}")
    return ui.remember(key, v)


if mode == "Arrive on time":
    c = st.columns(4)
    a = pick_hub("From", "from", "DO", col=c[0])
    dest = K.destinations(con, a)
    if not dest:
        st.info(f"No direct trains from {names[a]} to another monitored station yet.")
        st.stop()
    b = pick_hub("To", "to", "K", dest, c[1])
    t = c[2].time_input("Be there by", ui.keep("by", time(9, 0)), step=300)
    ui.remember("by", t)
    sure = c[3].select_slider("How sure do you want to be?", [70, 80, 90, 95], ui.keep("sure", 90), format_func=lambda x: f"{x}%")
    ui.remember("sure", sure)
    f = ui.filters()
    target = t.hour * 60 + t.minute
    d = K.arrive_by(con, f, a, b, target)
    if d.empty:
        st.info("No direct train is planned to arrive in the three hours before that time. Try a later time.")
        st.stop()
    d["share"] = d.made_it / d.days
    good = d[(d.share >= sure / 100) & (d.days >= 5)]
    late = d.iloc[-1]
    if len(good):
        g = good.iloc[-1]
        extra = ""
        if late.leaves != g.leaves:
            extra = (f" The last train that should work on paper is the {late.leaves}. "
                     f"It made it on {int(late.made_it)} of {int(late.days)} days.")
        ui.answer(f"Take the {g.leaves} {g.train_label} from {names[a]}",
                  f"It was at {names[b]} by {t:%H:%M} on {int(g.made_it)} of {int(g.days)} days.{extra}")
    else:
        g = d.sort_values(["share", "leaves"]).iloc[-1]
        ui.answer(f"No direct train is {sure}% safe for {t:%H:%M}",
                  f"The best option is the {g.leaves} {g.train_label}: on time for you on {int(g.made_it)} of {int(g.days)} days. "
                  "Leave earlier, or accept a lower certainty.")
    show = d.tail(12).reset_index(drop=True)
    lab = [f"{r.leaves}  {r.train_label}" for r in show.itertuples()]
    st.subheader(f"Trains that made it by {t:%H:%M}")
    st.caption("Share of days each train arrived in time. The recommended train is highlighted.")
    hi = [i for i, r in enumerate(show.itertuples()) if (r.leaves, r.train_label) == (g.leaves, g.train_label)]
    fig = ui.bars(lab, list(show.share), [ui.pct(v) for v in show.share], highlight=hi,
                  hover=[f"Planned arrival {r.due}<br>In time on {int(r.made_it)} of {int(r.days)} days<br>Cancelled on {int(r.cancelled)}" for r in show.itertuples()])
    tbl = show.assign(**{"In time": [f"{int(x)} of {int(y)} days" for x, y in zip(show.made_it, show.days)],
                         "Typical delay": show.typical_delay.map(ui.mins), "1 day in 10 worse than": show.bad_day_delay.map(ui.mins)})
    ui.show(fig, key="arrive", table=tbl.rename(columns={"leaves": "Leaves", "due": "Planned arrival", "train_label": "Train", "platform": "Usual platform", "cancelled": "Days cancelled"})[
        ["Leaves", "Train", "Planned arrival", "In time", "Typical delay", "1 day in 10 worse than", "Days cancelled", "Usual platform"]])
    if g.days < 10:
        st.caption(f"This rests on {int(g.days)} days so far. It gets more reliable with every day collected.")

elif mode == "Make my connection":
    c = st.columns(4)
    hub = pick_hub("Change at", "chg", "K", col=c[0])
    gap = c[1].slider("Minutes to change, on paper", 3, 40, ui.keep("gap", 10))
    walk = c[2].slider("Minutes you need to walk", 1, 12, ui.keep("walk", 4), help="From one platform to the other, with your luggage.")
    ui.remember("gap", gap)
    ui.remember("walk", walk)
    kinds = ["All trains", "Long-distance", "Regional"]
    onward = c[3].selectbox("Onward train", kinds, index=kinds.index(ui.keep("onward", "All trains")))
    ui.remember("onward", onward)
    f = ui.filters()
    d = K.connections(con, f, hub, walk, f.group, onward)
    row = d[d.gap == gap]
    if row.empty or row.pairs.iloc[0] < K.MIN_N:
        st.info("Too few real connections like this so far. Choose a longer period or a different station.")
        st.stop()
    p = row.chance.iloc[0]
    e = d[d.pairs >= K.MIN_N]
    weak = e[e.chance < .9].gap.max()                     # from the next minute on, it stays above 9 in 10
    safe = e[e.gap > weak] if weak == weak else e
    tip = f"For 9 in 10, plan at least {int(safe.gap.iloc[0])} minutes." if len(safe) else "Even 40 minutes does not reach 9 in 10 here, mostly because of cancelled trains."
    ui.answer(f"You make this change {round(p * 100)} times out of 100",
              f"{gap} minutes at {names[hub]}, {walk} of them for walking. {tip if not len(safe) or gap < safe.gap.iloc[0] else 'That is a comfortable change.'}")
    st.subheader("What a few more minutes buy you")
    st.caption(f"Based on every arriving and departing pair of trains at {names[hub]}. A cancelled train counts as a missed connection.")
    fig = go.Figure(go.Scatter(x=e.gap, y=e.chance, mode="lines", line=dict(color=ui.BLUE, width=2),
                               customdata=e.pairs, hovertemplate="%{x} minutes<br>%{y:.0%} make it<br>%{customdata:,} pairs of trains<extra></extra>"))
    fig.add_trace(go.Scatter(x=[gap], y=[p], mode="markers+text", marker=dict(size=13, color=ui.ORANGE, line=dict(color="#fff", width=2)),
                             text=[f"Your change, {p:.0%}"], textposition="bottom right", textfont=dict(color=ui.INK), hoverinfo="skip"))
    fig.add_hline(y=.9, line=dict(color=ui.MUTED, width=1.5, dash="6px,4px"), annotation_text="9 in 10", annotation_position="top left",
                  annotation_font=dict(color=ui.MUTED, size=13), annotation_bgcolor="rgba(255,255,255,.8)")
    ui.layout(fig, height=340)
    fig.update_yaxes(tickformat=".0%", range=[0, 1.03])
    fig.update_xaxes(title="Minutes to change, on paper")
    ui.show(fig, key="conn", table=e.assign(Chance=e.chance.map(ui.pct))[["gap", "Chance", "pairs"]].rename(columns={"gap": "Minutes to change", "pairs": "Pairs of trains (3-minute window)"}))

elif mode == "Check my train":
    c = st.columns([1, 2, 1])
    hub = pick_hub("Station", "mine", "K", col=c[0])
    f = ui.filters(group=False)
    t = K.trains_at(con, f, hub)
    if t.empty:
        st.info("No regular trains here yet. A train appears after it ran on three days.")
        st.stop()
    opts = list(range(len(t)))
    start = next((i for i in opts if t["clock"][i] >= "07:30"), 0)
    i = c[1].selectbox("Train (type to search)", opts, index=start, format_func=lambda i: f"{t['clock'][i]}  {t.train_label[i]} to {t.destination[i]}")
    h = K.train_history(con, f, hub, t.train_label[i], t["clock"][i])
    ran, gone = h[h.status == "ran"], h[h.status == "cancelled"]
    known = len(ran) + len(gone)
    if not known:
        st.info("This train has no confirmed times yet.")
        st.stop()
    ok = (ran.delay < K.ON_TIME).sum()
    typ, bad = ran.delay.clip(lower=0).median() if len(ran) else None, ran.delay.quantile(.9) if len(ran) else None
    ui.answer(f"On time on {int(ok)} of {known} days",
              f"{t.train_label[i]} at {t['clock'][i]} from {names[hub]}. Typically {ui.mins(typ)} late, and on 1 day in 10 more than {ui.mins(bad)}. "
              f"Cancelled on {len(gone)} day{'s' if len(gone) != 1 else ''}.")
    st.subheader("Every day so far")
    fig = go.Figure()
    good, slow = ran[ran.delay < K.ON_TIME], ran[ran.delay >= K.ON_TIME]
    for part, name, col, sym in ((good, "On time", ui.BLUE, "circle"), (slow, "6 or more minutes late", ui.ORANGE, "diamond"), (gone, "Cancelled", ui.RED, "x")):
        if len(part):
            fig.add_trace(go.Scatter(x=part.day, y=part.delay.fillna(0) if name != "Cancelled" else [0] * len(part), name=name, mode="markers",
                                     marker=dict(size=11, color=col, symbol=sym, line=dict(color="#fff", width=1.5)),
                                     customdata=part.reason.fillna("no reason given"),
                                     hovertemplate="%{x|%a %d %b}<br>" + ("%{y} min late<br>%{customdata}" if name != "Cancelled" else "cancelled<br>%{customdata}") + "<extra></extra>"))
    fig.add_hline(y=6, line=dict(color=ui.MUTED, width=1.5, dash="6px,4px"), annotation_text="Late from 6 min", annotation_position="top left", annotation_font=dict(color=ui.MUTED, size=13), annotation_bgcolor="rgba(255,255,255,.8)")
    ui.layout(fig, height=320, legend=True)
    fig.update_yaxes(title="Minutes late")
    ui.show(fig, key="mytrain", table=h.rename(columns={"day": "Day", "delay": "Minutes late", "status": "Outcome", "platform_plan": "Planned platform", "platform_actual": "Final platform", "reason": "Last reason given"})[
        ["Day", "Outcome", "Minutes late", "Planned platform", "Final platform", "Last reason given"]])
    c = st.columns(3)
    c[0].metric("Usual platform", ran.platform_plan.mode().iloc[0] if len(ran) and ran.platform_plan.notna().any() else "n/a")
    c[1].metric("Platform changed", f"{int(ran.platform_changed.sum())} of {len(ran)} days")
    c[2].metric("60 or more minutes late", f"{int((ran.delay >= 60).sum())} of {len(ran)} days",
                help="From 60 minutes late at your destination you can claim 25% of the fare, from 120 minutes 50%.")

else:
    f = ui.filters()
    c = st.columns(3)
    before = c[0].select_slider("Minutes until departure", [60, 30, 15, 5], ui.keep("before", 30))
    shown = c[1].slider("Delay on the display", 0, 60, ui.keep("shown", 5), format="+%d min")
    ui.remember("before", before)
    ui.remember("shown", shown)
    r = K.forecast_given(con, f, shown, before)
    if r.trains < K.MIN_N:
        st.info("Too few cases like this so far. Try a smaller delay or a longer period.")
    else:
        ui.answer(f"+{shown} on the display usually ends as +{r.typical:.0f}",
                  f"Looking {before} minutes ahead, 1 time in 10 it ended at +{r.bad:.0f} or more. Do not stroll in late: "
                  f"1 time in 10 it left at +{max(r.good, 0):.0f} or less. Based on {int(r.trains):,} trains.")
    q = K.forecast_quality(con, f)
    if len(q):
        st.subheader("How much later trains leave than the display said")
        st.caption("Average minutes that were still to come, by how early you looked.")
        ui.show(ui.bars([f"{int(m)} min before" for m in q.minutes_before], list(q.drift), [f"{v:+.1f} min" for v in q.drift], color=ui.ORANGE,
                        hover=[f"{v:+.1f} min on average<br>5+ min worse for {ui.pct(w)} of {int(n):,} trains" for v, w, n in zip(q.drift, q.much_later, q.trains)]),
                key="fc", table=q.assign(**{"Within 2 minutes": q.within2.map(ui.pct), "5+ minutes worse": q.much_later.map(ui.pct), "Average error": q.drift.map(lambda v: ui.mins(v, True))})[
                    ["minutes_before", "Average error", "Within 2 minutes", "5+ minutes worse", "trains"]].rename(columns={"minutes_before": "Minutes before", "trains": "Trains"}))
