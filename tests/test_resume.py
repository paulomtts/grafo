"""`TreeExecutor.resume()` runs a FAILED or PAUSED run again from where it
stopped. The nodes to run are worked out from the graph and the event log
(`_ready_nodes`), never read from a queue: failed nodes, nodes whose last run
started and did not finish, roots that never ran, and nodes whose parents all
finished after the node last started. The event log goes on with one
`resumed` event and stays gapless however many times the run is resumed."""

import asyncio
import json
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Any

import pytest

import grafo
import grafo.errors
from grafo import (
    EdgeState,
    Event,
    HookRegistry,
    Node,
    NodeState,
    NodeStatus,
    RestoredError,
    RunState,
    RunStatus,
    RunStatusError,
    TaskRegistry,
    TreeExecutor,
)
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


class SwitchClock:
    """A fake clock that returns START, raises RuntimeError("clock broke")
    or returns a naive datetime, as `mode` says. Counts its calls."""

    def __init__(self) -> None:
        self.calls = 0
        self.mode = "ok"

    def __call__(self) -> datetime:
        self.calls += 1
        if self.mode == "raise":
            raise RuntimeError("clock broke")
        if self.mode == "naive":
            return datetime(2026, 1, 2, 3, 4, 5)
        return START


class FailOnCallClock:
    """A fake clock that returns START, but raises RuntimeError on its n-th
    call (n from 1) only."""

    def __init__(self, fail_on: int) -> None:
        self.calls = 0
        self.fail_on = fail_on

    def __call__(self) -> datetime:
        self.calls += 1
        if self.calls == self.fail_on:
            raise RuntimeError("clock broke")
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


def restored(state: RunState, clock: Callable[[], datetime]) -> TreeExecutor:
    """`state` saved as JSON text, the registries cleared and every task in
    `state.nodes` registered again under its name (a new process), then
    `TreeExecutor.restore()` with `clock`."""
    blob = json.dumps(state.to_dict(), allow_nan=False)
    names = {node.task: TaskRegistry.get(node.task) for node in state.nodes.values()}
    TaskRegistry.clear()
    for name, fn in names.items():
        TaskRegistry.register(name, fn)
    return TreeExecutor.restore(RunState.from_dict(json.loads(blob)), clock=clock)


async def run(executor: TreeExecutor) -> list:
    """`executor.run()`, failing the test after 3 seconds."""
    return await asyncio.wait_for(executor.run(), timeout=3.0)


async def resume(executor: TreeExecutor) -> list:
    """`executor.resume()`, failing the test after 3 seconds."""
    return await asyncio.wait_for(executor.resume(), timeout=3.0)


def types_after(executor: TreeExecutor, seq: int) -> list[str]:
    """The types of the events with a `seq` greater than `seq`, in order."""
    return [e.type for e in executor.events if e.seq > seq]


def assert_gapless(executor: TreeExecutor) -> None:
    seqs = [e.seq for e in executor.events]
    assert seqs == list(range(1, len(seqs) + 1))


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


# --- resume() on a live executor (integration) ---------------------------------


@pytest.mark.asyncio
async def test_resume_failed_run_after_fixing_coroutine():
    async def broken() -> str:
        await asyncio.sleep(0.01)  # so that `ok` has finished when this fails
        raise ValueError("boom")

    async def fixed() -> str:
        return "fixed"

    r = Node(registered_task("r"), uuid="r", timeout=5)
    ok = Node(registered_task("ok"), uuid="ok", timeout=5)
    bad = Node(broken, uuid="bad", timeout=5)
    after = Node(registered_task("after"), uuid="after", timeout=5)
    await r.connect(ok)
    await r.connect(bad)
    await bad.connect(after)
    executor = TreeExecutor(uuid="run-7", roots=[r], clock=TickClock())
    first = await run(executor)
    first_copy = list(first)
    assert executor.status is RunStatus.FAILED
    failed_seq = executor.events[-1].seq

    bad.coroutine = fixed
    out = await resume(executor)

    assert executor.status is RunStatus.COMPLETED
    assert [r.runs, ok.runs, bad.runs, after.runs] == [1, 1, 2, 1]
    assert out[: len(first_copy)] == first_copy  # the whole run
    assert len(out) == len(first_copy) + 2
    assert out[-2] is bad
    assert out[-1] is after
    assert len(executor.errors) == 1
    assert isinstance(executor.errors[0], ValueError)
    assert first == first_copy
    assert out is not first
    assert types_after(executor, failed_seq) == [
        "resumed",
        "node_started",
        "node_finished",
        "node_started",
        "node_finished",
        "completed",
    ]
    assert [e.node for e in executor.events if e.seq > failed_seq] == [
        None,
        "bad",
        "bad",
        "after",
        "after",
        None,
    ]
    assert_gapless(executor)


