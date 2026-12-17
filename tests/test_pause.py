"""`TreeExecutor.pause()` stops a run between nodes. It is synchronous: it
sets the status to PAUSING, appends `pause_requested` with `{"by": "host"}`
and sets the stop flag, then returns. No new node starts; the running nodes
finish; then `run()`, `yielding()` or `resume()` ends with status PAUSED and
one `paused` event. A later `resume()` on the same executor runs what is
left, so each node runs once across the pause. A pause is not an error."""

import asyncio
import inspect
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Any

import pytest

import grafo
from grafo import (
    HookRegistry,
    Node,
    NodeStatus,
    RunStatus,
    RunStatusError,
    TaskRegistry,
    TreeExecutor,
)

START = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)

# The public names of grafo. pause() adds none; the list includes Pause,
# added by card e62ad122 (raise Pause from a node).
EXPORTS = [
    "Chunk",
    "Codec",
    "EdgeState",
    "ErrorState",
    "Event",
    "HookRegistry",
    "HookState",
    "Node",
    "NodeState",
    "NodeStatus",
    "Pause",
    "RestoredError",
    "RunState",
    "RunStatus",
    "RunStatusError",
    "TaskRegistry",
    "TreeExecutor",
    "UnregisteredTaskError",
    "UnserializableNodeError",
    "UnserializableValueError",
    "UnsupportedSchemaError",
    "hook",
    "task",
]


class TickClock:
    """A fake clock: the n-th call (n from 0) returns START + n seconds."""

    def __init__(self) -> None:
        self.calls = 0

    def __call__(self) -> datetime:
        value = START + timedelta(seconds=self.calls)
        self.calls += 1
        return value


class BreakableClock:
    """A fake clock that works like TickClock until `broken` is set, then
    raises RuntimeError("clock broke") on every call."""

    def __init__(self) -> None:
        self.calls = 0
        self.broken = False

    def __call__(self) -> datetime:
        if self.broken:
            raise RuntimeError("clock broke")
        value = START + timedelta(seconds=self.calls)
        self.calls += 1
        return value


@pytest.fixture(autouse=True)
def clean_registries():
    TaskRegistry.clear()
    HookRegistry.clear()
    yield
    TaskRegistry.clear()
    HookRegistry.clear()


def returns(name: str) -> Callable[..., Any]:
    """A new coroutine function that returns `name`."""

    async def coroutine() -> str:
        return name

    return coroutine


def registered(name: str) -> Callable[..., Any]:
    """`returns(name)`, registered in TaskRegistry as `name`, so that
    `snapshot()` can save a node that runs it."""
    coroutine = returns(name)
    TaskRegistry.register(name, coroutine)
    return coroutine


def pause_hook(
    holder: dict[str, TreeExecutor],
    seen: list[tuple[Any, RunStatus]],
    times: int = 1,
) -> Callable[..., Any]:
    """An `on_before_run` / `on_after_run` callback. On its first call only,
    it calls `holder["ex"].pause()` `times` times and appends
    `(return value, status after the call)` to `seen` each time."""
    calls: list[None] = []

    async def hook() -> None:
        calls.append(None)
        if len(calls) > 1:
            return
        executor = holder["ex"]
        for _ in range(times):
            seen.append((executor.pause(), executor.status))

    return hook


def node(name: str, **hooks: Any) -> Node:
    """A node with uuid `name` whose coroutine returns `name`. `hooks` maps
    `on_before_run` / `on_after_run` to a callback, passed as `(callback, None)`."""
    return Node(
        returns(name),
        uuid=name,
        timeout=5,
        **{slot: (callback, None) for slot, callback in hooks.items()},
    )


async def run(executor: TreeExecutor) -> list:
    """`executor.run()`, failing the test after 3 seconds."""
    return await asyncio.wait_for(executor.run(), timeout=3.0)


async def resume(executor: TreeExecutor) -> list:
    """`executor.resume()`, failing the test after 3 seconds."""
    return await asyncio.wait_for(executor.resume(), timeout=3.0)


def types(executor: TreeExecutor) -> list[str]:
    """The types of all events, in order."""
    return [e.type for e in executor.events]


def types_after(executor: TreeExecutor, seq: int) -> list[str]:
    """The types of the events with a `seq` greater than `seq`, in order."""
    return [e.type for e in executor.events if e.seq > seq]


def started(executor: TreeExecutor, uuid: str) -> int:
    """How many `node_started` events node `uuid` has."""
    return sum(
        1 for e in executor.events if e.type == "node_started" and e.node == uuid
    )


