# The `on_checkpoint` hook Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add `on_checkpoint=` to `TreeExecutor(...)` and `TreeExecutor.restore(...)`: an async hook that Grafo awaits with a new `RunState` after every `node_finished` / `node_failed` event and once when the run ends, that fails the run like a node error when it raises, and whose last save before a crash can be restored and resumed.

**Architecture:** All production code is in `grafo/executor.py`. A private `__checkpoint()` takes its own `asyncio.Lock`, calls `snapshot()`, awaits the hook and (Task 2) turns any `Exception` into a recorded error plus a tree stop. The worker awaits it right after a node's `node_finished` or `node_failed` event, while the worker still counts as busy and before any child is queued. A private `__end_run()` replaces the three `__mark_ended()` calls in `run()`, `resume()` and `yielding()`: it appends the terminal event, makes the terminal call and (Task 2) turns COMPLETED/CANCELLED into FAILED when that call fails. Task 3 adds a flag that `restore()` sets for a `running` state, so `resume()` accepts a crash save once.

**Tech Stack:** Python >= 3.10, stdlib only; pytest + pytest-asyncio (strict mode: every async test needs `@pytest.mark.asyncio`); ruff (it also formats the `python` code blocks inside Markdown files); uv.

**Spec:** `docs/superpowers/specs/feat-on-checkpoint-hook-f2807659.md` (copied in full below, under "The spec", before the tasks).

## Global Constraints

- No new runtime dependency: `pyproject.toml` keeps `dependencies = []` (C10).
- Python >= 3.10 (C10). Do not use `asyncio.TaskGroup`, `asyncio.timeout` or `enum.StrEnum`. `itertools.pairwise` (3.10) is fine.
- The API only grows; code that uses none of the new features behaves as on 0.3.7, with the same events, statuses and number of clock reads (C10, R1). The whole existing suite passes **without edits**, in particular `tests/test_resume.py::test_resume_rejects_other_statuses` and `tests/test_event_log.py`.
- `run()` and `yielding()` keep their return types (C10).
- No new public name: `grafo/__init__.py` and `grafo.__all__` do not change (R1).
- `on_checkpoint` is the **last** parameter of `TreeExecutor.__init__` and **keyword-only** on `TreeExecutor.restore()`; both default to `None` (R1).
- Exact error text: `f"on_checkpoint must be an async callable or None, got {type(value).__name__}"`, raised as `TypeError` (R1).
- The `resume()` rejection message is unchanged: `f"Cannot resume run {ex.name!r}: its status is {status.value!r}; only 'failed' and 'paused' runs can be resumed."` (R8).
- No new event type; the event log stays append-only and gapless (C7).
- The hook gets `ex.snapshot()` with **no codec**; the hook is not stored in `RunState` (R1, R2, Out of scope).
- A worker never dies from an `Exception` (C9). `BaseException`s that are not `Exception` are not caught (R6).
- New tests go in one new file, `tests/test_checkpoint.py`, with a module docstring; helpers are **copied** into it, never imported from another test module; every `run()` / `resume()` / `yielding()` is wrapped in `asyncio.wait_for(..., timeout=3.0)` (spec Tests).
- Gates (run under `timeout`): `timeout 300 uv run pytest -q tests/`, `uv run ruff check .`, `uv run ruff format --check .`. No type checker.
- Code blocks in this plan that show indented class members are marked `text`, not `python`, so that `ruff format --check .` (which also formats `python` blocks in Markdown) leaves them alone (commits ec6682b, 4b6e945). Never run `ruff format` on this plan or the spec.

## Review Focus

- **A hook that calls `ex.snapshot()` and `await ex.stop_tree()` itself.** A person expects no deadlock (the checkpoint lock is not the worker-pool lock), no child queued after the stop, and the run to end CANCELLED with one terminal call. Pinned by `test_hook_can_snapshot_and_stop_the_tree` (Task 1).
- **A slow hook while other nodes finish and the dynamic pool resizes.** The worker inside the call counts as busy, so it gets no stop sentinel and `queue.join()` cannot return before the call ends; the terminal call is still last. Pinned by `test_slow_hook_keeps_its_worker_busy` (Task 1).
- **A hook that changes the `RunState` it receives** (clears its lists). A person expects the executor's own log, nodes and roots to stay as they were. Pinned by `test_hook_may_change_its_state` (Task 1).
- **A `yielding()` consumer that stops early.** No terminal event, no terminal call, no exception from closing the generator. Pinned by `test_yielding_stopped_early_makes_no_terminal_call` (Task 1).
- **A failing per-node call that left a child unqueued.** `resume()` must pick the child up from the log (rule D) and finish the run. Pinned by `test_resume_after_failing_hook_runs_the_unqueued_child` (Task 2).

## Notes for the implementer

- Run everything from the repository root with `uv run` (it uses the project's locked dev dependencies).
- `TreeExecutor` uses name-mangled private methods (`self.__log`, `self.__append`, `self.__stamp`, `self.__mark_ended`, `self.__enqueue`). Inside the class, call them with the double underscore exactly as written in the snippets.
- `self.__stamp()` reads the clock for one event; when the clock fails and the log is not empty it records the error, stops the tree and returns the previous event's time, so it never raises mid-run. `self._now()` reads the clock and raises on failure. `snapshot()` uses `self._now()`, so a clock failure inside a checkpoint is a checkpoint failure.
- A worker increments `self._busy` before running a node and decrements it in its `finally`. `__adjust_dynamic_workers()` never sends a stop sentinel to a busy worker. That is why the checkpoint call sits **inside** the worker's `try` (before the `finally`): the worker is busy for the whole call.
- `stop_tree()` sets the status to CANCELLED at once, so a per-node call made after a stop already sees status `cancelled`.
- `snapshot()` saves a node that is still RUNNING as `ready`, and `restore()` restores a `running` node as `ready`; `_ready_nodes()` (rule B) then runs it again from its start on `resume()`.
- Saving a node needs its coroutine registered in `TaskRegistry` (`TaskRegistry.register(name, fn)` or `@grafo.task`); otherwise `snapshot()` raises `UnserializableNodeError`. The tests register every task they run with a hook.
- The 4 tests in `tests/test_timeout_warning.py` need pytest's logging plugin (`caplog`); never pass `-p no:logging` when you run the whole suite.
- Timing: the tests use short sleeps (0.01 s to 0.1 s) to order events between branches. Do not shorten them.

## The spec

# Spec: the `on_checkpoint` hook

- **Card:** f2807659 — "feat: on_checkpoint hook"
- **Parent card:** 85e962ac
- **Milestone:** e0ae835d — "Durable runs: pause, resume and serializable runs"
- **Builds on (done on this branch):** d05b2713 (`snapshot()`), aac08319 (`TreeExecutor.restore()`), 75f62d6f (derived readiness and `resume()`, commits f7e2818, 6a24210, b61465d), 6435e02b (`RunState`), 7134fe25 (event log), 71dec6f8 (`RunStatus`), 25837feb (injectable clock), PR #30 (stop fix, 0.3.7)
- **Date:** 2026-12-16
- **Kind:** new feature, additive. One new keyword argument on `TreeExecutor()` and on `TreeExecutor.restore()`, and one widening of the `resume()` status gate (crash recovery). No new public name.

## Sources and inherited constraints

There is no parent spec file in the repository. The parent design is the
owner's design page "Grafo durable runs" (Draft 12, 2026-12-16,
`https://claude.ai/artifact/JSsHDZZ8FP4Jr6CfanEY86`). Line numbers below refer
to the saved HTML copy of Draft 12 with **545 lines** (the copy
`feat-derived-readiness-75f62d6f.md` cites has 542 lines; the same item is 1-3
lines lower there). Sibling spec line numbers refer to the files in
`docs/superpowers/specs/` on this branch; code line numbers refer to
`grafo/executor.py` at commit 4b6e945.

| # | Constraint | Source |
|---|---|---|
| C1 | The host decides when and where to save; Grafo ships no store. Grafo calls an `on_checkpoint(state)` hook and the host writes the JSON where it wants. | **D4** (line 210); Alternatives **A1** (line 277) |
| C2 | `on_checkpoint` is called with a `RunState` after each node finishes, and once when the run ends (PAUSED, FAILED or COMPLETED; the card adds CANCELLED and `node_failed`). It is awaited inside the worker, so a slow save slows the tree. | Card A note 3 (line 370); card D rows (lines 425-426, 428); PAUSED state box (line 326); card text |
| C3 | `TreeExecutor(..., on_checkpoint=save)` and `TreeExecutor.restore(state, *, on_checkpoint=None, ...)`. | Card A code (line 364: `ex = TreeExecutor(roots=[router], on_checkpoint=save)`, `TreeExecutor.restore(RunState.from_dict(blob), on_checkpoint=save)`); card A notes 4 and 7 (lines 371, 374); card text |
| C4 | A run can be saved at any time; nodes still running are saved as not done (`ready`) and, after a restore, run again from their start. | **D7** (line 213); card D row "Grafo" (line 426) |
| C5 | Crash recovery: "If the process dies mid-run, the host restores the last saved state. Nodes that were running then run again from their start." | Card D row "Crash" (line 432) |
| C6 | One node failure stops the whole tree: no new node starts in any branch; nodes already running finish. The card makes a failing `on_checkpoint` behave "like a node error (the tree stops, the error is recorded)". | **D18** (line 223); card text |
| C7 | The event log is append-only and `seq` is gapless; its types are fixed (`run_started`, `node_started`, `node_finished`, `node_failed`, `pause_requested`, `paused`, `resumed`, `completed`, `failed`, `cancelled`). This card adds no event type. | **D15** (line 244); `feat-derived-readiness-75f62d6f.md` C6 (line 28) |
| C8 | `resume()` today accepts only FAILED and PAUSED; resuming a state saved with status `running` was left to this card. | `feat-derived-readiness-75f62d6f.md` R2 (lines 96-111), open point "A RUNNING saved state" (lines 47-51), Out of scope (lines 305-307) |
| C9 | A worker must never die from an exception: a dead worker never consumes its stop sentinel and `queue.join()` waits forever. | `TreeExecutor.__stamp` comment (`grafo/executor.py:504-506`); design **F11** (line 179) |
| C10 | `run()` and `yielding()` keep their return types; the API only grows; code that uses none of the new features behaves as on 0.3.7; no new runtime dependency (`dependencies = []`); Python >= 3.10. | **D3** (line 209); milestone "Rules for every card"; `feat-runstate-and-6435e02b.md` C11-C14 (lines 31-34) |
| C11 | `validate()` (which `run()` calls when `on_checkpoint` is set) belongs to its own card. | **D21** (line 237); card 2b0cecf5 |

**Open points the card leaves, and how this spec settles them.** Each is
**flagged for the card author**.

- **Where the per-node call sits.** After the node's `node_finished` (or
  `node_failed`) event, while the node's worker is still busy, and **before**
  its children are queued (R3). So a failing hook stops the tree before any
  child of that node is queued, and `queue.join()` cannot return before the
  call finishes, which makes the terminal call always the last call.
- **Concurrent calls.** Calls never overlap: they are serialized, and each
  call takes its snapshot when it starts, so the event lists the hook sees
  only grow (R4). A state may already hold events newer than the one that
  triggered its call (another worker finished meanwhile).
