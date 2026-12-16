"""Market-wide events list: every entry valid, sessions resolved the way NSE trades."""

import datetime as dt

from tb_utils import market_events as me


def _by(event_type, date):
    return next(
        e
        for e in me.load_events()
        if e.event_type == event_type and e.event_date == dt.date.fromisoformat(date)
    )


def test_every_event_loads_and_is_unique():
    events = me.load_events()
    keys = [(e.event_type, e.event_date, e.title) for e in events]
    assert len(events) > 90 and len(keys) == len(set(keys))
    assert all(e.india_session >= e.event_date for e in events)
    assert all(e.india_session.weekday() < 5 or e.event_type == "UNION_BUDGET" for e in events)


def test_fomc_counts_on_the_next_indian_session():
    e = _by("FOMC", "2026-12-09")  # 14:00 New York = 00:30 IST on the 10th
    assert e.event_at == dt.datetime(2026, 12, 9, 19, 0, tzinfo=dt.UTC)
    assert e.india_session == dt.date(2026, 12, 10)
    summer = _by("FOMC", "2026-06-17")  # 14:00 EDT = 23:30 IST, after the close
    assert summer.india_session == dt.date(2026, 6, 18)


def test_rbi_counts_the_same_day():
    assert _by("RBI_POLICY", "2026-12-04").india_session == dt.date(2026, 12, 4)


def test_weekend_results_count_on_monday_and_special_sessions_are_kept():
    assert _by("ELECTION_RESULT", "2024-11-23").india_session == dt.date(2024, 11, 25)
    assert _by("UNION_BUDGET", "2026-02-01").india_session == dt.date(2026, 2, 1)


def test_holidays_push_to_the_next_session():
    assert me.india_session(
        dt.datetime(2026, 1, 23, 10, 0, tzinfo=me.IST), {dt.date(2026, 1, 23)}
    ) == dt.date(2026, 1, 26)


def test_sessions_with_filters_by_type_and_importance():
    days = me.sessions_with(["ELECTION_RESULT"], min_importance="HIGH")
    assert days == {dt.date(2024, 6, 4)}


def test_tentative_dates_are_marked():
    assert _by("FOMC", "2027-11-17").status == "TENTATIVE"
    assert _by("UNION_BUDGET", "2027-02-01").status == "TENTATIVE"
