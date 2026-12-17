"""`TreeExecutor.validate()` checks, before any side effect, that a
checkpoint could save the whole run and that every stored forward target
works. It raises one `ValidationError` that lists every problem: an
unregistered coroutine or hook, a value that cannot be encoded, two nodes
sharing a uuid, a forward name that clashes with a child's kwarg, or a
forward name the child's coroutine does not accept. When `on_checkpoint`
is set, `run()`, `yielding()` and `resume()` call it first, so a tree that
cannot be saved fails before any node starts and nothing changes."""

import asyncio
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Any

import pytest

import grafo
from grafo import (
    EdgeState,
    Event,
    HookRegistry,
    Node,
    NodeState,
    NodeStatus,
    RunState,
    RunStatus,
    RunStatusError,
    TaskRegistry,
    TreeExecutor,
    UnserializableNodeError,
    UnserializableValueError,
    ValidationError,
)
from grafo.errors import (
    AutoForwardError,
    ForwardingOverrideError,
    ForwardingParameterError,
)

START = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)


class TickClock:
    """A fake clock: the n-th call (n from 0) returns START + n seconds."""

    def __init__(self) -> None:
        self.calls = 0

    def __call__(self) -> datetime:
        value = START + timedelta(seconds=self.calls)
        self.calls += 1
        return value


class Recorder:
    """An `on_checkpoint` hook that records the state of every call."""

    def __init__(self) -> None:
        self.states: list[RunState] = []

    async def __call__(self, state: RunState) -> None:
        self.states.append(state)


class Point:
    """A value that is not JSON; `PointCodec` encodes it."""


class PointCodec:
    def encode(self, value: Any) -> Any:
        return {"point": True}

    def decode(self, data: Any) -> Any:
        return Point()


@pytest.fixture(autouse=True)
def clean_registries():
    TaskRegistry.clear()
    HookRegistry.clear()
    yield
    TaskRegistry.clear()
    HookRegistry.clear()


def registered_task(name: str) -> Callable[..., Any]:
    """A new coroutine function that returns `name`, registered as `name`."""

    async def coroutine(**kwargs: Any) -> str:
        return name

    TaskRegistry.register(name, coroutine)
    return coroutine


def registered_hook(name: str) -> Callable[..., Any]:
    """A new no-op async hook, registered as `name`."""

    async def hook(*args: Any, **kwargs: Any) -> None:
        """Does nothing."""

    HookRegistry.register(name, hook)
    return hook


async def unregistered(**kwargs: Any) -> str:
    """A coroutine that is never registered."""
    return "unregistered"


async def unregistered_hook(*args: Any, **kwargs: Any) -> None:
    """A hook that is never registered."""


def problems_of(executor: TreeExecutor) -> list[Exception]:
    """The problems of the ValidationError that `executor.validate()` raises."""
    with pytest.raises(ValidationError) as info:
        executor.validate()
    return info.value.problems


def where(problems: list[Exception]) -> list[tuple[str, str]]:
    """`(node, slot)` of each problem."""
    return [(p.node, p.slot) for p in problems]


def log(*entries: tuple[str, str | None]) -> list[Event]:
    """Events from `(type, node)` pairs, with `seq` 1, 2, ... and `at` START.
    `node_finished` gets `{"runtime": 0.0}`."""
    events = []
    for seq, (kind, node) in enumerate(entries, start=1):
        data = {"runtime": 0.0} if kind == "node_finished" else None
        events.append(Event(seq=seq, at=START, type=kind, node=node, data=data))
    return events


def saved_node(task: str, **fields: Any) -> NodeState:
    """A hand-built `NodeState`: pending, never run, level 0, timeout 5."""
    values: dict[str, Any] = {
        "task": task,
        "status": NodeStatus.PENDING,
        "runs": 0,
        "level": 0,
        "timeout": 5,
    }
    values.update(fields)
    return NodeState(**values)


# --- validate() (unit) -----------------------------------------------------------


