"""Loads the published star schema into an in-memory DuckDB. The app never touches raw data."""
import json
from dataclasses import dataclass, replace
from datetime import date
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[1]
PUBLISHED = ROOT / "data" / "published"
FACTS = ("fact_stop", "fact_segment", "fact_forecast", "fact_coverage")
DIMS = ("dim_hub", "dim_date", "dim_reason")


def available_modes():
    return [m for m in ("live", "demo") if (PUBLISHED / m / "meta.json").exists()]


def load(mode):
    folder = PUBLISHED / mode
    con = duckdb.connect()
    for t in FACTS:
        con.execute(f"CREATE TABLE {t} AS SELECT * FROM read_parquet('{folder}/{t}/*.parquet')")
    for t in DIMS:
        con.execute(f"CREATE TABLE {t} AS SELECT * FROM read_parquet('{folder}/{t}.parquet')")
    meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
    meta["blocked"] = (folder / "BLOCKED.json").exists()
    return con, meta


@dataclass(frozen=True)
class Filters:
    """One slice of the data. Every KPI function takes the same one."""
    start: date
    end: date
    group: str = "All trains"
    days: str = "All days"
    hub: str | None = None
    hours: tuple | None = None          # (from, to) inclusive
    weekday: int | None = None

    def where(self, alias="", hub_col="hub_id"):
        a = f"{alias}." if alias else ""
        sql, p = [f"{a}day BETWEEN ? AND ?"], [self.start, self.end]
        if self.group != "All trains":
            sql.append(f"{a}train_group = ?")
            p.append(self.group)
        if self.days == "Weekdays":
            sql.append(f"{a}weekday <= 5")
        elif self.days == "Weekends":
            sql.append(f"{a}weekday >= 6")
        if self.weekday:
            sql.append(f"{a}weekday = ?")
            p.append(self.weekday)
        if self.hours:
            sql.append(f"{a}hour BETWEEN ? AND ?")
            p += list(self.hours)
        if self.hub and hub_col:
            sql.append(f"{a}{hub_col} = ?")
            p.append(self.hub)
        return " AND ".join(sql), p

    def but(self, **kw):
        return replace(self, **kw)
