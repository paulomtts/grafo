"""`TreeExecutor.restore(state)` builds a new executor that holds the run a
`RunState` saved: the same nodes, edges, forward targets, hooks, errors, event
log and status, with every task and hook looked up again by its registered
name. It runs nothing and never reads the clock, so `snapshot()` on the
restored executor gives back the state it was restored from."""

import asyncio
import json
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

import pytest

import grafo
import grafo.errors
from grafo import (
    EdgeState,
    ErrorState,
    Event,
    HookRegistry,
    HookState,
    Node,
    NodeState,
    NodeStatus,
    RestoredError,
    RunState,
    RunStatus,
    TaskRegistry,
    TreeExecutor,
    UnregisteredTaskError,
    UnserializableValueError,
)

START = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)


class TickClock:
    """A fake clock: the n-th call (n from 0) returns START + n seconds."""

    def __init__(self) -> None:
        self.calls = 0

    def __call__(self) -> datetime:
        value = START + timedelta(seconds=self.calls)
        self.calls += 1
        return value


class FixedClock:
    """A fake clock that always returns START. Counts its calls."""

    def __init__(self) -> None:
        self.calls = 0

    def __call__(self) -> datetime:
        self.calls += 1
        return START


class DecimalCodec:
    """Saves a Decimal as its string."""

    def encode(self, value: Any) -> Any:
        return str(value)

    def decode(self, data: Any) -> Any:
        return Decimal(data)


@pytest.fixture(autouse=True)
def clean_registries():
    TaskRegistry.clear()
    HookRegistry.clear()
    yield
    TaskRegistry.clear()
    HookRegistry.clear()


def registered_task(name: str) -> Callable[..., Any]:
    """A new coroutine function that returns `name`, registered as `name`."""

    async def coroutine(**kwargs: Any) -> str:
        return name

    TaskRegistry.register(name, coroutine)
    return coroutine


def registered_hook(name: str) -> Callable[..., Any]:
    """A new hook that does nothing, registered as `name`. Takes any arguments,
    so it also works as an `on_before_forward` hook."""

    async def callback(*args: Any, **kwargs: Any) -> None:
        return None

    HookRegistry.register(name, callback)
    return callback


async def drive(executor: TreeExecutor) -> list:
    """Run the tree, failing the test after 3 seconds."""
    return await asyncio.wait_for(executor.run(), timeout=3.0)


def roundtrip(state: RunState) -> RunState:
    """`state` after `to_dict()`, a JSON text round trip and `from_dict()`."""
    return RunState.from_dict(json.loads(json.dumps(state.to_dict(), allow_nan=False)))


def saved_node(task: str = "t", **fields: Any) -> NodeState:
    """A hand-built `NodeState`: pending, never run, level 0, timeout 5."""
    values: dict[str, Any] = {
        "task": task,
        "status": NodeStatus.PENDING,
        "runs": 0,
        "level": 0,
        "timeout": 5,
    }
    values.update(fields)
    return NodeState(**values)


def without_saved_at(state: RunState) -> dict[str, Any]:
    """`state.to_dict()` without the `saved_at` key."""
    data = state.to_dict()
    del data["saved_at"]
    return data


# --- RestoredError and snapshot() (unit) ---------------------------------------


def test_restored_error_exported():
    assert grafo.RestoredError is grafo.errors.RestoredError
    assert "RestoredError" in grafo.__all__
    assert grafo.__all__ == sorted(grafo.__all__)

    error = RestoredError("boom", error_type="ValueError", traceback="tb")

    assert isinstance(error, Exception)
    assert str(error) == "boom"
    assert error.error_type == "ValueError"
    assert error.traceback == "tb"
    assert RestoredError("boom", error_type="ValueError").traceback == ""
    with pytest.raises(TypeError):
        RestoredError("boom", "ValueError")


def test_snapshot_saves_restored_error_type_and_traceback():
    executor = TreeExecutor(clock=FixedClock())
    executor.errors.append(
        RestoredError("m", error_type="TimeoutError", traceback="tb")
    )

    state = executor.snapshot()

    assert state.errors == [
        ErrorState(node=None, type="TimeoutError", message="m", traceback="tb")
    ]


