"""`TreeExecutor.events` is the append-only history of a run: when it
started, when each node started, finished or failed, and how the run ended."""

import asyncio
import dataclasses
from datetime import datetime, timedelta, timezone

import pytest
from conftest import create_node, cycle_coroutine

import grafo
import grafo.state
from grafo import Event, Node, RunStatus, TreeExecutor

MODES = ["run", "yielding"]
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


def make(
    name: str,
    ran: list[str],
    delay: float = 0.0,
    fail: bool = False,
    on_after_run=None,
) -> Node:
    """A node that records its name in `ran`, sleeps `delay`, then returns or raises."""

    async def coroutine(node: Node) -> str:
        ran.append(node.uuid)
        if delay:
            await asyncio.sleep(delay)
        if fail:
            raise ValueError(node.uuid)
        return node.uuid

    return create_node(name, coroutine, timeout=5, on_after_run=on_after_run)


async def drive(executor: TreeExecutor, mode: str) -> list:
    """Run the tree through `run()` or a full `yielding()` consumption."""
    if mode == "run":
        return await asyncio.wait_for(executor.run(), timeout=3.0)

    async def collect() -> list:
        return [item async for item in executor.yielding()]

    return await asyncio.wait_for(collect(), timeout=3.0)


def live_workers() -> list[asyncio.Task]:
    """Worker tasks that have not exited yet, tracked or popped."""
    return [
        task
        for task in asyncio.all_tasks()
        if "__worker" in task.get_coro().__qualname__ and not task.done()
    ]


def kinds(executor: TreeExecutor) -> list[tuple[str, str | None]]:
    return [(e.type, e.node) for e in executor.events]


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


# --- What a run appends (integration) -----------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_chain_exact_sequence(mode):
    ran: list[str] = []
    root, a, b = make("root", ran), make("a", ran), make("b", ran)
    await root.connect(a)
    await a.connect(b)
    clock = TickClock()
    executor = TreeExecutor(roots=[root], clock=clock)

    await drive(executor, mode)

    events = executor.events
    assert kinds(executor) == [
        ("run_started", None),
        ("node_started", "root"),
        ("node_finished", "root"),
        ("node_started", "a"),
        ("node_finished", "a"),
        ("node_started", "b"),
        ("node_finished", "b"),
        ("completed", None),
    ]
    assert [e.seq for e in events] == list(range(1, 9))
    assert [e.at for e in events] == [START + timedelta(seconds=i) for i in range(8)]
    assert all(e.at.tzinfo is timezone.utc for e in events)
    assert clock.calls == 8
    by_uuid = {"root": root, "a": a, "b": b}
    for e in events:
        if e.type == "node_finished":
            assert e.data.keys() == {"runtime"}
            assert isinstance(e.data["runtime"], float)
            assert e.data["runtime"] >= 0
            assert e.data["runtime"] == by_uuid[e.node].metadata.runtime
        else:
            assert e.data is None


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_failing_tree_exact_sequence(mode):
    ran: list[str] = []
    root = make("root", ran)
    bad = make("bad", ran, fail=True)
    never = make("never", ran)
    await root.connect(bad)
    await bad.connect(never)
    executor = TreeExecutor(roots=[root], clock=TickClock())

    await drive(executor, mode)

    assert kinds(executor) == [
        ("run_started", None),
        ("node_started", "root"),
        ("node_finished", "root"),
        ("node_started", "bad"),
        ("node_failed", "bad"),
        ("failed", None),
    ]
    assert executor.events[4].data == {"type": "ValueError", "message": "bad"}
    assert executor.events[-1].type == executor.status.value
    assert "never" not in ran


