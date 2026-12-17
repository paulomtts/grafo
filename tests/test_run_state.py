"""`RunState` and the types inside it hold a whole saved run as plain data:
`to_dict()` turns it into JSON-safe dicts, `from_dict()` reads them back,
and `summary()` computes run statistics from the event log alone."""

import copy
import dataclasses
import json
from datetime import datetime, timedelta, timezone

import pytest

import grafo
import grafo.errors
import grafo.state
from grafo import (
    EdgeState,
    ErrorState,
    Event,
    HookState,
    NodeState,
    NodeStatus,
    RunState,
    RunStatus,
    UnsupportedSchemaError,
)

START = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)


def t(s: float) -> datetime:
    return START + timedelta(seconds=s)


def ev(
    seq: int,
    s: float,
    type: str,
    node: str | None = None,
    data: dict | None = None,
) -> Event:
    return Event(seq, t(s), type, node, data)


def full_state() -> RunState:
    """A state that sets every field: hooks, both edge kinds, both error kinds."""
    return RunState(
        run_id="run-1",
        status=RunStatus.PAUSED,
        saved_at=t(40),
        description="demo run",
        roots=["a", "c"],
        nodes={
            "a": NodeState(
                task="fetch",
                status=NodeStatus.DONE,
                runs=1,
                level=0,
                timeout=2.5,
                kwargs={"url": "https://x", "tries": [1, {"deep": [2, 3]}]},
                output=5,
                runtime=0.5,
                on_connect=HookState(hook="log", kwargs={"target": {"$node": "a"}}),
                on_disconnect=HookState(hook="log"),
                on_before_run=HookState(hook="check", kwargs={"n": 1}),
                on_after_run=HookState(hook="route", kwargs={"next": {"$node": "b"}}),
            ),
            "b": NodeState(
                task="stream",
                status=NodeStatus.DONE,
                runs=1,
                level=1,
                output=[1, 2],
                runtime=0.25,
            ),
            "c": NodeState(task="idle", status=NodeStatus.PENDING, runs=0, level=0),
        },
        edges=[
            EdgeState(
                parent="a",
                child="b",
                forward="x",
                on_before_forward=HookState(
                    hook="shape", kwargs={"src": {"$node": "a"}}
                ),
            ),
            EdgeState(parent="c", child="b"),
        ],
        errors=[
            ErrorState(
                node="b", type="RuntimeError", message="boom", traceback="Traceback\n"
            ),
            ErrorState(type="ClockError", message="clock broke"),
        ],
        events=[
            ev(1, 0, "run_started"),
            ev(2, 1, "node_started", "a"),
            ev(3, 1.5, "node_finished", "a", {"runtime": 0.5}),
            ev(4, 2, "node_started", "b"),
            ev(5, 2.25, "node_finished", "b", {"runtime": 0.25}),
            ev(6, 3, "pause_requested", data={"by": "host"}),
            ev(7, 4, "paused"),
        ],
    )


FULL_DICT = {
    "schema": "grafo.run/1",
    "run_id": "run-1",
    "description": "demo run",
    "status": "paused",
    "saved_at": "2026-01-02T03:04:45Z",
    "roots": ["a", "c"],
    "nodes": {
        "a": {
            "task": "fetch",
            "status": "done",
            "runs": 1,
            "level": 0,
            "timeout": 2.5,
            "kwargs": {"url": "https://x", "tries": [1, {"deep": [2, 3]}]},
            "output": 5,
            "runtime": 0.5,
            "hooks": {
                "on_connect": {"hook": "log", "kwargs": {"target": {"$node": "a"}}},
                "on_disconnect": {"hook": "log", "kwargs": {}},
                "on_before_run": {"hook": "check", "kwargs": {"n": 1}},
                "on_after_run": {"hook": "route", "kwargs": {"next": {"$node": "b"}}},
            },
        },
        "b": {
            "task": "stream",
            "status": "done",
            "runs": 1,
            "level": 1,
            "timeout": None,
            "kwargs": {},
            "output": [1, 2],
            "runtime": 0.25,
            "hooks": {},
        },
        "c": {
            "task": "idle",
            "status": "pending",
            "runs": 0,
            "level": 0,
            "timeout": None,
            "kwargs": {},
            "output": None,
            "runtime": 0.0,
            "hooks": {},
        },
    },
    "edges": [
        {
            "from": "a",
            "to": "b",
            "forward": "x",
            "on_before_forward": {"hook": "shape", "kwargs": {"src": {"$node": "a"}}},
        },
        {"from": "c", "to": "b", "forward": None, "on_before_forward": None},
    ],
    "errors": [
        {
            "node": "b",
            "type": "RuntimeError",
            "message": "boom",
            "traceback": "Traceback\n",
        },
        {
            "node": None,
            "type": "ClockError",
            "message": "clock broke",
            "traceback": "",
        },
    ],
    "events": [
        {
            "seq": 1,
            "at": "2026-01-02T03:04:05Z",
            "type": "run_started",
            "node": None,
            "data": None,
        },
        {
            "seq": 2,
            "at": "2026-01-02T03:04:06Z",
            "type": "node_started",
            "node": "a",
            "data": None,
        },
        {
            "seq": 3,
            "at": "2026-01-02T03:04:06.500000Z",
            "type": "node_finished",
            "node": "a",
            "data": {"runtime": 0.5},
        },
        {
            "seq": 4,
            "at": "2026-01-02T03:04:07Z",
            "type": "node_started",
            "node": "b",
            "data": None,
        },
        {
            "seq": 5,
            "at": "2026-01-02T03:04:07.250000Z",
            "type": "node_finished",
            "node": "b",
            "data": {"runtime": 0.25},
        },
        {
            "seq": 6,
            "at": "2026-01-02T03:04:08Z",
            "type": "pause_requested",
            "node": None,
            "data": {"by": "host"},
        },
        {
            "seq": 7,
            "at": "2026-01-02T03:04:09Z",
            "type": "paused",
            "node": None,
            "data": None,
        },
    ],
}


