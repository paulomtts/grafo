"""Hooks and checkpoints: a repeated connect(), hooks that run again after a
restore, and the `checkpoint_failed` event."""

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
from grafo.errors import ForwardingOverrideError


@pytest.fixture(autouse=True)
def clean_registries():
    TaskRegistry.clear()
    HookRegistry.clear()
    INSIDE.clear()
    yield
    TaskRegistry.clear()
    HookRegistry.clear()
    INSIDE.clear()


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


# --- the guide's redirect pattern through checkpoints and restores ---

INSIDE: dict[str, Any] = {}


async def process_success(data: str) -> str:
    return f"Success: {data}"


async def process_failure(data: str) -> str:
    return f"Failure: {data}"


async def router_coroutine(data: str) -> str:
    if "router" in INSIDE:
        INSIDE.pop("router")()
    return data.strip()


async def redirect_callback(router_node: Node, success_node: Node, failure_node: Node):
    if len(router_node.output) > 5:
        await router_node.redirect([success_node])
    else:
        await router_node.redirect([failure_node])
    if "redirected" in INSIDE:
        INSIDE.pop("redirected")()


def register_router() -> None:
    """Fill the registries as a new process that imports the module would."""
    TaskRegistry.clear()
    HookRegistry.clear()
    TaskRegistry.register("process_success", process_success)
    TaskRegistry.register("process_failure", process_failure)
    TaskRegistry.register("router_coroutine", router_coroutine)
    HookRegistry.register("redirect_callback", redirect_callback)


async def router_tree(text: str) -> Node:
    success_node = Node(coroutine=process_success, uuid="success", timeout=5)
    failure_node = Node(coroutine=process_failure, uuid="failure", timeout=5)
    router = Node(
        coroutine=router_coroutine, uuid="router", timeout=5, kwargs={"data": text}
    )
    router.on_after_run = (
        redirect_callback,
        {
            "router_node": lambda: router,
            "success_node": success_node,
            "failure_node": failure_node,
        },
    )
    await router.connect(success_node, forward=Node.AUTO)
    await router.connect(failure_node, forward=Node.AUTO)
    return router


def nodes_of(executor: TreeExecutor) -> dict[str, Node]:
    """Every node of a restored run: the tree, and the nodes the router's
    hook kwargs refer to."""
    router = executor.roots[0]
    assert router.on_after_run is not None
    hook_kwargs = router.on_after_run[1] or {}
    found = {"router": router}
    found.update({n.uuid: n for n in hook_kwargs.values() if isinstance(n, Node)})
    return found


CASES = [
    ("  a long input  ", "success", "failure", "Success: a long input"),
    (" tiny ", "failure", "success", "Failure: tiny"),
]


def assert_chosen_ran_once(
    executor: TreeExecutor, chosen: str, other: str, output: str
) -> None:
    assert executor.status is RunStatus.COMPLETED
    nodes = nodes_of(executor)
    assert nodes["router"].children == [nodes[chosen]]
    assert (nodes[chosen].runs, nodes[chosen].output) == (1, output)
    assert nodes[other].runs == 0


async def checkpoints_of(text: str) -> list[RunState]:
    """A full run of the router tree with every checkpoint saved."""
    register_router()
    states: list[RunState] = []

    async def save(state: RunState) -> None:
        states.append(roundtrip(state))

    executor = TreeExecutor(roots=[await router_tree(text)], on_checkpoint=save)
    await executor.run()
    assert executor.status is RunStatus.COMPLETED
    return states


