# Verspätungsradar

Where do German trains lose time, and which train should I take? A business intelligence project on 16 stations: the nine busiest main stations plus the Rhine-Ruhr and Köln–Frankfurt corridors. All train data comes from Deutsche Bahn's official open Timetables API.

**Start here**

| I want to | Do this |
|---|---|
| see the app now | double-click `start_app.command` (Mac), or `streamlit run app.py` |
| collect real data | follow [SETUP.md](SETUP.md), about 45 minutes, once |
| explain the project | read [docs/project_brief.md](docs/project_brief.md) |

Until real data arrives, the app runs on **simulated data** and says so on every page. Simulated and collected data never mix.

## How it works

```
Azure server (always on)          GitHub (every night)              Streamlit (always online)
collector.py                      nightly-build                     app.py
checks 16 stations      04:30     checks the files,       new       shows only published,
every 2 minutes       ───────►    builds the star schema, ──────►   checked data
                       one file   publishes if all        version
                       per day    critical checks pass
```

Before the presentation nothing special has to be synced: `git pull` brings the latest data to your laptop.

## What is in the folder

| Folder | Content |
|---|---|
| `collector/` | the program on the server. Standard Python only, nothing to install |
| `azure/` | `setup.sh` creates the server, `manage.sh` looks after it |
| `pipeline/` | `build.py` turns day files into the star schema, `demo.py` makes the simulated data |
| `core/` | `kpis.py` holds every definition and calculation, `ask.py` reads questions |
| `views/` | the pages of the app |
| `reference/` | DB's official monthly figures and the texts for delay reasons |
| `data/` | `live/raw` from the server, `published` for the app |
| `tests/` | run with `pip install pytest` and `python -m pytest` |

## Useful commands

```bash
python -m pipeline.build live             # rebuild from collected data
python -m pipeline.build live --powerbi   # also write CSV tables for Power BI to data/powerbi
bash azure/manage.sh status               # in Azure Cloud Shell: is it collecting?
```

Data: Deutsche Bahn AG, Timetables API, CC BY 4.0. Student project, not affiliated with Deutsche Bahn.