def json_round_trip(value: dict) -> dict:
    return json.loads(json.dumps(value, allow_nan=False))


# --- Names and dataclass shape (unit) -----------------------------------------


def test_new_names_exported():
    names = {
        "EdgeState": grafo.state.EdgeState,
        "ErrorState": grafo.state.ErrorState,
        "HookState": grafo.state.HookState,
        "NodeState": grafo.state.NodeState,
        "RunState": grafo.state.RunState,
        "UnsupportedSchemaError": grafo.errors.UnsupportedSchemaError,
    }
    for name, obj in names.items():
        assert name in grafo.__all__
        assert getattr(grafo, name) is obj
    assert grafo.__all__ == sorted(grafo.__all__)
    assert issubclass(UnsupportedSchemaError, ValueError)


def test_dataclasses_frozen_and_keyword_only():
    instances = [
        (HookState(hook="h"), "hook"),
        (EdgeState(parent="a", child="b"), "parent"),
        (ErrorState(type="E", message="m"), "message"),
        (NodeState(task="t", status=NodeStatus.PENDING, runs=0, level=0), "runs"),
        (RunState(run_id="r", status=RunStatus.CREATED, saved_at=START), "run_id"),
    ]
    for instance, name in instances:
        with pytest.raises(dataclasses.FrozenInstanceError):
            setattr(instance, name, "changed")

    with pytest.raises(TypeError):
        HookState("h")
    with pytest.raises(TypeError):
        EdgeState("a", "b")
    with pytest.raises(TypeError):
        ErrorState(None, "E", "m")
    with pytest.raises(TypeError):
        NodeState("t", NodeStatus.PENDING, 0, 0)
    with pytest.raises(TypeError):
        RunState("r", RunStatus.CREATED, START)

    assert [f.name for f in dataclasses.fields(NodeState)] == [
        "task",
        "status",
        "runs",
        "level",
        "timeout",
        "kwargs",
        "output",
        "runtime",
        "on_connect",
        "on_disconnect",
        "on_before_run",
        "on_after_run",
    ]
    assert RunState.SCHEMA == "grafo.run/1"
    assert "SCHEMA" not in [f.name for f in dataclasses.fields(RunState)]

    first = RunState(run_id="r", status=RunStatus.CREATED, saved_at=START)
    second = RunState(run_id="r", status=RunStatus.CREATED, saved_at=START)
    assert first.roots is not second.roots
    assert HookState(hook="h").kwargs is not HookState(hook="h").kwargs


# --- to_dict / from_dict (unit) -----------------------------------------------


def test_to_dict_exact_shape():
    d = full_state().to_dict()
    assert d == FULL_DICT
    assert list(d) == [
        "schema",
        "run_id",
        "description",
        "status",
        "saved_at",
        "roots",
        "nodes",
        "edges",
        "errors",
        "events",
    ]
    assert list(d["nodes"]["a"]) == [
        "task",
        "status",
        "runs",
        "level",
        "timeout",
        "kwargs",
        "output",
        "runtime",
        "hooks",
    ]
    assert list(d["nodes"]["a"]["hooks"]) == [
        "on_connect",
        "on_disconnect",
        "on_before_run",
        "on_after_run",
    ]
    assert list(d["edges"][0]) == ["from", "to", "forward", "on_before_forward"]
    assert list(d["errors"][0]) == ["node", "type", "message", "traceback"]
    assert list(d["events"][0]) == ["seq", "at", "type", "node", "data"]
    assert list(d["nodes"]["a"]["hooks"]["on_connect"]) == ["hook", "kwargs"]
    assert list(d["nodes"]) == ["a", "b", "c"]


