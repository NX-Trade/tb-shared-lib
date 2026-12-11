from tb_utils.strategy_catalog import (
    CATALOG,
    LIVE,
    RETIRED,
    SHADOW,
    get_strategy,
    is_subscribable,
    subscribable_names,
)


def test_names_are_unique_lowercase_and_statuses_known():
    names = [s.name for s in CATALOG]
    assert len(names) == len(set(names))
    assert all(n == n.lower() for n in names)
    assert {s.status for s in CATALOG} <= {LIVE, SHADOW, RETIRED}


def test_only_live_and_shadow_are_subscribable():
    assert is_subscribable("multi_week_breakout")
    assert is_subscribable("event_breakout")
    assert is_subscribable(" Event_Breakout ")
    assert not is_subscribable("research_confluence")
    assert not is_subscribable("research_watchlist")
    assert not is_subscribable("made_up")
    assert not is_subscribable(None)
    assert "research_confluence" not in subscribable_names()


def test_as_dict_carries_subscribable_flag():
    assert get_strategy("dma_reclaim").as_dict()["subscribable"] is True
    assert get_strategy("research_confluence").as_dict()["subscribable"] is False


def test_losing_shadow_strategies_can_never_be_subscribed():
    """9 Dec 2026: the movers (lost in every split) were subscribed on account 2 by mistake."""
    from tb_utils.strategy_catalog import get_strategy, is_subscribable, subscribable_names

    for name in ("research_mover_shadow", "oi_buildup_shadow"):
        assert not is_subscribable(name) and name not in subscribable_names()
        assert get_strategy(name).as_dict()["subscribable"] is False
    assert is_subscribable("event_breakout") and get_strategy("event_breakout").status == "LIVE"
    assert get_strategy("dma_reclaim").status == "SHADOW" and is_subscribable("dma_reclaim")


def test_portal_trades_are_live_but_never_subscribable():
    from tb_utils.strategy_catalog import MANUAL_STRATEGY

    info = get_strategy(MANUAL_STRATEGY)
    assert info is not None and info.status == LIVE
    assert not is_subscribable(MANUAL_STRATEGY) and MANUAL_STRATEGY not in subscribable_names()