async def stopped_tree(
    late_count: int,
) -> tuple[TreeExecutor, Node, Node, Node, list[Node]]:
    """Runs `r -> bad`, `r -> slow`, `slow -> late0..` where `bad` fails while
    `slow` sleeps, so the stop drops every `late` node. Returns the executor,
    `r`, `bad`, `slow` and the `late` nodes. The run ended FAILED."""

    async def broken() -> str:
        await asyncio.sleep(0.01)  # so that `slow` has started when this fails
        raise ValueError("boom")

    async def sleepy() -> str:
        await asyncio.sleep(0.1)
        return "slow"

    r = Node(registered_task("r"), uuid="r", timeout=5)
    bad = Node(broken, uuid="bad", timeout=5)
    slow = Node(sleepy, uuid="slow", timeout=5)
    lates = [
        Node(registered_task(f"late{i}"), uuid=f"late{i}", timeout=5)
        for i in range(late_count)
    ]
    await r.connect(bad)
    await r.connect(slow)
    for late in lates:
        await slow.connect(late)
    executor = TreeExecutor(uuid="run-8", roots=[r], clock=TickClock())
    await run(executor)
    assert executor.status is RunStatus.FAILED
    assert slow.runs == 1
    assert all(late.runs == 0 for late in lates)
    assert all(late.status is NodeStatus.PENDING for late in lates)
    return executor, r, bad, slow, lates


@pytest.mark.asyncio
async def test_resume_runs_children_dropped_by_the_stop():
    executor, r, bad, slow, (late,) = await stopped_tree(1)

    bad.coroutine = registered_task("fixed")
    await resume(executor)

    assert executor.status is RunStatus.COMPLETED
    assert late.runs == 1
    assert late.status is NodeStatus.DONE
    assert slow.runs == 1
    assert bad.runs == 2
    assert r.runs == 1


@pytest.mark.asyncio
async def test_resume_wide_fan_out_runs_every_dropped_node():
    executor, _, bad, _, lates = await stopped_tree(20)
    before = executor.results

    bad.coroutine = registered_task("fixed")
    out = await resume(executor)

    assert executor.status is RunStatus.COMPLETED
    assert all(late.runs == 1 for late in lates)
    assert out[: len(before)] == before  # the whole run
    new = out[len(before) :]
    assert len(new) == 21
    assert {node.uuid for node in new} == {"bad"} | {late.uuid for late in lates}
    assert_gapless(executor)


@pytest.mark.asyncio
async def test_resuming_twice_keeps_one_gapless_log():
    calls = {"b": 0, "c": 0}

    def fails_once(name: str) -> Callable[..., Any]:
        async def coroutine() -> str:
            calls[name] += 1
            if calls[name] == 1:
                raise ValueError(f"{name} first call")
            return name

        TaskRegistry.register(name, coroutine)  # so that snapshot() can save it
        return coroutine

    r = Node(registered_task("r"), uuid="r", timeout=5)
    b = Node(fails_once("b"), uuid="b", timeout=5)
    c = Node(fails_once("c"), uuid="c", timeout=5)
    await r.connect(b)
    await b.connect(c)
    executor = TreeExecutor(uuid="run-11", roots=[r], clock=TickClock())

    await run(executor)
    assert executor.status is RunStatus.FAILED
    second = await resume(executor)
    assert executor.status is RunStatus.FAILED
    assert second == [r, b]
    third = await resume(executor)
    assert executor.status is RunStatus.COMPLETED
    assert third == [r, b, c]

    assert_gapless(executor)
    assert [e.type for e in executor.events] == [
        "run_started",
        "node_started",
        "node_finished",
        "node_started",
        "node_failed",
        "failed",
        "resumed",
        "node_started",
        "node_finished",
        "node_started",
        "node_failed",
        "failed",
        "resumed",
        "node_started",
        "node_finished",
        "completed",
    ]
    times = [e.at for e in executor.events]
    assert times == sorted(times)
    assert len(executor.errors) == 2
    assert executor.snapshot().summary()["status"] == "completed"


