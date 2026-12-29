"""Shared look, filters and small building blocks."""
from datetime import date, timedelta

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from core import db
from core.kpis import KPIS, MIN_N, wilson

BLUE, ORANGE, INK, MUTED, GRID, SURFACE = "#257de0", "#f47230", "#14212e", "#5a6874", "#e3e9ef", "#ffffff"
RED = "#c22f35"
BLUES = ["#e4effc", "#b6d5f8", "#84b9f3", "#519ced", "#257de0", "#1b64be", "#0f4a96"]
ORANGES = ["#fdebe1", "#fbcdb3", "#f8a97e", "#f47230", "#cf5312", "#9c3c0a"]
DAY = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def style():
    st.html("""<style>
    .block-container {padding-top: 2.6rem; padding-bottom: 3rem; max-width: 1240px;}
    h1 {padding-top: .2rem !important; font-size: 2.15rem !important; line-height: 1.15 !important; letter-spacing: -.005em; padding-bottom: .1rem !important; max-width: 24em; text-wrap: balance;}
    h2 {font-size: 1.4rem !important; padding-top: 1.1rem !important;}
    h3 {font-size: 1.12rem !important;}
    p, li {max-width: 46em;}
    [data-testid="stMetric"] {background: #fff; border: 1px solid #d5dde5; border-radius: 6px; padding: .75rem .95rem; height: 100%;}
    [data-testid="stMetricLabel"] p {font-size: .95rem; color: #5a6874;}
    [data-testid="stMetricValue"] {font-weight: 600; font-size: 1.75rem;}
    .sim {background: #fff4d6; border-left: 5px solid #f2a600; padding: .55rem .9rem; border-radius: 4px; margin-bottom: 1rem; font-size: .98rem;}
    .answer {background: #12396b; color: #fff; border-radius: 6px; padding: 1.15rem 1.35rem; margin: .4rem 0 1rem;}
    .answer .big {font-family: "Barlow Semi Condensed", sans-serif; font-weight: 600; font-size: 1.7rem; line-height: 1.2; text-wrap: balance;}
    .answer .small {margin-top: .45rem; font-size: 1.02rem; color: #dbe7f6; max-width: 48em;}
    [data-testid="stCaptionContainer"] p {color: #5a6874; font-size: .95rem; margin-bottom: .3rem;}
    [data-testid="stCaptionContainer"] {opacity: 1; color: #5a6874;}
    [class*="st-key-card_"] {background: #fff;}
    [data-testid="stSidebarHeader"]::before {content: "Verspätungsradar"; font-family: "Barlow Semi Condensed", sans-serif; font-weight: 600; font-size: 1.45rem; color: #fff;}
    [data-testid="stSidebarHeader"] {align-items: center;}
    [data-testid="stMarkdownContainer"] table {font-size: .95rem; background: #fff;}
    .foot {color: #5a6874; font-size: .9rem; border-top: 1px solid #d5dde5; margin-top: 2.2rem; padding-top: .8rem;}
    [data-testid="stSidebarNav"] span {font-size: 1rem;}
    [data-testid="stButton"] button p {white-space: normal; line-height: 1.25;}
    @media (max-width: 640px) {[class*="st-key-tiles"] [data-testid="stHorizontalBlock"] {gap: .6rem;} [class*="st-key-tiles"] [data-testid="stColumn"] {min-width: calc(50% - .4rem) !important; flex: 1 1 calc(50% - .4rem) !important;} .sim {margin-top: 1.6rem;} h1 {font-size: 1.65rem !important;} .answer .big {font-size: 1.35rem;} .block-container {padding-left: 1rem; padding-right: 1rem;}}
    </style>""")


def _stamp(mode):
    return (db.PUBLISHED / mode / "meta.json").stat().st_mtime


@st.cache_resource(show_spinner="Loading the data…")
def _load(mode, stamp):
    return db.load(mode)


def data():
    """(connection, meta) for the chosen data set. A new nightly build is picked up by itself."""
    modes = db.available_modes()
    if not modes:
        st.error("There is no published data yet. Run `python -m pipeline.demo` and then "
                 "`python -m pipeline.build demo`, or see SETUP_AZURE.md for real data.")
        st.stop()
    mode = st.session_state.get("mode") or modes[0]
    mode = mode if mode in modes else modes[0]
    con, meta = _load(mode, _stamp(mode))
    return con.cursor(), meta


def hub_names(con):
    return dict(con.execute("SELECT hub_id, hub_name FROM dim_hub ORDER BY tier DESC, hub_name").fetchall())


