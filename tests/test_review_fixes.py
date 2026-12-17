"""Regression tests for review findings on the durable-runs branch. Each test
names the finding it covers (F1, F2, ...)."""

import asyncio
import json
import re
from typing import Any

import pytest

from grafo import (
    HookRegistry,
    Node,
    Pause,
    RunState,
    RunStatus,
    RunStatusError,
    TaskRegistry,
    TreeExecutor,
    UnserializableValueError,
    ValidationError,
)


@pytest.fixture(autouse=True)
def clean_registries():
    TaskRegistry.clear()
    HookRegistry.clear()
    yield
    TaskRegistry.clear()
    HookRegistry.clear()


def roundtrip(state: RunState) -> RunState:
    return RunState.from_dict(json.loads(json.dumps(state.to_dict(), allow_nan=False)))


# --- F2: a yielding node that runs again starts with an empty chunk list ---


async def _failing_generator_tree(flag: dict[str, bool]) -> tuple[Node, Node]:
    async def gen():
        yield 1
        yield 2
        if flag["fail"]:
            raise RuntimeError("boom")
        yield 3

    async def sink(items: Any) -> Any:
        return items

    TaskRegistry.register("gen", gen)
    TaskRegistry.register("sink", sink)
    g = Node(gen, uuid="g", timeout=5)
    s = Node(sink, uuid="s", timeout=5)
    await g.connect(s, forward="items")
    return g, s


@pytest.mark.asyncio
async def test_f2_yielding_node_rerun_on_live_resume_does_not_duplicate_chunks():
    flag = {"fail": True}
    g, s = await _failing_generator_tree(flag)
    executor = TreeExecutor(roots=[g])
    await executor.run()
    assert executor.status is RunStatus.FAILED
    assert g.aggregated_output == [1, 2]

    flag["fail"] = False
    await executor.resume()

    assert executor.status is RunStatus.COMPLETED
    assert g.aggregated_output == [1, 2, 3]
    assert s.output == [1, 2, 3]


@pytest.mark.asyncio
async def test_f2_yielding_node_rerun_after_restore_does_not_duplicate_chunks():
    flag = {"fail": True}
    g, _ = await _failing_generator_tree(flag)
    executor = TreeExecutor(roots=[g])
    await executor.run()
    state = roundtrip(executor.snapshot())
    assert state.nodes["g"].output == [1, 2]

    flag["fail"] = False
    restored = TreeExecutor.restore(state)
    await restored.resume()

    g2 = restored.roots[0]
    assert restored.status is RunStatus.COMPLETED
    assert g2.aggregated_output == [1, 2, 3]
    assert g2.children[0].output == [1, 2, 3]


# --- F5: resume() clears the done-event of every node that is not done ---


@pytest.mark.asyncio
async def test_f5_resume_does_not_start_a_child_before_its_failed_parent_reruns():
    attempt = {"n": 0}

    async def p_task():
        attempt["n"] += 1
        if attempt["n"] > 1:
            await asyncio.sleep(0.2)  # slower on the rerun
        return "P-DATA"

    async def flaky_after():
        if attempt["n"] == 1:
            raise RuntimeError("after-hook failed once")

    async def r_task():
        await asyncio.sleep(0.05)
        return "r"

    async def q_task():
        return "q"

    async def c_task(p):
        return f"C saw {p!r}"

    p = Node(p_task, uuid="p", timeout=5, on_after_run=(flaky_after, None))
    r = Node(r_task, uuid="r", timeout=5)
    q = Node(q_task, uuid="q", timeout=5)
    c = Node(c_task, uuid="c", timeout=5)
    await r.connect(q)
    await q.connect(c)
    await p.connect(c, forward="p")
    executor = TreeExecutor(roots=[p, r])
    await executor.run()
    assert executor.status is RunStatus.FAILED

    await executor.resume()

    assert executor.status is RunStatus.COMPLETED, executor.errors
    assert c.output == "C saw 'P-DATA'"


# --- F6: run() and yielding() refuse a paused, pausing or running run ---


