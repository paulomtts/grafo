"""`TreeExecutor.resume()` runs a FAILED or PAUSED run again from where it
stopped. The nodes to run are worked out from the graph and the event log
(`_ready_nodes`), never read from a queue: failed nodes, nodes whose last run
started and did not finish, roots that never ran, and nodes whose parents all
finished after the node last started. The event log goes on with one
`resumed` event and stays gapless however many times the run is resumed."""

from datetime import datetime, timezone
from typing import Any

import pytest

import grafo
import grafo.errors
from grafo import Event, Node, NodeStatus, RunStatus, RunStatusError
from grafo.executor import _ready_nodes

START = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)


def log(*entries: tuple[str, str | None]) -> list[Event]:
    """Events from `(type, node)` pairs, with `seq` 1, 2, ... and `at` START.
    `node_finished` gets `{"runtime": 0.0}`; `pause_requested` gets
    `{"by": "host"}`."""
    events = []
    for seq, (kind, node) in enumerate(entries, start=1):
        data: dict[str, Any] | None = None
        if kind == "node_finished":
            data = {"runtime": 0.0}
        elif kind == "pause_requested":
            data = {"by": "host"}
        events.append(Event(seq=seq, at=START, type=kind, node=node, data=data))
    return events


async def noop() -> None:
    return None


def plain(uuid: str, status: NodeStatus = NodeStatus.PENDING) -> Node:
    """A node for the pure readiness tests; it is never run."""
    node = Node(noop, uuid=uuid, timeout=5)
    node.status = status
    return node


def link(parent: Node, child: Node) -> None:
    """Adds `child` to `parent.children`. `_ready_nodes` reads only that."""
    parent.children.append(child)


# --- RunStatusError (unit) ------------------------------------------------------


def test_run_status_error_exported():
    assert grafo.RunStatusError is grafo.errors.RunStatusError
    assert "RunStatusError" in grafo.__all__
    assert grafo.__all__ == sorted(grafo.__all__)
    assert issubclass(RunStatusError, RuntimeError)

    error = RunStatusError("m", status=RunStatus.COMPLETED)

    assert str(error) == "m"
    assert error.status is RunStatus.COMPLETED
    with pytest.raises(TypeError):
        RunStatusError("m", RunStatus.COMPLETED)


# --- _ready_nodes (unit) --------------------------------------------------------


def test_ready_roots_and_never_ran_children():
    r, a, b, q = plain("r"), plain("a"), plain("b"), plain("q")
    link(r, a)
    link(a, b)

    ready = _ready_nodes([r, q], log(("node_started", "r"), ("node_finished", "r")))

    assert ready == [q, a]
    assert _ready_nodes([r, q], []) == [r, q]


def test_ready_failed_and_cut_off():
    r, f, c, g = plain("r"), plain("f"), plain("c"), plain("g")
    link(r, f)
    link(r, c)
    link(f, g)
    events = log(
        ("node_started", "r"),
        ("node_finished", "r"),
        ("node_started", "f"),
        ("node_failed", "f"),
        ("node_started", "c"),
    )

    assert _ready_nodes([r], events) == [f, c]

    lone = plain("lone", NodeStatus.FAILED)
    assert _ready_nodes([lone], log(("node_started", "x"))) == [lone]
    lone.status = NodeStatus.PENDING
    assert _ready_nodes([lone], log(("node_started", "lone"))) == [lone]


def test_ready_needs_every_parent():
    r, x, y, j = plain("r"), plain("x"), plain("y"), plain("j")
    link(r, x)
    link(r, y)
    link(x, j)
    link(y, j)
    entries = [
        ("node_started", "r"),
        ("node_finished", "r"),
        ("node_started", "x"),
        ("node_finished", "x"),
    ]

    assert _ready_nodes([r], log(*entries)) == [y]

    entries += [("node_started", "y"), ("node_finished", "y")]
    assert _ready_nodes([r], log(*entries)) == [j]


def test_ready_done_node_in_cycle():
    a, b = plain("a"), plain("b")
    link(a, b)
    link(b, a)
    entries = [
        ("node_started", "a"),
        ("node_finished", "a"),
        ("node_started", "b"),
        ("node_finished", "b"),
    ]

    assert _ready_nodes([a], log(*entries)) == [a]

    entries += [("node_started", "a"), ("node_finished", "a")]
    assert _ready_nodes([a], log(*entries)) == [b]

    done_root = plain("c")
    events = log(("node_started", "c"), ("node_finished", "c"))
    assert _ready_nodes([done_root], events) == []


def test_ready_self_loop():
    a = plain("a")
    link(a, a)
    events = log(("node_started", "a"), ("node_finished", "a"))

    assert _ready_nodes([a], events) == []

    a.status = NodeStatus.FAILED
    assert _ready_nodes([a], events) == [a]


def test_ready_ignores_unreachable_and_reads_nothing_else():
    loose = plain("loose", NodeStatus.FAILED)
    r = Node(noop, uuid="r", timeout=5, kwargs={"ref": loose})
    a = plain("a")
    link(r, a)
    link(r, a)
    events = log(
        ("node_started", "r"),
        ("node_finished", "r"),
        ("node_started", "ghost"),
        ("node_failed", "loose"),
    )
    children_before = list(r.children)
    statuses_before = [r.status, a.status, loose.status]
    events_before = list(events)

    ready = _ready_nodes([r], events)

    assert ready == [a]
    assert r.children == children_before
    assert [r.status, a.status, loose.status] == statuses_before
    assert events == events_before
