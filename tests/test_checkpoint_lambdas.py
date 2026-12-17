"""Lambdas (plain functions) in kwargs, hook kwargs and on_before_forward
kwargs, at save time and at restore.

The rules: a lambda is called while grafo records every node whose `output`
or `aggregated_output` it reads.

- B: it read exactly one node and returned the very object that read gave:
  saved as `{"$output_of": uuid}` and rebuilt as `lambda: node.output`.
- Every node read is done (or none was read): its value is saved.
- A: it read a node that is not done (or raised after reading one): saved as
  `{"$lambda": {"reads": [...]}}`. `restore()` refuses that marker on a node
  that will still run.
"""

import json
from collections.abc import Callable
from typing import Any

import pytest

from grafo import (
    HookRegistry,
    Node,
    NodeStatus,
    RunState,
    RunStatus,
    TaskRegistry,
    TreeExecutor,
    UnserializableValueError,
    ValidationError,
)
from grafo._internal.encoding import PendingLambda, encode
from grafo.errors import PendingLambdaError

INSIDE: dict[str, Callable[[], None]] = {}
SEEN: list[Any] = []
FAIL: dict[str, bool] = {}


@pytest.fixture(autouse=True)
def clean_state():
    INSIDE.clear()
    SEEN.clear()
    FAIL.clear()
    new_process()
    yield
    TaskRegistry.clear()
    HookRegistry.clear()


async def a_task() -> str:
    if "a" in INSIDE:
        INSIDE.pop("a")()
    return "hello!"


async def b_task(value: Any) -> Any:
    if "b" in INSIDE:
        INSIDE.pop("b")()
    if FAIL.get("b"):
        raise RuntimeError("b failed")
    return value


async def c_task() -> str:
    return "see"


async def gen_task():
    yield 1
    yield 2


async def record(value: Any) -> None:
    SEEN.append(value)


async def suffix(forward_data: Any, tail: Any) -> Any:
    return f"{forward_data}{tail}"


def new_process() -> None:
    """Empty the registries and register everything again, as a new
    process that imports the same modules would."""
    TaskRegistry.clear()
    HookRegistry.clear()
    for name, fn in (("a", a_task), ("b", b_task), ("c", c_task), ("g", gen_task)):
        TaskRegistry.register(name, fn)
    HookRegistry.register("record", record)
    HookRegistry.register("suffix", suffix)


def roundtrip(state: RunState) -> RunState:
    return RunState.from_dict(json.loads(json.dumps(state.to_dict(), allow_nan=False)))


def restore(state: RunState, **kwargs: Any) -> TreeExecutor:
    new_process()
    return TreeExecutor.restore(roundtrip(state), **kwargs)


def node_of(executor: TreeExecutor, uuid: str) -> Node:
    seen: dict[str, Node] = {}
    queue = list(executor.roots)
    while queue:
        node = queue.pop(0)
        if node.uuid not in seen:
            seen[node.uuid] = node
            queue.extend(node.children)
    return seen[uuid]


def last(state: RunState) -> tuple[str, str | None]:
    return state.events[-1].type, state.events[-1].node


async def docs_pattern(**b_kwargs: Any) -> tuple[Node, Node]:
    """The guide's forwarding-by-lambda pattern: b reads a's output."""
    na = Node(a_task, uuid="a", timeout=5)
    nb = Node(
        b_task,
        uuid="b",
        timeout=5,
        kwargs=b_kwargs or {"value": lambda: na.output.upper()},
    )
    await na.connect(nb)
    return na, nb


def verdict(executor: TreeExecutor) -> tuple[list[str], list[str]]:
    """The messages snapshot() raises and the ones validate() reports."""
    try:
        executor.snapshot()
        saved: list[str] = []
    except Exception as exc:  # noqa: BLE001 - compared below
        saved = [str(exc)]
    try:
        executor.validate()
        checked: list[str] = []
    except ValidationError as exc:
        checked = [str(p) for p in exc.problems]
    return saved, checked


PENDING_B = (
    "Cannot restore node 'b', kwargs: the lambda at $['value'] read node(s) 'a' "
    "while the value could still change (they had not finished, or a cycle "
    "runs them or this node again), so it cannot be rebuilt from this save. "
    "Forward the value with connect(..., forward=...), use the exact form "
    "lambda: other.output, or restore a save taken after 'a' finished."
)


