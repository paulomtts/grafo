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
