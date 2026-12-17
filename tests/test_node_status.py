"""`Node.status` and `Node.runs` tell a caller where each node is in a run
(never queued, queued, running, finished, failed) and how many times it
started. Only `TreeExecutor` changes them."""

import asyncio
import json

import pytest
from conftest import create_node, cycle_coroutine

import grafo
import grafo.state
from grafo import Node, NodeStatus, RunStatus, TreeExecutor
from grafo.errors import SafeExecutionError

MODES = ["run", "yielding"]


async def ok(node: Node) -> str:
    return node.uuid


async def drive(executor: TreeExecutor, mode: str) -> list:
    """Run the tree through `run()` or a full `yielding()` consumption."""
    if mode == "run":
        return await asyncio.wait_for(executor.run(), timeout=3.0)

    async def collect() -> list:
        return [item async for item in executor.yielding()]

    return await asyncio.wait_for(collect(), timeout=3.0)


def state(node: Node) -> tuple[NodeStatus, int]:
    return node.status, node.runs


# --- NodeStatus and the Node attributes (unit) --------------------------------


def test_node_status_members_and_values():
    assert [(member.name, member.value) for member in NodeStatus] == [
        ("PENDING", "pending"),
        ("READY", "ready"),
        ("RUNNING", "running"),
        ("DONE", "done"),
        ("FAILED", "failed"),
    ]
    assert issubclass(NodeStatus, str)
    assert NodeStatus.DONE == "done"
    assert NodeStatus.DONE.value == "done"
    assert json.dumps(NodeStatus.DONE) == '"done"'


def test_node_status_exported_from_package():
    assert "NodeStatus" in grafo.__all__
    assert grafo.NodeStatus is grafo.state.NodeStatus
    assert grafo.__all__ == sorted(grafo.__all__)


def test_new_node_is_pending_with_zero_runs():
    node = Node(coroutine=ok, uuid="fresh")
    assert node.status is NodeStatus.PENDING
    assert node.runs == 0


def test_status_and_runs_writable_while_running():
    node = Node(coroutine=ok, uuid="busy")
    node._is_running = True
    try:
        node.status = NodeStatus.DONE
        node.runs = 3
        assert node.status is NodeStatus.DONE
        assert node.runs == 3
        with pytest.raises(SafeExecutionError):
            node.uuid = "x"
    finally:
        node._is_running = False
    assert node.uuid == "busy"


# --- transitions made by TreeExecutor (integration) ---------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_statuses_after_normal_run(mode):
    root = create_node("root", ok, timeout=5)
    c1 = create_node("c1", ok, timeout=5)
    c2 = create_node("c2", ok, timeout=5)
    await root.connect(c1)
    await root.connect(c2)
    executor = TreeExecutor(roots=[root])

    await drive(executor, mode)

    assert executor.errors == []
    for node in (root, c1, c2):
        assert state(node) == (NodeStatus.DONE, 1)


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_node_sees_itself_running(mode):
    root_seen: list[tuple[NodeStatus, int]] = []
    parent_seen: list[NodeStatus] = []

    async def record_self(node: Node) -> str:
        root_seen.append((node.status, node.runs))
        return node.uuid

    async def record_parent(node: Node, parent: Node) -> str:
        parent_seen.append(parent.status)
        return node.uuid

    root = create_node("root", record_self, timeout=5)
    child = create_node("child", record_parent, timeout=5, kwargs={"parent": root})
    await root.connect(child)
    executor = TreeExecutor(roots=[root])

    await drive(executor, mode)

    assert root_seen == [(NodeStatus.RUNNING, 1)]
    assert parent_seen == [NodeStatus.DONE]


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_yielding_node_statuses(mode):
    seen: list[NodeStatus] = []

    async def gen(node: Node):
        for step in range(2):
            seen.append(node.status)
            await asyncio.sleep(0.01)
            yield f"{node.uuid} {step}"

    root = create_node("gen", gen, timeout=5)
    executor = TreeExecutor(roots=[root])

    await drive(executor, mode)

    assert seen == [NodeStatus.RUNNING, NodeStatus.RUNNING]
    assert state(root) == (NodeStatus.DONE, 1)