@pytest.mark.asyncio
async def test_valid_tree_passes_and_changes_nothing():
    hook = registered_hook("h")
    a = Node(registered_task("a"), uuid="a", timeout=5, on_after_run=(hook, {"n": 1}))
    b = Node(registered_task("b"), uuid="b", timeout=5)
    await a.connect(b, forward="x")
    clock = TickClock()
    executor = TreeExecutor(uuid="run-ok", roots=[a], clock=clock)

    assert executor.validate() is None

    assert executor.status is RunStatus.CREATED
    assert executor.events == []
    assert executor.errors == []
    assert [a.runs, b.runs] == [0, 0]
    assert [a.status, b.status] == [NodeStatus.PENDING, NodeStatus.PENDING]
    assert a.kwargs == {}
    assert b.kwargs == {}
    assert clock.calls == 0


def test_unregistered_coroutine():
    a = Node(unregistered, uuid="a", timeout=5)
    executor = TreeExecutor(uuid="run-x", roots=[a])

    problems = problems_of(executor)

    assert where(problems) == [("a", "coroutine")]
    assert isinstance(problems[0], UnserializableNodeError)
    assert "@grafo.task" in str(problems[0])


def test_unregistered_node_hook():
    a = Node(
        registered_task("a"),
        uuid="a",
        timeout=5,
        on_after_run=(unregistered_hook, None),
    )
    executor = TreeExecutor(uuid="run-x", roots=[a])

    problems = problems_of(executor)

    assert where(problems) == [("a", "on_after_run")]
    assert isinstance(problems[0], UnserializableNodeError)
    assert "@grafo.hook" in str(problems[0])


@pytest.mark.asyncio
async def test_unregistered_forward_hook():
    a = Node(registered_task("a"), uuid="a", timeout=5)
    b = Node(registered_task("b"), uuid="b", timeout=5)
    await a.connect(b, forward="x", on_before_forward=unregistered_hook)
    executor = TreeExecutor(uuid="run-x", roots=[a])

    problems = problems_of(executor)

    assert where(problems) == [("a", "on_before_forward['b']")]
    assert isinstance(problems[0], UnserializableNodeError)


def test_kwarg_that_cannot_be_encoded():
    a = Node(registered_task("a"), uuid="a", timeout=5, kwargs={"x": Point()})
    executor = TreeExecutor(uuid="run-x", roots=[a])

    problems = problems_of(executor)

    assert where(problems) == [("a", "kwargs")]
    assert isinstance(problems[0], UnserializableValueError)
    assert problems[0].path == "$['x']"
    assert executor.validate(codec=PointCodec()) is None


@pytest.mark.asyncio
async def test_hook_kwarg_that_cannot_be_encoded():
    hook = registered_hook("h")
    a = Node(
        registered_task("a"),
        uuid="a",
        timeout=5,
        on_before_run=(hook, {"v": object()}),
    )
    b = Node(registered_task("b"), uuid="b", timeout=5)
    await a.connect(b, forward="x", on_before_forward=(hook, {"v": object()}))
    executor = TreeExecutor(uuid="run-x", roots=[a])

    problems = problems_of(executor)

    assert where(problems) == [
        ("a", "on_before_run.kwargs"),
        ("a", "on_before_forward['b'].kwargs"),
    ]
    assert all(isinstance(p, UnserializableValueError) for p in problems)


def test_unregistered_hook_with_bad_kwargs_gives_two_problems():
    a = Node(
        registered_task("a"),
        uuid="a",
        timeout=5,
        on_after_run=(unregistered_hook, {"v": object()}),
    )
    executor = TreeExecutor(uuid="run-x", roots=[a])

    problems = problems_of(executor)

    assert where(problems) == [("a", "on_after_run"), ("a", "on_after_run.kwargs")]
    assert isinstance(problems[0], UnserializableNodeError)
    assert isinstance(problems[1], UnserializableValueError)


@pytest.mark.asyncio
async def test_forward_name_clash():
    a = Node(registered_task("a"), uuid="a", timeout=5)
    b = Node(registered_task("b"), uuid="b", timeout=5)
    await a.connect(b, forward="x")
    b.kwargs["x"] = 1
    executor = TreeExecutor(uuid="run-x", roots=[a])

    problems = problems_of(executor)

    assert where(problems) == [("a", "forward['b']")]
    assert isinstance(problems[0], ForwardingOverrideError)
    assert str(problems[0]) == (
        "Cannot run node 'a', forward['b']: node 'b' already has a kwarg 'x', "
        "so the forwarded output would override it."
    )