def assert_gapless(executor: TreeExecutor) -> None:
    """`seq` is 1, 2, ..., len(events)."""
    seqs = [e.seq for e in executor.events]
    assert seqs == list(range(1, len(seqs) + 1))


class Fan:
    """Root r with children a and b; a -> a2 and b -> b2. The coroutines of
    a and b set their own `started` event, wait on the shared `gate`, append
    `ex.status` to `seen`, then return their name (a raises ValueError
    instead when built with `fail_a=True`)."""

    def __init__(self) -> None:
        self.started_a = asyncio.Event()
        self.started_b = asyncio.Event()
        self.gate = asyncio.Event()
        self.seen: list[RunStatus] = []
        self.holder: dict[str, TreeExecutor] = {}
        self.nodes: dict[str, Node] = {}

    def gated(
        self, name: str, started_event: asyncio.Event, fail: bool
    ) -> Callable[..., Any]:
        async def coroutine() -> str:
            started_event.set()
            await self.gate.wait()
            self.seen.append(self.holder["ex"].status)
            if fail:
                raise ValueError(f"{name} broke")
            return name

        return coroutine

    async def build(self, fail_a: bool = False) -> TreeExecutor:
        r = node("r")
        a = Node(self.gated("a", self.started_a, fail_a), uuid="a", timeout=5)
        b = Node(self.gated("b", self.started_b, False), uuid="b", timeout=5)
        a2 = node("a2")
        b2 = node("b2")
        await r.connect(a)
        await r.connect(b)
        await a.connect(a2)
        await b.connect(b2)
        self.nodes = {"r": r, "a": a, "b": b, "a2": a2, "b2": b2}
        executor = TreeExecutor(roots=[r])
        self.holder["ex"] = executor
        return executor

    async def wait_running(self) -> None:
        """Waits until both a and b are inside their coroutines."""
        await asyncio.wait_for(
            asyncio.gather(self.started_a.wait(), self.started_b.wait()),
            timeout=3.0,
        )


# --- unit: pause() is synchronous and does nothing before a run --------------


def test_pause_is_sync_and_noop_when_created():
    clock = TickClock()
    root = node("r")
    executor = TreeExecutor(roots=[root], clock=clock)

    assert inspect.iscoroutinefunction(TreeExecutor.pause) is False
    assert executor.pause() is None

    assert executor.status is RunStatus.CREATED
    assert executor.events == []
    assert executor.errors == []
    assert clock.calls == 0
    assert not executor._stop.is_set()
    assert root.status is NodeStatus.PENDING
    assert root.runs == 0
    # Other stories add exports too; check this story's names are present.
    assert set(EXPORTS) <= set(grafo.__all__)
    assert grafo.__all__ == sorted(grafo.__all__)


# --- integration: pause() with a live run ------------------------------------


@pytest.mark.asyncio
async def test_pause_before_run_has_no_effect():
    r = node("r")
    a = node("a")
    await r.connect(a)
    executor = TreeExecutor(roots=[r])

    executor.pause()
    await run(executor)

    assert executor.status is RunStatus.COMPLETED
    assert [r.runs, a.runs] == [1, 1]
    assert types(executor) == [
        "run_started",
        "node_started",
        "node_finished",
        "node_started",
        "node_finished",
        "completed",
    ]


@pytest.mark.asyncio
async def test_pause_from_host_while_siblings_run():
    fan = Fan()
    executor = await fan.build()
    task = asyncio.create_task(run(executor))
    await fan.wait_running()

    assert executor.pause() is None
    # no await between pause() and these reads
    assert executor.status is RunStatus.PAUSING
    last = executor.events[-1]
    assert last.type == "pause_requested"
    assert last.node is None
    assert last.data == {"by": "host"}

    fan.gate.set()
    out = await task

    n = fan.nodes
    assert executor.status is RunStatus.PAUSED
    assert fan.seen == [RunStatus.PAUSING, RunStatus.PAUSING]
    for name in ("a", "b"):
        assert n[name].status is NodeStatus.DONE
        assert n[name].runs == 1
    for name in ("a2", "b2"):
        assert n[name].runs == 0
        assert n[name].status is NodeStatus.PENDING
        assert started(executor, name) == 0
    assert len(out) == 3
    assert {id(item) for item in out} == {id(n["r"]), id(n["a"]), id(n["b"])}
    assert executor.errors == []
    pairs = [(e.type, e.node) for e in executor.events]
    assert pairs[:3] == [
        ("run_started", None),
        ("node_started", "r"),
        ("node_finished", "r"),
    ]
    assert sorted(pairs[3:5]) == [("node_started", "a"), ("node_started", "b")]
    assert pairs[5] == ("pause_requested", None)
    assert sorted(pairs[6:8]) == [("node_finished", "a"), ("node_finished", "b")]
    assert pairs[8:] == [("paused", None)]
    assert_gapless(executor)