def sidebar():
    con, meta = data()
    with st.sidebar:
        modes = db.available_modes()
        if len(modes) > 1:
            pick = st.radio("Data", ["Collected", "Simulated"], horizontal=True,
                            index=1 if meta["simulated"] else 0, key="mode_pick")
            new = "live" if pick == "Collected" else "demo"
            if new != meta["mode"]:
                st.session_state["mode"] = new
                for k in [k for k in st.session_state if str(k).startswith("keep_")]:
                    del st.session_state[k]
                st.rerun()
        a, b = date.fromisoformat(meta["first_day"]), date.fromisoformat(meta["last_day"])
        st.markdown(f"**{'Simulated' if meta['simulated'] else 'Collected'} data**  \n"
                    f"{a:%d %b} to {b:%d %b %Y}, {meta['stops']:,} train stops")


def top(title, sub=None):
    _, meta = data()
    if meta["simulated"]:
        st.html('<div class="sim"><b>Simulated data.</b> These numbers are invented to build and test the app. '
                'They say nothing about Deutsche Bahn.</div>')
    if meta["blocked"]:
        st.warning("The latest nightly build failed a quality check, so you are seeing the last good version. "
                   "Details are under Data and definitions.")
    st.title(title)
    if sub:
        st.markdown(sub)


def keep(key, default):
    """Widgets forget their value when you change page. This remembers it."""
    return st.session_state.setdefault("keep_" + key, default)


def remember(key, value):
    st.session_state["keep_" + key] = value
    return value


def filters(hub=None, group=True):
    """The one filter row above everything it affects."""
    _, meta = data()
    a, b = date.fromisoformat(meta["first_day"]), date.fromisoformat(meta["last_day"])
    n = (b - a).days + 1
    spans = {"All days so far": n, "Last 7 days": 7, "Last 14 days": 14, "Last 28 days": 28}
    spans = {k: v for k, v in spans.items() if v < n or k == "All days so far"}
    cols = st.columns([1.3, 1.3, 1.3, 2])
    names = list(spans)
    p = cols[0].selectbox("Period", names, index=names.index(keep("period", names[0])) if keep("period", names[0]) in names else 0)
    g = "All trains"
    if group:
        opts = ["All trains", "Long-distance", "Regional", "S-Bahn"]
        con, _ = data()
        have = [r[0] for r in con.execute("SELECT DISTINCT train_group FROM fact_stop").fetchall()]
        opts = [o for o in opts if o == "All trains" or o in have]
        g = cols[1].selectbox("Trains", opts, index=opts.index(keep("group", "All trains")) if keep("group", "All trains") in opts else 0)
        remember("group", g)
    d_opts = ["All days", "Weekdays", "Weekends"]
    d = cols[2 if group else 1].selectbox("Days", d_opts, index=d_opts.index(keep("days", "All days")))
    remember("period", p)
    remember("days", d)
    return db.Filters(max(a, b - timedelta(days=spans[p] - 1)), b, g, d, hub)


def short(name):
    return name.replace(" Hbf", "").replace(" (Main)", "")


def pct(v, digits=0):
    return "n/a" if v is None or pd.isna(v) else f"{v:.{digits}%}"


def mins(v, sign=False):
    return "n/a" if v is None or pd.isna(v) else f"{v:+.1f} min" if sign else f"{v:.1f} min"


def tiles(n):
    """A row of figures that becomes two per row on a phone."""
    return st.container(key=f"tiles_{n}").columns(n)


def on_phone():
    try:
        return "Mobi" in (st.context.headers.get("User-Agent") or "")
    except Exception:
        return False


def metric(col, kpi, value, note=None):
    k = KPIS[kpi]
    v = pct(value, 1 if value is not None and value < .1 else 0) if k["unit"] == "%" else mins(value, kpi == "added")
    col.metric(k["tile"], v, help=f"{k['question']}\n\n**{k['numerator']}** divided by **{k['denominator'][0].lower() + k['denominator'][1:]}**.")
    if note:
        col.caption(note)


def answer(big, small=""):
    st.html(f'<div class="answer"><div class="big">{big}</div><div class="small">{small}</div></div>')


def in_ten(p):
    """0.72 -> '7 in 10'"""
    n = round(p * 10)
    return "almost all" if p >= .95 else "almost none" if p < .05 else f"{n} in 10"


