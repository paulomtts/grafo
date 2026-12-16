"""
Tests for the task and hook registries and the `grafo.task` / `grafo.hook` decorators.
"""

import functools
import inspect
import subprocess
import sys

import pytest

import grafo
from grafo import (
    HookRegistry,
    Node,
    TaskRegistry,
    TreeExecutor,
    UnregisteredTaskError,
    hook,
    task,
)

PAIRS = [(task, TaskRegistry, "task"), (hook, HookRegistry, "hook")]
PAIR_IDS = ["task", "hook"]


@pytest.fixture(autouse=True)
def clean_registries():
    TaskRegistry.clear()
    HookRegistry.clear()
    yield
    TaskRegistry.clear()
    HookRegistry.clear()


# --- Decorator forms (T1-T5) ---


@pytest.mark.parametrize(("decorator", "registry", "kind"), PAIRS, ids=PAIR_IDS)
def test_bare_decorator_registers_under_function_name(decorator, registry, kind):
    async def fetch():
        return 1

    result = decorator(fetch)

    assert result is fetch
    assert registry.get("fetch") is fetch


@pytest.mark.parametrize(("decorator", "registry", "kind"), PAIRS, ids=PAIR_IDS)
def test_named_decorator_registers_under_given_name(decorator, registry, kind):
    @decorator("custom")
    async def fetch():
        return 1

    assert registry.get("custom") is fetch
    with pytest.raises(UnregisteredTaskError):
        registry.get("fetch")


@pytest.mark.parametrize(("decorator", "registry", "kind"), PAIRS, ids=PAIR_IDS)
def test_empty_call_decorator_registers_under_function_name(decorator, registry, kind):
    async def fetch():
        return 1

    result = decorator()(fetch)

    assert result is fetch
    assert registry.get("fetch") is fetch


@pytest.mark.parametrize(("decorator", "registry", "kind"), PAIRS, ids=PAIR_IDS)
def test_decorator_does_not_wrap_function(decorator, registry, kind):
    async def fetch(value: int) -> int:
        """Fetch docstring."""
        return value

    signature_before = inspect.signature(fetch)

    @decorator
    async def bare(value: int) -> int:
        """Bare docstring."""
        return value

    named = decorator("named")(fetch)

    for fn, expected_name, expected_doc in [
        (bare, "bare", "Bare docstring."),
        (named, "fetch", "Fetch docstring."),
    ]:
        assert inspect.iscoroutinefunction(fn)
        assert fn.__name__ == expected_name
        assert fn.__doc__ == expected_doc
    assert inspect.signature(named) == signature_before


# --- register rules (T6-T9, T16) ---


@pytest.mark.parametrize(("decorator", "registry", "kind"), PAIRS, ids=PAIR_IDS)
def test_register_same_object_same_name_is_noop(decorator, registry, kind):
    async def fn():
        return 1

    registry.register("a", fn)
    registry.register("a", fn)

    assert registry.get("a") is fn
    assert registry.name_of(fn) == "a"


@pytest.mark.parametrize(("decorator", "registry", "kind"), PAIRS, ids=PAIR_IDS)
def test_register_different_object_under_taken_name_raises(decorator, registry, kind):
    async def f1():
        return 1

    async def f2():
        return 2

    registry.register("a", f1)
    with pytest.raises(ValueError, match="'a' is already registered"):
        registry.register("a", f2)

    assert registry.get("a") is f1
    with pytest.raises(UnregisteredTaskError):
        registry.name_of(f2)


def _make_identical():
    async def same():
        return 1

    return same


@pytest.mark.parametrize(("decorator", "registry", "kind"), PAIRS, ids=PAIR_IDS)
def test_register_compares_identity_not_equality(decorator, registry, kind):
    first = _make_identical()
    second = _make_identical()
    assert first is not second

    registry.register("same", first)
    with pytest.raises(ValueError, match="'same'"):
        registry.register("same", second)

    assert registry.get("same") is first