async def boom(node: Node) -> str:
    raise ValueError(node.uuid)


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_failing_node(mode):
    root = create_node("root", ok, timeout=5)
    bad = create_node("bad", boom, timeout=5)
    after = create_node("after", ok, timeout=5)
    await root.connect(bad)
    await bad.connect(after)
    executor = TreeExecutor(roots=[root])

    await drive(executor, mode)

    assert len(executor.errors) == 1
    assert state(root) == (NodeStatus.DONE, 1)
    assert state(bad) == (NodeStatus.FAILED, 1)
    assert state(after) == (NodeStatus.PENDING, 0)


@pytest.mark.asyncio
async def test_failing_hook_marks_failed():
    async def bad_hook() -> None:
        raise RuntimeError("hook failed")

    node = create_node("hooked", ok, timeout=5, on_after_run=bad_hook)
    executor = TreeExecutor(roots=[node])

    await drive(executor, "run")

    assert len(executor.errors) == 1
    assert state(node) == (NodeStatus.FAILED, 1)


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_cycle_runs_twice(mode):
    a_seen: list[tuple[NodeStatus, int]] = []

    async def record(node: Node) -> str:
        a_seen.append((node.status, node.runs))
        return node.uuid

    a = create_node("a", record, timeout=5)
    b = create_node("b", cycle_coroutine, timeout=5, kwargs={"child_node": a})
    await a.connect(b)
    executor = TreeExecutor(roots=[a])

    await drive(executor, mode)

    assert executor.errors == []
    assert a_seen == [(NodeStatus.RUNNING, 1), (NodeStatus.RUNNING, 2)]
    assert state(a) == (NodeStatus.DONE, 2)
    assert state(b) == (NodeStatus.DONE, 1)


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_unreached_join_stays_pending(mode):
    async def drop_second_child(node: Node) -> None:
        await node.disconnect(node.children[1])

    root = create_node("root", ok, timeout=5)
    root.on_after_run = (drop_second_child, {"node": root})
    x = create_node("x", ok, timeout=5)
    y = create_node("y", ok, timeout=5)
    join = create_node("join", ok, timeout=5)
    await root.connect(x)
    await root.connect(y)
    await x.connect(join)
    await y.connect(join)
    executor = TreeExecutor(roots=[root])

    await drive(executor, mode)

    assert executor.errors == []
    assert executor.status is RunStatus.COMPLETED
    assert state(root) == (NodeStatus.DONE, 1)
    assert state(x) == (NodeStatus.DONE, 1)
    assert state(y) == (NodeStatus.PENDING, 0)
    assert state(join) == (NodeStatus.PENDING, 0)


@pytest.mark.asyncio
async def test_queued_but_discarded_stays_ready():
    # Every node has timeout=None and `bad` raises before any await, so the
    # worker that finishes `top` takes `bad`, fails it and sets the stop flag
    # with no suspension point. The same worker then discards `waiting`.
    started: list[str] = []

    async def raise_at_once(node: Node) -> str:
        raise ValueError(node.uuid)

    async def never(node: Node) -> str:
        started.append(node.uuid)
        return node.uuid

    top = create_node("top", ok, timeout=None)
    bad = create_node("bad", raise_at_once, timeout=None)
    waiting = create_node("waiting", never, timeout=None)
    await top.connect(bad)
    await top.connect(waiting)
    executor = TreeExecutor(roots=[top])

    await drive(executor, "run")

    assert state(top) == (NodeStatus.DONE, 1)
    assert state(bad) == (NodeStatus.FAILED, 1)
    assert state(waiting) == (NodeStatus.READY, 0)
    assert started == []


