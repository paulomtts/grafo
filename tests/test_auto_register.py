"""
Tests for `TreeExecutor(auto_register=True)` and
`TreeExecutor.restore(..., auto_register_from=[modules])`.

With auto_register on, an unregistered plain module-level function on a node
is registered under its automatic name `module.qualname` when a save
(`snapshot()`, `validate()`, a checkpoint) first meets it.
"""

import functools
import json
import re
import subprocess
import sys
import textwrap
import types
from pathlib import Path
from typing import Any

import pytest

from grafo import (
    HookRegistry,
    Node,
    RunState,
    RunStatus,
    TaskRegistry,
    TreeExecutor,
    UnregisteredTaskError,
    UnserializableNodeError,
    ValidationError,
)

THIS_MODULE = sys.modules[__name__]
ROOT = Path(__file__).resolve().parent.parent
GUIDE = ROOT / "docs" / "user-guide" / "pause-and-resume.md"


@pytest.fixture(autouse=True)
def clean_registries():
    TaskRegistry.clear()
    HookRegistry.clear()
    yield
    TaskRegistry.clear()
    HookRegistry.clear()


def auto_name(fn: Any) -> str:
    return f"{fn.__module__}.{fn.__qualname__}"


# --- module-level tasks and hooks (no decorator) ---------------------------


async def fetch_orders(day: str = "today") -> list[int]:
    return [40, 25, 10]


async def total(orders: list[int]) -> int:
    return sum(orders)


async def other_fetch() -> list[int]:
    return []


async def log_done(label: str = "") -> None:
    return None


class Service:
    async def run(self_or_value: Any = None) -> str:  # used unbound: Service.run
        return "ran"

    @staticmethod
    async def helper() -> str:
        return "helped"

    async def method(self) -> str:
        return "bound"

    @classmethod
    async def build(cls) -> str:
        return "built"


class CallableTask:
    async def __call__(self) -> str:
        return "called"


def make_closure():
    async def inner() -> str:
        return "inner"

    return inner


async def as_main() -> str:
    return "main"


as_main.__module__ = "__main__"


# --- default: exactly 0.5.0 ------------------------------------------------


def test_off_by_default_unregistered_task_raises_as_before():
    ex = TreeExecutor(roots=[Node(fetch_orders, uuid="a")])

    with pytest.raises(UnserializableNodeError) as info:
        ex.snapshot()

    assert str(info.value) == (
        "Cannot save node 'a', coroutine: fetch_orders is not registered in "
        "the task registry; register it with @grafo.task."
    )
    assert TaskRegistry._registry == {}


def test_off_by_default_validate_registers_nothing():
    ex = TreeExecutor(
        roots=[Node(fetch_orders, uuid="a", on_after_run=(log_done, None))]
    )

    with pytest.raises(ValidationError) as info:
        ex.validate()

    assert len(info.value.problems) == 2
    assert TaskRegistry._registry == {}
    assert HookRegistry._registry == {}


def test_auto_register_is_keyword_only_and_a_bool():
    with pytest.raises(TypeError):
        TreeExecutor(None, "", None, None, None, True)  # type: ignore[misc]
    with pytest.raises(TypeError, match="auto_register must be a bool"):
        TreeExecutor(auto_register="yes")  # type: ignore[arg-type]


# --- automatic names ------------------------------------------------------


def test_snapshot_registers_task_under_module_qualname():
    ex = TreeExecutor(roots=[Node(fetch_orders, uuid="a")], auto_register=True)

    state = ex.snapshot()

    assert state.nodes["a"].task == auto_name(fetch_orders)
    assert TaskRegistry.get(auto_name(fetch_orders)) is fetch_orders
    assert HookRegistry._registry == {}


def test_hooks_go_to_the_hook_registry():
    a = Node(
        fetch_orders,
        uuid="a",
        on_before_run=(log_done, {"label": "x"}),
        on_after_run=(log_done, None),
    )
    ex = TreeExecutor(roots=[a], auto_register=True)

    state = ex.snapshot()

    assert state.nodes["a"].on_after_run is not None
    assert state.nodes["a"].on_after_run.hook == auto_name(log_done)
    assert HookRegistry.get(auto_name(log_done)) is log_done
    assert list(HookRegistry._registry) == [auto_name(log_done)]
    assert list(TaskRegistry._registry) == [auto_name(fetch_orders)]