- **A hook failure after `node_finished`.** The node stays `done`, no
  `node_failed` event is appended, and the error is in `ex.errors` with no
  node (R6). The node did finish; only the save failed.
- **A hook failure on the terminal call.** The terminal event is already in
  the log (the hook must see the final status, C2). If the status was
  COMPLETED or CANCELLED it becomes FAILED and one `failed` event is appended
  after the first terminal event; the hook is **not** called again (R7). This
  is the only case where one run end appends two terminal events; the last
  one always matches `ex.status`, which is what `summary()` reads.
- **Hook failures after the first one.** The hook keeps being called (on
  later node events and at the end); every failure is recorded. A host whose
  store comes back gets the final FAILED state saved.
- **Crash recovery (C5, C8).** Every state saved before the run ends has
  status `running`. To make "restore the state from the last call and
  resume" (card test) possible, `resume()` also accepts an executor built by
  `restore()` from a `running` state, once (R8). A live RUNNING executor is
  still rejected, with the same message as today.
- **Codec.** The executor has no `codec` parameter yet (design note 4, line
  371, names one). The hook receives `ex.snapshot()` with no codec, so a value
  that needs a codec makes the checkpoint fail (R6). Adding a codec to the
  executor is out of scope.
- **PAUSED.** Nothing produces PAUSED yet (cards 154e564e, e62ad122). The
  terminal call is made for whatever status the run ends with, so the pause
  cards get the PAUSED call without changing this code.

## Goal

A host passes `on_checkpoint=save` to `TreeExecutor(...)` or to
`TreeExecutor.restore(...)`. While the run goes on, Grafo awaits
`save(state)` with a fresh `RunState` after every node that finishes or
fails, and once more when the run ends. If the process dies, the host restores
the last state it saved and calls `resume()`; finished nodes do not run again,
and nodes that were running run again from their start. If `save` raises, the
run stops and ends FAILED, exactly as if a node had raised.

## Required behavior

### R1: parameters

```python
TreeExecutor(
    uuid=None, description="", roots=None, clock=None,
    on_checkpoint: Callable[[RunState], Awaitable[Any]] | None = None,   # new
)
TreeExecutor.restore(
    state, *, codec=None, clock=None,
    on_checkpoint: Callable[[RunState], Awaitable[Any]] | None = None,   # new, keyword-only
)
```

- `on_checkpoint` is the last parameter of `__init__` (so existing positional
  calls keep working) and keyword-only on `restore()`.
- `None` (the default) means no call is ever made and the executor behaves
  exactly as before this card: same events, same statuses, same number of
  clock reads (C10).
- A value that is not `None` and not callable raises
  `TypeError(f"on_checkpoint must be an async callable or None, got {type(value).__name__}")`
  from `__init__` (and so from `restore()`), before anything else is built.
- `restore()` passes `on_checkpoint` to the new executor; it never calls it.
  The hook is not part of `RunState` and `snapshot()` does not save it (as
  with `clock`).
- No new name is exported from `grafo` (`RunState` already is).

### R2: what the hook receives

- Each call is `await on_checkpoint(state)` with exactly one positional
  argument: `state = ex.snapshot()` taken at the start of that call (no
  codec). The return value is ignored.
- Each call gets a new `RunState`; the hook may keep it, change it or call
  `to_dict()` on it, and nothing it does to that object changes the executor.
- The `snapshot()` clock read (`saved_at`) is the only clock read a call adds.

### R3: when it is called

With `on_checkpoint` set, during `run()`, `resume()` and `yielding()`:

1. **After each `node_finished`.** In the node's worker, right after the
   `node_finished` event is appended and **before** any child of the node is
   queued. The state shows the node `done` and contains its `node_finished`
   event.
2. **After each `node_failed`.** In the node's worker, right after the
   `node_failed` event is appended and the error is recorded in `ex.errors`.
   The state shows the node `failed` and contains the error.
3. **Once at the end.** After the run's terminal event (`completed`, `failed`
   or `cancelled`) is appended and the status is final, before
   `run()`/`resume()` returns, and in `yielding()` after the last item is
   yielded. The state's `status` is the final status and its last event is
   that terminal event. The call is made only when this run end appended the
   terminal event (so never twice for one run end).

Consequences that the tests pin:

- Number of calls for a run that reaches its end = number of
  `node_finished` + `node_failed` events appended during that call of
  `run()`/`resume()`/`yielding()` + 1.
- The terminal call is always the last call: every per-node call happens
  while that node's worker is still busy (before the node is marked done in
  the queue), so the run cannot end while one is in progress.
- No call is made for `run_started`, `node_started`, `resumed`, or by
  `snapshot()`, `stop_tree()` or `restore()`.
- A run stopped with `stop_tree()` still makes the terminal call (status
  CANCELLED, or FAILED if an error was recorded).
- `resume()` makes calls the same way as `run()`. A `resume()` that raises
  `RunStatusError` or a clock error makes no call.
- A `yielding()` consumer that stops iterating early never reaches the end;
  there is then no terminal call (and, as today, no terminal event).

### R4: ordering and overlap

- Calls never overlap: a call starts only after the previous call has
  returned or raised (an internal `asyncio.Lock`, separate from the existing
  worker-pool lock, taken before the snapshot).
- Because the snapshot is taken inside the lock, for consecutive calls `i`
  and `i+1` the event list of call `i` is a prefix of the event list of call
  `i+1` (compare `seq` lists).
- Each per-node call's state contains its triggering event; it may also
  contain later events of nodes that finished while the call waited.

### R5: the run while a call is in progress

- The hook is awaited inside the worker (C2): the worker stays busy, so the
  dynamic pool does not remove it; other workers keep running other nodes.
- The node's children are queued only after the call returns (R3 step 1).

### R6: a failing hook (per-node call)

When the call raises any `Exception` — including an error from `snapshot()`
(`UnserializableNodeError`, `UnserializableValueError`, a clock error) or a
`TypeError` because `on_checkpoint` returned something not awaitable:

- the exception object is appended to `ex.errors`; it is not linked to any
  node (in `ex.snapshot().errors` its `node` is `None`);
- it is logged with `logger.error(..., exc_info=True)`;
- the tree stops like a node error (C6): the stop flag is set, no new node
  starts, nodes already running finish; the children of the node whose call
  failed are not queued;
- the node's own status, `runs` and events do not change (a node that
  finished stays `done`; no extra `node_failed` event);
- the worker does not die and the run does not hang (C9);
- the run ends `FAILED` (one more error since the run or the latest resume
  started), with the usual `failed` terminal event and the terminal call (R3
  step 3), which may succeed.

`BaseException`s that are not `Exception` (`asyncio.CancelledError`,
`KeyboardInterrupt`) are not caught, as for nodes today.

### R7: a failing hook (terminal call)

When the terminal call raises an `Exception`:

- the error is appended to `ex.errors` (no node) and logged;
- if the status is `COMPLETED` or `CANCELLED`, it becomes `FAILED` and one
  `failed` event is appended (clock read through the recovering stamp, so a
  failing clock uses the previous event's time); if it is already `FAILED`,
  nothing else changes;
- the hook is not called again; `run()`/`resume()` return their list as
  usual and `yielding()` ends normally. The error does not propagate.
- The run can then be resumed like any FAILED run.

### R8: resuming a crash save

- `resume()` accepts, besides FAILED and PAUSED, an executor that
  `restore()` built from a state with status `running` (a save taken before
  the run ended), as long as no `resume()` has started on it yet. It then
  behaves exactly as for FAILED/PAUSED (`feat-derived-readiness-75f62d6f.md`
  R3-R7): `resumed` event, readiness from the graph and the log, a node that
  was running at save time runs again from its start (rule B, C4), a node
  that finished does not run again, a child of a finished node whose call
  saved before queueing it runs (rule D).
- An executor whose status is RUNNING for any other reason (a live
  `run()`/`resume()`/`yielding()` in progress, or a second `resume()` on a
  restored running executor while the first one runs) still raises
  `RunStatusError` with `status=RunStatus.RUNNING` and the unchanged message
  `f"Cannot resume run {ex.name!r}: its status is 'running'; only 'failed' and 'paused' runs can be resumed."`,
  and nothing changes.
- A restored `pausing` state is still rejected (pause cards).
- The `resume()` docstring's `Raises:` and summary mention the crash case.

### R9: documentation in code

- `TreeExecutor` class docstring `Args:` gains `on_checkpoint`: an async
  callable taking a `RunState`, awaited after every `node_finished` and
  `node_failed` and once when the run ends; an exception from it fails the
  run like a node error.
- `restore()` docstring: `on_checkpoint` becomes the new executor's hook; it
  is not stored in the state and `restore()` does not call it; a `running`
  state can be resumed (R8).

## Error paths (summary)

| Condition | Result |
|---|---|
| `on_checkpoint` is not callable and not `None` | `TypeError` from `TreeExecutor()` / `restore()` |
| Hook raises after `node_finished` | error in `ex.errors` (no node); node stays `done`; tree stops; children not queued; run ends `FAILED`; terminal call made |
| Hook raises after `node_failed` | second error in `ex.errors`; run ends `FAILED` |
| `snapshot()` fails inside a call (unregistered task, value not encodable, clock) | same as the hook raising |
| Hook returns a non-awaitable | `TypeError` recorded as a hook failure |
| Hook raises on the terminal call | error recorded; COMPLETED/CANCELLED becomes FAILED with one extra `failed` event; no further call; nothing propagates |
| Hook raises every time | every call's error recorded; run ends `FAILED`; never hangs |
| `resume()` on a restored `running` state | allowed once (R8) |
| `resume()` on a live RUNNING executor | `RunStatusError`, unchanged |

## Tests

One new file, `tests/test_checkpoint.py`, with a module docstring. Same style
as `tests/test_resume.py`: copy (do not import from another test module) the
helpers it needs from `tests/test_resume.py` (`START`, `FixedClock`/`TickClock`,
the autouse `clean_registries` fixture, `registered_task`, `roundtrip`,
`saved_node`, `assert_gapless`); async tests use `@pytest.mark.asyncio` and
wrap every `run()`/`resume()`/`yielding()` in `asyncio.wait_for(...,
timeout=3.0)` so a hang fails the test instead of blocking the suite.

A shared recorder helper: an async callable that appends
`(state.status, [e.type for e in state.events], [e.seq for e in state.events])`
(and, where needed, `json.dumps(state.to_dict())`) to a list.

**Tiers.**

- **unit** (plain `def`, no event loop): constructor argument checks. They
  need no worker and no run.
- **integration (in-process)** (`@pytest.mark.asyncio`): every test that runs
  a tree. The hook is awaited by workers during a real run, so only a real
  run proves the call count, order, stop and end behavior. grafo has no I/O
  or process boundary; "a new process" after a crash is simulated by a JSON
  round trip and clearing and refilling the registries
  (`feat-treeexecutor-aac08319.md` C8), so no higher tier applies.

| # | Tier | Test | Proves |
|---|---|---|---|
| T1 | unit | `test_on_checkpoint_must_be_callable` | R1: `TreeExecutor(on_checkpoint=42)` and `TreeExecutor.restore(state, on_checkpoint="x")` raise `TypeError` naming the type; `TreeExecutor(on_checkpoint=None)` is fine; `on_checkpoint` is the last `__init__` parameter and keyword-only on `restore` (`inspect.signature`). |
| T2 | integration | `test_checkpoint_calls_for_a_small_tree` | Card test, R2, R3, R4: chain `a → b → c` (registered tasks), `TickClock`. 3 + 1 = 4 calls. Call 1's events end with `node_finished a` and the state has `b` not started (children are queued after the call); call 2's end with `node_finished b`; call 3's with `node_finished c`; call 4's status is `completed` and its last event is `completed`. Statuses of calls 1-3 are `running`. Each call's `seq` list is a prefix of the next one's. Each state is a distinct object. |
| T3 | integration | `test_checkpoint_calls_with_a_failing_node` | R3 step 2: `r → bad`, `r → ok` where `bad` raises `ValueError` and `ok` is slow (0.05 s). Calls: after `node_finished r`, after `node_failed bad` (state errors contain the `ValueError`, `bad` is `failed`), after `node_finished ok` (running node finished), terminal (`failed`). Exactly 4 calls; the terminal call is last. |
| T4 | integration | `test_no_hook_changes_nothing` | R1, C10: the same tree run with `on_checkpoint=None` and with a no-op hook gives the same event types and statuses; with `None` a counting clock is read exactly as many times as before this card (the count from the same tree run on an executor built without the argument). |
| T5 | integration | `test_crash_restore_from_last_call_and_resume` | Card test, R8, C5: chain `a → b → c`; the hook saves `json.dumps(state.to_dict())` of every call. Take the blob of the call after `node_finished a` as "the last save before the crash". Clear registries, re-register the same task names (new coroutine objects counting calls), `TreeExecutor.restore(RunState.from_dict(json.loads(blob)), clock=TickClock(), on_checkpoint=recorder2)`; its status is `running`. `await ex.resume()` → COMPLETED; `a` not run again (restored `a.runs == 1`, its new coroutine never called); `b` and `c` each ran once; the log continues from the saved one with `resumed` then `b` and `c` events and `completed`, gapless; `recorder2` got 3 calls (b, c, terminal). |
| T6 | integration | `test_crash_save_with_a_running_node_reruns_it` | R8, C4: root `r` with children `x` (sleeps 0.1 s) and `y` (instant). Take the blob of the call after `node_finished y` (x is still running: its `node_started` is in the state, no end). Restore in a "new process" as in T5 and resume → `x` runs again (its coroutine is called once in the new process), `y` and `r` do not; COMPLETED. |
| T7 | integration | `test_failing_hook_fails_the_run` | Card test, R6: chain `a → b`; the hook raises `RuntimeError("store down")` on its first call only. `run()` returns; `ex.status is FAILED`; `ex.errors == [that error]` (identity); `a.status is DONE`, `a.runs == 1`; `b.runs == 0` (never started: the tree stopped before `b` was queued); event types are exactly `run_started, node_started, node_finished, failed` (no `node_failed`); `ex.snapshot().errors[0].node is None`; the hook was called twice (the failed call and the terminal call, whose state has status `failed`). |
| T8 | integration | `test_failing_hook_stops_other_branches` | R6, C6: root `r` with children `slow` (0.1 s) and `fast` (instant, with child `late`); the hook raises on the call after `node_finished fast`. `slow` finishes (`runs == 1`, `done`), `late` never starts, status FAILED, and the run returns within the timeout (no hang). |
| T9 | integration | `test_hook_that_always_fails` | R6, R7: hook raises on every call; tree `r → a`, `r → b`. Run ends FAILED within the timeout; every call's error is in `ex.errors`; the number of errors equals the number of calls; exactly one `failed` terminal event. |
| T10 | integration | `test_failing_terminal_call_turns_completed_into_failed` | R7: the hook raises only when `state.status` is `completed`. After `run()`: `ex.status is FAILED`; the last two events are `completed`, `failed`; `ex.errors` holds the hook's error; the hook was called once at the end (n node calls + 1); `ex.snapshot().summary()["status"] == "failed"`; `resume()` then works (no ready node: appends `resumed`, `completed`) and makes its own terminal call. |
| T11 | integration | `test_failing_terminal_call_after_stop` | R7, R3: `stop_tree()` called from inside node `a` (chain `a → b`); hook fails only when `state.events[-1].type == "cancelled"` (not on `state.status`: `stop_tree()` sets the status CANCELLED at once, so the per-node call after `node_finished a` already has status `cancelled` and would fail too, and the run would end with a single `failed` event) → status FAILED, events end `cancelled, failed`. With a hook that does not fail, the per-node call's status is `cancelled` and the terminal call's state has status `cancelled` and last event `cancelled`. |
| T12 | integration | `test_snapshot_failure_inside_checkpoint_fails_the_run` | R6: a node whose coroutine is not registered (plain function, not `@task`) with a hook set → the first call raises `UnserializableNodeError` inside `snapshot()`; run ends FAILED with that error in `ex.errors`; no hang. |
| T13 | integration | `test_non_awaitable_hook_fails_the_run` | R6: `on_checkpoint=lambda state: None` → run ends FAILED with a `TypeError` in `ex.errors`. |
| T14 | integration | `test_calls_never_overlap` | R4: root with 4 instant children; the hook sleeps 0.02 s and tracks how many calls are in progress (max must be 1); `seq` lists are prefixes call to call; call count == 5 node calls + 1. |
| T15 | integration | `test_restore_wires_the_hook_and_resume_calls_it` | R1, R3: a FAILED run (one failing node) snapshotted, JSON round trip, restored with `on_checkpoint=recorder` and the failing task fixed; `restore()` makes no call; `resume()` makes one call per node event + terminal (`completed`); no call for `resumed`. |
| T16 | integration | `test_yielding_calls_the_hook` | R3 step 3: `yielding()` over `a → b`, consumed fully → 3 calls, the last after the last item was yielded, with status `completed`. |
| T17 | integration | `test_resume_running_state_only_once` | R8: restored `running` state with one slow ready node; first `resume()` starts; a second `resume()` during it raises `RunStatusError(status=RUNNING)` with the unchanged message and changes nothing; after the first ends COMPLETED, `resume()` raises with status `completed`. A live RUNNING executor still rejects (the existing `reject_running` case in `tests/test_resume.py` keeps passing unchanged). |

The whole existing suite must still pass without edits (C10), in particular
`tests/test_resume.py::test_resume_rejects_other_statuses` (message and
RUNNING case unchanged) and `tests/test_event_log.py` (no hook, so one
terminal event per run end).

Verification gates (run under `timeout`, e.g. `timeout 300 uv run pytest -q tests/`):
`uv run pytest -q tests/`, `uv run ruff check .`, `uv run ruff format --check .`.
No type checker is configured.

## Files

- Modify: `grafo/executor.py` — `on_checkpoint` in `__init__` (R1) and
  `restore()` (R1, R9); a private checkpoint helper that takes the lock,
  snapshots, awaits the hook and turns any `Exception` into a recorded error
  and a stop (R2, R4, R6); calls from `__worker` after `node_finished`
  (before the children loop, outside the node's `try/except` so a hook error
  is not reported as a node failure) and after `node_failed` (R3); a run-end
  helper used by `run()`, `resume()` and `yielding()` that calls
  `__mark_ended()`, then the terminal checkpoint, then applies R7;
  `__mark_ended()` reports whether it appended the terminal event; the
  restored-running flag set in `restore()` and read/cleared by `resume()`
  (R8); docstrings (R9). `Awaitable` joins the `collections.abc` import.
- Create: `tests/test_checkpoint.py` — T1-T17.

## Out of scope

- Producing PAUSED/PAUSING, `pause()`, `raise Pause` (cards 154e564e,
  e62ad122). The terminal call covers PAUSED once they exist; resuming a
  restored `pausing` state stays rejected.
- `validate()` and calling it from `run()` when `on_checkpoint` is set (card
  2b0cecf5, D21). Until then an unregistered task fails the run at the first
  checkpoint (T12).
- A `codec` parameter on `TreeExecutor` / passing a codec to the snapshot
  given to the hook.
- User-guide and API-reference pages (card c37b1491).
- Any new event type, a `checkpoint` event, or saving the hook in `RunState`.
- `summary()` timing across a crash: after `resume()` of a restored `running`
  state the time between the crash save and `resumed` counts as running
  (`summary()` keeps the interval opened by `run_started`). Unchanged here.
- Retrying a failed save, or timeouts on the hook.

## Handoff to planner

Three tasks, all in `grafo/executor.py` plus `tests/test_checkpoint.py`:

1. **Parameter and per-node calls:** `on_checkpoint` on `__init__` and
   `restore()` with the `TypeError` check; the checkpoint helper with its own
   lock; the two worker call sites; failure handling (R6). Tests T1-T4, T7,
   T8, T12-T15.
2. **Terminal call:** the shared run-end helper in `run()`, `resume()`,
   `yielding()`; `__mark_ended` returning whether it logged; R7. Tests T9-T11,
   T16 (and the terminal assertions of T2/T3).
3. **Crash recovery:** the restored-running flag and the widened `resume()`
   gate (R8), docstrings (R9). Tests T5, T6, T17.

Keep `ruff format` off plan code snippets shown indented inside list items
(commits ec6682b, 4b6e945).

Review Focus candidates (inputs the tests above do not fully pin):

- A hook that calls `ex.snapshot()` itself or `await ex.stop_tree()`: must
  not deadlock (the checkpoint lock is not the worker-pool lock) and a stop
  from the hook ends the run CANCELLED with a terminal call.
- A hook that is slow while the dynamic pool shrinks: the worker in the call
  counts as busy and must not be sent a sentinel; `queue.join()` must not
  return before the call ends.
- A cycle (a node that runs twice): one call per `node_finished`, so the
  count follows the run count.
- A failing node whose children were already queued by another parent: the
  per-node call failing must not queue children; readiness on resume picks
  them up.
- `yielding()` consumer that stops early: no terminal call and no exception
  from the generator's cleanup.

---

## File structure

| File | Change | Responsibility |
|---|---|---|
| `grafo/executor.py` | Modify | `_check_on_checkpoint()` (module level); `on_checkpoint` on `__init__` and `restore()`; `__checkpoint()`, `__end_run()`, `__mark_ended()` returning a bool; the worker's call site; `_restored_running` and the widened `resume()` gate; docstrings. |
| `tests/test_checkpoint.py` | Create | Every test of this card (T1-T17 and the five Review Focus tests). |

Map from the spec's test numbers to test names:

| Spec | Test | Task |
|---|---|---|
| T1 | `test_on_checkpoint_must_be_callable` | 1 |
| T2 | `test_checkpoint_calls_for_a_small_tree` | 1 |
| T3 | `test_checkpoint_calls_with_a_failing_node` | 1 |
| T4 | `test_no_hook_changes_nothing` | 1 |
| T5 | `test_crash_restore_from_last_call_and_resume` | 3 |
| T6 | `test_crash_save_with_a_running_node_reruns_it` | 3 |
| T7 | `test_failing_hook_fails_the_run` | 2 |
| T8 | `test_failing_hook_stops_other_branches` | 2 |
| T9 | `test_hook_that_always_fails` | 2 |
| T10 | `test_failing_terminal_call_turns_completed_into_failed` | 2 |
| T11 | `test_failing_terminal_call_after_stop` | 2 |
| T12 | `test_snapshot_failure_inside_checkpoint_fails_the_run` | 2 |
| T13 | `test_non_awaitable_hook_fails_the_run` | 2 |
| T14 | `test_calls_never_overlap` | 1 |
| T15 | `test_restore_wires_the_hook_and_resume_calls_it` | 1 |
| T16 | `test_yielding_calls_the_hook` | 1 |
| T17 | `test_resume_running_state_only_once` | 3 |

The spec's handoff put the parameter, the per-node calls and the failure handling in Task 1 and the terminal call in Task 2. This plan moves the terminal call into Task 1 and the failure handling into Task 2: T2, T3, T7 and most other tests assert the terminal call, so a Task 1 without it could not pass its own tests, and failure handling (R6, R7) is the part a reviewer is most likely to reject on its own.

---

### Task 1: `on_checkpoint` parameter, per-node calls and the terminal call

**Files:**
- Modify: `grafo/executor.py` (import line 8; new function before `class TreeExecutor` at line 374; class docstring lines 382-390; `__init__` lines 392-425; `restore()` lines 590-647; `__worker()` lines 706-772; `__mark_ended()` lines 808-824; `run()` line 868; `resume()` line 934; `yielding()` line 980)
- Create: `tests/test_checkpoint.py`

**Interfaces:**
- Consumes: `TreeExecutor.snapshot(codec=None) -> RunState`, `TreeExecutor.restore(state, *, codec=None, clock=None)`, `RunState`, `RunStatus`, `NodeStatus`, `TaskRegistry.register(name, fn)` (all existing).
- Produces:
  - `TreeExecutor.__init__(self, uuid=None, description="", roots=None, clock=None, on_checkpoint: Callable[[RunState], Awaitable[Any]] | None = None)`.
  - `TreeExecutor.restore(cls, state, *, codec=None, clock=None, on_checkpoint=None) -> TreeExecutor`.
  - `_check_on_checkpoint(value: Any) -> None` (module level; raises `TypeError`).
  - Attributes `self._on_checkpoint` and `self._checkpoint_lock: asyncio.Lock`.
  - `async def __checkpoint(self) -> bool` (Task 2 changes its body; it already returns `True`).
  - `async def __end_run(self) -> None` (Task 2 changes its body).
  - `def __mark_ended(self) -> bool` (True when it appended the terminal event).
  - Test helpers in `tests/test_checkpoint.py` that Tasks 2 and 3 use: `START`, `TERMINAL`, `TickClock`, `FixedClock`, `registered_task(name)`, `counting_task(name, counts, delay=0.0)`, `saved_node(task="t", **fields)`, `chain(*names) -> list[Node]`, `Recorder(fail=None, delay=0.0)` with `.states`, `.calls`, `.blobs`, `.raised`, `.max_active`, `last(state) -> (type, node)`, `assert_prefixes(recorder)`, `run(ex)`, `resume(ex)`, `consume(ex, into)`, `assert_gapless(ex)`.

- [ ] **Step 1: Write the failing tests**

Create `tests/test_checkpoint.py` with exactly this content:

```python
"""`on_checkpoint` is an async hook that `TreeExecutor` awaits with a new
`RunState` after every `node_finished` and `node_failed` event and once when
the run ends. Calls never overlap. A failing call fails the run like a node
error. A state saved before the run ended (status `running`) can be restored
and resumed once: finished nodes do not run again and nodes that were running
run again from their start."""

import asyncio
import inspect
import itertools
import json
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Any

import pytest

from grafo import (
    HookRegistry,
    Node,
    NodeState,
    NodeStatus,
    RunState,
    RunStatus,
    TaskRegistry,
    TreeExecutor,
)

START = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
TERMINAL = ("completed", "failed", "cancelled")


class TickClock:
    """A fake clock: the n-th call (n from 0) returns START + n seconds."""

    def __init__(self) -> None:
        self.calls = 0

    def __call__(self) -> datetime:
        value = START + timedelta(seconds=self.calls)
        self.calls += 1
        return value


class FixedClock:
    """A fake clock that always returns START. Counts its calls."""

    def __init__(self) -> None:
        self.calls = 0

    def __call__(self) -> datetime:
        self.calls += 1
        return START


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


def counting_task(
    name: str, counts: dict[str, int], delay: float = 0.0
) -> Callable[..., Any]:
    """A new coroutine function registered as `name`: it adds 1 to
    `counts[name]`, sleeps `delay` seconds and returns `name`."""

    async def coroutine(**kwargs: Any) -> str:
        counts[name] = counts.get(name, 0) + 1
        await asyncio.sleep(delay)
        return name

    TaskRegistry.register(name, coroutine)
    return coroutine


def saved_node(task: str = "t", **fields: Any) -> NodeState:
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


async def chain(*names: str) -> list[Node]:
    """Nodes `names[0] -> names[1] -> ...`, each running a registered task
    named after its uuid."""
    nodes = [Node(registered_task(name), uuid=name, timeout=5) for name in names]
    for parent, child in itertools.pairwise(nodes):
        await parent.connect(child)
    return nodes


class Recorder:
    """An `on_checkpoint` hook that records every call: the state, its
    `(status, event types, event seqs)` and its JSON text. Sleeps `delay`
    seconds per call. When `fail(state, number)` (number counts calls from 1)
    is true, the call raises a new RuntimeError("store down"), kept in
    `raised`. `max_active` is the most calls ever in progress at once."""

    def __init__(
        self,
        fail: Callable[[RunState, int], bool] | None = None,
        delay: float = 0.0,
    ) -> None:
        self.fail = fail
        self.delay = delay
        self.states: list[RunState] = []
        self.calls: list[tuple[RunStatus, list[str], list[int]]] = []
        self.blobs: list[str] = []
        self.raised: list[Exception] = []
        self.active = 0
        self.max_active = 0

    async def __call__(self, state: RunState) -> None:
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        try:
            self.states.append(state)
            self.calls.append(
                (
                    state.status,
                    [e.type for e in state.events],
                    [e.seq for e in state.events],
                )
            )
            self.blobs.append(json.dumps(state.to_dict(), allow_nan=False))
            if self.delay:
                await asyncio.sleep(self.delay)
            if self.fail is not None and self.fail(state, len(self.states)):
                error = RuntimeError("store down")
                self.raised.append(error)
                raise error
        finally:
            self.active -= 1


def last(state: RunState) -> tuple[str, str | None]:
    """The type and the node of the state's last event."""
    event = state.events[-1]
    return (event.type, event.node)


def assert_prefixes(recorder: Recorder) -> None:
    """Each call's `seq` list is a prefix of the next call's."""
    for (_, _, before), (_, _, after) in itertools.pairwise(recorder.calls):
        assert after[: len(before)] == before


async def run(executor: TreeExecutor) -> list:
    """`executor.run()`, failing the test after 3 seconds."""
    return await asyncio.wait_for(executor.run(), timeout=3.0)


async def resume(executor: TreeExecutor) -> list:
    """`executor.resume()`, failing the test after 3 seconds."""
    return await asyncio.wait_for(executor.resume(), timeout=3.0)


async def consume(executor: TreeExecutor, into: list) -> None:
    """Reads `executor.yielding()` to its end into `into`, failing the test
    after 3 seconds."""

    async def read() -> None:
        async for item in executor.yielding():
            into.append(item)

    await asyncio.wait_for(read(), timeout=3.0)


def assert_gapless(executor: TreeExecutor) -> None:
    seqs = [e.seq for e in executor.events]
    assert seqs == list(range(1, len(seqs) + 1))


# --- the parameter (unit) -------------------------------------------------------


def test_on_checkpoint_must_be_callable():
    with pytest.raises(TypeError) as info:
        TreeExecutor(on_checkpoint=42)
    assert str(info.value) == "on_checkpoint must be an async callable or None, got int"

    registered_task("t")
    state = RunState(
        run_id="run-1",
        status=RunStatus.FAILED,
        saved_at=START,
        roots=["a"],
        nodes={"a": saved_node()},
    )
    with pytest.raises(TypeError) as info:
        TreeExecutor.restore(state, on_checkpoint="x")
    assert str(info.value) == "on_checkpoint must be an async callable or None, got str"

    TreeExecutor(on_checkpoint=None)
    init = list(inspect.signature(TreeExecutor.__init__).parameters.values())
    assert init[-1].name == "on_checkpoint"
    assert init[-1].default is None
    restore = inspect.signature(TreeExecutor.restore).parameters["on_checkpoint"]
    assert restore.kind is inspect.Parameter.KEYWORD_ONLY
    assert restore.default is None


# --- calls during a run (integration) -------------------------------------------


@pytest.mark.asyncio
async def test_checkpoint_calls_for_a_small_tree():
    a, b, c = await chain("a", "b", "c")
    recorder = Recorder()
    executor = TreeExecutor(
        uuid="run-2", roots=[a], clock=TickClock(), on_checkpoint=recorder
    )

    await run(executor)

    assert executor.status is RunStatus.COMPLETED
    assert [last(s) for s in recorder.states] == [
        ("node_finished", "a"),
        ("node_finished", "b"),
        ("node_finished", "c"),
        ("completed", None),
    ]
    assert [s.status for s in recorder.states] == [
        RunStatus.RUNNING,
        RunStatus.RUNNING,
        RunStatus.RUNNING,
        RunStatus.COMPLETED,
    ]
    first = recorder.states[0]
    assert first.nodes["a"].status is NodeStatus.DONE
    assert first.nodes["b"].status is NodeStatus.PENDING  # not queued yet
    assert all(e.node != "b" for e in first.events)
    assert_prefixes(recorder)
    assert len({id(s) for s in recorder.states}) == 4
    assert recorder.states[-1].events == executor.events
    assert [a.runs, b.runs, c.runs] == [1, 1, 1]
    assert_gapless(executor)


@pytest.mark.asyncio
async def test_checkpoint_calls_with_a_failing_node():
    async def broken() -> str:
        await asyncio.sleep(0.01)  # so that `ok` is running when this fails
        raise ValueError("boom")

    counts: dict[str, int] = {}
    TaskRegistry.register("bad", broken)  # so that snapshot() can save it
    r = Node(registered_task("r"), uuid="r", timeout=5)
    bad = Node(broken, uuid="bad", timeout=5)
    ok = Node(counting_task("ok", counts, delay=0.05), uuid="ok", timeout=5)
    await r.connect(bad)
    await r.connect(ok)
    recorder = Recorder()
    executor = TreeExecutor(
        uuid="run-3", roots=[r], clock=TickClock(), on_checkpoint=recorder
    )

    await run(executor)

    assert executor.status is RunStatus.FAILED
    assert [last(s) for s in recorder.states] == [
        ("node_finished", "r"),
        ("node_failed", "bad"),
        ("node_finished", "ok"),
        ("failed", None),
    ]
    second = recorder.states[1]
    assert second.nodes["bad"].status is NodeStatus.FAILED
    assert [(e.node, e.type, e.message) for e in second.errors] == [
        ("bad", "ValueError", "boom")
    ]
    assert recorder.states[-1].status is RunStatus.FAILED
    assert counts == {"ok": 1}
    assert_prefixes(recorder)


@pytest.mark.asyncio
async def test_no_hook_changes_nothing():
    task_a = registered_task("a")
    task_b = registered_task("b")

    async def noop_hook(state: RunState) -> None:
        return None

    async def run_chain(**extra: Any) -> tuple[TreeExecutor, FixedClock, list[Node]]:
        a = Node(task_a, uuid="a", timeout=5)
        b = Node(task_b, uuid="b", timeout=5)
        await a.connect(b)
        clock = FixedClock()
        executor = TreeExecutor(uuid="run-4", roots=[a], clock=clock, **extra)
        await run(executor)
        return executor, clock, [a, b]

    base, base_clock, base_nodes = await run_chain()
    unset, unset_clock, unset_nodes = await run_chain(on_checkpoint=None)
    hooked, hooked_clock, hooked_nodes = await run_chain(on_checkpoint=noop_hook)

    base_types = [e.type for e in base.events]
    base_node_states = [(n.status, n.runs) for n in base_nodes]
    for executor, nodes in ((unset, unset_nodes), (hooked, hooked_nodes)):
        assert [e.type for e in executor.events] == base_types
        assert executor.status is base.status is RunStatus.COMPLETED
        assert [(n.status, n.runs) for n in nodes] == base_node_states
    assert unset_clock.calls == base_clock.calls
    assert hooked_clock.calls == base_clock.calls + 3  # one snapshot per call


@pytest.mark.asyncio
async def test_calls_never_overlap():
    root = Node(registered_task("root"), uuid="root", timeout=5)
    for i in range(4):
        await root.connect(Node(registered_task(f"c{i}"), uuid=f"c{i}", timeout=5))
    recorder = Recorder(delay=0.02)
    executor = TreeExecutor(
        uuid="run-14", roots=[root], clock=TickClock(), on_checkpoint=recorder
    )

    await run(executor)

    assert executor.status is RunStatus.COMPLETED
    assert recorder.max_active == 1
    assert len(recorder.calls) == 5 + 1
    assert last(recorder.states[-1]) == ("completed", None)
    assert_prefixes(recorder)


@pytest.mark.asyncio
async def test_restore_wires_the_hook_and_resume_calls_it():
    async def broken() -> str:
        raise ValueError("boom")

    TaskRegistry.register("bad", broken)
    r = Node(registered_task("r"), uuid="r", timeout=5)
    bad = Node(broken, uuid="bad", timeout=5)
    await r.connect(bad)
    live = TreeExecutor(uuid="run-15", roots=[r], clock=TickClock())
    await run(live)
    assert live.status is RunStatus.FAILED
    blob = json.dumps(live.snapshot().to_dict(), allow_nan=False)

    TaskRegistry.clear()
    registered_task("r")
    registered_task("bad")  # the fixed task, under the same name
    recorder = Recorder()
    executor = TreeExecutor.restore(
        RunState.from_dict(json.loads(blob)),
        clock=TickClock(),
        on_checkpoint=recorder,
    )
    assert recorder.calls == []

    await resume(executor)

    assert executor.status is RunStatus.COMPLETED
    assert [last(s) for s in recorder.states] == [
        ("node_finished", "bad"),
        ("completed", None),
    ]
    assert [s.status for s in recorder.states] == [
        RunStatus.RUNNING,
        RunStatus.COMPLETED,
    ]
    assert "resumed" in recorder.calls[0][1]
    assert_prefixes(recorder)


@pytest.mark.asyncio
async def test_yielding_calls_the_hook():
    a, b = await chain("a", "b")
    consumed: list[Any] = []
    seen: list[tuple[RunStatus, int]] = []

    async def hook(state: RunState) -> None:
        seen.append((state.status, len(consumed)))

    executor = TreeExecutor(
        uuid="run-16", roots=[a], clock=TickClock(), on_checkpoint=hook
    )

    await consume(executor, consumed)

    assert consumed == [a, b]
    assert len(seen) == 3
    assert seen[-1] == (RunStatus.COMPLETED, 2)  # after the last item was yielded
    assert executor.events[-1].type == "completed"


@pytest.mark.asyncio
async def test_yielding_stopped_early_makes_no_terminal_call():
    a, _ = await chain("a", "b")
    recorder = Recorder()
    executor = TreeExecutor(
        uuid="run-early", roots=[a], clock=TickClock(), on_checkpoint=recorder
    )

    stream = executor.yielding()
    first = await asyncio.wait_for(stream.__anext__(), timeout=3.0)
    await stream.aclose()
    await asyncio.sleep(0.05)  # let the workers finish what was queued

    assert first is a
    assert executor.status is RunStatus.RUNNING
    assert all(e.type not in TERMINAL for e in executor.events)
    assert all(last(s)[0] not in TERMINAL for s in recorder.states)
    calls = len(recorder.calls)
    await executor.stop_tree()  # so that the idle workers exit
    await asyncio.sleep(0.01)
    assert len(recorder.calls) == calls


@pytest.mark.asyncio
async def test_hook_can_snapshot_and_stop_the_tree():
    a, b = await chain("a", "b")
    holder: dict[str, Any] = {}
    seen: list[RunState] = []

    async def hook(state: RunState) -> None:
        seen.append(state)
        if len(seen) == 1:
            holder["inner"] = holder["executor"].snapshot()
            await holder["executor"].stop_tree()

    executor = TreeExecutor(
        uuid="run-stop", roots=[a], clock=TickClock(), on_checkpoint=hook
    )
    holder["executor"] = executor

    await run(executor)

    assert executor.status is RunStatus.CANCELLED
    assert executor.errors == []
    assert b.runs == 0
    assert holder["inner"].status is RunStatus.RUNNING
    assert len(seen) == 2
    assert seen[-1].status is RunStatus.CANCELLED
    assert last(seen[-1]) == ("cancelled", None)


@pytest.mark.asyncio
async def test_slow_hook_keeps_its_worker_busy():
    root = Node(registered_task("root"), uuid="root", timeout=5)
    children = [Node(registered_task(n), uuid=n, timeout=5) for n in ("x", "y", "z")]
    for child in children:
        await root.connect(child)
    seen: list[RunState] = []

    async def hook(state: RunState) -> None:
        seen.append(state)
        if last(state) == ("node_finished", "x"):
            await asyncio.sleep(0.05)  # the pool resizes while this call waits

    executor = TreeExecutor(
        uuid="run-slow", roots=[root], clock=TickClock(), on_checkpoint=hook
    )

    await run(executor)

    assert executor.status is RunStatus.COMPLETED
    assert [child.runs for child in children] == [1, 1, 1]
    assert len(seen) == 4 + 1
    assert last(seen[-1]) == ("completed", None)
    assert all(node.status is NodeStatus.DONE for node in seen[-1].nodes.values())


@pytest.mark.asyncio
async def test_hook_may_change_its_state():
    a, _ = await chain("a", "b")

    async def hook(state: RunState) -> None:
        state.events.clear()
        state.nodes.clear()
        state.roots.clear()
        state.errors.clear()

    executor = TreeExecutor(
        uuid="run-change", roots=[a], clock=TickClock(), on_checkpoint=hook
    )

    await run(executor)

    assert executor.status is RunStatus.COMPLETED
    assert [e.type for e in executor.events] == [
        "run_started",
        "node_started",
        "node_finished",
        "node_started",
        "node_finished",
        "completed",
    ]
    saved = executor.snapshot()
    assert set(saved.nodes) == {"a", "b"}
    assert saved.roots == ["a"]
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `timeout 300 uv run pytest -q tests/test_checkpoint.py`
Expected: FAIL, `11 failed`. The run tests fail with `TypeError: TreeExecutor.__init__() got an unexpected keyword argument 'on_checkpoint'`; T1 catches that `TypeError` and fails on its message assertion.

- [ ] **Step 3: Add `Awaitable` to the import**

In `grafo/executor.py`, line 8, replace

```text
from collections.abc import AsyncGenerator, Callable
```

with

```text
from collections.abc import AsyncGenerator, Awaitable, Callable
```

- [ ] **Step 4: Add the argument check**

In `grafo/executor.py`, directly above `class TreeExecutor(Generic[N]):` (after `_clear_forwarded`, keeping two blank lines on each side), add:

```python
def _check_on_checkpoint(value: Any) -> None:
    """Raises TypeError when `value` is neither None nor callable."""
    if value is not None and not callable(value):
        raise TypeError(
            "on_checkpoint must be an async callable or None, "
            f"got {type(value).__name__}"
        )
```

- [ ] **Step 5: Document the parameter in the class docstring**

In the `TreeExecutor` class docstring, replace

```text
            through it, converted to UTC. It is not called at construction.
    """
```

with

```text
            through it, converted to UTC. It is not called at construction.
        on_checkpoint: Optional; an async callable that takes a `RunState`.
            It is awaited with a new `snapshot()` after every `node_finished`
            and `node_failed` event and once when the run ends; two calls
            never overlap, and a slow save slows the tree.
    """
```

- [ ] **Step 6: Add the parameter to `__init__`**

Replace

```text
        clock: Callable[[], datetime] | None = None,
    ):
        self._uuid = uuid or str(uuid4())
        self._description = description
        self._roots = roots or []
        self._clock = clock
