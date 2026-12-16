"""`TreeExecutor.snapshot()` saves the whole run, at any time, as one
`RunState` of JSON-safe data: the nodes, their encoded inputs and outputs,
the registered names of their functions, the edges as they are now, the
errors with the node that raised each one, and the event log."""

import asyncio
import dataclasses
import json
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

import pytest

import grafo
import grafo.errors
from grafo import (
    Chunk,
    EdgeState,
    ErrorState,
    HookRegistry,
    HookState,
    Node,
    NodeStatus,
    RunState,
    RunStatus,
    TaskRegistry,
    TreeExecutor,
    UnregisteredTaskError,
    UnserializableNodeError,
    UnserializableValueError,
)
from grafo._internal.encoding import encode

START = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)


class TickClock:
    """A fake clock: the n-th call (n from 0) returns START + n seconds."""

    def __init__(self) -> None:
        self.calls = 0

    def __call__(self) -> datetime:
        value = START + timedelta(seconds=self.calls)
        self.calls += 1
        return value


class FailingClock:
    """Like TickClock, but raises RuntimeError("clock") on the call numbers in
    `fail_on` (1-based), or on every call with `always=True`."""

    def __init__(self, fail_on: tuple[int, ...] = (), always: bool = False) -> None:
        self.calls = 0
        self.fail_on = fail_on
        self.always = always

    def __call__(self) -> datetime:
        self.calls += 1
        if self.always or self.calls in self.fail_on:
            raise RuntimeError("clock")
        return START + timedelta(seconds=self.calls - 1)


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


def node_refs(value: Any) -> list[str]:
    """Every uuid in a `{"$node": uuid}` marker anywhere inside `value`."""
    if isinstance(value, dict):
        if list(value) == ["$node"]:
            return [value["$node"]]
        return [uuid for item in value.values() for uuid in node_refs(item)]
    if isinstance(value, list):
        return [uuid for item in value for uuid in node_refs(item)]
    return []


# --- Error class and exports (unit) -------------------------------------------


def test_unserializable_node_error_exported():
    assert grafo.UnserializableNodeError is grafo.errors.UnserializableNodeError
    assert "UnserializableNodeError" in grafo.__all__
    assert grafo.__all__ == sorted(grafo.__all__)

    error = UnserializableNodeError("m", node="a", slot="coroutine")
    assert error.node == "a"
    assert error.slot == "coroutine"
    assert str(error) == "m"

    with pytest.raises(TypeError):
        UnserializableNodeError("m", "a", "coroutine")  # type: ignore[misc]


def test_unserializable_value_error_node_and_slot_optional():
    plain = UnserializableValueError("m", path="$")
    assert plain.path == "$"
    assert plain.node is None
    assert plain.slot is None

    named = UnserializableValueError("m", path="$['o']", node="a", slot="kwargs")
    assert named.path == "$['o']"
    assert named.node == "a"
    assert named.slot == "kwargs"


# --- encode() collects the Nodes it meets (unit) ------------------------------


def test_encode_collects_nodes_in_order():
    a = Node(registered_task("a"), uuid="a", timeout=5)
    b = Node(registered_task("b"), uuid="b", timeout=5)
    calls: list[int] = []
    found: list[Node] = []

    data = encode({"x": a, "y": [lambda: calls.append(1) or b], "z": a}, found=found)

    assert data == {"x": {"$node": "a"}, "y": [{"$node": "b"}], "z": {"$node": "a"}}
    assert found == [a, b, a]
    assert calls == [1]
    assert encode({"x": a}) == {"x": {"$node": "a"}}


# --- What snapshot() saves (integration) --------------------------------------


