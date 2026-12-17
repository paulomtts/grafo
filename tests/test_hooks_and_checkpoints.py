"""Hooks and checkpoints: a repeated connect(), hooks that run again after a
restore, and the `checkpoint_failed` event."""

import json

import pytest

from grafo import (
    HookRegistry,
    Node,
    RunState,
    RunStatus,
    TaskRegistry,
    TreeExecutor,
)
from grafo.errors import ForwardingOverrideError


@pytest.fixture(autouse=True)
def clean_registries():
    TaskRegistry.clear()
    HookRegistry.clear()
    yield
    TaskRegistry.clear()
    HookRegistry.clear()


def roundtrip(state: RunState) -> RunState:
    return RunState.from_dict(json.loads(json.dumps(state.to_dict(), allow_nan=False)))


async def _source() -> str:
    return "src"


async def _sink(data: str = "", other: str = "") -> str:
    return f"{data}|{other}"


async def _shout(forward_data: str) -> str:
    return forward_data.upper()


# --- connect() of an existing child ---


@pytest.mark.asyncio
async def test_connect_twice_keeps_one_child_and_one_parent_event():
    calls: list[str] = []

    async def on_connect() -> None:
        calls.append("connect")

    parent = Node(_source, uuid="parent", timeout=5, on_connect=(on_connect, None))
    child = Node(_sink, uuid="child", timeout=5)

    await parent.connect(child)
    await parent.connect(child)

    assert parent.children == [child]
    assert child._parent_events == [parent._event]
    assert calls == ["connect"]


@pytest.mark.asyncio
async def test_connect_again_without_forward_keeps_the_forward_settings():
    parent = Node(_source, uuid="parent", timeout=5)
    child = Node(_sink, uuid="child", timeout=5)
    await parent.connect(child, forward="data", on_before_forward=_shout)

    await parent.connect(child)

    assert parent._forward_map == {"child": ("data", (_shout, None))}


@pytest.mark.asyncio
async def test_connect_again_with_forward_updates_the_forward_settings():
    parent = Node(_source, uuid="parent", timeout=5)
    child = Node(_sink, uuid="child", timeout=5)
    await parent.connect(child, forward="data")

    await parent.connect(child, forward="other", on_before_forward=_shout)

    assert parent.children == [child]
    assert parent._forward_map == {"child": ("other", (_shout, None))}


@pytest.mark.asyncio
async def test_connect_again_with_the_same_forward_after_the_forward_happened():
    """The parent ran and forwarded `data` into the child; the same connect()
    again (a hook that runs twice) is not an override."""
    parent = Node(_source, uuid="parent", timeout=5)
    child = Node(_sink, uuid="child", timeout=5)
    await parent.connect(child, forward="data")
    await parent.run()
    assert child.kwargs == {"data": "src"}

    await parent.connect(child, forward="data")

    assert parent.children == [child]
    assert parent._forward_map == {"child": ("data", None)}


@pytest.mark.asyncio
async def test_connect_again_with_auto_after_the_forward_happened():
    parent = Node(_source, uuid="parent", timeout=5)
    child = Node(_sink, uuid="child", timeout=5, kwargs={"other": "x"})
    await parent.connect(child, forward=Node.AUTO)
    await parent.run()

    await parent.connect(child, forward=Node.AUTO)

    assert parent.children == [child]
    assert parent._forward_map == {"child": ("data", None)}


@pytest.mark.asyncio
async def test_connect_again_with_another_forward_name_still_checks_override():
    parent = Node(_source, uuid="parent", timeout=5)
    child = Node(_sink, uuid="child", timeout=5, kwargs={"other": "mine"})
    await parent.connect(child, forward="data")

    with pytest.raises(ForwardingOverrideError):
        await parent.connect(child, forward="other")

    assert parent._forward_map == {"child": ("data", None)}


@pytest.mark.asyncio
async def test_a_tree_whose_hook_connects_the_same_child_again_runs_it_once():
    parent = Node(_source, uuid="parent", timeout=5)
    child = Node(_sink, uuid="child", timeout=5)

    async def attach(parent_node: Node, child_node: Node) -> None:
        await parent_node.connect(child_node, forward="data")

    parent.on_before_run = (attach, {"parent_node": parent, "child_node": child})
    parent.on_after_run = (attach, {"parent_node": parent, "child_node": child})

    await TreeExecutor(roots=[parent]).run()

    assert parent.children == [child]
    assert child.runs == 1
    assert child.output == "src|"