async def assert_rejected(
    executor: TreeExecutor, clock: FixedClock, status: RunStatus
) -> None:
    """`resume()` raises RunStatusError for `status` and changes nothing."""
    events_before = executor.events
    errors_before = list(executor.errors)
    calls_before = clock.calls

    with pytest.raises(RunStatusError) as info:
        await executor.resume()

    assert info.value.status is status
    assert str(info.value) == (
        f"Cannot resume run {executor.name!r}: its status is {status.value!r}; "
        f"only 'failed' and 'paused' runs can be resumed."
    )
    assert executor.status is status
    assert executor.events == events_before
    assert executor.errors == errors_before
    assert clock.calls == calls_before


async def reject_created(clock: FixedClock) -> None:
    a = Node(registered_task("a"), uuid="a", timeout=5)
    executor = TreeExecutor(uuid="run-created", roots=[a], clock=clock)
    await assert_rejected(executor, clock, RunStatus.CREATED)
    assert a.runs == 0


async def reject_completed(clock: FixedClock) -> None:
    a = Node(registered_task("a"), uuid="a", timeout=5)
    executor = TreeExecutor(uuid="run-completed", roots=[a], clock=clock)
    await run(executor)
    await assert_rejected(executor, clock, RunStatus.COMPLETED)
    assert a.runs == 1


async def reject_cancelled(clock: FixedClock) -> None:
    a = Node(registered_task("a"), uuid="a", timeout=5)
    executor = TreeExecutor(uuid="run-cancelled", roots=[a], clock=clock)
    await executor.stop_tree()
    await assert_rejected(executor, clock, RunStatus.CANCELLED)
    assert a.runs == 0


async def reject_running(clock: FixedClock) -> None:
    holder: dict[str, Any] = {}

    async def probe() -> None:
        await assert_rejected(holder["executor"], clock, RunStatus.RUNNING)
        holder["checked"] = True

    a = Node(probe, uuid="a", timeout=5)
    executor = TreeExecutor(uuid="run-running", roots=[a], clock=clock)
    holder["executor"] = executor
    await run(executor)
    assert executor.errors == []
    assert holder.get("checked") is True
    assert executor.status is RunStatus.COMPLETED


async def reject_pausing(clock: FixedClock) -> None:
    registered_task("t")
    state = RunState(
        run_id="run-pausing",
        status=RunStatus.PAUSING,
        saved_at=START,
        roots=["a"],
        nodes={"a": saved_node(status=NodeStatus.READY)},
        events=log(
            ("run_started", None),
            ("pause_requested", None),
        ),
    )
    executor = TreeExecutor.restore(roundtrip(state), clock=clock)
    await assert_rejected(executor, clock, RunStatus.PAUSING)
    assert executor.roots[0].runs == 0


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "case",
    [
        reject_created,
        reject_completed,
        reject_cancelled,
        reject_running,
        reject_pausing,
    ],
    ids=["created", "completed", "cancelled", "running", "pausing"],
)
async def test_resume_rejects_other_statuses(case):
    await asyncio.wait_for(case(FixedClock()), timeout=3.0)


@pytest.mark.asyncio
async def test_resume_while_resuming_is_rejected():
    async def broken() -> str:
        raise ValueError("boom")

    async def slow_fix() -> str:
        await asyncio.sleep(0.05)
        return "fixed"

    bad = Node(broken, uuid="bad", timeout=5)
    clock = FixedClock()
    executor = TreeExecutor(uuid="run-twice", roots=[bad], clock=clock)
    await run(executor)
    bad.coroutine = slow_fix

    first = asyncio.create_task(executor.resume())
    await asyncio.sleep(0.01)
    await assert_rejected(executor, clock, RunStatus.RUNNING)
    out = await asyncio.wait_for(first, timeout=3.0)

    assert out == [bad]
    assert executor.status is RunStatus.COMPLETED
    assert [e.type for e in executor.events].count("resumed") == 1
    assert bad.runs == 2


