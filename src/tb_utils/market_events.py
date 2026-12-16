"""Market-wide scheduled events (RBI policy, FOMC, Union Budget, elections) from ``market_events.json``.

The JSON is the curated list (dates checked against the RBI, the Fed, the Election Commission); this module only
reads it and works out ``india_session``: the first NSE session that can react. An announcement after the 15:30 IST
close (an FOMC decision lands at 23:30-00:30 IST) or on a closed day counts on the next session; a session given in
the JSON (a budget's special weekend session) wins. Pure: no DB, no network.
"""

from __future__ import annotations

import datetime as dt
import json
from collections.abc import Iterable
from dataclasses import dataclass
from functools import lru_cache
from importlib import resources
from typing import Optional
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
NSE_CLOSE = dt.time(15, 30)
TYPES = ("RBI_POLICY", "FOMC", "UNION_BUDGET", "ELECTION_RESULT", "EXIT_POLL", "US_ELECTION")
IMPORTANCE = ("HIGH", "MEDIUM", "LOW")
STATUS = ("CONFIRMED", "TENTATIVE")


@dataclass(frozen=True)
class MarketEventRow:
    event_type: str
    country: str
    event_date: dt.date
    event_at: Optional[dt.datetime]  # UTC
    india_session: dt.date
    title: str
    importance: str
    status: str
    source: Optional[str]
    notes: Optional[str]

    def as_record(self) -> dict:
        return {
            "event_type": self.event_type,
            "country": self.country,
            "event_date": self.event_date,
            "event_at": self.event_at,
            "india_session": self.india_session,
            "title": self.title,
            "importance": self.importance,
            "status": self.status,
            "source": self.source,
            "notes": self.notes,
        }


def next_session(day: dt.date, holidays: Iterable[dt.date] = ()) -> dt.date:
    """``day`` itself if NSE trades on it, else the next weekday that is not a holiday."""
    closed = set(holidays)
    while day.weekday() >= 5 or day in closed:
        day += dt.timedelta(days=1)
    return day


def india_session(event_at_ist: dt.datetime, holidays: Iterable[dt.date] = ()) -> dt.date:
    """The first NSE session that can react to an announcement made at ``event_at_ist``."""
    day = event_at_ist.date()
    if event_at_ist.time() >= NSE_CLOSE:
        day += dt.timedelta(days=1)
    return next_session(day, holidays)


@lru_cache(maxsize=1)
def _raw() -> dict:
    with resources.files("tb_utils").joinpath("market_events.json").open(encoding="utf-8") as f:
        return json.load(f)


def load_events(holidays: Iterable[dt.date] = ()) -> list[MarketEventRow]:
    """Every event in the list, ``india_session`` resolved against weekends and the given NSE holidays."""
    raw = _raw()
    sources = raw.get("sources", {})
    closed = set(holidays)
    out = []
    for e in raw["events"]:
        if e["type"] not in TYPES or e["importance"] not in IMPORTANCE or e["status"] not in STATUS:
            raise ValueError(f"bad market event {e}")
        day = dt.date.fromisoformat(e["date"])
        at = None
        if e.get("time"):
            local = dt.datetime.combine(
                day, dt.time.fromisoformat(e["time"]), tzinfo=ZoneInfo(e["tz"])
            )
            at = local.astimezone(dt.UTC)
            session = india_session(local.astimezone(IST), closed)
        else:
            session = next_session(day, closed)
        if e.get("india_session"):
            session = dt.date.fromisoformat(e["india_session"])
        out.append(
            MarketEventRow(
                event_type=e["type"],
                country=e["country"],
                event_date=day,
                event_at=at,
                india_session=session,
                title=e["title"],
                importance=e["importance"],
                status=e["status"],
                source=sources.get(e["type"]),
                notes=e.get("notes"),
            )
        )
    return out


def sessions_with(
    types: Iterable[str], holidays: Iterable[dt.date] = (), min_importance: str = "MEDIUM"
) -> set[dt.date]:
    """NSE sessions that react to an event of these types at or above ``min_importance`` (for backtest filters)."""
    wanted, rank = set(types), IMPORTANCE.index(min_importance)
    return {
        e.india_session
        for e in load_events(holidays)
        if e.event_type in wanted and IMPORTANCE.index(e.importance) <= rank
    }