def test_json_round_trip():
    state = full_state()
    back = RunState.from_dict(json_round_trip(state.to_dict()))
    assert back == state
    assert back.status is RunStatus.PAUSED
    assert back.nodes["a"].status is NodeStatus.DONE
    assert back.saved_at.tzinfo is timezone.utc
    assert all(event.at.tzinfo is timezone.utc for event in back.events)

    hook = HookState(hook="route", kwargs={"next": {"$node": "b"}})
    assert HookState.from_dict(json_round_trip(hook.to_dict())) == hook
    edge = state.edges[0]
    assert EdgeState.from_dict(json_round_trip(edge.to_dict())) == edge
    error = state.errors[1]
    assert ErrorState.from_dict(json_round_trip(error.to_dict())) == error
    node = state.nodes["a"]
    assert NodeState.from_dict(json_round_trip(node.to_dict())) == node
    event = state.events[2]
    assert Event.from_dict(json_round_trip(event.to_dict())) == event


def test_round_trip_minimal_state():
    state = RunState(run_id="r", status=RunStatus.CREATED, saved_at=START)
    d = state.to_dict()
    assert d["description"] == ""
    assert d["roots"] == []
    assert d["nodes"] == {}
    assert d["edges"] == []
    assert d["errors"] == []
    assert d["events"] == []
    assert RunState.from_dict(json_round_trip(d)) == state


def test_to_dict_and_from_dict_copy():
    state = full_state()
    d = state.to_dict()
    d["nodes"]["a"]["kwargs"]["url"] = "changed"
    d["nodes"]["a"]["kwargs"]["tries"][1]["deep"].append(99)
    d["nodes"]["a"]["hooks"]["on_connect"]["kwargs"]["target"]["$node"] = "z"
    d["events"][2]["data"]["runtime"] = 9.0
    d["roots"].append("z")
    assert state == full_state()

    source = full_state().to_dict()
    built = RunState.from_dict(source)
    source["nodes"]["a"]["kwargs"]["tries"][1]["deep"].append(99)
    source["nodes"]["b"]["output"].append(3)
    source["events"][2]["data"]["runtime"] = 9.0
    source["roots"].append("z")
    source["edges"][0]["on_before_forward"]["kwargs"]["src"]["$node"] = "z"
    assert built == full_state()


@pytest.mark.parametrize(
    ("data", "found"),
    [
        ({"schema": "grafo.run/2"}, "grafo.run/2"),
        ({"schema": ""}, ""),
        ({"schema": None}, None),
        ({"schema": 1}, 1),
        ({}, None),
    ],
    ids=["v2", "empty", "none", "number", "missing"],
)
def test_from_dict_rejects_unknown_schema(data, found):
    with pytest.raises(UnsupportedSchemaError) as info:
        RunState.from_dict(data)
    assert info.value.schema == found
    assert "'grafo.run/1'" in str(info.value)
    with pytest.raises(ValueError):
        RunState.from_dict(data)

    full = full_state().to_dict()
    if data:
        full["schema"] = data["schema"]
    else:
        del full["schema"]
    with pytest.raises(UnsupportedSchemaError):
        RunState.from_dict(full)


def test_schema_error_messages():
    with pytest.raises(UnsupportedSchemaError) as info:
        RunState.from_dict({"schema": "grafo.run/2"})
    assert str(info.value) == (
        "Unsupported run schema 'grafo.run/2'; expected 'grafo.run/1'."
    )
    with pytest.raises(UnsupportedSchemaError) as info:
        RunState.from_dict({})
    assert str(info.value) == "Missing run schema; expected 'grafo.run/1'."


def test_from_dict_rejects_non_mapping():
    with pytest.raises(TypeError):
        RunState.from_dict([])
    with pytest.raises(TypeError):
        NodeState.from_dict("node")
    with pytest.raises(TypeError):
        Event.from_dict(None)


def _without_run_id(d: dict) -> None:
    del d["run_id"]


def _bad_run_status(d: dict) -> None:
    d["status"] = "sleeping"


def _bad_node_status(d: dict) -> None:
    d["nodes"]["a"]["status"] = "waiting"


