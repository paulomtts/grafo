# Task and Hook Registries Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add `TaskRegistry`, `HookRegistry`, the `grafo.task` / `grafo.hook` decorators and `UnregisteredTaskError`, exported from the package root, without changing any run behavior.

**Architecture:** A new module `grafo/registry.py` holds a private base class `_BaseRegistry` with classmethods `register`/`get`/`name_of`/`clear`; `TaskRegistry` and `HookRegistry` subclass it and each defines its **own** class-level `_registry` dict and a `_kind` label (`"task"` / `"hook"`). The decorators share one helper that dispatches on the argument (`str` → named, callable → bare, `None` → empty call, else `TypeError`) and return the function unchanged. Nothing in `Node` or `TreeExecutor` reads the registries yet.

**Tech Stack:** Python >= 3.10 (stdlib only), pytest, pytest-asyncio, ruff, uv.

**Spec:** `docs/superpowers/specs/feat-task-and-hook-a3d85321.md` (copied in full below, before the tasks).

## Global Constraints

- No new runtime dependency: `pyproject.toml` keeps `dependencies = []`.
- The API only grows. Code that uses none of the new features behaves exactly as on 0.3.7; `run()` and `yielding()` keep their return types.
- Python >= 3.10 (`requires-python = ">=3.10"`).
- Export every new public name from `grafo/__init__.py`.
- Registry pattern: class-level `_registry` dict per subclass, classmethods `register`/`get`/`clear` (plus `name_of`).
- `UnregisteredTaskError` lives in `grafo/errors.py` and subclasses `Exception` directly.
- Do **not** modify `grafo/components.py` or `grafo/executor.py`.
- Gates: `uv run pytest -q tests/`, `uv run ruff check .`, `uv run ruff format --check .`. No type checker.
- Ruff in this environment enables `PLW1510`: every `subprocess.run` call needs an explicit `check=` argument.

## Review Focus

1. **Async generator functions (yielding nodes)** decorated with `@task`/`@hook` — expected: registered and still `inspect.isasyncgenfunction`. Pinned by `test_async_generator_function_is_registered_unchanged` (Task 1).
2. **The same function decorated twice** (e.g. a module body run again, or `@task` then `task()(fn)`) — expected: silent no-op, same object returned. Pinned by `test_decorating_same_function_twice_is_noop` (Task 1).
3. **Two bare lambdas** — both are named `'<lambda>'`; expected: the second raises a clear `ValueError` naming `'<lambda>'`, the first stays registered. Pinned by `test_second_bare_lambda_clashes_on_lambda_name` (Task 1).
4. **A non-`str`, non-callable name such as `b"fetch"`** — expected: `TypeError` at decoration, nothing stored. Pinned by `test_decorator_with_bytes_name_raises_and_stores_nothing` (Task 1).
5. **Explicit-name decoration of a function already registered bare** (`@task` then `task("other")(fn)`) — expected: `ValueError` naming both `'fetch'` and `'other'`, original name kept. Pinned by `test_explicit_name_after_bare_registration_raises` (Task 1).

Known, accepted by the spec (identity rule): a bound method (`obj.method`) is a new object on every attribute access, so `name_of(obj.method)` will not find a previously registered `obj.method`. Not tested; out of scope.

---

## The spec

# Spec: task and hook registries

- **Card:** a3d85321 — "feat: task and hook registries"
- **Parent card:** ca607e86 — "Registry and value encoding"
- **Milestone:** e0ae835d — "Durable runs: pause, resume and serializable runs"
- **Sibling card (blocked on this one):** 0ca09f7d — "feat: value encoding with node references and codec"
- **Date:** 2026-12-16

## Sources and inherited constraints

There is no parent spec file in the repository. The parent design lives in
the milestone and parent card descriptions and in the owner's design page
"Grafo durable runs" (Draft 12, 2026-12-16,
`https://claude.ai/artifact/JSsHDZZ8FP4Jr6CfanEY86`). Line numbers for the
design page refer to its saved HTML copy read for this spec (545 lines).

