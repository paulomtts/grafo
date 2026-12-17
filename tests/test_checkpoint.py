"""`on_checkpoint` is an async hook that `TreeExecutor` awaits with a new
`RunState` after every `node_finished` and `node_failed` event and once when
the run ends. Calls never overlap. A failing call fails the run like a node
error. A state saved before the run ended (status `running`) can be restored
and resumed once: finished nodes do not run again and nodes that were running
run again from their start."""

import asyncio
import inspect
import itertools
import json
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Any

import pytest

from grafo import (
    Event,
    HookRegistry,
    Node,
    NodeState,
    NodeStatus,
    RunState,
    RunStatus,
    RunStatusError,
    TaskRegistry,
    TreeExecutor,
    UnserializableValueError,
)

START = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
TERMINAL = ("completed", "failed", "cancelled")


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


def counting_task(
    name: str, counts: dict[str, int], delay: float = 0.0
) -> Callable[..., Any]:
    """A new coroutine function registered as `name`: it adds 1 to
    `counts[name]`, sleeps `delay` seconds and returns `name`."""

    async def coroutine(**kwargs: Any) -> str:
        counts[name] = counts.get(name, 0) + 1
        await asyncio.sleep(delay)
        return name

    TaskRegistry.register(name, coroutine)
    return coroutine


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


async def chain(*names: str) -> list[Node]:
    """Nodes `names[0] -> names[1] -> ...`, each running a registered task
    named after its uuid."""
    nodes = [Node(registered_task(name), uuid=name, timeout=5) for name in names]
    for parent, child in itertools.pairwise(nodes):
        await parent.connect(child)
    return nodes


class Recorder:
    """An `on_checkpoint` hook that records every call: the state, its
    `(status, event types, event seqs)` and its JSON text. Sleeps `delay`
    seconds per call. When `fail(state, number)` (number counts calls from 1)
    is true, the call raises a new RuntimeError("store down"), kept in
    `raised`. `max_active` is the most calls ever in progress at once."""

    def __init__(
        self,
        fail: Callable[[RunState, int], bool] | None = None,
        delay: float = 0.0,
    ) -> None:
        self.fail = fail
        self.delay = delay
        self.states: list[RunState] = []
        self.calls: list[tuple[RunStatus, list[str], list[int]]] = []
        self.blobs: list[str] = []
        self.raised: list[Exception] = []
        self.active = 0
        self.max_active = 0

    async def __call__(self, state: RunState) -> None:
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        try:
            self.states.append(state)
            self.calls.append(
                (
                    state.status,
                    [e.type for e in state.events],
                    [e.seq for e in state.events],
                )
            )
            self.blobs.append(json.dumps(state.to_dict(), allow_nan=False))
            if self.delay:
                await asyncio.sleep(self.delay)
            if self.fail is not None and self.fail(state, len(self.states)):
                error = RuntimeError("store down")
                self.raised.append(error)
                raise error
        finally:
            self.active -= 1


def last(state: RunState) -> tuple[str, str | None]:
    """The type and the node of the state's last event."""
    event = state.events[-1]
    return (event.type, event.node)


def assert_prefixes(recorder: Recorder) -> None:
    """Each call's `seq` list is a prefix of the next call's."""
    for (_, _, before), (_, _, after) in itertools.pairwise(recorder.calls):
        assert after[: len(before)] == before


async def run(executor: TreeExecutor) -> list:
    """`executor.run()`, failing the test after 3 seconds."""
    return await asyncio.wait_for(executor.run(), timeout=3.0)


async def resume(executor: TreeExecutor) -> list:
    """`executor.resume()`, failing the test after 3 seconds."""
    return await asyncio.wait_for(executor.resume(), timeout=3.0)


async def consume(executor: TreeExecutor, into: list) -> None:
    """Reads `executor.yielding()` to its end into `into`, failing the test
    after 3 seconds."""

    async def read() -> None:
        async for item in executor.yielding():
            into.append(item)

    await asyncio.wait_for(read(), timeout=3.0)


