# `TreeExecutor.validate()` Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add `TreeExecutor.validate(codec=None)`, which checks the whole reachable tree and raises one `ValidationError` listing every problem that would make a checkpoint or a forward fail, and call it at the start of `run()`, `yielding()` and `resume()` when `on_checkpoint` is set.

**Architecture:** All production code is in `grafo/executor.py` and `grafo/errors.py`. The messages that `snapshot()` raises move into small error-building helpers (`_unregistered_task_error`, `_unregistered_hook_error`, `_duplicate_uuid_error`) and one output helper (`_output_of`), so `snapshot()` and the new check helpers (`_check_value`, `_check_hook`, `_check_forward`, `_check_node`) build the same exceptions. The check helpers append to a `problems` list instead of raising. `validate()` walks the tree breadth-first exactly like `snapshot()` and raises `ValidationError(problems=...)` at the end. Task 2 adds a three-line guard (`if self._on_checkpoint is not None: self.validate()`) to `run()`, `yielding()` and `resume()`.

**Tech Stack:** Python >= 3.10, stdlib only; pytest + pytest-asyncio (strict mode: every async test needs `@pytest.mark.asyncio`); ruff 0.17 (it also formats the `python` code blocks inside Markdown files); uv.

**Spec:** `docs/superpowers/specs/feat-ex-validate-2b0cecf5.md` (copied in full below, under "The spec", before the tasks).

## Global Constraints

- No new runtime dependency: `pyproject.toml` keeps `dependencies = []` (C3).
- Python >= 3.10, so no `ExceptionGroup` (C3). `ValidationError` subclasses plain `Exception`.
- The API only grows: `run()` and `yielding()` keep their return types; code without `on_checkpoint` behaves exactly as before this card (C3, R5).
- Export every new public name from `grafo/__init__.py`, in the import block and in `__all__`, kept alphabetical (C4, R1). The only new public name is `ValidationError`.
- `ValidationError.__init__(self, message: str, *, problems: list[Exception])`; `str(error)` is `f"Run {run_name!r} is not valid: {n} problem(s) found."` followed by `"\n- " + str(problem)` per problem (R1).
- `ForwardingOverrideError` and `ForwardingParameterError` get `__init__(self, message: str, *, node: str | None = None, slot: str | None = None)` (R2). `AutoForwardError` does not change.
- `validate()` is a plain (sync) method: it awaits nothing, takes no lock, changes nothing, never calls the clock or `on_checkpoint` (R3).
- `snapshot()`'s behavior and messages do not change (Out of scope). The helper refactor in Task 1 must keep every message byte-for-byte.
- No codec parameter on `TreeExecutor` or on the checkpoint's snapshot (C6). `run()`/`yielding()`/`resume()` call `self.validate()` with no codec.
- `restore()`, `snapshot()` and `stop_tree()` never call `validate()` (R5).
- New tests go in one new file, `tests/test_validate.py`, with a module docstring; helpers are **copied** into it, never imported from another test module; every `run()` / `resume()` / `yielding()` is wrapped in `asyncio.wait_for(..., timeout=3.0)` (spec Tests).
- Only one existing test changes: `tests/test_checkpoint.py::test_snapshot_failure_inside_checkpoint_fails_the_run` (C11). Every other existing test passes without edits.
- Gates (run under `timeout`): `timeout 300 uv run pytest -q tests/`, `uv run ruff check .`, `uv run ruff format --check .`. No type checker.
- Code blocks in this plan that show indented class members are marked `text`, not `python`, so `ruff format --check .` (which also formats `python` blocks in Markdown) leaves them alone (commits ec6682b, 4b6e945). Never run `ruff format` on this plan or the spec; run it only on `grafo/` and `tests/`.

## Review Focus

- **A lambda in kwargs that raises.** A person expects one `UnserializableValueError` for that slot, naming the lambda's exception, and every other slot and node still checked. Pinned by `test_lambda_that_raises_is_one_problem_and_the_rest_is_checked` (Task 1).
- **A lambda in kwargs that returns a `Node` not otherwise in the tree.** That node is visited and checked like any other, and the lambda is called once per `validate()` call. Pinned by `test_lambda_that_returns_a_node_visits_it_once_per_call` (Task 1).
- **A cycle (`a -> b -> a`).** Each node is visited once; `validate()` terminates and reports a problem of `a` once. Pinned by `test_cycle_is_visited_once` (Task 1).
- **`validate()` called from inside a running node.** No deadlock, no change to the run (no lock, no await). Pinned by `test_validate_inside_a_running_node_changes_nothing` (Task 1).
- **A tree with no roots and `on_checkpoint` set.** `validate()` finds nothing and `run()` fails afterwards with the same `ValueError` as without the hook; status stays CREATED. Pinned by `test_no_roots_fails_as_before_with_on_checkpoint` (Task 2).

## Notes for the implementer