| # | Constraint | Source |
|---|---|---|
| C1 | Functions are saved by name in a registry, as in pygents: `@grafo.task("name")` for coroutines and `@grafo.hook("name")` for hooks. | Design page, Decisions **D2** (line 208) |
| C2 | New file `grafo/registry.py` with `TaskRegistry`, `HookRegistry` and the decorators `grafo.task` and `grafo.hook`. Pattern from `pygents/registry.py:20-91`: a class-level dict, an error when a name is registered twice, and `clear()` for tests. `Node(coroutine=...)` and hook tuples stay the same; the name is read from the function. | Design page, Card A build note 2 (line 369); Files table (line 445) |
| C3 | `UnregisteredTaskError` is the error for a name that is no longer registered (raised by `restore()` later). It lives in `grafo/errors.py`. | Design page **D9** (line 215); Files table, Errors row (line 448) |
| C4 | No new runtime dependency: `pyproject.toml` keeps `dependencies = []`. | Milestone e0ae835d and parent card ca607e86 descriptions ("Rules for every card") |
| C5 | The API only grows. Code that uses none of the new features behaves exactly as on 0.3.7; `run()` and `yielding()` keep their return types. | Same |
| C6 | Python >= 3.10 (`requires-python = ">=3.10"`). | Same; `pyproject.toml:22` |
| C7 | Export every new public name from `grafo/__init__.py`. | Same |
| C8 | Registry pattern: class-level `_registry` dict per subclass, classmethods `register`/`get`/`clear`. | Parent card ca607e86, pointing to `/home/mtts/Code/libs/pygents/pygents/registry.py:20-91` |

## Goal

Give Grafo two name registries — one for node coroutines ("tasks") and one
for hook callables — and two decorators that put functions into them. Later
cards use these registries to save a function as its name and to find the
function again from that name. This card adds the registries only: nothing
in `Node`, `TreeExecutor` or any run path reads them yet.

## Behavior

### Public names

After this card, all of these import from the package root:

```python
import grafo
from grafo import task, hook, TaskRegistry, HookRegistry, UnregisteredTaskError
```

`grafo.__all__` contains the existing `"Chunk"`, `"Node"`, `"TreeExecutor"`
plus `"HookRegistry"`, `"TaskRegistry"`, `"UnregisteredTaskError"`, `"hook"`,
`"task"`.

### The registries

`TaskRegistry` and `HookRegistry` are classes used through classmethods only;
they are not instantiated. Each has its **own** storage: registering in one
never makes a name visible in the other. The same function object may be
registered in both registries at once (under the same or different names).

Both registries expose exactly the same behavior:

| Call | Behavior |
|---|---|
| `register(name: str, fn: Callable) -> None` | Store `fn` under `name`. Rules below. |
| `get(name: str) -> Callable` | Return the object stored under `name`, the identical object (`is`). Unknown name → `UnregisteredTaskError`. |
| `name_of(fn: Callable) -> str` | Return the name under which this exact object (identity, not equality) is stored. Object not stored → `UnregisteredTaskError`. |
| `clear() -> None` | Remove every entry from that registry only. After `clear()`, `get` of a formerly registered name raises `UnregisteredTaskError`, and the name can be registered again with any object. Clearing one registry does not touch the other. |

**Register rules** (for one registry):

1. `name` not taken and `fn` not stored under any name → stored.
2. `name` already holds the identical object `fn` → no-op; no error, no
   change.
3. `name` already holds a different object → `ValueError`. The existing
   entry is unchanged. The message contains the name in `repr` form (for
   example `'fetch' is already registered`). Two functions that are equal in
   every other way but are different objects count as different.
4. `fn` is already stored under a **different** name → `ValueError`; nothing
   changes. The message contains both names. (This keeps `name_of`
   unambiguous: one object has at most one name per registry.)
5. `name` is not a `str`, or is the empty string → `TypeError` (not a str)
   or `ValueError` (empty); nothing is stored.

`UnregisteredTaskError` messages contain the requested name in `repr` form
(for `get`) or the function's `__qualname__`/`repr` (for `name_of`), and say
which registry was searched: the word `task` for `TaskRegistry`, `hook` for
`HookRegistry`. One error class serves both registries (card text).