```

with

```text
        clock: Callable[[], datetime] | None = None,
        on_checkpoint: Callable[[RunState], Awaitable[Any]] | None = None,
    ):
        _check_on_checkpoint(on_checkpoint)
        self._uuid = uuid or str(uuid4())
        self._description = description
        self._roots = roots or []
        self._clock = clock
        self._on_checkpoint = on_checkpoint
```

and, at the end of `__init__`, replace

```text
        self._errors_at_resume = 0

    def __repr__(self):
```

with

```text
        self._errors_at_resume = 0
        # ? REASON: on_checkpoint calls never overlap. Not `_lock` (the
        # worker-pool lock), so a hook that stops the tree cannot deadlock.
        self._checkpoint_lock = asyncio.Lock()

    def __repr__(self):
```

- [ ] **Step 7: Add the parameter to `restore()`**

In `restore()`, replace the signature tail

```text
        clock: Callable[[], datetime] | None = None,
    ) -> "TreeExecutor":
```

with

```text
        clock: Callable[[], datetime] | None = None,
        on_checkpoint: Callable[[RunState], Awaitable[Any]] | None = None,
    ) -> "TreeExecutor":
```

In its docstring, replace

```text
        `running` is restored as `ready`. Each saved error becomes a
        `RestoredError`.

        Raises:
            ValueError: a root or an edge end is not in `state.nodes`.