# --- Round trips from real runs (integration) ----------------------------------


async def run_finished_tree() -> tuple[TreeExecutor, dict[str, Node], RunState]:
    """Runs this tree with a FixedClock and returns the executor, its nodes by
    uuid and `snapshot(codec=DecimalCodec())`:

    - root `a` (kwargs: `amount` a Decimal, `ref` the unconnected node `z`;
      `on_after_run` hook `after` whose kwargs hold node `c`);
    - `a -> b` forwarding into `x` through the hook `shout` with kwargs `{"k": 1}`;
    - `a -> c` plain;
    - root `y`, a yielding node that yields 1 then 2.
    """

    async def count():
        yield 1
        yield 2

    async def shout(value: Any, k: int) -> str:
        return f"{value}:{k}"

    TaskRegistry.register("count", count)
    HookRegistry.register("shout", shout)
    after = registered_hook("after")
    z = Node(registered_task("z_task"), uuid="z", timeout=5)
    c = Node(registered_task("c_task"), uuid="c", timeout=5)
    a = Node(
        registered_task("a_task"),
        uuid="a",
        timeout=5,
        kwargs={"amount": Decimal("1.5"), "ref": z},
        on_after_run=(after, {"node": c}),
    )
    b = Node(registered_task("b_task"), uuid="b", timeout=None)
    y = Node(count, uuid="y", timeout=5)
    await a.connect(b, forward="x", on_before_forward=(shout, {"k": 1}))
    await a.connect(c)
    executor = TreeExecutor(uuid="run-1", roots=[a, y], clock=FixedClock())
    await drive(executor)
    state = executor.snapshot(codec=DecimalCodec())
    return executor, {"a": a, "b": b, "c": c, "y": y, "z": z}, state


@pytest.mark.asyncio
async def test_round_trip_finished_run():
    _, _, state = await run_finished_tree()

    restored = TreeExecutor.restore(
        roundtrip(state), codec=DecimalCodec(), clock=FixedClock()
    )

    assert restored.snapshot(codec=DecimalCodec()).to_dict() == state.to_dict()


@pytest.mark.asyncio
async def test_restore_rebuilds_live_objects():
    executor, old, state = await run_finished_tree()

    restored = TreeExecutor.restore(
        roundtrip(state), codec=DecimalCodec(), clock=FixedClock()
    )

    assert restored.name == executor.name == "run-1"
    assert [root.uuid for root in restored.roots] == ["a", "y"]
    a2, y2 = restored.roots
    b2, c2 = a2.children
    z2 = a2.kwargs["ref"]
    assert [b2.uuid, c2.uuid, z2.uuid] == ["b", "c", "z"]
    for node in (a2, b2, c2, y2, z2):
        assert node is not old[node.uuid]
    assert a2.coroutine is old["a"].coroutine
    assert b2._timeout is None
    assert len(b2._parent_events) == 1
    assert b2._parent_events[0] is a2._event
    assert a2._forward_map["b"] == ("x", (HookRegistry.get("shout"), {"k": 1}))
    assert "c" not in a2._forward_map
    assert a2.on_after_run[0] is HookRegistry.get("after")
    assert a2.on_after_run[1]["node"] is c2
    assert a2.kwargs["amount"] == Decimal("1.5")
    assert b2.kwargs["x"] == old["b"].kwargs["x"] == "a_task:1"
    assert [n.metadata.level for n in (a2, b2, c2, y2, z2)] == [0, 1, 1, 0, 0]
    for node in (a2, b2, c2, y2):
        assert node.status is NodeStatus.DONE
        assert node.runs == 1
        assert node.metadata.runtime == state.nodes[node.uuid].runtime
        assert node._event.is_set()
    assert z2.status is NodeStatus.PENDING
    assert z2.runs == 0
    assert not z2._event.is_set()
    assert a2._output == "a_task"
    assert y2._aggregated_output == [1, 2]
    assert y2._output == 2
    assert restored.status is RunStatus.COMPLETED
    assert restored.events == executor.events
    assert restored._terminal_logged is True
    assert restored.errors == []