def assert_gapless(executor: TreeExecutor) -> None:
    seqs = [e.seq for e in executor.events]
    assert seqs == list(range(1, len(seqs) + 1))


# --- the parameter (unit) -------------------------------------------------------


def test_on_checkpoint_must_be_callable():
    with pytest.raises(TypeError) as info:
        TreeExecutor(on_checkpoint=42)
    assert str(info.value) == "on_checkpoint must be an async callable or None, got int"

    registered_task("t")
    state = RunState(
        run_id="run-1",
        status=RunStatus.FAILED,
        saved_at=START,
        roots=["a"],
        nodes={"a": saved_node()},
    )
    with pytest.raises(TypeError) as info:
        TreeExecutor.restore(state, on_checkpoint="x")
    assert str(info.value) == "on_checkpoint must be an async callable or None, got str"

    TreeExecutor(on_checkpoint=None)
    init = list(inspect.signature(TreeExecutor.__init__).parameters.values())
    positional = [p for p in init if p.kind is not inspect.Parameter.KEYWORD_ONLY]
    assert positional[-1].name == "on_checkpoint"
    assert positional[-1].default is None
    # only keyword-only parameters (codec, auto_register) come after it
    assert [p.name for p in init[len(positional) :]] == ["codec", "auto_register"]
    restore = inspect.signature(TreeExecutor.restore).parameters["on_checkpoint"]
    assert restore.kind is inspect.Parameter.KEYWORD_ONLY
    assert restore.default is None


# --- calls during a run (integration) -------------------------------------------


@pytest.mark.asyncio
async def test_checkpoint_calls_for_a_small_tree():
    a, b, c = await chain("a", "b", "c")
    recorder = Recorder()
    executor = TreeExecutor(
        uuid="run-2", roots=[a], clock=TickClock(), on_checkpoint=recorder
    )

    await run(executor)

    assert executor.status is RunStatus.COMPLETED
    assert [last(s) for s in recorder.states] == [
        ("node_finished", "a"),
        ("node_finished", "b"),
        ("node_finished", "c"),
        ("completed", None),
    ]
    assert [s.status for s in recorder.states] == [
        RunStatus.RUNNING,
        RunStatus.RUNNING,
        RunStatus.RUNNING,
        RunStatus.COMPLETED,
    ]
    first = recorder.states[0]
    assert first.nodes["a"].status is NodeStatus.DONE
    assert first.nodes["b"].status is NodeStatus.PENDING  # not queued yet
    assert all(e.node != "b" for e in first.events)
    assert_prefixes(recorder)
    assert len({id(s) for s in recorder.states}) == 4
    assert recorder.states[-1].events == executor.events
    assert [a.runs, b.runs, c.runs] == [1, 1, 1]
    assert_gapless(executor)


@pytest.mark.asyncio
async def test_checkpoint_calls_with_a_failing_node():
    async def broken() -> str:
        await asyncio.sleep(0.01)  # so that `ok` is running when this fails
        raise ValueError("boom")

    counts: dict[str, int] = {}
    TaskRegistry.register("bad", broken)  # so that snapshot() can save it
    r = Node(registered_task("r"), uuid="r", timeout=5)
    bad = Node(broken, uuid="bad", timeout=5)
    ok = Node(counting_task("ok", counts, delay=0.05), uuid="ok", timeout=5)
    await r.connect(bad)
    await r.connect(ok)
    recorder = Recorder()
    executor = TreeExecutor(
        uuid="run-3", roots=[r], clock=TickClock(), on_checkpoint=recorder
    )

    await run(executor)

    assert executor.status is RunStatus.FAILED
    assert [last(s) for s in recorder.states] == [
        ("node_finished", "r"),
        ("node_failed", "bad"),
        ("node_finished", "ok"),
        ("failed", None),
    ]
    second = recorder.states[1]
    assert second.nodes["bad"].status is NodeStatus.FAILED
    assert [(e.node, e.type, e.message) for e in second.errors] == [
        ("bad", "ValueError", "boom")
    ]
    assert recorder.states[-1].status is RunStatus.FAILED
    assert counts == {"ok": 1}
    assert_prefixes(recorder)