@pytest.mark.asyncio
async def test_snapshot_before_run():
    async def b_task(x: Any) -> Any:
        return x

    TaskRegistry.register("b_task", b_task)
    forward_hook = registered_hook("double")
    a = Node(registered_task("a_task"), uuid="a", timeout=5)
    b = Node(b_task, uuid="b", timeout=7)
    c = Node(registered_task("c_task"), uuid="c", timeout=None)
    await a.connect(b, forward="x", on_before_forward=(forward_hook, {"k": 1}))
    await a.connect(c)
    clock = TickClock()
    executor = TreeExecutor(uuid="run-1", roots=[a], clock=clock)

    state = executor.snapshot()

    assert isinstance(state, RunState)
    assert state.run_id == "run-1"
    assert state.status is RunStatus.CREATED
    assert state.saved_at == START
    assert clock.calls == 1
    assert state.roots == ["a"]
    assert list(state.nodes) == ["a", "b", "c"]
    assert [n.task for n in state.nodes.values()] == ["a_task", "b_task", "c_task"]
    assert [n.level for n in state.nodes.values()] == [0, 1, 1]
    assert [n.timeout for n in state.nodes.values()] == [5, 7, None]
    for saved in state.nodes.values():
        assert saved.status is NodeStatus.PENDING
        assert saved.runs == 0
        assert saved.output is None
        assert saved.kwargs == {}
        assert saved.runtime == 0.0
        assert isinstance(saved.runtime, float)
    assert state.edges == [
        EdgeState(
            parent="a",
            child="b",
            forward="x",
            on_before_forward=HookState(hook="double", kwargs={"k": 1}),
        ),
        EdgeState(parent="a", child="c"),
    ]
    assert state.events == []
    assert state.errors == []
    assert executor.events == []


@pytest.mark.asyncio
async def test_snapshot_finished_run():
    async def produce() -> int:
        return 5

    async def consume(ref: Node, x: int) -> int:
        return x + 1

    async def count():
        yield 1
        yield 2

    TaskRegistry.register("produce", produce)
    TaskRegistry.register("consume", consume)
    TaskRegistry.register("count", count)
    a = Node(produce, uuid="a", timeout=5)
    b = Node(consume, uuid="b", kwargs={"ref": a}, timeout=5)
    y = Node(count, uuid="y", timeout=5)
    await a.connect(b, forward="x")
    executor = TreeExecutor(roots=[a, y])
    await drive(executor)

    state = executor.snapshot()

    assert state.status is RunStatus.COMPLETED
    assert list(state.nodes) == ["a", "y", "b"]
    for saved in state.nodes.values():
        assert saved.status is NodeStatus.DONE
        assert saved.runs == 1
        assert isinstance(saved.runtime, float)
        assert saved.runtime > 0
    assert state.nodes["a"].output == 5
    assert state.nodes["y"].output == [1, 2]
    assert state.nodes["b"].output == 6
    assert state.nodes["b"].kwargs == {"ref": {"$node": "a"}, "x": 5}
    assert state.edges == [EdgeState(parent="a", child="b", forward="x")]
    assert state.events == executor.events
    text = json.dumps(state.to_dict(), allow_nan=False)
    assert RunState.from_dict(json.loads(text)) == state


@pytest.mark.asyncio
async def test_snapshot_failed_run():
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
    executor = TreeExecutor(roots=[r])
    await drive(executor)

    state = executor.snapshot()

    assert state.status is RunStatus.FAILED
    assert state.nodes["r"].status is NodeStatus.DONE
    assert state.nodes["bad"].status is NodeStatus.FAILED
    assert state.nodes["slow"].status is NodeStatus.DONE
    assert state.nodes["late"].status is late.status
    assert state.nodes["late"].runs == 0
    assert len(state.errors) == 1
    error = state.errors[0]
    assert error == ErrorState(
        node="bad", type="ValueError", message="boom", traceback=error.traceback
    )
    assert error.traceback.startswith("Traceback")
    assert "ValueError: boom" in error.traceback
    failed = [event for event in state.events if event.type == "node_failed"]
    assert [event.node for event in failed] == [error.node]


@pytest.mark.asyncio
async def test_snapshot_clock_error_has_no_node():
    a = Node(registered_task("a_task"), uuid="a", timeout=5)
    executor = TreeExecutor(roots=[a], clock=FailingClock(fail_on=(2,)))
    await drive(executor)
    assert [str(e) for e in executor.errors] == ["clock"]

    state = executor.snapshot()

    assert len(state.errors) == 1
    assert state.errors[0].node is None
    assert state.errors[0].type == "RuntimeError"
    assert state.errors[0].message == "clock"