# --- the guide pattern with on_checkpoint ---


@pytest.mark.asyncio
async def test_docs_pattern_with_on_checkpoint_runs_to_completion():
    na, nb = await docs_pattern()
    saves: list[RunState] = []

    async def save(state: RunState) -> None:
        saves.append(roundtrip(state))

    executor = TreeExecutor(roots=[na], on_checkpoint=save)
    await executor.run()

    assert executor.status is RunStatus.COMPLETED
    assert nb.output == "HELLO!"
    assert [last(s) for s in saves] == [
        ("node_finished", "a"),
        ("node_finished", "b"),
        ("completed", None),
    ]
    assert saves[0].nodes["b"].kwargs == {"value": "HELLO!"}
    assert saves[-1].nodes["b"].kwargs == {"value": "HELLO!"}


@pytest.mark.asyncio
async def test_checkpoint_after_a_finished_restores_and_resumes():
    na, _ = await docs_pattern()
    saves: list[RunState] = []

    async def save(state: RunState) -> None:
        saves.append(roundtrip(state))

    await TreeExecutor(roots=[na], on_checkpoint=save).run()
    after_a = next(s for s in saves if last(s) == ("node_finished", "a"))

    restored = restore(after_a)
    await restored.resume()

    assert restored.status is RunStatus.COMPLETED
    b = node_of(restored, "b")
    assert b.output == "HELLO!"
    assert (node_of(restored, "a").runs, b.runs) == (1, 1)


@pytest.mark.asyncio
async def test_save_before_a_finished_stores_the_marker_and_restore_refuses_it():
    na, _ = await docs_pattern()
    executor = TreeExecutor(roots=[na])

    state = executor.snapshot()

    assert state.nodes["b"].kwargs == {"value": {"$lambda": {"reads": ["a"]}}}
    with pytest.raises(PendingLambdaError) as info:
        restore(state)
    assert str(info.value) == PENDING_B
    assert isinstance(info.value, UnserializableValueError)
    assert (info.value.node, info.value.slot, info.value.path) == (
        "b",
        "kwargs",
        "$['value']",
    )
    assert info.value.reads == ["a"]


@pytest.mark.asyncio
async def test_crash_save_while_a_runs_stores_the_marker_and_restore_refuses_it():
    na, _ = await docs_pattern()
    executor = TreeExecutor(roots=[na])
    inside: list[RunState] = []
    INSIDE["a"] = lambda: inside.append(roundtrip(executor.snapshot()))

    await executor.run()

    assert inside[0].nodes["a"].status is NodeStatus.READY
    assert inside[0].nodes["b"].kwargs == {"value": {"$lambda": {"reads": ["a"]}}}
    with pytest.raises(PendingLambdaError, match="read node\\(s\\) 'a' while"):
        restore(inside[0])


@pytest.mark.asyncio
async def test_a_pending_lambda_does_not_block_validate_or_on_checkpoint():
    na, _ = await docs_pattern()

    assert verdict(TreeExecutor(roots=[na])) == ([], [])


# --- B: the exact output reference ---


@pytest.mark.asyncio
async def test_exact_output_lambda_saves_a_reference_and_resumes_with_the_value():
    na, _ = await docs_pattern(value=lambda: na.output)
    executor = TreeExecutor(roots=[na])
    inside: list[RunState] = []
    INSIDE["a"] = lambda: inside.append(roundtrip(executor.snapshot()))
    await executor.run()

    crash = inside[0]
    assert crash.nodes["b"].kwargs == {"value": {"$output_of": "a"}}

    restored = restore(crash)
    await restored.resume()

    assert restored.status is RunStatus.COMPLETED
    assert node_of(restored, "b").output == "hello!"


@pytest.mark.asyncio
async def test_exact_output_lambda_before_the_run_restores_and_runs():
    na, _ = await docs_pattern(value=lambda: na.output)

    restored = restore(TreeExecutor(roots=[na]).snapshot())
    await restored.run()

    assert node_of(restored, "b").output == "hello!"