@pytest.mark.asyncio
async def test_restore_after_registry_cleared_and_refilled():
    async def src() -> int:
        return 3

    async def dst(**kwargs: Any) -> Any:
        return kwargs

    async def inc(value: int, by: int) -> int:
        return value + by

    async def note() -> None:
        return None

    TaskRegistry.register("src", src)
    TaskRegistry.register("dst", dst)
    HookRegistry.register("inc", inc)
    HookRegistry.register("note", note)
    s = Node(src, uuid="s", timeout=5, on_before_run=(note, None))
    d = Node(dst, uuid="d", timeout=5)
    await s.connect(d, forward="v", on_before_forward=(inc, {"by": 2}))
    executor = TreeExecutor(uuid="run-2", roots=[s], clock=FixedClock())
    await drive(executor)
    blob = json.dumps(executor.snapshot().to_dict())
    first = json.loads(blob)

    # A new process: empty registries, new function objects under the same names.
    TaskRegistry.clear()
    HookRegistry.clear()

    async def new_src() -> int:
        return 3

    async def new_dst(**kwargs: Any) -> Any:
        return kwargs

    async def new_inc(value: int, by: int) -> int:
        return value + by

    async def new_note() -> None:
        return None

    TaskRegistry.register("src", new_src)
    TaskRegistry.register("dst", new_dst)
    HookRegistry.register("inc", new_inc)
    HookRegistry.register("note", new_note)

    restored = TreeExecutor.restore(
        RunState.from_dict(json.loads(blob)), clock=FixedClock()
    )

    s2 = restored.roots[0]
    d2 = s2.children[0]
    assert s2.coroutine is new_src
    assert d2.coroutine is new_dst
    assert s2.on_before_run == (new_note, {})
    assert s2._forward_map["d"] == ("v", (new_inc, {"by": 2}))
    assert d2.kwargs == {"v": 5}
    assert restored.snapshot().to_dict() == first


@pytest.mark.asyncio
async def test_round_trip_failed_run():
    async def bad_task() -> None:
        await asyncio.sleep(0.01)  # so that `slow` has started when this fails
        raise ValueError("boom")

    async def slow_task() -> str:
        await asyncio.sleep(0.1)
        return "slow"

    TaskRegistry.register("bad_task", bad_task)
    TaskRegistry.register("slow_task", slow_task)
    r = Node(registered_task("r_task"), uuid="r", timeout=5)
    bad = Node(bad_task, uuid="bad", timeout=5)
    slow = Node(slow_task, uuid="slow", timeout=5)
    late = Node(registered_task("late_task"), uuid="late", timeout=5)
    await r.connect(bad)
    await r.connect(slow)
    await slow.connect(late)
    executor = TreeExecutor(uuid="run-3", roots=[r], clock=FixedClock())
    await drive(executor)
    state = executor.snapshot()

    restored = TreeExecutor.restore(roundtrip(state), clock=FixedClock())

    assert len(restored.errors) == 1
    error = restored.errors[0]
    assert isinstance(error, RestoredError)
    assert str(error) == "boom"
    assert error.error_type == "ValueError"
    assert error.traceback == state.errors[0].traceback
    second = restored.snapshot()
    assert second.errors == state.errors
    assert second.errors[0].node == "bad"
    bad2 = restored.roots[0].children[0]
    assert bad2.uuid == "bad"
    assert bad2.status is NodeStatus.FAILED
    assert not bad2._event.is_set()
    assert restored.status is RunStatus.FAILED
    assert restored._terminal_logged is True
    assert second.to_dict() == state.to_dict()