def _bad_hook_slot(d: dict) -> None:
    d["nodes"]["a"]["hooks"]["on_finish"] = {"hook": "x", "kwargs": {}}


def _saved_at_no_offset(d: dict) -> None:
    d["saved_at"] = "2026-01-02T03:04:05"


def _saved_at_not_iso(d: dict) -> None:
    d["saved_at"] = "yesterday"


@pytest.mark.parametrize(
    ("change", "error", "text"),
    [
        (_without_run_id, ValueError, "missing key 'run_id'"),
        (_bad_run_status, ValueError, "sleeping"),
        (_bad_node_status, ValueError, "waiting"),
        (_bad_hook_slot, ValueError, "on_finish"),
        (_saved_at_no_offset, ValueError, "saved_at"),
        (_saved_at_not_iso, ValueError, "saved_at"),
    ],
    ids=[
        "missing-run-id",
        "run-status",
        "node-status",
        "hook-slot",
        "no-offset",
        "not-iso",
    ],
)
def test_from_dict_bad_values(change, error, text):
    d = full_state().to_dict()
    change(d)
    with pytest.raises(error) as info:
        RunState.from_dict(d)
    assert text in str(info.value)


def test_from_dict_defaults_and_required_keys_on_parts():
    assert HookState.from_dict({"hook": "h"}) == HookState(hook="h", kwargs={})
    assert ErrorState.from_dict({"type": "E", "message": "m"}) == ErrorState(
        node=None, type="E", message="m", traceback=""
    )
    assert EdgeState.from_dict({"from": "a", "to": "b", "extra": 1}) == EdgeState(
        parent="a", child="b"
    )

    with pytest.raises(ValueError, match="missing key 'hook'"):
        HookState.from_dict({"kwargs": {}})
    with pytest.raises(ValueError, match="missing key 'message'"):
        ErrorState.from_dict({"type": "E"})
    with pytest.raises(ValueError, match="missing key 'to'"):
        EdgeState.from_dict({"from": "a"})
    with pytest.raises(ValueError, match="missing key 'level'"):
        NodeState.from_dict({"task": "t", "status": "pending", "runs": 0})
    with pytest.raises(ValueError, match="missing key 'at'"):
        Event.from_dict({"seq": 1, "type": "run_started"})


def test_from_dict_accepts_design_sample():
    sample = {
        "schema": "grafo.run/1",
        "run_id": "7c1e",
        "description": "nightly import",
        "status": "paused",
        "saved_at": "2026-12-16T09:00:03.002Z",
        "roots": ["router"],
        "nodes": {
            "router": {
                "task": "pick_route",
                "status": "done",
                "runs": 1,
                "level": 0,
                "kwargs": {"limit": 3},
                "output": "ok",
                "runtime": 0.14,
                "hooks": {
                    "on_after_run": {
                        "hook": "route",
                        "kwargs": {"x": {"$node": "ok"}},
                    }
                },
            },
            "ok": {"task": "store", "status": "pending", "runs": 0, "level": 1},
        },
        "edges": [{"from": "router", "to": "ok"}],
        "errors": [],
        "events": [
            {"seq": 1, "at": "2026-12-16T09:00:01.000Z", "type": "run_started"},
            {
                "seq": 2,
                "at": "2026-12-16T09:00:01.001Z",
                "type": "node_started",
                "node": "router",
            },
            {
                "seq": 3,
                "at": "2026-12-16T09:00:01.141Z",
                "type": "node_finished",
                "node": "router",
                "data": {"runtime": 0.14},
            },
            {
                "seq": 4,
                "at": "2026-12-16T09:00:02.500Z",
                "type": "pause_requested",
                "data": {"by": "host"},
            },
            {"seq": 5, "at": "2026-12-16T09:00:03.001Z", "type": "paused"},
        ],
    }
    state = RunState.from_dict(sample)
    ok = state.nodes["ok"]
    assert ok.timeout is None
    assert ok.output is None
    assert ok.runtime == 0.0
    assert ok.kwargs == {}
    assert (ok.on_connect, ok.on_disconnect, ok.on_before_run, ok.on_after_run) == (
        None,
        None,
        None,
        None,
    )
    assert state.nodes["router"].on_after_run == HookState(
        hook="route", kwargs={"x": {"$node": "ok"}}
    )
    assert state.edges == [EdgeState(parent="router", child="ok")]
    assert state.events[0].node is None
    assert state.events[0].data is None
    assert state.events[2].at == datetime(
        2026, 12, 16, 9, 0, 1, 141000, tzinfo=timezone.utc
    )
    assert state.saved_at == datetime(2026, 12, 16, 9, 0, 3, 2000, tzinfo=timezone.utc)


