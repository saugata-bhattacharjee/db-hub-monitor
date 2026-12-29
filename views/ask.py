from datetime import date

import streamlit as st

from core import ask as A
from core import kpis as K
from views import ui

con, meta = ui.data()
names = ui.hub_names(con)
ui.top("Ask the data",
       "Ask in plain English. Every answer uses an approved definition and a tested calculation, and shows both.")

EXAMPLES = ["Which station is the least reliable?", "Why are trains late at Köln?", "How late are ICE trains in Frankfurt in the evening?",
            "Which hour is worst in Hamburg?", "Which station had the most cancellations last week?", "Where do trains lose time between stations?"]


def use(x):
    st.session_state["question"] = x


st.text_input("Your question", key="question", placeholder="For example: Which weekday is best in Berlin?")
cols = st.columns(3)
for i, x in enumerate(EXAMPLES):
    cols[i % 3].button(x, on_click=use, args=(x,), width="stretch")
text = st.session_state.get("question", "").strip()
if not text:
    st.stop()

f = ui.db.Filters(date.fromisoformat(meta["first_day"]), date.fromisoformat(meta["last_day"]))
q = A.understand(text, f, f.end)

if not q.kpi:
    st.subheader("What would you like to measure?")
    st.markdown("The question does not say which figure you mean, and guessing would risk a wrong answer. Pick one:")
    pick = st.pills("Figure", list(K.KPIS), format_func=lambda k: K.KPIS[k]["name"], label_visibility="collapsed")
    if not pick:
        st.stop()
    q.kpi = pick
    q.lowest_first = K.KPIS[pick]["better"] == "high"

place = names[q.hub] if q.hub else "all stations"
conditions = ", ".join([place] + q.notes) if q.notes else f"{place}, {q.filters.start:%d %b} to {q.filters.end:%d %b}"

if q.kpi == "why":
    h, bal, rs = K.headline(con, q.filters), K.hub_balance(con, q.filters), K.reasons(con, q.filters)
    if not len(bal) or bal.trains.iloc[0] < K.MIN_N or not len(rs):
        st.info("Too few trains in that selection to say anything about causes.")
        st.stop()
    b = bal.iloc[0]
    t = rs.groupby("theme").stops.sum().sort_values(ascending=False)
    ui.answer(f"At {place}, trains arrive {b.late_in:.1f} minutes late and leave {b.late_out:.1f} minutes late",
              f"So the station adds {b.added:+.1f} minutes on average and the rest was brought in. The most common reason message is "
              f"\"{t.index[0].lower()}\", on {t.iloc[0] / t.sum():.0%} of stops that have one.")
    st.subheader("How this was worked out")
    st.markdown(f"""
1. **Understood as:** the cause of lateness, for {conditions}
2. **Definition used:** *{K.KPIS['added']['name']}*. {K.KPIS['added']['numerator']}, for {K.KPIS['added']['denominator'][0].lower() + K.KPIS['added']['denominator'][1:]}
3. **Calculated from:** {int(b.trains):,} continuing trains and {int(rs.stops.sum()):,} reason messages
4. **Limits:** the data shows where and when delay appears. It cannot prove why. Reason messages are short, set by DB, and missing for many trains.
""")
    ui.show(ui.bars(list(t.index), list(t / t.sum()), [ui.pct(v) for v in t / t.sum()], color=ui.ORANGE, hover=[f"{int(n):,} stops" for n in t]), key="why",
            table=rs.rename(columns={"theme": "Theme", "reason": "Reason", "stops": "Stops", "late_minutes": "Late minutes"}))
elif q.kpi == "segment":
    s = K.segments(con, q.filters.but(hub=None))
    if q.hub:
        s = s[(s.from_hub == q.hub) | (s.to_hub == q.hub)].reset_index(drop=True)
    if s.empty:
        st.info("Too few trains between stations in that selection.")
        st.stop()
    r = s.iloc[0]
    ui.answer(f"Between {r.from_name} and {r.to_name}: {r.added:.1f} minutes per train", f"{int(r.trains):,} trains were measured on that stretch and {r.share_losing:.0%} of them lost time.")
    st.subheader("How this was worked out")
    st.markdown(f"""
1. **Understood as:** minutes lost between stations, for {conditions}
2. **Definition used:** late minutes on arrival at the next station minus late minutes on departure from the last one
3. **Calculated from:** stretches with at least {K.MIN_N} trains, {len(s)} in this selection
4. **Limits:** only stretches between monitored stations are visible. A stop in between is not seen separately.
""")
    st.dataframe(s.head(12).assign(added=s.added.round(1))[["from_name", "to_name", "added", "trains"]], hide_index=True, width="stretch",
                 column_config={"from_name": "From", "to_name": "To", "added": "Minutes per train", "trains": "Trains"})
else:
    if q.kpi in ("real", "official") and st.toggle("Count the way DB does (leave cancelled trains out)", value=q.kpi == "official"):
        q.kpi = "official"
    elif q.kpi == "official":
        q.kpi = "real"
    a = A.answer(con, q, names)
    ui.answer(a["text"], a.get("fraction", ""))
    if "fraction" in a:
        k = a["kpi"]
        skipped = f" {a['skipped']} with too few trains were left out of the ranking." if a.get("skipped") else ""
        st.subheader("How this was worked out")
        st.markdown(f"""
1. **Understood as:** {k['name'].lower()}{' by ' + A.DIM_NAME[q.dim] if q.dim else ''}, for {conditions}
2. **Definition used:** {k['numerator']}, divided by {k['denominator'][0].lower() + k['denominator'][1:]}{'' if k['denominator'].endswith('.') else '.'}
3. **Calculated:** {a['fraction']}{' for the first one in the table' if q.dim else ''}.{skipped}
4. **Limits:** {a['unknown']:.1%} of planned arrivals here have no confirmed time and are not included.
""")
        if a["table"] is not None:
            t = a["table"]
            v = t.columns[1]
            is_pct = k["unit"] == "%"
            st.dataframe(t.assign(**{v: (t[v] * 100).round(1) if is_pct else t[v].round(1)}), hide_index=True, width="stretch",
                         column_config={"what": A.DIM_NAME[q.dim].capitalize(), v: st.column_config.NumberColumn(k["name"], format="%.1f%%" if is_pct else "%.1f min"),
                                        t.columns[2]: "Counted", t.columns[3]: "Out of"})
        with st.expander("Show the calculation as SQL"):
            st.code(a["sql"], language="sql")
