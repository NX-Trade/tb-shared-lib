"""A Celery beat scheduler whose schedule file never uses SQLite.

Every worker runs its own beat (``worker --beat -s /tmp/celerybeat-schedule``). Celery keeps
the schedule in a ``shelve``, and on Python 3.13 ``shelve`` creates new files with
``dbm.sqlite3``. In these containers that store fails with
``dbm.sqlite3.error: locking protocol`` on a sync: the embedded beat process dies while the
worker keeps running, so nothing is scheduled again until the container restarts, and the
error shows only in the log. It stopped the research beat at 13:39 IST on 11 Dec 2026 (no
event_breakout or index options scans for the rest of the session), and earlier the trade
engine's (1 and 7 Dec), the collector's (8 Dec) and the research one (23 Nov, 9 Dec).

``FileScheduler`` keeps the same shelve on ``dbm.dumb`` (plain .dat/.dir files, no locking
protocol). Use it with ``worker --beat --scheduler tb_utils.celery_beat:FileScheduler``
(for ``celery worker``, ``-S`` is ``--statedb``).
"""

import dbm.dumb
import shelve

from celery.beat import PersistentScheduler


class _DumbShelve:
    """``shelve.open`` with the backend fixed to ``dbm.dumb``.

    Celery opens the schedule through ``persistence.open``.
    """

    @staticmethod
    def open(filename: str, writeback: bool = False) -> shelve.Shelf:
        """Open (or create) the schedule shelve at ``filename``."""
        return shelve.Shelf(dbm.dumb.open(filename, "c"), writeback=writeback)


class FileScheduler(PersistentScheduler):
    """Celery's persistent scheduler on ``dbm.dumb`` files instead of SQLite."""

    persistence = _DumbShelve
