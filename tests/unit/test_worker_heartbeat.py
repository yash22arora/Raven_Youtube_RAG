"""The heartbeat thread touches the job and the worker while a long stage runs, and stops."""

import time
from contextlib import contextmanager

from raven.worker import Heartbeat


class FakeEngine:
    def __init__(self, fail=False):
        self.statements, self.fail = [], fail

    @contextmanager
    def begin(self):
        if self.fail:
            raise OSError("network down")
        yield self

    def execute(self, statement):
        self.statements.append(str(statement))


def test_beats_while_running_and_stops_after():
    engine = FakeEngine()
    with Heartbeat(engine, "job1", "home", interval=0.01):
        time.sleep(0.08)
    beats = len(engine.statements)
    assert beats >= 4
    assert any("ingest_jobs" in s for s in engine.statements)
    assert any("worker_status" in s for s in engine.statements)
    time.sleep(0.05)
    assert len(engine.statements) == beats


def test_a_failed_beat_does_not_break_the_stage():
    with Heartbeat(FakeEngine(fail=True), "job1", "home", interval=0.01):
        time.sleep(0.03)