@pytest.mark.asyncio
async def test_no_hook_changes_nothing():
    task_a = registered_task("a")
    task_b = registered_task("b")

    async def noop_hook(state: RunState) -> None:
        return None

    async def run_chain(**extra: Any) -> tuple[TreeExecutor, FixedClock, list[Node]]:
        a = Node(task_a, uuid="a", timeout=5)
        b = Node(task_b, uuid="b", timeout=5)
        await a.connect(b)
        clock = FixedClock()
        executor = TreeExecutor(uuid="run-4", roots=[a], clock=clock, **extra)
        await run(executor)
        return executor, clock, [a, b]

    base, base_clock, base_nodes = await run_chain()
    unset, unset_clock, unset_nodes = await run_chain(on_checkpoint=None)
    hooked, hooked_clock, hooked_nodes = await run_chain(on_checkpoint=noop_hook)

    base_types = [e.type for e in base.events]
    base_node_states = [(n.status, n.runs) for n in base_nodes]
    for executor, nodes in ((unset, unset_nodes), (hooked, hooked_nodes)):
        assert [e.type for e in executor.events] == base_types
        assert executor.status is base.status is RunStatus.COMPLETED
        assert [(n.status, n.runs) for n in nodes] == base_node_states
    assert unset_clock.calls == base_clock.calls
    assert hooked_clock.calls == base_clock.calls + 3  # one snapshot per call


@pytest.mark.asyncio
async def test_calls_never_overlap():
    root = Node(registered_task("root"), uuid="root", timeout=5)
    for i in range(4):
        await root.connect(Node(registered_task(f"c{i}"), uuid=f"c{i}", timeout=5))
    recorder = Recorder(delay=0.02)
    executor = TreeExecutor(
        uuid="run-14", roots=[root], clock=TickClock(), on_checkpoint=recorder
    )

    await run(executor)

    assert executor.status is RunStatus.COMPLETED
    assert recorder.max_active == 1
    assert len(recorder.calls) == 5 + 1
    assert last(recorder.states[-1]) == ("completed", None)
    assert_prefixes(recorder)


@pytest.mark.asyncio
async def test_restore_wires_the_hook_and_resume_calls_it():
    async def broken() -> str:
        raise ValueError("boom")

    TaskRegistry.register("bad", broken)
    r = Node(registered_task("r"), uuid="r", timeout=5)
    bad = Node(broken, uuid="bad", timeout=5)
    await r.connect(bad)
    live = TreeExecutor(uuid="run-15", roots=[r], clock=TickClock())
    await run(live)
    assert live.status is RunStatus.FAILED
    blob = json.dumps(live.snapshot().to_dict(), allow_nan=False)

    TaskRegistry.clear()
    registered_task("r")
    registered_task("bad")  # the fixed task, under the same name
    recorder = Recorder()
    executor = TreeExecutor.restore(
        RunState.from_dict(json.loads(blob)),
        clock=TickClock(),
        on_checkpoint=recorder,
    )
    assert recorder.calls == []

    await resume(executor)

    assert executor.status is RunStatus.COMPLETED
    assert [last(s) for s in recorder.states] == [
        ("node_finished", "bad"),
        ("completed", None),
    ]
    assert [s.status for s in recorder.states] == [
        RunStatus.RUNNING,
        RunStatus.COMPLETED,
    ]
    assert "resumed" in recorder.calls[0][1]
    assert_prefixes(recorder)


