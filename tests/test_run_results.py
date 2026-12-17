"""The executor keeps one list of results for the whole run and never empties
it. `run()` and `resume()` return a copy of the whole list, `yielding()` walks
it without taking items out, `results` returns a copy, and `restore()`
rebuilds it from the event log and the saved outputs."""

import asyncio
import itertools
import json
from collections.abc import AsyncIterator, Callable
from typing import Any

import pytest

from grafo import (
    Chunk,
    Node,
    Pause,
    RunState,
    RunStatus,
    TaskRegistry,
    TreeExecutor,
)


@pytest.fixture(autouse=True)
def clean_registry():
    TaskRegistry.clear()
    yield
    TaskRegistry.clear()


def shape(results: list[Any]) -> list[tuple[str, str, Any]]:
    """`("node", uuid, output)` for a Node and `("chunk", uuid, output)` for a
    Chunk, in order."""
    out = []
    for item in results:
        if isinstance(item, Chunk):
            out.append(("chunk", item.uuid, item.output))
        else:
            out.append(("node", item.uuid, item._output))
    return out


def roundtrip(state: RunState) -> RunState:
    """`state` after `to_dict()`, a JSON text round trip and `from_dict()`."""
    return RunState.from_dict(json.loads(json.dumps(state.to_dict())))


def returns(name: str) -> Callable[..., Any]:
    """A new coroutine function, registered as `name`, that returns `name`."""

    async def coroutine() -> str:
        return name

    TaskRegistry.register(name, coroutine)
    return coroutine


def counts(name: str, n: int) -> Callable[..., Any]:
    """A new async generator function, registered as `name`, that yields
    `name-0` ... `name-{n-1}`."""

    async def coroutine() -> AsyncIterator[str]:
        for i in range(n):
            yield f"{name}-{i}"

    TaskRegistry.register(name, coroutine)
    return coroutine


def pauses_once(name: str, state: dict[str, bool]) -> Callable[..., Any]:
    """Registered as `name`: raises `Pause()` while `state["stop"]` is true,
    and returns `name` otherwise."""

    async def coroutine() -> str:
        if state["stop"]:
            raise Pause()
        return name

    TaskRegistry.register(name, coroutine)
    return coroutine


def fails_once(name: str, state: dict[str, bool]) -> Callable[..., Any]:
    """Registered as `name`: raises `RuntimeError` while `state["stop"]` is
    true, and returns `name` otherwise."""

    async def coroutine() -> str:
        if state["stop"]:
            raise RuntimeError("boom")
        return name

    TaskRegistry.register(name, coroutine)
    return coroutine


def yields_then(name: str, state: dict[str, bool], error: Any) -> Callable[..., Any]:
    """Registered as `name`: yields `name-0`, then raises `error()` while
    `state["stop"]` is true, then yields `name-1`."""

    async def coroutine() -> AsyncIterator[str]:
        yield f"{name}-0"
        if state["stop"]:
            raise error()
        yield f"{name}-1"

    TaskRegistry.register(name, coroutine)
    return coroutine


async def chain(*nodes: Node) -> None:
    for parent, child in itertools.pairwise(nodes):
        await parent.connect(child)


async def drain(executor: TreeExecutor) -> list[Any]:
    async def collect() -> list[Any]:
        return [item async for item in executor.yielding(latency=0.001)]

    return await asyncio.wait_for(collect(), timeout=3.0)


# --- run() and results ----------------------------------------------------------


@pytest.mark.asyncio
async def test_run_returns_a_copy_of_the_whole_list():
    a = Node(returns("a"), uuid="a", timeout=5)
    b = Node(returns("b"), uuid="b", timeout=5)
    await chain(a, b)
    executor = TreeExecutor(roots=[a])

    result = await executor.run()

    assert executor.status is RunStatus.COMPLETED
    assert result == [a, b]
    assert result is not executor._output
    result.clear()
    assert executor.results == [a, b]


@pytest.mark.asyncio
async def test_results_returns_a_new_list_each_time():
    a = Node(returns("a"), uuid="a", timeout=5)
    executor = TreeExecutor(roots=[a])
    assert executor.results == []

    await executor.run()

    first = executor.results
    assert first == [a]
    assert first is not executor.results
    first.append("x")
    assert executor.results == [a]