@pytest.mark.asyncio
async def test_pause_drops_queued_node():
    holder: dict[str, TreeExecutor] = {}
    q_started_at_pause: list[int] = []

    async def before_p() -> None:
        executor = holder["ex"]
        # guard: q must still be on the queue, or the test proves nothing
        q_started_at_pause.append(started(executor, "q"))
        executor.pause()

    p = node("p", on_before_run=before_p)
    q = node("q")
    executor = TreeExecutor(roots=[p, q])
    holder["ex"] = executor

    out = await run(executor)

    assert q_started_at_pause == [0]
    assert executor.status is RunStatus.PAUSED
    assert p.runs == 1
    assert p.status is NodeStatus.DONE
    assert q.runs == 0
    assert q.status is NodeStatus.READY
    assert started(executor, "q") == 0
    assert [item.uuid for item in out] == ["p"]
    assert executor.errors == []


@pytest.mark.asyncio
async def test_pause_from_on_after_run_hook_no_deadlock():
    holder: dict[str, TreeExecutor] = {}
    seen: list[tuple[Any, RunStatus]] = []
    a = node("a", on_after_run=pause_hook(holder, seen))
    b = node("b")
    c = node("c")
    await a.connect(b)
    await b.connect(c)
    executor = TreeExecutor(roots=[a])
    holder["ex"] = executor

    out = await run(executor)  # a deadlock fails here after 3 seconds

    assert seen == [(None, RunStatus.PAUSING)]
    assert executor.status is RunStatus.PAUSED
    assert a.status is NodeStatus.DONE
    assert a.runs == 1
    assert a.output == "a"
    assert [b.runs, c.runs] == [0, 0]
    assert [(e.type, e.node) for e in executor.events] == [
        ("run_started", None),
        ("node_started", "a"),
        ("pause_requested", None),
        ("node_finished", "a"),
        ("paused", None),
    ]
    assert executor.events[2].data == {"by": "host"}
    assert [item.uuid for item in out] == ["a"]
    assert executor.errors == []


@pytest.mark.asyncio
async def test_pause_idempotent():
    holder: dict[str, TreeExecutor] = {}
    seen: list[tuple[Any, RunStatus]] = []
    a = node("a", on_after_run=pause_hook(holder, seen, times=2))
    b = node("b")
    await a.connect(b)
    executor = TreeExecutor(roots=[a])
    holder["ex"] = executor

    await run(executor)
    before = executor.events
    assert executor.pause() is None  # status is PAUSED now

    assert seen == [(None, RunStatus.PAUSING), (None, RunStatus.PAUSING)]
    assert executor.status is RunStatus.PAUSED
    assert executor.events == before
    assert types(executor).count("pause_requested") == 1
    assert types(executor).count("paused") == 1


@pytest.mark.asyncio
async def test_run_pause_resume_completes_each_node_once():
    holder: dict[str, TreeExecutor] = {}
    seen: list[tuple[Any, RunStatus]] = []
    r = node("r")
    a = node("a", on_after_run=pause_hook(holder, seen))
    b = node("b")
    c = node("c")
    q = node("q")
    await r.connect(a)
    await r.connect(b)
    await a.connect(c)
    await b.connect(c)
    executor = TreeExecutor(roots=[r, q])
    holder["ex"] = executor

    first = await run(executor)
    first_ids = {id(item) for item in first}
    assert executor.status is RunStatus.PAUSED
    paused_seq = executor.events[-1].seq

    out = await resume(executor)

    assert executor.status is RunStatus.COMPLETED
    assert seen == [(None, RunStatus.PAUSING)]
    for name, each in {"r": r, "a": a, "b": b, "c": c, "q": q}.items():
        assert each.runs == 1, name
        assert started(executor, name) == 1, name
    ran_in_resume = {
        e.node
        for e in executor.events
        if e.seq > paused_seq and e.type == "node_started"
    }
    assert "c" in ran_in_resume  # a paused before it could queue c
    assert out[: len(first)] == first  # resume() returns the whole run
    new = out[len(first) :]
    assert len(new) == len(ran_in_resume)
    assert {item.uuid for item in new} == ran_in_resume
    assert not first_ids & {id(item) for item in new}
    assert executor.errors == []
    assert_gapless(executor)
    after = types_after(executor, paused_seq)
    assert after[0] == "resumed"
    assert after[-1] == "completed"


