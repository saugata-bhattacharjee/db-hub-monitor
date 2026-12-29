"""
Ask the data: turns a plain question into one of the approved calculations.

It follows the four steps from the course (Part 1, last content slide):
clarify -> retrieve the approved definition -> calculate with a tested function -> explain.

There is no free-form AI here on purpose: it can only choose from tested functions, so it cannot
invent a number. A language model can later be put in front of `understand()` to read harder
questions, while the calculation stays exactly the same.
"""
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import timedelta

from . import kpis as K

HUB_WORDS = {
    "KD": ["messe/deutz", "messe deutz", "deutz"], "FFLF": ["frankfurt flughafen", "frankfurt airport", "flughafen", "airport"],
    "K": ["koln", "koeln", "cologne"], "HH": ["hamburg"], "B": ["berlin"], "H": ["hannover", "hanover"],
    "DO": ["dortmund"], "E": ["essen"], "DU": ["duisburg"], "D": ["dusseldorf", "duesseldorf"],
    "SU": ["siegburg", "bonn"], "MT": ["montabaur"], "F": ["frankfurt"], "S": ["stuttgart"],
    "N": ["nurnberg", "nuernberg", "nuremberg"], "M": ["munchen", "muenchen", "munich"]}
KPI_WORDS = [
    ("why", ["why", "cause", "reason", "warum"]),
    ("segment", ["between", "stretch", "segment", "route", "on the way", "corridor"]),
    ("platform", ["platform", "track change", "gleis"]),
    ("claim", ["refund", "compensation", "money back", "60 min", "hour late", "claim"]),
    ("cancelled", ["cancel", "ausfall", "not come", "doesn't come"]),
    ("added", ["added", "adds", "add delay", "create", "made at", "caused at", "makes trains late"]),
    ("avg_late", ["average", "how many minutes", "how late", "minutes late", "mean delay", "typical delay"]),
    ("official", ["official", "db's figure", "db figure"]),
    ("real", ["punctual", "on time", "on-time", "late", "delay", "reliable", "unreliable", "worst", "best", "punktlich"])]
DIM_WORDS = [
    ("hour", ["what time", "which hour", "time of day", "by hour", "when is", "hours"]),
    ("weekday", ["which day", "what day", "day of the week", "weekday is", "by weekday", "which weekday"]),
    ("train", ["which train", "what train", "which line", "worst train", "best train", "worst line"]),
    ("type", ["long-distance or regional", "regional or", "train type", "type of train", "ice or"]),
    ("hub", ["which station", "what station", "which hub", "which city", "stations", "rank", "where"])]
WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


@dataclass
class Question:
    text: str
    kpi: str | None = None
    dim: str | None = None
    hub: str | None = None
    lowest_first: bool | None = None
    filters: object = None
    notes: list = field(default_factory=list)


def plain(s):
    s = unicodedata.normalize("NFKD", s.lower().replace("ß", "ss"))
    return "".join(ch for ch in s if not unicodedata.combining(ch))


def find(text, table):
    for key, words in table:
        if any(w in text for w in words):
            return key
    return None


def understand(text, base, last_day):
    """Step 1. Reads the question. Anything it could not place is left empty, never guessed."""
    t, q = plain(text), Question(text)
    for h, words in HUB_WORDS.items():
        if any(re.search(rf"\b{re.escape(w)}\b", t) for w in words):
            q.hub = h
            break
    q.kpi, q.dim = find(t, KPI_WORDS), find(t, DIM_WORDS)
    f = base
    if q.dim == "hub" and q.hub:
        q.dim = None
    for i, d in enumerate(WEEKDAYS, 1):
        if re.search(rf"\b{d}s?\b", t):
            f = f.but(weekday=i, days="All days")
            q.notes.append(f"{d.capitalize()}s only")
    if "weekend" in t:
        f = f.but(days="Weekends")
        q.notes.append("weekends only")
    elif re.search(r"\bweekdays?\b", t) and q.dim != "weekday":
        f = f.but(days="Weekdays")
        q.notes.append("weekdays only")
    for words, hours, label in ((("morning rush", "morning peak"), (7, 9), "7 to 10 in the morning"),
                                (("morning",), (6, 11), "6 to 12 in the morning"),
                                (("rush hour", "evening rush", "evening peak"), (16, 18), "16 to 19 in the evening"),
                                (("evening", "tonight"), (17, 22), "17 to 23 in the evening")):
        if any(w in t for w in words):
            f = f.but(hours=hours)
            q.notes.append(label)
            break
    if re.search(r"\b(ice|ic|long[- ]distance|fernverkehr)\b", t) and q.dim != "type":
        f = f.but(group="Long-distance")
        q.notes.append("long-distance trains")
    elif re.search(r"\b(re|rb|regional)\b", t) and q.dim != "type":
        f = f.but(group="Regional")
        q.notes.append("regional trains")
    m = re.search(r"last (\d+) days", t)
    if "yesterday" in t or "latest day" in t:
        f = f.but(start=last_day, end=last_day)
        q.notes.append(f"the latest complete day, {last_day:%d %b}")
    elif m or "last week" in t or "past week" in t:
        n = int(m.group(1)) if m else 7
        f = f.but(start=max(base.start, last_day - timedelta(days=n - 1)), end=last_day)
        q.notes.append(f"the last {n} days")
    good = K.KPIS.get(q.kpi or "", {}).get("better", "low") == "high"
    if any(w in t for w in ("worst", "least reliable", "unreliable", "most late", "latest trains")):
        q.lowest_first = good
    elif any(w in t for w in ("best", "most reliable", "most punctual")):
        q.lowest_first = not good
    elif any(w in t for w in ("lowest", "fewest", "least")):
        q.lowest_first = True
    elif any(w in t for w in ("highest", "most")):
        q.lowest_first = False
    else:
        q.lowest_first = good
    q.filters = f.but(hub=q.hub) if q.hub else f
    return q