# --- yielding() -----------------------------------------------------------------


@pytest.mark.asyncio
async def test_yielding_leaves_the_list_full():
    a = Node(returns("a"), uuid="a", timeout=5)
    y = Node(counts("y", 2), uuid="y", timeout=5)
    await chain(a, y)
    executor = TreeExecutor(roots=[a])

    seen = await drain(executor)

    assert shape(seen) == [
        ("node", "a", "a"),
        ("chunk", "y", "y-0"),
        ("chunk", "y", "y-1"),
    ]
    assert executor.results == seen


@pytest.mark.asyncio
async def test_yielding_again_starts_from_the_first_result():
    """A new `yielding()` call reads the list from its start. On a failed run
    no node runs again (that is `resume()`), so it yields the earlier
    results only."""
    state = {"stop": True}
    a = Node(returns("a"), uuid="a", timeout=5)
    f = Node(fails_once("f", state), uuid="f", timeout=5)
    await chain(a, f)
    executor = TreeExecutor(roots=[a])
    assert await drain(executor) == [a]
    assert executor.status is RunStatus.FAILED

    assert await drain(executor) == [a]
    assert executor.results == [a]


@pytest.mark.asyncio
async def test_yielding_still_ends_when_the_run_pauses():
    state = {"stop": True}
    a = Node(returns("a"), uuid="a", timeout=5)
    p = Node(pauses_once("p", state), uuid="p", timeout=5)
    await chain(a, p)
    executor = TreeExecutor(roots=[a])

    assert await drain(executor) == [a]
    assert executor.status is RunStatus.PAUSED


# --- resume() -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_resume_after_pause_returns_the_whole_run():
    state = {"stop": True}
    a = Node(returns("a"), uuid="a", timeout=5)
    p = Node(pauses_once("p", state), uuid="p", timeout=5)
    await chain(a, p)
    executor = TreeExecutor(roots=[a])
    assert await executor.run() == [a]

    state["stop"] = False
    result = await executor.resume()

    assert result == [a, p]
    assert result is not executor._output
    assert executor.results == [a, p]


@pytest.mark.asyncio
async def test_resume_after_failure_returns_the_whole_run():
    state = {"stop": True}
    a = Node(returns("a"), uuid="a", timeout=5)
    f = Node(fails_once("f", state), uuid="f", timeout=5)
    await chain(a, f)
    executor = TreeExecutor(roots=[a])
    assert await executor.run() == [a]

    state["stop"] = False
    assert await executor.resume() == [a, f]


@pytest.mark.asyncio
async def test_resume_keeps_the_chunks_of_a_failed_yielding_run():
    state = {"stop": True}
    y = Node(yields_then("y", state, RuntimeError), uuid="y", timeout=5)
    executor = TreeExecutor(roots=[y])
    await executor.run()

    state["stop"] = False
    result = await executor.resume()

    assert shape(result) == [
        ("chunk", "y", "y-0"),
        ("chunk", "y", "y-0"),
        ("chunk", "y", "y-1"),
    ]


# --- restore() ------------------------------------------------------------------


@pytest.mark.asyncio
async def test_restore_rebuilds_the_list_of_a_finished_run():
    a = Node(returns("a"), uuid="a", timeout=5)
    y = Node(counts("y", 2), uuid="y", timeout=5)
    b = Node(returns("b"), uuid="b", timeout=5)
    await chain(a, y, b)
    executor = TreeExecutor(roots=[a])
    live = await executor.run()

    restored = TreeExecutor.restore(roundtrip(executor.snapshot()))

    assert shape(restored.results) == shape(live)
    a2 = restored.roots[0]
    assert restored.results[0] is a2


@pytest.mark.asyncio
async def test_restore_then_resume_returns_the_whole_run():
    state = {"stop": True}
    a = Node(returns("a"), uuid="a", timeout=5)
    p = Node(pauses_once("p", state), uuid="p", timeout=5)
    await chain(a, p)
    executor = TreeExecutor(roots=[a])
    await executor.run()

    restored = TreeExecutor.restore(roundtrip(executor.snapshot()))
    assert shape(restored.results) == [("node", "a", "a")]

    state["stop"] = False
    assert shape(await restored.resume()) == [("node", "a", "a"), ("node", "p", "p")]