```

with

```text
        `running` is restored as `ready`. Each saved error becomes a
        `RestoredError`. `on_checkpoint` becomes the new executor's hook; it
        is not stored in `state` and `restore()` never calls it.

        Raises:
            TypeError: `on_checkpoint` is neither None nor callable.
            ValueError: a root or an edge end is not in `state.nodes`.
```

Check the argument before anything is built: replace

```text
        _check_structure(state)
        nodes: dict[str, Node] = {}
```

with

```text
        _check_on_checkpoint(on_checkpoint)
        _check_structure(state)
        nodes: dict[str, Node] = {}
```

and pass it to the new executor: replace

```text
            clock=clock,
        )
        executor._status = RunStatus(state.status)
```

with

```text
            clock=clock,
            on_checkpoint=on_checkpoint,
        )
        executor._status = RunStatus(state.status)
```

- [ ] **Step 8: Call the hook from the worker**

Replace the whole `__worker()` method (from `    async def __worker(self):` down to, not including, `    def get_leaves(self) -> list[Node[N]]:`) with the method below. What changes: the node's own `try/except` is nested in an outer `try/finally`; a `finished` flag records success; `await self.__checkpoint()` runs after the node's `node_finished` or `node_failed` event, outside the node's `try` (so a failing save is not a node failure) and inside the outer `try` (so the worker stays busy); the children loop and the "Completed" log line run only when `finished` is true, after the call.

```text
    async def __worker(self):
        """
        A worker that executes the work contained in a Node.
        """
        while True:
            node: Node = await self._queue.get()
            if node is None:
                self._queue.task_done()
                break
            if self._stop.is_set():
                # ? REASON: stop means "run no more nodes", not "exit". Keep
                # draining so queue.join() returns; workers exit only on the
                # None sentinels, which keeps every sentinel consumed.
                self._queue.task_done()
                self._enqueued_nodes.discard(node)
                continue

            self._busy += 1
            node.status = NodeStatus.RUNNING
            node.runs += 1
            finished = False
            try:
                try:
                    self.__log("node_started", node.uuid)
                    # Run the node
                    logger.info(
                        f"{'|   ' * node.metadata.level}\033[4m\033[93mRunning\033[0m {node}"
                    )
                    if inspect.isasyncgenfunction(node.coroutine):
                        async for result in node.run_yielding():
                            self._output.append(result)
                    else:
                        await node.run()
                        self._output.append(node)
                    node.status = NodeStatus.DONE
                    self.__log(
                        "node_finished", node.uuid, {"runtime": node.metadata.runtime}
                    )
                    finished = True
                except Exception as e:  # noqa: BLE001 - isolate failing node coroutines; errors are recorded in executor.errors
                    node.status = NodeStatus.FAILED
                    self.__log(
                        "node_failed",
                        node.uuid,
                        {"type": type(e).__name__, "message": str(e)},
                    )
                    self._errors.append(e)
                    self._error_nodes.append((e, node.uuid))
                    logger.error(
                        f"{'|   ' * (node.metadata.level - 1) + ('|---' if node.metadata.level > 0 else '')}\033[4;31mError\033[0m on {node}: {e}",
                        exc_info=True,
                    )
                    self._stop.set()

                # ? REASON: outside the node's try, so a failing save is not a
                # node failure; while this worker is still busy, so queue.join()
                # cannot return during the call; and before any child is
                # queued, so a failing save stops the tree before a child starts.
                await self.__checkpoint()

                if finished:
                    # Enqueue children only when all of each child's parents have completed
                    for child in node.children:
                        if self._stop.is_set():
                            break
                        if child not in self._enqueued_nodes and all(
                            e.is_set() for e in child._parent_events
                        ):
                            self.__enqueue(child)
                    logger.info(
                        f"{'|   ' * (node.metadata.level - 1) + ('|   ' if node.metadata.level > 0 else '')}\033[92m\033[4mCompleted\033[0m {node} in {node.metadata.runtime} seconds"
                    )
            finally:
                self._busy -= 1  # before adjust, so this worker already reads as idle
                self._queue.task_done()
                self._enqueued_nodes.remove(node)
                await self.__adjust_dynamic_workers(node)