async def _mid_run_tree(take: bool) -> tuple[TreeExecutor, Node, dict[str, Any]]:
    """Roots `a` (fast; its `on_after_run` hook takes a snapshot when `take`)
    and `s` (sleeps 0.2 s, so it is still running then). Runs the tree."""
    holder: dict[str, Any] = {}

    async def fast() -> str:
        await asyncio.sleep(0.01)
        return "a"

    async def sleepy() -> str:
        await asyncio.sleep(0.2)
        return "s"

    async def take_snapshot() -> None:
        if take:
            holder["state"] = holder["ex"].snapshot()

    TaskRegistry.register("fast", fast)
    TaskRegistry.register("sleepy", sleepy)
    HookRegistry.register("take_snapshot", take_snapshot)
    a = Node(fast, uuid="a", timeout=5, on_after_run=(take_snapshot, None))
    s = Node(sleepy, uuid="s", timeout=5)
    executor = TreeExecutor(roots=[a, s])
    holder["ex"] = executor
    await drive(executor)
    TaskRegistry.clear()
    HookRegistry.clear()
    return executor, a, holder


@pytest.mark.asyncio
async def test_snapshot_mid_run_from_hook():
    executor, a, holder = await _mid_run_tree(take=True)
    plain, _, _ = await _mid_run_tree(take=False)

    state = holder["state"]
    assert state.status is RunStatus.RUNNING
    assert state.nodes["a"].status is NodeStatus.READY
    assert state.nodes["a"].runs == 1
    assert state.nodes["a"].on_after_run == HookState(hook="take_snapshot")
    assert state.nodes["s"].status is NodeStatus.READY
    assert state.nodes["s"].runs == 1
    types = [event.type for event in state.events]
    assert "completed" not in types
    assert "node_finished" not in types
    assert a.status is NodeStatus.DONE
    assert executor.status is RunStatus.COMPLETED
    assert [(e.type, e.node) for e in executor.events] == [
        (e.type, e.node) for e in plain.events
    ]


@pytest.mark.asyncio
async def test_snapshot_does_not_mutate():
    a = Node(registered_task("a_task"), uuid="a", kwargs={"n": 1}, timeout=5)
    b = Node(registered_task("b_task"), uuid="b", timeout=5)
    await a.connect(b)
    clock = TickClock()
    executor = TreeExecutor(roots=[a], clock=clock)
    await drive(executor)
    status = executor.status
    events = executor.events
    errors = list(executor.errors)
    nodes = [
        (n.status, n.runs, dict(n.kwargs), list(n.children), n._output) for n in (a, b)
    ]
    calls = clock.calls

    first = executor.snapshot()
    assert clock.calls == calls + 1
    second = executor.snapshot()
    assert clock.calls == calls + 2

    assert executor.status is status
    assert executor.events == events
    assert list(executor.errors) == errors
    assert [
        (n.status, n.runs, dict(n.kwargs), list(n.children), n._output) for n in (a, b)
    ] == nodes
    assert second.saved_at == first.saved_at + timedelta(seconds=1)
    assert dataclasses.replace(second, saved_at=first.saved_at) == first


@pytest.mark.asyncio
async def test_snapshot_redirect_hook_pattern():
    async def process_success(flag: bool) -> str:
        return f"Success: {flag}"

    async def process_failure(flag: bool) -> str:
        return f"Failure: {flag}"

    async def router_coroutine(data: str) -> bool:
        return len(data) > 5

    async def redirect_callback(
        router_node: Node, success_node: Node, failure_node: Node
    ) -> None:
        if router_node.output:
            await router_node.redirect([success_node])
        else:
            await router_node.redirect([failure_node])

    for fn in (process_success, process_failure, router_coroutine):
        TaskRegistry.register(fn.__name__, fn)
    HookRegistry.register("redirect_callback", redirect_callback)
    success = Node(process_success, uuid="success", timeout=5)
    failure = Node(process_failure, uuid="failure", timeout=5)
    router = Node(router_coroutine, uuid="router", kwargs={"data": "input"}, timeout=5)
    router.on_after_run = (
        redirect_callback,
        {
            "router_node": lambda: router,
            "success_node": success,
            "failure_node": failure,
        },
    )
    await router.connect(success, forward=Node.AUTO)
    await router.connect(failure, forward=Node.AUTO)
    executor = TreeExecutor(roots=[router])
    hook_state = HookState(
        hook="redirect_callback",
        kwargs={
            "router_node": {"$node": "router"},
            "success_node": {"$node": "success"},
            "failure_node": {"$node": "failure"},
        },
    )

    before = executor.snapshot()
    assert before.nodes["router"].on_after_run == hook_state
    assert before.edges == [
        EdgeState(parent="router", child="success", forward="flag"),
        EdgeState(parent="router", child="failure", forward="flag"),
    ]

    await drive(executor)
    after = executor.snapshot()

    assert after.nodes["router"].on_after_run == hook_state
    assert "success" in after.nodes
    assert "failure" in after.nodes
    assert after.nodes["success"].status is NodeStatus.PENDING
    refs = node_refs(after.to_dict())
    assert refs
    assert set(refs) <= set(after.nodes)


