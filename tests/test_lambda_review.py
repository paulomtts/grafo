"""Review findings on the 0.4.1 lambda rules (R1-R6).

R1: a guard lambda that returns an unfinished node's None is not the exact
    `lambda: a.output` form.
R2: in a cycle, only the exact form (or forwarding) can be restored.
R3: `$output_of` never pulls a node outside the tree into the save.
R4: a run that cannot go on restores for inspection, markers and all.
R6: a marker in on_connect / on_disconnect kwargs of any node is refused.
"""

import json
from typing import Any

import pytest

from grafo import (
    HookRegistry,
    Node,
    NodeStatus,
    Pause,
    PendingLambdaError,
    RunState,
    RunStatus,
    TaskRegistry,
    TreeExecutor,
)
from grafo._internal.encoding import PendingLambda

SEEN: list[Any] = []
GATE: dict[str, bool] = {}


@pytest.fixture(autouse=True)
def clean_state():
    SEEN.clear()
    GATE.clear()
    register()
    yield
    TaskRegistry.clear()
    HookRegistry.clear()


async def a_task() -> dict[str, int]:
    return {"x": 5}


async def b_task(value: Any) -> Any:
    return value


async def gen_task():
    yield "first"
    yield "second"


async def gated(value: Any = None) -> str:
    if not GATE.get("open"):
        raise Pause()
    return "gated"


async def loop_task(x: Any, me: Node, nxt: Node) -> str:
    SEEN.append(x)
    if me.runs >= 2:
        await me.disconnect(nxt)
    return "a"


async def loop_b() -> str:
    return "B"


async def record(value: Any = None) -> None:
    SEEN.append(value)


async def attach(me: Node, other: Node) -> None:
    await me.connect(other)


def register() -> None:
    TaskRegistry.clear()
    HookRegistry.clear()
    for name, fn in (
        ("a", a_task),
        ("b", b_task),
        ("g", gen_task),
        ("gated", gated),
        ("loop_a", loop_task),
        ("loop_b", loop_b),
    ):
        TaskRegistry.register(name, fn)
    HookRegistry.register("record", record)
    HookRegistry.register("attach", attach)


def roundtrip(state: RunState) -> RunState:
    return RunState.from_dict(json.loads(json.dumps(state.to_dict(), allow_nan=False)))


def restore(state: RunState) -> TreeExecutor:
    register()
    return TreeExecutor.restore(roundtrip(state))


def child(executor: TreeExecutor, uuid: str) -> Node:
    queue = list(executor.roots)
    seen: set[str] = set()
    while queue:
        node = queue.pop(0)
        if node.uuid == uuid:
            return node
        if node.uuid not in seen:
            seen.add(node.uuid)
            queue.extend(node.children)
    raise KeyError(uuid)


# --- R1: guard lambdas ---


async def _guarded(make_value: Any) -> tuple[Node, Node]:
    na = Node(a_task, uuid="a", timeout=5)
    nb = Node(b_task, uuid="b", timeout=5, kwargs={"value": make_value(na)})
    await na.connect(nb)
    return na, nb


GUARDS = [
    lambda a: lambda: a.output and a.output["x"],
    lambda a: lambda: None if a.output is None else a.output["x"],
    lambda a: lambda: a.output["x"] if a.output else None,
    lambda a: lambda: a.output if a.output else None,
]


@pytest.mark.asyncio
@pytest.mark.parametrize("make_value", GUARDS, ids=["and", "is-none", "if", "if-self"])
async def test_a_guard_on_an_unfinished_output_is_saved_as_a_marker(make_value):
    na, nb = await _guarded(make_value)
    executor = TreeExecutor(roots=[na])

    before = executor.snapshot()

    assert before.nodes["b"].kwargs == {"value": {"$lambda": {"reads": ["a"]}}}
    with pytest.raises(PendingLambdaError):
        restore(before)
    assert na.output is None  # the real value again outside the save
    await executor.run()
    assert executor.status is RunStatus.COMPLETED


@pytest.mark.asyncio
async def test_a_guard_on_an_unfinished_yielding_output_is_saved_as_a_marker():
    y = Node(gen_task, uuid="g", timeout=5)
    value = lambda: y.aggregated_output and y.aggregated_output[0]  # noqa: E731
    b = Node(b_task, uuid="b", timeout=5, kwargs={"value": value})
    await y.connect(b)

    state = TreeExecutor(roots=[y]).snapshot()

    assert state.nodes["b"].kwargs == {"value": {"$lambda": {"reads": ["g"]}}}


@pytest.mark.asyncio
async def test_the_exact_form_after_an_is_check_is_still_a_reference():
    """`is` cannot be tracked: returning the output itself is the exact form."""
    na, _ = await _guarded(lambda a: lambda: None if a.output is None else a.output)

    state = TreeExecutor(roots=[na]).snapshot()

    assert state.nodes["b"].kwargs == {"value": {"$output_of": "a"}}


@pytest.mark.asyncio
async def test_a_guard_after_the_node_finished_saves_the_value():
    na, nb = await _guarded(GUARDS[0])
    saves: list[RunState] = []

    async def save(state: RunState) -> None:
        saves.append(roundtrip(state))

    await TreeExecutor(roots=[na], on_checkpoint=save).run()
    assert nb.output == 5
    assert saves[0].nodes["b"].kwargs == {"value": 5}

    restored = restore(saves[0])
    await restored.resume()
    assert child(restored, "b").output == 5


@pytest.mark.asyncio
async def test_a_lambda_that_catches_the_tracking_error_is_still_a_marker():
    def guarded(a: Node) -> Any:
        def value() -> Any:
            try:
                return a.output["x"]
            except Exception:
                return "default"

        return value

    na, _ = await _guarded(guarded)

    state = TreeExecutor(roots=[na]).snapshot()

    assert state.nodes["b"].kwargs == {"value": {"$lambda": {"reads": ["a"]}}}


# --- R3: nodes outside the tree ---


@pytest.mark.asyncio
async def test_a_done_node_outside_the_tree_is_saved_by_value_not_pulled_in():
    async def ext_task() -> dict[str, int]:  # deliberately unregistered
        return {"cfg": 1}

    ext = Node(ext_task, uuid="ext", timeout=5)
    await TreeExecutor(roots=[ext]).run()
    nb = Node(b_task, uuid="b", timeout=5, kwargs={"value": lambda: ext.output})
    executor = TreeExecutor(roots=[nb])

    state = executor.snapshot()

    assert state.nodes["b"].kwargs == {"value": {"cfg": 1}}
    assert list(state.nodes) == ["b"]
    executor.validate()


@pytest.mark.asyncio
async def test_an_unfinished_node_outside_the_tree_is_a_marker():
    ext = Node(a_task, uuid="ext", timeout=5)
    nb = Node(b_task, uuid="b", timeout=5, kwargs={"value": lambda: ext.output})
    executor = TreeExecutor(roots=[nb])

    state = executor.snapshot()

    assert state.nodes["b"].kwargs == {"value": {"$lambda": {"reads": ["ext"]}}}
    assert list(state.nodes) == ["b"]
    with pytest.raises(PendingLambdaError, match="read node\\(s\\) 'ext'"):
        restore(state)