```

- [ ] **Step 9: Add `__checkpoint()` and `__end_run()`, and make `__mark_ended()` report whether it logged**

Replace the whole `__mark_ended()` method (from `    def __mark_ended(self):` down to, not including, `    async def stop_tree(self) -> None:`) with:

```text
    def __mark_ended(self) -> bool:
        """
        Decides the terminal status when a run ends. A node error gives FAILED,
        even after a user stop. Otherwise RUNNING becomes COMPLETED and
        CANCELLED stays CANCELLED. A terminal status never changes again.
        Returns True when it appended the terminal event.
        """
        if self._terminal_logged:
            return False
        if self._status not in (RunStatus.RUNNING, RunStatus.CANCELLED):
            return False
        at = self.__stamp()  # ? REASON: before the decision, so a clock error FAILs
        if len(self._errors) > self._errors_at_resume:
            self._status = RunStatus.FAILED
        elif self._status is RunStatus.RUNNING:
            self._status = RunStatus.COMPLETED
        self._terminal_logged = True
        self.__append(at, self._status.value)
        return True

    async def __checkpoint(self) -> bool:
        """
        Awaits `on_checkpoint` once with a new `snapshot()`, taken inside
        `_checkpoint_lock` so calls never overlap and each call sees every
        event the previous one saw. Does nothing without a hook. Returns
        True.
        """
        if self._on_checkpoint is None:
            return True
        async with self._checkpoint_lock:
            await self._on_checkpoint(self.snapshot())
        return True

    async def __end_run(self) -> None:
        """
        Ends a run: `__mark_ended()`, then, when it appended the terminal
        event, the terminal `on_checkpoint` call.
        """
        if self.__mark_ended():
            await self.__checkpoint()
```

- [ ] **Step 10: End every run through `__end_run()`**

In `run()`, replace

```text
        await asyncio.gather(*self._workers, return_exceptions=True)
        self.__mark_ended()

        end_time = time.perf_counter()
```

with

```text
        await asyncio.gather(*self._workers, return_exceptions=True)
        await self.__end_run()

        end_time = time.perf_counter()
```

In `resume()`, replace

```text
        await asyncio.gather(*self._workers, return_exceptions=True)
        self.__mark_ended()
        return self._output
```

with

```text
        await asyncio.gather(*self._workers, return_exceptions=True)
        await self.__end_run()
        return self._output
```

In `yielding()`, replace

```text
            yield self._output.pop(0)
        self.__mark_ended()
```

with

```text
            yield self._output.pop(0)
        await self.__end_run()
```

After this step `grep -n "__mark_ended()" grafo/executor.py` shows exactly one call, inside `__end_run()`.

- [ ] **Step 11: Run the new tests to verify they pass**

Run: `timeout 300 uv run pytest -q tests/test_checkpoint.py`
Expected: PASS, `11 passed`.

- [ ] **Step 12: Run the whole suite and the linters**

Run: `timeout 300 uv run pytest -q tests/ && uv run ruff check . && uv run ruff format --check .`
Expected: `441 passed`; `All checks passed!`; `... files already formatted`. If `ruff format --check` reports `grafo/executor.py` or `tests/test_checkpoint.py`, run `uv run ruff format grafo/executor.py tests/test_checkpoint.py` (only those two files) and run the check again.

- [ ] **Step 13: Commit**

```bash
git add grafo/executor.py tests/test_checkpoint.py
git commit -m "feat: await on_checkpoint after each node event and at the run end"
```

---

### Task 2: a failing hook fails the run (R6, R7)

**Files:**
- Modify: `grafo/executor.py` (class docstring `on_checkpoint` entry; `__checkpoint()`; `__end_run()`)
- Modify: `tests/test_checkpoint.py` (import list; new section appended at the end)

**Interfaces:**
- Consumes: from Task 1, `async def __checkpoint(self) -> bool`, `async def __end_run(self) -> None`, `def __mark_ended(self) -> bool`, the worker call site, and the test helpers `Recorder(fail=...)`, `chain`, `counting_task`, `registered_task`, `last`, `run`, `resume`, `assert_gapless`, `TickClock`.
- Produces: `__checkpoint()` returns `False` when the call raised an `Exception` (recorded in `self._errors` with no node, logged, `self._stop` set) and `True` otherwise. `__end_run()` turns COMPLETED/CANCELLED into FAILED with one extra `failed` event when the terminal call fails. No new names.

- [ ] **Step 1: Write the failing tests**

In `tests/test_checkpoint.py`, in the `from grafo import (...)` list, replace

```text
    TreeExecutor,
)
```

with

```text
    TreeExecutor,
    UnserializableNodeError,
)
```

Then append this section at the end of the file (keep two blank lines before the first comment line):

```python
# --- a failing hook (integration) -----------------------------------------------


@pytest.mark.asyncio
async def test_failing_hook_fails_the_run():
    a, b = await chain("a", "b")
    recorder = Recorder(fail=lambda state, number: number == 1)
    executor = TreeExecutor(
        uuid="run-7", roots=[a], clock=TickClock(), on_checkpoint=recorder
    )

    await run(executor)

    assert executor.status is RunStatus.FAILED
    assert len(executor.errors) == 1
    assert executor.errors[0] is recorder.raised[0]
    assert (a.status, a.runs) == (NodeStatus.DONE, 1)
    assert (b.status, b.runs) == (NodeStatus.PENDING, 0)
    assert [e.type for e in executor.events] == [
        "run_started",
        "node_started",
        "node_finished",
        "failed",
    ]
    assert executor.snapshot().errors[0].node is None
    assert len(recorder.calls) == 2
    assert recorder.states[-1].status is RunStatus.FAILED


@pytest.mark.asyncio
async def test_failing_hook_stops_other_branches():
    counts: dict[str, int] = {}
    r = Node(registered_task("r"), uuid="r", timeout=5)
    slow = Node(counting_task("slow", counts, delay=0.1), uuid="slow", timeout=5)
    fast = Node(registered_task("fast"), uuid="fast", timeout=5)
    late = Node(registered_task("late"), uuid="late", timeout=5)
    await r.connect(slow)
    await r.connect(fast)
    await fast.connect(late)
    recorder = Recorder(
        fail=lambda state, number: last(state) == ("node_finished", "fast")
    )
    executor = TreeExecutor(
        uuid="run-8", roots=[r], clock=TickClock(), on_checkpoint=recorder
    )

    await run(executor)

    assert executor.status is RunStatus.FAILED
    assert (slow.status, slow.runs) == (NodeStatus.DONE, 1)
    assert late.runs == 0
    assert len(recorder.raised) == 1
    assert executor.errors == recorder.raised
    assert [last(s) for s in recorder.states] == [
        ("node_finished", "r"),
        ("node_finished", "fast"),
        ("node_finished", "slow"),
        ("failed", None),
    ]


@pytest.mark.asyncio
async def test_hook_that_always_fails():
    r = Node(registered_task("r"), uuid="r", timeout=5)
    a = Node(registered_task("a"), uuid="a", timeout=5)
    b = Node(registered_task("b"), uuid="b", timeout=5)
    await r.connect(a)
    await r.connect(b)
    recorder = Recorder(fail=lambda state, number: True)
    executor = TreeExecutor(
        uuid="run-9", roots=[r], clock=TickClock(), on_checkpoint=recorder
    )

    await run(executor)

    assert executor.status is RunStatus.FAILED
    assert len(recorder.calls) == 2  # after `r`, and the terminal call
    assert executor.errors == recorder.raised
    assert [e.type for e in executor.events].count("failed") == 1
    assert [a.runs, b.runs] == [0, 0]