def test_time_format():
    plus_five = timezone(timedelta(hours=5))
    state = RunState(
        run_id="r",
        status=RunStatus.CREATED,
        saved_at=datetime(2026, 1, 2, 8, 4, 5, tzinfo=plus_five),
        events=[Event(1, t(0.02), "run_started")],
    )
    d = state.to_dict()
    assert d["saved_at"] == "2026-01-02T03:04:05Z"
    assert d["events"][0]["at"] == "2026-01-02T03:04:05.020000Z"

    naive = RunState(
        run_id="r", status=RunStatus.CREATED, saved_at=datetime(2026, 1, 2, 3, 4, 5)
    )
    with pytest.raises(ValueError, match="saved_at"):
        naive.to_dict()

    naive_event = RunState(
        run_id="r",
        status=RunStatus.CREATED,
        saved_at=START,
        events=[Event(1, datetime(2026, 1, 2, 3, 4, 5), "run_started")],
    )
    with pytest.raises(ValueError, match=r"events\[0\]\.at"):
        naive_event.to_dict()

    d = RunState(run_id="r", status=RunStatus.CREATED, saved_at=START).to_dict()
    d["saved_at"] = "2026-01-02T08:04:05+05:00"
    back = RunState.from_dict(d)
    assert back.saved_at == START
    assert back.saved_at.tzinfo is timezone.utc

    d["saved_at"] = "2026-01-02T03:04:05.020+00:00"
    assert RunState.from_dict(d).saved_at == t(0.02)

    d["saved_at"] = 12
    with pytest.raises((TypeError, ValueError)):
        RunState.from_dict(d)


# --- Review Focus: inputs the spec implies (unit) -----------------------------


def test_hook_set_to_none_is_not_set():
    d = full_state().to_dict()
    d["nodes"]["b"]["hooks"] = {"on_connect": None, "on_after_run": None}
    d["nodes"]["c"]["hooks"] = None
    del d["nodes"]["a"]["hooks"]["on_before_run"]
    d["nodes"]["a"]["hooks"]["on_disconnect"] = None
    state = RunState.from_dict(d)
    assert state.nodes["b"].on_connect is None
    assert state.nodes["b"].on_after_run is None
    assert state.nodes["c"].on_connect is None
    assert state.nodes["a"].on_before_run is None
    assert state.nodes["a"].on_disconnect is None
    out = state.to_dict()
    assert out["nodes"]["b"]["hooks"] == {}
    assert out["nodes"]["c"]["hooks"] == {}
    assert list(out["nodes"]["a"]["hooks"]) == ["on_connect", "on_after_run"]


def test_roots_without_nodes_round_trip():
    state = RunState(
        run_id="r", status=RunStatus.CREATED, saved_at=START, roots=["x", "y"]
    )
    back = RunState.from_dict(json_round_trip(state.to_dict()))
    assert back.roots == ["x", "y"]
    assert back.nodes == {}
    assert back == state


def test_deeply_nested_values_are_copied_both_ways():
    deep = {"a": [{"b": [1, [2, {"c": [3]}]]}]}
    node = NodeState(
        task="t",
        status=NodeStatus.DONE,
        runs=1,
        level=0,
        kwargs={"deep": copy.deepcopy(deep)},
        output=[copy.deepcopy(deep)],
    )
    d = node.to_dict()
    d["kwargs"]["deep"]["a"][0]["b"][1][1]["c"].append(4)
    d["output"][0]["a"][0]["b"].append(5)
    assert node.kwargs == {"deep": deep}
    assert node.output == [deep]

    source = node.to_dict()
    built = NodeState.from_dict(source)
    source["kwargs"]["deep"]["a"][0]["b"][1][1]["c"].append(4)
    source["output"][0]["a"].append(6)
    assert built.kwargs == {"deep": deep}
    assert built.output == [deep]

    event = Event(1, START, "node_finished", "a", {"nested": [[1], {"x": [2]}]})
    out = event.to_dict()
    out["data"]["nested"][1]["x"].append(3)
    assert event.data == {"nested": [[1], {"x": [2]}]}


# --- summary() (unit) ---------------------------------------------------------


def make_state(nodes: list[str], events: list[Event]) -> RunState:
    """A state with plain pending nodes and the given log."""
    return RunState(
        run_id="r",
        status=RunStatus.CREATED,
        saved_at=START,
        nodes={
            uuid: NodeState(task="t", status=NodeStatus.PENDING, runs=0, level=0)
            for uuid in nodes
        },
        events=events,
    )


