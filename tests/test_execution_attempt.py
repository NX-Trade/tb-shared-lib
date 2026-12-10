from unittest.mock import MagicMock

from tb_utils.models import ExecutionAttempt
from tb_utils.persistence import execution_attempt as execution_attempt_module
from tb_utils.persistence import record_execution_attempt


def _factory():
    db = MagicMock()
    factory = MagicMock()
    factory.return_value.__enter__.return_value = db
    return factory, db


def test_writes_one_row_with_normalised_fields():
    factory, db = _factory()
    ok = record_execution_attempt(
        stage="gate",
        outcome="skipped",
        code="circuit_tripped",
        reason="daily drawdown 10%",
        signal_id=1266,
        account_id=2,
        strategy_name="multi_week_reversal",
        symbol="IDEA",
        side="BUY",
        session_factory=factory,
    )
    assert ok is True
    row = db.add.call_args[0][0]
    assert isinstance(row, ExecutionAttempt)
    assert (row.stage, row.outcome, row.code) == ("GATE", "SKIPPED", "CIRCUIT_TRIPPED")
    assert row.signal_id == 1266 and row.account_id == 2
    db.commit.assert_called_once()


def test_a_long_broker_reason_is_truncated():
    factory, db = _factory()
    record_execution_attempt(
        stage="BROKER", outcome="REJECTED", code="X", reason="r" * 5000, session_factory=factory
    )
    assert len(db.add.call_args[0][0].reason) == 1000


def test_a_database_failure_never_raises():
    factory, db = _factory()
    db.commit.side_effect = RuntimeError("db down")
    assert (
        record_execution_attempt(stage="STOP", outcome="ERROR", code="X", session_factory=factory)
        is False
    )


def test_spread_is_a_known_stage():
    assert {"SPREAD", "PANIC"} <= execution_attempt_module.STAGES


def test_the_default_session_is_never_the_callers_thread_local_one(monkeypatch):
    """Closing the shared scoped session would detach the caller's rows (the signal poll's loop)."""
    mod = execution_attempt_module
    opened = []

    class FakeSession:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def add(self, row):
            opened.append(row)

        def commit(self):
            pass

    monkeypatch.setattr(mod, "new_independent_session", FakeSession)
    assert not hasattr(mod, "SessionLocal")
    assert record_execution_attempt(stage="GATE", outcome="SKIPPED", code="NO_SUBSCRIBER") is True
    assert len(opened) == 1