@pytest.mark.asyncio
async def test_auto_forward_name_clash_after_connect():
    async def needs_x(x: int) -> int:
        return x

    async def needs_two(p: int, q: int) -> int:
        return p + q

    TaskRegistry.register("needs_x", needs_x)
    TaskRegistry.register("needs_two", needs_two)
    a = Node(registered_task("a"), uuid="a", timeout=5)
    b = Node(needs_x, uuid="b", timeout=5)
    await a.connect(b, forward=Node.AUTO)
    b.kwargs["x"] = 1
    executor = TreeExecutor(uuid="run-x", roots=[a])

    problems = problems_of(executor)

    assert where(problems) == [("a", "forward['b']")]
    assert isinstance(problems[0], ForwardingOverrideError)

    p = Node(registered_task("p"), uuid="p", timeout=5)
    c = Node(needs_two, uuid="c", timeout=5)
    with pytest.raises(AutoForwardError):
        await p.connect(c, forward=Node.AUTO)
    assert "c" not in p._forward_map
    assert TreeExecutor(uuid="run-y", roots=[p]).validate() is None


@pytest.mark.asyncio
async def test_forward_to_unknown_parameter():
    async def takes_x(x: int) -> int:
        return x

    async def no_x(y: int) -> int:
        return y

    TaskRegistry.register("takes_x", takes_x)
    TaskRegistry.register("no_x", no_x)
    a = Node(registered_task("a"), uuid="a", timeout=5)
    b = Node(takes_x, uuid="b", timeout=5)
    await a.connect(b, forward="x")
    b.coroutine = no_x
    executor = TreeExecutor(uuid="run-x", roots=[a])

    problems = problems_of(executor)

    assert where(problems) == [("a", "forward['b']")]
    assert isinstance(problems[0], ForwardingParameterError)
    assert str(problems[0]) == (
        f"Cannot run node 'a', forward['b']: {no_x.__qualname__} of node 'b' "
        f"has no parameter 'x'."
    )

    b.coroutine = registered_task("any_kwargs")  # accepts **kwargs
    assert executor.validate() is None


@pytest.mark.asyncio
async def test_many_problems_in_one_error():
    c = Node(unregistered, uuid="c", timeout=5)
    r = Node(registered_task("r"), uuid="r", timeout=5, kwargs={"other": c})
    a = Node(unregistered, uuid="a", timeout=5, kwargs={"v": object()})
    b = Node(
        registered_task("b"),
        uuid="b",
        timeout=5,
        on_before_run=(unregistered_hook, None),
    )
    await r.connect(a)
    await r.connect(b, forward="x")
    b.kwargs["x"] = 1
    executor = TreeExecutor(uuid="run-x", roots=[r])

    with pytest.raises(ValidationError) as info:
        executor.validate()

    err = info.value
    assert where(err.problems) == [
        ("r", "forward['b']"),
        ("a", "coroutine"),
        ("a", "kwargs"),
        ("b", "on_before_run"),
        ("c", "coroutine"),
    ]
    text = str(err)
    assert text.startswith("Run 'run-x' is not valid: 5 problem(s) found.")
    assert text == "Run 'run-x' is not valid: 5 problem(s) found." + "".join(
        f"\n- {p}" for p in err.problems
    )


def test_duplicate_uuid_and_ran_parent():
    task = registered_task("d")
    r = Node(registered_task("r"), uuid="r", timeout=5)
    d1 = Node(task, uuid="d", timeout=5)
    d2 = Node(task, uuid="d", timeout=5)
    r.children.extend([d1, d2])  # ? REASON: connect() is async; the edges are plain
    executor = TreeExecutor(uuid="run-x", roots=[r])

    problems = problems_of(executor)

    assert where(problems) == [("d", "uuid")]
    assert isinstance(problems[0], UnserializableNodeError)

    registered_task("a")
    registered_task("b")
    nodes = {
        "a": saved_node("a", status=NodeStatus.DONE, runs=1),
        "b": saved_node("b", kwargs={"x": "a"}),
    }
    edges = [EdgeState(parent="a", child="b", forward="x")]
    ran = RunState(
        run_id="run-ran",
        status=RunStatus.FAILED,
        saved_at=START,
        roots=["a"],
        nodes=nodes,
        edges=edges,
        events=log(
            ("run_started", None), ("node_started", "a"), ("node_finished", "a")
        ),
    )
    assert TreeExecutor.restore(ran).validate() is None

    never_ran = RunState(
        run_id="run-never",
        status=RunStatus.FAILED,
        saved_at=START,
        roots=["a"],
        nodes=nodes,
        edges=edges,
        events=log(("run_started", None)),
    )
    assert where(problems_of(TreeExecutor.restore(never_ran))) == [
        ("a", "forward['b']")
    ]