@pytest.mark.asyncio
async def test_a_restored_output_reference_is_saved_the_same_way_again():
    na, _ = await docs_pattern(value=lambda: na.output)
    restored = restore(TreeExecutor(roots=[na]).snapshot())

    again = restored.snapshot()
    assert again.nodes["b"].kwargs == {"value": {"$output_of": "a"}}
    await restored.run()
    after = restored.snapshot()

    assert after.nodes["b"].kwargs == {"value": {"$output_of": "a"}}
    assert after.nodes["b"].output == "hello!"


@pytest.mark.asyncio
async def test_exact_output_reference_after_the_node_finished():
    """B applies whatever the status of the node read: the reference stays a
    reference."""
    na, nb = await docs_pattern(value=lambda: na.output)
    executor = TreeExecutor(roots=[na])
    await executor.run()

    assert executor.snapshot().nodes["b"].kwargs == {"value": {"$output_of": "a"}}
    assert nb.output == "hello!"


@pytest.mark.asyncio
async def test_exact_aggregated_output_reference_of_a_yielding_node():
    g = Node(gen_task, uuid="g", timeout=5)
    b = Node(b_task, uuid="b", timeout=5, kwargs={"value": lambda: g.aggregated_output})
    await g.connect(b)

    state = TreeExecutor(roots=[g]).snapshot()
    assert state.nodes["b"].kwargs == {"value": {"$output_of": "g"}}
    restored = restore(state)
    await restored.run()

    assert node_of(restored, "b").output == [1, 2]


@pytest.mark.asyncio
async def test_a_node_outside_the_tree_is_not_pulled_into_the_save():
    c = Node(c_task, uuid="c", timeout=5)  # not in the tree, not done
    b = Node(b_task, uuid="b", timeout=5, kwargs={"value": lambda: c.output})

    state = TreeExecutor(roots=[b]).snapshot()

    assert "c" not in state.nodes
    assert state.nodes["b"].kwargs == {"value": {"$lambda": {"reads": ["c"]}}}


# --- hook kwargs and on_before_forward kwargs ---


@pytest.mark.asyncio
async def test_hook_kwargs_lambda_before_and_after_the_node_it_reads():
    na, nb = await docs_pattern(value="fixed")
    nb.on_after_run = (record, {"value": lambda: na.output.upper()})
    saves: list[RunState] = []

    async def save(state: RunState) -> None:
        saves.append(roundtrip(state))

    executor = TreeExecutor(roots=[na], on_checkpoint=save)
    before = executor.snapshot()
    await executor.run()
    assert SEEN == ["HELLO!"]

    hook = before.nodes["b"].on_after_run
    assert hook is not None
    assert hook.kwargs == {"value": {"$lambda": {"reads": ["a"]}}}
    with pytest.raises(PendingLambdaError) as info:
        restore(before)
    assert info.value.slot == "on_after_run.kwargs"
    assert "Cannot restore node 'b', on_after_run.kwargs: the lambda at " in str(
        info.value
    )

    SEEN.clear()
    restored = restore(saves[0])  # right after a finished
    after_hook = saves[0].nodes["b"].on_after_run
    assert after_hook is not None and after_hook.kwargs == {"value": "HELLO!"}
    await restored.resume()
    assert SEEN == ["HELLO!"]


@pytest.mark.asyncio
async def test_hook_kwargs_exact_reference_resumes_with_the_value():
    na, nb = await docs_pattern(value="fixed")
    nb.on_before_run = (record, {"value": lambda: na.output})

    state = TreeExecutor(roots=[na]).snapshot()
    hook = state.nodes["b"].on_before_run
    assert hook is not None and hook.kwargs == {"value": {"$output_of": "a"}}
    restored = restore(state)
    await restored.run()

    assert SEEN == ["hello!"]


@pytest.mark.asyncio
async def test_on_before_forward_kwargs_lambda_reading_an_unfinished_node():
    a = Node(a_task, uuid="a", timeout=5)
    c = Node(c_task, uuid="c", timeout=5)
    b = Node(b_task, uuid="b", timeout=5)
    await a.connect(
        b, forward="value", on_before_forward=(suffix, {"tail": lambda: c.output * 2})
    )
    await c.connect(b)
    executor = TreeExecutor(roots=[a, c])

    state = executor.snapshot()

    edge = next(e for e in state.edges if e.parent == "a")
    assert edge.on_before_forward is not None
    assert edge.on_before_forward.kwargs == {"tail": {"$lambda": {"reads": ["c"]}}}
    assert verdict(executor) == ([], [])
    with pytest.raises(PendingLambdaError) as info:
        restore(state)
    assert (info.value.node, info.value.slot) == (
        "a",
        "on_before_forward['b'].kwargs",
    )