@pytest.mark.asyncio
async def test_yielding_calls_the_hook():
    a, b = await chain("a", "b")
    consumed: list[Any] = []
    seen: list[tuple[RunStatus, int]] = []

    async def hook(state: RunState) -> None:
        seen.append((state.status, len(consumed)))

    executor = TreeExecutor(
        uuid="run-16", roots=[a], clock=TickClock(), on_checkpoint=hook
    )

    await consume(executor, consumed)

    assert consumed == [a, b]
    assert len(seen) == 3
    assert seen[-1] == (RunStatus.COMPLETED, 2)  # after the last item was yielded
    assert executor.events[-1].type == "completed"


@pytest.mark.asyncio
async def test_yielding_stopped_early_makes_no_terminal_call():
    a, _ = await chain("a", "b")
    recorder = Recorder()
    executor = TreeExecutor(
        uuid="run-early", roots=[a], clock=TickClock(), on_checkpoint=recorder
    )

    stream = executor.yielding()
    first = await asyncio.wait_for(stream.__anext__(), timeout=3.0)
    await stream.aclose()
    await asyncio.sleep(0.05)  # let the workers finish what was queued

    assert first is a
    assert executor.status is RunStatus.RUNNING
    assert all(e.type not in TERMINAL for e in executor.events)
    assert all(last(s)[0] not in TERMINAL for s in recorder.states)
    calls = len(recorder.calls)
    await executor.stop_tree()  # so that the idle workers exit
    await asyncio.sleep(0.01)
    assert len(recorder.calls) == calls


@pytest.mark.asyncio
async def test_hook_can_snapshot_and_stop_the_tree():
    a, b = await chain("a", "b")
    holder: dict[str, Any] = {}
    seen: list[RunState] = []

    async def hook(state: RunState) -> None:
        seen.append(state)
        if len(seen) == 1:
            holder["inner"] = holder["executor"].snapshot()
            await holder["executor"].stop_tree()

    executor = TreeExecutor(
        uuid="run-stop", roots=[a], clock=TickClock(), on_checkpoint=hook
    )
    holder["executor"] = executor

    await run(executor)

    assert executor.status is RunStatus.CANCELLED
    assert executor.errors == []
    assert b.runs == 0
    assert holder["inner"].status is RunStatus.RUNNING
    assert len(seen) == 2
    assert seen[-1].status is RunStatus.CANCELLED
    assert last(seen[-1]) == ("cancelled", None)


@pytest.mark.asyncio
async def test_slow_hook_keeps_its_worker_busy():
    root = Node(registered_task("root"), uuid="root", timeout=5)
    children = [Node(registered_task(n), uuid=n, timeout=5) for n in ("x", "y", "z")]
    for child in children:
        await root.connect(child)
    seen: list[RunState] = []

    async def hook(state: RunState) -> None:
        seen.append(state)
        if last(state) == ("node_finished", "x"):
            await asyncio.sleep(0.05)  # the pool resizes while this call waits

    executor = TreeExecutor(
        uuid="run-slow", roots=[root], clock=TickClock(), on_checkpoint=hook
    )

    await run(executor)

    assert executor.status is RunStatus.COMPLETED
    assert [child.runs for child in children] == [1, 1, 1]
    assert len(seen) == 4 + 1
    assert last(seen[-1]) == ("completed", None)
    assert all(node.status is NodeStatus.DONE for node in seen[-1].nodes.values())


@pytest.mark.asyncio
async def test_hook_may_change_its_state():
    a, _ = await chain("a", "b")

    async def hook(state: RunState) -> None:
        state.events.clear()
        state.nodes.clear()
        state.roots.clear()
        state.errors.clear()

    executor = TreeExecutor(
        uuid="run-change", roots=[a], clock=TickClock(), on_checkpoint=hook
    )

    await run(executor)

    assert executor.status is RunStatus.COMPLETED
    assert [e.type for e in executor.events] == [
        "run_started",
        "node_started",
        "node_finished",
        "node_started",
        "node_finished",
        "completed",
    ]
    saved = executor.snapshot()
    assert set(saved.nodes) == {"a", "b"}
    assert saved.roots == ["a"]