async def _paused_executor(ran: list[str]) -> TreeExecutor:
    async def a_task():
        ran.append("a")
        return "a"

    async def b_task():
        ran.append("b")
        raise Pause()

    TaskRegistry.register("a_task", a_task)
    TaskRegistry.register("b_task", b_task)
    a = Node(a_task, uuid="a", timeout=5)
    b = Node(b_task, uuid="b", timeout=5)
    await a.connect(b)
    executor = TreeExecutor(roots=[a])
    await executor.run()
    assert executor.status is RunStatus.PAUSED
    return executor


async def _consume(executor: TreeExecutor) -> list:
    return [item async for item in executor.yielding()]


@pytest.mark.asyncio
@pytest.mark.parametrize("call", [TreeExecutor.run, _consume], ids=["run", "yielding"])
@pytest.mark.parametrize("restored", [False, True], ids=["live", "restored"])
async def test_f6_run_on_a_paused_run_raises_and_says_resume(call, restored):
    ran: list[str] = []
    executor = await _paused_executor(ran)
    if restored:
        executor = TreeExecutor.restore(roundtrip(executor.snapshot()))
    events = executor.events

    with pytest.raises(RunStatusError, match="resume") as info:
        await call(executor)

    assert info.value.status is RunStatus.PAUSED
    assert ran == ["a", "b"]
    assert executor.events == events
    assert executor.status is RunStatus.PAUSED


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [RunStatus.RUNNING, RunStatus.PAUSING])
async def test_f6_run_on_a_restored_running_or_pausing_save_raises(status):
    ran: list[str] = []
    executor = await _paused_executor(ran)
    data = executor.snapshot().to_dict()
    data["status"] = status.value
    restored = TreeExecutor.restore(RunState.from_dict(data))

    with pytest.raises(RunStatusError, match="resume"):
        await restored.run()
    assert ran == ["a", "b"]


# --- F7: cancelling the task that awaits the run cancels the run ---


async def _slow_chain() -> tuple[Node, Node]:
    async def slow(i):
        await asyncio.sleep(0.2)
        return i

    TaskRegistry.register("slow", slow)
    a = Node(slow, uuid="a", kwargs={"i": 1}, timeout=5)
    b = Node(slow, uuid="b", kwargs={"i": 2}, timeout=5)
    await a.connect(b)
    return a, b


async def _cancel_soon(awaitable: Any) -> None:
    task = asyncio.ensure_future(awaitable)
    await asyncio.sleep(0.05)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


async def _consume_all(executor: TreeExecutor) -> None:
    async for _ in executor.yielding():
        pass


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["run", "yielding"])
async def test_f7_cancelling_the_awaiting_task_cancels_the_run(mode):
    a, b = await _slow_chain()
    executor = TreeExecutor(roots=[a])
    call = executor.run() if mode == "run" else _consume_all(executor)

    await _cancel_soon(call)

    assert executor.status is RunStatus.CANCELLED
    assert executor.events[-1].type == "cancelled"
    assert [e.type for e in executor.events].count("cancelled") == 1
    end = executor.events[-1].seq
    await asyncio.sleep(0.4)  # the running node finishes; no new node starts
    assert b.runs == 0
    assert executor.status is RunStatus.CANCELLED
    # a node that was already running still logs its own end, nothing else
    assert [(e.type, e.node) for e in executor.events if e.seq > end] == [
        ("node_finished", "a")
    ]
    executor.pause()
    assert executor.status is RunStatus.CANCELLED
    await executor.stop_tree()
    assert [e.type for e in executor.events].count("cancelled") == 1


@pytest.mark.asyncio
async def test_f7_cancelling_resume_cancels_the_run():
    a, _ = await _slow_chain()
    executor = TreeExecutor(roots=[a])
    await _cancel_soon(executor.run())
    assert executor.status is RunStatus.CANCELLED

    ran: list[str] = []
    paused = await _paused_executor(ran)
    paused.roots[0].children[0].coroutine = TaskRegistry.get("slow")
    paused.roots[0].children[0].kwargs = {"i": 3}
    await _cancel_soon(paused.resume())

    assert paused.status is RunStatus.CANCELLED
    assert paused.events[-1].type == "cancelled"