@pytest.mark.asyncio
async def test_summary_shows_pause_and_resume_times():
    holder: dict[str, TreeExecutor] = {}
    seen: list[tuple[Any, RunStatus]] = []
    hook = pause_hook(holder, seen)
    HookRegistry.register("pause_once", hook)
    r = Node(registered("r"), uuid="r", timeout=5)
    a = Node(registered("a"), uuid="a", timeout=5, on_after_run=(hook, None))
    b = Node(registered("b"), uuid="b", timeout=5)
    c = Node(registered("c"), uuid="c", timeout=5)
    q = Node(registered("q"), uuid="q", timeout=5)
    await r.connect(a)
    await r.connect(b)
    await a.connect(c)
    await b.connect(c)
    executor = TreeExecutor(roots=[r, q], clock=TickClock())
    holder["ex"] = executor

    await run(executor)
    paused_event = executor.events[-1]
    assert paused_event.type == "paused"

    summary = executor.snapshot().summary()
    assert summary["status"] == "paused"
    assert summary["pauses"] == [
        {
            "paused_at": paused_event.to_dict()["at"],
            "resumed_at": None,
            "by": "host",
        }
    ]

    await resume(executor)
    resumed_event = next(e for e in executor.events if e.type == "resumed")

    summary = executor.snapshot().summary()
    assert summary["status"] == "completed"
    assert summary["pauses"] == [
        {
            "paused_at": paused_event.to_dict()["at"],
            "resumed_at": resumed_event.to_dict()["at"],
            "by": "host",
        }
    ]
    assert summary["paused_seconds"] == (
        (resumed_event.at - paused_event.at).total_seconds()
    )
    assert summary["paused_seconds"] > 0


@pytest.mark.asyncio
async def test_pause_during_yielding():
    fan = Fan()
    executor = await fan.build()
    items: list[Any] = []

    async def consume() -> None:
        async for item in executor.yielding():
            items.append(item)

    task = asyncio.create_task(asyncio.wait_for(consume(), timeout=3.0))
    await fan.wait_running()
    executor.pause()
    fan.gate.set()
    await task

    n = fan.nodes
    assert executor.status is RunStatus.PAUSED
    assert len(items) == 3
    assert {id(item) for item in items} == {id(n["r"]), id(n["a"]), id(n["b"])}
    assert [n["a2"].runs, n["b2"].runs] == [0, 0]
    assert types(executor)[-1] == "paused"
    assert executor.errors == []


@pytest.mark.asyncio
async def test_pause_with_nothing_left_completes_on_resume():
    holder: dict[str, TreeExecutor] = {}
    seen: list[tuple[Any, RunStatus]] = []
    a = node("a", on_after_run=pause_hook(holder, seen))
    executor = TreeExecutor(roots=[a])
    holder["ex"] = executor

    await run(executor)

    assert executor.status is RunStatus.PAUSED
    assert types(executor)[-1] == "paused"
    assert "completed" not in types(executor)
    paused_seq = executor.events[-1].seq

    out = await resume(executor)

    assert out == [a]  # nothing ran again; the result from before the pause
    assert types_after(executor, paused_seq) == ["resumed", "completed"]
    assert executor.status is RunStatus.COMPLETED
    assert a.runs == 1


@pytest.mark.asyncio
async def test_node_error_while_pausing_fails():
    fan = Fan()
    executor = await fan.build(fail_a=True)
    task = asyncio.create_task(run(executor))
    await fan.wait_running()
    executor.pause()
    fan.gate.set()
    await task

    n = fan.nodes
    kinds = types(executor)
    assert executor.status is RunStatus.FAILED
    assert kinds[-1] == "failed"
    assert "paused" not in kinds
    assert kinds.count("pause_requested") == 1
    assert len(executor.errors) == 1
    assert isinstance(executor.errors[0], ValueError)
    assert n["a"].status is NodeStatus.FAILED

    n["a"].coroutine = returns("a")
    await resume(executor)

    assert executor.status is RunStatus.COMPLETED
    runs = {name: each.runs for name, each in n.items()}
    assert runs == {"r": 1, "a": 2, "b": 1, "a2": 1, "b2": 1}