def iso(s: float) -> str:
    """The R3 string `summary()` writes for t(s)."""
    return t(s).astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


NO_RUNS = {
    "runs": 0,
    "runtime": 0.0,
    "last_started_at": None,
    "last_finished_at": None,
}


def test_summary_empty_log():
    summary = make_state(["a", "b"], []).summary(now=t(100))
    assert summary == {
        "status": "created",
        "started_at": None,
        "pauses": [],
        "running_seconds": 0.0,
        "paused_seconds": 0.0,
        "nodes": {"a": NO_RUNS, "b": NO_RUNS},
        "counts": {"pending": 2, "ready": 0, "running": 0, "done": 0, "failed": 0},
    }


def test_summary_completed_run_exact():
    state = make_state(
        ["a", "b"],
        [
            ev(1, 0, "run_started"),
            ev(2, 1, "node_started", "a"),
            ev(3, 2, "node_finished", "a", {"runtime": 0.5}),
            ev(4, 3, "node_started", "b"),
            ev(5, 4, "node_finished", "b", {"runtime": 0.25}),
            ev(6, 5, "completed"),
        ],
    )
    summary = state.summary(now=t(100))
    assert summary == {
        "status": "completed",
        "started_at": "2026-01-02T03:04:05Z",
        "pauses": [],
        "running_seconds": 5.0,
        "paused_seconds": 0.0,
        "nodes": {
            "a": {
                "runs": 1,
                "runtime": 0.5,
                "last_started_at": "2026-01-02T03:04:06Z",
                "last_finished_at": "2026-01-02T03:04:07Z",
            },
            "b": {
                "runs": 1,
                "runtime": 0.25,
                "last_started_at": "2026-01-02T03:04:08Z",
                "last_finished_at": "2026-01-02T03:04:09Z",
            },
        },
        "counts": {"pending": 0, "ready": 0, "running": 0, "done": 2, "failed": 0},
    }
    assert list(summary) == [
        "status",
        "started_at",
        "pauses",
        "running_seconds",
        "paused_seconds",
        "nodes",
        "counts",
    ]
    json.dumps(summary, allow_nan=False)


def test_summary_open_pause():
    state = make_state(
        ["a"],
        [
            ev(1, 0, "run_started"),
            ev(2, 1, "node_started", "a"),
            ev(3, 2, "node_finished", "a", {"runtime": 1.0}),
            ev(4, 3, "pause_requested", data={"by": "host"}),
            ev(5, 4, "paused"),
        ],
    )
    summary = state.summary(now=t(34))
    assert summary["status"] == "paused"
    assert summary["pauses"] == [
        {"paused_at": iso(4), "resumed_at": None, "by": "host"}
    ]
    assert list(summary["pauses"][0]) == ["paused_at", "resumed_at", "by"]
    assert summary["running_seconds"] == 4.0
    assert summary["paused_seconds"] == 30.0


def test_summary_closed_pause_then_complete():
    state = make_state(
        ["a"],
        [
            ev(1, 0, "run_started"),
            ev(2, 1, "node_started", "a"),
            ev(3, 2, "node_finished", "a", {"runtime": 1.0}),
            ev(4, 3, "pause_requested", data={"by": "a"}),
            ev(5, 4, "paused"),
            ev(6, 10, "resumed"),
            ev(7, 12, "completed"),
        ],
    )
    summary = state.summary(now=t(100))
    assert summary["status"] == "completed"
    assert summary["pauses"] == [
        {"paused_at": iso(4), "resumed_at": iso(10), "by": "a"}
    ]
    assert summary["paused_seconds"] == 6.0
    assert summary["running_seconds"] == 6.0

    two = make_state(
        [],
        [
            ev(1, 0, "run_started"),
            ev(2, 1, "pause_requested", data={"by": "host"}),
            ev(3, 2, "paused"),
            ev(4, 5, "resumed"),
            ev(5, 6, "pause_requested", data={"by": "b"}),
            ev(6, 7, "paused"),
            ev(7, 9, "resumed"),
            ev(8, 10, "completed"),
        ],
    )
    summary = two.summary(now=t(100))
    assert summary["pauses"] == [
        {"paused_at": iso(2), "resumed_at": iso(5), "by": "host"},
        {"paused_at": iso(7), "resumed_at": iso(9), "by": "b"},
    ]
    assert summary["paused_seconds"] == 5.0
    assert summary["running_seconds"] == 5.0