# --- checkpoint_failed ---


async def _register_basics() -> None:
    TaskRegistry.register("source", _source)
    TaskRegistry.register("sink", _sink)


@pytest.mark.asyncio
async def test_a_failing_host_hook_appends_checkpoint_failed():
    await _register_basics()

    async def save(state: RunState) -> None:
        raise OSError("disk full")

    root = Node(_source, uuid="root", timeout=5)
    executor = TreeExecutor(roots=[root], on_checkpoint=save)

    await executor.run()

    assert executor.status is RunStatus.FAILED
    assert [(e.type, e.node, e.data) for e in executor.events] == [
        ("run_started", None, None),
        ("node_started", "root", None),
        ("node_finished", "root", {"runtime": root.metadata.runtime}),
        ("checkpoint_failed", None, {"type": "OSError", "message": "disk full"}),
        ("failed", None, None),
        ("checkpoint_failed", None, {"type": "OSError", "message": "disk full"}),
    ]
    assert [repr(e) for e in executor.errors] == ["OSError('disk full')"] * 2


@pytest.mark.asyncio
async def test_a_hook_that_adds_an_unregistered_node_fails_at_the_next_checkpoint():
    """validate() cannot see a node that a hook creates at run time; the next
    checkpoint cannot save it, so the run fails there, with checkpoint_failed."""
    await _register_basics()

    async def unregistered() -> str:
        return "never"

    async def grow(parent_node: Node) -> None:
        await parent_node.connect(Node(unregistered, uuid="extra", timeout=5))

    HookRegistry.register("grow", grow)
    saves: list[RunState] = []

    async def save(state: RunState) -> None:
        saves.append(roundtrip(state))

    root = Node(_source, uuid="root", timeout=5)
    root.on_after_run = (grow, {"parent_node": root})
    executor = TreeExecutor(roots=[root], on_checkpoint=save)
    executor.validate()  # nothing to report before the run

    await executor.run()

    assert executor.status is RunStatus.FAILED
    assert saves == []
    failed = [e for e in executor.events if e.type == "checkpoint_failed"]
    assert len(failed) == 2  # after root finished, and at the run end
    assert failed[0].data is not None
    assert failed[0].data["type"] == "UnserializableNodeError"
    assert failed[0].data["message"] == (
        "Cannot save node 'extra', coroutine: test_a_hook_that_adds_an_unregistered_"
        "node_fails_at_the_next_checkpoint.<locals>.unregistered is not registered "
        "in the task registry; register it with @grafo.task."
    )
    assert [type(e).__name__ for e in executor.errors] == [
        "UnserializableNodeError"
    ] * 2
    assert root.children[0].runs == 0  # the tree stopped before it started


@pytest.mark.asyncio
async def test_a_failing_final_checkpoint_logs_checkpoint_failed_before_failed():
    await _register_basics()
    calls: list[str] = []

    async def save(state: RunState) -> None:
        calls.append(state.status.value)
        if state.status is RunStatus.COMPLETED:
            raise OSError("no room for the last save")

    executor = TreeExecutor(
        roots=[Node(_source, uuid="root", timeout=5)], on_checkpoint=save
    )

    await executor.run()

    assert calls == ["running", "completed"]
    assert executor.status is RunStatus.FAILED
    assert [e.type for e in executor.events][-3:] == [
        "completed",
        "checkpoint_failed",
        "failed",
    ]
    assert executor.events[-2].data == {
        "type": "OSError",
        "message": "no room for the last save",
    }


@pytest.mark.asyncio
async def test_checkpoint_failed_survives_a_save_and_restore():
    await _register_basics()
    fail = {"on": True}
    saves: list[RunState] = []

    async def save(state: RunState) -> None:
        if fail["on"]:
            fail["on"] = False
            raise OSError("once")
        saves.append(roundtrip(state))

    executor = TreeExecutor(
        roots=[Node(_source, uuid="root", timeout=5)], on_checkpoint=save
    )
    await executor.run()

    restored = TreeExecutor.restore(saves[-1])

    assert [e.type for e in restored.events] == [
        "run_started",
        "node_started",
        "node_finished",
        "checkpoint_failed",
        "failed",
    ]
    assert saves[-1].summary()["status"] == "failed"
    assert restored.status is RunStatus.FAILED