### The decorators

`grafo.task` puts a function into `TaskRegistry`; `grafo.hook` puts it into
`HookRegistry`. Each supports three forms, and each form returns the
decorated function **unchanged** (the identical object; no wrapper, so
`inspect.iscoroutinefunction`, `__name__`, `__doc__` and signature are as
before):

| Form | Name used |
|---|---|
| `@grafo.task` (bare) | `fn.__name__` |
| `@grafo.task("name")` | `"name"` |
| `@grafo.task()` (empty call) | `fn.__name__` |

The same forms apply to `grafo.hook`. Calling the decorator function directly
(`grafo.task(fn)`, `grafo.task("name")(fn)`) behaves exactly like the
decorator syntax.

Errors from the decorators:

- All register rules above apply; a name clash raises `ValueError` at
  decoration time (module import time in normal use).
- Bare form on an object with no `__name__` (for example a
  `functools.partial`) → `TypeError` whose message says to pass an explicit
  name.
- `@grafo.task(x)` where `x` is neither a `str` nor callable (for example
  `@grafo.task(42)`) → `TypeError`.
- The decorators do **not** check that the function is async. `Node` already
  raises `NotAsyncCallableError` for that (`grafo/components.py`), and hook
  callables are not checked today either; this card does not add a check.

### Error class

`grafo/errors.py` gains:

```python
class UnregisteredTaskError(Exception):
    """
    Exception raised when a task or hook name (or function) is not found in its registry.
    """
```

It subclasses `Exception` directly, matching the other classes in that file.

### What does not change

- `Node(coroutine=...)`, `on_before_run`/`on_after_run`/`on_before_forward`
  tuples, `TreeExecutor` and every existing test behave exactly as on 0.3.7.
  An unregistered coroutine or hook still runs normally (C5).
- Importing `grafo` registers nothing; both registries start empty.
- `pyproject.toml` dependencies stay empty (C4).

## Error paths summary

| Situation | Result |
|---|---|
| `get("missing")` on either registry | `UnregisteredTaskError`, message names `'missing'` and `task`/`hook` |
| `name_of(fn)` for an unregistered `fn` | `UnregisteredTaskError` |
| Different object under a taken name | `ValueError`, registry unchanged |
| Same object under a second name | `ValueError`, registry unchanged |
| Same object, same name, again | no-op |
| Non-`str` name | `TypeError` |
| Empty-string name | `ValueError` |
| Bare decorator on an object without `__name__` | `TypeError` mentioning an explicit name |
| `@task(42)` | `TypeError` |

## Tests

All tests go in a new flat file `tests/test_registry.py` (pytest, module
docstring at top, `from grafo import ...`, matching existing `tests/`
conventions). An autouse fixture calls `TaskRegistry.clear()` and
`HookRegistry.clear()` before and after each test so registrations do not
leak between tests or into other test files.

**Tier: unit.** Every test below is a unit test: the registries are pure
in-memory class state with no I/O, no event loop and no executor. Nothing in
this card touches a run, so no integration test against `TreeExecutor` is
needed beyond the existing suite still passing (regression tier, below).