def at(states: list[RunState], kind: str, node: str | None) -> RunState:
    return next(
        s for s in states if (s.events[-1].type, s.events[-1].node) == (kind, node)
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("text,chosen,other,output", CASES)
async def test_redirect_pattern_from_a_save_before_the_router_ran(
    text, chosen, other, output
):
    register_router()
    router = await router_tree(text)
    state = roundtrip(TreeExecutor(roots=[router]).snapshot())

    register_router()
    restored = TreeExecutor.restore(state)
    await restored.run()

    assert_chosen_ran_once(restored, chosen, other, output)
    assert nodes_of(restored)["router"].runs == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("text,chosen,other,output", CASES)
async def test_redirect_pattern_from_a_crash_save_while_the_router_ran(
    text, chosen, other, output
):
    register_router()
    router = await router_tree(text)
    executor = TreeExecutor(roots=[router])
    inside: list[RunState] = []
    INSIDE["router"] = lambda: inside.append(roundtrip(executor.snapshot()))
    await executor.run()

    register_router()
    restored = TreeExecutor.restore(inside[0])
    await restored.resume()

    assert_chosen_ran_once(restored, chosen, other, output)


@pytest.mark.asyncio
@pytest.mark.parametrize("text,chosen,other,output", CASES)
async def test_redirect_pattern_from_the_checkpoint_after_the_router_redirected(
    text, chosen, other, output
):
    state = at(await checkpoints_of(text), "node_finished", "router")
    assert [(e.parent, e.child, e.forward) for e in state.edges] == [
        ("router", chosen, "data")
    ]

    register_router()
    restored = TreeExecutor.restore(state)
    await restored.resume()

    assert_chosen_ran_once(restored, chosen, other, output)
    assert nodes_of(restored)["router"].runs == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("text,chosen,other,output", CASES)
async def test_redirect_pattern_from_the_checkpoint_after_the_branch_ran(
    text, chosen, other, output
):
    state = at(await checkpoints_of(text), "node_finished", chosen)

    register_router()
    restored = TreeExecutor.restore(state)
    before = restored.results
    assert await restored.resume() == before  # nothing ran again

    assert_chosen_ran_once(restored, chosen, other, output)


@pytest.mark.asyncio
@pytest.mark.parametrize("text,chosen,other,output", CASES)
async def test_redirect_hook_runs_twice_after_a_crash_save_inside_it(
    text, chosen, other, output
):
    """Saved inside on_after_run, after the redirect: the router comes back
    ready, runs again, and its hook redirects again. The chosen branch keeps
    its forward and runs once."""
    register_router()
    router = await router_tree(text)
    executor = TreeExecutor(roots=[router])
    inside: list[RunState] = []
    INSIDE["redirected"] = lambda: inside.append(roundtrip(executor.snapshot()))
    await executor.run()
    crash = inside[0]
    assert crash.nodes["router"].status.value == "ready"
    assert [(e.child, e.forward) for e in crash.edges] == [(chosen, "data")]

    register_router()
    restored = TreeExecutor.restore(crash)
    await restored.resume()

    assert_chosen_ran_once(restored, chosen, other, output)
    assert nodes_of(restored)["router"].runs == 2


# --- a hook that connects runs again after a restore ---

ATTACHED: list[str] = []


async def attach(parent_node: Node, child_node: Node) -> None:
    ATTACHED.append(child_node.uuid)
    await parent_node.connect(child_node, forward="data")


async def crash_inside(data: str = "") -> str:
    if "parent" in INSIDE:
        INSIDE.pop("parent")()
    return "src"


@pytest.mark.asyncio
async def test_a_node_saved_while_running_runs_its_connect_hook_again_safely():
    ATTACHED.clear()
    TaskRegistry.register("crash_inside", crash_inside)
    TaskRegistry.register("sink", _sink)
    HookRegistry.register("attach", attach)
    parent = Node(crash_inside, uuid="parent", timeout=5)
    child = Node(_sink, uuid="child", timeout=5)
    parent.on_before_run = (attach, {"parent_node": parent, "child_node": child})
    executor = TreeExecutor(roots=[parent])
    inside: list[RunState] = []
    INSIDE["parent"] = lambda: inside.append(roundtrip(executor.snapshot()))
    await executor.run()
    crash = inside[0]
    assert [(e.parent, e.child, e.forward) for e in crash.edges] == [
        ("parent", "child", "data")
    ]

    restored = TreeExecutor.restore(crash)
    await restored.resume()

    assert ATTACHED == ["child", "child"]  # the hook ran twice
    restored_parent = restored.roots[0]
    assert len(restored_parent.children) == 1
    restored_child = restored_parent.children[0]
    assert len(restored_child._parent_events) == 1
    assert (restored_child.runs, restored_child.output) == (1, "src|")
    assert [(e.parent, e.child) for e in restored.snapshot().edges] == [
        ("parent", "child")
    ]