@pytest.mark.asyncio
async def test_f7_stop_tree_on_a_restored_running_save_logs_cancelled():
    ran: list[str] = []
    executor = await _paused_executor(ran)
    data = executor.snapshot().to_dict()
    data["status"] = "running"
    data["events"] = [e for e in data["events"] if e["type"] not in ("paused",)]
    restored = TreeExecutor.restore(RunState.from_dict(data))

    await restored.stop_tree()

    assert restored.status is RunStatus.CANCELLED
    assert restored.events[-1].type == "cancelled"


# --- F15: Pause is a BaseException, so `except Exception` does not catch it ---


async def _guarded_pause() -> None:
    try:
        raise Pause()
    except Exception:  # noqa: BLE001, S110 - the point of the test
        pass


async def _guarded_pause_gen():
    yield 1
    try:
        raise Pause()
    except Exception:  # noqa: BLE001, S110 - the point of the test
        pass
    yield 2


async def _guarded_pause_hook() -> None:
    try:
        raise Pause()
    except Exception:  # noqa: BLE001, S110 - the point of the test
        pass


async def _plain() -> str:
    return "ok"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "build",
    [
        lambda: Node(_guarded_pause, uuid="p", timeout=5),
        lambda: Node(_guarded_pause_gen, uuid="p", timeout=5),
        lambda: Node(
            _plain, uuid="p", timeout=5, on_after_run=(_guarded_pause_hook, None)
        ),
        lambda: Node(_guarded_pause, uuid="p", timeout=None),
    ],
    ids=["coroutine", "yielding", "hook", "no-timeout"],
)
async def test_f15_pause_inside_except_exception_still_pauses(build):
    node = build()
    child = Node(_plain, uuid="child", timeout=5)
    await node.connect(child)
    executor = TreeExecutor(roots=[node])

    await executor.run()

    assert executor.status is RunStatus.PAUSED
    assert executor.errors == []
    assert child.runs == 0
    assert node.status.value == "ready"
    assert [e.data for e in executor.events if e.type == "pause_requested"] == [
        {"by": "p"}
    ]


# --- F1 / F13: a lambda (or any plain function) kwarg of a node that will run
# again cannot be saved unless it returns a Node ---


DEFERRED = (
    "Cannot save node 'b', kwargs: the lambda at $['value'] runs when the node "
    "runs, so its value cannot be saved before then; forward the value with "
    "connect(..., forward=...) instead."
)


async def _lambda_chain(make_value: Any) -> tuple[Node, Node]:
    async def a_task():
        return "A-OUT"

    async def b_task(value):
        return f"b got {value!r}"

    TaskRegistry.register("a_task", a_task)
    TaskRegistry.register("b_task", b_task)
    a = Node(a_task, uuid="a", timeout=5)
    b = Node(b_task, uuid="b", timeout=5, kwargs={"value": make_value(a)})
    await a.connect(b)
    return a, b


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "make_value",
    [
        lambda a: lambda: a.output,  # None before a runs
        lambda a: lambda: a.output["name"],  # raises before a runs
    ],
    ids=["returns-data", "raises"],
)
async def test_f1_snapshot_refuses_a_data_lambda_of_an_unfinished_node(make_value):
    a, _ = await _lambda_chain(make_value)
    executor = TreeExecutor(roots=[a])

    with pytest.raises(UnserializableValueError) as info:
        executor.snapshot()

    assert str(info.value) == DEFERRED
    assert (info.value.node, info.value.slot, info.value.path) == (
        "b",
        "kwargs",
        "$['value']",
    )
    with pytest.raises(ValidationError) as checked:
        executor.validate()
    assert [str(p) for p in checked.value.problems] == [DEFERRED]