@pytest.mark.asyncio
async def test_resume_clock_failure_changes_nothing():
    async def broken() -> str:
        raise ValueError("boom")

    r = Node(registered_task("r"), uuid="r", timeout=5)
    bad = Node(broken, uuid="bad", timeout=5)
    await r.connect(bad)
    clock = SwitchClock()
    executor = TreeExecutor(uuid="run-13", roots=[r], clock=clock)
    await run(executor)
    assert executor.status is RunStatus.FAILED
    events_before = executor.events
    errors_before = list(executor.errors)

    for mode, error in (("raise", RuntimeError), ("naive", ValueError)):
        clock.mode = mode
        with pytest.raises(error):
            await resume(executor)

        assert executor.status is RunStatus.FAILED
        assert executor.events == events_before
        assert executor.errors == errors_before
        assert bad.status is NodeStatus.FAILED
        assert bad.runs == 1

    clock.mode = "ok"
    bad.coroutine = registered_task("fixed")
    await resume(executor)
    assert executor.status is RunStatus.COMPLETED
    assert bad.runs == 2


@pytest.mark.asyncio
async def test_resume_after_clock_failure_with_no_failed_node():
    r = Node(registered_task("r"), uuid="r", timeout=5)
    # Calls: run_started 1, node_started 2, node_finished 3, the run's end 4.
    executor = TreeExecutor(uuid="run-clock", roots=[r], clock=FailOnCallClock(4))
    await run(executor)
    assert executor.status is RunStatus.FAILED
    assert r.status is NodeStatus.DONE
    failed_seq = executor.events[-1].seq

    out = await resume(executor)

    assert out == [r]  # nothing ran again; the result from before the failure
    assert executor.status is RunStatus.COMPLETED
    assert types_after(executor, failed_seq) == ["resumed", "completed"]
    assert len(executor.errors) == 1
    assert r.runs == 1


@pytest.mark.asyncio
async def test_resume_after_failure_in_on_after_run():
    calls = {"after": 0}

    async def after_hook() -> None:
        calls["after"] += 1
        if calls["after"] == 1:
            raise ValueError("after failed")

    async def a_task() -> str:
        return "a-output"

    async def b_task(x: str, keep: str) -> str:
        return f"{x}+{keep}"

    a = Node(a_task, uuid="a", timeout=5, on_after_run=(after_hook, None))
    b = Node(b_task, uuid="b", timeout=5, kwargs={"keep": "k"})
    await a.connect(b, forward="x")
    executor = TreeExecutor(uuid="run-15", roots=[a], clock=TickClock())
    await run(executor)
    assert executor.status is RunStatus.FAILED
    assert b.kwargs["x"] == "a-output"
    assert b.runs == 0

    await resume(executor)

    assert executor.status is RunStatus.COMPLETED
    assert a.runs == 2
    assert b.runs == 1
    assert b.kwargs == {"keep": "k", "x": "a-output"}
    assert b.output == "a-output+k"


@pytest.mark.asyncio
async def test_stop_during_resume_cancels():
    async def broken() -> str:
        raise ValueError("boom")

    async def slow_fix() -> str:
        await asyncio.sleep(0.2)
        return "fixed"

    bad = Node(broken, uuid="bad", timeout=5)
    clock = FixedClock()
    executor = TreeExecutor(uuid="run-18", roots=[bad], clock=clock)
    await run(executor)
    failed_seq = executor.events[-1].seq
    bad.coroutine = slow_fix

    task = asyncio.create_task(executor.resume())
    await asyncio.sleep(0.05)
    await executor.stop_tree()
    await asyncio.wait_for(task, timeout=3.0)

    assert executor.status is RunStatus.CANCELLED
    types = types_after(executor, failed_seq)
    assert types[0] == "resumed"
    assert types[-1] == "cancelled"
    assert types.count("cancelled") == 1
    assert len(executor.errors) == 1
    await assert_rejected(executor, clock, RunStatus.CANCELLED)