def layout(fig, height=320, legend=False, left=8):
    fig.update_layout(
        height=height, margin=dict(l=left, r=12, t=30 if legend else 10, b=8), paper_bgcolor=SURFACE, plot_bgcolor=SURFACE,
        font=dict(family="Barlow, sans-serif", size=14, color=MUTED), showlegend=legend, bargap=.38,
        legend=dict(orientation="h", y=1.02, yanchor="bottom", x=0, font=dict(color=INK), itemclick=False),
        hoverlabel=dict(bgcolor=INK, font=dict(family="Barlow, sans-serif", size=14, color="#fff"), bordercolor=INK),
        dragmode=False)
    fig.update_xaxes(gridcolor=GRID, zeroline=False, linecolor=GRID, automargin=True, title_font=dict(size=14))
    fig.update_yaxes(gridcolor=GRID, zeroline=False, linecolor=GRID, automargin=True, title_font=dict(size=14))
    return fig


def show(fig, table=None, key=None, **kw):
    """A chart in a white card, with its numbers one click away."""
    fig.update_xaxes(title_font=dict(size=14, color=MUTED))
    fig.update_yaxes(title_font=dict(size=14, color=MUTED))
    with st.container(border=True, key=f"card_{key}"):
        out = st.plotly_chart(fig, width="stretch", theme=None, key=key, config={"displayModeBar": False}, **kw)
        if table is not None:
            with st.expander("Show the numbers"):
                st.dataframe(table, hide_index=True, width="stretch")
    return out


def bars(labels, values, texts, color=BLUE, hover=None, highlight=None, title=None):
    """Ranked horizontal bars, one colour. `highlight` keeps one bar strong and greys the rest."""
    colors = [color if highlight is None or i in highlight else "#c3ced8" for i in range(len(labels))]
    fig = go.Figure(go.Bar(y=labels, x=values, orientation="h", marker=dict(color=colors, cornerradius=4), width=.62,
                           text=texts, textposition="outside", textfont=dict(color=INK), cliponaxis=False,
                           customdata=hover or texts, hovertemplate="%{y}<br>%{customdata}<extra></extra>"))
    layout(fig, height=60 + 31 * len(labels))
    fig.update_yaxes(autorange="reversed", showgrid=False, tickfont=dict(color=INK))
    lo, hi = min(0, min(values)), max(0, max(values))
    fig.update_xaxes(showticklabels=False, showgrid=False, range=[lo * 1.25, hi * 1.18 or 1], title=title)
    return fig


def heat(df, value, fmt, scale, hover_name, zmin=None, zmax=None):
    """Weekday x hour grid. Cells with too few trains stay empty instead of shouting."""
    p = df.pivot(index="weekday", columns="hour", values=value).reindex(index=range(1, 8), columns=range(5, 24))
    n = df.pivot(index="weekday", columns="hour", values="n").reindex(index=range(1, 8), columns=range(5, 24)).fillna(0)
    p = p.where(n >= 15)
    text = [[f"{DAY[i]}, {h:02d}:00 to {h + 1:02d}:00<br>{hover_name} {fmt(p.iloc[i, j])}<br>{int(n.iloc[i, j])} trains"
             if n.iloc[i, j] >= 15 else f"{DAY[i]}, {h:02d}:00<br>too few trains ({int(n.iloc[i, j])})"
             for j, h in enumerate(p.columns)] for i in range(7)]
    fig = go.Figure(go.Heatmap(z=p.values, x=[f"{h:02d}" for h in p.columns], y=DAY, colorscale=[[i / (len(scale) - 1), c] for i, c in enumerate(scale)],
                               zmin=zmin, zmax=zmax, xgap=2, ygap=2, text=text, hovertemplate="%{text}<extra></extra>",
                               colorbar=dict(thickness=10, outlinewidth=0, len=.9, tickformat=".0%" if fmt is pct else None)))
    layout(fig, height=290)
    fig.update_yaxes(autorange="reversed", showgrid=False, tickfont=dict(color=INK))
    fig.update_xaxes(showgrid=False, title="Hour of day", type="category")
    return fig


def few(n):
    if n < MIN_N:
        st.info(f"Only {int(n)} trains match. With fewer than {MIN_N}, treat this as a hint, not a result.")
        return True
    return False


def footer():
    _, meta = data()
    src = ("Simulated data in the format of the DB Timetables API." if meta["simulated"] else
           "Data: Deutsche Bahn AG, Timetables API, CC BY 4.0. Own calculation.")
    st.html(f'<div class="foot">{src} Built {meta["built_at"]}. Student project, not affiliated with Deutsche Bahn.</div>')