| # | Test | Proves |
|---|---|---|
| T1 | `@task` bare on an async def → `TaskRegistry.get(fn.__name__) is fn`; returned object `is` the original | bare form, name default, returns unchanged |
| T2 | `@task("custom")` → `get("custom") is fn`; `get(fn.__name__)` raises `UnregisteredTaskError` | explicit-name form |
| T3 | `@task()` → registered under `fn.__name__` | empty-call form |
| T4 | T1–T3 repeated for `@hook` against `HookRegistry` (parametrize over `(decorator, registry)` pairs) | hook decorator parity |
| T5 | Decorated function is still a coroutine function, same `__name__`, `__doc__` | no wrapping |
| T6 | `register("a", fn)` twice → no error, `get("a") is fn` | same-object no-op |
| T7 | `register("a", f1)` then `register("a", f2)` → `ValueError` containing `'a'`; `get("a") is f1` | different-object clash, state unchanged |
| T8 | Two separately defined functions with identical source under one name → `ValueError` | identity, not equality |
| T9 | `register("a", fn)` then `register("b", fn)` → `ValueError` naming both; `get("b")` raises `UnregisteredTaskError` | one name per object |
| T10 | `get("nope")` on each registry → `UnregisteredTaskError`; message contains `'nope'` and `task`/`hook` respectively | lookup error, both registries, one class |
| T11 | `name_of(fn)` returns the registered name (explicit and default) | reverse lookup |
| T12 | `name_of(unregistered_fn)` → `UnregisteredTaskError` | reverse lookup error |
| T13 | `clear()` empties the registry; afterwards the old name re-registers with a new object without error | clear semantics |
| T14 | Registering in `TaskRegistry` leaves `HookRegistry.get` raising; `TaskRegistry.clear()` leaves `HookRegistry` entries in place | separate storage |
| T15 | Same function registered via `@task` and `@hook` → both lookups return it | cross-registry allowed |
| T16 | `register(123, fn)` → `TypeError`; `register("", fn)` → `ValueError`; nothing stored | name validation |
| T17 | `task(functools.partial(f))` bare → `TypeError` mentioning a name; `task("p")(partial)` succeeds | no-`__name__` path |
| T18 | `task(42)` → `TypeError` | bad decorator argument |
| T19 | `import grafo` exposes `task`, `hook`, `TaskRegistry`, `HookRegistry`, `UnregisteredTaskError`, all listed in `grafo.__all__` | exports (C7) |
| T20 | A `Node` built from a registered coroutine runs through `TreeExecutor.run()` with the same output as an unregistered one | registration does not alter runtime behavior (C5). **Tier: integration** — it runs a real executor, cheap, in-process, using `pytest-asyncio` like `tests/test_executor.py` |

**Regression tier:** the whole existing suite (`uv run pytest -q tests/`)
passes unchanged, proving C5 for 0.3.7 behavior.

**Gates:** `uv run pytest -q tests/`, `uv run ruff check .`,
`uv run ruff format --check .`. There is no type checker configured.

## Files

- Create `grafo/registry.py` — `TaskRegistry`, `HookRegistry` (sharing a
  small base class, each with its own class-level dict), `task`, `hook`.
- Modify `grafo/errors.py` — append `UnregisteredTaskError`.
- Modify `grafo/__init__.py` — import and export the five new names.
- Create `tests/test_registry.py`.
- Do **not** modify `grafo/components.py` or `grafo/executor.py`.

## Out of scope

- **Value encoding** (`grafo/_internal/encoding.py`, `encode`/`decode`,
  `Codec`, `UnserializableValueError`, `$node`/`$codec` markers) — sibling
  card 0ca09f7d.
- **Using the registries** anywhere: `snapshot()`, `restore()`,
  `validate()`, `UnserializableNodeError`, `RunState`, `RunStatus`, `Pause`,
  `on_checkpoint` — later milestone cards.
- `unregister(name)`, listing helpers (`all()`, `definitions()`), global
  hooks, or any pygents registry feature beyond register/get/name_of/clear.
- Checking that registered tasks/hooks are async or have a given signature.
- Thread safety of registration (registration is expected at import time).
- Any change to `Node`, hook tuples or the executor; documentation pages in
  `docs/` (the design page says user-guide pages come later).
- Milestone-wide exclusions (C4/C5 sources): waiting nodes, a storage backend
  or RunStore, branch skipping or decision nodes, a `fail_fast` flag, a
  dry-run mode.

## Notes for the planner

- Each registry subclass must define its own `_registry: ClassVar[dict] = {}`;
  a dict defined only on the base would be shared between tasks and hooks
  (the pygents base at `registry.py:21` has this trap). `clear()` should
  rebind or empty the subclass's own dict.
- The decorator distinguishes its forms by checking `isinstance(arg, str)`
  first, then `callable(arg)`, then `arg is None` (empty call); anything else
  is the `TypeError` path.
