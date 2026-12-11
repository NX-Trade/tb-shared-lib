"""The beat schedule store is plain dbm.dumb files, never SQLite (the 'locking protocol' crash)."""

import os

import pytest


def test_schedule_is_stored_in_dbm_dumb_files_and_survives_a_restart(tmp_path):
    # The services have Celery; the library itself does not depend on it.
    celery = pytest.importorskip("celery")
    from tb_utils.celery_beat import (  # pylint: disable=import-outside-toplevel
        FileScheduler,
    )

    app = celery.Celery("t", broker="memory://")
    app.conf.beat_schedule = {"tick": {"task": "t.tick", "schedule": 60.0}}
    path = str(tmp_path / "celerybeat-schedule")

    first = FileScheduler(app=app, schedule_filename=path)
    first.sync()
    first.close()

    assert os.path.exists(path + ".dat") and os.path.exists(path + ".dir")
    assert not os.path.exists(path)  # no SQLite file

    again = FileScheduler(app=app, schedule_filename=path)
    assert "tick" in again.schedule
    again.close()