@pytest.mark.asyncio
async def test_forward_hook_is_auto_registered():
    a = Node(fetch_orders, uuid="a")
    b = Node(total, uuid="b")
    await a.connect(b, forward="orders", on_before_forward=(log_done, None))
    ex = TreeExecutor(roots=[a], auto_register=True)

    state = ex.snapshot()

    assert state.edges[0].on_before_forward is not None
    assert state.edges[0].on_before_forward.hook == auto_name(log_done)


def test_function_in_a_class_body_gets_class_qualname():
    ex = TreeExecutor(
        roots=[Node(Service.run, uuid="a"), Node(Service.helper, uuid="b")],
        auto_register=True,
    )

    state = ex.snapshot()

    assert state.nodes["a"].task == f"{__name__}.Service.run"
    assert state.nodes["b"].task == f"{__name__}.Service.helper"


def test_explicit_name_wins_and_no_second_entry():
    TaskRegistry.register("orders.fetch", fetch_orders)
    ex = TreeExecutor(roots=[Node(fetch_orders, uuid="a")], auto_register=True)

    state = ex.snapshot()

    assert state.nodes["a"].task == "orders.fetch"
    assert TaskRegistry._registry == {"orders.fetch": fetch_orders}


def test_second_snapshot_reuses_the_entry():
    ex = TreeExecutor(roots=[Node(fetch_orders, uuid="a")], auto_register=True)
    ex.snapshot()
    ex.snapshot()
    assert TaskRegistry._registry == {auto_name(fetch_orders): fetch_orders}


def test_name_clash_raises_naming_both_and_changes_nothing():
    TaskRegistry.register(auto_name(fetch_orders), other_fetch)
    ex = TreeExecutor(roots=[Node(fetch_orders, uuid="a")], auto_register=True)

    with pytest.raises(UnserializableNodeError) as info:
        ex.snapshot()

    message = str(info.value)
    assert info.value.node == "a"
    assert info.value.slot == "coroutine"
    assert "fetch_orders" in message
    assert "other_fetch" in message
    assert repr(auto_name(fetch_orders)) in message
    assert TaskRegistry._registry == {auto_name(fetch_orders): other_fetch}


def test_redefinition_replaces_the_entry():
    # The same module-level function defined again (importlib.reload, a
    # re-run notebook cell): same module and qualname, a new object.
    TaskRegistry.register(auto_name(fetch_orders), fetch_orders)
    redefined = types.FunctionType(
        fetch_orders.__code__, fetch_orders.__globals__, "fetch_orders"
    )
    redefined.__qualname__ = fetch_orders.__qualname__
    assert redefined is not fetch_orders
    ex = TreeExecutor(roots=[Node(redefined, uuid="a")], auto_register=True)

    state = ex.snapshot()

    assert state.nodes["a"].task == auto_name(fetch_orders)
    assert TaskRegistry.get(auto_name(fetch_orders)) is redefined


# --- functions that cannot get an automatic name --------------------------

REFUSED = [
    ("lambda", lambda: fetch_orders(), "lambda"),
    ("closure", make_closure(), "inside another function"),
    ("main", as_main, "__main__"),
    ("bound_method", Service().method, "bound method"),
    ("classmethod", Service.build, "bound method"),
    ("partial", functools.partial(fetch_orders, day="x"), "not a plain function"),
    ("callable_object", CallableTask(), "not a plain function"),
]