@pytest.mark.asyncio
async def test_round_trip_mid_run_snapshot():
    holder: dict[str, Any] = {}

    async def fast() -> str:
        await asyncio.sleep(0.01)
        return "a"

    async def sleepy() -> str:
        await asyncio.sleep(0.2)
        return "s"

    async def take_snapshot() -> None:
        holder["state"] = holder["ex"].snapshot()

    TaskRegistry.register("fast", fast)
    TaskRegistry.register("sleepy", sleepy)
    HookRegistry.register("take_snapshot", take_snapshot)
    a = Node(fast, uuid="a", timeout=5, on_after_run=(take_snapshot, None))
    s = Node(sleepy, uuid="s", timeout=5)
    executor = TreeExecutor(uuid="run-4", roots=[a, s])
    holder["ex"] = executor
    await drive(executor)
    state = holder["state"]

    restored = TreeExecutor.restore(roundtrip(state))

    assert restored.status is RunStatus.RUNNING
    for root in restored.roots:
        assert root.status is NodeStatus.READY
        assert root.runs == 1
        assert not root._event.is_set()
    assert restored._terminal_logged is False
    assert without_saved_at(restored.snapshot()) == without_saved_at(state)


@pytest.mark.asyncio
async def test_round_trip_diamond():
    r = Node(registered_task("r_task"), uuid="r", timeout=5)
    p = Node(registered_task("p_task"), uuid="p", timeout=5)
    q = Node(registered_task("q_task"), uuid="q", timeout=5)
    d = Node(registered_task("d_task"), uuid="d", timeout=5)
    await r.connect(p)
    await r.connect(q)
    await p.connect(d)
    await q.connect(d)
    executor = TreeExecutor(uuid="run-5", roots=[r], clock=FixedClock())
    await drive(executor)
    state = executor.snapshot()

    restored = TreeExecutor.restore(roundtrip(state), clock=FixedClock())

    p2, q2 = restored.roots[0].children
    assert p2.children[0] is q2.children[0]
    d2 = p2.children[0]
    assert len(d2._parent_events) == 2
    assert d2._parent_events[0] is p2._event
    assert d2._parent_events[1] is q2._event
    assert d2.metadata.level == 2
    assert restored.snapshot().to_dict() == state.to_dict()


# --- Hand-built states (unit, no event loop) ----------------------------------


def test_restore_fires_no_hook_and_reads_no_clock():
    calls: dict[str, int] = {}

    def counting(name: str) -> Callable[..., Any]:
        """Counts at call time, so a call whose coroutine is never awaited
        is counted too."""
        calls[name] = 0

        def callback(*args: Any, **kwargs: Any) -> Any:
            calls[name] += 1
            return asyncio.sleep(0)

        return callback

    TaskRegistry.register("t", counting("task"))
    for name in ("conn", "disc", "before", "after", "fwd"):
        HookRegistry.register(name, counting(name))
    state = RunState(
        run_id="r1",
        status=RunStatus.RUNNING,
        saved_at=START,
        roots=["a"],
        nodes={
            "a": saved_node(
                on_connect=HookState(hook="conn"),
                on_disconnect=HookState(hook="disc"),
                on_before_run=HookState(hook="before"),
                on_after_run=HookState(hook="after", kwargs={"n": 1}),
            ),
            "b": saved_node(level=1),
        },
        edges=[
            EdgeState(
                parent="a",
                child="b",
                forward="x",
                on_before_forward=HookState(hook="fwd"),
            )
        ],
        events=[
            Event(seq=1, at=START, type="run_started"),
            Event(seq=2, at=START, type="node_started", node="a", data={"k": 1}),
        ],
    )
    before = state.to_dict()
    clock = TickClock()

    restored = TreeExecutor.restore(state, clock=clock)

    assert calls == {"task": 0, "conn": 0, "disc": 0, "before": 0, "after": 0, "fwd": 0}
    assert clock.calls == 0
    assert restored.events == state.events
    assert state.to_dict() == before
    assert restored.roots[0].children[0].uuid == "b"