def test_summary_paused_without_request_has_no_by():
    bare = make_state([], [ev(1, 0, "run_started"), ev(2, 1, "paused")])
    assert bare.summary(now=t(5))["pauses"] == [
        {"paused_at": iso(1), "resumed_at": None, "by": None}
    ]

    no_data = make_state(
        [],
        [
            ev(1, 0, "run_started"),
            ev(2, 1, "pause_requested", data={"by": "host"}),
            ev(3, 2, "pause_requested"),
            ev(4, 3, "paused"),
        ],
    )
    assert no_data.summary(now=t(5))["pauses"][0]["by"] is None

    old_request = make_state(
        [],
        [
            ev(1, 0, "run_started"),
            ev(2, 1, "pause_requested", data={"by": "host"}),
            ev(3, 2, "paused"),
            ev(4, 3, "resumed"),
            ev(5, 4, "paused"),
        ],
    )
    assert [p["by"] for p in old_request.summary(now=t(5))["pauses"]] == [
        "host",
        None,
    ]


def test_summary_failed_then_resumed():
    state = make_state(
        [],
        [
            ev(1, 0, "run_started"),
            ev(2, 2, "failed"),
            ev(3, 10, "resumed"),
            ev(4, 13, "completed"),
        ],
    )
    summary = state.summary(now=t(100))
    assert summary["pauses"] == []
    assert summary["running_seconds"] == 5.0
    assert summary["paused_seconds"] == 0.0
    assert summary["status"] == "completed"


def test_summary_running_counts_to_now():
    events = [ev(1, 0, "run_started"), ev(2, 1, "node_started", "a")]
    summary = make_state(["a"], events).summary(now=t(9))
    assert summary["status"] == "running"
    assert summary["running_seconds"] == 9.0
    assert summary["counts"]["running"] == 1

    pausing = events + [ev(3, 2, "pause_requested", data={"by": "host"})]
    summary = make_state(["a"], pausing).summary(now=t(9))
    assert summary["status"] == "pausing"
    assert summary["running_seconds"] == 9.0
    assert summary["counts"]["running"] == 1


@pytest.mark.parametrize("end", ["paused", "failed", "cancelled"])
def test_summary_cut_off_node_is_ready(end):
    state = make_state(
        ["a", "b"],
        [
            ev(1, 0, "run_started"),
            ev(2, 1, "node_started", "a"),
            ev(3, 2, "node_finished", "a", {"runtime": 1.0}),
            ev(4, 3, "node_started", "b"),
            ev(5, 4, end),
        ],
    )
    counts = state.summary(now=t(10))["counts"]
    assert counts == {"pending": 0, "ready": 1, "running": 0, "done": 1, "failed": 0}


def test_summary_per_node_cycle_and_failure():
    state = make_state(
        ["a", "c"],
        [
            ev(1, 0, "run_started"),
            ev(2, 1, "node_started", "a"),
            ev(3, 2, "node_finished", "a", {"runtime": 0.5}),
            ev(4, 3, "node_started", "a"),
            ev(5, 4, "node_finished", "a", {"runtime": 0.25}),
            ev(6, 5, "node_started", "c"),
            ev(7, 6, "node_failed", "c", {"type": "RuntimeError", "message": "x"}),
            ev(8, 7, "failed"),
        ],
    )
    summary = state.summary(now=t(10))
    assert summary["nodes"] == {
        "a": {
            "runs": 2,
            "runtime": 0.75,
            "last_started_at": iso(3),
            "last_finished_at": iso(4),
        },
        "c": {
            "runs": 1,
            "runtime": 0.0,
            "last_started_at": iso(5),
            "last_finished_at": iso(6),
        },
    }
    assert summary["counts"] == {
        "pending": 0,
        "ready": 0,
        "running": 0,
        "done": 1,
        "failed": 1,
    }


def test_summary_ignores_stored_fields():
    state = RunState(
        run_id="r",
        status=RunStatus.COMPLETED,
        saved_at=START,
        nodes={
            "a": NodeState(
                task="t", status=NodeStatus.DONE, runs=5, level=0, runtime=9.0
            )
        },
    )
    summary = state.summary(now=t(10))
    assert summary["status"] == "created"
    assert summary["nodes"] == {"a": NO_RUNS}
    assert summary["counts"]["pending"] == 1
    assert summary["counts"]["done"] == 0


def test_summary_node_only_in_events():
    state = make_state(
        ["a"],
        [
            ev(1, 0, "run_started"),
            ev(2, 1, "node_started", "z"),
            ev(3, 2, "node_finished", "z", {"runtime": 1.0}),
            ev(4, 3, "node_started", None),
            ev(5, 4, "completed"),
        ],
    )
    summary = state.summary(now=t(10))
    assert list(summary["nodes"]) == ["a", "z"]
    assert summary["nodes"]["z"]["runs"] == 1
    assert summary["counts"] == {
        "pending": 1,
        "ready": 0,
        "running": 0,
        "done": 1,
        "failed": 0,
    }


