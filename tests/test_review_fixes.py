"""Regression tests for review findings on the durable-runs branch. Each test
names the finding it covers (F1, F2, ...)."""

import asyncio
import json
from typing import Any

import pytest

from grafo import (
    HookRegistry,
    Node,
    Pause,
    RunState,
    RunStatus,
    RunStatusError,
    TaskRegistry,
    TreeExecutor,
)


@pytest.fixture(autouse=True)
def clean_registries():
    TaskRegistry.clear()
    HookRegistry.clear()
    yield
    TaskRegistry.clear()
    HookRegistry.clear()


def roundtrip(state: RunState) -> RunState:
    return RunState.from_dict(json.loads(json.dumps(state.to_dict(), allow_nan=False)))


# --- F2: a yielding node that runs again starts with an empty chunk list ---


async def _failing_generator_tree(flag: dict[str, bool]) -> tuple[Node, Node]:
    async def gen():
        yield 1
        yield 2
        if flag["fail"]:
            raise RuntimeError("boom")
        yield 3

    async def sink(items: Any) -> Any:
        return items

    TaskRegistry.register("gen", gen)
    TaskRegistry.register("sink", sink)
    g = Node(gen, uuid="g", timeout=5)
    s = Node(sink, uuid="s", timeout=5)
    await g.connect(s, forward="items")
    return g, s


@pytest.mark.asyncio
async def test_f2_yielding_node_rerun_on_live_resume_does_not_duplicate_chunks():
    flag = {"fail": True}
    g, s = await _failing_generator_tree(flag)
    executor = TreeExecutor(roots=[g])
    await executor.run()
    assert executor.status is RunStatus.FAILED
    assert g.aggregated_output == [1, 2]

    flag["fail"] = False
    await executor.resume()

    assert executor.status is RunStatus.COMPLETED
    assert g.aggregated_output == [1, 2, 3]
    assert s.output == [1, 2, 3]


@pytest.mark.asyncio
async def test_f2_yielding_node_rerun_after_restore_does_not_duplicate_chunks():
    flag = {"fail": True}
    g, _ = await _failing_generator_tree(flag)
    executor = TreeExecutor(roots=[g])
    await executor.run()
    state = roundtrip(executor.snapshot())
    assert state.nodes["g"].output == [1, 2]

    flag["fail"] = False
    restored = TreeExecutor.restore(state)
    await restored.resume()

    g2 = restored.roots[0]
    assert restored.status is RunStatus.COMPLETED
    assert g2.aggregated_output == [1, 2, 3]
    assert g2.children[0].output == [1, 2, 3]


# --- F5: resume() clears the done-event of every node that is not done ---


@pytest.mark.asyncio
async def test_f5_resume_does_not_start_a_child_before_its_failed_parent_reruns():
    attempt = {"n": 0}

    async def p_task():
        attempt["n"] += 1
        if attempt["n"] > 1:
            await asyncio.sleep(0.2)  # slower on the rerun
        return "P-DATA"

    async def flaky_after():
        if attempt["n"] == 1:
            raise RuntimeError("after-hook failed once")

    async def r_task():
        await asyncio.sleep(0.05)
        return "r"

    async def q_task():
        return "q"

    async def c_task(p):
        return f"C saw {p!r}"

    p = Node(p_task, uuid="p", timeout=5, on_after_run=(flaky_after, None))
    r = Node(r_task, uuid="r", timeout=5)
    q = Node(q_task, uuid="q", timeout=5)
    c = Node(c_task, uuid="c", timeout=5)
    await r.connect(q)
    await q.connect(c)
    await p.connect(c, forward="p")
    executor = TreeExecutor(roots=[p, r])
    await executor.run()
    assert executor.status is RunStatus.FAILED

    await executor.resume()

    assert executor.status is RunStatus.COMPLETED, executor.errors
    assert c.output == "C saw 'P-DATA'"


# --- F6: run() and yielding() refuse a paused, pausing or running run ---


async def _paused_executor(ran: list[str]) -> TreeExecutor:
    async def a_task():
        ran.append("a")
        return "a"

    async def b_task():
        ran.append("b")
        raise Pause()

    TaskRegistry.register("a_task", a_task)
    TaskRegistry.register("b_task", b_task)
    a = Node(a_task, uuid="a", timeout=5)
    b = Node(b_task, uuid="b", timeout=5)
    await a.connect(b)
    executor = TreeExecutor(roots=[a])
    await executor.run()
    assert executor.status is RunStatus.PAUSED
    return executor


async def _consume(executor: TreeExecutor) -> list:
    return [item async for item in executor.yielding()]


@pytest.mark.asyncio
@pytest.mark.parametrize("call", [TreeExecutor.run, _consume], ids=["run", "yielding"])
@pytest.mark.parametrize("restored", [False, True], ids=["live", "restored"])
async def test_f6_run_on_a_paused_run_raises_and_says_resume(call, restored):
    ran: list[str] = []
    executor = await _paused_executor(ran)
    if restored:
        executor = TreeExecutor.restore(roundtrip(executor.snapshot()))
    events = executor.events

    with pytest.raises(RunStatusError, match="resume") as info:
        await call(executor)

    assert info.value.status is RunStatus.PAUSED
    assert ran == ["a", "b"]
    assert executor.events == events
    assert executor.status is RunStatus.PAUSED


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [RunStatus.RUNNING, RunStatus.PAUSING])
async def test_f6_run_on_a_restored_running_or_pausing_save_raises(status):
    ran: list[str] = []
    executor = await _paused_executor(ran)
    data = executor.snapshot().to_dict()
    data["status"] = status.value
    restored = TreeExecutor.restore(RunState.from_dict(data))

    with pytest.raises(RunStatusError, match="resume"):
        await restored.run()
    assert ran == ["a", "b"]