@pytest.mark.asyncio
async def test_snapshot_saves_referenced_unreachable_node():
    z = Node(registered_task("z_task"), uuid="z", timeout=5)
    w = Node(registered_task("w_task"), uuid="w", timeout=5)
    zc = Node(registered_task("zc_task"), uuid="zc", timeout=5)
    u = Node(registered_task("u_task"), uuid="u", timeout=5)
    await z.connect(zc)
    calls: list[int] = []
    a = Node(
        registered_task("a_task"),
        uuid="a",
        kwargs={"z": lambda: calls.append(1) or z},
        timeout=5,
        on_before_run=(registered_hook("before"), {"w": w}),
    )
    executor = TreeExecutor(roots=[a])

    state = executor.snapshot()

    assert list(state.nodes) == ["a", "z", "w", "zc"]
    assert u.uuid not in state.nodes
    assert state.nodes["a"].kwargs == {"z": {"$node": "z"}}
    assert state.nodes["a"].on_before_run == HookState(
        hook="before", kwargs={"w": {"$node": "w"}}
    )
    assert state.edges == [EdgeState(parent="z", child="zc")]
    assert calls == [1]
    executor.snapshot()
    assert calls == [1, 1]


@pytest.mark.asyncio
async def test_snapshot_cycle_terminates():
    a = Node(registered_task("a_task"), uuid="a", timeout=5)
    b = Node(registered_task("b_task"), uuid="b", timeout=5)
    await a.connect(b)
    await b.connect(a)
    executor = TreeExecutor(roots=[a])

    state = executor.snapshot()

    assert list(state.nodes) == ["a", "b"]
    assert state.edges == [
        EdgeState(parent="a", child="b"),
        EdgeState(parent="b", child="a"),
    ]


@pytest.mark.asyncio
async def test_snapshot_with_codec():
    a = Node(
        registered_task("a_task"),
        uuid="a",
        kwargs={"amount": Decimal("1.5")},
        timeout=5,
    )
    executor = TreeExecutor(roots=[a])

    state = executor.snapshot(codec=DecimalCodec())

    assert state.nodes["a"].kwargs == {"amount": {"$codec": "1.5"}}
    json.dumps(state.to_dict(), allow_nan=False)
    with pytest.raises(UnserializableValueError):
        executor.snapshot()


def test_snapshot_no_roots():
    executor = TreeExecutor()

    state = executor.snapshot()

    assert state.run_id == executor.name
    assert state.status is RunStatus.CREATED
    assert state.description == ""
    assert state.roots == []
    assert state.nodes == {}
    assert state.edges == []
    assert state.errors == []
    assert state.events == []


# --- Review Focus: inputs the spec implies (integration) ----------------------


@pytest.mark.asyncio
async def test_snapshot_node_whose_kwargs_hold_itself():
    a = Node(registered_task("a_task"), uuid="a", timeout=5)
    a.kwargs = {"node": a}
    executor = TreeExecutor(roots=[a])

    state = executor.snapshot()

    assert list(state.nodes) == ["a"]
    assert state.nodes["a"].kwargs == {"node": {"$node": "a"}}


@pytest.mark.asyncio
async def test_snapshot_from_inside_a_running_node():
    holder: dict[str, Any] = {}

    async def look() -> str:
        holder["state"] = holder["ex"].snapshot()
        return "done"

    TaskRegistry.register("look", look)
    a = Node(look, uuid="a", timeout=5)
    executor = TreeExecutor(roots=[a])
    holder["ex"] = executor
    await drive(executor)

    assert executor.errors == []
    assert a.status is NodeStatus.DONE
    state = holder["state"]
    assert state.status is RunStatus.RUNNING
    assert state.nodes["a"].status is NodeStatus.READY
    assert state.nodes["a"].runs == 1
    assert state.nodes["a"].output is None