def test_restore_shares_nothing_with_state():
    registered_task("t")
    registered_hook("h")
    state = RunState(
        run_id="r1",
        status=RunStatus.RUNNING,
        saved_at=START,
        roots=["a"],
        nodes={
            "a": saved_node(
                kwargs={"items": [1, 2]},
                on_after_run=HookState(hook="h", kwargs={"opts": {"v": 1}}),
            )
        },
        events=[Event(seq=1, at=START, type="run_started", data={"k": 1})],
    )
    before = state.to_dict()

    # Changes to the restored executor do not reach the state.
    restored = TreeExecutor.restore(state)
    a = restored.roots[0]
    a.kwargs["items"].append(4)
    a.on_after_run[1]["opts"]["v"] = 9
    restored._events[0].data["k"] = 9
    assert state.to_dict() == before

    # Changes to the state do not reach a restored executor.
    restored = TreeExecutor.restore(state)
    a = restored.roots[0]
    state.events[0].data["k"] = 99
    state.nodes["a"].kwargs["items"].append(3)
    state.nodes["a"].on_after_run.kwargs["opts"]["v"] = 2
    assert restored.events[0].data == {"k": 1}
    assert a.kwargs == {"items": [1, 2]}
    assert a.on_after_run[1] == {"opts": {"v": 1}}


def test_restore_running_status_becomes_ready():
    registered_task("t")
    state = RunState(
        run_id="r1",
        status=RunStatus.RUNNING,
        saved_at=START,
        roots=["a"],
        nodes={"a": saved_node(status=NodeStatus.RUNNING, runs=1)},
    )

    restored = TreeExecutor.restore(state)

    a = restored.roots[0]
    assert a.status is NodeStatus.READY
    assert a.runs == 1
    assert not a._event.is_set()
    assert restored.snapshot().nodes["a"].status is NodeStatus.READY


def test_restore_self_reference_cycle_and_duplicate_edge():
    registered_task("t")
    state = RunState(
        run_id="r1",
        status=RunStatus.CREATED,
        saved_at=START,
        roots=["a"],
        # `b` is listed first and refers to `a`, which comes after it.
        nodes={
            "b": saved_node(level=5, kwargs={"parent": {"$node": "a"}}),
            "a": saved_node(level=0, kwargs={"me": {"$node": "a"}}),
        },
        # The order `snapshot()` writes: `a`'s edges, then `b`'s.
        edges=[
            EdgeState(parent="a", child="b"),
            EdgeState(parent="a", child="b"),
            EdgeState(parent="b", child="a"),
        ],
    )

    restored = TreeExecutor.restore(state)

    a = restored.roots[0]
    b = a.children[0]
    assert a.kwargs["me"] is a
    assert b.kwargs["parent"] is a
    assert len(a.children) == 2
    assert a.children[1] is b
    assert len(b._parent_events) == 2
    assert all(event is a._event for event in b._parent_events)
    assert len(a._parent_events) == 1
    assert a._parent_events[0] is b._event
    assert b.children == [a]
    assert a.metadata.level == 0
    assert b.metadata.level == 5
    assert restored.snapshot().edges == state.edges


def test_restore_empty_run_and_subclass():
    state = RunState(run_id="r1", status=RunStatus.CREATED, saved_at=START)

    restored = TreeExecutor.restore(state)

    assert type(restored) is TreeExecutor
    assert restored.name == "r1"
    assert restored.description == ""
    assert restored.roots == []
    assert restored.errors == []
    assert restored.events == []
    assert restored.status is RunStatus.CREATED
    assert restored._terminal_logged is False
    assert without_saved_at(restored.snapshot()) == without_saved_at(state)

    class MyExecutor(TreeExecutor):
        pass

    assert isinstance(MyExecutor.restore(state), MyExecutor)
    with pytest.raises(TypeError):
        TreeExecutor.restore(state, None)


