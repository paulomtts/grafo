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


# --- TreeExecutor.status -----------------------------------------------------


def test_status_is_created_after_init():
    executor = TreeExecutor(roots=[make("solo", [])])
    assert executor.status is RunStatus.CREATED


def test_status_is_read_only():
    executor = TreeExecutor(roots=[make("solo", [])])
    with pytest.raises(AttributeError):
        executor.status = RunStatus.COMPLETED


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_status_is_running_inside_node(mode):
    seen: list[RunStatus] = []

    async def probe(node: Node) -> str:
        seen.append(executor.status)
        return node.uuid

    executor = TreeExecutor(roots=[create_node("root", probe, timeout=5)])

    if mode == "run":
        await asyncio.wait_for(executor.run(), timeout=3.0)
    else:
        consumer_seen: list[RunStatus] = []

        async def collect() -> None:
            async for _ in executor.yielding():
                consumer_seen.append(executor.status)

        await asyncio.wait_for(collect(), timeout=3.0)
        assert consumer_seen[0] is RunStatus.RUNNING

    assert seen == [RunStatus.RUNNING]
    assert executor.status is RunStatus.COMPLETED


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_status_completed(mode):
    ran: list[str] = []
    root = make("root", ran)
    await root.connect(make("c1", ran))
    await root.connect(make("c2", ran))
    executor = TreeExecutor(roots=[root])

    await drive(executor, mode)

    assert sorted(ran) == ["c1", "c2", "root"]
    assert executor.errors == []
    assert executor.status is RunStatus.COMPLETED
    assert json.dumps(executor.status) == '"completed"'
    assert executor.status.value == "completed"


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_status_completed_when_hook_disconnects_join(mode):
    """root -> a -> join and root -> b -> join. root's on_after_run hook
    disconnects b, so b never runs and join never gets all its parent events."""
    ran: list[str] = []

    async def drop_b() -> None:
        await root.disconnect(b)

    root = make("root", ran, on_after_run=drop_b)
    a = make("a", ran)
    b = make("b", ran)
    join = make("join", ran)
    await root.connect(a)
    await root.connect(b)
    await a.connect(join)
    await b.connect(join)
    executor = TreeExecutor(roots=[root])

    await drive(executor, mode)

    assert "b" not in ran
    assert "join" not in ran
    assert ran == ["root", "a"]
    assert executor.errors == []
    assert executor.status is RunStatus.COMPLETED


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_status_failed(mode):
    ran: list[str] = []
    root = make("root", ran)
    await root.connect(make("good", ran))
    await root.connect(make("bad", ran, fail=True))
    executor = TreeExecutor(roots=[root])

    await drive(executor, mode)

    assert len(executor.errors) == 1
    assert isinstance(executor.errors[0], ValueError)
    assert executor.status is RunStatus.FAILED


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_status_failed_when_only_root_fails(mode):
    ran: list[str] = []
    executor = TreeExecutor(roots=[make("root", ran, fail=True)])

    output = await drive(executor, mode)

    assert output == []
    assert len(executor.errors) == 1
    assert executor.status is RunStatus.FAILED


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_status_cancelled_by_user(mode):
    """A node calls stop_tree() while a sibling is still running. The status
    flips to CANCELLED at once and stays so when the run ends."""
    ran: list[str] = []
    seen: list[RunStatus] = []

    async def stopper(node: Node) -> str:
        ran.append(node.uuid)
        await asyncio.sleep(0.05)  # slow has started and the pool has grown
        await executor.stop_tree()
        seen.append(executor.status)
        return node.uuid

    root = make("root", ran)
    slow = make("slow", ran, delay=0.2)
    await root.connect(slow)
    await slow.connect(make("slow.child", ran))
    await root.connect(create_node("stopper", stopper, timeout=5))
    executor = TreeExecutor(roots=[root])

    await drive(executor, mode)

    assert seen == [RunStatus.CANCELLED]
    assert executor.status is RunStatus.CANCELLED
    assert executor.errors == []
    assert "slow" in ran
    assert "slow.child" not in ran


