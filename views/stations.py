import plotly.graph_objects as go
import streamlit as st

from core import kpis as K
from views import ui

con, meta = ui.data()
names = ui.hub_names(con)
ids = list(names)
slot = st.container()
c = st.columns([1.3, 3.9], vertical_alignment="bottom")
cur = ui.keep("hub", "K")
hub = ui.remember("hub", c[0].selectbox("Station", ids, index=ids.index(cur) if cur in ids else 0, format_func=names.get))
with c[1]:
    f = ui.filters(hub)
h, bal = K.headline(con, f), K.hub_balance(con, f)
name = names[hub]
with slot:
    if len(bal) and bal.trains.iloc[0] >= K.MIN_N:
        b = bal.iloc[0]
        if b.added > .3:
            share = b.added / b.late_out if b.late_out > 0 else 0
            head = f"{name} makes trains {b.added:.1f} minutes later"
            sub = (f"Trains that continue arrive {b.late_in:.1f} minutes late on average and leave {b.late_out:.1f} minutes late. "
                   f"So about {share:.0%} of the lateness on departure starts here and the rest was brought in.")
        elif b.added < -.1:
            head = f"{name} wins back time"
            sub = f"Trains that continue arrive {b.late_in:.1f} minutes late on average and leave {b.late_out:.1f} minutes late."
        else:
            head = f"{name} passes delay on, but adds almost none"
            sub = f"Trains that continue arrive {b.late_in:.1f} minutes late on average and leave {b.late_out:.1f} minutes late."
    else:
        head, sub = name, "Too few continuing trains in this selection to say whether delay starts here."
    ui.top(head, sub)
if ui.few(h.known):
    st.stop()

c = ui.tiles(5)
for col, k, v in zip(c, ("real", "avg_late", "added", "cancelled", "platform"), (h.real, h.avg_late, h.added, h.cancelled_rate, h.platform)):
    ui.metric(col, k, v)

st.subheader("Late already, or late because of this station?")
st.caption("Average minutes late for trains that continue. Where the orange line runs above the blue one, the station adds delay.")
d = K.hub_balance(con, f, "hour")
d = d[d.trains >= 10]
if len(d) >= 3:
    fig = go.Figure()
    for col, lab, color in (("late_in", "When they arrive", ui.BLUE), ("late_out", "When they leave", ui.ORANGE)):
        fig.add_trace(go.Scatter(x=d.hour, y=d[col], name=lab, mode="lines+markers", line=dict(color=color, width=2), marker=dict(size=8, line=dict(color="#fff", width=2)),
                                 hovertemplate="%{y:.1f} min<extra>" + lab + "</extra>"))
    ui.layout(fig, height=330, legend=True)
    fig.update_layout(hovermode="x unified", hoverlabel=dict(bgcolor="#fff", font=dict(color=ui.INK)))
    fig.update_xaxes(title="Hour of day", range=[d.hour.min() - .5, d.hour.max() + .5], tickvals=list(range(4, 25, 2)), ticktext=[f"{x:02d}:00" for x in range(4, 25, 2)])
    fig.update_yaxes(title="Minutes late", rangemode="tozero")
    ui.show(fig, key="bal", table=d.round(1).rename(columns={"hour": "Hour", "trains": "Trains", "late_in": "Late on arrival", "late_out": "Late on departure", "added": "Added here"}))
    top = d.loc[d.added.idxmax()]
    if top.added > .3:
        st.markdown(f"**Worst hour:** {int(top.hour):02d}:00 to {int(top.hour) + 1:02d}:00 adds {top.added:.1f} minutes per train. Look at dwell times and platform changes there first.")
else:
    st.info("Too few continuing trains per hour for this chart.")

l, r = st.columns(2, gap="medium")
with l:
    st.subheader("When to avoid it")
    st.caption("Real punctuality by weekday and hour. Lighter means less reliable. Empty cells have fewer than 15 trains.")
    g = K.by(con, f, "weekday", "hour").assign(n=lambda x: x.known)
    ui.show(ui.heat(g, "real", ui.pct, ui.BLUES, "On time", max(0, g.real[g.n >= 15].min()) if (g.n >= 15).any() else 0, 1), key="heat",
            table=g[g.n >= 15].assign(Day=lambda x: x.weekday.map(lambda i: ui.DAY[i - 1]), OnTime=lambda x: x.real.map(ui.pct))[["Day", "hour", "OnTime", "known"]].rename(columns={"hour": "Hour", "OnTime": "On time", "known": "Trains"}))
with r:
    st.subheader("Does it get worse when it is busy?")
    st.caption("One dot per hour of the day. A rising pattern hints that the station is full.")
    days = max(1, con.execute("SELECT count(DISTINCT day) FROM fact_stop WHERE " + f.where()[0], f.where()[1]).fetchone()[0])
    e = K.by(con, f, "hour").query("through_trains >= 10")
    if len(e) >= 4:
        e = e.assign(load=e.stops_made / days)
        fig = go.Figure(go.Scatter(x=e.load, y=e.added, mode="markers", marker=dict(size=12, color=ui.ORANGE, line=dict(color="#fff", width=2)),
                                   customdata=[f"{int(x):02d}:00 to {int(x) + 1:02d}:00" for x in e.hour], hovertemplate="%{customdata}<br>%{x:.1f} trains per hour<br>%{y:+.1f} min added<extra></extra>"))
        ui.layout(fig, height=290)
        fig.update_xaxes(title="Trains per hour", rangemode="tozero")
        fig.update_yaxes(title="Minutes added per train")
        ui.show(fig, key="load", table=e.assign(Load=e.load.round(1), Added=e.added.round(1))[["hour", "Load", "Added", "through_trains"]].rename(columns={"hour": "Hour", "Load": "Trains per hour", "Added": "Minutes added", "through_trains": "Trains measured"}))
    else:
        st.info("Too few hours with enough trains.")

l, r = st.columns(2, gap="medium")
with l:
    st.subheader("Reasons DB gave")
    st.caption("Stops with a reason message, grouped by theme. Many late trains have no reason, so this is a partial picture.")
    q = K.reasons(con, f)
    if len(q):
        t = q.groupby("theme", as_index=False).stops.sum().sort_values("stops", ascending=False)
        tot = t.stops.sum()
        ui.show(ui.bars(list(t.theme), list(t.stops / tot), [ui.pct(v) for v in t.stops / tot], color=ui.ORANGE, hover=[f"{int(n):,} stops" for n in t.stops]),
                key="reasons", table=q.rename(columns={"theme": "Theme", "reason": "Reason", "stops": "Stops", "late_minutes": "Late minutes"}))
    else:
        st.info("No reason messages in this selection.")
with r:
    st.subheader("Trains to review first")
    st.caption("Least punctual trains with at least 10 runs.")
    t = K.by(con, f, "train").query("known >= 10").sort_values("real").head(12)
    if len(t):
        st.dataframe(t.assign(p=t.real * 100)[["train_label", "p", "avg_late", "cancelled", "known"]], hide_index=True, width="stretch", height=390,
                     column_config={"train_label": st.column_config.TextColumn("Train", width="small"), "p": st.column_config.ProgressColumn("On time", format="%.0f%%", min_value=0, max_value=100, width="small"),
                                    "avg_late": st.column_config.NumberColumn("Avg. late", format="%.1f min", width="small"), "cancelled": st.column_config.NumberColumn("Cancelled", width="small"), "known": st.column_config.NumberColumn("Runs", width="small")})
    else:
        st.info("No train has 10 runs yet.")