def test_restore_error_node_kept_when_not_in_nodes():
    errors = [
        ErrorState(node="gone", type="KeyError", message="'k'", traceback="tb"),
        ErrorState(node=None, type="RuntimeError", message="clock", traceback="tb2"),
    ]
    state = RunState(
        run_id="r1", status=RunStatus.FAILED, saved_at=START, errors=errors
    )

    restored = TreeExecutor.restore(state)

    assert [type(e) for e in restored.errors] == [RestoredError, RestoredError]
    assert [str(e) for e in restored.errors] == ["'k'", "clock"]
    assert restored.snapshot().errors == errors


def test_restore_keeps_timeout():
    registered_task("t")
    state = RunState(
        run_id="r1",
        status=RunStatus.CREATED,
        saved_at=START,
        roots=["a", "b"],
        nodes={"a": saved_node(timeout=None), "b": saved_node(timeout=7.5)},
    )

    restored = TreeExecutor.restore(state)

    assert [root._timeout for root in restored.roots] == [None, 7.5]


def test_restore_hook_with_empty_kwargs():
    hook = registered_hook("h")
    registered_task("t")
    state = RunState(
        run_id="r1",
        status=RunStatus.CREATED,
        saved_at=START,
        roots=["a"],
        nodes={"a": saved_node(on_after_run=HookState(hook="h"))},
    )

    restored = TreeExecutor.restore(state)

    assert restored.roots[0].on_after_run == (hook, {})
    assert restored.snapshot().nodes["a"].on_after_run == HookState(hook="h")


def test_restore_yielding_output_through_codec():
    async def gen():
        yield Decimal("0.5")

    TaskRegistry.register("gen", gen)
    state = RunState(
        run_id="r1",
        status=RunStatus.COMPLETED,
        saved_at=START,
        roots=["y"],
        nodes={
            "y": saved_node(
                "gen",
                status=NodeStatus.DONE,
                runs=1,
                output=[{"$codec": "1.5"}, {"$codec": "2.5"}],
            )
        },
    )

    restored = TreeExecutor.restore(state, codec=DecimalCodec())

    y = restored.roots[0]
    assert y._aggregated_output == [Decimal("1.5"), Decimal("2.5")]
    assert y._output == Decimal("2.5")
    assert y._event.is_set()
    saved = restored.snapshot(codec=DecimalCodec()).nodes["y"]
    assert saved.output == [{"$codec": "1.5"}, {"$codec": "2.5"}]


@pytest.mark.parametrize(
    ("last_event", "terminal"),
    [
        ("completed", True),
        ("failed", True),
        ("cancelled", True),
        ("node_started", False),
    ],
)
def test_restore_terminal_flag(last_event, terminal):
    state = RunState(
        run_id="r1",
        status=RunStatus.RUNNING,
        saved_at=START,
        events=[
            Event(seq=1, at=START, type="run_started"),
            Event(seq=2, at=START, type=last_event, node="a"),
        ],
    )

    restored = TreeExecutor.restore(state)

    assert restored._terminal_logged is terminal


# --- Failures (unit) ----------------------------------------------------------


def missing_task() -> RunState:
    """Node `a` names the task `missing`."""
    return RunState(
        run_id="r1",
        status=RunStatus.CREATED,
        saved_at=START,
        roots=["a"],
        nodes={"a": saved_node("missing")},
    )


def missing_node_hook() -> RunState:
    """Node `a` has an `on_after_run` hook named `missing`."""
    registered_task("t")
    return RunState(
        run_id="r1",
        status=RunStatus.CREATED,
        saved_at=START,
        roots=["a"],
        nodes={"a": saved_node(on_after_run=HookState(hook="missing"))},
    )


def missing_forward_hook() -> RunState:
    """The edge `a -> b` forwards through a hook named `missing`."""
    registered_task("t")
    return RunState(
        run_id="r1",
        status=RunStatus.CREATED,
        saved_at=START,
        roots=["a"],
        nodes={"a": saved_node(), "b": saved_node(level=1)},
        edges=[
            EdgeState(
                parent="a",
                child="b",
                forward="x",
                on_before_forward=HookState(hook="missing"),
            )
        ],
    )