@pytest.mark.asyncio
@pytest.mark.parametrize("end", ["completed", "failed", "cancelled"])
async def test_pause_noop_after_run_ends(end):
    clock = TickClock()

    async def broken() -> str:
        raise ValueError("boom")

    coroutine = broken if end == "failed" else returns("root")
    root = Node(coroutine, uuid="root", timeout=5)
    executor = TreeExecutor(roots=[root], clock=clock)
    if end == "cancelled":
        await executor.stop_tree()
    await run(executor)
    assert executor.status.value == end

    events = executor.events
    errors = list(executor.errors)
    calls = clock.calls
    assert executor.pause() is None

    assert executor.status.value == end
    assert executor.events == events
    assert executor.errors == errors
    assert clock.calls == calls
    if end == "failed":
        root.coroutine = returns("root")
        await resume(executor)
        assert executor.status is RunStatus.COMPLETED


@pytest.mark.asyncio
async def test_pause_clock_failure_fails_run():
    clock = BreakableClock()
    holder: dict[str, TreeExecutor] = {}
    returned: list[Any] = []

    async def breaker() -> str:
        clock.broken = True
        returned.append(holder["ex"].pause())  # must not raise
        return "a"

    a = Node(breaker, uuid="a", timeout=5)
    executor = TreeExecutor(roots=[a], clock=clock)
    holder["ex"] = executor

    await run(executor)

    assert returned == [None]
    assert executor.status is RunStatus.FAILED
    assert executor.errors
    assert all(isinstance(e, RuntimeError) for e in executor.errors)
    events = executor.events
    kinds = [e.type for e in events]
    index = kinds.index("pause_requested")
    assert events[index].at == events[index - 1].at
    assert events[index].data == {"by": "host"}
    assert kinds[-1] == "failed"
    assert "paused" not in kinds


@pytest.mark.asyncio
async def test_pause_again_during_resumed_run():
    holder: dict[str, TreeExecutor] = {}
    seen_a: list[tuple[Any, RunStatus]] = []
    seen_b: list[tuple[Any, RunStatus]] = []
    hook_a = pause_hook(holder, seen_a)
    hook_b = pause_hook(holder, seen_b)
    HookRegistry.register("pause_a", hook_a)
    HookRegistry.register("pause_b", hook_b)
    a = Node(registered("a"), uuid="a", timeout=5, on_after_run=(hook_a, None))
    b = Node(registered("b"), uuid="b", timeout=5, on_after_run=(hook_b, None))
    c = Node(registered("c"), uuid="c", timeout=5)
    await a.connect(b)
    await b.connect(c)
    executor = TreeExecutor(roots=[a], clock=TickClock())
    holder["ex"] = executor

    await run(executor)
    assert executor.status is RunStatus.PAUSED
    assert [a.runs, b.runs, c.runs] == [1, 0, 0]

    second = await resume(executor)
    assert executor.status is RunStatus.PAUSED
    assert [item.uuid for item in second] == ["a", "b"]
    assert c.runs == 0

    third = await resume(executor)
    assert executor.status is RunStatus.COMPLETED
    assert [item.uuid for item in third] == ["a", "b", "c"]

    assert [a.runs, b.runs, c.runs] == [1, 1, 1]
    assert seen_a == [(None, RunStatus.PAUSING)]
    assert seen_b == [(None, RunStatus.PAUSING)]
    assert types(executor).count("pause_requested") == 2
    assert types(executor).count("paused") == 2
    assert_gapless(executor)
    pauses = executor.snapshot().summary()["pauses"]
    assert len(pauses) == 2
    assert all(p["resumed_at"] is not None for p in pauses)
    assert all(p["by"] == "host" for p in pauses)


# --- review focus: inputs the card's tests leave open -------------------------


@pytest.mark.asyncio
async def test_pause_while_yielding_node_streams():
    holder: dict[str, TreeExecutor] = {}

    async def stream():
        yield "one"
        holder["ex"].pause()
        yield "two"
        yield "three"

    g = Node(stream, uuid="g", timeout=5)
    child = node("child")
    await g.connect(child)
    executor = TreeExecutor(roots=[g])
    holder["ex"] = executor

    out = await run(executor)

    assert executor.status is RunStatus.PAUSED
    assert [chunk.output for chunk in out] == ["one", "two", "three"]
    assert g.status is NodeStatus.DONE
    assert g.aggregated_output == ["one", "two", "three"]
    assert child.runs == 0
    assert child.status is NodeStatus.PENDING
    assert executor.errors == []

    await resume(executor)
    assert executor.status is RunStatus.COMPLETED
    assert [g.runs, child.runs] == [1, 1]