def test_validation_error_is_exported():
    problem = ValueError("p")

    error = ValidationError("m", problems=[problem])

    assert "ValidationError" in grafo.__all__
    assert grafo.ValidationError is ValidationError
    assert error.problems == [problem]
    assert str(error) == "m"


def test_forwarding_errors_keep_old_signature():
    for cls in (ForwardingOverrideError, ForwardingParameterError):
        plain = cls("m")
        assert str(plain) == "m"
        assert plain.node is None
        assert plain.slot is None

        named = cls("m", node="a", slot="s")
        assert (named.node, named.slot) == ("a", "s")


# --- review focus (unit) ---------------------------------------------------------


@pytest.mark.asyncio
async def test_lambda_that_raises_is_one_problem_and_the_rest_is_checked():
    a = Node(registered_task("a"), uuid="a", timeout=5, kwargs={"v": lambda: 1 / 0})
    b = Node(unregistered, uuid="b", timeout=5)
    await a.connect(b)
    executor = TreeExecutor(uuid="run-x", roots=[a])

    problems = problems_of(executor)

    assert where(problems) == [("a", "kwargs"), ("b", "coroutine")]
    # a is not done, so its lambda runs when a runs and cannot be saved now;
    # the ZeroDivisionError stays the root cause
    assert "the lambda at $['v'] runs when the node runs" in str(problems[0])
    assert isinstance(problems[0].__cause__.__cause__, ZeroDivisionError)


def test_lambda_that_returns_a_node_visits_it_once_per_call():
    calls: list[int] = []
    c = Node(unregistered, uuid="c", timeout=5)
    a = Node(
        registered_task("a"),
        uuid="a",
        timeout=5,
        kwargs={"ref": lambda: calls.append(1) or c},
    )
    executor = TreeExecutor(uuid="run-x", roots=[a])

    problems = problems_of(executor)

    assert where(problems) == [("c", "coroutine")]
    assert calls == [1]


def test_node_met_before_a_failing_path_is_still_visited():
    c = Node(unregistered, uuid="c", timeout=5)
    a = Node(
        registered_task("a"),
        uuid="a",
        timeout=5,
        kwargs={"first": c, "second": object()},
    )
    executor = TreeExecutor(uuid="run-x", roots=[a])

    problems = problems_of(executor)

    assert where(problems) == [("a", "kwargs"), ("c", "coroutine")]


@pytest.mark.asyncio
async def test_cycle_is_visited_once():
    a = Node(unregistered, uuid="a", timeout=5)
    b = Node(registered_task("b"), uuid="b", timeout=5)
    await a.connect(b)
    await b.connect(a)
    executor = TreeExecutor(uuid="run-x", roots=[a])

    assert where(problems_of(executor)) == [("a", "coroutine")]


# --- validate() during and after a run (integration) -----------------------------


@pytest.mark.asyncio
async def test_validate_after_a_run_checks_outputs():
    async def returns_object() -> object:
        return object()

    TaskRegistry.register("returns_object", returns_object)
    a = Node(returns_object, uuid="a", timeout=5)
    executor = TreeExecutor(uuid="run-x", roots=[a])
    assert executor.validate() is None  # no output yet

    await asyncio.wait_for(executor.run(), timeout=3.0)

    assert executor.status is RunStatus.COMPLETED
    problems = problems_of(executor)
    assert where(problems) == [("a", "output")]
    assert isinstance(problems[0], UnserializableValueError)


