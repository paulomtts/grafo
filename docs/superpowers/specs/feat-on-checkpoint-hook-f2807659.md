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