@pytest.mark.asyncio
async def test_restore_matches_a_node_that_failed_then_reran():
    state = {"stop": True}
    a = Node(returns("a"), uuid="a", timeout=5)
    f = Node(fails_once("f", state), uuid="f", timeout=5)
    await chain(a, f)
    executor = TreeExecutor(roots=[a])
    await executor.run()
    state["stop"] = False
    live = await executor.resume()

    restored = TreeExecutor.restore(roundtrip(executor.snapshot()))

    assert shape(live) == [("node", "a", "a"), ("node", "f", "f")]
    assert shape(restored.results) == shape(live)


def loops_once(name: str) -> Callable[..., Any]:
    """Registered as `name`: returns `name`; on its second run it first
    disconnects `node` from `target`, which ends a two-node cycle."""
    runs = {"n": 0}

    async def coroutine(node: Node, target: Node) -> str:
        runs["n"] += 1
        if runs["n"] == 2:
            await node.disconnect(target)
        return name

    TaskRegistry.register(name, coroutine)
    return coroutine


@pytest.mark.asyncio
async def test_restore_matches_a_node_that_ran_twice():
    a = Node(returns("a"), uuid="a", timeout=5)
    b = Node(loops_once("b"), uuid="b", timeout=5)
    b.kwargs = {"node": b, "target": a}
    await a.connect(b)
    await b.connect(a)
    executor = TreeExecutor(roots=[a])
    live = await executor.run()
    assert live == [a, b, a, b]

    restored = TreeExecutor.restore(roundtrip(executor.snapshot()))

    assert shape(restored.results) == shape(live)
    a2, b2, a3, b3 = restored.results
    assert a2 is a3 is restored.roots[0]
    assert b2 is b3


@pytest.mark.asyncio
async def test_restore_matches_the_chunks_of_a_failed_yielding_node():
    state = {"stop": True}
    a = Node(returns("a"), uuid="a", timeout=5)
    y = Node(yields_then("y", state, RuntimeError), uuid="y", timeout=5)
    await chain(a, y)
    executor = TreeExecutor(roots=[a])
    live = await executor.run()

    restored = TreeExecutor.restore(roundtrip(executor.snapshot()))

    assert shape(live) == [("node", "a", "a"), ("chunk", "y", "y-0")]
    assert shape(restored.results) == shape(live)


@pytest.mark.asyncio
async def test_restore_matches_a_paused_node():
    state = {"stop": True}
    a = Node(returns("a"), uuid="a", timeout=5)
    p = Node(pauses_once("p", state), uuid="p", timeout=5)
    y = Node(yields_then("y", state, Pause), uuid="y", timeout=5)
    await a.connect(p)
    executor = TreeExecutor(roots=[a, y])
    live = await executor.run()
    assert executor.status is RunStatus.PAUSED

    restored = TreeExecutor.restore(roundtrip(executor.snapshot()))

    assert sorted(shape(restored.results)) == sorted(shape(live))
    assert ("node", "p", None) not in shape(live)
    assert ("chunk", "y", "y-0") in shape(live)


@pytest.mark.asyncio
async def test_restore_keeps_only_the_last_run_of_a_yielding_node():
    """The known limit: the saved state holds only the last run's chunks of a
    node, so the chunks of the failed first run are lost."""
    state = {"stop": True}
    y = Node(yields_then("y", state, RuntimeError), uuid="y", timeout=5)
    executor = TreeExecutor(roots=[y])
    await executor.run()
    state["stop"] = False
    live = await executor.resume()

    restored = TreeExecutor.restore(roundtrip(executor.snapshot()))

    assert shape(live) == [
        ("chunk", "y", "y-0"),
        ("chunk", "y", "y-0"),
        ("chunk", "y", "y-1"),
    ]
    assert shape(restored.results) == [
        ("chunk", "y", "y-0"),
        ("chunk", "y", "y-1"),
    ]