@pytest.mark.asyncio
async def test_f1_on_checkpoint_run_with_a_data_lambda_fails_validation():
    a, b = await _lambda_chain(lambda a: lambda: a.output)
    saves: list[RunState] = []

    async def save(state: RunState) -> None:
        saves.append(state)

    executor = TreeExecutor(roots=[a], on_checkpoint=save)

    with pytest.raises(ValidationError, match="runs when the node runs"):
        await executor.run()
    assert a.runs == 0 and b.runs == 0


@pytest.mark.asyncio
async def test_f1_done_node_keeps_the_lambda_value():
    a, b = await _lambda_chain(lambda a: lambda: a.output)
    executor = TreeExecutor(roots=[a])
    await executor.run()
    assert b.output == "b got 'A-OUT'"

    state = executor.snapshot()

    assert state.nodes["b"].kwargs == {"value": "A-OUT"}


@pytest.mark.asyncio
async def test_f1_lambda_returning_a_node_is_still_saved_as_a_reference():
    async def router_task():
        return "r"

    async def after(router_node):
        return None

    TaskRegistry.register("router_task", router_task)
    HookRegistry.register("after", after)
    router = Node(router_task, uuid="router", timeout=5)
    router.on_after_run = (after, {"router_node": lambda: router})
    executor = TreeExecutor(roots=[router])

    state = executor.snapshot()

    assert state.nodes["router"].on_after_run is not None
    assert state.nodes["router"].on_after_run.kwargs == {
        "router_node": {"$node": "router"}
    }
    executor.validate()


@pytest.mark.asyncio
async def test_f1_hook_kwargs_of_an_unfinished_node_use_the_same_rule():
    async def a_task():
        return "a"

    async def after(value):
        return None

    TaskRegistry.register("a_task", a_task)
    HookRegistry.register("after", after)
    a = Node(a_task, uuid="a", timeout=5, on_after_run=(after, {"value": lambda: 1}))
    executor = TreeExecutor(roots=[a])

    with pytest.raises(UnserializableValueError) as info:
        executor.snapshot()

    assert info.value.slot == "on_after_run.kwargs"
    assert "the lambda at $['value'] runs when the node runs" in str(info.value)


@pytest.mark.asyncio
async def test_f1_failed_node_uses_the_same_rule():
    async def bad(value):
        raise RuntimeError("no")

    TaskRegistry.register("bad", bad)
    n = Node(bad, uuid="n", timeout=5, kwargs={"value": lambda: 1})
    executor = TreeExecutor(roots=[n])
    await executor.run()
    assert executor.status is RunStatus.FAILED

    with pytest.raises(UnserializableValueError, match="runs when the node runs"):
        executor.snapshot()


def _value_of_a() -> str:
    return "plain"


@pytest.mark.asyncio
async def test_f13_a_plain_function_kwarg_is_treated_like_a_lambda():
    async def b_task(value):
        return value

    TaskRegistry.register("b_task", b_task)
    b = Node(b_task, uuid="b", timeout=5, kwargs={"value": _value_of_a})
    executor = TreeExecutor(roots=[b])

    with pytest.raises(UnserializableValueError, match="runs when the node runs"):
        executor.snapshot()

    await executor.run()
    assert b.output == "plain"  # the run calls it
    assert executor.snapshot().nodes["b"].kwargs == {"value": "plain"}


# --- F4: TreeExecutor(codec=...) is used by snapshot(), validate() and
# on_checkpoint ---


class _DateCodec:
    def encode(self, value: Any) -> Any:
        return value.isoformat()

    def decode(self, data: Any) -> Any:
        from datetime import datetime

        return datetime.fromisoformat(data)


async def _dated_node() -> Node:
    from datetime import datetime

    async def when(at):
        return at

    TaskRegistry.register("when", when)
    return Node(when, uuid="w", timeout=5, kwargs={"at": datetime(2026, 1, 1)})


@pytest.mark.asyncio
async def test_f4_executor_codec_is_the_default_for_snapshot_and_validate():
    node = await _dated_node()
    executor = TreeExecutor(roots=[node], codec=_DateCodec())

    executor.validate()
    state = executor.snapshot()

    assert state.nodes["w"].kwargs == {"at": {"$codec": "2026-01-01T00:00:00"}}