- Run everything from the repository root with `uv run` (it uses the project's locked dev dependencies).
- `grafo/executor.py` holds module-level helpers (`_save_value`, `_save_hook`, `_save_node`, ...) above the `TreeExecutor` class. `snapshot()` walks the tree breadth-first from `self._roots`; each visited node's children and every `Node` met while encoding its values (collected in `found`) are queued after it. `validate()` mirrors that walk.
- `encode()` (`grafo/_internal/encoding.py`) appends each `Node` it meets to `found` as it goes, so when it raises part-way, the nodes met before the failing path are already in `found`. `_check_value()` relies on this.
- `encode()` calls a lambda found in a value once and encodes its result (D5). So `validate()` calls each lambda once per call, like `snapshot()`.
- `Node.connect()` resolves `Node.AUTO` at connect time and stores the resolved name in `parent._forward_map[child.uuid] = (name, hook_or_None)`. A failing `AUTO` raises `AutoForwardError` **after** the child was appended to `children`, and stores no forward.
- `Node._validate_forward_param_name(name)` raises `ForwardingParameterError` when the coroutine has no parameter `name` and no `**kwargs`.
- `AutoForwardError`, `ForwardingOverrideError` and `ForwardingParameterError` are **not** exported from `grafo`; tests import them from `grafo.errors`.
- `ex.events` returns a copy; inside the class read `self._events`.
- `TreeExecutor.restore()` looks up every task in `TaskRegistry` while it builds the nodes; clearing the registry **after** `restore()` leaves the nodes holding a coroutine that is no longer registered (Task 2's crash-save test uses this).
- The 4 tests in `tests/test_timeout_warning.py` need pytest's logging plugin (`caplog`); never pass `-p no:logging` when you run the whole suite.
- The spec file now has a `<!-- fmt:off -->` line before its R1 code block (that block is a class stub that `ruff format --check .` would otherwise reject). Leave it.

## The spec

# Spec: `TreeExecutor.validate()`

- **Card:** 2b0cecf5 — "feat: ex.validate()"
- **Parent card:** 85e962ac — "Checkpoint and validate"
- **Milestone:** e0ae835d — "Durable runs: pause, resume and serializable runs"
- **Builds on (done on this branch):** f2807659 (`on_checkpoint`, commits c9efd3c, a0681db, 6d85f6f, 4f69fce), d05b2713 (`snapshot()`), aac08319 (`restore()`), 75f62d6f (`resume()`), 0ca09f7d (value encoding), a3d85321 (registries)
- **Date:** 2026-12-16
- **Kind:** new feature, additive. One new public method (`TreeExecutor.validate()`), one new public exception (`ValidationError`), optional keyword-only `node`/`slot` attributes on two existing forwarding errors, and a check at the start of `run()`, `yielding()` and `resume()` that runs **only** when `on_checkpoint` is set.

## Sources and inherited constraints

There is no parent spec file in the repository. The parent design is the
owner's design page "Grafo durable runs" (Draft 12, 2026-12-16,
`https://claude.ai/artifact/JSsHDZZ8FP4Jr6CfanEY86`). Line numbers below refer
to the saved HTML copy of Draft 12 with **545 lines**, the same copy that
`feat-on-checkpoint-hook-f2807659.md` cites. Sibling spec line numbers refer to
files in `docs/superpowers/specs/` on this branch; code line numbers refer to
`grafo/` at commit 4f69fce.

| # | Constraint | Source |
|---|---|---|
| C1 | No dry-run mode. Grafo checks the tree before any side effect with `ex.validate()`, which `run()` also calls at the start when `on_checkpoint` is set. It checks that every coroutine and hook is registered, that every kwarg can be encoded, and that every forward target is valid (`Node.AUTO` resolves, no parameter name clashes). It raises **one** error listing **every** problem, before any node runs. | **D21** (design line 237); milestone story 85e962ac text; card text |
| C2 | Design file table: `validate()` lists an unregistered coroutine, an unregistered hook and a value that cannot be encoded, before any node runs. | Design "Tests" row (line 450) |
| C3 | The API only grows: `run()` and `yielding()` keep their return types; code that uses none of the new features (no `on_checkpoint`) behaves exactly as on 0.3.7. No new runtime dependency (`dependencies = []`). Python >= 3.10 (so no `ExceptionGroup`). | **D3** (line 209); story 85e962ac "Rules for every card"; `feat-on-checkpoint-hook-f2807659.md` C10 (line 31) |
| C4 | Export every new public name from `grafo/__init__.py`. | Story 85e962ac text; design table row "Exports" (line 449) |
| C5 | `snapshot()` raises `UnserializableNodeError` for an unregistered coroutine or hook (or two nodes sharing a uuid) and `UnserializableValueError` for a value that cannot be encoded, naming the node and the slot. | Design card A note 6 (line 372); `grafo/executor.py:560-612`, `:49-136` |
| C6 | The hook receives `ex.snapshot()` **with no codec**; the executor has no `codec` parameter. Adding one is out of scope. | `feat-on-checkpoint-hook-f2807659.md` open point "Codec" (lines 64-67), R2 (line 127), Out of scope (line 326) |
| C7 | A lambda in kwargs is called once at save time (encoding). | **D5** (line 211); `grafo/_internal/encoding.py:82-97` |
| C8 | Hooks rewire the tree from real outputs (connect/disconnect/redirect), so no check before the run can see the path the run takes. | **D21** (line 237); **D11**; F4 (design "Read first") |
| C9 | `resume()` checks its status first and, on a `RunStatusError` or a clock error, changes nothing. A restored `running` state can be resumed once (`_restored_running`). | `feat-on-checkpoint-hook-f2807659.md` R8 (lines 211-229); `grafo/executor.py:984-996` |
| C10 | A `resume()` clears, before a ready node that ran before is queued, the values it forwarded into its children (`_clear_forwarded`). | `feat-derived-readiness-75f62d6f.md`; `grafo/executor.py:362-371`, `:1009-1011` |
| C11 | Until this card, an unregistered task with `on_checkpoint` set fails the run at the first checkpoint (on_checkpoint test T12). This card replaces that behavior. | `feat-on-checkpoint-hook-f2807659.md` Out of scope (lines 323-325) |

**Open points the card leaves, and how this spec settles them.** Each is
**flagged for the card author**.

- **"The configured codec".** No codec is configured anywhere (C6).
  `validate()` takes an optional keyword `codec=None`, the same as
  `snapshot(codec=None)`. `run()`/`yielding()`/`resume()` call it with no
  codec, which is the codec the checkpoint's `snapshot()` uses, so the check
  matches the save that it protects.
- **"`Node.AUTO` does not resolve".** `Node.connect()` resolves `Node.AUTO` at
  connect time and stores the resolved name (`grafo/components.py:273-274`,
  `:294-297`); an unresolvable `AUTO` raises `AutoForwardError` from
  `connect()` and no edge is stored. So a stored tree never holds an
  unresolved `AUTO`, and `validate()` cannot find one. What `validate()` does
  check for every stored forward target, including one that came from `AUTO`,
  is that the name still works: it does not clash with a kwarg of the child
  (kwargs can be added after `connect()`), and the child's coroutine still
  accepts it. A `connect(…, forward=Node.AUTO)` made by a hook during the run
  is outside what any check before the run can see (C8).
- **What a "problem" is.** Each problem is the exception object that the
  failing operation would raise, with `node` and `slot` attributes: an
  `UnserializableNodeError`, an `UnserializableValueError`, a
  `ForwardingOverrideError` or a `ForwardingParameterError`.
  `ValidationError.problems` is that list. `ForwardingOverrideError` and
  `ForwardingParameterError` gain optional keyword-only `node`/`slot`
  arguments (default `None`), so every existing `raise` keeps working.
  `AutoForwardError` is not changed: `validate()` never reports it (an
  unresolvable `AUTO` fails in `connect()`).
- **Node outputs.** The card names kwargs and hook kwargs. `validate()` also
  checks each node's saved output (slot `output`), because the checkpoint's
  `snapshot()` saves it and the whole point is that the save cannot fail
  halfway (C1). Before the first run every output is `None`; the check
  matters on `resume()`. In one sentence: **`validate(codec)` raises exactly
  when `snapshot(codec)` would raise at that moment, or a stored forward
  target is invalid, and it reports all such problems at once.**
- **Name clash on `resume()`.** After a parent finished, the child's kwargs
  legitimately hold the value that parent forwarded (C10). That is not a
  clash. A forward edge is checked for a name clash only when its parent has
  **no** `node_started` event in this executor's event log. A parent that
  ran before either will not run again (its value stays, correctly), or is
  ready and `resume()` clears its value before queuing it (C10), or runs again
  in a cycle (a run-time condition, C8).
- **Order on `resume()`.** The status check comes first (a wrong status still
  raises `RunStatusError`, not `ValidationError`); then `validate()`; then
  the clock read. A failed validation leaves `_restored_running` set, so the
  host can fix the problem and call `resume()` again.
- **Sync.** `validate()` is a plain method (like `snapshot()`): nothing in it
  awaits.

## Goal

A host that sets `on_checkpoint` learns about every problem that would make
a checkpoint fail, or a forward fail, before the first node starts: one
`ValidationError` lists them all. A host can also call `ex.validate()` itself
at any time.

## Required behavior

### R1: `ValidationError`

New in `grafo/errors.py`, exported from `grafo` (in the import block and in
`__all__`, kept alphabetical):

<!-- fmt:off -->
```python
class ValidationError(Exception):
    def __init__(self, message: str, *, problems: list[Exception]) -> None: ...
    problems: list[Exception]
```

- `problems` holds every problem found, in the order of R4, at least one.
  Each item has a `node` attribute (a uuid string) and a `slot` attribute (a
  string).
- `str(error)` is
  `f"Run {run_name!r} is not valid: {n} problem(s) found."` followed by one
  line per problem, `"\n- " + str(problem)`, in the same order. `run_name` is
  `ex.name`.
- Docstring states what `problems` holds.

### R2: `node` and `slot` on the forwarding errors

`ForwardingOverrideError` and `ForwardingParameterError`
get `__init__(self, message: str, *, node: str | None = None, slot: str | None = None)`
storing `self.node` and `self.slot`. Existing call sites (positional message
only) are unchanged and get `None` for both. Docstrings say when they are set.

### R3: `TreeExecutor.validate(codec=None) -> None`

```python
def validate(self, codec: Codec | None = None) -> None
```

- Returns `None` when there is no problem; otherwise raises one
  `ValidationError` (R1) after checking the **whole** reachable tree: it
  never stops at the first problem.
- Reachable tree: the same nodes `snapshot()` saves — every root, every child
  of a visited node, every `Node` found while encoding a visited node's
  kwargs, output or hook kwargs; visited breadth-first in the same order as
  `snapshot()` (`grafo/executor.py:575-596`); each node visited once.
- It changes nothing: no node attribute, no status, no event, no error in
  `ex.errors`, no queue entry, no worker. It does not call the clock. It does
  not call `on_checkpoint`. It works in every status, also while a run is in
  progress.
- Side effect it shares with `snapshot()` (C7): each lambda in a visited
  node's kwargs or hook kwargs is called once per `validate()` call. The
  docstring says so.
- `Raises:` in the docstring: `ValidationError` with every problem.

### R4: the checks, per visited node, in this order

`uuid` below is the visited node's uuid; for edge checks the problem's `node`
is the **parent**'s uuid.

| # | Check | Problem raised into the list | `node` / `slot` |
|---|---|---|---|
| 1 | A different `Node` object with the same uuid was already visited | `UnserializableNodeError`, same message as `snapshot()` (`executor.py:580-586`); the node is then not checked further | `uuid` / `"uuid"` |
| 2 | `TaskRegistry.name_of(node.coroutine)` fails | `UnserializableNodeError`, same message as `_save_node` (`executor.py:104-110`) | `uuid` / `"coroutine"` |
| 3 | `node.kwargs` cannot be encoded with `codec` | `UnserializableValueError`, same message, `path` and attributes as `_save_value` | `uuid` / `"kwargs"` |
| 4 | the node's output (`_aggregated_output` for an async generator coroutine, else `_output`) cannot be encoded | `UnserializableValueError` | `uuid` / `"output"` |
| 5 | for each of `on_connect`, `on_disconnect`, `on_before_run`, `on_after_run` that is set: the callback is not in `HookRegistry` | `UnserializableNodeError`, same message as `_save_hook` | `uuid` / slot name |
| 6 | the same hook's fixed kwargs (`{}` when `None`) cannot be encoded | `UnserializableValueError` | `uuid` / `"<slot>.kwargs"` |
| 7 | for each child in `node.children` order, with an entry in `node._forward_map`: the `on_before_forward` callback (when set) is not registered | `UnserializableNodeError` | `uuid` / `f"on_before_forward[{child.uuid!r}]"` |
| 8 | its fixed kwargs cannot be encoded | `UnserializableValueError` | `uuid` / `f"on_before_forward[{child.uuid!r}].kwargs"` |
| 9 | the forward name is already a key of `child.kwargs`, and the parent has no `node_started` event in `ex.events` | `ForwardingOverrideError(f"Cannot run node {uuid!r}, forward[{child.uuid!r}]: node {child.uuid!r} already has a kwarg {name!r}, so the forwarded output would override it.")` | `uuid` / `f"forward[{child.uuid!r}]"` |
| 10 | the child's coroutine has no parameter of that name and no `**kwargs` (`child._validate_forward_param_name` raises) | `ForwardingParameterError(f"Cannot run node {uuid!r}, forward[{child.uuid!r}]: {label} of node {child.uuid!r} has no parameter {name!r}.")` where `label` is the coroutine's `__qualname__` | `uuid` / `f"forward[{child.uuid!r}]"` |

- Checks 5 and 6 (and 7 and 8) are independent: an unregistered hook whose
  kwargs also cannot be encoded gives two problems.
- One value that cannot be encoded gives one problem for its slot (the first
  failing path inside it, as `encode()` reports); other slots are still
  checked.
- Nodes met inside a slot's value before the failing path are still visited.
- A `_forward_map` entry whose child is no longer in `children` is ignored
  (as `snapshot()` ignores it).
- Checks 9 and 10 report the exceptions the run would raise; each problem's
  `__cause__` may be `None`.

### R5: automatic call from `run()`, `yielding()` and `resume()`

Only when the executor's `on_checkpoint` is not `None`:

- **`run()`:** `self.validate()` (no codec) is the first thing it does, before
  the root levels are read, before the clock is read, before any root is
  queued and before any worker exists. On `ValidationError` it propagates out
  of `run()`.
- **`yielding()`:** the same, as the first statement of the generator body:
  the `ValidationError` propagates from the first `__anext__()` (or `async for`).
- **`resume()`:** after the status check (a status that cannot be resumed
  still raises `RunStatusError` first) and before the clock read
  (`self._now()`), so before `_restored_running` is cleared.

When validation fails, nothing changes (the same "nothing changes on failure"
rule as the clock reads, `executor.py:931-933`, `:993-995`):

- `ex.status` is unchanged (CREATED for a new run; FAILED, PAUSED or RUNNING
  for a restored crash save on `resume()`);
- `ex.events`, `ex.errors` and every node's `status`, `runs`, `kwargs` and
  output are unchanged; no node coroutine and no node hook is called;
- the clock is not called and `on_checkpoint` is not called;
- the same executor can be run (or resumed) again after the problem is
  fixed, and then behaves as if the failed call had never happened.

When `on_checkpoint` is `None`, `run()`, `yielding()` and `resume()` never
call `validate()` and behave exactly as before this card (C3).

`restore()`, `snapshot()` and `stop_tree()` never call `validate()`.

### R6: limits (documented in the `validate()` docstring)

`validate()` checks the tree as it is when called. It cannot see what the run
will produce (C8): an output that cannot be encoded, a hook that connects a
node with an unregistered coroutine, or a hook that connects with
`Node.AUTO` that does not resolve. Those still fail the run at the checkpoint
or at the forward, as before this card (on_checkpoint spec R6).

## Error paths (summary)

| Condition | Result |
|---|---|
| `validate()` on a valid tree | returns `None`, changes nothing |
| One or more problems (R4) | one `ValidationError`; `problems` lists all, in R4 order |
| `run()` / `yielding()` with `on_checkpoint` and a problem | `ValidationError` before any node starts; nothing changes (R5) |
| `resume()` with a status that cannot be resumed and a problem | `RunStatusError` (status check first) |
| `resume()` with `on_checkpoint`, a resumable status and a problem | `ValidationError`; status, events, `_restored_running` unchanged |
| Any of the above without `on_checkpoint` | no validation; behavior as on 0.3.7 / before this card |
| Child kwarg equals a forward name of a parent that already ran | not a problem (R4 check 9) |
| Output that cannot be encoded produced during the run | not seen by `validate()`; fails at the checkpoint (R6) |

## Tests

One new file, `tests/test_validate.py`, with a module docstring. Same style as
`tests/test_checkpoint.py`: copy (do not import from another test module) the
helpers it needs (`START`, `TickClock`/a counting clock, the autouse
`clean_registries` fixture, `registered_task`, a `registered_hook(name)` that
registers a no-op async hook); async tests use `@pytest.mark.asyncio` and wrap
every `run()`/`resume()`/`yielding()` in `asyncio.wait_for(..., timeout=3.0)`.
Import public names from `grafo`. Hooks are attached as
`(callback, kwargs)` tuples; graphs are built with `await parent.connect(...)`.

**Tiers.**

- **unit** (plain `def`, or `async def` only to call `connect()`, no run):
  every test of `validate()` itself (T1-T12) and of the error classes
  (T13-T14). `validate()` is a pure, synchronous read of the graph; no worker
  or event loop run is needed to prove what it reports.
- **integration (in-process)** (`@pytest.mark.asyncio`, a real run): the
  tests of R5 (T15-T21). Only a real `run()`/`yielding()`/`resume()` proves
  that no node starts, no worker is made and nothing changes. grafo has no
  I/O or process boundary, so no higher tier applies.

| # | Tier | Test | Proves |
|---|---|---|---|
| T1 | unit | `test_valid_tree_passes_and_changes_nothing` | R3: a chain `a → b` (forward `"x"`, all registered, a registered hook with JSON kwargs) → `validate()` returns `None`; status CREATED, `events == []`, `errors == []`, node `runs` and kwargs unchanged; a counting clock was not called. |
| T2 | unit | `test_unregistered_coroutine` | R4.2: one problem, `UnserializableNodeError`, `node == "a"`, `slot == "coroutine"`; message names `@grafo.task`. |
| T3 | unit | `test_unregistered_node_hook` | R4.5: unregistered `on_after_run` → `UnserializableNodeError`, slot `"on_after_run"`. |
| T4 | unit | `test_unregistered_forward_hook` | R4.7: `connect(b, forward="x", on_before_forward=unregistered)` → problem on node `"a"`, slot `"on_before_forward['b']"`. |
| T5 | unit | `test_kwarg_that_cannot_be_encoded` | R4.3: `kwargs={"x": object()}` → `UnserializableValueError`, node `"a"`, slot `"kwargs"`, `path` names `x`. With a `Codec` that encodes that type, `validate(codec=codec)` passes and `validate()` does not (C6). |
| T6 | unit | `test_hook_kwarg_that_cannot_be_encoded` | R4.6, R4.8: registered `on_before_run` with kwargs `{"v": object()}` → slot `"on_before_run.kwargs"`; same for a forward hook → slot `"on_before_forward['b'].kwargs"`. |
| T7 | unit | `test_unregistered_hook_with_bad_kwargs_gives_two_problems` | R4: checks 5 and 6 are independent → two problems, slots `"on_after_run"` and `"on_after_run.kwargs"`. |
| T8 | unit | `test_forward_name_clash` | R4.9: `a.connect(b, forward="x")`, then `b.kwargs["x"] = 1` → `ForwardingOverrideError`, `node == "a"`, `slot == "forward['b']"`. |
| T9 | unit | `test_auto_forward_name_clash_after_connect` | Card "AUTO" case, R4.9: `connect(b, forward=Node.AUTO)` resolves to `"x"` (b's only free parameter); then `b.kwargs["x"] = 1` → `ForwardingOverrideError`. Also: `connect(..., forward=Node.AUTO)` to a child with two free parameters raises `AutoForwardError` from `connect()` and stores no forward, so `validate()` reports nothing for it. |
| T10 | unit | `test_forward_to_unknown_parameter` | R4.10: connect with `forward="x"` to a child whose coroutine accepts `x`, then set `b.coroutine` to a registered coroutine with no `x` and no `**kwargs` → `ForwardingParameterError`, slot `"forward['b']"`. A child with `**kwargs` gives no problem. |
| T11 | unit | `test_many_problems_in_one_error` | R1, R3, R4: tree `r → a`, `r → b` (forward) with: `a` unregistered, `a.kwargs` holding `object()`, `b` with an unregistered `on_before_run`, a clash on `r → b`, and a node referenced only from `r.kwargs` (`{"other": c}`) whose coroutine is unregistered. → one `ValidationError` with all 5 problems in R4 order (`[(p.node, p.slot) for p in err.problems]` compared to the exact list); `str(err)` starts with `"Run 'run-x' is not valid: 5 problem(s) found."` and contains each problem's message on its own `- ` line. |
| T12 | unit | `test_duplicate_uuid_and_ran_parent` | R4.1: two different nodes with uuid `"d"` → one `UnserializableNodeError` slot `"uuid"`. R4.9 exception: a parent with a `node_started` event in the log (executor built with `TreeExecutor.restore()` from a state whose log has `a`'s `node_started`/`node_finished` and whose `b.kwargs` holds the forwarded `x`) → no clash problem. |
| T13 | unit | `test_validation_error_is_exported` | R1, C4: `from grafo import ValidationError`; `"ValidationError" in grafo.__all__`; `ValidationError("m", problems=[e]).problems == [e]`. |
| T14 | unit | `test_forwarding_errors_keep_old_signature` | R2: `ForwardingOverrideError("m")` and `ForwardingParameterError("m")` work and have `node is None`, `slot is None`; with `node="a", slot="s"` they store them. |
| T15 | integration | `test_run_validates_before_any_node_starts` | Card test, R5: tree `a → b` with `b` unregistered, a counting clock, `on_checkpoint=recorder`. `await run()` raises `ValidationError` naming `b`; `a.runs == 0`, `a.status is NodeStatus.PENDING`, `ex.status is RunStatus.CREATED`, `ex.events == []`, `ex.errors == []`, clock calls == 0, recorder calls == 0, `a`'s coroutine never called. Then register `b`'s coroutine and `run()` again → COMPLETED; events start with `run_started` (seq 1). |
| T16 | integration | `test_yielding_validates_before_any_node_starts` | R5: same tree; the first `__anext__()` of `ex.yielding()` raises `ValidationError`; the same "nothing changed" assertions. |
| T17 | integration | `test_resume_validates_before_anything_changes` | R5: a FAILED run (`on_checkpoint=recorder`, chain `a → b`, `b` raises on its first call). Then set `b.kwargs["bad"] = object()`. `resume()` raises `ValidationError` (slot `"kwargs"` of `b`); status still FAILED; `events`, `errors` and recorder calls unchanged; clock calls unchanged. Remove the bad kwarg → `resume()` completes. |
| T18 | integration | `test_resume_of_crash_save_validates_and_can_retry` | R5, C9: a restored `running` state (built as in `tests/test_checkpoint.py` crash tests); after `restore()`, clear `TaskRegistry` so a ready node's coroutine is no longer registered. `resume()` raises `ValidationError`; status still RUNNING; events unchanged. Re-register → `resume()` completes (proves `_restored_running` was not cleared). |
| T19 | integration | `test_resume_status_check_comes_first` | R5: a COMPLETED executor with `on_checkpoint` and an invalid tree → `resume()` raises `RunStatusError`, not `ValidationError`. |
| T20 | integration | `test_no_validation_without_on_checkpoint` | R5, C3: the same invalid tree as T15 with no `on_checkpoint` → `run()` raises nothing and ends COMPLETED (unregistered tasks run as on 0.3.7). |
| T21 | integration | `test_validate_after_a_run_checks_outputs` | R4.4, R6: a node with no `on_checkpoint` whose coroutine returns `object()`; after `run()`, `ex.validate()` reports slot `"output"` of that node. |

**Changed existing test (C11).**
`tests/test_checkpoint.py::test_snapshot_failure_inside_checkpoint_fails_the_run`
uses an unregistered coroutine, which `run()` now rejects up front. Change it
so the snapshot failure still happens inside a checkpoint: the node's
coroutine is registered and **returns `object()`** (an output that cannot be
encoded, which `validate()` cannot see before the run, R6). Expected:
`ex.status is FAILED`, `recorder.calls == []`, two errors, all
`UnserializableValueError` with `slot == "output"`, events
`run_started, node_started, node_finished, failed`. Its docstring/comment
says why it does not use an unregistered task any more. Every other existing
test must pass without edits.

Verification gates (run under `timeout`, e.g. `timeout 300 uv run pytest -q tests/`):
`uv run pytest -q tests/`, `uv run ruff check .`, `uv run ruff format --check .`.
No type checker is configured.

## Files

- Modify: `grafo/errors.py` — `ValidationError` (R1); optional
  `node`/`slot` on `ForwardingOverrideError` and `ForwardingParameterError`
  (R2).
- Modify: `grafo/__init__.py` — import and export `ValidationError`.
- Modify: `grafo/executor.py` — `validate()` (R3, R4) with small per-slot
  check helpers beside `_save_value`/`_save_hook`/`_save_node` (reuse their
  messages; each check appends to a problem list instead of raising); the
  calls from `run()`, `yielding()` and `resume()` (R5); docstrings of
  `validate()` (R3, R6) and of `run()`/`yielding()`/`resume()` (`Raises:
  ValidationError` when `on_checkpoint` is set); class docstring
  `on_checkpoint` entry mentions the check.
- Create: `tests/test_validate.py` — T1-T21.
- Modify: `tests/test_checkpoint.py` — the one test named above.

## Out of scope

- A `codec` parameter on `TreeExecutor` or on `on_checkpoint`'s snapshot (C6).
- A dry-run mode, or predicting what hooks will connect during the run (C8,
  story text).
- Calling `validate()` from `restore()` (restore already raises
  `UnregisteredTaskError` for unknown names, D9) or from `snapshot()`.
- Changing `snapshot()`'s first-error behavior or its messages.
- Checks the card does not name: node `timeout`, chunk types, cycles,
  unreachable nodes.
- `pause()`, `Pause`, PAUSED/PAUSING (cards 154e564e, e62ad122). R5 applies
  unchanged to resuming a PAUSED run once they exist.
- User-guide and API-reference pages (card c37b1491).

## Handoff to planner

Two tasks:

1. **`ValidationError` and `validate()`** — `grafo/errors.py` (R1, R2),
   `grafo/__init__.py`, `validate()` and its check helpers in
   `grafo/executor.py` (R3, R4, R6 docstring). Tests T1-T14, T21.
2. **Automatic check** — calls in `run()`, `yielding()`, `resume()` (R5),
   their docstrings, and the change to
   `tests/test_checkpoint.py::test_snapshot_failure_inside_checkpoint_fails_the_run`
   (it fails as soon as R5 lands, so it changes in this task). Tests T15-T20.

Keep `ruff format` off plan code snippets shown indented inside list items
(commits ec6682b, 4b6e945).

Review Focus candidates (inputs the tests above do not fully pin):

- A lambda in kwargs that raises: one `UnserializableValueError` problem for
  that slot, and the other slots and nodes are still checked.
- A lambda in kwargs that returns a `Node` not otherwise in the tree: that
  node is visited and checked like any other.
- A cycle (`a → b → a`): each node is visited once; `validate()` terminates.
- `validate()` called from inside a running node or hook: no deadlock, no
  change to the run (it takes no lock and awaits nothing).
- A tree with no roots and `on_checkpoint` set: `validate()` finds nothing and
  `run()` fails afterwards exactly as it does today.

---

## File structure

| File | Change | Responsibility |
|---|---|---|
| `grafo/errors.py` | Modify | `ValidationError` (R1); optional keyword-only `node`/`slot` on `ForwardingOverrideError` and `ForwardingParameterError` (R2). |
| `grafo/__init__.py` | Modify | Import and export `ValidationError` (C4). |
| `grafo/executor.py` | Modify | Task 1: error-building helpers shared by `snapshot()` and the checks; `_check_value`, `_check_hook`, `_check_forward`, `_check_node`; `TreeExecutor.validate()` (R3, R4, R6). Task 2: the guarded call at the start of `run()`, `yielding()`, `resume()` and their docstrings, plus the class docstring's `on_checkpoint` entry (R5). |
| `tests/test_validate.py` | Create | Task 1: T1-T14, T21 and four Review Focus tests. Task 2 appends T15-T20 and the fifth Review Focus test. |
| `tests/test_checkpoint.py` | Modify (Task 2) | `test_snapshot_failure_inside_checkpoint_fails_the_run` uses an output that cannot be encoded instead of an unregistered task (C11). |

---

### Task 1: `ValidationError` and `TreeExecutor.validate()`

Covers R1, R2, R3, R4, R6 and tests T1-T14, T21, plus four Review Focus tests.

**Files:**
- Create: `tests/test_validate.py`
- Modify: `grafo/errors.py:19-28` (the two forwarding errors) and the end of the file
- Modify: `grafo/__init__.py:3-10` and `:24-47` (import block and `__all__`)
- Modify: `grafo/executor.py:18-24` (imports), `:44-64` (new helpers before `_save_value`), `:80-90` (`_save_hook`), `:102-117` (`_save_node`), `:155` (new check helpers before `_save_error`), `:584-593` (`snapshot()` duplicate check), `:612-613` (new `validate()` before `restore()`)

**Interfaces:**
- Consumes: `_save_value(uuid, slot, value, codec, found) -> Any` (raises `UnserializableValueError` with `node`/`slot`), `_label(fn) -> str`, `_NODE_HOOK_SLOTS`, `TaskRegistry.name_of(fn)`, `HookRegistry.name_of(fn)` (raise `UnregisteredTaskError`), `Node._validate_forward_param_name(name)`, `Node._forward_map: dict[str, tuple[str, tuple[callback, dict | None] | None]]`.
- Produces:
  - `grafo.ValidationError(message: str, *, problems: list[Exception])` with attribute `problems`.
  - `ForwardingOverrideError(message, *, node: str | None = None, slot: str | None = None)` and the same for `ForwardingParameterError`, with attributes `node`, `slot`.
  - `TreeExecutor.validate(self, codec: Codec | None = None) -> None` (raises `ValidationError`). Task 2 calls `self.validate()`.

- [ ] **Step 1: Write the failing tests**

Create `tests/test_validate.py` with exactly this content:

```python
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
    assert "ZeroDivisionError" in str(problems[0])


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
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `timeout 300 uv run pytest -q tests/test_validate.py`
Expected: collection error, `ImportError: cannot import name 'ValidationError' from 'grafo'`.

- [ ] **Step 3: Add `node`/`slot` to the forwarding errors and add `ValidationError`**

In `grafo/errors.py`, replace the two classes `ForwardingOverrideError` and `ForwardingParameterError` (lines 19-28) with:

```text
class ForwardingOverrideError(Exception):
    """
    Exception raised when a node attempts to forward its output to a child that already has an argument with the same name.

    `node` and `slot` are set when `TreeExecutor.validate()` reports it: the uuid of the parent node and the edge, for example `forward['b']`. Otherwise they are None.
    """

    def __init__(
        self, message: str, *, node: str | None = None, slot: str | None = None
    ) -> None:
        super().__init__(message)
        self.node = node
        self.slot = slot


class ForwardingParameterError(Exception):
    """
    Exception raised when a node attempts to forward its output into a parameter that the child cannot accept.

    `node` and `slot` are set when `TreeExecutor.validate()` reports it: the uuid of the parent node and the edge, for example `forward['b']`. Otherwise they are None.
    """

    def __init__(
        self, message: str, *, node: str | None = None, slot: str | None = None
    ) -> None:
        super().__init__(message)
        self.node = node
        self.slot = slot
```

At the end of `grafo/errors.py` (after `RunStatusError`), add two blank lines and:

```text
class ValidationError(Exception):
    """
    Exception raised by `TreeExecutor.validate()`, and by `run()`, `yielding()` and `resume()` when `on_checkpoint` is set, when the tree has problems that would make a checkpoint or a forward fail.

    `problems` holds every problem found, at least one, in the order they were found. Each is the exception the failing operation would raise (`UnserializableNodeError`, `UnserializableValueError`, `ForwardingOverrideError` or `ForwardingParameterError`), with `node` (a uuid) and `slot` set.
    """

    def __init__(self, message: str, *, problems: list[Exception]) -> None:
        super().__init__(message)
        self.problems = problems
```

- [ ] **Step 4: Export `ValidationError`**

In `grafo/__init__.py`, the `from .errors import (...)` block becomes:

```text
from .errors import (
    RestoredError,
    RunStatusError,
    UnregisteredTaskError,
    UnserializableNodeError,
    UnserializableValueError,
    UnsupportedSchemaError,
    ValidationError,
)
```

and in `__all__`, add `"ValidationError",` right after `"UnsupportedSchemaError",` (before `"hook",`):

```text
    "UnsupportedSchemaError",
    "ValidationError",
    "hook",
    "task",
]
```

- [ ] **Step 5: Move `snapshot()`'s messages into shared helpers**

In `grafo/executor.py`, the `from .errors import (...)` block (lines 18-24) becomes:

```text
from .errors import (
    ForwardingOverrideError,
    ForwardingParameterError,
    RestoredError,
    RunStatusError,
    UnregisteredTaskError,
    UnserializableNodeError,
    UnserializableValueError,
    ValidationError,
)
```

Insert these four functions between `_label()` and `_save_value()` (two blank lines between top-level functions):

```python
def _unregistered_task_error(uuid: str, coroutine: Any) -> UnserializableNodeError:
    """The error for node `uuid` whose coroutine is not in TaskRegistry."""
    return UnserializableNodeError(
        f"Cannot save node {uuid!r}, coroutine: {_label(coroutine)} is "
        f"not registered in the task registry; register it with @grafo.task.",
        node=uuid,
        slot="coroutine",
    )


def _unregistered_hook_error(
    uuid: str, slot: str, callback: Any
) -> UnserializableNodeError:
    """The error for hook `slot` of node `uuid` when HookRegistry lacks it."""
    return UnserializableNodeError(
        f"Cannot save node {uuid!r}, {slot}: {_label(callback)} is not "
        f"registered in the hook registry; register it with @grafo.hook.",
        node=uuid,
        slot=slot,
    )


def _duplicate_uuid_error(uuid: str) -> UnserializableNodeError:
    """The error for two different nodes that share the uuid `uuid`."""
    return UnserializableNodeError(
        f"Cannot save node {uuid!r}, uuid: two different "
        f"nodes share the uuid {uuid!r}.",
        node=uuid,
        slot="uuid",
    )


def _output_of(node: Node) -> Any:
    """
    The output a save stores: the chunk list for an async generator
    coroutine, else the return value.
    """
    if inspect.isasyncgenfunction(node.coroutine):
        return node._aggregated_output
    return node._output
```

In `_save_hook()`, replace

```text
    except UnregisteredTaskError as exc:
        raise UnserializableNodeError(
            f"Cannot save node {uuid!r}, {slot}: {_label(callback)} is not "
            f"registered in the hook registry; register it with @grafo.hook.",
            node=uuid,
            slot=slot,
        ) from exc
```

with

```text
    except UnregisteredTaskError as exc:
        raise _unregistered_hook_error(uuid, slot, callback) from exc
```

In `_save_node()`, replace

```text
    except UnregisteredTaskError as exc:
        raise UnserializableNodeError(
            f"Cannot save node {uuid!r}, coroutine: {_label(node.coroutine)} is "
            f"not registered in the task registry; register it with @grafo.task.",
            node=uuid,
            slot="coroutine",
        ) from exc
    kwargs = _save_value(uuid, "kwargs", node.kwargs, codec, found)
    if inspect.isasyncgenfunction(node.coroutine):
        output = node._aggregated_output
    else:
        output = node._output
    saved_output = _save_value(uuid, "output", output, codec, found)
```

with

```text
    except UnregisteredTaskError as exc:
        raise _unregistered_task_error(uuid, node.coroutine) from exc
    kwargs = _save_value(uuid, "kwargs", node.kwargs, codec, found)
    saved_output = _save_value(uuid, "output", _output_of(node), codec, found)
```

In `TreeExecutor.snapshot()`, replace

```text
                if known is not node:
                    raise UnserializableNodeError(
                        f"Cannot save node {node.uuid!r}, uuid: two different "
                        f"nodes share the uuid {node.uuid!r}.",
                        node=node.uuid,
                        slot="uuid",
                    )
                continue
```

with

```text
                if known is not node:
                    raise _duplicate_uuid_error(node.uuid)
                continue
```

Run: `timeout 300 uv run pytest -q tests/test_snapshot.py tests/test_checkpoint.py`
Expected: all pass (the messages did not change).

- [ ] **Step 6: Add the check helpers**

Insert these four functions between `_save_node()` and `_save_error()`:

```python
def _check_value(
    uuid: str,
    slot: str,
    value: Any,
    codec: Codec | None,
    found: list[Node],
    problems: list[Exception],
) -> None:
    """
    `_save_value()` that appends its UnserializableValueError to `problems`
    instead of raising. Nodes met before a failing path stay in `found`.
    """
    try:
        _save_value(uuid, slot, value, codec, found)
    except UnserializableValueError as exc:
        problems.append(exc)


def _check_hook(
    uuid: str,
    slot: str,
    prop: tuple[Callable[..., Any], dict[str, Any] | None] | None,
    codec: Codec | None,
    found: list[Node],
    problems: list[Exception],
) -> None:
    """
    Checks one `(callback, fixed_kwargs)` hook tuple of node `uuid`, or
    nothing when it is None: the callback is registered (slot `slot`) and
    the fixed kwargs can be encoded (slot `<slot>.kwargs`). Both are checked.
    """
    if prop is None:
        return
    callback, fixed_kwargs = prop
    try:
        HookRegistry.name_of(callback)
    except UnregisteredTaskError:
        problems.append(_unregistered_hook_error(uuid, slot, callback))
    _check_value(uuid, f"{slot}.kwargs", fixed_kwargs or {}, codec, found, problems)


def _check_forward(
    parent: Node,
    child: Node,
    name: str,
    ran: set[str | None],
    problems: list[Exception],
) -> None:
    """
    Checks that `parent` can forward its output into `child` as `name`: no
    kwarg of `child` already has that name (only when `parent` never started,
    so `ran` does not hold its uuid), and `child`'s coroutine accepts it.
    """
    uuid = parent.uuid
    slot = f"forward[{child.uuid!r}]"
    if name in child.kwargs and uuid not in ran:
        problems.append(
            ForwardingOverrideError(
                f"Cannot run node {uuid!r}, {slot}: node {child.uuid!r} already "
                f"has a kwarg {name!r}, so the forwarded output would override it.",
                node=uuid,
                slot=slot,
            )
        )
    try:
        child._validate_forward_param_name(name)
    except ForwardingParameterError:
        problems.append(
            ForwardingParameterError(
                f"Cannot run node {uuid!r}, {slot}: {_label(child.coroutine)} of "
                f"node {child.uuid!r} has no parameter {name!r}.",
                node=uuid,
                slot=slot,
            )
        )


def _check_node(
    node: Node,
    codec: Codec | None,
    found: list[Node],
    ran: set[str | None],
    problems: list[Exception],
) -> None:
    """
    Checks one node slot by slot, in the order `_save_node()` saves them,
    and then each forward edge. Appends every problem to `problems` and
    each Node met while encoding to `found`.
    """
    uuid = node.uuid
    try:
        TaskRegistry.name_of(node.coroutine)
    except UnregisteredTaskError:
        problems.append(_unregistered_task_error(uuid, node.coroutine))
    _check_value(uuid, "kwargs", node.kwargs, codec, found, problems)
    _check_value(uuid, "output", _output_of(node), codec, found, problems)
    for slot in _NODE_HOOK_SLOTS:
        _check_hook(uuid, slot, getattr(node, slot), codec, found, problems)
    for child in node.children:
        target = node._forward_map.get(child.uuid)
        if target is None:
            continue
        name, prop = target
        slot = f"on_before_forward[{child.uuid!r}]"
        _check_hook(uuid, slot, prop, codec, found, problems)
        _check_forward(node, child, name, ran, problems)
```

- [ ] **Step 7: Add `TreeExecutor.validate()`**

Insert this method between `snapshot()` and the `@classmethod` line of `restore()` (one blank line before and after, as between the other methods):

```text
    def validate(self, codec: Codec | None = None) -> None:
        """
        Checks, now, that a checkpoint could save the whole run and that
        every stored forward target works, and reports every problem at
        once. Visits the same nodes as `snapshot()`, in the same order.
        Changes nothing, appends no event, never calls the clock or
        `on_checkpoint`, and works in every status, also during a run.

        For each node it checks: no other node has its uuid; its coroutine
        and hooks are registered; its kwargs, output and hook kwargs can be
        encoded with `codec`; for each forward edge, the child has no kwarg
        of the forward name (unless this node already started once, see
        `events`) and the child's coroutine accepts it.

        Like `snapshot()`, it calls each lambda in a visited node's kwargs or
        hook kwargs once per call.

        It checks the tree as it is when called. It cannot see what the run
        will produce: an output that cannot be encoded, a hook that connects
        a node whose coroutine is not registered, or a hook that connects
        with a `Node.AUTO` that does not resolve. Those still fail the run
        at the checkpoint or at the forward.

        Raises:
            ValidationError: one or more problems; `problems` lists them all.
        """
        problems: list[Exception] = []
        ran = {event.node for event in self._events if event.type == "node_started"}
        seen: dict[str, Node] = {}
        reported: set[int] = set()  # ? REASON: each duplicate node reported once
        queue: deque[Node] = deque(self._roots)
        while queue:
            node = queue.popleft()
            known = seen.get(node.uuid)
            if known is not None:
                if known is not node and id(node) not in reported:
                    reported.add(id(node))
                    problems.append(_duplicate_uuid_error(node.uuid))
                continue
            seen[node.uuid] = node
            found: list[Node] = []
            _check_node(node, codec, found, ran, problems)
            queue.extend(node.children)
            queue.extend(found)
        if problems:
            lines = "".join(f"\n- {problem}" for problem in problems)
            raise ValidationError(
                f"Run {self.name!r} is not valid: {len(problems)} problem(s) "
                f"found.{lines}",
                problems=problems,
            )
```

- [ ] **Step 8: Run the new tests to verify they pass**

Run: `timeout 300 uv run pytest -q tests/test_validate.py`
Expected: `19 passed`.

- [ ] **Step 9: Run every gate**

Run: `timeout 300 uv run pytest -q tests/ && uv run ruff check . && uv run ruff format --check .`
Expected: all tests pass (453 existing + 19 new = 472), `All checks passed!`, and every file already formatted. If `ruff format --check` names a file under `grafo/` or `tests/`, run `uv run ruff format grafo tests` and re-run the gates; never run `ruff format` on `docs/`.

- [ ] **Step 10: Commit**

```bash
git add grafo/errors.py grafo/__init__.py grafo/executor.py tests/test_validate.py
git commit -m "feat: ex.validate() lists every problem a checkpoint or forward would hit"
```

---

### Task 2: the automatic check in `run()`, `yielding()` and `resume()`

Covers R5 and tests T15-T20, the change to `tests/test_checkpoint.py` (C11), and the fifth Review Focus test.

**Files:**
- Modify: `tests/test_validate.py` (one import, and tests appended at the end)
- Modify: `tests/test_checkpoint.py:18-30` (imports) and `:680-704` (`test_snapshot_failure_inside_checkpoint_fails_the_run`)
- Modify: `grafo/executor.py` — the class docstring's `on_checkpoint` entry, `run()`, `resume()`, `yielding()`

**Interfaces:**
- Consumes: `TreeExecutor.validate(self, codec=None) -> None` and `grafo.ValidationError` (`problems` with `node`/`slot`) from Task 1; in tests, `problems_of(executor)`, `where(problems)`, `TickClock`, `Recorder`, `registered_task(name)`, `saved_node(task, **fields)`, `log(*entries)`, `START` from Task 1's `tests/test_validate.py`.
- Produces: nothing new for later tasks.

- [ ] **Step 1: Write the failing tests**

In `tests/test_validate.py`, add `RunStatusError,` to the `from grafo import (...)` block, right after `RunStatus,`:

```text
    RunState,
    RunStatus,
    RunStatusError,
    TaskRegistry,
```

Then append this at the end of the file:

```python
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
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `timeout 300 uv run pytest -q tests/test_validate.py`
Expected: `4 failed, 22 passed`. The four failures are `test_run_validates_before_any_node_starts`, `test_yielding_validates_before_any_node_starts`, `test_resume_validates_before_anything_changes` and `test_resume_of_crash_save_validates_and_can_retry` (`Failed: DID NOT RAISE <class 'grafo.errors.ValidationError'>`; the log shows `Checkpoint failed: ...`). `test_resume_status_check_comes_first`, `test_no_validation_without_on_checkpoint` and `test_no_roots_fails_as_before_with_on_checkpoint` already pass: they pin behavior that must not change.

- [ ] **Step 3: Change the one existing checkpoint test (C11)**

In `tests/test_checkpoint.py`, in the `from grafo import (...)` block, replace `UnserializableNodeError,` with `UnserializableValueError,` (it is the last name in the block; `UnserializableNodeError` is not used anywhere else in the file):

```text
    TaskRegistry,
    TreeExecutor,
    UnserializableValueError,
)
```

Then replace the whole function `test_snapshot_failure_inside_checkpoint_fails_the_run` (from its `@pytest.mark.asyncio` line down to the blank lines before `test_non_awaitable_hook_fails_the_run`) with:

```python
@pytest.mark.asyncio
async def test_snapshot_failure_inside_checkpoint_fails_the_run():
    # ? REASON: the node returns an output that cannot be encoded. An
    # unregistered task is not used any more: `run()` now rejects it with
    # ValidationError before any node starts. `validate()` cannot see an
    # output before the run, so this failure still happens inside a checkpoint.
    async def returns_object() -> object:
        return object()

    TaskRegistry.register("returns_object", returns_object)
    a = Node(returns_object, uuid="a", timeout=5)
    recorder = Recorder()
    executor = TreeExecutor(
        uuid="run-12", roots=[a], clock=TickClock(), on_checkpoint=recorder
    )

    await run(executor)

    assert executor.status is RunStatus.FAILED
    assert recorder.calls == []  # snapshot() fails before the hook is called
    # One error from the call after `node_finished a`, one from the terminal call.
    assert len(executor.errors) == 2
    assert all(isinstance(e, UnserializableValueError) for e in executor.errors)
    assert all(e.slot == "output" for e in executor.errors)
    assert [e.type for e in executor.events] == [
        "run_started",
        "node_started",
        "node_finished",
        "failed",
    ]
```

Run: `timeout 300 uv run pytest -q tests/test_checkpoint.py`
Expected: all pass (this test passes both before and after Step 4; with the old unregistered task it would fail after Step 4).

- [ ] **Step 4: Call `validate()` from `run()`, `yielding()` and `resume()`**

In `grafo/executor.py`:

(a) In the `TreeExecutor` class docstring, extend the `on_checkpoint` entry. Replace

```text
            it is recorded in `errors` and fails the run like a node error.
    """
```

with

```text
            it is recorded in `errors` and fails the run like a node error.
            When it is set, `run()`, `yielding()` and `resume()` first call
            `validate()`, so a tree that a checkpoint cannot save fails with
            `ValidationError` before any node starts.
    """
```

(b) In `run()`, replace

```text
        """C = TypeVar("C")
        Runs the tree with the specified number of workers.
        """
        levels = []
```

with

```text
        """C = TypeVar("C")
        Runs the tree with the specified number of workers.

        Raises:
            ValidationError: `on_checkpoint` is set and `validate()` found a
                problem. Raised before any node starts; nothing changes.
        """
        if self._on_checkpoint is not None:
            self.validate()
        levels = []
```

(c) In `resume()`'s docstring, replace

```text
                and that no `resume()` has started on yet. Nothing changes.
            TypeError: the clock did not return a `datetime.datetime`.
```

with

```text
                and that no `resume()` has started on yet. Nothing changes.
            ValidationError: `on_checkpoint` is set and `validate()` found a
                problem. Checked after the status; nothing changes, so a
                crash save can still be resumed once the problem is fixed.
            TypeError: the clock did not return a `datetime.datetime`.
```

and in its body, replace

```text
                status=status,
            )
        # ? REASON: read the clock before anything changes, so a failing clock
        # leaves the executor untouched.
        resumed_at = self._now()
```

with

```text
                status=status,
            )
        if self._on_checkpoint is not None:
            self.validate()
        # ? REASON: read the clock before anything changes, so a failing clock
        # leaves the executor untouched.
        resumed_at = self._now()
```

(The check sits after the status check and before `self._now()`, so before `self._restored_running = False`: a failed validation leaves a crash save resumable.)

(d) In `yielding()`, replace

```text
        """
        Runs the tree with the specified number of workers and yields results as they are set.
        """
        levels = []
```

with

```text
        """
        Runs the tree with the specified number of workers and yields results as they are set.

        Raises:
            ValidationError: `on_checkpoint` is set and `validate()` found a
                problem. Raised by the first `__anext__()`, before any node
                starts; nothing changes.
        """
        if self._on_checkpoint is not None:
            self.validate()
        levels = []
```

- [ ] **Step 5: Run the new tests to verify they pass**

Run: `timeout 300 uv run pytest -q tests/test_validate.py tests/test_checkpoint.py`
Expected: all pass (`tests/test_validate.py`: 26 passed).

- [ ] **Step 6: Run every gate**

Run: `timeout 300 uv run pytest -q tests/ && uv run ruff check . && uv run ruff format --check .`
Expected: `479 passed`, `All checks passed!`, every file already formatted. If `ruff format --check` names a file under `grafo/` or `tests/`, run `uv run ruff format grafo tests` and re-run the gates; never run `ruff format` on `docs/`.

- [ ] **Step 7: Commit**

```bash
git add grafo/executor.py tests/test_validate.py tests/test_checkpoint.py
git commit -m "feat: run(), yielding() and resume() validate the tree first when on_checkpoint is set"
```

---

## Self-review against the spec

**Spec coverage.**

| Spec item | Task |
|---|---|
| R1 `ValidationError`, message format, export | Task 1 Steps 3-4, 7; T11 (`test_many_problems_in_one_error`), T13 |
| R2 `node`/`slot` on forwarding errors | Task 1 Step 3; T14 |
| R3 `validate(codec=None)`, whole tree, changes nothing, no clock, lambda once | Task 1 Step 7; T1, T5 (codec), Review Focus lambda test |
| R4.1 duplicate uuid | `_duplicate_uuid_error`, `validate()` loop; T12 |
| R4.2 coroutine | `_check_node`; T2 |
| R4.3 kwargs, R4.4 output | `_check_value` via `_check_node`; T5, T21 |
| R4.5/R4.6 node hooks and their kwargs (independent) | `_check_hook`; T3, T6, T7 |
| R4.7/R4.8 forward hook and its kwargs | `_check_hook` in the edge loop; T4, T6 |
| R4.9 clash (skipped for a parent that started) | `_check_forward`; T8, T9, T12 |
| R4.10 unknown parameter | `_check_forward`; T10 |
| R4 order and "visit nodes met before a failing path" | `_check_node` order, shared `found`; T11, Review Focus tests |
| R4 `_forward_map` entry for a removed child ignored | edge loop iterates `node.children` only |
| R5 `run()` / `yielding()` / `resume()` order and "nothing changes" | Task 2 Step 4; T15-T19 |
| R5 no validation without `on_checkpoint` | Task 2 guard; T20 |
| R5 `restore()`/`snapshot()`/`stop_tree()` never validate | no call added there |
| R6 limits in docstring | `validate()` docstring; T21 |
| C11 changed checkpoint test | Task 2 Step 3 |
| C4 export | Task 1 Step 4; T13 |

**Deliberate detail beyond the spec text.** A node object that shares a uuid with an earlier one is reported once even when the walk reaches it more than once (`reported` set), matching "each node visited once" (R3) and T12's "one `UnserializableNodeError`".

**Placeholder scan.** No TBD/TODO; every code step shows the code.

**Type consistency.** `_check_node(node, codec, found, ran, problems)`, `_check_forward(parent, child, name, ran, problems)`, `_check_hook(uuid, slot, prop, codec, found, problems)`, `_check_value(uuid, slot, value, codec, found, problems)` are called with the same argument order everywhere. `ran` is `set[str | None]` (event `node` can be `None`).

**Verification done while planning.** The code in both tasks was applied to a scratch copy of commit 4f69fce: after Task 1, 472 tests pass; with Task 2's tests but without Step 4 exactly the four named tests fail; after Task 2, 479 pass; `ruff check .` and `ruff format --check .` pass (the plan and the spec included).
<!-- task-pipeline: validated -->