@pytest.mark.parametrize(
    ("fn", "reason"),
    [(fn, reason) for _, fn, reason in REFUSED],
    ids=[case for case, _, _ in REFUSED],
)
def test_task_without_automatic_name_is_refused(fn, reason):
    ex = TreeExecutor(roots=[Node(fn, uuid="a")], auto_register=True)

    with pytest.raises(UnserializableNodeError) as info:
        ex.snapshot()

    message = str(info.value)
    assert info.value.node == "a"
    assert info.value.slot == "coroutine"
    assert message.startswith("Cannot save node 'a', coroutine: ")
    assert "cannot get an automatic name" in message
    assert reason in message
    assert "@grafo.task('name')" in message
    assert "TaskRegistry.register('name', fn)" in message
    assert TaskRegistry._registry == {}


@pytest.mark.parametrize(
    ("fn", "reason"),
    [(fn, reason) for _, fn, reason in REFUSED],
    ids=[case for case, _, _ in REFUSED],
)
def test_hook_without_automatic_name_is_refused(fn, reason):
    ex = TreeExecutor(
        roots=[Node(fetch_orders, uuid="a", on_after_run=(fn, None))],
        auto_register=True,
    )

    with pytest.raises(UnserializableNodeError) as info:
        ex.snapshot()

    message = str(info.value)
    assert info.value.slot == "on_after_run"
    assert reason in message
    assert "@grafo.hook('name')" in message
    assert "HookRegistry.register('name', fn)" in message
    assert HookRegistry._registry == {}


def test_explicitly_registered_bound_method_still_works():
    service = Service()
    TaskRegistry.register("service.method", service.method)
    ex = TreeExecutor(roots=[Node(service.method, uuid="a")], auto_register=True)

    assert ex.snapshot().nodes["a"].task == "service.method"


def test_validate_registers_and_lists_every_refusal():
    TaskRegistry.register(auto_name(total), other_fetch)
    a = Node(fetch_orders, uuid="a", on_after_run=(lambda: None, None))
    b = Node(make_closure(), uuid="b")
    c = Node(total, uuid="c", kwargs={"orders": [1]})
    ex = TreeExecutor(roots=[a, b, c], auto_register=True)

    with pytest.raises(ValidationError) as info:
        ex.validate()

    problems = info.value.problems
    assert [(p.node, p.slot) for p in problems] == [
        ("a", "on_after_run"),
        ("b", "coroutine"),
        ("c", "coroutine"),
    ]
    assert all(isinstance(p, UnserializableNodeError) for p in problems)
    # The function that could be named was registered.
    assert TaskRegistry.get(auto_name(fetch_orders)) is fetch_orders


def test_validate_passes_and_registers():
    ex = TreeExecutor(
        roots=[Node(fetch_orders, uuid="a", on_after_run=(log_done, None))],
        auto_register=True,
    )
    ex.validate()
    assert TaskRegistry.get(auto_name(fetch_orders)) is fetch_orders
    assert HookRegistry.get(auto_name(log_done)) is log_done


# --- at run time ----------------------------------------------------------


async def add_extra_node(target: Node) -> None:
    await target.connect(Node(total, uuid="extra", kwargs={"orders": [1, 2]}))


async def add_closure_node(target: Node) -> None:
    await target.connect(Node(make_closure(), uuid="extra"))


@pytest.mark.asyncio
async def test_checkpoint_registers_node_added_by_a_hook():
    saves: list[RunState] = []

    async def save(state: RunState) -> None:
        saves.append(state)

    a = Node(fetch_orders, uuid="a")
    a.on_after_run = (add_extra_node, {"target": a})
    ex = TreeExecutor(roots=[a], on_checkpoint=save, auto_register=True)

    await ex.run()

    assert ex.status is RunStatus.COMPLETED, ex.errors
    assert saves[-1].nodes["extra"].task == auto_name(total)
    assert saves[-1].nodes["extra"].output == 3


@pytest.mark.asyncio
async def test_checkpoint_fails_for_closure_added_by_a_hook():
    async def save(state: RunState) -> None:
        pass

    a = Node(fetch_orders, uuid="a")
    a.on_after_run = (add_closure_node, {"target": a})
    ex = TreeExecutor(roots=[a], on_checkpoint=save, auto_register=True)

    await ex.run()

    assert ex.status is RunStatus.FAILED
    failed = [e for e in ex.events if e.type == "checkpoint_failed"]
    assert failed and failed[0].data is not None
    assert failed[0].data["type"] == "UnserializableNodeError"
    assert "cannot get an automatic name" in failed[0].data["message"]


