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
