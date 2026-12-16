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
