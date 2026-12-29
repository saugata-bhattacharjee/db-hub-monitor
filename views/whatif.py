import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from core import kpis as K
from views import ui

con, meta = ui.data()
names = ui.hub_names(con)
slot = st.container()
f = ui.filters()
s = K.segments(con, f)
if s.empty:
    with slot:
        ui.top("What if the timetable had more room?")
    st.info("Not enough trains between stations yet. This page needs at least 30 trains per stretch.")
    st.stop()
opts = list(zip(s.from_hub, s.to_hub))
c = st.columns([1.6, 1.6, 1.2])
cur = ui.keep("stretch", opts[0])
pair = ui.remember("stretch", c[0].selectbox("Stretch", opts, index=opts.index(cur) if cur in opts else 0, format_func=lambda p: f"{names[p[0]]} to {names[p[1]]}",
                                             help="Sorted by minutes lost per train, worst first."))
buf = ui.remember("buf", c[1].slider("Extra minutes in the timetable", 0, 10, ui.keep("buf", 2)))
a, b = pair
curve = pd.DataFrame([dict(buffer=i, **K.buffer_effect(con, f, a, b, i)) for i in range(11)])
r = curve.iloc[buf]
if not r.trains:
    with slot:
        ui.top("What if the timetable had more room?")
    st.info("No confirmed arrivals on this stretch in the selection.")
    st.stop()
before, after = r.ok_before / r.trains, r.ok_after / r.trains
planned = buf * r.trains
with slot:
    if buf:
        ui.top(f"{buf} more minute{'s' if buf > 1 else ''} would lift punctuality at {names[b]} from {before:.0%} to {after:.0%}",
               f"That is for trains coming from {names[a]}. Every recorded trip was replayed with the extra time.")
    else:
        ui.top("What if the timetable had more room?", "Move the slider to add minutes between two stations.")

c = ui.tiles(4)
c[0].metric("On time now", f"{before:.1%}", help=f"{int(r.ok_before):,} of {int(r.trains):,} trains")
c[1].metric(f"With {buf} extra", f"{after:.1%}", delta=f"{(after - before) * 100:+.1f} points", help=f"{int(r.ok_after):,} of {int(r.trains):,} trains")
c[2].metric("Late minutes won back", f"{int(r.won_back):,}", help=f"Out of {int(planned):,} minutes added to the timetable of all {int(r.trains):,} trains together.")
c[3].metric("Added time not needed", ui.pct(1 - r.won_back / planned) if planned else "n/a", help="The price: punctual trains are scheduled to take longer too, and wait.")

st.subheader("How much is enough?")
gain = curve.ok_after.diff().fillna(0) / r.trains * 100
use = curve.won_back / (curve.buffer * curve.trains).where(curve.buffer > 0)
half = [int(i) for i in curve.buffer[1:] if use[i] >= .5]
st.caption("Share of trains on time, by minutes added to the timetable. " + (
    f"Up to {max(half)} extra minute{'s' if max(half) > 1 else ''}, late trains use at least half of the added time. The rest is waiting time for punctual ones."
    if half else "Even with 1 extra minute, more than half of the added time is not needed, because most trains are punctual here."))
y = curve.ok_after / curve.trains
fig = go.Figure(go.Scatter(x=curve.buffer, y=y, mode="lines+markers", line=dict(color=ui.BLUE, width=2), marker=dict(size=8, line=dict(color="#fff", width=2)),
                           customdata=gain, hovertemplate="+%{x} min<br>%{y:.0%} on time<br>last minute brought %{customdata:.1f} points<extra></extra>"))
fig.add_trace(go.Scatter(x=[buf], y=[after], mode="markers+text", marker=dict(size=14, color=ui.ORANGE, line=dict(color="#fff", width=2)), text=[f"{after:.0%}"],
                         textposition="top center", textfont=dict(color=ui.INK), hoverinfo="skip"))
ui.layout(fig, height=320)
fig.update_xaxes(title="Extra minutes", dtick=1)
fig.update_yaxes(tickformat=".0%", range=[max(0, y.min() - .1), 1.04])
ui.show(fig, key="curve", table=pd.DataFrame({"Extra minutes": curve.buffer, "On time": y.map(ui.pct), "Points gained by this minute": gain.round(1), "Late minutes won back": curve.won_back.astype(int), "Minutes added for all trains": (curve.buffer * curve.trains).astype(int), "Added time not needed": (1 - use).map(ui.pct)}))

st.subheader("What this leaves out")
st.markdown("""
- A late train is assumed to use the whole buffer. In practice a full track ahead can stop it from catching up, so read this as the best case.
- Only the arrival at the next station is counted. Later stations on the same trip may gain as well.
- Longer journey times occupy the track for longer. The data cannot show what that does to other trains.
""")