@pytest.mark.asyncio
async def test_existing_behaviour_unchanged():
    root = create_node("root", ok, timeout=5)
    c1 = create_node("c1", ok, timeout=5)
    c2 = create_node("c2", ok, timeout=5)
    await root.connect(c1)
    await root.connect(c2)
    executor = TreeExecutor(roots=[root])

    result = await drive(executor, "run")

    assert sorted(node.uuid for node in result) == ["c1", "c2", "root"]
    assert all(isinstance(node, Node) for node in result)
    assert executor.errors == []
    assert executor.status is RunStatus.COMPLETED


# --- Review Focus ---------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_cycle_second_run_fails(mode):
    async def fail_second_time(node: Node) -> str:
        if node.runs == 2:
            raise ValueError(node.uuid)
        return node.uuid

    a = create_node("a", fail_second_time, timeout=5)
    b = create_node("b", cycle_coroutine, timeout=5, kwargs={"child_node": a})
    await a.connect(b)
    executor = TreeExecutor(roots=[a])

    await drive(executor, mode)

    assert len(executor.errors) == 1
    assert state(a) == (NodeStatus.FAILED, 2)
    assert state(b) == (NodeStatus.DONE, 1)


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_failure_lets_running_sibling_finish(mode):
    async def boom_later(node: Node) -> str:
        await asyncio.sleep(0.05)
        raise ValueError(node.uuid)

    async def slow(node: Node) -> str:
        await asyncio.sleep(0.15)
        return node.uuid

    root = create_node("root", ok, timeout=5)
    bad = create_node("bad", boom_later, timeout=5)
    sibling = create_node("sibling", slow, timeout=5)
    grandchild = create_node("grandchild", ok, timeout=5)
    await root.connect(bad)
    await root.connect(sibling)
    await sibling.connect(grandchild)
    executor = TreeExecutor(roots=[root])

    await drive(executor, mode)

    assert state(bad) == (NodeStatus.FAILED, 1)
    assert state(sibling) == (NodeStatus.DONE, 1)
    assert state(grandchild) == (NodeStatus.PENDING, 0)
    for node in (root, bad, sibling, grandchild):
        # A node that never started is PENDING or READY; a node that
        # started is DONE or FAILED once the run has ended.
        if node.runs == 0:
            assert node.status in (NodeStatus.PENDING, NodeStatus.READY)
        else:
            assert node.status in (NodeStatus.DONE, NodeStatus.FAILED)


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_stop_tree_inside_node(mode):
    async def stopper(node: Node) -> str:
        await executor.stop_tree()
        return node.uuid

    root = create_node("root", stopper, timeout=5)
    child = create_node("child", ok, timeout=5)
    await root.connect(child)
    executor = TreeExecutor(roots=[root])

    await drive(executor, mode)

    assert executor.status is RunStatus.CANCELLED
    assert state(root) == (NodeStatus.DONE, 1)
    assert state(child) == (NodeStatus.PENDING, 0)


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_timeout_marks_failed(mode):
    async def too_slow(node: Node) -> str:
        await asyncio.sleep(0.2)
        return node.uuid

    node = create_node("slow", too_slow, timeout=0.05)
    executor = TreeExecutor(roots=[node])

    await drive(executor, mode)

    assert len(executor.errors) == 1
    assert isinstance(executor.errors[0], asyncio.TimeoutError)
    assert state(node) == (NodeStatus.FAILED, 1)


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_executor_status_write_wins_over_user_write(mode):
    async def overwrite(node: Node) -> str:
        node.status = NodeStatus.FAILED
        node.runs = 99
        return node.uuid

    node = create_node("selfish", overwrite, timeout=5)
    executor = TreeExecutor(roots=[node])

    await drive(executor, mode)

    assert executor.errors == []
    assert node.status is NodeStatus.DONE
    assert node.runs == 99