# --- nodes that run again: running (saved as ready) and failed ---


@pytest.mark.asyncio
async def test_running_node_with_a_lambda_on_a_done_node_comes_back_ready():
    na, _ = await docs_pattern()
    executor = TreeExecutor(roots=[na])
    inside: list[RunState] = []
    INSIDE["b"] = lambda: inside.append(roundtrip(executor.snapshot()))
    await executor.run()

    crash = inside[0]
    assert crash.nodes["b"].status is NodeStatus.READY
    assert crash.nodes["b"].kwargs == {"value": "HELLO!"}
    restored = restore(crash)
    await restored.resume()

    assert node_of(restored, "b").output == "HELLO!"
    assert node_of(restored, "b").runs == 2  # the crashed run and this one


@pytest.mark.asyncio
async def test_running_node_with_a_lambda_on_an_unfinished_node_is_refused():
    a = Node(a_task, uuid="a", timeout=5)
    c = Node(c_task, uuid="c", timeout=5)
    b = Node(b_task, uuid="b", timeout=5, kwargs={"value": lambda: f"{c.output}!"})
    await a.connect(b)
    await b.connect(c)  # c runs after b, so it is pending while b runs
    executor = TreeExecutor(roots=[a])
    inside: list[RunState] = []
    INSIDE["b"] = lambda: inside.append(roundtrip(executor.snapshot()))
    await executor.run()

    crash = inside[0]
    assert crash.nodes["b"].status is NodeStatus.READY
    assert crash.nodes["b"].kwargs == {"value": {"$lambda": {"reads": ["c"]}}}
    with pytest.raises(PendingLambdaError, match="read node\\(s\\) 'c' while"):
        restore(crash)


@pytest.mark.asyncio
async def test_failed_node_with_a_lambda_on_a_done_node_resumes():
    na, _ = await docs_pattern()
    FAIL["b"] = True
    executor = TreeExecutor(roots=[na])
    await executor.run()
    assert executor.status is RunStatus.FAILED

    state = executor.snapshot()
    assert state.nodes["b"].status is NodeStatus.FAILED
    assert state.nodes["b"].kwargs == {"value": "HELLO!"}
    FAIL["b"] = False
    restored = restore(state)
    await restored.resume()

    assert restored.status is RunStatus.COMPLETED
    assert node_of(restored, "b").output == "HELLO!"


@pytest.mark.asyncio
async def test_failed_node_with_a_lambda_on_an_unfinished_node_is_refused():
    a = Node(a_task, uuid="a", timeout=5)
    c = Node(c_task, uuid="c", timeout=5)
    b = Node(b_task, uuid="b", timeout=5, kwargs={"value": lambda: c.output.upper()})
    await a.connect(b)
    await b.connect(c)
    FAIL["b"] = True
    executor = TreeExecutor(roots=[a])
    await executor.run()

    state = executor.snapshot()

    assert state.nodes["b"].status is NodeStatus.FAILED
    assert state.nodes["b"].kwargs == {"value": {"$lambda": {"reads": ["c"]}}}
    with pytest.raises(PendingLambdaError):
        restore(state)


# --- a marker on a done node ---


@pytest.mark.asyncio
async def test_a_marker_on_a_done_node_restores_as_a_placeholder_and_round_trips():
    """b finished, but its lambda reads c, which has not run yet. b never runs
    again, so the marker is allowed; it is never called."""
    a = Node(a_task, uuid="a", timeout=5)
    c = Node(c_task, uuid="c", timeout=5)
    b = Node(b_task, uuid="b", timeout=5, kwargs={"value": lambda: (c.output, 1)})
    await a.connect(b)
    await b.connect(c)
    saves: list[RunState] = []

    async def save(state: RunState) -> None:
        saves.append(roundtrip(state))

    executor = TreeExecutor(roots=[a], on_checkpoint=save)
    await executor.run()
    after_b = next(s for s in saves if last(s) == ("node_finished", "b"))
    assert after_b.nodes["b"].kwargs == {"value": {"$lambda": {"reads": ["c"]}}}

    restored = restore(after_b)
    placeholder = node_of(restored, "b").kwargs["value"]
    assert isinstance(placeholder, PendingLambda)
    assert placeholder.reads == ("c",)
    assert restored.snapshot().nodes["b"].kwargs == after_b.nodes["b"].kwargs
    await restored.resume()

    assert restored.status is RunStatus.COMPLETED
    assert node_of(restored, "c").output == "see"