@pytest.mark.asyncio
async def test_second_user_stop_keeps_cancelled():
    ran: list[str] = []
    seen: list[RunStatus] = []

    async def stopper(node: Node) -> str:
        await asyncio.sleep(0.05)
        await executor.stop_tree()
        await executor.stop_tree()
        seen.append(executor.status)
        return node.uuid

    root = make("root", ran)
    await root.connect(make("slow", ran, delay=0.2))
    await root.connect(create_node("stopper", stopper, timeout=5))
    executor = TreeExecutor(roots=[root])

    await drive(executor, "run")
    await executor.stop_tree()

    assert seen == [RunStatus.CANCELLED]
    assert executor.status is RunStatus.CANCELLED


@pytest.mark.asyncio
async def test_status_cancelled_after_wait_for_timeout():
    ran: list[str] = []
    executor = TreeExecutor(roots=[make("root", ran, delay=0.3)])

    with pytest.raises(asyncio.TimeoutError):
        await asyncio.wait_for(executor.run(), timeout=0.05)
    # cancelling the task that awaits run() cancels the run
    assert executor.status is RunStatus.CANCELLED
    assert executor.events[-1].type == "cancelled"

    await executor.stop_tree()
    assert executor.status is RunStatus.CANCELLED

    await asyncio.wait_for(
        asyncio.gather(*executor._workers, return_exceptions=True), timeout=2.0
    )
    assert executor.status is RunStatus.CANCELLED


@pytest.mark.asyncio
async def test_failed_beats_cancelled():
    """late_bad is already running when the user stops the tree, so it still
    finishes and raises. The error wins over the cancel."""
    ran: list[str] = []

    async def stopper(node: Node) -> str:
        await asyncio.sleep(0.05)  # late_bad must be running before the stop
        await executor.stop_tree()
        return node.uuid

    root = make("root", ran)
    await root.connect(create_node("stopper", stopper, timeout=5))
    await root.connect(make("late_bad", ran, delay=0.15, fail=True))
    executor = TreeExecutor(roots=[root])

    await drive(executor, "run")

    assert "late_bad" in ran
    assert len(executor.errors) == 1
    assert executor.status is RunStatus.FAILED


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_stop_before_run_stays_cancelled(mode):
    ran: list[str] = []
    root = make("root", ran)
    await root.connect(make("child", ran))
    executor = TreeExecutor(roots=[root])

    await executor.stop_tree()
    assert executor.status is RunStatus.CANCELLED

    output = await drive(executor, mode)

    assert output == []
    assert ran == []
    assert executor.status is RunStatus.CANCELLED


@pytest.mark.asyncio
async def test_stop_after_completion_keeps_completed():
    ran: list[str] = []
    executor = TreeExecutor(roots=[make("root", ran)])

    await drive(executor, "run")
    assert executor.status is RunStatus.COMPLETED

    await executor.stop_tree()
    assert executor.status is RunStatus.COMPLETED


@pytest.mark.asyncio
async def test_yielding_status_never_returns_to_running():
    """Every status a yielding() consumer reads is RUNNING or terminal, and
    once it is terminal it never goes back to RUNNING."""
    ran: list[str] = []
    root = make("root", ran)
    for i in range(3):
        await root.connect(make(f"c{i}", ran, delay=0.01 * i))
    await root.connect(make("bad", ran, delay=0.02, fail=True))
    executor = TreeExecutor(roots=[root])
    seen: list[RunStatus] = []

    async def collect() -> None:
        async for _ in executor.yielding():
            seen.append(executor.status)

    await asyncio.wait_for(collect(), timeout=3.0)
    seen.append(executor.status)

    terminal = {RunStatus.COMPLETED, RunStatus.FAILED, RunStatus.CANCELLED}
    assert set(seen) <= terminal | {RunStatus.RUNNING}
    first_terminal = next(i for i, s in enumerate(seen) if s in terminal)
    assert all(s in terminal for s in seen[first_terminal:])
    assert seen[-1] is RunStatus.FAILED


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_no_roots_keeps_created(mode):
    executor = TreeExecutor(roots=[])

    with pytest.raises(ValueError):
        await drive(executor, mode)

    assert executor.status is RunStatus.CREATED