@pytest.mark.asyncio
async def test_root_failure_sequence():
    executor = TreeExecutor(roots=[make("root", [], fail=True)], clock=TickClock())

    await drive(executor, "run")

    assert kinds(executor) == [
        ("run_started", None),
        ("node_started", "root"),
        ("node_failed", "root"),
        ("failed", None),
    ]
    assert [e.seq for e in executor.events] == [1, 2, 3, 4]


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_cycle_exact_sequence(mode):
    a_runtimes: list[float] = []

    async def ok(node: Node) -> str:
        return node.uuid

    async def record_runtime() -> None:
        a_runtimes.append(a.metadata.runtime)

    a = create_node("a", ok, timeout=5, on_after_run=record_runtime)
    b = create_node("b", cycle_coroutine, timeout=5, kwargs={"child_node": a})
    await a.connect(b)
    executor = TreeExecutor(roots=[a], clock=TickClock())

    await drive(executor, mode)

    assert kinds(executor) == [
        ("run_started", None),
        ("node_started", "a"),
        ("node_finished", "a"),
        ("node_started", "b"),
        ("node_finished", "b"),
        ("node_started", "a"),
        ("node_finished", "a"),
        ("completed", None),
    ]
    assert [e.seq for e in executor.events] == list(range(1, 9))
    a_finished = [
        e.data["runtime"]
        for e in executor.events
        if e.type == "node_finished" and e.node == "a"
    ]
    assert len(a_runtimes) == 2
    assert a_finished == a_runtimes


@pytest.mark.asyncio
async def test_hook_failure_is_node_failed():
    async def ok(node: Node) -> str:
        return node.uuid

    async def bad_hook() -> None:
        raise RuntimeError("hook")

    node = create_node("hooked", ok, timeout=5, on_after_run=bad_hook)
    executor = TreeExecutor(roots=[node], clock=TickClock())

    await drive(executor, "run")

    assert kinds(executor) == [
        ("run_started", None),
        ("node_started", "hooked"),
        ("node_failed", "hooked"),
        ("failed", None),
    ]
    assert executor.events[2].data == {"type": "RuntimeError", "message": "hook"}


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_parallel_siblings_per_node_order(mode):
    ran: list[str] = []
    root = make("root", ran)
    for i in range(4):
        await root.connect(make(f"c{i}", ran, delay=0.01 * i))
    executor = TreeExecutor(roots=[root], clock=TickClock())

    await drive(executor, mode)

    got = kinds(executor)
    assert got[0] == ("run_started", None)
    assert got[-1] == ("completed", None)
    assert [e.seq for e in executor.events] == list(range(1, 13))
    root_finished = got.index(("node_finished", "root"))
    for i in range(4):
        name = f"c{i}"
        assert got.count(("node_started", name)) == 1
        assert got.count(("node_finished", name)) == 1
        started = got.index(("node_started", name))
        assert root_finished < started < got.index(("node_finished", name))


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_user_stop_gives_cancelled_once(mode):
    ran: list[str] = []

    async def stopper(node: Node) -> str:
        await asyncio.sleep(0.02)  # slow must be running before the stop
        await executor.stop_tree()
        return node.uuid

    root = make("root", ran)
    slow = make("slow", ran, delay=0.1)
    await slow.connect(make("after_slow", ran))
    await root.connect(create_node("stopper", stopper, timeout=5))
    await root.connect(slow)
    executor = TreeExecutor(roots=[root], clock=TickClock())

    await drive(executor, mode)

    got = kinds(executor)
    terminal = [t for t, _ in got if t in ("completed", "failed", "cancelled")]
    assert terminal == ["cancelled"]
    assert got[-1] == ("cancelled", None)
    assert ("node_finished", "slow") in got
    assert ("node_started", "after_slow") not in got
    assert executor.status is RunStatus.CANCELLED