# --- a failing hook (integration) -----------------------------------------------


@pytest.mark.asyncio
async def test_failing_hook_fails_the_run():
    a, b = await chain("a", "b")
    recorder = Recorder(fail=lambda state, number: number == 1)
    executor = TreeExecutor(
        uuid="run-7", roots=[a], clock=TickClock(), on_checkpoint=recorder
    )

    await run(executor)

    assert executor.status is RunStatus.FAILED
    assert len(executor.errors) == 1
    assert executor.errors[0] is recorder.raised[0]
    assert (a.status, a.runs) == (NodeStatus.DONE, 1)
    assert (b.status, b.runs) == (NodeStatus.PENDING, 0)
    assert [e.type for e in executor.events] == [
        "run_started",
        "node_started",
        "node_finished",
        "checkpoint_failed",
        "failed",
    ]
    assert executor.snapshot().errors[0].node is None
    assert len(recorder.calls) == 2
    assert recorder.states[-1].status is RunStatus.FAILED


@pytest.mark.asyncio
async def test_failing_hook_stops_other_branches():
    counts: dict[str, int] = {}
    r = Node(registered_task("r"), uuid="r", timeout=5)
    slow = Node(counting_task("slow", counts, delay=0.1), uuid="slow", timeout=5)
    fast = Node(registered_task("fast"), uuid="fast", timeout=5)
    late = Node(registered_task("late"), uuid="late", timeout=5)
    await r.connect(slow)
    await r.connect(fast)
    await fast.connect(late)
    recorder = Recorder(
        fail=lambda state, number: last(state) == ("node_finished", "fast")
    )
    executor = TreeExecutor(
        uuid="run-8", roots=[r], clock=TickClock(), on_checkpoint=recorder
    )

    await run(executor)

    assert executor.status is RunStatus.FAILED
    assert (slow.status, slow.runs) == (NodeStatus.DONE, 1)
    assert late.runs == 0
    assert len(recorder.raised) == 1
    assert executor.errors == recorder.raised
    assert [last(s) for s in recorder.states] == [
        ("node_finished", "r"),
        ("node_finished", "fast"),
        ("node_finished", "slow"),
        ("failed", None),
    ]


@pytest.mark.asyncio
async def test_hook_that_always_fails():
    r = Node(registered_task("r"), uuid="r", timeout=5)
    a = Node(registered_task("a"), uuid="a", timeout=5)
    b = Node(registered_task("b"), uuid="b", timeout=5)
    await r.connect(a)
    await r.connect(b)
    recorder = Recorder(fail=lambda state, number: True)
    executor = TreeExecutor(
        uuid="run-9", roots=[r], clock=TickClock(), on_checkpoint=recorder
    )

    await run(executor)

    assert executor.status is RunStatus.FAILED
    assert len(recorder.calls) == 2  # after `r`, and the terminal call
    assert executor.errors == recorder.raised
    assert [e.type for e in executor.events].count("failed") == 1
    assert [a.runs, b.runs] == [0, 0]


@pytest.mark.asyncio
async def test_failing_terminal_call_turns_completed_into_failed():
    a, _ = await chain("a", "b")
    failing = {"on": True}
    recorder = Recorder(
        fail=lambda state, number: failing["on"] and state.status is RunStatus.COMPLETED
    )
    executor = TreeExecutor(
        uuid="run-10", roots=[a], clock=TickClock(), on_checkpoint=recorder
    )

    await run(executor)

    assert executor.status is RunStatus.FAILED
    assert [e.type for e in executor.events][-3:] == [
        "completed",
        "checkpoint_failed",
        "failed",
    ]
    assert len(recorder.raised) == 1
    assert executor.errors == recorder.raised
    assert len(recorder.calls) == 2 + 1
    assert last(recorder.states[-1]) == ("completed", None)
    assert executor.snapshot().summary()["status"] == "failed"
    assert_gapless(executor)
    failed_seq = executor.events[-1].seq

    failing["on"] = False
    before = executor.results
    out = await resume(executor)

    assert out == before  # nothing ran again; the run's earlier results stay
    assert executor.status is RunStatus.COMPLETED
    assert [e.type for e in executor.events if e.seq > failed_seq] == [
        "resumed",
        "completed",
    ]
    assert len(recorder.calls) == 4
    assert recorder.states[-1].status is RunStatus.COMPLETED


