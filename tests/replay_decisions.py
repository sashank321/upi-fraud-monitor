"""An in-memory store and shared fixtures for the comparison scripts. No network."""
from contextlib import contextmanager
from pathlib import Path
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from autonomous_store import AutonomousStore, MODEL_SCREEN_MIN_PAISE
from benchmark_holdout import Fixture, fixtures, seed


class ReplayStore(AutonomousStore):
    # One isolated connection per fixture. Reuse admission, SQL evidence and ledger transitions.
    @contextmanager
    def connection(self):
        try:
            yield self.db
        finally:
            self.db.rollback()  # End read snapshots just as closing a file connection would.

    def __init__(self):
        self.db = sqlite3.connect(":memory:", isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys = ON")
        super().__init__(Path(":memory:"), model_screen_min_paise=0)