# --- restore --------------------------------------------------------------


def saved_run() -> RunState:
    a = Node(fetch_orders, uuid="a", on_after_run=(log_done, {"label": "a"}))
    ex = TreeExecutor(uuid="r", roots=[a], auto_register=True)
    return RunState.from_dict(json.loads(json.dumps(ex.snapshot().to_dict())))


def test_restore_without_modules_needs_the_registry():
    state = saved_run()
    TaskRegistry.clear()
    HookRegistry.clear()

    with pytest.raises(UnregisteredTaskError):
        TreeExecutor.restore(state)


def test_restore_finds_functions_in_given_modules_without_registering():
    state = saved_run()
    TaskRegistry.clear()
    HookRegistry.clear()

    ex = TreeExecutor.restore(state, auto_register_from=[THIS_MODULE])

    node = ex.roots[0]
    assert node.coroutine is fetch_orders
    assert node.on_after_run == (log_done, {"label": "a"})
    assert TaskRegistry._registry == {}
    assert HookRegistry._registry == {}
    # The restored executor auto-registers on its next save.
    again = ex.snapshot()
    assert again.nodes["a"].task == auto_name(fetch_orders)
    assert TaskRegistry.get(auto_name(fetch_orders)) is fetch_orders


def test_restore_finds_class_body_functions():
    ex = TreeExecutor(roots=[Node(Service.helper, uuid="a")], auto_register=True)
    state = ex.snapshot()
    TaskRegistry.clear()

    restored = TreeExecutor.restore(state, auto_register_from=[THIS_MODULE])

    assert restored.roots[0].coroutine is Service.helper


def test_registry_wins_over_modules():
    state = saved_run()
    TaskRegistry.clear()
    TaskRegistry.register(auto_name(fetch_orders), other_fetch)

    ex = TreeExecutor.restore(state, auto_register_from=[THIS_MODULE])

    assert ex.roots[0].coroutine is other_fetch


def test_restore_after_adding_an_explicit_name_saves_the_new_name():
    state = saved_run()  # saved under the automatic name
    TaskRegistry.clear()
    TaskRegistry.register("orders.fetch", fetch_orders)

    ex = TreeExecutor.restore(state, auto_register_from=[THIS_MODULE])

    assert ex.roots[0].coroutine is fetch_orders
    assert ex.snapshot().nodes["a"].task == "orders.fetch"
    assert auto_name(fetch_orders) not in TaskRegistry._registry


def test_restore_never_resolves_a_dotted_path():
    state = saved_run()
    data = state.to_dict()
    data["nodes"]["a"]["task"] = "json.dumps"  # importable, but never imported
    TaskRegistry.clear()
    HookRegistry.clear()

    with pytest.raises(UnregisteredTaskError) as info:
        TreeExecutor.restore(RunState.from_dict(data), auto_register_from=[THIS_MODULE])

    assert "'json.dumps' is not registered" in str(info.value)
    assert "given modules" in str(info.value)


@pytest.mark.parametrize(
    "bad", [["tests.test_auto_register"], THIS_MODULE, [THIS_MODULE, "x"]]
)
def test_restore_takes_only_module_objects(bad):
    state = saved_run()
    with pytest.raises(TypeError, match="module objects"):
        TreeExecutor.restore(state, auto_register_from=bad)


@pytest.mark.asyncio
async def test_restore_auto_register_flag_alone():
    state = saved_run()
    ex = TreeExecutor.restore(state, auto_register=True)
    await ex.roots[0].connect(Node(total, uuid="extra", kwargs={"orders": [1]}))

    assert ex.snapshot().nodes["extra"].task == auto_name(total)


def test_restore_default_does_not_auto_register():
    state = saved_run()
    ex = TreeExecutor.restore(state)
    ex.roots[0].on_before_run = (other_fetch, None)

    with pytest.raises(UnserializableNodeError):
        ex.snapshot()


