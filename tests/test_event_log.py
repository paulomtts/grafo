"""`TreeExecutor.events` is the append-only history of a run: when it
started, when each node started, finished or failed, and how the run ended."""

import dataclasses
from datetime import datetime, timedelta, timezone

import pytest

import grafo
import grafo.state
from grafo import Event, TreeExecutor

START = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)


class TickClock:
    """A fake clock: the n-th call (n from 0) returns START + n seconds."""

    def __init__(self) -> None:
        self.calls = 0

    def __call__(self) -> datetime:
        value = START + timedelta(seconds=self.calls)
        self.calls += 1
        return value


# --- Event and the events property (unit) -------------------------------------


def test_event_fields_and_frozen():
    event = Event(seq=1, at=START, type="run_started")
    assert event.node is None
    assert event.data is None
    assert [f.name for f in dataclasses.fields(Event)] == [
        "seq",
        "at",
        "type",
        "node",
        "data",
    ]
    with pytest.raises(dataclasses.FrozenInstanceError):
        event.seq = 2  # type: ignore[misc]
    assert event == Event(seq=1, at=START, type="run_started", node=None, data=None)
    assert event != Event(seq=2, at=START, type="run_started")


def test_event_exported_from_package():
    assert grafo.Event is grafo.state.Event
    assert "Event" in grafo.__all__
    assert grafo.__all__ == sorted(grafo.__all__)


def test_events_empty_and_read_only():
    clock = TickClock()
    executor = TreeExecutor(clock=clock)

    assert executor.events == []
    assert clock.calls == 0
    with pytest.raises(AttributeError):
        executor.events = []  # type: ignore[misc]
