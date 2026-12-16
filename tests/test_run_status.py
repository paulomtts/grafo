"""`TreeExecutor.status` tells a caller where a run is: not started, running,
or ended as completed, failed or cancelled."""

import asyncio
import json

import pytest
from conftest import create_node

import grafo
import grafo.state
from grafo import Node, RunStatus, TreeExecutor

MODES = ["run", "yielding"]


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


# --- RunStatus ---------------------------------------------------------------


def test_run_status_members_and_values():
    assert [(member.name, member.value) for member in RunStatus] == [
        ("CREATED", "created"),
        ("RUNNING", "running"),
        ("PAUSING", "pausing"),
        ("PAUSED", "paused"),
        ("COMPLETED", "completed"),
        ("FAILED", "failed"),
        ("CANCELLED", "cancelled"),
    ]
    assert RunStatus.COMPLETED == "completed"
    assert issubclass(RunStatus, str)


def test_run_status_serializes_as_its_value():
    assert json.dumps(RunStatus.COMPLETED) == '"completed"'
    assert RunStatus.COMPLETED.value == "completed"


def test_run_status_exported_from_package():
    assert "RunStatus" in grafo.__all__
    assert grafo.RunStatus is grafo.state.RunStatus


# --- a user stop_tree() ends the run -----------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_user_stop_inside_node_ends_the_run(mode):
    """A node calls stop_tree() while a sibling still runs and the pool has
    grown. The run must end, and every worker must exit through its sentinel."""
    ran: list[str] = []

    async def stopper(node: Node) -> str:
        await asyncio.sleep(0.05)  # slow has started and the pool has grown
        await executor.stop_tree()
        return node.uuid

    root = make("root", ran)
    slow = make("slow", ran, delay=0.2)
    await root.connect(slow)
    await slow.connect(make("slow.child", ran))
    await root.connect(create_node("stopper", stopper, timeout=5))
    executor = TreeExecutor(roots=[root])

    await drive(executor, mode)

    assert executor.errors == []
    assert "slow" in ran
    assert "slow.child" not in ran
    assert executor._queue.qsize() == 0
    await asyncio.sleep(0)
    assert live_workers() == []


@pytest.mark.asyncio
async def test_second_user_stop_does_not_hang():
    ran: list[str] = []

    async def stopper(node: Node) -> str:
        await asyncio.sleep(0.05)
        await executor.stop_tree()
        await executor.stop_tree()
        return node.uuid

    root = make("root", ran)
    await root.connect(make("slow", ran, delay=0.2))
    await root.connect(create_node("stopper", stopper, timeout=5))
    executor = TreeExecutor(roots=[root])

    await drive(executor, "run")

    assert executor._queue.qsize() == 0
    await asyncio.sleep(0)
    assert live_workers() == []


@pytest.mark.asyncio
async def test_user_stop_after_wait_for_timeout_lets_workers_exit():
    ran: list[str] = []
    executor = TreeExecutor(roots=[make("root", ran, delay=0.3)])

    with pytest.raises(asyncio.TimeoutError):
        await asyncio.wait_for(executor.run(), timeout=0.05)
    await executor.stop_tree()

    # the root finishes, then every worker takes its sentinel and exits
    await asyncio.wait_for(
        asyncio.gather(*executor._workers, return_exceptions=True), timeout=2.0
    )
    await asyncio.sleep(0)
    assert live_workers() == []
    assert ran == ["root"]