@pytest.mark.parametrize(
    ("build", "slot"),
    [
        (missing_task, "coroutine"),
        (missing_node_hook, "on_after_run"),
        (missing_forward_hook, "on_before_forward['b']"),
    ],
    ids=["task", "node-hook", "forward-hook"],
)
def test_restore_unregistered_names(build, slot):
    state = build()

    with pytest.raises(UnregisteredTaskError) as info:
        TreeExecutor.restore(state)

    message = str(info.value)
    assert message.startswith(f"Cannot restore node 'a', {slot}: ")
    assert "'missing'" in message
    cause = info.value.__cause__
    assert isinstance(cause, UnregisteredTaskError)
    assert cause is not info.value
    assert message.endswith(str(cause))


class BrokenCodec:
    """A codec whose `decode` always raises."""

    def encode(self, value: Any) -> Any:
        return str(value)

    def decode(self, data: Any) -> Any:
        raise ValueError("bad payload")


@pytest.mark.parametrize(
    ("fields", "codec", "slot", "path"),
    [
        ({"kwargs": {"v": {"$codec": "1"}}}, None, "kwargs", "$['v']"),
        (
            {"on_after_run": HookState(hook="h", kwargs={"n": {"$node": "ghost"}})},
            None,
            "on_after_run.kwargs",
            "$['n']",
        ),
        ({"output": {"$codec": "x"}}, BrokenCodec(), "output", "$"),
    ],
    ids=["kwargs-no-codec", "hook-kwargs-unknown-node", "output-codec-raises"],
)
def test_restore_decode_errors_name_node_and_slot(fields, codec, slot, path):
    registered_task("t")
    registered_hook("h")
    state = RunState(
        run_id="r1",
        status=RunStatus.CREATED,
        saved_at=START,
        roots=["a"],
        nodes={"a": saved_node(**fields)},
    )

    with pytest.raises(UnserializableValueError) as info:
        TreeExecutor.restore(state, codec=codec)

    assert info.value.node == "a"
    assert info.value.slot == slot
    assert info.value.path == path
    cause = info.value.__cause__
    assert isinstance(cause, UnserializableValueError)
    assert cause.path == path
    assert str(info.value) == f"Cannot restore node 'a', {slot}: {cause}"


@pytest.mark.parametrize(
    ("roots", "edges", "message"),
    [
        (["ghost"], [], "Cannot restore run 'r1': root 'ghost' is not in nodes."),
        (
            ["a"],
            [EdgeState(parent="ghost", child="a")],
            "Cannot restore run 'r1': edge 0 from 'ghost' is not in nodes.",
        ),
        (
            ["a"],
            [EdgeState(parent="a", child="ghost")],
            "Cannot restore run 'r1': edge 0 to 'ghost' is not in nodes.",
        ),
    ],
    ids=["root", "edge-from", "edge-to"],
)
def test_restore_structure_errors(roots, edges, message):
    # `missing` is not registered: the structure check must run first.
    state = RunState(
        run_id="r1",
        status=RunStatus.CREATED,
        saved_at=START,
        roots=roots,
        nodes={"a": saved_node("missing")},
        edges=edges,
    )

    with pytest.raises(ValueError) as info:
        TreeExecutor.restore(state)

    assert str(info.value) == message


def test_restore_yielding_output_must_be_a_list():
    async def gen():
        yield 1

    TaskRegistry.register("gen", gen)

    def state_with_output(output: Any) -> RunState:
        return RunState(
            run_id="r1",
            status=RunStatus.CREATED,
            saved_at=START,
            roots=["y"],
            nodes={"y": saved_node("gen", output=output)},
        )

    with pytest.raises(UnserializableValueError) as info:
        TreeExecutor.restore(state_with_output(5))

    assert str(info.value) == (
        "Cannot restore node 'y', output: a yielding node's output must be a "
        "list, got 'int'."
    )
    assert info.value.node == "y"
    assert info.value.slot == "output"
    assert info.value.path == "$"

    restored = TreeExecutor.restore(state_with_output([]))

    y = restored.roots[0]
    assert y._aggregated_output == []
    assert y._output is None