def test_snapshot_hook_with_none_fixed_kwargs():
    a = Node(
        registered_task("a_task"),
        uuid="a",
        timeout=5,
        on_connect=(registered_hook("joined"), None),
    )
    executor = TreeExecutor(roots=[a])

    state = executor.snapshot()

    assert state.nodes["a"].on_connect == HookState(hook="joined", kwargs={})
    assert state.nodes["a"].on_disconnect is None


def test_snapshot_description_none_and_duplicate_roots():
    a = Node(registered_task("a_task"), uuid="a", timeout=5)
    executor = TreeExecutor(description=None, roots=[a, a])

    state = executor.snapshot()

    assert state.description == ""
    assert state.roots == ["a"]
    assert list(state.nodes) == ["a"]


# --- Failures name the node and the slot (integration) ------------------------


@pytest.mark.asyncio
async def test_snapshot_unregistered_coroutine():
    async def unknown_task() -> None:
        return None

    a = Node(unknown_task, uuid="a", timeout=5)
    executor = TreeExecutor(roots=[a])

    with pytest.raises(UnserializableNodeError) as info:
        executor.snapshot()

    error = info.value
    assert error.node == "a"
    assert error.slot == "coroutine"
    assert "'a'" in str(error)
    assert "coroutine" in str(error)
    assert unknown_task.__qualname__ in str(error)
    assert "@grafo.task" in str(error)
    assert isinstance(error.__cause__, UnregisteredTaskError)


HOOK_SLOTS = ["on_connect", "on_disconnect", "on_before_run", "on_after_run"]


@pytest.mark.asyncio
@pytest.mark.parametrize("slot", [*HOOK_SLOTS, "on_before_forward"])
async def test_snapshot_unregistered_hook(slot):
    async def unknown_hook(*args: Any, **kwargs: Any) -> None:
        return None

    async def b_task(x: Any) -> Any:
        return x

    TaskRegistry.register("b_task", b_task)
    if slot == "on_before_forward":
        a = Node(registered_task("a_task"), uuid="a", timeout=5)
        b = Node(b_task, uuid="b", timeout=5)
        await a.connect(b, forward="x", on_before_forward=unknown_hook)
        expected_slot = "on_before_forward['b']"
    else:
        a = Node(
            registered_task("a_task"),
            uuid="a",
            timeout=5,
            **{slot: (unknown_hook, None)},
        )
        expected_slot = slot
    executor = TreeExecutor(roots=[a])

    with pytest.raises(UnserializableNodeError) as info:
        executor.snapshot()

    error = info.value
    assert error.node == "a"
    assert error.slot == expected_slot
    assert expected_slot in str(error)
    assert unknown_hook.__qualname__ in str(error)
    assert "@grafo.hook" in str(error)
    assert isinstance(error.__cause__, UnregisteredTaskError)


def test_snapshot_hook_wrapper_is_unregistered():
    registered = registered_hook("notify")

    async def wrapper(**kwargs: Any) -> None:
        await registered(**kwargs)

    a = Node(
        registered_task("a_task"), uuid="a", timeout=5, on_after_run=(wrapper, None)
    )
    executor = TreeExecutor(roots=[a])

    with pytest.raises(UnserializableNodeError) as info:
        executor.snapshot()

    assert info.value.node == "a"
    assert info.value.slot == "on_after_run"


async def _object_kwarg() -> TreeExecutor:
    a = Node(registered_task("a_task"), uuid="a", kwargs={"o": object()}, timeout=5)
    return TreeExecutor(roots=[a])


async def _object_hook_kwarg() -> TreeExecutor:
    a = Node(
        registered_task("a_task"),
        uuid="a",
        timeout=5,
        on_after_run=(registered_hook("after"), {"o": object()}),
    )
    return TreeExecutor(roots=[a])


async def _object_output() -> TreeExecutor:
    async def make_object() -> object:
        return object()

    TaskRegistry.register("make_object", make_object)
    a = Node(make_object, uuid="a", timeout=5)
    executor = TreeExecutor(roots=[a])
    await drive(executor)
    return executor


