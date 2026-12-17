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
    na, _ = await _guarded(make_value)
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
    value = lambda: y.aggregated_output and y.aggregated_output[0]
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
            except Exception:  # noqa: BLE001 - the tracking error
                return "default"

        return value

    na, _ = await _guarded(guarded)

    state = TreeExecutor(roots=[na]).snapshot()

    assert state.nodes["b"].kwargs == {"value": {"$lambda": {"reads": ["a"]}}}


# --- R2: cycles ---


async def _loop(x: Any) -> tuple[Node, Node, list[RunState]]:
    na = Node(loop_task, uuid="a", timeout=5)
    nb = Node(loop_b, uuid="b", timeout=5)
    na.kwargs = {"x": x(nb), "me": na, "nxt": nb}
    await na.connect(nb)
    await nb.connect(na)
    return na, nb, []


@pytest.mark.asyncio
async def test_a_cycle_with_a_computed_lambda_is_refused_at_the_checkpoint_after_a():
    na, _, saves = await _loop(lambda b: lambda: (b.output or "") + "!")

    async def save(state: RunState) -> None:
        saves.append(roundtrip(state))

    executor = TreeExecutor(roots=[na], on_checkpoint=save)
    await executor.run()
    assert SEEN == ["!", "B!"]
    first = saves[0]
    assert first.nodes["a"].status is NodeStatus.DONE
    assert first.nodes["a"].kwargs["x"] == {"$lambda": {"reads": ["b"]}}

    with pytest.raises(PendingLambdaError) as info:
        restore(first)
    assert (info.value.node, info.value.slot, info.value.reads) == (
        "a",
        "kwargs",
        ["b"],
    )
    assert "cycle" in str(info.value)


@pytest.mark.asyncio
async def test_a_cycle_node_with_a_value_from_a_done_read_is_still_a_marker():
    """`a` is on a cycle, so it runs again; a value computed now would be
    frozen. Only the exact form is restored in a cycle."""
    root = Node(a_task, uuid="root", timeout=5)
    na, _, _ = await _loop(lambda b: lambda: root.output["x"])
    await root.connect(na)
    executor = TreeExecutor(roots=[root])
    await executor.run()

    state = executor.snapshot()

    assert state.nodes["a"].kwargs["x"] == {"$lambda": {"reads": ["root"]}}


@pytest.mark.asyncio
async def test_a_cycle_with_the_exact_form_resumes_like_the_live_run():
    na, _, saves = await _loop(lambda b: lambda: b.output)

    async def save(state: RunState) -> None:
        saves.append(roundtrip(state))

    await TreeExecutor(roots=[na], on_checkpoint=save).run()
    assert SEEN == [None, "B"]
    first = saves[0]
    assert first.nodes["a"].kwargs["x"] == {"$output_of": "b"}

    SEEN.clear()
    restored = restore(first)
    await restored.resume()

    assert restored.status is RunStatus.COMPLETED
    assert SEEN == ["B"]


@pytest.mark.asyncio
async def test_resume_refuses_a_ready_node_with_a_placeholder_before_it_starts():
    g = Node(gated, uuid="g", timeout=5)
    executor = TreeExecutor(roots=[g])
    await executor.run()
    assert executor.status is RunStatus.PAUSED
    restored = restore(executor.snapshot())
    restored.roots[0].kwargs["value"] = PendingLambda(("z",))
    events = restored.events

    with pytest.raises(PendingLambdaError, match="Cannot run node 'g', kwargs"):
        await restored.resume()
    assert restored.status is RunStatus.PAUSED
    assert restored.events == events


@pytest.mark.asyncio
async def test_a_placeholder_node_that_a_hook_queues_later_fails_clearly():
    """b is done with a marker (it read x before x finished), which restore()
    allows. x's hook then connects b after x, so b would run again: the run
    fails on b with PendingLambdaError instead of passing the placeholder."""
    r = Node(a_task, uuid="r", timeout=5)
    x = Node(gated, uuid="x", timeout=5)
    b = Node(b_task, uuid="b", timeout=5, kwargs={"value": lambda: (x.output, 1)})
    x.on_after_run = (attach, {"me": x, "other": b})
    await r.connect(b)
    await b.connect(x)
    executor = TreeExecutor(roots=[r])
    await executor.run()
    assert executor.status is RunStatus.PAUSED
    state = executor.snapshot()
    assert state.nodes["b"].kwargs == {"value": {"$lambda": {"reads": ["x"]}}}

    restored = restore(state)
    GATE["open"] = True
    await restored.resume()

    assert restored.status is RunStatus.FAILED
    failed = [e for e in restored.events if e.type == "node_failed"]
    assert [(e.node, e.data["type"]) for e in failed if e.data] == [
        ("b", "PendingLambdaError")
    ]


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