@pytest.mark.asyncio
async def test_failing_terminal_call_turns_completed_into_failed():
    a, _ = await chain("a", "b")
    failing = {"on": True}
    recorder = Recorder(
        fail=lambda state, number: failing["on"] and state.status is RunStatus.COMPLETED
    )
    executor = TreeExecutor(
        uuid="run-10", roots=[a], clock=TickClock(), on_checkpoint=recorder
    )

    await run(executor)

    assert executor.status is RunStatus.FAILED
    assert [e.type for e in executor.events][-2:] == ["completed", "failed"]
    assert len(recorder.raised) == 1
    assert executor.errors == recorder.raised
    assert len(recorder.calls) == 2 + 1
    assert last(recorder.states[-1]) == ("completed", None)
    assert executor.snapshot().summary()["status"] == "failed"
    assert_gapless(executor)
    failed_seq = executor.events[-1].seq

    failing["on"] = False
    out = await resume(executor)

    assert out == []
    assert executor.status is RunStatus.COMPLETED
    assert [e.type for e in executor.events if e.seq > failed_seq] == [
        "resumed",
        "completed",
    ]
    assert len(recorder.calls) == 4
    assert recorder.states[-1].status is RunStatus.COMPLETED


@pytest.mark.asyncio
async def test_failing_terminal_call_after_stop():
    async def stopped_run(name: str, recorder: Recorder) -> TreeExecutor:
        holder: dict[str, TreeExecutor] = {}

        async def stopper() -> str:
            await holder["executor"].stop_tree()
            return name

        TaskRegistry.register(name, stopper)
        a = Node(stopper, uuid="a", timeout=5)
        b = Node(registered_task(f"{name}-b"), uuid="b", timeout=5)
        await a.connect(b)
        executor = TreeExecutor(
            uuid=name, roots=[a], clock=TickClock(), on_checkpoint=recorder
        )
        holder["executor"] = executor
        await run(executor)
        assert b.runs == 0
        return executor

    # Not on state.status: stop_tree() sets CANCELLED at once, so the call
    # after `node_finished a` already has status `cancelled`.
    failing = Recorder(fail=lambda state, number: last(state)[0] == "cancelled")
    executor = await stopped_run("run-11a", failing)

    assert executor.status is RunStatus.FAILED
    assert [e.type for e in executor.events][-2:] == ["cancelled", "failed"]
    assert executor.errors == failing.raised
    assert len(failing.raised) == 1
    assert len(failing.calls) == 2

    quiet = Recorder()
    executor = await stopped_run("run-11b", quiet)

    assert executor.status is RunStatus.CANCELLED
    assert [s.status for s in quiet.states] == [
        RunStatus.CANCELLED,
        RunStatus.CANCELLED,
    ]
    assert last(quiet.states[0]) == ("node_finished", "a")
    assert last(quiet.states[1]) == ("cancelled", None)


@pytest.mark.asyncio
async def test_snapshot_failure_inside_checkpoint_fails_the_run():
    async def unregistered() -> str:
        return "x"

    a = Node(unregistered, uuid="a", timeout=5)
    recorder = Recorder()
    executor = TreeExecutor(
        uuid="run-12", roots=[a], clock=TickClock(), on_checkpoint=recorder
    )

    await run(executor)

    assert executor.status is RunStatus.FAILED
    assert recorder.calls == []  # snapshot() fails before the hook is called
    # One error from the call after `node_finished a`, one from the terminal call.
    assert len(executor.errors) == 2
    assert all(isinstance(e, UnserializableNodeError) for e in executor.errors)
    assert [e.type for e in executor.events] == [
        "run_started",
        "node_started",
        "node_finished",
        "failed",
    ]


@pytest.mark.asyncio
async def test_non_awaitable_hook_fails_the_run():
    a = Node(registered_task("a"), uuid="a", timeout=5)
    executor = TreeExecutor(
        uuid="run-13",
        roots=[a],
        clock=TickClock(),
        on_checkpoint=lambda state: None,
    )

    await run(executor)

    assert executor.status is RunStatus.FAILED
    assert a.status is NodeStatus.DONE
    assert len(executor.errors) == 2
    assert all(isinstance(e, TypeError) for e in executor.errors)


@pytest.mark.asyncio
async def test_resume_after_failing_hook_runs_the_unqueued_child():
    a, b = await chain("a", "b")
    recorder = Recorder(fail=lambda state, number: number == 1)
    executor = TreeExecutor(
        uuid="run-requeue", roots=[a], clock=TickClock(), on_checkpoint=recorder
    )
    await run(executor)
    assert executor.status is RunStatus.FAILED
    assert b.runs == 0

    out = await resume(executor)

    assert out == [b]
    assert executor.status is RunStatus.COMPLETED
    assert [a.runs, b.runs] == [1, 1]
    assert [last(s) for s in recorder.states[-2:]] == [
        ("node_finished", "b"),
        ("completed", None),
    ]
    assert_gapless(executor)
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `timeout 300 uv run pytest -q tests/test_checkpoint.py`
Expected: FAIL, `8 failed, 11 passed`. Without failure handling the hook's exception kills the worker or propagates out of `run()`: for example `test_failing_hook_fails_the_run` fails with `assert <RunStatus.COMPLETED: 'completed'> is <RunStatus.FAILED: 'failed'>`, and `test_hook_that_always_fails` with `RuntimeError: store down`.

- [ ] **Step 3: Record a failing call as an error and stop the tree**

In `grafo/executor.py`, replace the whole `__checkpoint()` and `__end_run()` methods (from `    async def __checkpoint(self) -> bool:` down to, not including, `    async def stop_tree(self) -> None:`) with:

```text
    async def __checkpoint(self) -> bool:
        """
        Awaits `on_checkpoint` once with a new `snapshot()`, taken inside
        `_checkpoint_lock` so calls never overlap and each call sees every
        event the previous one saw. Does nothing without a hook.

        Any Exception (from the hook, from `snapshot()`, or because the hook
        returned something not awaitable) is recorded in `errors` with no
        node, logged, and stops the tree like a node error. Returns False
        when the call failed, True otherwise.
        """
        if self._on_checkpoint is None:
            return True
        async with self._checkpoint_lock:
            try:
                await self._on_checkpoint(self.snapshot())
            except Exception as e:  # noqa: BLE001 - a failing save stops the tree like a node error
                self._errors.append(e)
                logger.error(f"Checkpoint failed: {e}", exc_info=True)
                self._stop.set()
                return False
        return True

    async def __end_run(self) -> None:
        """
        Ends a run: `__mark_ended()`, then, when it appended the terminal
        event, the terminal `on_checkpoint` call. If that call fails, a
        COMPLETED or CANCELLED run becomes FAILED with one more `failed`
        event (the hook already saw the first terminal event); the hook is
        not called again.
        """
        if not self.__mark_ended():
            return
        if await self.__checkpoint():
            return
        if self._status in (RunStatus.COMPLETED, RunStatus.CANCELLED):
            at = self.__stamp()
            self._status = RunStatus.FAILED
            self.__append(at, RunStatus.FAILED.value)
```

- [ ] **Step 4: Document the failure in the class docstring**

In the `TreeExecutor` class docstring, replace

```text
            and `node_failed` event and once when the run ends; two calls
            never overlap, and a slow save slows the tree.
    """
```

with

```text
            and `node_failed` event and once when the run ends; two calls
            never overlap, and a slow save slows the tree. An exception from
            it is recorded in `errors` and fails the run like a node error.
    """
```

- [ ] **Step 5: Run the new tests to verify they pass**

Run: `timeout 300 uv run pytest -q tests/test_checkpoint.py`
Expected: PASS, `19 passed`.

- [ ] **Step 6: Run the whole suite and the linters**

Run: `timeout 300 uv run pytest -q tests/ && uv run ruff check . && uv run ruff format --check .`
Expected: `449 passed`; `All checks passed!`; `... files already formatted`. If `ruff format --check` reports one of the two changed files, run `uv run ruff format grafo/executor.py tests/test_checkpoint.py` and check again.

- [ ] **Step 7: Commit**

```bash
git add grafo/executor.py tests/test_checkpoint.py
git commit -m "feat: a failing on_checkpoint call fails the run like a node error"
```

---

### Task 3: resume a crash save (R8, R9)

**Files:**
- Modify: `grafo/executor.py` (`__init__` end; `restore()` docstring and body; `resume()` docstring, status gate and the line after the clock read)
- Modify: `tests/test_checkpoint.py` (import list; new section appended at the end)

**Interfaces:**
- Consumes: from Task 1, `TreeExecutor.restore(..., on_checkpoint=...)` and the test helpers `Recorder`, `counting_task`, `saved_node`, `last`, `run`, `resume`, `assert_gapless`, `TickClock`, `FixedClock`, `START`; existing `_ready_nodes()` rules A-D and `resume()`.
- Produces: attribute `self._restored_running: bool` (set by `restore()` when the saved status is `running`, cleared by `resume()` right after its clock read). `resume()` accepts FAILED, PAUSED, or RUNNING with `_restored_running` true. Test helpers `log(*entries)` and `roundtrip(state)`.

- [ ] **Step 1: Write the failing tests**

In `tests/test_checkpoint.py`, in the `from grafo import (...)` list, replace

```text
from grafo import (
    HookRegistry,
```

with

```text
from grafo import (
    Event,
    HookRegistry,
```

and replace

```text
    RunStatus,
    TaskRegistry,
```

with

```text
    RunStatus,
    RunStatusError,
    TaskRegistry,
```

Then append this section at the end of the file (keep two blank lines before the first comment line):