@pytest.mark.asyncio
async def test_failing_terminal_call_after_stop():
    async def stopped_run(name: str, recorder: Recorder) -> TreeExecutor:
        holder: dict[str, TreeExecutor] = {}

        async def stopper() -> str:
            await holder["executor"].stop_tree()
            return name

        TaskRegistry.register(name, stopper)
        a = Node(stopper, uuid="a", timeout=5)
        b = Node(registered_task(f"{name}-b"), uuid="b", timeout=5)
        await a.connect(b)
        executor = TreeExecutor(
            uuid=name, roots=[a], clock=TickClock(), on_checkpoint=recorder
        )
        holder["executor"] = executor
        await run(executor)
        assert b.runs == 0
        return executor

    # Not on state.status: stop_tree() sets CANCELLED at once, so the call
    # after `node_finished a` already has status `cancelled`.
    failing = Recorder(fail=lambda state, number: last(state)[0] == "cancelled")
    executor = await stopped_run("run-11a", failing)

    assert executor.status is RunStatus.FAILED
    assert [e.type for e in executor.events][-3:] == [
        "cancelled",
        "checkpoint_failed",
        "failed",
    ]
    assert executor.errors == failing.raised
    assert len(failing.raised) == 1
    assert len(failing.calls) == 2

    quiet = Recorder()
    executor = await stopped_run("run-11b", quiet)

    assert executor.status is RunStatus.CANCELLED
    assert [s.status for s in quiet.states] == [
        RunStatus.CANCELLED,
        RunStatus.CANCELLED,
    ]
    assert last(quiet.states[0]) == ("node_finished", "a")
    assert last(quiet.states[1]) == ("cancelled", None)


@pytest.mark.asyncio
async def test_snapshot_failure_inside_checkpoint_fails_the_run():
    # ? REASON: the node returns an output that cannot be encoded. An
    # unregistered task is not used any more: `run()` now rejects it with
    # ValidationError before any node starts. `validate()` cannot see an
    # output before the run, so this failure still happens inside a checkpoint.
    async def returns_object() -> object:
        return object()

    TaskRegistry.register("returns_object", returns_object)
    a = Node(returns_object, uuid="a", timeout=5)
    recorder = Recorder()
    executor = TreeExecutor(
        uuid="run-12", roots=[a], clock=TickClock(), on_checkpoint=recorder
    )

    await run(executor)

    assert executor.status is RunStatus.FAILED
    assert recorder.calls == []  # snapshot() fails before the hook is called
    # One error from the call after `node_finished a`, one from the terminal call.
    assert len(executor.errors) == 2
    assert all(isinstance(e, UnserializableValueError) for e in executor.errors)
    assert all(e.slot == "output" for e in executor.errors)
    assert [e.type for e in executor.events] == [
        "run_started",
        "node_started",
        "node_finished",
        "checkpoint_failed",
        "failed",
        "checkpoint_failed",
    ]


@pytest.mark.asyncio
async def test_non_awaitable_hook_fails_the_run():
    a = Node(registered_task("a"), uuid="a", timeout=5)
    executor = TreeExecutor(
        uuid="run-13",
        roots=[a],
        clock=TickClock(),
        on_checkpoint=lambda state: None,
    )

    await run(executor)

    assert executor.status is RunStatus.FAILED
    assert a.status is NodeStatus.DONE
    assert len(executor.errors) == 2
    assert all(isinstance(e, TypeError) for e in executor.errors)


