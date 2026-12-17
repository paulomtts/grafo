"""Regression tests for review findings on the durable-runs branch. Each test
names the finding it covers (F1, F2, ...)."""

import json
from typing import Any

import pytest

from grafo import (
    HookRegistry,
    Node,
    RunState,
    RunStatus,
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