```python
# --- crash recovery (integration) -----------------------------------------------


def log(*entries: tuple[str, str | None]) -> list[Event]:
    """Events from `(type, node)` pairs, with `seq` 1, 2, ... and `at` START.
    `node_finished` gets `{"runtime": 0.0}`."""
    events = []
    for seq, (kind, node) in enumerate(entries, start=1):
        data = {"runtime": 0.0} if kind == "node_finished" else None
        events.append(Event(seq=seq, at=START, type=kind, node=node, data=data))
    return events


def roundtrip(state: RunState) -> RunState:
    """`state` after `to_dict()`, a JSON text round trip and `from_dict()`."""
    return RunState.from_dict(json.loads(json.dumps(state.to_dict(), allow_nan=False)))


@pytest.mark.asyncio
async def test_crash_restore_from_last_call_and_resume():
    old: dict[str, int] = {}
    a, b, c = [Node(counting_task(n, old), uuid=n, timeout=5) for n in "abc"]
    await a.connect(b)
    await b.connect(c)
    recorder = Recorder()
    live = TreeExecutor(
        uuid="run-crash", roots=[a], clock=TickClock(), on_checkpoint=recorder
    )
    await run(live)
    assert last(recorder.states[0]) == ("node_finished", "a")
    blob = recorder.blobs[0]  # the last save before the process died

    TaskRegistry.clear()  # a new process
    new: dict[str, int] = {}
    for name in "abc":
        counting_task(name, new)
    recorder2 = Recorder()
    executor = TreeExecutor.restore(
        RunState.from_dict(json.loads(blob)),
        clock=TickClock(),
        on_checkpoint=recorder2,
    )
    assert executor.status is RunStatus.RUNNING
    assert recorder2.calls == []

    out = await resume(executor)

    a2 = executor.roots[0]
    b2 = a2.children[0]
    c2 = b2.children[0]
    assert executor.status is RunStatus.COMPLETED
    assert new == {"b": 1, "c": 1}
    assert [a2.runs, b2.runs, c2.runs] == [1, 1, 1]
    assert out == [b2, c2]
    assert [(e.type, e.node) for e in executor.events] == [
        ("run_started", None),
        ("node_started", "a"),
        ("node_finished", "a"),
        ("resumed", None),
        ("node_started", "b"),
        ("node_finished", "b"),
        ("node_started", "c"),
        ("node_finished", "c"),
        ("completed", None),
    ]
    assert_gapless(executor)
    assert [last(s) for s in recorder2.states] == [
        ("node_finished", "b"),
        ("node_finished", "c"),
        ("completed", None),
    ]


@pytest.mark.asyncio
async def test_crash_save_with_a_running_node_reruns_it():
    old: dict[str, int] = {}
    r = Node(counting_task("r", old), uuid="r", timeout=5)
    x = Node(counting_task("x", old, delay=0.1), uuid="x", timeout=5)
    y = Node(counting_task("y", old), uuid="y", timeout=5)
    await r.connect(x)
    await r.connect(y)
    recorder = Recorder()
    live = TreeExecutor(
        uuid="run-crash-x", roots=[r], clock=TickClock(), on_checkpoint=recorder
    )
    await run(live)
    index = [last(s) for s in recorder.states].index(("node_finished", "y"))
    saved = recorder.states[index]
    assert [e.type for e in saved.events if e.node == "x"] == ["node_started"]
    assert saved.nodes["x"].status is NodeStatus.READY  # running, saved as ready
    blob = recorder.blobs[index]

    TaskRegistry.clear()  # a new process
    new: dict[str, int] = {}
    for name in "rxy":
        counting_task(name, new)
    executor = TreeExecutor.restore(
        RunState.from_dict(json.loads(blob)), clock=TickClock()
    )

    out = await resume(executor)

    r2 = executor.roots[0]
    x2, y2 = r2.children
    assert executor.status is RunStatus.COMPLETED
    assert new == {"x": 1}
    assert [r2.runs, x2.runs, y2.runs] == [1, 2, 1]
    assert out == [x2]
    assert_gapless(executor)


@pytest.mark.asyncio
async def test_resume_running_state_only_once():
    counts: dict[str, int] = {}
    counting_task("slow", counts, delay=0.05)
    state = RunState(
        run_id="run-crash-twice",
        status=RunStatus.RUNNING,
        saved_at=START,
        roots=["a"],
        nodes={"a": saved_node("slow", status=NodeStatus.READY, runs=1)},
        events=log(("run_started", None), ("node_started", "a")),
    )
    clock = FixedClock()
    executor = TreeExecutor.restore(roundtrip(state), clock=clock)
    assert executor.status is RunStatus.RUNNING

    first = asyncio.create_task(executor.resume())
    await asyncio.sleep(0.01)
    events_before = executor.events
    calls_before = clock.calls
    with pytest.raises(RunStatusError) as info:
        await executor.resume()

    assert info.value.status is RunStatus.RUNNING
    assert str(info.value) == (
        "Cannot resume run 'run-crash-twice': its status is 'running'; "
        "only 'failed' and 'paused' runs can be resumed."
    )
    assert executor.status is RunStatus.RUNNING
    assert executor.events == events_before
    assert clock.calls == calls_before

    out = await asyncio.wait_for(first, timeout=3.0)

    assert out == [executor.roots[0]]
    assert executor.status is RunStatus.COMPLETED
    assert counts == {"slow": 1}
    assert executor.roots[0].runs == 2
    assert [e.type for e in executor.events].count("resumed") == 1
    with pytest.raises(RunStatusError) as info:
        await executor.resume()
    assert info.value.status is RunStatus.COMPLETED
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `timeout 300 uv run pytest -q tests/test_checkpoint.py`
Expected: FAIL, `3 failed, 19 passed`, each with `grafo.errors.RunStatusError: Cannot resume run '...': its status is 'running'; only 'failed' and 'paused' runs can be resumed.`

- [ ] **Step 3: Add the flag**

In `__init__`, replace

```text
        self._checkpoint_lock = asyncio.Lock()

    def __repr__(self):
```

with

```text
        self._checkpoint_lock = asyncio.Lock()
        # ? REASON: restore() built this executor from a state saved while the
        # run was RUNNING (a crash save). resume() accepts it once.
        self._restored_running = False

    def __repr__(self):
```

- [ ] **Step 4: Set the flag in `restore()` and document it**

In `restore()`, replace

```text
        executor._status = RunStatus(state.status)
        for saved_error in state.errors:
```

with

```text
        executor._status = RunStatus(state.status)
        executor._restored_running = executor._status is RunStatus.RUNNING
        for saved_error in state.errors:
```

and in its docstring replace

```text
        is not stored in `state` and `restore()` never calls it.

        Raises:
```

with

```text
        is not stored in `state` and `restore()` never calls it. A state
        saved with status `running` (a crash save) can be resumed once with
        `resume()`.

        Raises:
```

- [ ] **Step 5: Widen the `resume()` gate and clear the flag**

In `resume()`, replace

```text
        status = self._status
        if status not in (RunStatus.FAILED, RunStatus.PAUSED):
```

with

```text
        status = self._status
        crash_save = status is RunStatus.RUNNING and self._restored_running
        if status not in (RunStatus.FAILED, RunStatus.PAUSED) and not crash_save:
```

(the `raise RunStatusError(...)` below it stays exactly as it is), and replace

```text
        resumed_at = self._now()
        ready = _ready_nodes(self._roots, self._events)
```

with

```text
        resumed_at = self._now()
        self._restored_running = False  # ? REASON: a crash save resumes once
        ready = _ready_nodes(self._roots, self._events)
```

The flag is cleared after the clock read, so a failing clock still changes nothing (the crash save can be resumed again), and before the first `await`, so a second `resume()` started while this one runs sees `RUNNING` without the flag and is rejected.

- [ ] **Step 6: Update the `resume()` docstring**

Replace

```text
        the results produced during this call only (`[]` when no node is
        ready).
```

with

```text
        the results produced during this call only (`[]` when no node is
        ready). After a crash, an executor that `restore()` built from a
        state saved while the run was `running` (for example by
        `on_checkpoint`) can be resumed once too.
```

and replace

```text
            RunStatusError: the status is not FAILED or PAUSED. Nothing changes.
```

with

```text
            RunStatusError: the status is not FAILED or PAUSED, and this is
                not an executor that `restore()` built from a `running` state
                and that no `resume()` has started on yet. Nothing changes.
```

- [ ] **Step 7: Run the new tests to verify they pass**

Run: `timeout 300 uv run pytest -q tests/test_checkpoint.py`
Expected: PASS, `22 passed`.

- [ ] **Step 8: Run the whole suite and the linters**

Run: `timeout 300 uv run pytest -q tests/ && uv run ruff check . && uv run ruff format --check .`
Expected: `452 passed`; `All checks passed!`; `... files already formatted`. `tests/test_resume.py::test_resume_rejects_other_statuses` (the `running` and `pausing` cases) passes unchanged.

- [ ] **Step 9: Commit**

```bash
git add grafo/executor.py tests/test_checkpoint.py
git commit -m "feat: resume() accepts a state restored from a crash save, once"
```

---

## Self-review against the spec

**Spec coverage.**

- R1 (parameters, `TypeError`, last / keyword-only, `None` changes nothing, `restore()` passes it and never calls it, no new export): Task 1 Steps 4-7; tests T1, T4, T15.
- R2 (one positional `RunState` from `snapshot()` with no codec, new object per call, only the `saved_at` clock read): Task 1 Step 9 (`__checkpoint`); tests T2 (distinct objects), T4 (exactly +1 clock read per call), `test_hook_may_change_its_state`.
- R3 (after `node_finished` before children are queued; after `node_failed`; once at the end, only when this run end appended the terminal event; count = node events + 1; no call for `run_started`/`node_started`/`resumed`/`snapshot()`/`stop_tree()`/`restore()`; stop still makes the terminal call; `resume()` calls like `run()`; early-stopped `yielding()` makes no terminal call): Task 1 Steps 8-10; tests T2, T3, T15, T16, T11 (quiet half), `test_hook_can_snapshot_and_stop_the_tree`, `test_yielding_stopped_early_makes_no_terminal_call`. A `resume()` that raises `RunStatusError` or a clock error returns before `__end_run()` is reached, so it makes no call (the gate and the clock read are the first two things `resume()` does).
- R4 (no overlap, prefix property, own lock taken before the snapshot): Task 1 Steps 6 and 9; tests T14, T2, T3.
- R5 (worker stays busy, children queued after the call): Task 1 Step 8; tests T2 (`b` still `pending` in call 1), `test_slow_hook_keeps_its_worker_busy`.
- R6 (any `Exception`, including `snapshot()` errors and a non-awaitable return: recorded with no node, logged, tree stops, children not queued, node unchanged, worker survives, run ends FAILED with a terminal call): Task 2 Step 3; tests T7, T8, T9, T12, T13, `test_resume_after_failing_hook_runs_the_unqueued_child`.
- R7 (terminal call fails: recorded; COMPLETED/CANCELLED becomes FAILED with one `failed` event stamped through `__stamp`; FAILED stays; no further call; nothing propagates; resumable): Task 2 Step 3; tests T9, T10, T11.
- R8 (resume a restored `running` state once; a live RUNNING executor and a second concurrent `resume()` rejected with the unchanged message; `pausing` still rejected; docstring): Task 3 Steps 3-6; tests T5, T6, T17, existing `test_resume_rejects_other_statuses`.
- R9 (class docstring `on_checkpoint`, `restore()` docstring): Task 1 Steps 5 and 7, Task 2 Step 4, Task 3 Step 4.
- Error-path table: every row maps to a test above (non-callable → T1; per-node failure → T7/T8; after `node_failed` → covered by the `__checkpoint` path shared with T7, T9's per-node call; snapshot failure → T12; non-awaitable → T13; terminal failure → T10/T11; always fails → T9; crash resume → T5/T6/T17; live RUNNING → existing `reject_running` and T17).
- Files and out-of-scope items: only `grafo/executor.py` and `tests/test_checkpoint.py` change; no codec parameter, no new event type, no `validate()`, no docs pages.

**Placeholder scan.** No "TBD", "TODO", "similar to", or step without its code. Every replaced span is quoted in full.

**Type consistency.** `__checkpoint() -> bool` (Task 1 returns `True`; Task 2 adds `False`), `__end_run() -> None`, `__mark_ended() -> bool`, `_check_on_checkpoint(value) -> None`, `self._on_checkpoint`, `self._checkpoint_lock`, `self._restored_running` are named the same in every task. Test helpers keep one signature: `Recorder(fail: Callable[[RunState, int], bool] | None = None, delay: float = 0.0)`, `counting_task(name, counts, delay=0.0)`, `chain(*names)`, `last(state)`.

**Verification done while planning.** The code in this plan was applied to a scratch copy of commit 4b6e945 task by task: Task 1 tests fail 11/11 before Task 1 and the suite is 441 passed after it; Task 2 is 8 failed / 11 passed before and 449 passed after; Task 3 is 3 failed / 19 passed before and 452 passed after; `ruff check .` and `ruff format --check .` pass at every stage.

**Review Focus.** Five lines, each pinned by a named test in its owning task (four in Task 1, one in Task 2). Considered and left out: a cycle that runs a node twice inside one `run()` (one call per `node_finished` follows from the call site; building a terminating cycle inside `run()` needs a node that disconnects itself, which `tests/test_resume.py` already exercises for `resume()`).
<!-- task-pipeline: validated -->