@pytest.mark.asyncio
async def test_failed_after_stop_has_no_cancelled():
    ran: list[str] = []

    async def stopper(node: Node) -> str:
        await asyncio.sleep(0.05)  # late_bad must be running before the stop
        await executor.stop_tree()
        return node.uuid

    root = make("root", ran)
    await root.connect(create_node("stopper", stopper, timeout=5))
    await root.connect(make("late_bad", ran, delay=0.15, fail=True))
    executor = TreeExecutor(roots=[root], clock=TickClock())

    await drive(executor, "run")

    got = kinds(executor)
    assert ("node_failed", "late_bad") in got
    assert got[-1] == ("failed", None)
    assert ("cancelled", None) not in got
    assert executor.status is RunStatus.FAILED


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_stop_before_run_logs_only_cancelled(mode):
    ran: list[str] = []
    root = make("root", ran)
    await root.connect(make("child", ran))
    clock = TickClock()
    executor = TreeExecutor(roots=[root], clock=clock)

    await executor.stop_tree()
    assert executor.events == []
    await drive(executor, mode)

    assert kinds(executor) == [("cancelled", None)]
    assert executor.events[0].seq == 1
    assert clock.calls == 1
    assert ran == []


@pytest.mark.asyncio
async def test_no_new_events_after_end():
    clock = TickClock()
    executor = TreeExecutor(roots=[make("root", [])], clock=clock)
    await drive(executor, "run")
    first = executor.events
    calls = clock.calls

    await executor.stop_tree()
    await drive(executor, "run")

    assert executor.events == first
    assert clock.calls == calls


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_no_roots_no_events(mode):
    clock = TickClock()
    executor = TreeExecutor(roots=[], clock=clock)

    with pytest.raises(ValueError):
        await drive(executor, mode)

    assert executor.events == []
    assert clock.calls == 0


@pytest.mark.asyncio
async def test_events_returns_copies():
    root = make("root", [])
    executor = TreeExecutor(roots=[root], clock=TickClock())
    await drive(executor, "run")
    before = executor.events

    got = executor.events
    got.clear()
    finished = next(
        k for k, e in enumerate(executor.events) if e.type == "node_finished"
    )
    executor.events[finished].data["runtime"] = -1.0

    assert executor.events == before
    assert executor.events[finished].data["runtime"] >= 0
    assert executor.events is not executor.events


@pytest.mark.asyncio
async def test_clock_backwards_keeps_seq():
    values = [START - timedelta(seconds=i) for i in range(10)]
    calls = iter(values)
    executor = TreeExecutor(roots=[make("root", [])], clock=lambda: next(calls))

    await drive(executor, "run")

    events = executor.events
    assert [e.at for e in events] == values[: len(events)]
    assert [e.seq for e in events] == list(range(1, len(events) + 1))
    assert len(events) == 4


@pytest.mark.asyncio
async def test_non_utc_clock_gives_utc_at():
    plus_five = timezone(timedelta(hours=5))
    local = datetime(2026, 1, 2, 8, 4, 5, tzinfo=plus_five)
    executor = TreeExecutor(roots=[make("root", [])], clock=lambda: local)

    await drive(executor, "run")

    assert len(executor.events) == 4
    for e in executor.events:
        assert e.at.tzinfo is timezone.utc
        assert e.at == local
        assert e.at == START