# --- R4: runs that cannot go on restore for inspection ---


@pytest.mark.asyncio
async def test_a_cancelled_run_with_a_marker_restores_for_inspection():
    na, _ = await _guarded(lambda a: lambda: a.output["x"])
    executor = TreeExecutor(roots=[na])
    await executor.stop_tree()
    state = executor.snapshot()

    restored = restore(state)

    assert restored.status is RunStatus.CANCELLED
    assert isinstance(child(restored, "b").kwargs["value"], PendingLambda)
    assert restored.snapshot().nodes["b"].kwargs == state.nodes["b"].kwargs
    assert restored.snapshot().summary() == state.summary()


@pytest.mark.asyncio
async def test_a_completed_run_with_a_marker_on_a_node_that_never_ran():
    ext = Node(a_task, uuid="ext", timeout=5)
    spare = Node(b_task, uuid="spare", timeout=5, kwargs={"value": lambda: ext.output})
    root = Node(a_task, uuid="root", timeout=5, on_after_run=(record, {"value": spare}))
    executor = TreeExecutor(roots=[root])
    await executor.run()
    state = executor.snapshot()
    assert state.status is RunStatus.COMPLETED
    assert state.nodes["spare"].kwargs == {"value": {"$lambda": {"reads": ["ext"]}}}

    restored = restore(state)

    assert restored.status is RunStatus.COMPLETED
    assert restored.snapshot().nodes["spare"].kwargs == state.nodes["spare"].kwargs


@pytest.mark.asyncio
async def test_run_on_a_restored_run_with_placeholders_is_refused_before_it_starts():
    na, _ = await _guarded(lambda a: lambda: a.output["x"])
    executor = TreeExecutor(roots=[na])
    await executor.stop_tree()
    restored = restore(executor.snapshot())
    assert restored.status is RunStatus.CANCELLED

    with pytest.raises(PendingLambdaError, match="Cannot run node 'b', kwargs"):
        await restored.run()
    assert restored.events == executor.events


# --- R6: on_connect / on_disconnect of any node ---


@pytest.mark.asyncio
async def test_a_marker_in_on_connect_kwargs_of_a_done_node_is_refused():
    a = Node(a_task, uuid="a", timeout=5)
    g = Node(gated, uuid="g", timeout=5)
    a.on_connect = (record, {"value": lambda: (g.output, 0)})
    await a.connect(g)
    executor = TreeExecutor(roots=[a])
    await executor.run()
    assert executor.status is RunStatus.PAUSED
    state = executor.snapshot()
    assert state.nodes["a"].status is NodeStatus.DONE
    hook = state.nodes["a"].on_connect
    assert hook is not None and hook.kwargs == {"value": {"$lambda": {"reads": ["g"]}}}

    with pytest.raises(PendingLambdaError) as info:
        restore(state)

    assert (info.value.node, info.value.slot) == ("a", "on_connect.kwargs")


@pytest.mark.asyncio
async def test_a_marker_in_on_disconnect_kwargs_of_a_done_node_is_refused():
    a = Node(a_task, uuid="a", timeout=5)
    g = Node(gated, uuid="g", timeout=5)
    a.on_disconnect = (record, {"value": lambda: [g.output]})
    await a.connect(g)
    executor = TreeExecutor(roots=[a])
    await executor.run()
    state = executor.snapshot()

    with pytest.raises(PendingLambdaError) as info:
        restore(state)

    assert (info.value.node, info.value.slot) == ("a", "on_disconnect.kwargs")


@pytest.mark.asyncio
async def test_a_marker_in_on_after_run_kwargs_of_a_done_node_is_still_allowed():
    """on_after_run of a done node never runs again (no cycle)."""
    a = Node(a_task, uuid="a", timeout=5)
    g = Node(gated, uuid="g", timeout=5)
    a.on_after_run = (record, {"value": lambda: [g.output]})
    await a.connect(g)
    executor = TreeExecutor(roots=[a])
    await executor.run()

    restored = restore(executor.snapshot())

    hook = restored.roots[0].on_after_run
    assert hook is not None and isinstance(hook[1]["value"], PendingLambda)