- `name_of` compares by identity (`is`), not `==`.
- Suggested single task: the whole card is one small reviewable unit (error
  class + registry module + exports + tests). Splitting is optional.

---

## File Structure

| File | Change | Responsibility |
|---|---|---|
| `grafo/errors.py` | Modify (append at end, after `MismatchChunkType`, line 39) | `UnregisteredTaskError` |
| `grafo/registry.py` | Create | `_BaseRegistry`, `TaskRegistry`, `HookRegistry`, `task`, `hook` |
| `grafo/__init__.py` | Modify (whole file, 4 lines today) | Export the five new names |
| `tests/test_registry.py` | Create | Unit tests T1–T19 + Review Focus, integration test T20 |

The spec suggests one task: the whole card is one small reviewable unit. This plan follows it.

---

### Task 1: Registries, decorators, error class and exports

**Files:**
- Create: `tests/test_registry.py`
- Modify: `grafo/errors.py` (append after line 39)
- Create: `grafo/registry.py`
- Modify: `grafo/__init__.py:1-4`

**Interfaces:**
- Consumes: `grafo.Node(coroutine=..., uuid=..., kwargs=..., on_after_run=(callback, fixed_kwargs))` and `grafo.TreeExecutor(roots=[...]).run() -> list[Node]` (existing, unchanged; coroutines and hooks are called with keyword arguments only). `Node.output` property returns the coroutine's return value.
- Produces (later cards rely on these exact names):
  - `grafo.errors.UnregisteredTaskError(Exception)`
  - `grafo.registry.TaskRegistry` / `grafo.registry.HookRegistry`, classmethods:
    - `register(name: str, fn: Callable[..., Any]) -> None`
    - `get(name: str) -> Callable[..., Any]` (raises `UnregisteredTaskError`)
    - `name_of(fn: Callable[..., Any]) -> str` (identity lookup; raises `UnregisteredTaskError`)
    - `clear() -> None`
    - class attribute `_kind: str` = `"task"` / `"hook"`
  - `grafo.registry.task(arg=None)` / `grafo.registry.hook(arg=None)` — decorators, return the function unchanged.
  - All five public names importable from `grafo` and listed in `grafo.__all__`.

- [ ] **Step 1: Write the failing test file**

Create `tests/test_registry.py` with exactly this content:

```python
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
```

Notes for the engineer:
- `PAIRS` parametrizes most tests over both registries, so each rule is proven for `task`/`TaskRegistry` and for `hook`/`HookRegistry` (spec T4).
- The autouse fixture `clean_registries` clears both registries before and after every test so nothing leaks into other test files.
- `test_importing_grafo_registers_nothing` runs a fresh interpreter, because in-process state is already touched by other tests. Do not replace it with `importlib.reload` — reloading creates new class objects and desynchronises `grafo.TaskRegistry` from `grafo.registry.TaskRegistry`.

- [ ] **Step 2: Run the test file to verify it fails**

Run: `timeout 300 uv run pytest -q tests/test_registry.py`
Expected: FAIL — collection error `ImportError: cannot import name 'HookRegistry' from 'grafo'`.

- [ ] **Step 3: Add the error class**

Append to the end of `grafo/errors.py` (leave exactly two blank lines between `MismatchChunkType` and the new class; the block below omits them because `ruff format --check .` also formats code blocks inside the plan file):

```python
class UnregisteredTaskError(Exception):
    """
    Exception raised when a task or hook name (or function) is not found in its registry.
    """
```

- [ ] **Step 4: Create the registry module**

Create `grafo/registry.py` with exactly this content:

```python
"""
Name registries for node coroutines ("tasks") and hook callables.

Functions are stored by name so that later features can save a function as its
name and find the function again from that name.
"""

from collections.abc import Callable
from typing import Any, ClassVar

from .errors import UnregisteredTaskError


class _BaseRegistry:
    """
    Shared behavior for the name registries. Not meant to be instantiated.

    Every subclass MUST define its own `_registry` dict; a dict defined only
    here would be shared between all subclasses.
    """

    _registry: ClassVar[dict[str, Callable[..., Any]]]
    _kind: ClassVar[str]

    @classmethod
    def register(cls, name: str, fn: Callable[..., Any]) -> None:
        """
        Store `fn` under `name`.

        Registering the identical object under the same name again is a no-op.
        A different object under a taken name, or the same object under a
        second name, raises `ValueError` and leaves the registry unchanged.
        """
        if not isinstance(name, str):
            raise TypeError(
                f"{cls._kind} name must be a str, got {type(name).__name__}"
            )
        if not name:
            raise ValueError(f"{cls._kind} name must not be empty")
        if name in cls._registry:
            if cls._registry[name] is fn:
                return
            raise ValueError(
                f"{name!r} is already registered in the {cls._kind} registry"
            )
        for other_name, stored in cls._registry.items():
            if stored is fn:
                raise ValueError(
                    f"{fn!r} is already registered in the {cls._kind} registry "
                    f"as {other_name!r}; cannot also register it as {name!r}"
                )
        cls._registry[name] = fn

    @classmethod
    def get(cls, name: str) -> Callable[..., Any]:
        """
        Return the object stored under `name`.
        """
        if name not in cls._registry:
            raise UnregisteredTaskError(
                f"{name!r} is not registered in the {cls._kind} registry"
            )
        return cls._registry[name]

    @classmethod
    def name_of(cls, fn: Callable[..., Any]) -> str:
        """
        Return the name under which this exact object (by identity) is stored.
        """
        for name, stored in cls._registry.items():
            if stored is fn:
                return name
        label = getattr(fn, "__qualname__", None) or repr(fn)
        raise UnregisteredTaskError(
            f"{label} is not registered in the {cls._kind} registry"
        )

    @classmethod
    def clear(cls) -> None:
        """
        Remove every entry from this registry only.
        """
        cls._registry = {}


class TaskRegistry(_BaseRegistry):
    """
    Registry for node coroutines. Use through its classmethods; do not instantiate.
    """

    _registry: ClassVar[dict[str, Callable[..., Any]]] = {}
    _kind: ClassVar[str] = "task"


class HookRegistry(_BaseRegistry):
    """
    Registry for hook callables. Use through its classmethods; do not instantiate.
    """

    _registry: ClassVar[dict[str, Callable[..., Any]]] = {}
    _kind: ClassVar[str] = "hook"


def _register_by_own_name(
    registry: type[_BaseRegistry], fn: Callable[..., Any]
) -> Callable[..., Any]:
    name = getattr(fn, "__name__", None)
    if not isinstance(name, str):
        raise TypeError(
            f"{fn!r} has no __name__; pass an explicit name, "
            f"e.g. @grafo.{registry._kind}('name')"
        )
    registry.register(name, fn)
    return fn


def _decorator(registry: type[_BaseRegistry], arg: Any) -> Any:
    if isinstance(arg, str):
        name = arg

        def register_named(fn: Callable[..., Any]) -> Callable[..., Any]:
            registry.register(name, fn)
            return fn

        return register_named
    if callable(arg):
        return _register_by_own_name(registry, arg)
    if arg is None:

        def register_default(fn: Callable[..., Any]) -> Callable[..., Any]:
            return _register_by_own_name(registry, fn)

        return register_default
    raise TypeError(
        f"grafo.{registry._kind} expects a name (str) or a callable, "
        f"got {type(arg).__name__}"
    )


def task(arg: Any = None) -> Any:
    """
    Register a node coroutine in `TaskRegistry` and return it unchanged.

    Forms: `@task` (name is `fn.__name__`), `@task("name")`, `@task()`.
    """
    return _decorator(TaskRegistry, arg)


def hook(arg: Any = None) -> Any:
    """
    Register a hook callable in `HookRegistry` and return it unchanged.

    Forms: `@hook` (name is `fn.__name__`), `@hook("name")`, `@hook()`.
    """
    return _decorator(HookRegistry, arg)
```