# --- lambdas that raise, return lambdas, or read other state ---


def test_lambda_that_raises_without_unfinished_reads_is_refused_with_its_cause():
    b = Node(b_task, uuid="b", timeout=5, kwargs={"value": lambda: 1 / 0})
    executor = TreeExecutor(roots=[b])

    with pytest.raises(UnserializableValueError) as info:
        executor.snapshot()

    assert str(info.value) == (
        "Cannot save node 'b', kwargs: Cannot encode value at $['value']: the "
        "lambda raised ZeroDivisionError: division by zero"
    )
    assert isinstance(info.value.__cause__.__cause__, ZeroDivisionError)
    saved, checked = verdict(executor)
    assert saved == checked == [str(info.value)]


@pytest.mark.asyncio
async def test_lambda_returning_a_lambda_is_refused():
    """The node gets the returned function itself when it runs (it is not
    called again), and a function cannot be saved."""
    na, _ = await docs_pattern(value=lambda: lambda: na.output)
    executor = TreeExecutor(roots=[na])

    with pytest.raises(UnserializableValueError, match="another lambda"):
        executor.snapshot()
    saved, checked = verdict(executor)
    assert saved == checked and len(saved) == 1


@pytest.mark.asyncio
async def test_lambda_returning_a_lambda_after_reading_an_unfinished_node():
    na, _ = await docs_pattern(value=lambda: na.output or (lambda: 1))

    state = TreeExecutor(roots=[na]).snapshot()

    assert state.nodes["b"].kwargs == {"value": {"$lambda": {"reads": ["a"]}}}


@pytest.mark.asyncio
async def test_lambda_reading_other_node_state_is_not_tracked():
    """Only `output` and `aggregated_output` reads are tracked. `a.runs` is
    saved as the value it has at save time, and stays that value."""
    na, _ = await docs_pattern(value=lambda: na.runs)

    state = TreeExecutor(roots=[na]).snapshot()
    assert state.nodes["b"].kwargs == {"value": 0}
    restored = restore(state)
    await restored.run()

    assert node_of(restored, "a").runs == 1
    assert node_of(restored, "b").output == 0


@pytest.mark.asyncio
async def test_value_from_done_reads_that_cannot_be_encoded_is_refused():
    na, _ = await docs_pattern(value=lambda: {na.output})
    executor = TreeExecutor(roots=[na])
    await executor.run()

    saved, checked = verdict(executor)

    # b also returned the set, so validate() reports its output too.
    assert saved == checked[:1]
    assert saved[0].startswith("Cannot save node 'b', kwargs: ")
    assert "type 'set' is not JSON" in saved[0]
    assert checked[1].startswith("Cannot save node 'b', output: ")


# --- validate() agrees with snapshot() ---


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "make_value",
    [
        lambda a: lambda: a.output.upper(),  # pending marker
        lambda a: lambda: a.output,  # exact reference
        lambda a: lambda: a,  # a node
        lambda a: lambda: 1 / 0,  # raises, no unfinished read
        lambda a: lambda: lambda: 1,  # returns a lambda
        lambda a: lambda: object(),  # not JSON
        lambda a: lambda: [a.output, a.runs],  # pending marker
    ],
)
async def test_validate_and_snapshot_agree(make_value):
    na, _ = await docs_pattern(value=make_value(Node(a_task, uuid="x", timeout=5)))
    executor = TreeExecutor(roots=[na])

    saved, checked = verdict(executor)

    assert saved == checked


# --- reserved names ---


@pytest.mark.parametrize("key", ["$lambda", "$output_of"])
def test_new_marker_names_are_reserved(key):
    with pytest.raises(UnserializableValueError, match="reserved by grafo"):
        encode({"k": {key: "x"}})
