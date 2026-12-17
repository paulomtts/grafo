"""A node pauses the run with `raise grafo.Pause()`, from its coroutine or one
of its hooks. The executor treats it as a pause request from that node, not as
a failure: `pause_requested` has `{"by": <node uuid>}`, the node goes back to
READY with no result, its children are not queued, the other running nodes
finish, and the run ends PAUSED. Chunks a yielding node sent before the
`Pause` stay sent. `resume()` runs the pausing node again from its start."""

import asyncio
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Any

import pytest

import grafo
from grafo import (
    Chunk,
    HookRegistry,
    Node,
    NodeStatus,
    Pause,
    RunState,
    RunStatus,
    TaskRegistry,
    TreeExecutor,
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


def pauses_once(name: str, state: dict[str, bool]) -> Callable[..., Any]:
    """A new coroutine function that raises `Pause()` while `state["pause"]`
    is true, and returns `name` otherwise."""

    async def coroutine() -> str:
        if state["pause"]:
            raise Pause()
        return name

    return coroutine


async def run(executor: TreeExecutor) -> list:
    """`executor.run()`, failing the test after 3 seconds."""
    return await asyncio.wait_for(executor.run(), timeout=3.0)


async def resume(executor: TreeExecutor) -> list:
    """`executor.resume()`, failing the test after 3 seconds."""
    return await asyncio.wait_for(executor.resume(), timeout=3.0)


async def until(predicate: Callable[[], bool]) -> None:
    """Yields to the event loop until `predicate()` is true; fails the test
    after 3 seconds."""

    async def poll() -> None:
        while not predicate():
            await asyncio.sleep(0)

    await asyncio.wait_for(poll(), timeout=3.0)


def types(executor: TreeExecutor) -> list[str]:
    """The types of all events, in order."""
    return [e.type for e in executor.events]


def requests(executor: TreeExecutor) -> list[Any]:
    """The `data` of every `pause_requested` event, in order."""
    return [e.data for e in executor.events if e.type == "pause_requested"]


def started(executor: TreeExecutor, uuid: str) -> int:
    """How many `node_started` events node `uuid` has."""
    return sum(
        1 for e in executor.events if e.type == "node_started" and e.node == uuid
    )


def finished(executor: TreeExecutor, uuid: str) -> int:
    """How many `node_finished` events node `uuid` has."""
    return sum(
        1 for e in executor.events if e.type == "node_finished" and e.node == uuid
    )


def assert_gapless(executor: TreeExecutor) -> None:
    """`seq` is 1, 2, ..., len(events)."""
    seqs = [e.seq for e in executor.events]
    assert seqs == list(range(1, len(seqs) + 1))


def recording_hook(calls: list[str], name: str) -> Callable[..., Any]:
    """An `on_after_run` / `on_before_run` callback that appends `name` to `calls`."""

    async def hook() -> None:
        calls.append(name)

    return hook


# --- unit: the Pause class and its export ------------------------------------


def test_pause_is_exported_exception():
    # a BaseException, like asyncio.CancelledError, so `except Exception` in
    # a node does not swallow it
    assert issubclass(grafo.Pause, BaseException)
    assert not issubclass(grafo.Pause, Exception)
    assert grafo.Pause.__bases__ == (BaseException,)
    assert grafo.Pause is grafo.errors.Pause
    assert "Pause" in grafo.__all__
    assert grafo.__all__ == sorted(grafo.__all__)
    assert isinstance(Pause(), Pause)
    assert str(Pause("x")) == "x"


# --- integration: a node raises Pause in a live run --------------------------


@pytest.mark.asyncio
async def test_plain_node_raise_pause_pauses_run():
    state = {"pause": True}
    a = Node(pauses_once("a", state), uuid="a", timeout=5)
    b = Node(returns("b"), uuid="b", timeout=5)
    await a.connect(b)
    executor = TreeExecutor(roots=[a], clock=TickClock())

    out = await run(executor)

    assert executor.status is RunStatus.PAUSED
    assert executor.errors == []
    assert a.status is NodeStatus.READY
    assert a.runs == 1
    assert b.runs == 0
    assert b.status is NodeStatus.PENDING
    assert out == []
    assert types(executor) == [
        "run_started",
        "node_started",
        "pause_requested",
        "paused",
    ]
    request = executor.events[2]
    assert request.node is None
    assert request.data == {"by": "a"}
    assert_gapless(executor)


@pytest.mark.asyncio
@pytest.mark.parametrize("timeout", [0.5, None])
@pytest.mark.parametrize("after_await", [False, True])
async def test_pause_with_timeout_is_not_a_timeout(timeout, after_await):
    async def pauser() -> str:
        if after_await:
            await asyncio.sleep(0)
        raise Pause()

    a = Node(pauser, uuid="a", timeout=timeout)
    executor = TreeExecutor(roots=[a])

    await run(executor)

    kinds = types(executor)
    assert executor.status is RunStatus.PAUSED
    assert executor.errors == []
    assert "node_failed" not in kinds
    assert kinds == ["run_started", "node_started", "pause_requested", "paused"]
    assert requests(executor) == [{"by": "a"}]
    assert a.status is NodeStatus.READY


class Stream:
    """Yielding node g -> plain node c, with g forwarding as `data`. g yields
    1 and 2, then raises `Pause()` while `state["pause"]` is true, and stops
    otherwise. g's `on_after_run` appends "g" to `after`."""

    def __init__(self) -> None:
        self.state = {"pause": True}
        self.after: list[str] = []
        self.g_runs_seen: list[int] = []

    async def build(self) -> TreeExecutor:
        state = self.state

        async def stream():
            yield 1
            yield 2
            if state["pause"]:
                raise Pause()

        async def consume(data: Any) -> str:
            return "c"

        self.g = Node(
            stream,
            uuid="g",
            timeout=0.5,
            on_after_run=(recording_hook(self.after, "g"), None),
        )
        self.c = Node(consume, uuid="c", timeout=5)
        await self.g.connect(self.c, forward="data")
        return TreeExecutor(roots=[self.g])


@pytest.mark.asyncio
async def test_yielding_node_raise_pause_keeps_sent_chunks():
    stream = Stream()
    executor = await stream.build()

    out = await run(executor)

    assert executor.status is RunStatus.PAUSED
    assert executor.errors == []
    assert len(out) == 2
    assert all(isinstance(item, Chunk) for item in out)
    assert [item.output for item in out] == [1, 2]
    assert [item.uuid for item in out] == ["g", "g"]
    assert stream.g.status is NodeStatus.READY
    assert stream.g.runs == 1
    assert stream.c.runs == 0
    assert "data" not in stream.c.kwargs
    assert stream.after == []
    assert types(executor) == [
        "run_started",
        "node_started",
        "pause_requested",
        "paused",
    ]
    assert requests(executor) == [{"by": "g"}]


@pytest.mark.asyncio
async def test_yielding_node_raise_pause_during_yielding():
    stream = Stream()
    executor = await stream.build()
    items: list[Any] = []

    async def consume() -> None:
        async for item in executor.yielding():
            items.append(item)

    await asyncio.wait_for(consume(), timeout=3.0)

    assert [item.output for item in items] == [1, 2]
    assert [item.uuid for item in items] == ["g", "g"]
    assert executor.status is RunStatus.PAUSED
    assert executor.errors == []
    assert stream.g.status is NodeStatus.READY
    assert stream.c.runs == 0


@pytest.mark.asyncio
async def test_resume_reruns_pausing_node():
    state = {"pause": True}
    TaskRegistry.register("a", pauses_once("a", state))

    async def b_task(value: str) -> str:
        return f"b got {value}"

    TaskRegistry.register("b", b_task)
    a = Node(TaskRegistry.get("a"), uuid="a", timeout=5)
    b = Node(b_task, uuid="b", timeout=5)
    await a.connect(b, forward="value")
    executor = TreeExecutor(roots=[a], clock=TickClock())

    await run(executor)

    assert executor.status is RunStatus.PAUSED
    paused_at = executor.events[-1].to_dict()["at"]
    summary = executor.snapshot().summary()
    assert summary["status"] == "paused"
    assert summary["pauses"] == [
        {"paused_at": paused_at, "resumed_at": None, "by": "a"}
    ]
    assert summary["counts"]["ready"] == 1
    assert summary["counts"]["pending"] == 1

    state["pause"] = False
    out = await resume(executor)

    assert executor.status is RunStatus.COMPLETED
    assert executor.errors == []
    assert a.runs == 2
    assert b.runs == 1
    assert a.status is NodeStatus.DONE
    assert b.output == "b got a"
    assert [item.uuid for item in out] == ["a", "b"]
    assert started(executor, "a") == 2
    assert finished(executor, "a") == 1
    resumed_at = next(e for e in executor.events if e.type == "resumed")
    after = executor.snapshot().summary()
    assert after["pauses"] == [
        {
            "paused_at": paused_at,
            "resumed_at": resumed_at.to_dict()["at"],
            "by": "a",
        }
    ]
    assert_gapless(executor)


@pytest.mark.asyncio
async def test_node_pauses_again_after_resume():
    state = {"pause": True}
    a = Node(pauses_once("a", state), uuid="a", timeout=5)
    b = Node(returns("b"), uuid="b", timeout=5)
    await a.connect(b)
    executor = TreeExecutor(roots=[a])

    await run(executor)
    out = await resume(executor)  # state["pause"] is still true

    assert executor.status is RunStatus.PAUSED
    assert out == []
    assert requests(executor) == [{"by": "a"}, {"by": "a"}]
    assert types(executor).count("paused") == 2
    assert a.runs == 2
    assert a.status is NodeStatus.READY
    assert b.runs == 0

    state["pause"] = False
    await resume(executor)
    assert executor.status is RunStatus.COMPLETED
    assert [a.runs, b.runs] == [3, 1]


@pytest.mark.asyncio
async def test_resume_reruns_yielding_pausing_node():
    stream = Stream()
    executor = await stream.build()
    await run(executor)
    assert executor.status is RunStatus.PAUSED

    stream.state["pause"] = False
    out = await resume(executor)

    assert executor.status is RunStatus.COMPLETED
    assert executor.errors == []
    # The whole run: the chunks of the paused first run, then the rerun's.
    chunks = [item for item in out if isinstance(item, Chunk)]
    assert [item.output for item in chunks] == [1, 2, 1, 2]
    assert out[-1] is stream.c
    assert stream.g.runs == 2
    assert stream.c.runs == 1
    assert stream.g.status is NodeStatus.DONE
    assert stream.after == ["g"]


@pytest.mark.asyncio
async def test_pause_from_on_before_run_hook():
    state = {"pause": True}
    ran: list[str] = []

    async def before() -> None:
        if state["pause"]:
            raise Pause()

    async def work() -> str:
        ran.append("a")
        return "a"

    a = Node(work, uuid="a", timeout=5, on_before_run=(before, None))
    executor = TreeExecutor(roots=[a])

    await run(executor)

    assert executor.status is RunStatus.PAUSED
    assert ran == []
    assert a.status is NodeStatus.READY
    assert requests(executor) == [{"by": "a"}]
    assert executor.errors == []

    state["pause"] = False
    await resume(executor)

    assert executor.status is RunStatus.COMPLETED
    assert ran == ["a"]
    assert a.runs == 2


@pytest.mark.asyncio
async def test_pause_from_node_while_siblings_run():
    s_started = asyncio.Event()
    gate = asyncio.Event()

    async def sibling() -> str:
        s_started.set()
        await gate.wait()
        return "s"

    async def pauser() -> str:
        await s_started.wait()
        raise Pause()

    r = Node(returns("r"), uuid="r", timeout=5)
    p = Node(pauser, uuid="p", timeout=5)
    s = Node(sibling, uuid="s", timeout=5)
    s2 = Node(returns("s2"), uuid="s2", timeout=5)
    await r.connect(p)
    await r.connect(s)
    await s.connect(s2)
    executor = TreeExecutor(roots=[r])

    task = asyncio.create_task(run(executor))
    await until(lambda: executor.status is RunStatus.PAUSING)
    gate.set()
    out = await task

    assert executor.status is RunStatus.PAUSED
    assert executor.errors == []
    assert s.status is NodeStatus.DONE
    assert s.runs == 1
    assert any(item is s for item in out)
    assert all(item is not p for item in out)
    assert s2.runs == 0
    assert s2.status is NodeStatus.PENDING
    assert p.status is NodeStatus.READY
    assert p.runs == 1
    assert requests(executor) == [{"by": "p"}]
    seq = {(e.type, e.node): e.seq for e in executor.events}
    assert (
        seq[("node_started", "s")]
        < seq[("pause_requested", None)]
        < seq[("node_finished", "s")]
    )
    assert types(executor)[-1] == "paused"
    assert_gapless(executor)


@pytest.mark.asyncio
async def test_second_pause_from_node_adds_no_request():
    gate = asyncio.Event()
    started_events = {"p1": asyncio.Event(), "p2": asyncio.Event()}
    state = {"pause": True}

    def gated(name: str) -> Callable[..., Any]:
        async def coroutine() -> str:
            started_events[name].set()
            await gate.wait()
            if state["pause"]:
                raise Pause()
            return name

        return coroutine

    p1 = Node(gated("p1"), uuid="p1", timeout=5)
    p2 = Node(gated("p2"), uuid="p2", timeout=5)
    executor = TreeExecutor(roots=[p1, p2])

    task = asyncio.create_task(run(executor))
    await asyncio.wait_for(
        asyncio.gather(*(e.wait() for e in started_events.values())), timeout=3.0
    )
    gate.set()
    await task

    kinds = types(executor)
    assert executor.status is RunStatus.PAUSED
    assert kinds.count("pause_requested") == 1
    assert kinds.count("paused") == 1
    assert requests(executor)[0]["by"] in ("p1", "p2")
    for n in (p1, p2):
        assert n.status is NodeStatus.READY
        assert n.runs == 1
    assert executor.errors == []

    state["pause"] = False
    await resume(executor)
    assert executor.status is RunStatus.COMPLETED
    assert [p1.runs, p2.runs] == [2, 2]


@pytest.mark.asyncio
async def test_node_pause_after_host_pause_keeps_host_as_pauser():
    started_event = asyncio.Event()
    gate = asyncio.Event()

    async def pauser() -> str:
        started_event.set()
        await gate.wait()
        raise Pause()

    p = Node(pauser, uuid="p", timeout=5)
    executor = TreeExecutor(roots=[p])

    task = asyncio.create_task(run(executor))
    await asyncio.wait_for(started_event.wait(), timeout=3.0)
    executor.pause()
    gate.set()
    await task

    assert executor.status is RunStatus.PAUSED
    assert requests(executor) == [{"by": "host"}]
    assert types(executor).count("paused") == 1
    assert p.status is NodeStatus.READY
    assert executor.errors == []


@pytest.mark.asyncio
async def test_pause_from_node_with_sibling_error_fails():
    gate = asyncio.Event()
    started_events = {"p": asyncio.Event(), "f": asyncio.Event()}
    state = {"broken": True}

    async def pauser() -> str:
        started_events["p"].set()
        await gate.wait()
        if state["broken"]:
            raise Pause()
        return "p"

    async def failer() -> str:
        started_events["f"].set()
        await gate.wait()
        if state["broken"]:
            raise ValueError("f broke")
        return "f"

    p = Node(pauser, uuid="p", timeout=5)
    f = Node(failer, uuid="f", timeout=5)
    executor = TreeExecutor(roots=[p, f])

    task = asyncio.create_task(run(executor))
    await asyncio.wait_for(
        asyncio.gather(*(e.wait() for e in started_events.values())), timeout=3.0
    )
    gate.set()
    await task

    kinds = types(executor)
    assert executor.status is RunStatus.FAILED
    assert kinds[-1] == "failed"
    assert "paused" not in kinds
    assert requests(executor) == [{"by": "p"}]
    assert len(executor.errors) == 1
    assert isinstance(executor.errors[0], ValueError)
    assert p.status is NodeStatus.READY
    assert f.status is NodeStatus.FAILED

    state["broken"] = False
    await resume(executor)

    assert executor.status is RunStatus.COMPLETED
    assert [p.runs, f.runs] == [2, 2]
    assert len(executor.errors) == 1


@pytest.mark.asyncio
async def test_pause_from_node_after_stop_tree_cancels():
    started_event = asyncio.Event()
    gate = asyncio.Event()

    async def pauser() -> str:
        started_event.set()
        await gate.wait()
        raise Pause()

    p = Node(pauser, uuid="p", timeout=5)
    executor = TreeExecutor(roots=[p])

    task = asyncio.create_task(run(executor))
    await asyncio.wait_for(started_event.wait(), timeout=3.0)
    await executor.stop_tree()
    gate.set()
    await task

    kinds = types(executor)
    assert executor.status is RunStatus.CANCELLED
    assert kinds == ["run_started", "node_started", "cancelled"]
    assert p.status is NodeStatus.READY
    assert executor.errors == []


@pytest.mark.asyncio
async def test_pause_from_node_clock_failure_fails_run():
    clock = BreakableClock()

    async def breaker() -> str:
        clock.broken = True
        raise Pause()

    a = Node(breaker, uuid="a", timeout=5)
    executor = TreeExecutor(roots=[a], clock=clock)

    await run(executor)  # Pause never escapes the worker

    events = executor.events
    kinds = [e.type for e in events]
    assert executor.status is RunStatus.FAILED
    assert executor.errors
    assert all(isinstance(e, RuntimeError) for e in executor.errors)
    index = kinds.index("pause_requested")
    assert events[index].data == {"by": "a"}
    assert events[index].at == events[index - 1].at
    assert kinds[-1] == "failed"
    assert "paused" not in kinds
    assert a.status is NodeStatus.READY


# --- review focus: inputs the card's tests leave open -------------------------


@pytest.mark.asyncio
async def test_yielding_pause_well_before_deadline_is_a_pause():
    async def stream():
        yield 1
        await asyncio.sleep(0.1)
        raise Pause()

    g = Node(stream, uuid="g", timeout=0.6)
    executor = TreeExecutor(roots=[g])

    out = await run(executor)

    assert executor.status is RunStatus.PAUSED
    assert executor.errors == []
    assert [item.output for item in out] == [1]
    assert g.status is NodeStatus.READY


@pytest.mark.asyncio
async def test_pause_from_on_before_forward_reruns_without_override_error():
    state = {"pause": True}

    async def hold(data: str) -> str:
        if state["pause"]:
            raise Pause()
        return data

    async def take_x(x: str) -> str:
        return f"b1 got {x}"

    async def take_y(y: str) -> str:
        return f"b2 got {y}"

    a = Node(returns("a"), uuid="a", timeout=5)
    b1 = Node(take_x, uuid="b1", timeout=5)
    b2 = Node(take_y, uuid="b2", timeout=5)
    await a.connect(b1, forward="x")
    await a.connect(b2, forward="y", on_before_forward=hold)
    executor = TreeExecutor(roots=[a])

    out = await run(executor)

    assert executor.status is RunStatus.PAUSED
    assert out == []
    assert a.status is NodeStatus.READY
    assert [b1.runs, b2.runs] == [0, 0]
    assert requests(executor) == [{"by": "a"}]

    state["pause"] = False
    await resume(executor)

    assert executor.status is RunStatus.COMPLETED
    assert executor.errors == []
    assert a.runs == 2
    assert b1.output == "b1 got a"
    assert b2.output == "b2 got a"


@pytest.mark.asyncio
async def test_pause_from_on_after_run_mid_chain_reruns_node():
    state = {"pause": True}

    async def after() -> None:
        if state["pause"]:
            raise Pause()

    async def leaf_task(v: str) -> str:
        return f"leaf got {v}"

    r = Node(returns("r"), uuid="r", timeout=5)
    m = Node(returns("m"), uuid="m", timeout=5, on_after_run=(after, None))
    leaf = Node(leaf_task, uuid="leaf", timeout=5)
    await r.connect(m)
    await m.connect(leaf, forward="v")
    executor = TreeExecutor(roots=[r])

    out = await run(executor)

    assert executor.status is RunStatus.PAUSED
    assert [item.uuid for item in out] == ["r"]
    assert m.status is NodeStatus.READY
    assert leaf.runs == 0
    assert requests(executor) == [{"by": "m"}]

    state["pause"] = False
    out = await resume(executor)

    assert executor.status is RunStatus.COMPLETED
    assert executor.errors == []
    assert [item.uuid for item in out] == ["r", "m", "leaf"]
    assert [r.runs, m.runs, leaf.runs] == [1, 2, 1]
    assert leaf.output == "leaf got m"


@pytest.mark.asyncio
async def test_pause_subclass_is_handled_as_pause():
    class WaitForApproval(Pause):
        pass

    async def pauser() -> str:
        raise WaitForApproval("needs a human")

    a = Node(pauser, uuid="a", timeout=5)
    executor = TreeExecutor(roots=[a])

    await run(executor)

    assert executor.status is RunStatus.PAUSED
    assert executor.errors == []
    assert requests(executor) == [{"by": "a"}]
    assert a.status is NodeStatus.READY


@pytest.mark.asyncio
async def test_restored_node_paused_run_reruns_pausing_node():
    state = {"pause": True}
    TaskRegistry.register("a", pauses_once("a", state))
    TaskRegistry.register("b", returns("b"))
    a = Node(TaskRegistry.get("a"), uuid="a", timeout=5)
    b = Node(TaskRegistry.get("b"), uuid="b", timeout=5)
    await a.connect(b)
    executor = TreeExecutor(roots=[a])
    await run(executor)
    assert executor.status is RunStatus.PAUSED

    saved = RunState.from_dict(executor.snapshot().to_dict())
    assert saved.nodes["a"].status is NodeStatus.READY
    assert saved.nodes["a"].runs == 1

    state["pause"] = False
    restored = TreeExecutor.restore(saved)
    out = await resume(restored)

    assert restored.status is RunStatus.COMPLETED
    assert restored.errors == []
    assert [item.uuid for item in out] == ["a", "b"]
    a2 = restored.roots[0]
    assert a2.runs == 2
    assert a2.children[0].runs == 1
