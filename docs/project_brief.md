# Project brief

## The decision

| | |
|---|---|
| **User 1** | Operations lead for the monitored stations |
| **Decision** | Which station, hour or stretch to review first, and whether more buffer in the timetable is worth its price |
| **User 2** | A traveller |
| **Decision** | Which train to take to arrive on time, and how many minutes to plan for a change |
| **Success** | Both can name an action within a minute, together with the evidence and its limits |

**In one sentence:** the project separates delay that a station *creates* from delay it only *passes on*, and counts cancelled trains, which DB's punctuality figure leaves out.

## Star schema

| Table | One row is | Main measures |
|---|---|---|
| `fact_stop` | one train at one station | delay in, delay out, minutes added here, outcome |
| `fact_segment` | one train between two neighbouring monitored stations | minutes added on the way |
| `fact_forecast` | one train at 60, 30, 15 or 5 minutes before departure | delay shown, final delay |
| `fact_coverage` | one station and hour | share of successful checks |
| `dim_hub`, `dim_date`, `dim_reason` | station, day, reason code | |

`fact_stop` links to `dim_hub` by `hub_id`, to `dim_date` by `day` and to `dim_reason` by `reason_code`. `fact_segment` has two roles for the station: `from_hub` and `to_hub`.

## Where the course topics appear

| Slide | Topic | In the project |
|---|---|---|
| 13, 14 | Levels and kinds of decision support | Traveller (operational), stations (tactical), what-if (strategic). Descriptive, diagnostic and a simple look ahead |
| 16 | KPI with numerator, denominator, owner | `core/kpis.py`, shown under "Data and definitions" |
| 16 | Never count unknown as on time | Arrivals without a confirmed time are a separate outcome |
| 17 | Do not average rates | Every rate is a sum divided by a sum |
| 19 | Freshness, comparability, coverage | "Data and definitions" |
| 31, 32, 34 | Transform, load, reconcile, publish | `pipeline/build.py`, nine checks, five of them block publishing |
| 35 | Volume falls although the load finished | Check "No station lost volume on the latest day" |
| 37 to 44 | Grain, facts, dimensions, aggregation | Four facts with separate grains |
| 66 | Clarify, retrieve, calculate, explain | "Ask the data" |

Part 2 (AI agents): a language model can be placed in front of `understand()` in `core/ask.py`. It would choose the calculation, never produce the number.
Part 3 (Power BI): `python -m pipeline.build live --powerbi` writes the same tables as CSV. Power BI Desktop runs only on Windows, so plan for a university computer.

## Limits to say out loud

- "Actual" times are the last value in the live feed around the arrival, in whole minutes.
- Reason messages are a hint. DB's internal records of causes are not public.
- About six weeks of winter data, including the holidays, do not describe a whole year.
- 16 busy stations are not the network, so our figure will differ from DB's.
- The what-if result is a best case: it assumes late trains can use the full buffer.

## Questions for Dr. Djeudeu

1. May the project use its own topic and self-collected open data?
2. Alone or in a team, and how long is the presentation?
3. Is Power BI required for the dashboard, or is a Streamlit app accepted?
4. Must the agent use a language model, and which one may we use?