@pytest.mark.asyncio
async def test_resume_after_failing_hook_runs_the_unqueued_child():
    a, b = await chain("a", "b")
    recorder = Recorder(fail=lambda state, number: number == 1)
    executor = TreeExecutor(
        uuid="run-requeue", roots=[a], clock=TickClock(), on_checkpoint=recorder
    )
    await run(executor)
    assert executor.status is RunStatus.FAILED
    assert b.runs == 0

    out = await resume(executor)

    assert out == [a, b]
    assert executor.status is RunStatus.COMPLETED
    assert [a.runs, b.runs] == [1, 1]
    assert [last(s) for s in recorder.states[-2:]] == [
        ("node_finished", "b"),
        ("completed", None),
    ]
    assert_gapless(executor)


# --- crash recovery (integration) -----------------------------------------------


def log(*entries: tuple[str, str | None]) -> list[Event]:
    """Events from `(type, node)` pairs, with `seq` 1, 2, ... and `at` START.
    `node_finished` gets `{"runtime": 0.0}`."""
    events = []
    for seq, (kind, node) in enumerate(entries, start=1):
        data = {"runtime": 0.0} if kind == "node_finished" else None
        events.append(Event(seq=seq, at=START, type=kind, node=node, data=data))
    return events


def roundtrip(state: RunState) -> RunState:
    """`state` after `to_dict()`, a JSON text round trip and `from_dict()`."""
    return RunState.from_dict(json.loads(json.dumps(state.to_dict(), allow_nan=False)))


@pytest.mark.asyncio
async def test_crash_restore_from_last_call_and_resume():
    old: dict[str, int] = {}
    a, b, c = [Node(counting_task(n, old), uuid=n, timeout=5) for n in "abc"]
    await a.connect(b)
    await b.connect(c)
    recorder = Recorder()
    live = TreeExecutor(
        uuid="run-crash", roots=[a], clock=TickClock(), on_checkpoint=recorder
    )
    await run(live)
    assert last(recorder.states[0]) == ("node_finished", "a")
    blob = recorder.blobs[0]  # the last save before the process died

    TaskRegistry.clear()  # a new process
    new: dict[str, int] = {}
    for name in "abc":
        counting_task(name, new)
    recorder2 = Recorder()
    executor = TreeExecutor.restore(
        RunState.from_dict(json.loads(blob)),
        clock=TickClock(),
        on_checkpoint=recorder2,
    )
    assert executor.status is RunStatus.RUNNING
    assert recorder2.calls == []

    out = await resume(executor)

    a2 = executor.roots[0]
    b2 = a2.children[0]
    c2 = b2.children[0]
    assert executor.status is RunStatus.COMPLETED
    assert new == {"b": 1, "c": 1}
    assert [a2.runs, b2.runs, c2.runs] == [1, 1, 1]
    assert out == [a2, b2, c2]  # the whole run: a was restored, b and c ran
    assert [(e.type, e.node) for e in executor.events] == [
        ("run_started", None),
        ("node_started", "a"),
        ("node_finished", "a"),
        ("resumed", None),
        ("node_started", "b"),
        ("node_finished", "b"),
        ("node_started", "c"),
        ("node_finished", "c"),
        ("completed", None),
    ]
    assert_gapless(executor)
    assert [last(s) for s in recorder2.states] == [
        ("node_finished", "b"),
        ("node_finished", "c"),
        ("completed", None),
    ]