@pytest.mark.asyncio
async def test_pause_drops_wide_fan_out():
    holder: dict[str, TreeExecutor] = {}
    seen: list[tuple[Any, RunStatus]] = []
    hook = pause_hook(holder, seen)  # pauses on its first call only
    r = node("r")
    children = [node(f"c{i}", on_before_run=hook) for i in range(20)]
    for child in children:
        await r.connect(child)
    executor = TreeExecutor(roots=[r])
    holder["ex"] = executor

    await run(executor)  # a hang fails here after 3 seconds

    assert executor.status is RunStatus.PAUSED
    assert seen == [(None, RunStatus.PAUSING)]
    ran = [child for child in children if child.runs == 1]
    dropped = [child for child in children if child.runs == 0]
    assert len(ran) + len(dropped) == 20
    assert len(dropped) > 0
    assert all(child.status is NodeStatus.DONE for child in ran)
    assert all(child.status is NodeStatus.READY for child in dropped)

    await resume(executor)
    assert executor.status is RunStatus.COMPLETED
    assert all(child.runs == 1 for child in children)
    assert r.runs == 1


@pytest.mark.asyncio
async def test_snapshot_while_pausing_saves_pausing():
    holder: dict[str, TreeExecutor] = {}
    saved: list[Any] = []

    async def pause_and_save() -> None:
        executor = holder["ex"]
        executor.pause()
        saved.append(executor.snapshot())

    HookRegistry.register("pause_and_save", pause_and_save)
    a = Node(registered("a"), uuid="a", timeout=5, on_after_run=(pause_and_save, None))
    b = Node(registered("b"), uuid="b", timeout=5)
    await a.connect(b)
    executor = TreeExecutor(roots=[a])
    holder["ex"] = executor

    await run(executor)

    assert executor.status is RunStatus.PAUSED
    assert len(saved) == 1
    assert saved[0].status is RunStatus.PAUSING
    assert saved[0].events[-1].type == "pause_requested"
    assert executor.errors == []


@pytest.mark.asyncio
async def test_pause_from_node_coroutine():
    holder: dict[str, TreeExecutor] = {}
    returned: list[Any] = []

    async def pauser() -> str:
        returned.append(holder["ex"].pause())
        returned.append(holder["ex"].status)
        return "a"

    a = Node(pauser, uuid="a", timeout=5)
    b = node("b")
    await a.connect(b)
    executor = TreeExecutor(roots=[a])
    holder["ex"] = executor

    out = await run(executor)

    assert returned == [None, RunStatus.PAUSING]
    assert executor.status is RunStatus.PAUSED
    assert a.status is NodeStatus.DONE
    assert a.output == "a"
    assert [item.uuid for item in out] == ["a"]
    assert b.runs == 0
    assert types(executor)[-1] == "paused"
    assert executor.errors == []


@pytest.mark.asyncio
async def test_node_timeout_while_pausing_fails():
    started_event = asyncio.Event()

    async def slow() -> str:
        started_event.set()
        await asyncio.sleep(1.0)
        return "slow"

    r = Node(slow, uuid="r", timeout=0.2)
    executor = TreeExecutor(roots=[r])
    task = asyncio.create_task(run(executor))
    await asyncio.wait_for(started_event.wait(), timeout=3.0)

    executor.pause()
    await task

    kinds = types(executor)
    assert executor.status is RunStatus.FAILED
    assert len(executor.errors) == 1
    assert r.status is NodeStatus.FAILED
    assert kinds[-1] == "failed"
    assert "paused" not in kinds
    assert kinds.count("pause_requested") == 1


@pytest.mark.asyncio
async def test_stop_tree_while_pausing_cancels():
    fan = Fan()
    executor = await fan.build()
    task = asyncio.create_task(run(executor))
    await fan.wait_running()

    executor.pause()
    await executor.stop_tree()
    assert executor.status is RunStatus.CANCELLED

    fan.gate.set()
    await task

    kinds = types(executor)
    assert executor.status is RunStatus.CANCELLED
    assert kinds[-1] == "cancelled"
    assert "paused" not in kinds
    before = executor.events
    assert executor.pause() is None
    assert executor.events == before
    assert executor.status is RunStatus.CANCELLED
    with pytest.raises(RunStatusError) as info:
        await executor.resume()
    assert info.value.status is RunStatus.CANCELLED