# --- resume() on a restored executor (integration) ------------------------------


@pytest.mark.asyncio
async def test_resume_restored_paused_state():
    for name in ("a", "b", "c"):
        registered_task(name)
    state = RunState(
        run_id="run-9",
        status=RunStatus.PAUSED,
        saved_at=START,
        roots=["a"],
        nodes={
            "a": saved_node("a", status=NodeStatus.DONE, runs=1, output="a"),
            "b": saved_node("b", status=NodeStatus.READY, level=1),
            "c": saved_node("c", level=2),
        },
        edges=[EdgeState(parent="a", child="b"), EdgeState(parent="b", child="c")],
        events=log(
            ("run_started", None),
            ("node_started", "a"),
            ("node_finished", "a"),
            ("pause_requested", None),
            ("paused", None),
        ),
    )
    executor = restored(state, TickClock())
    a = executor.roots[0]
    b = a.children[0]
    c = b.children[0]

    out = await resume(executor)

    assert [a.runs, b.runs, c.runs] == [1, 1, 1]
    assert out == [a, b, c]  # the whole run: a was restored, b and c ran
    assert executor.status is RunStatus.COMPLETED
    resumed = executor.events[5]
    assert resumed.seq == 6
    assert resumed.type == "resumed"
    summary = executor.snapshot().summary()
    assert summary["pauses"][0]["resumed_at"] == resumed.to_dict()["at"]
    assert summary["status"] == "completed"
    assert_gapless(executor)


@pytest.mark.asyncio
async def test_resume_cycle_reruns_done_node():
    async def a_task() -> str:
        return "new-a"

    async def b_task(x: str, me: Node, back: Node) -> str:
        # The first run of `b` is only in the hand-built log; this call is
        # its second run, which ends the cycle.
        await me.disconnect(back)
        return f"b saw {x}"

    TaskRegistry.register("a_task", a_task)
    TaskRegistry.register("b_task", b_task)
    state = RunState(
        run_id="run-10",
        status=RunStatus.PAUSED,
        saved_at=START,
        roots=["a"],
        nodes={
            "a": saved_node("a_task", status=NodeStatus.DONE, runs=1, output="old-a"),
            "b": saved_node(
                "b_task",
                status=NodeStatus.DONE,
                runs=1,
                level=1,
                kwargs={"x": "old-a", "me": {"$node": "b"}, "back": {"$node": "a"}},
                output="b saw old-a",
            ),
        },
        edges=[
            EdgeState(parent="a", child="b", forward="x"),
            EdgeState(parent="b", child="a"),
        ],
        events=log(
            ("run_started", None),
            ("node_started", "a"),
            ("node_finished", "a"),
            ("node_started", "b"),
            ("node_finished", "b"),
            ("pause_requested", None),
            ("paused", None),
        ),
    )
    executor = restored(state, TickClock())
    a = executor.roots[0]
    b = a.children[0]

    await resume(executor)

    assert executor.errors == []
    assert executor.status is RunStatus.COMPLETED
    assert a.runs == 2
    assert b.runs == 2
    assert b.kwargs["x"] == "new-a"
    assert b.output == "b saw new-a"
    assert b.children == []