async def _raising_lambda() -> TreeExecutor:
    a = Node(
        registered_task("a_task"), uuid="a", kwargs={"f": lambda: 1 / 0}, timeout=5
    )
    return TreeExecutor(roots=[a])


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("build", "slot", "path"),
    [
        (_object_kwarg, "kwargs", "$['o']"),
        (_object_hook_kwarg, "on_after_run.kwargs", "$['o']"),
        (_object_output, "output", "$"),
        (_raising_lambda, "kwargs", "$['f']"),
    ],
    ids=["kwargs", "hook-kwargs", "output", "raising-lambda"],
)
async def test_snapshot_unencodable_value_names_node_and_slot(build, slot, path):
    executor = await build()

    with pytest.raises(UnserializableValueError) as info:
        executor.snapshot()

    error = info.value
    assert error.node == "a"
    assert error.slot == slot
    assert error.path == path
    assert str(error).startswith(f"Cannot save node 'a', {slot}: ")
    assert isinstance(error.__cause__, UnserializableValueError)
    assert error.__cause__.path == path
    assert str(error) == f"Cannot save node 'a', {slot}: {error.__cause__}"


@pytest.mark.asyncio
async def test_snapshot_duplicate_uuid():
    r = Node(registered_task("r_task"), uuid="r", timeout=5)
    first = Node(registered_task("x1_task"), uuid="x", timeout=5)
    second = Node(registered_task("x2_task"), uuid="x", timeout=5)
    await r.connect(first)
    await r.connect(second)

    with pytest.raises(UnserializableNodeError) as info:
        TreeExecutor(roots=[r]).snapshot()

    assert info.value.node == "x"
    assert info.value.slot == "uuid"
    assert "two different nodes" in str(info.value)


@pytest.mark.asyncio
async def test_snapshot_diamond_saves_shared_node_once():
    r, p, q, d = (
        Node(registered_task(f"{uuid}_task"), uuid=uuid, timeout=5)
        for uuid in ("r", "p", "q", "d")
    )
    await r.connect(p)
    await r.connect(q)
    await p.connect(d)
    await q.connect(d)

    state = TreeExecutor(roots=[r]).snapshot()

    assert list(state.nodes) == ["r", "p", "q", "d"]
    assert state.edges == [
        EdgeState(parent="r", child="p"),
        EdgeState(parent="r", child="q"),
        EdgeState(parent="p", child="d"),
        EdgeState(parent="q", child="d"),
    ]


@pytest.mark.asyncio
async def test_snapshot_yielded_chunks_need_a_codec():
    async def chunks():
        yield Chunk("y", 1)

    TaskRegistry.register("chunks", chunks)
    y = Node(chunks, uuid="y", timeout=5)
    executor = TreeExecutor(roots=[y])
    await drive(executor)

    with pytest.raises(UnserializableValueError) as info:
        executor.snapshot()

    assert info.value.node == "y"
    assert info.value.slot == "output"
    assert info.value.path == "$[0]"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("clock", "error_type"),
    [
        (FailingClock(always=True), RuntimeError),
        (lambda: datetime(2026, 1, 2), ValueError),
        (lambda: "now", TypeError),
    ],
    ids=["raises", "naive", "not-a-datetime"],
)
async def test_snapshot_clock_error_propagates_and_records_nothing(clock, error_type):
    a = Node(registered_task("a_task"), uuid="a", timeout=5)
    executor = TreeExecutor(roots=[a], clock=clock)

    with pytest.raises(error_type):
        executor.snapshot()

    assert executor.errors == []
    assert executor.events == []
    assert executor.status is RunStatus.CREATED
    assert a.status is NodeStatus.PENDING


@pytest.mark.asyncio
async def test_snapshot_clock_error_after_run_records_nothing():
    tick = TickClock()
    broken = {"now": False}

    def clock() -> datetime:
        if broken["now"]:
            raise RuntimeError("clock")
        return tick()

    a = Node(registered_task("a_task"), uuid="a", timeout=5)
    executor = TreeExecutor(roots=[a], clock=clock)
    await drive(executor)
    events = executor.events
    broken["now"] = True

    with pytest.raises(RuntimeError, match="clock"):
        executor.snapshot()

    assert executor.errors == []
    assert executor.events == events
    assert executor.status is RunStatus.COMPLETED