@pytest.mark.asyncio
async def test_validate_inside_a_running_node_changes_nothing():
    seen: list[Any] = []
    executor: TreeExecutor | None = None

    async def checks(**kwargs: Any) -> str:
        assert executor is not None
        seen.append(executor.validate())
        return "done"

    TaskRegistry.register("checks", checks)
    a = Node(checks, uuid="a", timeout=5)
    executor = TreeExecutor(uuid="run-x", roots=[a], on_checkpoint=Recorder())

    await asyncio.wait_for(executor.run(), timeout=3.0)

    assert seen == [None]
    assert executor.status is RunStatus.COMPLETED
    assert [e.type for e in executor.events] == [
        "run_started",
        "node_started",
        "node_finished",
        "completed",
    ]


# --- the automatic check in run(), yielding() and resume() (integration) ---------


async def invalid_chain(counts: dict[str, int]) -> tuple[Node, Node]:
    """`a -> b`: `a` counts its calls in `counts["a"]`; `b`'s coroutine,
    `plain_b`, is not registered (register it to fix the tree)."""

    async def counted(**kwargs: Any) -> str:
        counts["a"] = counts.get("a", 0) + 1
        return "a"

    TaskRegistry.register("a", counted)
    a = Node(counted, uuid="a", timeout=5)
    b = Node(plain_b, uuid="b", timeout=5)
    await a.connect(b)
    return a, b


async def plain_b(**kwargs: Any) -> str:
    """`b`'s coroutine in `invalid_chain()`; registered only to fix the tree."""
    return "b"


@pytest.mark.asyncio
async def test_run_validates_before_any_node_starts():
    counts: dict[str, int] = {}
    a, b = await invalid_chain(counts)
    clock = TickClock()
    recorder = Recorder()
    executor = TreeExecutor(
        uuid="run-v", roots=[a], clock=clock, on_checkpoint=recorder
    )

    with pytest.raises(ValidationError) as info:
        await asyncio.wait_for(executor.run(), timeout=3.0)

    assert where(info.value.problems) == [("b", "coroutine")]
    assert executor.status is RunStatus.CREATED
    assert executor.events == []
    assert executor.errors == []
    assert [a.runs, b.runs] == [0, 0]
    assert [a.status, b.status] == [NodeStatus.PENDING, NodeStatus.PENDING]
    assert counts == {}
    assert clock.calls == 0
    assert recorder.states == []

    TaskRegistry.register("b", plain_b)
    await asyncio.wait_for(executor.run(), timeout=3.0)

    assert executor.status is RunStatus.COMPLETED
    assert counts == {"a": 1}
    assert [a.runs, b.runs] == [1, 1]
    first = executor.events[0]
    assert (first.seq, first.type) == (1, "run_started")
    assert recorder.states[-1].status is RunStatus.COMPLETED


@pytest.mark.asyncio
async def test_yielding_validates_before_any_node_starts():
    counts: dict[str, int] = {}
    a, b = await invalid_chain(counts)
    clock = TickClock()
    recorder = Recorder()
    executor = TreeExecutor(
        uuid="run-v", roots=[a], clock=clock, on_checkpoint=recorder
    )
    results = executor.yielding()

    with pytest.raises(ValidationError) as info:
        await asyncio.wait_for(results.__anext__(), timeout=3.0)

    assert where(info.value.problems) == [("b", "coroutine")]
    assert executor.status is RunStatus.CREATED
    assert executor.events == []
    assert executor.errors == []
    assert [a.runs, b.runs] == [0, 0]
    assert [a.status, b.status] == [NodeStatus.PENDING, NodeStatus.PENDING]
    assert counts == {}
    assert clock.calls == 0
    assert recorder.states == []

    TaskRegistry.register("b", plain_b)
    out: list[Any] = []

    async def read() -> None:
        async for item in executor.yielding():
            out.append(item)

    await asyncio.wait_for(read(), timeout=3.0)

    assert executor.status is RunStatus.COMPLETED
    assert out == [a, b]


