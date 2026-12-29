import plotly.graph_objects as go
import streamlit as st

from core import kpis as K
from views import ui

con, meta = ui.data()
names = ui.hub_names(con)
slot = st.container()
f = ui.filters()
h = K.headline(con, f)
gap = h.official - h.real
with slot:
    ui.top(f"{ui.in_ten(h.real).capitalize()} trains reach these stations on time",
           f"That counts every planned arrival, including the {int(h.cancelled):,} that were cancelled. "
           f"Leaving cancelled trains out, as DB's own statistic does, makes it look {gap * 100:.1f} points better.")

c = ui.tiles(5)
ui.metric(c[0], "real", h.real)
ui.metric(c[1], "official", h.official)
ui.metric(c[2], "avg_late", h.avg_late)
ui.metric(c[3], "cancelled", h.cancelled_rate)
ui.metric(c[4], "claim", h.claim)

hubs = K.by(con, f, "hub")
seg = K.segments(con, f)
left, right = st.columns([1.5, 1], gap="medium")

with left:
    st.subheader("Where trains lose time on the way")
    st.caption("Thicker and darker lines add more delay per train. Click a station to look inside it.")
    pos = {r.hub_id: (r.map_x, r.map_y) for r in con.execute("SELECT * FROM dim_hub").df().itertuples()}
    seg["pair"] = [tuple(sorted(x)) for x in zip(seg.from_hub, seg.to_hub)]
    pair = seg.groupby("pair").agg(trains=("trains", "sum"), total=("total_added", "sum")).reset_index()
    pair["added"] = pair.total / pair.trains
    pair = pair.sort_values("trains", ascending=False).head(26).sort_values("added")
    top = max(pair.added.max(), .5) if len(pair) else 1
    phone = ui.on_phone()
    fig = go.Figure()
    for r in pair.itertuples():
        a, b = r.pair
        s = max(0, r.added) / top
        col = ui.ORANGES[min(5, int(s * 5.99))] if r.added > .1 else "#c9d3dc"
        (x0, y0), (x1, y1) = pos[a], pos[b]
        fig.add_trace(go.Scatter(x=[x0, x1], y=[y0, y1], mode="lines", line=dict(color=col, width=3 + 8 * s), hoverinfo="skip"))
        fig.add_trace(go.Scatter(x=[x0 + (x1 - x0) * t for t in (.35, .5, .65)], y=[y0 + (y1 - y0) * t for t in (.35, .5, .65)],
                                 mode="markers", marker=dict(size=22, opacity=0),
                                 hovertemplate=f"{names[a]} – {names[b]}<br>{r.added:+.1f} min per train<br>{int(r.trains):,} trains<extra></extra>"))
    side = {"DU": "middle left", "D": "middle left", "K": "middle left", "E": "top center", "DO": "bottom center", "KD": "top right",
            "SU": "middle right", "MT": "middle right", "FFLF": "bottom center", "F": "middle right", "S": "middle left",
            "HH": "middle right", "B": "middle right", "H": "bottom right", "N": "middle right", "M": "middle right"}
    order = hubs.reset_index(drop=True)
    short = lambda n: ui.short(n).replace("Köln Messe/", "").replace("Frankfurt Flug", "Flug")
    fig.add_trace(go.Scatter(
        x=[pos[i][0] for i in order.hub_id], y=[pos[i][1] for i in order.hub_id], mode="markers+text",
        marker=dict(size=[17 if t == "hub" else 12 for t in order.tier], color="#12396b", line=dict(color="#fff", width=2.5), opacity=1),
        text=[(f"<b>{short(n)}</b>" if t == "hub" else short(n)) + ("" if phone else f" {ui.pct(v)}") for n, v, t in zip(order.hub_name, order.real, order.tier)],
        textposition=[side.get(i, "middle right") for i in order.hub_id], textfont=dict(color=ui.INK, size=11 if phone else 13.5),
        customdata=[[i, n, ui.pct(a), ui.mins(b), int(k)] for i, n, a, b, k in zip(order.hub_id, order.hub_name, order.real, order.avg_late, order.known)],
        hovertemplate="<b>%{customdata[1]}</b><br>Real punctuality %{customdata[2]}<br>Average lateness %{customdata[3]}<br>%{customdata[4]:,} arrivals<extra></extra>",
        selected=dict(marker=dict(opacity=1)), unselected=dict(marker=dict(opacity=1))))
    ui.layout(fig, height=430 if phone else 560)
    fig.update_xaxes(visible=False, range=[-1.0, 11.4] if phone else [-1.0, 10.9])
    fig.update_yaxes(visible=False, range=[.2, 9.7])
    pick = ui.show(fig, key="map", on_select="rerun", selection_mode="points")
    pts = [p for p in pick.selection.points if p.get("customdata")]
    if pts:
        st.session_state["keep_hub"] = pts[0]["customdata"][0]
        st.switch_page("views/stations.py")

with right:
    st.subheader("Stations, least punctual first")
    st.caption("Real punctuality: arrivals less than 6 minutes late, out of all planned arrivals.")
    o = hubs.sort_values("real").reset_index(drop=True)
    fig = ui.bars(list(o.hub_name), list(o.real), [ui.pct(v) for v in o.real],
                  hover=[f"{ui.pct(v, 1)}: {int(a):,} of {int(b):,} arrivals" for v, a, b in zip(o.real, o.on_time, o.known)])
    fig.update_layout(height=560)
    ui.show(fig, key="rank")

st.subheader("Day by day")
d = K.by(con, f, "day")
fig = go.Figure(go.Scatter(x=d.day, y=d.real, mode="lines+markers", line=dict(color=ui.BLUE, width=2), marker=dict(size=8, line=dict(color="#fff", width=2)),
                           customdata=list(zip(d.known, d.cancelled)), hovertemplate="%{x|%a %d %b}<br>%{y:.0%} on time<br>%{customdata[0]:,} arrivals, %{customdata[1]} cancelled<extra></extra>"))
ui.layout(fig, height=250)
lo = max(0, (d.real.min() // .1) * .1 - .1) if len(d) else 0
fig.update_yaxes(tickformat=".0%", range=[lo, 1])
fig.add_hline(y=h.real, line=dict(color=ui.MUTED, width=1.5, dash="6px,4px"), annotation_text=f"Average {ui.pct(h.real)}",
              annotation_position="top left", annotation_font=dict(color=ui.MUTED, size=13), annotation_bgcolor="rgba(255,255,255,.8)")
ui.show(fig, key="days", table=d.assign(**{"Real punctuality": d.real.map(ui.pct)})[["day", "planned", "on_time", "cancelled", "unknown", "Real punctuality"]])
low = d.loc[d.unknown_rate.idxmax()] if len(d) else None
if low is not None and low.unknown_rate > .1:
    st.caption(f"On {low.day:%d %b}, {low.unknown_rate:.0%} of arrivals have no confirmed time because collecting was interrupted. "
               "They are left out here, not counted as on time.")