@pytest.mark.asyncio
async def test_resume_keeps_value_from_parent_that_does_not_rerun():
    async def c_task(x: str, y: str) -> str:
        return f"{x}/{y}"

    registered_task("p1")
    registered_task("p2")
    TaskRegistry.register("c_task", c_task)
    state = RunState(
        run_id="run-two-parents",
        status=RunStatus.PAUSED,
        saved_at=START,
        roots=["p1", "p2"],
        nodes={
            "p1": saved_node("p1", status=NodeStatus.READY, runs=1),
            "p2": saved_node("p2", status=NodeStatus.DONE, runs=1, output="p2"),
            "c": saved_node("c_task", level=1, kwargs={"x": "stale", "y": "old-p2"}),
        },
        edges=[
            EdgeState(parent="p1", child="c", forward="x"),
            EdgeState(parent="p2", child="c", forward="y"),
        ],
        events=log(
            ("run_started", None),
            ("node_started", "p1"),
            ("node_started", "p2"),
            ("node_finished", "p2"),
            ("pause_requested", None),
            ("paused", None),
        ),
    )
    executor = restored(state, TickClock())
    p1, p2 = executor.roots
    c = p1.children[0]

    await resume(executor)

    assert executor.errors == []
    assert executor.status is RunStatus.COMPLETED
    assert [p1.runs, p2.runs, c.runs] == [2, 1, 1]
    assert c.kwargs == {"x": "p1", "y": "old-p2"}
    assert c.output == "p1/old-p2"


@pytest.mark.asyncio
async def test_resume_with_no_ready_node_completes():
    registered_task("t")
    state = RunState(
        run_id="run-14",
        status=RunStatus.PAUSED,
        saved_at=START,
        roots=["a"],
        nodes={
            "a": saved_node(status=NodeStatus.DONE, runs=1),
            "b": saved_node(status=NodeStatus.DONE, runs=1, level=1),
        },
        edges=[EdgeState(parent="a", child="b")],
        events=log(
            ("run_started", None),
            ("node_started", "a"),
            ("node_finished", "a"),
            ("node_started", "b"),
            ("node_finished", "b"),
            ("pause_requested", None),
            ("paused", None),
        ),
    )
    executor = restored(state, TickClock())
    a, b = executor.roots[0], executor.roots[0].children[0]

    out = await resume(executor)

    assert out == [a, b]  # nothing ran again; the restored results stay
    assert executor.status is RunStatus.COMPLETED
    assert [e.type for e in executor.events][-2:] == ["resumed", "completed"]
    a = executor.roots[0]
    assert [a.runs, a.children[0].runs] == [1, 1]
    assert_gapless(executor)


@pytest.mark.asyncio
async def test_resume_restored_failed_run_new_process():
    async def broken() -> str:
        raise ValueError("boom")

    async def working() -> str:
        return "works"

    TaskRegistry.register("bad_task", broken)
    r = Node(registered_task("r_task"), uuid="r", timeout=5)
    bad = Node(broken, uuid="bad", timeout=5)
    await r.connect(bad)
    live = TreeExecutor(uuid="run-16", roots=[r], clock=FixedClock())
    await run(live)
    assert live.status is RunStatus.FAILED
    blob = json.dumps(live.snapshot().to_dict(), allow_nan=False)

    TaskRegistry.clear()
    registered_task("r_task")
    TaskRegistry.register("bad_task", working)
    executor = TreeExecutor.restore(
        RunState.from_dict(json.loads(blob)), clock=FixedClock()
    )
    out = await resume(executor)

    bad2 = executor.roots[0].children[0]
    assert executor.status is RunStatus.COMPLETED
    assert out == [executor.roots[0], bad2]  # the whole run
    assert bad2.runs == 2
    assert executor.roots[0].runs == 1
    assert len(executor.errors) == 1
    assert isinstance(executor.errors[0], RestoredError)
    assert str(executor.errors[0]) == "boom"


@pytest.mark.asyncio
async def test_resume_cut_off_node_runs_again():
    registered_task("t")
    state = RunState(
        run_id="run-17",
        status=RunStatus.PAUSED,
        saved_at=START,
        roots=["a"],
        nodes={
            "a": saved_node(status=NodeStatus.DONE, runs=1),
            "n": saved_node(status=NodeStatus.READY, runs=1, level=1),
        },
        edges=[EdgeState(parent="a", child="n")],
        events=log(
            ("run_started", None),
            ("node_started", "a"),
            ("node_finished", "a"),
            ("node_started", "n"),
            ("pause_requested", None),
            ("paused", None),
        ),
    )
    executor = restored(state, TickClock())
    n = executor.roots[0].children[0]

    out = await resume(executor)

    assert out == [executor.roots[0], n]  # the whole run
    assert n.runs == 2
    assert executor.roots[0].runs == 1
    assert executor.status is RunStatus.COMPLETED