@pytest.mark.asyncio
async def test_restore_of_an_unstarted_run_has_no_results():
    a = Node(returns("a"), uuid="a", timeout=5)
    executor = TreeExecutor(roots=[a])

    restored = TreeExecutor.restore(roundtrip(executor.snapshot()))

    assert restored.results == []


# --- review fixes ---------------------------------------------------------------


@pytest.mark.asyncio
async def test_timed_out_yielding_node_keeps_only_the_items_it_yielded():
    """Items the producer made but the run never yielded before the timeout
    are not in `aggregated_output`, so restore() does not add them."""

    async def slow() -> AsyncIterator[int]:
        await asyncio.sleep(0.13)
        yield 1
        yield 2
        yield 3

    TaskRegistry.register("slow", slow)
    y = Node(slow, uuid="y", timeout=0.125)
    executor = TreeExecutor(roots=[y])
    live = await asyncio.wait_for(executor.run(), timeout=3.0)
    assert executor.status is RunStatus.FAILED

    yielded = [item.output for item in live]
    assert y._aggregated_output == yielded
    restored = TreeExecutor.restore(roundtrip(executor.snapshot()))
    assert shape(restored.results) == shape(live)


async def ended_run(fails: bool) -> TreeExecutor:
    """A run of a -> f that ended COMPLETED, or FAILED when `fails`."""
    state = {"stop": fails}
    a = Node(returns("a"), uuid="a", timeout=5)
    f = Node(fails_once("f", state), uuid="f", timeout=5)
    await chain(a, f)
    executor = TreeExecutor(roots=[a])
    await executor.run()
    return executor


def runs(executor: TreeExecutor) -> list[int]:
    a = executor.roots[0]
    return [a.runs, a.children[0].runs]


@pytest.mark.asyncio
@pytest.mark.parametrize("fails", [False, True])
async def test_run_again_on_a_restored_ended_run_runs_nothing(fails):
    """Like a live executor whose run ended: a second run() runs no node,
    appends no event and returns the list unchanged."""
    executor = await ended_run(fails)
    restored = TreeExecutor.restore(roundtrip(executor.snapshot()))
    events = restored.events
    before = restored.results

    live_again = await asyncio.wait_for(executor.run(), timeout=3.0)
    again = await asyncio.wait_for(restored.run(), timeout=3.0)

    assert shape(again) == shape(before) == shape(live_again)
    assert restored.events == events
    assert runs(restored) == runs(executor) == [1, 1]


@pytest.mark.asyncio
@pytest.mark.parametrize("fails", [False, True])
async def test_yielding_again_on_a_restored_ended_run_runs_nothing(fails):
    executor = await ended_run(fails)
    restored = TreeExecutor.restore(roundtrip(executor.snapshot()))
    events = restored.events
    before = restored.results

    assert shape(await drain(restored)) == shape(before) == shape(await drain(executor))
    assert restored.events == events
    assert runs(restored) == runs(executor) == [1, 1]


@pytest.mark.asyncio
async def test_run_again_on_a_restored_cancelled_run_matches_the_live_run():
    a = Node(returns("a"), uuid="a", timeout=5)
    executor = TreeExecutor(roots=[a])
    await executor.stop_tree()
    assert executor.status is RunStatus.CANCELLED
    restored = TreeExecutor.restore(roundtrip(executor.snapshot()))

    assert await asyncio.wait_for(restored.run(), timeout=3.0) == []
    assert await asyncio.wait_for(executor.run(), timeout=3.0) == []
    assert [e.type for e in restored.events] == [e.type for e in executor.events]
    assert restored.roots[0].runs == executor.roots[0].runs == 0


@pytest.mark.asyncio
async def test_resume_of_a_restored_failed_run_still_runs():
    state = {"stop": True}
    a = Node(returns("a"), uuid="a", timeout=5)
    f = Node(fails_once("f", state), uuid="f", timeout=5)
    await chain(a, f)
    executor = TreeExecutor(roots=[a])
    await executor.run()

    restored = TreeExecutor.restore(roundtrip(executor.snapshot()))
    state["stop"] = False

    assert shape(await restored.resume()) == [("node", "a", "a"), ("node", "f", "f")]
    assert restored.status is RunStatus.COMPLETED