# --- Review Focus: inputs the spec implies -----------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_yielding_node_finishes_once(mode):
    async def produce(node: Node):
        for i in range(3):
            await asyncio.sleep(0.01)
            yield f"{node.uuid} {i}"

    gen = create_node("gen", produce, timeout=5)
    after = make("after", [])
    await gen.connect(after)
    executor = TreeExecutor(roots=[gen], clock=TickClock())

    await drive(executor, mode)

    assert kinds(executor) == [
        ("run_started", None),
        ("node_started", "gen"),
        ("node_finished", "gen"),
        ("node_started", "after"),
        ("node_finished", "after"),
        ("completed", None),
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_join_node_starts_once_after_both_parents(mode):
    ran: list[str] = []
    root = make("root", ran)
    left = make("left", ran, delay=0.01)
    right = make("right", ran, delay=0.03)
    join = make("join", ran)
    await root.connect(left)
    await root.connect(right)
    await left.connect(join)
    await right.connect(join)
    executor = TreeExecutor(roots=[root], clock=TickClock())

    await drive(executor, mode)

    got = kinds(executor)
    assert got.count(("node_started", "join")) == 1
    started = got.index(("node_started", "join"))
    assert got.index(("node_finished", "left")) < started
    assert got.index(("node_finished", "right")) < started
    assert got[-1] == ("completed", None)


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_stop_from_hook_finishes_node_and_cancels(mode):
    async def stop_hook() -> None:
        await executor.stop_tree()

    ran: list[str] = []
    root = make("root", ran, on_after_run=stop_hook)
    await root.connect(make("child", ran))
    executor = TreeExecutor(roots=[root], clock=TickClock())

    await drive(executor, mode)

    assert kinds(executor) == [
        ("run_started", None),
        ("node_started", "root"),
        ("node_finished", "root"),
        ("cancelled", None),
    ]
    assert ran == ["root"]


@pytest.mark.asyncio
async def test_empty_exception_message():
    async def blank(node: Node) -> None:
        raise ValueError()

    executor = TreeExecutor(
        roots=[create_node("blank", blank, timeout=5)], clock=TickClock()
    )

    await drive(executor, "run")

    failed = [e for e in executor.events if e.type == "node_failed"]
    assert len(failed) == 1
    assert failed[0].data == {"type": "ValueError", "message": ""}


@pytest.mark.asyncio
async def test_events_read_inside_a_running_node():
    seen: list[list[tuple[str, str | None]]] = []

    async def peek(node: Node) -> str:
        seen.append(kinds(executor))
        return node.uuid

    root = make("root", [])
    await root.connect(create_node("peek", peek, timeout=5))
    executor = TreeExecutor(roots=[root], clock=TickClock())

    await drive(executor, "run")

    assert seen == [
        [
            ("run_started", None),
            ("node_started", "root"),
            ("node_finished", "root"),
            ("node_started", "peek"),
        ]
    ]
    assert kinds(executor)[-1] == ("completed", None)
    assert len(executor.events) == 6


# --- A bad clock during a run (integration) ----------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_clock_failure_at_start(mode):
    ran: list[str] = []
    root = make("root", ran)
    executor = TreeExecutor(roots=[root], clock=FailingClock(always=True))

    with pytest.raises(RuntimeError, match="clock"):
        await drive(executor, mode)
    await asyncio.sleep(0)

    assert executor.status is RunStatus.CREATED
    assert executor.events == []
    assert executor.errors == []
    assert root.status.value == "pending"
    assert root.runs == 0
    assert ran == []
    assert live_workers() == []


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_clock_failure_mid_run_does_not_hang(mode):
    ran: list[str] = []
    root, a = make("root", ran), make("a", ran)
    await root.connect(a)
    executor = TreeExecutor(roots=[root], clock=FailingClock(fail_on=(3,)))

    await drive(executor, mode)

    events = executor.events
    assert len(executor.errors) == 1
    assert isinstance(executor.errors[0], RuntimeError)
    assert executor.status is RunStatus.FAILED
    assert kinds(executor) == [
        ("run_started", None),
        ("node_started", "root"),
        ("node_finished", "root"),
        ("failed", None),
    ]
    assert events[2].at == events[1].at
    assert [e.seq for e in events] == [1, 2, 3, 4]
    assert root.status.value == "done"
    assert ran == ["root"]


@pytest.mark.asyncio
async def test_clock_failure_at_terminal_event():
    root = make("root", [])
    executor = TreeExecutor(roots=[root], clock=FailingClock(fail_on=(4,)))

    await drive(executor, "run")

    events = executor.events
    assert executor.status is RunStatus.FAILED
    assert len(executor.errors) == 1
    assert [e.type for e in events] == [
        "run_started",
        "node_started",
        "node_finished",
        "failed",
    ]
    assert events[-1].at == events[-2].at
    assert root.status.value == "done"


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_clock_failure_at_terminal_event_after_pre_run_stop(mode):
    executor = TreeExecutor(roots=[make("root", [])], clock=FailingClock(always=True))
    await executor.stop_tree()

    with pytest.raises(RuntimeError, match="clock"):
        await drive(executor, mode)
    await asyncio.sleep(0)

    assert executor.events == []
    assert executor.errors == []
    assert executor.status is RunStatus.CANCELLED
    assert live_workers() == []