def test_summary_now_default_and_validation():
    opened = datetime.now(timezone.utc) - timedelta(seconds=10)
    state = RunState(
        run_id="r",
        status=RunStatus.PAUSED,
        saved_at=START,
        events=[Event(1, opened, "paused")],
    )
    before = datetime.now(timezone.utc)
    summary = state.summary()
    after = datetime.now(timezone.utc)
    slack = (after - before).total_seconds() + 1
    assert 10 <= summary["paused_seconds"] <= 10 + slack

    with pytest.raises(ValueError):
        state.summary(now=datetime(2026, 1, 2, 3, 4, 5))

    run = make_state([], [ev(1, 0, "run_started"), ev(2, 1, "paused")])
    plus_five = timezone(timedelta(hours=5))
    assert run.summary(now=t(30).astimezone(plus_five)) == run.summary(now=t(30))


def test_summary_clamps_negative():
    early = make_state([], [ev(1, 0, "run_started"), ev(2, 10, "paused")])
    summary = early.summary(now=t(5))
    assert summary["paused_seconds"] == 0.0
    assert summary["running_seconds"] == 10.0

    backwards = make_state(
        [],
        [
            ev(1, 10, "run_started"),
            ev(2, 5, "paused"),
            ev(3, 2, "resumed"),
            ev(4, 1, "completed"),
        ],
    )
    summary = backwards.summary(now=t(0))
    assert summary["running_seconds"] == 0.0
    assert summary["paused_seconds"] == 0.0


def test_summary_cancelled_only_and_unknown_types():
    cancelled = make_state([], [ev(1, 0, "cancelled")]).summary(now=t(10))
    assert cancelled["status"] == "cancelled"
    assert cancelled["started_at"] is None
    assert cancelled["running_seconds"] == 0.0
    assert cancelled["paused_seconds"] == 0.0

    events = [
        ev(1, 0, "run_started"),
        ev(2, 1, "node_started", "a"),
        ev(3, 2, "node_finished", "a", {"runtime": 1.0}),
        ev(4, 3, "completed"),
    ]
    with_unknown = events[:2] + [ev(9, 1.5, "checkpoint", "a", {"k": 1})] + events[2:]
    plain = make_state(["a"], events).summary(now=t(10))
    state = make_state(["a"], with_unknown)
    kept = copy.deepcopy(state.events)
    assert state.summary(now=t(10)) == plain
    assert state.events == kept


# --- Review Focus: summary inputs the spec implies (unit) ---------------------


def test_summary_events_out_of_seq_order():
    state = make_state(
        ["a"],
        [
            ev(2, 1, "node_started", "a"),
            ev(1, 0, "run_started"),
            ev(3, 2, "node_finished", "a", {"runtime": 1.0}),
        ],
    )
    summary = state.summary(now=t(10))
    assert summary["status"] == "running"
    assert summary["running_seconds"] == 10.0
    assert summary["nodes"]["a"]["runs"] == 1
    assert summary["counts"]["done"] == 1
    assert [event.seq for event in state.events] == [2, 1, 3]


def test_summary_int_runtime_and_missing_runtime():
    state = make_state(
        ["a"],
        [
            ev(1, 0, "run_started"),
            ev(2, 1, "node_started", "a"),
            ev(3, 2, "node_finished", "a", {"runtime": 0}),
            ev(4, 3, "node_started", "a"),
            ev(5, 4, "node_finished", "a", {"runtime": 2}),
            ev(6, 5, "node_started", "a"),
            ev(7, 6, "node_finished", "a"),
            ev(8, 7, "node_started", "a"),
            ev(9, 8, "node_finished", "a", {}),
            ev(10, 9, "completed"),
        ],
    )
    summary = state.summary(now=t(10))
    assert summary["nodes"]["a"]["runtime"] == 2.0
    assert isinstance(summary["nodes"]["a"]["runtime"], float)
    json.dumps(summary, allow_nan=False)


def test_summary_roots_without_nodes_lists_no_nodes():
    state = RunState(
        run_id="r", status=RunStatus.CREATED, saved_at=START, roots=["x", "y"]
    )
    summary = state.summary(now=t(1))
    assert summary["nodes"] == {}
    assert summary["counts"] == {
        "pending": 0,
        "ready": 0,
        "running": 0,
        "done": 0,
        "failed": 0,
    }
