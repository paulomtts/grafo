"""Hooks and checkpoints: a repeated connect(), hooks that run again after a
restore, and the `checkpoint_failed` event."""

import json

import pytest

from grafo import (
    HookRegistry,
    Node,
    RunState,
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
