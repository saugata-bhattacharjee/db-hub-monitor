import json

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from core import kpis as K
from core.db import PUBLISHED, ROOT
from views import ui

con, meta = ui.data()
names = ui.hub_names(con)
u = con.execute("SELECT avg(CASE WHEN arr_status='unknown' THEN 1.0 ELSE 0 END) FROM fact_stop WHERE arr_status<>'none'").fetchone()[0]
checks = pd.DataFrame(meta["checks"])
ok = int(checks.ok.sum())
ui.top(f"{ok} of {len(checks)} quality checks passed" if ok < len(checks) else f"All {len(checks)} quality checks passed",
       f"Before the app shows a new day, the nightly build tests it. If a critical test fails, the old version stays online. "
       f"{u:.1%} of planned arrivals have no confirmed time. They are shown as unknown and never counted as on time.")

if meta["blocked"]:
    b = json.loads((PUBLISHED / meta["mode"] / "BLOCKED.json").read_text(encoding="utf-8"))
    st.error("The latest build was stopped: " + "; ".join(c["name"] + " (" + c["detail"] + ")" for c in b["checks"] if c["critical"] and not c["ok"]))

st.dataframe(pd.DataFrame({"Result": ["Passed" if o else "Failed" if c else "Look at this" for o, c in zip(checks.ok, checks.critical)], "Check": checks.name, "Detail": checks.detail,
                           "If it fails": ["Nothing is published" if c else "Published with a warning" for c in checks.critical]}), hide_index=True, width="stretch")

st.subheader("Was the collector watching?")
st.caption("Share of the expected checks that succeeded, per station and day. A pale cell means a gap in the data, not a quiet day.")
d = con.execute("SELECT hub_id, day, avg(coverage) AS c FROM fact_coverage GROUP BY ALL").df()
p = d.pivot(index="hub_id", columns="day", values="c").reindex(list(names))
fig = go.Figure(go.Heatmap(z=p.values, x=[f"{x:%d %b}" for x in p.columns], y=[names[i] for i in p.index], colorscale=[[0, "#fdebe1"], [.5, "#b6d5f8"], [1, "#257de0"]], zmin=0, zmax=1, xgap=2, ygap=2,
                           hovertemplate="%{y}, %{x}<br>%{z:.0%} of checks succeeded<extra></extra>", colorbar=dict(thickness=10, outlinewidth=0, tickformat=".0%")))
ui.layout(fig, height=440)
fig.update_yaxes(autorange="reversed", showgrid=False, tickfont=dict(color=ui.INK))
fig.update_xaxes(showgrid=False, type="category")
ui.show(fig, key="cov", table=p.rename(index=names).map(ui.pct).reset_index().rename(columns={"hub_id": "Station", **{c: f"{c:%d %b}" for c in p.columns}}))

st.subheader("Does it match DB's own figures?")
if meta["simulated"]:
    ref = pd.read_csv(ROOT / "reference" / "db_official_punctuality.csv").tail(6)
    st.markdown("With real data, this section puts our official-style figure next to the one DB publishes each month. Simulated numbers are not compared with real ones. DB's published values so far:")
    st.dataframe(ref, hide_index=True, width="stretch", column_config={"month": "Month", **{k: st.column_config.NumberColumn(v, format="%.1f%%") for k, v in
                 {"long_distance": "Long-distance", "regional": "Regional", "all_passenger": "All DB passenger trains"}.items()}})
else:
    m = K.official_comparison(con, ROOT / "reference" / "db_official_punctuality.csv")
    st.dataframe(m.assign(diff=m.ours - m.db), hide_index=True, width="stretch", column_config={"month": "Month", "train_group": "Trains", "days": "Days we have",
                 **{k: st.column_config.NumberColumn(v, format=x) for k, v, x in (("ours", "Ours", "%.1f%%"), ("db", "Published by DB", "%.1f%%"), ("diff", "Difference in points", "%+.1f"))}})
    st.caption("A difference is expected: DB counts every station in its network and only its own trains. We watch 16 busy ones, with all operators. The two should move in the same direction. "
               "Add new months to reference/db_official_punctuality.csv when DB publishes them.")

st.subheader("What each figure means")
rows = "\n".join(f"| **{k['name']}** | {k['numerator']} | {k['denominator']} | {k['owner']} | {k['action']} |" for k in K.KPIS.values())
st.markdown("| Figure | Counted | Out of | Who uses it | What a change triggers |\n|---|---|---|---|---|\n" + rows)

l, r = st.columns(2, gap="medium")
with l:
    st.subheader("What this data cannot tell you")
    st.markdown("""
- **The true cause of a delay.** DB's internal records of causes are not public. Reason messages are only a hint.
- **The exact second a train arrived.** The time is the last value in the live feed around the arrival, in whole minutes.
- **What happens between monitored stations.** Time lost anywhere on a stretch counts for the whole stretch.
- **How many people were affected.** Every train counts the same, full or empty.
- **Seasons.** A few weeks of winter data say nothing about summer.
""")
with r:
    st.subheader("Sources")
    st.markdown(f"""
- **Trains, delays, platforms, cancellations, reasons:** Deutsche Bahn AG, [Timetables API](https://developers.deutschebahn.com/db-api-marketplace/apis/product/timetables), CC BY 4.0
- **Monthly official punctuality:** [Deutsche Bahn, Pünktlichkeitswerte](https://www.deutschebahn.com/de/konzern/konzernprofil/zahlen_fakten/puenktlichkeitswerte-6878476)
- **DB leaves cancelled trains out of its punctuality figure:** [Statista, 2025](https://de.statista.com/statistik/daten/studie/921374/umfrage/puenktlichkeit-der-fernverkehrszuege-der-deutschen-bahn)
- **Texts for the reason codes:** the API sends only numbers. The wording follows the open-source project Travel::Status::DE::IRIS, translated and grouped by us.

{"**You are looking at simulated data.** It has the same format but invented content." if meta["simulated"] else f"Every station is checked about every {meta['poll_seconds'] // 60} minutes."}
""")