# --- two processes --------------------------------------------------------

JOBS = '''
"""Tasks and hooks with no decorator."""

from grafo import Node, Pause

GATE = {"open": False}


async def load_orders(day: str) -> list[int]:
    return [40, 25, 10]


async def total(orders: list[int]) -> int:
    return sum(orders)


class Reports:
    @staticmethod
    async def report(total: int) -> str:
        return f"total {total}"


async def gate(total: int) -> int:
    if not GATE["open"]:
        raise Pause()
    return total


async def add_report(source: Node) -> None:
    if not any(child.uuid == "report" for child in source.children):
        report = Node(Reports.report, uuid="report", kwargs={"total": source.output})
        await source.connect(report)
'''

DRIVER = """
import asyncio
import json
import sys
from pathlib import Path

import jobs
from grafo import Node, RunState, TreeExecutor

PATH = Path("run.json")


async def save(state: RunState) -> None:
    PATH.write_text(json.dumps(state.to_dict()))


async def start() -> None:
    load = Node(jobs.load_orders, uuid="load", kwargs={"day": "d"})
    tot = Node(jobs.total, uuid="total")
    gate = Node(jobs.gate, uuid="gate")
    gate.on_after_run = (jobs.add_report, {"source": gate})
    await load.connect(tot, forward="orders")
    await tot.connect(gate, forward="total")
    ex = TreeExecutor(
        uuid="two", roots=[load], on_checkpoint=save, auto_register=True
    )
    await ex.run()
    print("start", ex.status.value)


async def resume() -> None:
    jobs.GATE["open"] = True
    state = RunState.from_dict(json.loads(PATH.read_text()))
    ex = TreeExecutor.restore(
        state, on_checkpoint=save, auto_register_from=[jobs]
    )
    await ex.resume()
    print("resume", ex.status.value, ex.errors)


asyncio.run(start() if sys.argv[1] == "start" else resume())
"""


def run_script(script: Path, *args: str) -> str:
    result = subprocess.run(
        [sys.executable, str(script), *args],
        check=False,
        cwd=script.parent,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout


def test_two_process_round_trip_with_undecorated_tasks(tmp_path: Path):
    (tmp_path / "jobs.py").write_text(textwrap.dedent(JOBS))
    driver = tmp_path / "driver.py"
    driver.write_text(textwrap.dedent(DRIVER))

    assert run_script(driver, "start") == "start paused\n"
    first = json.loads((tmp_path / "run.json").read_text())
    assert first["nodes"]["load"]["task"] == "jobs.load_orders"
    assert first["nodes"]["gate"]["status"] == "ready"
    assert "report" not in first["nodes"]

    assert run_script(driver, "resume") == "resume completed []\n"
    final = json.loads((tmp_path / "run.json").read_text())
    assert final["status"] == "completed"
    assert final["nodes"]["report"]["task"] == "jobs.Reports.report"
    assert final["nodes"]["report"]["output"] == "total 75"
    assert final["nodes"]["gate"]["hooks"]["on_after_run"]["hook"] == "jobs.add_report"


# --- the guide's auto-register files run in two processes ------------------

_TITLED = re.compile(r'^```py title="([\w/.]+)"\n(.*?)^```', re.DOTALL | re.MULTILINE)


def guide_files() -> dict[str, str]:
    return {m.group(1): m.group(2) for m in _TITLED.finditer(GUIDE.read_text())}


def expected_output(code: str) -> list[str]:
    return [
        m.group(1).strip() for m in re.finditer(r"#\s*->\s*(.+)$", code, re.MULTILINE)
    ]


def test_guide_auto_register_files_run_in_two_processes(tmp_path: Path):
    files = guide_files()
    assert set(files) == {"shop/__init__.py", "shop/jobs.py", "start.py", "resume.py"}
    for name, code in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(code)

    for script in ("start.py", "resume.py"):
        printed = run_script(tmp_path / script).splitlines()
        assert printed == expected_output(files[script]), script