def fmt(kpi, v):
    if v is None or v != v:
        return "too few trains"
    return f"{v:.1%}" if K.KPIS[kpi]["unit"] == "%" else f"{v:.1f} min"


DIM_NAME = {"hub": "station", "hour": "hour", "weekday": "weekday", "train": "train", "type": "train type"}


def dim_value(dim, row):
    if dim == "hub":
        return row.hub_name
    if dim == "hour":
        return f"{int(row.hour):02d}:00 to {int(row.hour) + 1:02d}:00"
    if dim == "weekday":
        return WEEKDAYS[int(row.weekday) - 1].capitalize()
    return row[K.DIMS[dim]]


def answer(con, q, hub_names):
    """Steps 2 to 4 for a KPI question: definition, tested calculation, explanation."""
    kpi, f = q.kpi, q.filters
    k = K.KPIS[kpi]
    val, base, top = K.VALUE[kpi], K.BASE[kpi], K.TOP[kpi]
    scope = f" at {hub_names[q.hub]}" if q.hub else " across all stations"
    total = K.headline(con, f)
    out = {"kpi": k, "sql": K.sql_text(kpi, f, q.dim), "table": None, "unknown": total.unknown_rate}
    if not total[base]:
        out["text"] = "There are no trains in that selection. Try a longer period or fewer conditions."
        return out
    unit = "late minutes over" if k["unit"] == "min" else "of"
    things = {"added": "trains", "platform": "stops"}.get(kpi, "arrivals")
    out["fraction"] = f"{int(total[top]):,} {unit} {int(total[base]):,} {things}"
    if not q.dim:
        out["text"] = f"{k['name']}{scope} is {fmt(kpi, total[val])}."
        if total[base] < K.MIN_N:
            out["text"] += f" That rests on only {int(total[base])} trains, so treat it as a hint."
        return out
    d = K.by(con, f, q.dim)
    need = 15 if q.dim == "train" else K.MIN_N         # a single train runs once a day
    small = d[d[base] < need]
    d = d[d[base] >= need].sort_values(val, ascending=q.lowest_first).reset_index(drop=True)
    if d.empty:
        out["text"] = f"No {DIM_NAME[q.dim]} has the {need} trains needed for a fair comparison yet."
        return out
    first = d.iloc[0]
    word = "lowest" if q.lowest_first else "highest"
    who, where = dim_value(q.dim, first), scope if q.hub else ""
    if kpi in ("real", "official"):
        lead = f"{who} is the {'least' if q.lowest_first else 'most'} punctual{where}"
    elif kpi == "added":
        lead = f"{who} adds the {'least' if q.lowest_first else 'most'} delay{where}"
    elif kpi == "claim":
        lead = f"{who} has the {word} share of arrivals 60 or more minutes late{where}"
    elif kpi == "platform":
        lead = f"{who} has the {'fewest' if q.lowest_first else 'most'} platform changes{where}"
    else:
        lead = f"{who} has the {word} {k['name'].lower()}{where}"
    out["text"] = f"{lead}: {fmt(kpi, first[val])}. Overall it is {fmt(kpi, total[val])}."

    out["fraction"] = f"{int(first[top]):,} {unit} {int(first[base]):,} {things}"
    out["table"] = d.assign(what=[dim_value(q.dim, r) for _, r in d.iterrows()])[["what", val, top, base]].head(12)
    out["skipped"] = len(small)
    return out
