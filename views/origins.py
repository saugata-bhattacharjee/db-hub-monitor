import plotly.graph_objects as go
import streamlit as st

from core import kpis as K
from views import ui

con, meta = ui.data()
names = ui.hub_names(con)
slot = st.container()
f = ui.filters()
s = K.segments(con, f)
hubs = K.by(con, f, "hub").query("through_trains >= 30").sort_values("added", ascending=False)
if s.empty or hubs.empty:
    with slot:
        ui.top("Where delay starts")
    st.info("Not enough trains between stations yet. This page needs at least 30 trains per stretch.")
    st.stop()
with slot:
    ui.top(f"Trains lose most on the way from {s.from_name[0]} to {s.to_name[0]}",
           f"{s.added[0]:.1f} minutes per train on that stretch. Among stations, {hubs.hub_name.iloc[0]} adds most, with {hubs.added.iloc[0]:.1f} minutes. "
           "Delay a train already carried when it entered is not counted against a stretch or station.")

l, r = st.columns(2, gap="medium")
with l:
    st.subheader("On the way")
    st.caption("Minutes added per train between two stations, top 10")
    t = s.head(10)
    ui.show(ui.bars([f"{ui.short(a)} to {ui.short(b)}" for a, b in zip(t.from_name, t.to_name)], list(t.added), [f"{v:+.1f}" for v in t.added], color=ui.ORANGE,
                    hover=[f"{int(n):,} trains, {ui.pct(p)} of them lost time<br>{m:.0f} min planned" for n, p, m in zip(t.trains, t.share_losing, t.plan_minutes)]),
            key="seg", table=s.assign(Added=s.added.round(1), Total=s.total_added.astype(int), Losing=s.share_losing.map(ui.pct))[["from_name", "to_name", "Added", "Losing", "Total", "trains"]].rename(
                columns={"from_name": "From", "to_name": "To", "Added": "Minutes per train", "Losing": "Trains that lost time", "Total": "Minutes in total", "trains": "Trains"}))
with r:
    st.subheader("In the station")
    st.caption("Minutes added per train between arriving and leaving")
    ui.show(ui.bars(list(hubs.hub_name.head(10)), list(hubs.added.head(10)), [f"{v:+.1f}" for v in hubs.added.head(10)], color=ui.ORANGE,
                    hover=[f"{int(n):,} continuing trains" for n in hubs.through_trains.head(10)]),
            key="st", table=hubs.assign(Added=hubs.added.round(1))[["hub_name", "Added", "through_trains"]].rename(columns={"hub_name": "Station", "Added": "Minutes per train", "through_trains": "Trains"}))

st.subheader("Follow a route")
st.caption("Average lateness of the same trains as they travel. A step up between two stations is lost on the way, a step up at a station is lost while standing.")
c = st.columns([1, 1, 2])
ids = list(names)
cur = ui.keep("ra", "DO")
a = ui.remember("ra", c[0].selectbox("From", ids, index=ids.index(cur) if cur in ids else 0, format_func=names.get, key="w_ra"))
dest = K.destinations(con, a)
if not dest:
    st.info("No direct trains from here to another monitored station.")
    st.stop()
cur = ui.keep("rb", "F")
b = ui.remember("rb", c[1].selectbox("To", dest, index=dest.index(cur) if cur in dest else 0, format_func=names.get, key="w_rb"))
d = K.route_profile(con, f, a, b)
if d.empty or d.trips.max() < 10:
    st.info("Too few trains ran this route in the selected period.")
else:
    x, y, txt = [], [], []
    for i, r in enumerate(d.itertuples()):
        if i and r.late_in == r.late_in:
            x, y, txt = x + [i - .12], y + [r.late_in], txt + [f"Arrives at {names[r.hub_id]}"]
        if i < len(d) - 1 and r.late_out == r.late_out:
            x, y, txt = x + [i + .12], y + [r.late_out], txt + [f"Leaves {names[r.hub_id]}"]
    fig = go.Figure(go.Scatter(x=x, y=y, mode="lines+markers", line=dict(color=ui.ORANGE, width=2), marker=dict(size=9, line=dict(color="#fff", width=2)),
                               customdata=txt, hovertemplate="%{customdata}<br>%{y:.1f} min late<extra></extra>"))
    ui.layout(fig, height=330)
    fig.update_xaxes(tickvals=list(range(len(d))), ticktext=[ui.short(names[h]).replace(" ", "<br>") for h in d.hub_id], tickangle=0, showgrid=True, tickfont=dict(color=ui.INK, size=13), range=[-.4, len(d) - .6])
    fig.update_yaxes(title="Average minutes late", rangemode="tozero")
    ui.show(fig, key="route", table=d.assign(Station=d.hub_id.map(names), In=d.late_in.round(1), Out=d.late_out.round(1))[["Station", "In", "Out", "trips"]].rename(columns={"In": "Late on arrival", "Out": "Late on departure", "trips": "Trains"}))