@pytest.mark.asyncio
async def test_f4_on_checkpoint_saves_with_the_executor_codec():
    node = await _dated_node()
    saves: list[dict[str, Any]] = []

    async def save(state: RunState) -> None:
        saves.append(state.to_dict())

    executor = TreeExecutor(roots=[node], on_checkpoint=save, codec=_DateCodec())

    await executor.run()

    assert executor.status is RunStatus.COMPLETED, executor.errors
    assert saves[-1]["nodes"]["w"]["output"] == {"$codec": "2026-01-01T00:00:00"}
    restored = TreeExecutor.restore(
        RunState.from_dict(json.loads(json.dumps(saves[-1]))), codec=_DateCodec()
    )
    assert restored.snapshot().to_dict()["nodes"] == saves[-1]["nodes"]
    assert restored.roots[0].output.year == 2026


# --- F10: registry re-registration after a reload, and bound methods ---


def _module_level_function(source: str) -> Any:
    """A new function object with the same module and qualname each call, as
    importlib.reload() or a re-run notebook cell makes."""
    namespace: dict[str, Any] = {"__name__": "reloaded_tasks"}
    exec(source, namespace)  # noqa: S102 - builds a module-level function
    return namespace["fetch"]


@pytest.mark.parametrize("registry", [TaskRegistry, HookRegistry])
def test_f10_reregistering_a_reloaded_function_replaces_it(registry):
    old = _module_level_function("async def fetch():\n    return 1\n")
    new = _module_level_function("async def fetch():\n    return 2\n")
    assert old is not new
    assert (old.__module__, old.__qualname__) == (new.__module__, new.__qualname__)

    registry.register("fetch", old)
    registry.register("fetch", new)

    assert registry.get("fetch") is new
    assert registry.name_of(new) == "fetch"


@pytest.mark.parametrize("registry", [TaskRegistry, HookRegistry])
def test_f10_a_different_function_under_a_taken_name_still_raises(registry):
    first = _module_level_function("async def fetch():\n    return 1\n")

    async def other():
        return 2

    registry.register("fetch", first)
    with pytest.raises(ValueError, match="already registered"):
        registry.register("fetch", other)
    assert registry.get("fetch") is first


class _Service:
    def __init__(self, label: str) -> None:
        self.label = label

    async def m(self) -> str:
        return self.label


@pytest.mark.asyncio
async def test_f10_bound_method_is_found_on_each_attribute_access():
    import grafo

    service = _Service("one")
    grafo.task("svc.m")(service.m)
    node = Node(service.m, uuid="n", timeout=5)
    executor = TreeExecutor(roots=[node])

    state = executor.snapshot()

    assert state.nodes["n"].task == "svc.m"
    assert TaskRegistry.name_of(service.m) == "svc.m"
    grafo.task("svc.m")(service.m)  # the same method again: a no-op
    restored = TreeExecutor.restore(roundtrip(state))
    await restored.run()
    assert restored.roots[0].output == "one"


def test_f10_another_instance_method_under_a_taken_name_raises():
    import grafo

    grafo.task("svc.m")(_Service("one").m)
    with pytest.raises(ValueError, match="already registered"):
        grafo.task("svc.m")(_Service("two").m)
    with pytest.raises(ValueError, match="already registered"):
        grafo.task("svc.other")(TaskRegistry.get("svc.m"))


# --- F12: from_dict() names a missing key and checks basic types ---


async def _saved_run_dict() -> dict[str, Any]:
    async def a_task():
        return 1

    async def after():
        return None

    TaskRegistry.register("a_task", a_task)
    HookRegistry.register("after", after)
    a = Node(a_task, uuid="a", timeout=5, on_after_run=(after, None))
    b = Node(a_task, uuid="b", timeout=5)
    await a.connect(b)
    executor = TreeExecutor(roots=[a])
    await executor.run()
    return json.loads(json.dumps(executor.snapshot().to_dict()))