Key points (do not change them):
- `TaskRegistry` and `HookRegistry` each define their own `_registry = {}`. The base class only *annotates* `_registry`; it has no value there, so the two can never share storage.
- `clear()` rebinds `cls._registry = {}` on the subclass it is called on, so `TaskRegistry.clear()` does not touch `HookRegistry`.
- `register` checks, in order: name is `str` (`TypeError`), name not empty (`ValueError`), name taken (same object → return; other object → `ValueError` with `repr(name)`), object stored under another name (`ValueError` naming both). Only then does it store. Every failure leaves the dict unchanged.
- `name_of` and the duplicate check compare with `is`, never `==`.
- `_decorator` checks `isinstance(arg, str)` first (a `str` is not callable, but keep the order), then `callable(arg)`, then `arg is None`; anything else is `TypeError`.

- [ ] **Step 5: Export the new names**

Replace the whole of `grafo/__init__.py` (today: `from .components import Chunk, Node`, `from .executor import TreeExecutor`, `__all__ = ["Chunk", "Node", "TreeExecutor"]`) with:

```python
from .components import Chunk, Node
from .errors import UnregisteredTaskError
from .executor import TreeExecutor
from .registry import HookRegistry, TaskRegistry, hook, task

__all__ = [
    "Chunk",
    "HookRegistry",
    "Node",
    "TaskRegistry",
    "TreeExecutor",
    "UnregisteredTaskError",
    "hook",
    "task",
]
```

- [ ] **Step 6: Run the new tests to verify they pass**

Run: `timeout 300 uv run pytest -q tests/test_registry.py`
Expected: PASS — `45 passed`.

- [ ] **Step 7: Run the full suite and the lint gates**

Run: `timeout 600 uv run pytest -q tests/`
Expected: PASS — `73 passed` (28 existing + 45 new; the existing 28 unchanged proves 0.3.7 behavior is kept).

Run: `uv run ruff check . && uv run ruff format --check .`
Expected: `All checks passed!` and `... files already formatted`. If `ruff format --check` reports a file, run `uv run ruff format <file>` and re-run both commands.

Run: `git diff --stat -- grafo/components.py grafo/executor.py pyproject.toml`
Expected: no output (these files must not change).

- [ ] **Step 8: Commit**

```bash
git add grafo/errors.py grafo/registry.py grafo/__init__.py tests/test_registry.py
git commit -m "feat: add task and hook registries with grafo.task/grafo.hook decorators"
```

---

## Spec coverage check

| Spec item | Where |
|---|---|
| Public names + `__all__` (C7) | Step 5; `test_new_names_are_exported` |
| Separate storage, cross-registry allowed | Step 4; `test_registries_have_separate_storage`, `test_same_function_can_be_task_and_hook` |
| `register` rules 1–5 | Step 4; T6 `test_register_same_object_same_name_is_noop`, T7 `..._different_object_under_taken_name_raises`, T8 `..._compares_identity_not_equality`, T9 `..._same_object_under_second_name_raises`, T16 `test_register_validates_name` |
| `get` / `name_of` errors name the key and `task`/`hook` | T10 `test_get_unknown_name_raises_with_name_and_kind`, T12 `test_name_of_unregistered_raises` |
| `name_of` | T11 `test_name_of_returns_registered_name` |
| `clear()` | T13 `test_clear_empties_registry_and_frees_names`, T14 |
| Three decorator forms, unchanged object | T1–T3 parametrized over both decorators (T4), T5 `test_decorator_does_not_wrap_function` |
| No-`__name__` path, bad argument | T17 `test_bare_decorator_on_object_without_name_raises`, T18 `test_decorator_with_invalid_argument_raises` |
| No async check added | Not checked anywhere in `registry.py` (lambdas register in the Review Focus test) |
| Error class in `errors.py`, subclasses `Exception` | Step 3; `test_new_names_are_exported` |
| Import registers nothing | `test_importing_grafo_registers_nothing` |
| Run behavior unchanged (C5) | T20 `test_registered_coroutine_and_hook_run_like_unregistered` (integration) + full existing suite (Step 7) |
| No new dependency (C4); components/executor untouched | Step 7 `git diff --stat` check |
<!-- task-pipeline: validated -->