@pytest.mark.parametrize(("decorator", "registry", "kind"), PAIRS, ids=PAIR_IDS)
def test_register_same_object_under_second_name_raises(decorator, registry, kind):
    async def fn():
        return 1

    registry.register("a", fn)
    with pytest.raises(ValueError) as excinfo:
        registry.register("b", fn)

    assert "'a'" in str(excinfo.value)
    assert "'b'" in str(excinfo.value)
    assert registry.get("a") is fn
    with pytest.raises(UnregisteredTaskError):
        registry.get("b")


@pytest.mark.parametrize(("decorator", "registry", "kind"), PAIRS, ids=PAIR_IDS)
def test_register_validates_name(decorator, registry, kind):
    async def fn():
        return 1

    with pytest.raises(TypeError):
        registry.register(123, fn)
    with pytest.raises(ValueError):
        registry.register("", fn)

    with pytest.raises(UnregisteredTaskError):
        registry.name_of(fn)
    with pytest.raises(UnregisteredTaskError):
        registry.get("")


# --- Lookups (T10-T12) ---


@pytest.mark.parametrize(("decorator", "registry", "kind"), PAIRS, ids=PAIR_IDS)
def test_get_unknown_name_raises_with_name_and_kind(decorator, registry, kind):
    with pytest.raises(UnregisteredTaskError) as excinfo:
        registry.get("nope")

    message = str(excinfo.value)
    assert "'nope'" in message
    assert kind in message


@pytest.mark.parametrize(("decorator", "registry", "kind"), PAIRS, ids=PAIR_IDS)
def test_name_of_returns_registered_name(decorator, registry, kind):
    @decorator
    async def by_default():
        return 1

    @decorator("explicit")
    async def by_name():
        return 2

    assert registry.name_of(by_default) == "by_default"
    assert registry.name_of(by_name) == "explicit"


@pytest.mark.parametrize(("decorator", "registry", "kind"), PAIRS, ids=PAIR_IDS)
def test_name_of_unregistered_raises(decorator, registry, kind):
    async def loose():
        return 1

    with pytest.raises(UnregisteredTaskError) as excinfo:
        registry.name_of(loose)

    message = str(excinfo.value)
    assert "loose" in message
    assert kind in message


# --- clear and separation (T13-T15) ---


@pytest.mark.parametrize(("decorator", "registry", "kind"), PAIRS, ids=PAIR_IDS)
def test_clear_empties_registry_and_frees_names(decorator, registry, kind):
    async def old():
        return 1

    async def new():
        return 2

    registry.register("a", old)
    registry.clear()

    with pytest.raises(UnregisteredTaskError):
        registry.get("a")
    registry.register("a", new)
    assert registry.get("a") is new


def test_registries_have_separate_storage():
    async def only_task():
        return 1

    async def only_hook():
        return 2

    TaskRegistry.register("shared_name", only_task)
    with pytest.raises(UnregisteredTaskError):
        HookRegistry.get("shared_name")

    HookRegistry.register("shared_name", only_hook)
    TaskRegistry.clear()

    assert HookRegistry.get("shared_name") is only_hook
    with pytest.raises(UnregisteredTaskError):
        TaskRegistry.get("shared_name")


def test_same_function_can_be_task_and_hook():
    @task
    @hook("as_hook")
    async def both():
        return 1

    assert TaskRegistry.get("both") is both
    assert HookRegistry.get("as_hook") is both
    assert TaskRegistry.name_of(both) == "both"
    assert HookRegistry.name_of(both) == "as_hook"


# --- Decorator errors (T17-T18) ---


@pytest.mark.parametrize(("decorator", "registry", "kind"), PAIRS, ids=PAIR_IDS)
def test_bare_decorator_on_object_without_name_raises(decorator, registry, kind):
    async def base(value):
        return value

    partial = functools.partial(base, 1)

    with pytest.raises(TypeError, match="explicit name"):
        decorator(partial)

    assert decorator("p")(partial) is partial
    assert registry.get("p") is partial