@pytest.mark.asyncio
async def test_crash_save_with_a_running_node_reruns_it():
    old: dict[str, int] = {}
    r = Node(counting_task("r", old), uuid="r", timeout=5)
    x = Node(counting_task("x", old, delay=0.1), uuid="x", timeout=5)
    y = Node(counting_task("y", old), uuid="y", timeout=5)
    await r.connect(x)
    await r.connect(y)
    recorder = Recorder()
    live = TreeExecutor(
        uuid="run-crash-x", roots=[r], clock=TickClock(), on_checkpoint=recorder
    )
    await run(live)
    index = [last(s) for s in recorder.states].index(("node_finished", "y"))
    saved = recorder.states[index]
    assert [e.type for e in saved.events if e.node == "x"] == ["node_started"]
    assert saved.nodes["x"].status is NodeStatus.READY  # running, saved as ready
    blob = recorder.blobs[index]

    TaskRegistry.clear()  # a new process
    new: dict[str, int] = {}
    for name in "rxy":
        counting_task(name, new)
    executor = TreeExecutor.restore(
        RunState.from_dict(json.loads(blob)), clock=TickClock()
    )

    out = await resume(executor)

    r2 = executor.roots[0]
    x2, y2 = r2.children
    assert executor.status is RunStatus.COMPLETED
    assert new == {"x": 1}
    assert [r2.runs, x2.runs, y2.runs] == [1, 2, 1]
    assert out == [r2, y2, x2]  # the whole run: r and y were restored, x ran
    assert_gapless(executor)


@pytest.mark.asyncio
async def test_resume_running_state_only_once():
    counts: dict[str, int] = {}
    counting_task("slow", counts, delay=0.05)
    state = RunState(
        run_id="run-crash-twice",
        status=RunStatus.RUNNING,
        saved_at=START,
        roots=["a"],
        nodes={"a": saved_node("slow", status=NodeStatus.READY, runs=1)},
        events=log(("run_started", None), ("node_started", "a")),
    )
    clock = FixedClock()
    executor = TreeExecutor.restore(roundtrip(state), clock=clock)
    assert executor.status is RunStatus.RUNNING

    first = asyncio.create_task(executor.resume())
    await asyncio.sleep(0.01)
    events_before = executor.events
    calls_before = clock.calls
    with pytest.raises(RunStatusError) as info:
        await executor.resume()

    assert info.value.status is RunStatus.RUNNING
    assert str(info.value) == (
        "Cannot resume run 'run-crash-twice': its status is 'running'; "
        "only 'failed' and 'paused' runs can be resumed."
    )
    assert executor.status is RunStatus.RUNNING
    assert executor.events == events_before
    assert clock.calls == calls_before

    out = await asyncio.wait_for(first, timeout=3.0)

    assert out == [executor.roots[0]]
    assert executor.status is RunStatus.COMPLETED
    assert counts == {"slow": 1}
    assert executor.roots[0].runs == 2
    assert [e.type for e in executor.events].count("resumed") == 1
    with pytest.raises(RunStatusError) as info:
        await executor.resume()
    assert info.value.status is RunStatus.COMPLETED


def test_resume_in_a_new_event_loop_after_overlapping_calls():
    """Calls that waited for each other in the first loop's run must not
    leave the checkpoint lock bound to that loop: `resume()` in a new loop,
    where calls overlap again, completes instead of hanging."""
    failing = {"on": True}

    async def flaky() -> str:
        await asyncio.sleep(0.01)  # so that every child starts before one fails
        if failing["on"]:
            raise ValueError("boom")
        return "flaky"

    TaskRegistry.register("flaky", flaky)

    async def build() -> Node:
        root = Node(registered_task("root"), uuid="root", timeout=5)
        for i in range(4):
            await root.connect(Node(flaky, uuid=f"k{i}", timeout=5))
        return root

    root = asyncio.run(build())
    recorder = Recorder(delay=0.02)  # so that the calls wait for each other
    executor = TreeExecutor(
        uuid="run-loops", roots=[root], clock=TickClock(), on_checkpoint=recorder
    )
    asyncio.run(run(executor))
    assert executor.status is RunStatus.FAILED
    assert len(executor.errors) == 4

    failing["on"] = False
    asyncio.run(resume(executor))

    assert executor.status is RunStatus.COMPLETED
    assert [child.runs for child in root.children] == [2, 2, 2, 2]
    assert recorder.max_active == 1
    assert last(recorder.states[-1]) == ("completed", None)