@pytest.mark.asyncio
async def test_resume_validates_before_anything_changes():
    attempts: list[int] = []

    async def flaky(**kwargs: Any) -> str:
        attempts.append(1)
        if len(attempts) == 1:
            raise RuntimeError("first call fails")
        return "b"

    TaskRegistry.register("b", flaky)
    a = Node(registered_task("a"), uuid="a", timeout=5)
    b = Node(flaky, uuid="b", timeout=5)
    await a.connect(b)
    clock = TickClock()
    recorder = Recorder()
    executor = TreeExecutor(
        uuid="run-v", roots=[a], clock=clock, on_checkpoint=recorder
    )
    await asyncio.wait_for(executor.run(), timeout=3.0)
    assert executor.status is RunStatus.FAILED
    b.kwargs["bad"] = object()
    events_before = executor.events
    errors_before = list(executor.errors)
    saves_before = len(recorder.states)
    clock_before = clock.calls

    with pytest.raises(ValidationError) as info:
        await asyncio.wait_for(executor.resume(), timeout=3.0)

    assert where(info.value.problems) == [("b", "kwargs")]
    assert executor.status is RunStatus.FAILED
    assert executor.events == events_before
    assert executor.errors == errors_before
    assert len(recorder.states) == saves_before
    assert clock.calls == clock_before
    assert [a.runs, b.runs] == [1, 1]
    assert b.status is NodeStatus.FAILED
    assert len(attempts) == 1

    del b.kwargs["bad"]
    out = await asyncio.wait_for(executor.resume(), timeout=3.0)

    assert out == [b]
    assert executor.status is RunStatus.COMPLETED
    assert len(attempts) == 2


@pytest.mark.asyncio
async def test_resume_of_crash_save_validates_and_can_retry():
    registered_task("slow")
    state = RunState(
        run_id="run-crash",
        status=RunStatus.RUNNING,
        saved_at=START,
        roots=["a"],
        nodes={"a": saved_node("slow", status=NodeStatus.READY, runs=1)},
        events=log(("run_started", None), ("node_started", "a")),
    )
    clock = TickClock()
    recorder = Recorder()
    executor = TreeExecutor.restore(state, clock=clock, on_checkpoint=recorder)
    coroutine = executor.roots[0].coroutine
    TaskRegistry.clear()  # the ready node's coroutine is no longer registered
    events_before = executor.events

    with pytest.raises(ValidationError) as info:
        await asyncio.wait_for(executor.resume(), timeout=3.0)

    assert where(info.value.problems) == [("a", "coroutine")]
    assert executor.status is RunStatus.RUNNING
    assert executor.events == events_before
    assert clock.calls == 0
    assert recorder.states == []

    TaskRegistry.register("slow", coroutine)
    out = await asyncio.wait_for(executor.resume(), timeout=3.0)

    assert out == [executor.roots[0]]
    assert executor.status is RunStatus.COMPLETED
    assert executor.roots[0].runs == 2


@pytest.mark.asyncio
async def test_resume_status_check_comes_first():
    a = Node(registered_task("a"), uuid="a", timeout=5)
    executor = TreeExecutor(uuid="run-v", roots=[a], on_checkpoint=Recorder())
    await asyncio.wait_for(executor.run(), timeout=3.0)
    assert executor.status is RunStatus.COMPLETED
    a.kwargs["bad"] = object()
    assert where(problems_of(executor)) == [("a", "kwargs")]

    with pytest.raises(RunStatusError):
        await asyncio.wait_for(executor.resume(), timeout=3.0)


@pytest.mark.asyncio
async def test_no_validation_without_on_checkpoint():
    counts: dict[str, int] = {}
    a, b = await invalid_chain(counts)
    executor = TreeExecutor(uuid="run-v", roots=[a], clock=TickClock())

    out = await asyncio.wait_for(executor.run(), timeout=3.0)

    assert out == [a, b]
    assert executor.status is RunStatus.COMPLETED
    assert [a.runs, b.runs] == [1, 1]


@pytest.mark.asyncio
async def test_no_roots_fails_as_before_with_on_checkpoint():
    with_hook = TreeExecutor(uuid="run-v", on_checkpoint=Recorder())
    without_hook = TreeExecutor(uuid="run-w")

    assert with_hook.validate() is None
    with pytest.raises(ValueError) as expected:
        await asyncio.wait_for(without_hook.run(), timeout=3.0)
    with pytest.raises(ValueError) as actual:
        await asyncio.wait_for(with_hook.run(), timeout=3.0)

    assert str(actual.value) == str(expected.value)
    assert with_hook.status is RunStatus.CREATED
    assert with_hook.events == []