@pytest.mark.parametrize(("decorator", "registry", "kind"), PAIRS, ids=PAIR_IDS)
def test_decorator_with_invalid_argument_raises(decorator, registry, kind):
    with pytest.raises(TypeError):
        decorator(42)


# --- Exports (T19) ---


def test_new_names_are_exported():
    for name in [
        "task",
        "hook",
        "TaskRegistry",
        "HookRegistry",
        "UnregisteredTaskError",
    ]:
        assert hasattr(grafo, name)
        assert name in grafo.__all__
    for name in ["Chunk", "Node", "TreeExecutor"]:
        assert name in grafo.__all__
    assert grafo.UnregisteredTaskError is grafo.errors.UnregisteredTaskError
    assert issubclass(UnregisteredTaskError, Exception)


def test_importing_grafo_registers_nothing():
    code = (
        "import grafo; "
        "assert grafo.TaskRegistry._registry == {}; "
        "assert grafo.HookRegistry._registry == {}"
    )
    completed = subprocess.run(
        [sys.executable, "-c", code], check=False, capture_output=True, text=True
    )
    assert completed.returncode == 0, completed.stderr


# --- Review Focus ---


@pytest.mark.parametrize(("decorator", "registry", "kind"), PAIRS, ids=PAIR_IDS)
def test_async_generator_function_is_registered_unchanged(decorator, registry, kind):
    @decorator
    async def stream():
        yield 1

    assert inspect.isasyncgenfunction(stream)
    assert registry.get("stream") is stream


@pytest.mark.parametrize(("decorator", "registry", "kind"), PAIRS, ids=PAIR_IDS)
def test_decorating_same_function_twice_is_noop(decorator, registry, kind):
    async def fetch():
        return 1

    assert decorator(fetch) is fetch
    assert decorator(fetch) is fetch
    assert decorator()(fetch) is fetch
    assert registry.get("fetch") is fetch


@pytest.mark.parametrize(("decorator", "registry", "kind"), PAIRS, ids=PAIR_IDS)
def test_second_bare_lambda_clashes_on_lambda_name(decorator, registry, kind):
    first = decorator(lambda: 1)

    with pytest.raises(ValueError, match="'<lambda>'"):
        decorator(lambda: 2)

    assert registry.get("<lambda>") is first


@pytest.mark.parametrize(("decorator", "registry", "kind"), PAIRS, ids=PAIR_IDS)
def test_decorator_with_bytes_name_raises_and_stores_nothing(decorator, registry, kind):
    with pytest.raises(TypeError):
        decorator(b"fetch")

    with pytest.raises(UnregisteredTaskError):
        registry.get("fetch")


@pytest.mark.parametrize(("decorator", "registry", "kind"), PAIRS, ids=PAIR_IDS)
def test_explicit_name_after_bare_registration_raises(decorator, registry, kind):
    @decorator
    async def fetch():
        return 1

    with pytest.raises(ValueError) as excinfo:
        decorator("other")(fetch)

    assert "'fetch'" in str(excinfo.value)
    assert "'other'" in str(excinfo.value)
    assert registry.name_of(fetch) == "fetch"
    with pytest.raises(UnregisteredTaskError):
        registry.get("other")


# --- Runtime behavior unchanged (T20, integration) ---


@pytest.mark.asyncio
async def test_registered_coroutine_and_hook_run_like_unregistered():
    hook_calls = []

    async def produce(value: int) -> str:
        return f"got {value}"

    async def after(tag: str) -> None:
        hook_calls.append(tag)

    async def run_once(tag: str) -> list:
        node = Node(
            uuid=f"node-{tag}",
            coroutine=produce,
            kwargs={"value": 1},
            on_after_run=(after, {"tag": tag}),
        )
        results = await TreeExecutor(roots=[node]).run()
        return [result.output for result in results]

    plain = await run_once("plain")

    task(produce)
    hook(after)
    registered = await run_once("registered")

    assert plain == ["got 1"]
    assert registered == plain
    assert hook_calls == ["plain", "registered"]
