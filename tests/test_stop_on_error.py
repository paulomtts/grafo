"""A failing node must stop the tree without deadlocking it.

When a node raised, `__worker` treated the stop flag like an exit sentinel:
each live worker discarded ONE queued node and exited. Siblings that were
already running kept finishing after the failure and still enqueued their
children, so once they had enqueued more nodes than there were live workers,
the leftovers were never `task_done()`'d and `queue.join()` waited forever.
"""

import asyncio

import pytest
from conftest import create_node

from grafo import Node, TreeExecutor


def build_tree(
    ran: list[str],
    slow_count: int = 3,
    grandchildren: int = 2,
    fast_count: int = 0,
    bad_delay: float = 0.05,
    slow_delay: float = 0.3,
) -> Node:
    """
    root
    ├── fast{i}        (fast_count leaves, finish almost at once)
    ├── bad            (raises after bad_delay; has one child)
    └── slow{i}        (slow_count nodes, slow_delay each)
        └── slow{i}.child{j}   (grandchildren per slow node)
    """

    def make(name: str, delay: float = 0.0, fail: bool = False) -> Node:
        async def coroutine(node: Node) -> str:
            ran.append(f"{node.uuid}:start")
            if delay:
                await asyncio.sleep(delay)
            if fail:
                raise ValueError(node.uuid)
            ran.append(f"{node.uuid}:end")
            return node.uuid

        return create_node(name, coroutine, timeout=5)

    async def build() -> Node:
        root = make("root")
        for i in range(fast_count):
            await root.connect(make(f"fast{i}", 0.01))
        bad = make("bad", bad_delay, fail=True)
        await root.connect(bad)
        await bad.connect(make("bad.child"))
        for i in range(slow_count):
            slow = make(f"slow{i}", slow_delay)
            await root.connect(slow)
            for j in range(grandchildren):
                await slow.connect(make(f"slow{i}.child{j}"))
        return root

    return build()


def assert_stopped_cleanly(executor: TreeExecutor, ran: list[str], slow_count: int):
    assert len(executor.errors) == 1
    assert isinstance(executor.errors[0], ValueError)
    # no grandchild (nor the failed node's child) ran
    assert not any(".child" in entry for entry in ran)
    # siblings already running when the error happened still finished
    for i in range(slow_count):
        assert f"slow{i}:end" in ran


@pytest.mark.asyncio
async def test_run_does_not_hang_when_a_node_fails():
    ran: list[str] = []
    root = await build_tree(ran)
    executor = TreeExecutor(uuid="stop-on-error-run", roots=[root])

    output = await asyncio.wait_for(executor.run(), timeout=3.0)

    assert_stopped_cleanly(executor, ran, slow_count=3)
    assert {n.uuid for n in output} == {"root", "slow0", "slow1", "slow2"}


@pytest.mark.asyncio
async def test_yielding_does_not_hang_when_a_node_fails():
    ran: list[str] = []
    root = await build_tree(ran)
    executor = TreeExecutor(uuid="stop-on-error-yielding", roots=[root])

    async def collect() -> list[str]:
        return [item.uuid async for item in executor.yielding()]

    yielded = await asyncio.wait_for(collect(), timeout=3.0)

    assert_stopped_cleanly(executor, ran, slow_count=3)
    # every completed node is yielded exactly once
    assert sorted(yielded) == ["root", "slow0", "slow1", "slow2"]


@pytest.mark.asyncio
async def test_run_does_not_hang_when_a_node_fails_after_the_pool_resized():
    """Many siblings grow the pool; the fast ones finish first and shrink it
    again; only then does `bad` fail, while the slow siblings are still
    running and about to enqueue far more grandchildren than live workers."""
    ran: list[str] = []
    root = await build_tree(
        ran,
        slow_count=6,
        grandchildren=3,
        fast_count=8,
        bad_delay=0.1,
        slow_delay=0.3,
    )
    executor = TreeExecutor(uuid="stop-on-error-resized", roots=[root])

    output = await asyncio.wait_for(executor.run(), timeout=3.0)

    assert_stopped_cleanly(executor, ran, slow_count=6)
    for i in range(8):
        assert f"fast{i}:end" in ran
    assert len(output) == 1 + 8 + 6
    # every worker exited through its sentinel; nothing is left in the queue
    assert executor._queue.qsize() == 0
    assert all(worker.done() for worker in executor._workers)
    # popped workers are no longer tracked in _workers; none may be left alive
    await asyncio.sleep(0)
    leftover = [
        task
        for task in asyncio.all_tasks()
        if "__worker" in task.get_coro().__qualname__ and not task.done()
    ]
    assert leftover == []