def _drop(data: dict[str, Any], *path: Any) -> dict[str, Any]:
    target: Any = data
    for key in path[:-1]:
        target = target[key]
    del target[path[-1]]
    return data


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("path", "message"),
    [
        (("nodes", "a", "runs"), "Invalid saved run: node 'a' is missing key 'runs'"),
        (("nodes", "b", "task"), "Invalid saved run: node 'b' is missing key 'task'"),
        (("nodes", "a", "status"), "node 'a' is missing key 'status'"),
        (("nodes", "a", "level"), "node 'a' is missing key 'level'"),
        (("run_id",), "Invalid saved run: run is missing key 'run_id'"),
        (("status",), "run is missing key 'status'"),
        (("saved_at",), "run is missing key 'saved_at'"),
        (("events", 0, "seq"), "event 0 is missing key 'seq'"),
        (("events", 1, "type"), "event 1 is missing key 'type'"),
        (("events", 2, "at"), "event 2 is missing key 'at'"),
        (("edges", 0, "from"), "edge 0 is missing key 'from'"),
        (("edges", 0, "to"), "edge 0 is missing key 'to'"),
        (
            ("nodes", "a", "hooks", "on_after_run", "hook"),
            "node 'a' hook 'on_after_run' is missing key 'hook'",
        ),
    ],
)
async def test_f12_missing_key_raises_value_error_naming_it(path, message):
    data = _drop(await _saved_run_dict(), *path)

    with pytest.raises(ValueError, match=re.escape(message)):
        RunState.from_dict(data)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("path", "value", "message"),
    [
        (("nodes", "a", "runs"), "lots", "node 'a' key 'runs' must be an int"),
        (("nodes", "a", "runs"), True, "node 'a' key 'runs' must be an int"),
        (("nodes", "a", "level"), 1.5, "node 'a' key 'level' must be an int"),
        (("events", 0, "seq"), "x", "event 0 key 'seq' must be an int"),
        (("nodes", "a", "status"), "bogus", "'bogus' is not a valid NodeStatus"),
        (("status",), "bogus", "'bogus' is not a valid RunStatus"),
    ],
)
async def test_f12_wrong_type_raises_value_error(path, value, message):
    data = await _saved_run_dict()
    target: Any = data
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value

    with pytest.raises(ValueError, match=re.escape(message)):
        RunState.from_dict(data)


@pytest.mark.asyncio
async def test_f12_unknown_extra_keys_are_still_accepted():
    data = await _saved_run_dict()
    data["future"] = 1
    data["nodes"]["a"]["future"] = {"x": 1}
    data["events"][0]["future"] = None
    data["edges"][0]["future"] = []

    state = RunState.from_dict(data)

    assert state.nodes["a"].runs == 1


def test_f12_standalone_from_dict_names_the_missing_key():
    from grafo import Event, NodeState

    with pytest.raises(ValueError, match="node is missing key 'runs'"):
        NodeState.from_dict({"task": "t", "status": "done", "level": 0})
    with pytest.raises(ValueError, match="event is missing key 'seq'"):
        Event.from_dict({"at": "2026-01-01T00:00:00Z", "type": "x"})


# --- F14: typing support ---


def test_f14_package_ships_a_py_typed_marker():
    from importlib.resources import files

    assert files("grafo").joinpath("py.typed").is_file()


@pytest.mark.skipif(
    not hasattr(__import__("typing"), "get_overloads"),
    reason="typing.get_overloads needs Python 3.11",
)
def test_f14_task_and_hook_decorators_have_typed_overloads():
    import typing

    import grafo

    for decorator in (grafo.task, grafo.hook):
        assert len(typing.get_overloads(decorator)) == 2


@pytest.mark.asyncio
async def test_f15_pause_from_on_checkpoint_still_fails_the_run():
    async def step():
        return 1

    async def save(state: RunState) -> None:
        raise Pause()

    TaskRegistry.register("step", step)
    executor = TreeExecutor(roots=[Node(step, uuid="s", timeout=5)], on_checkpoint=save)

    await executor.run()

    assert executor.status is RunStatus.FAILED
    assert isinstance(executor.errors[0], RuntimeError)
    assert isinstance(executor.errors[0].__cause__, Pause)
