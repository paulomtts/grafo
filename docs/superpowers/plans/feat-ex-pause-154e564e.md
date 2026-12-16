# `TreeExecutor.pause()` Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add the synchronous `TreeExecutor.pause()`: no new node starts, the running nodes finish, and the run (`run()`, `yielding()` or `resume()`) ends with status PAUSED and a `paused` event, so a later `resume()` on the same executor runs the rest of the tree.

**Architecture:** `pause()` reuses the 0.3.7 stop path. While RUNNING it sets the status to PAUSING, appends `pause_requested` (`{"by": "host"}`) through the recovering clock read `__log`, and sets the stop flag `self._stop`; it awaits nothing and puts no sentinel on the queue. The worker already drops queued nodes and skips the child loop while the stop flag is set, so the worker, `run()`, `yielding()` and `resume()` do not change. `__mark_ended` also accepts PAUSING: with no error since the latest `resume()` it sets PAUSED and appends `paused` **without** setting `_terminal_logged` (`paused` is not terminal); with an error it ends FAILED as today. `stop_tree()` also turns PAUSING into CANCELLED.

**Tech Stack:** Python >= 3.10, stdlib only; pytest + pytest-asyncio (strict mode: every async test needs `@pytest.mark.asyncio`); ruff (it also formats the Python code blocks of `.md` files in this repo); uv.

**Spec:** `docs/superpowers/specs/feat-ex-pause-154e564e.md` (copied in full below, under "The spec", before the tasks).

## Global Constraints

- No new runtime dependency: `pyproject.toml` keeps `dependencies = []` (C12).
- The API only grows; code that never calls `pause()` behaves exactly as before (C12). The whole existing suite passes **without edits**.
- Python >= 3.10 (C12). Do not use `enum.StrEnum`, `asyncio.TaskGroup` or `asyncio.timeout`.
- No new name is exported from `grafo`; `grafo.__all__` is unchanged (R1). No new error class.
- Signature (exact): `def pause(self) -> None`, synchronous (not `async def`), no argument besides `self` (R1).
- `pause()` is a no-op unless `status is RunStatus.RUNNING`: no clock read, no event, no status change, stop flag untouched (R2).
- `pause()` order while RUNNING: status PAUSING, then one `pause_requested` event (`node=None`, `data={"by": "host"}`, clock read through `__stamp`), then `self._stop.set()`. It must not call the async `__shutdown`, put sentinels, cancel tasks, touch node statuses, or raise (R3).
- `ex.pause()` always writes `{"by": "host"}`, also when called from a hook or node (spec, open point "Who is `by`").
- `paused` is not in `_TERMINAL_EVENTS` and must not set `_terminal_logged` (spec handoff hint, R5).
- Do not change the worker, `run()`, `yielding()`, `resume()`, `snapshot()`, `restore()`, `summary()`, `RunState` or the readiness rule (spec Out of scope, R4).
- Every `run()`, `resume()` and full `yielding()` iteration in a test is wrapped in `asyncio.wait_for(..., timeout=3.0)`; running nodes are coordinated with `asyncio.Event` gates, not sleeps (spec Tests).
- Test helpers are copied into `tests/test_pause.py`, never imported from another test module (spec Tests).
- Gates (run under `timeout`): `timeout 300 uv run pytest -q tests/`, `uv run ruff check .`, `uv run ruff format --check .`. No type checker.

## Review Focus

- **A yielding (async-generator) node is running when `pause()` is called.** A person expects every chunk it yields to be returned, its children not to be queued, and a later `resume()` to run the children. Pinned by `test_pause_while_yielding_node_streams` (Task 1).
- **Many queued nodes at pause time (a wide fan-out of 20 children).** All queued nodes are dropped and stay READY, the worker pool drains and `run()` returns (no hang on `queue.join()`), and `resume()` runs each dropped node once. Pinned by `test_pause_drops_wide_fan_out` (Task 1).
- **`ex.snapshot()` taken while PAUSING (from the hook that paused).** It works and saves status `pausing` with `pause_requested` as its last event; the run still ends PAUSED. Pinned by `test_snapshot_while_pausing_saves_pausing` (Task 1).
- **`pause()` called from a node's own coroutine (not a hook), with a working clock.** It returns `None` at once, the node sees PAUSING, finishes DONE with its output kept and returned, and its child is not run. Pinned by `test_pause_from_node_coroutine` (Task 1).
- **A running node times out while PAUSING.** A timeout is an error, and errors win over a pause: the run ends FAILED with `failed`, no `paused`. Pinned by `test_node_timeout_while_pausing_fails` (Task 1).

## Notes for the implementer

- Run everything from the repository root with `uv run` (it uses the project's locked dev dependencies).
- `TreeExecutor` uses name-mangled private methods (`self.__log`, `self.__append`, `self.__stamp`, `self.__shutdown`, `self.__mark_ended`). Inside the class you call them with the double underscore exactly as written in the snippets.
- `__log(kind, node=None, data=None)` reads the clock through `__stamp` and appends one event. `__stamp` never raises once the log has an event: on a clock error it records the error in `self._errors`, sets `self._stop`, and returns the previous event's `at`. While RUNNING the log always has `run_started` or `resumed`, so `pause()` never raises.
- Why `pause()` cannot deadlock from a hook: it is a plain `def` that awaits nothing. The run's own end (`run()` / `yielding()` / `resume()`) waits on `queue.join()` and puts the worker sentinels, exactly as for a normal end.
- Hooks are passed to `Node(...)` as `(callback, None)` tuples and called with keyword arguments only, so a hook reaches the executor through a closure: the tests use `holder: dict[str, TreeExecutor] = {}` and set `holder["ex"]` after the executor is built.
- `snapshot()` needs every coroutine and hook of the tree registered in `TaskRegistry` / `HookRegistry`; the tests that call it use the `registered(name)` helper and `HookRegistry.register(...)`. The autouse fixture `clean_registries` clears both registries around each test.
- `Node` has no `__eq__`/`__hash__`; the tests compare returned nodes by `id()`.
- The 4 tests in `tests/test_timeout_warning.py` need pytest's logging plugin (`caplog`); never pass `-p no:logging` when you run the whole suite.
- The spec numbers its tests T1-T15. The map from those numbers to test names is in the self-review at the end of this plan.

## The spec

# Spec: `TreeExecutor.pause()`

- **Card:** 154e564e — "feat: ex.pause()"
- **Parent card:** bc6e8d0c (pause cards of milestone e0ae835d)
- **Milestone:** e0ae835d — "Durable runs: pause, resume and serializable runs"
- **Builds on (done on this branch):** 75f62d6f — derived readiness and `resume()` (commits f7e2818, 6a24210, b61465d, 4b6e945); 6435e02b (`RunState.summary()` already reads `pause_requested` / `paused`); 71dec6f8 (`RunStatus.PAUSING` / `PAUSED` exist, nothing sets them); 7134fe25 (event log); PR #30 (stop fix, 0.3.7)
- **Date:** 2026-12-16
- **Kind:** new feature, additive. One new synchronous method on `TreeExecutor`, two event types now appended (`pause_requested`, `paused`), one more status handled at the end of a run and in `stop_tree()`. No new public name besides the method; no new error class.

## Sources and inherited constraints

There is no parent spec file in the repository. The parent design is the
owner's design page "Grafo durable runs" (Draft 12, 2026-12-16,
`https://claude.ai/artifact/JSsHDZZ8FP4Jr6CfanEY86`). Design page line numbers
below refer to a saved HTML copy of Draft 12 with **544 lines**. Sibling specs
cite a 542-line copy (`feat-derived-readiness-75f62d6f.md`,
`feat-treeexecutor-aac08319.md`), whose numbers are 1-2 lines lower for the
same item (for example D20 is line 236 here and 235 there). Sibling spec line
numbers refer to the files in `docs/superpowers/specs/` on this branch; code
line numbers refer to this branch at commit 4b6e945.

| # | Constraint | Source |
|---|---|---|
| C1 | Grafo pauses only between nodes. A pause means the tree queues no new node, and it stops after the running nodes finish. Nothing waits inside Grafo. | **D1** (line 207); intro (line 141); card B (line 382) |
| C2 | `pause()` is synchronous: it sets a flag and returns; `run()` returns once the running nodes have finished. An async `pause()` that waited would deadlock a hook that calls it, because the hook's own node is still busy. | **D12** (line 218); "pause() is synchronous (D12) and can be called again without effect" (line 372) |
| C3 | Anyone that holds the executor can call `ex.pause()`: the host, or a hook that holds `ex`. (`raise Pause` is the second way, card e62ad122.) | **D10** (line 216); line 372; card B code (line 384) |
| C4 | Status lifecycle: `pause()` moves RUNNING to PAUSING ("no new node is taken from the queue, and the running nodes finish"); when no node is running the status is PAUSED. `stop_tree()` sets CANCELLED, which cannot be resumed. | Lifecycle diagram (lines 316-320), state table (lines 325-328); host flow (lines 427-428) |
| C5 | While PAUSING, running nodes finish, forward their output and run their hooks; their children are **not** queued (the PR #30 stop path); queued nodes are dropped from the queue "but not lost": they are ready through D20. At PAUSED no node runs; after `resume()` the ready nodes are queued and the worker pool starts as in `run()`. | Card B table (lines 386-390); **D17** (line 222); **D20** (line 236) |
| C6 | Pause reuses the stop path; the worker pool code stays the same. | Out-of-scope list (line 266); **D20** (line 236); **Q4** (line 255) |
| C7 | `resume()` also works on the same in-memory executor after a pause. | Line 374; `feat-derived-readiness-75f62d6f.md` C5 (line 30) |
| C8 | Every change of state adds one event. `pause_requested` carries `data == {"by": "host"}` when it comes from `ex.pause()`; `paused` follows when the run stops. `seq` has no gaps. | Line 340; **D15** (line 244); `feat-runstate-and-6435e02b.md` C6, C7 (lines 26-27) |
| C9 | `summary()` reads `pause_requested` (status `"pausing"`, records `by`) and `paused` (opens a pause; the next `resumed` closes it), and returns `pauses: [{paused_at, resumed_at, by}]` and `paused_seconds`. Already built; this card only produces the events. | `feat-runstate-and-6435e02b.md` status table (lines 272-273), "Pauses" (lines 286-297); `grafo/state.py:491-511` |
| C10 | A queued node that is discarded without starting keeps `NodeStatus.READY` with `runs` unchanged; pause/resume relies on that. | `feat-node-status-and-79233229.md` rule 7 (line 64); `NodeStatus` docstring (`grafo/state.py:36-37`) |
| C11 | `resume()` accepts only FAILED and PAUSED; it decides FAILED from errors recorded since the latest `resume()` (the errors-since-resume mark). | `feat-derived-readiness-75f62d6f.md` R2, R7 |
| C12 | No new runtime dependency (`dependencies = []`); the API only grows; code that never calls `pause()` behaves exactly as before; Python >= 3.10. | **D3** (line 209); milestone "Rules for every card"; `feat-runstate-and-6435e02b.md` C11-C14 (lines 33-36) |

**Superseded design text.** Line 337 of the design page says the worker, with
the pause flag set, should "put the node back and exit without running it".
The later decisions D17/D20 (lines 222, 236) and the card B table (line 388)
replace that: the node is dropped from the queue and recovered by readiness.
This spec follows D20; nothing is put back.

**Open points the card leaves, and how this spec settles them.** Each is
**flagged for the card author**.

- **Pause with nothing left to drop** (for example `pause()` from the last
  node's `on_after_run` hook). The card says the run ends PAUSED once the
  running nodes finish, with no exception. This spec follows it literally:
  the run ends PAUSED (R5). A later `resume()` finds no ready node, appends
  `resumed`, then `completed`, and returns `[]` (existing `resume()` rule,
  `feat-derived-readiness-75f62d6f.md` R6/R7).
- **A node error (or clock error) while PAUSING.** Errors win, as they win
  over a cancel today: the run ends FAILED, `failed` is appended, no `paused`
  is appended, and the `pause_requested` event stays in the log (R6). The
  FAILED run can be resumed as any FAILED run.
- **`stop_tree()` while PAUSING.** A stop is stronger than a pause: the status
  becomes CANCELLED at once and the run ends CANCELLED (or FAILED with an
  error), with no `paused` event (R7). So `stop_tree()` now changes the status
  from CREATED, RUNNING **or PAUSING**.
- **`pause()` from inside a node or hook where the clock fails.** `pause()`
  never raises (R3): while RUNNING the log is never empty (`run_started` or
  `resumed` is in it), so the recovering clock read records the clock error and
  the run ends FAILED (R6).
- **Who is `by`.** `ex.pause()` always writes `{"by": "host"}`, also when the
  caller is a hook or node code that holds `ex` (the card text; C8). Only
  `raise Pause` (card e62ad122) writes a node uuid.

## Goal

A caller that holds a running `TreeExecutor` calls `ex.pause()` — from the
host, from another task, or from a hook or node that closed over `ex`. The
call returns at once. No new node starts; the nodes already running finish
normally; then `run()`, `yielding()` or `resume()` returns with
`ex.status is RunStatus.PAUSED`. A later `await ex.resume()` on the same
executor runs what is left, so each node of the tree runs once across the
pause, and `summary()` shows when the run paused and when it resumed. A
pause is not an error.

## Required behavior

### R1: public surface

```python
def TreeExecutor.pause(self) -> None   # new, synchronous (not a coroutine function)
```

- `pause` takes no argument besides `self` and returns `None`.
- `inspect.iscoroutinefunction(TreeExecutor.pause)` is `False`; calling it
  does not need an event loop to make progress and never awaits.
- No new name is exported from `grafo`; `grafo.__all__` is unchanged.

### R2: no-op unless RUNNING

When `ex.status` is anything other than `RunStatus.RUNNING` — `CREATED`,
`PAUSING`, `PAUSED`, `COMPLETED`, `FAILED`, `CANCELLED` — `pause()` returns
`None` and changes nothing: no clock read, no event, no status change, the
stop flag untouched, no node touched, no error recorded.

Consequences that tests pin:

- **Idempotent:** a second `pause()` while PAUSING (or after PAUSED) appends no
  second `pause_requested` and no second `paused`.
- **Before a run:** `pause()` on a fresh executor (CREATED) does nothing; a
  later `run()` runs the whole tree and ends COMPLETED exactly as if `pause()`
  had never been called.
- **After the end:** `pause()` after COMPLETED, FAILED, CANCELLED or PAUSED
  does nothing (FAILED stays resumable, CANCELLED stays not resumable).

### R3: what `pause()` does while RUNNING

Synchronously, in this order, before it returns:

1. `ex.status` becomes `RunStatus.PAUSING`.
2. One event is appended: `type="pause_requested"`, `node=None`,
   `data={"by": "host"}`, `at` from the executor's clock, `seq = len(log) + 1`.
   The clock is read through the same recovering read every other event uses
   (`TreeExecutor.__stamp`, `grafo/executor.py:492-510`): if the clock raises
   or returns a bad value, the error is recorded in `ex.errors`, the tree
   stops, and the event takes the previous event's `at`. `pause()` itself
   never raises.
3. The tree's stop flag is set (the 0.3.7 stop path, C6).

`pause()` does **not** put worker exit sentinels on the queue, does not
cancel any task, does not await anything, and does not touch node statuses.
(The run's own end — `run()`, `yielding()`, `resume()` — puts the sentinels
after `queue.join()`, as today.)

### R4: while PAUSING

- **No new node starts.** A node that is on the queue when `pause()` is
  called, or that is queued later, is discarded by the worker that takes it:
  no `node_started`, `runs` unchanged, status stays `NodeStatus.READY` (C10).
- **No child is queued.** A node that finishes while PAUSING queues none of its
  children; those children keep their status (`PENDING` if never queued).
- **Running nodes finish normally.** They are not cancelled. Each one runs to
  its end, forwards its output, runs its `on_after_run` hook, gets status
  `DONE`, appends `node_finished`, and its result goes into the run's results
  (the list `run()`/`resume()` returns, or the items `yielding()` yields).
  A node coroutine or hook that reads `ex.status` during this time sees
  `RunStatus.PAUSING`.
- **The worker pool** is the existing pool (C6). The worker code is not
  changed: it already drops queued nodes and skips the child loop when the stop
  flag is set (`grafo/executor.py:715-721`, `744-746`).

### R5: how a paused run ends

When the running nodes have finished, `run()`, `yielding()` and `resume()`
each finish their existing shutdown (wait for the queue, put the sentinels,
gather the workers) and then decide the end. With status PAUSING and **no
error recorded since the latest `resume()`** (the existing errors-since-resume
mark, C11; for a never-resumed executor, no error at all):

- `ex.status` becomes `RunStatus.PAUSED`.
- One event is appended: `type="paused"`, `node=None`, `data=None`, `at` read
  from the clock before the decision (as the terminal events are today), so
  `paused` is the last event of the call.
- `paused` is **not** a terminal event: no `completed`, `failed` or `cancelled`
  is appended, and a later `resume()` appends its own `resumed` and its own
  end.
- `run()` returns its results list (the nodes that finished, including those
  that finished while PAUSING). `resume()` returns its own new list (results of
  that call only). `yielding()` yields every result produced, including those
  of nodes that finished while PAUSING, and then stops; the status is PAUSED
  before `yielding()` stops after its last item.
- None of these raise because of the pause.

If the clock fails at that moment, the existing rule holds: the error is
recorded, and the run ends FAILED with a `failed` event (R6).

This also holds when nothing was left to drop (every node had already finished
or was running when `pause()` was called): the run ends PAUSED, not COMPLETED.

### R6: an error while PAUSING

When an error is recorded during the call (a running node raises, or the clock
fails, including inside `pause()` itself) and the status is PAUSING at the end:

- the run ends `RunStatus.FAILED` and appends `failed`, exactly as a RUNNING
  run with an error does today; no `paused` is appended;
- the `pause_requested` event stays in the log;
- the FAILED run can be resumed (C11).

### R7: `stop_tree()` while PAUSING

- `stop_tree()` called while PAUSING sets `ex.status` to `RunStatus.CANCELLED`
  at once (it already does so for CREATED and RUNNING). Its shutdown behavior
  is unchanged.
- The run then ends as a cancelled run does today: `cancelled` appended (or
  `failed`, if an error is recorded before the end); no `paused` event.
- `pause()` after that is a no-op (R2); `resume()` raises `RunStatusError`
  (CANCELLED cannot be resumed, C4).

### R8: a pause is not an error

A pause from `pause()` never adds anything to `ex.errors`, never appends
`node_failed`, and never sets a node to `NodeStatus.FAILED`. A paused run with
no other error has `ex.errors == []`.

### R9: resume after a pause, on the same executor

`await ex.resume()` on the PAUSED executor (the existing method; no change to
it) appends `resumed`, queues the ready nodes (D20: the dropped queued nodes,
the children that were not queued, and any root that never ran), runs them and
everything that follows, and ends COMPLETED / FAILED / CANCELLED — or PAUSED
again, if `pause()` is called during the resumed run. Consequences:

- Run, pause, resume on a tree with no failure ends COMPLETED with every node
  run **exactly once** (`node.runs == 1`, one `node_started` per node in the
  log) and no node that finished before the pause runs again.
- `seq` stays gapless (`1..len(ex.events)`) across any number of pause /
  resume cycles; each pause adds one `pause_requested` and one `paused`.
- A pause during a resumed run works the same way (status RUNNING after
  `resumed`).

### R10: `summary()` shows the pause

No change to `summary()` (C9). With the events from R3, R5 and `resume()`,
`ex.snapshot().summary()` returns:

- while PAUSED: `status == "paused"`, `pauses == [{"paused_at": <at of the
  paused event, as a Z string>, "resumed_at": None, "by": "host"}]`;
- after resume and completion: the same entry with `resumed_at` equal to the
  `resumed` event's `at`; `status == "completed"`; `paused_seconds` equals
  `resumed.at - paused.at` in seconds.

### R11: documentation

- `pause()` docstring: synchronous and idempotent; no-op unless RUNNING;
  what it does (R3-R5); that it is safe to call from a hook or node that holds
  the executor (it only sets a flag); that a pause is not an error; that
  `resume()` continues the run; that `stop_tree()` after it cancels.
- `stop_tree()` docstring: CANCELLED is set at once from CREATED, RUNNING or
  PAUSING.
- `__mark_ended` docstring: add the PAUSING → PAUSED case.
- `Event` docstring (`grafo/state.py:115-120`): add `"pause_requested"`
  (appended by `TreeExecutor.pause()`, `data` `{"by": "host"}`) and
  `"paused"` (appended when a pausing run stops) to the `type` list, and the
  `pause_requested` data to the `data` bullet.
- `docs/api-reference/executor.md`: the `status` table rows for `PAUSING` and
  `PAUSED` (lines 125-126, now "Reserved for a later release. Not set yet.")
  describe the new meaning: PAUSING = "`pause()` was called; running nodes
  finish, no new node starts"; PAUSED = "a pausing run stopped with no error;
  `resume()` continues it". The `stop_tree` paragraph (line 309) says
  "(`CREATED`, `RUNNING` or `PAUSING`)". A short `### pause` method section
  next to `stop_tree` with the signature and R2-R5 in a few lines. The full
  user guide page is card c37b1491 (out of scope).

## Error paths (summary)

| Condition | Result |
|---|---|
| `pause()` with status other than RUNNING | no-op, returns `None`, nothing changes |
| `pause()` twice | second call is a no-op; one `pause_requested`, one `paused` |
| clock fails inside `pause()` | `pause()` returns normally; error recorded; run ends FAILED; `pause_requested` (with the previous `at`) stays in the log |
| a running node raises while PAUSING | run ends FAILED, `failed` appended, no `paused`; resumable |
| `stop_tree()` while PAUSING | status CANCELLED at once; run ends CANCELLED (FAILED on an error); no `paused`; not resumable |
| pause with nothing left to drop | run ends PAUSED; `resume()` then appends `resumed`, `completed`, returns `[]` |
| `pause()` from an `on_after_run` / `on_before_run` hook or a node coroutine | returns at once; no deadlock; the calling node finishes normally |

## Tests

One new file, `tests/test_pause.py`, with a module docstring. Same style as
`tests/test_resume.py`: copy (do not import from another test module) `START`
and `TickClock` from `tests/test_resume.py:33-78`; every `run()`, `resume()`
and full `yielding()` iteration is wrapped in `asyncio.wait_for(...,
timeout=3.0)` so a deadlock fails the test instead of hanging the suite.
Node coroutines and hooks are `async def`; hooks are passed as
`(callback, None)` tuples and called with keyword arguments only
(`grafo/components.py:71-75`), so they reach the executor through a closure
(a `holder = {}` dict filled after the executor is built). Coordinate running
nodes with `asyncio.Event` gates, not sleeps.

**Tiers.**

- **unit** (plain `def`, no event loop): R1 and the R2 no-ops on statuses that
  need no run (CREATED; a restored PAUSED or FAILED state is not needed —
  statuses after a run are covered in integration). `pause()` is synchronous,
  so a plain call on a fresh executor proves "does nothing" without workers.
- **integration (in-process)** (`@pytest.mark.asyncio`): everything that needs
  a live run — PAUSING exists only while workers run nodes, and PAUSED only
  after a run's end. grafo has no I/O or process boundary, so no higher tier
  applies.

| # | Tier | Test | Proves |
|---|---|---|---|
| T1 | unit | `test_pause_is_sync_and_noop_when_created` | R1, R2: `inspect.iscoroutinefunction(TreeExecutor.pause) is False`; on a fresh executor with a counting clock (`TickClock`), `ex.pause()` returns `None`; status stays CREATED, `ex.events == []`, `ex.errors == []`, the clock was not called; `grafo.__all__` gains no name (no new export). |
| T2 | integration | `test_pause_before_run_has_no_effect` | R2: `ex.pause()` on CREATED, then `run()` → COMPLETED, every node `runs == 1`, the event type list contains no `pause_requested` / `paused`. |
| T3 | integration | `test_pause_from_host_while_siblings_run` | Card test 1, R3, R4, R5, R8: root `r` with children `a` and `b`; `a → a2`, `b → b2`. `a` and `b` each set their own `started` event, wait on a shared `gate`, then record `ex.status` and return. Host: start `run()` as a task, wait for both `started`, call `ex.pause()`; right after the call (no await) `ex.status is PAUSING` and the last event is `pause_requested` with `data == {"by": "host"}` and `node is None`; then set `gate`. After `run()` returns: status PAUSED; both recorded statuses were PAUSING; `a`, `b` DONE with `runs == 1`; `a2`, `b2` have `runs == 0`, status PENDING, no `node_started`; the returned list holds exactly `r`, `a`, `b` (as a set of identities); `ex.errors == []`; the type list is `run_started, node_started r, node_finished r, node_started ×2, pause_requested, node_finished ×2, paused` (a/b order free); `seq` is `1..n`. |
| T4 | integration | `test_pause_drops_queued_node` | R4 "no new node starts", C10: two roots `p`, `q`; `p` has an `on_before_run` hook that first asserts `q` has no `node_started` yet (a guard that makes the test self-checking), then calls `ex.pause()`. After `run()`: PAUSED; `p.runs == 1`, DONE; `q.runs == 0`, `q.status is NodeStatus.READY`, no `node_started` for `q`. |
| T5 | integration | `test_pause_from_on_after_run_hook_no_deadlock` | Card test 2, C2, R3, R5: chain `a → b → c`; `a`'s `on_after_run` hook calls `ex.pause()` through the closure and records the call returned (and the status it saw after it: PAUSING). `await asyncio.wait_for(ex.run(), 3.0)` returns (no timeout); status PAUSED; `a` DONE with its output forwarded/kept; `b.runs == 0`, `c.runs == 0`; one `pause_requested` (`by == "host"`) after `a`'s `node_started` and before its `node_finished`; last event `paused`; `ex.errors == []`. |
| T6 | integration | `test_pause_idempotent` | R2: inside the T5-style hook call `ex.pause()` twice; after `run()` call it again (PAUSED). Exactly one `pause_requested` and one `paused` in the log; status PAUSED. |
| T7 | integration | `test_run_pause_resume_completes_each_node_once` | Card test 3, R9: tree `r → a`, `r → b`, `a → c`, `b → c` (diamond) plus a second root `q`; pause from `a`'s `on_after_run` hook on the first run only (a flag). `run()` → PAUSED; then `out = await ex.resume()` on the same executor → COMPLETED; every node `runs == 1`; exactly one `node_started` per node uuid in `ex.events`; `out` holds only the nodes that ran during `resume()` (no node from the first `run()`); `ex.errors == []`; `seq` gapless; the types after `paused` start with `resumed` and end with `completed`. |
| T8 | integration | `test_summary_shows_pause_and_resume_times` | Card test 4, R10: T7's shape with `clock=TickClock()`. After `run()`: `ex.snapshot().summary()["status"] == "paused"` and `pauses == [{"paused_at": paused_event.to_dict()["at"], "resumed_at": None, "by": "host"}]`. After `resume()`: `pauses[0]["resumed_at"] == resumed_event.to_dict()["at"]`; `status == "completed"`; `paused_seconds == (resumed.at - paused.at).total_seconds()` (exact, from the tick clock). |
| T9 | integration | `test_pause_during_yielding` | R5 for `yielding()`: T3's shape driven by `async for item in ex.yielding()` collecting items; host pauses while `a`, `b` run, then opens the gate. The generator ends; status PAUSED before it stops; the items are `r`, `a`, `b` (identities, any order of `a`/`b`); `a2`, `b2` never ran; last event `paused`. |
| T10 | integration | `test_pause_with_nothing_left_completes_on_resume` | Open point 1, R5: single node `a`; its `on_after_run` hook pauses. `run()` → PAUSED (not COMPLETED), last event `paused`. `resume()` returns `[]`; the events after `paused` are exactly `resumed, completed`; status COMPLETED; `a.runs == 1`. |
| T11 | integration | `test_node_error_while_pausing_fails` | R6: root `r` with children `a` (waits on a gate, then raises `ValueError`) and `b` (waits on the gate, returns). Host pauses while both run, opens the gate. After `run()`: status FAILED; last event `failed`; no `paused` in the log; `pause_requested` still in it; `len(ex.errors) == 1`. Then fix `a.coroutine` and `resume()` → COMPLETED. |
| T12 | integration | `test_stop_tree_while_pausing_cancels` | R7: T3's shape; host calls `ex.pause()`, then `await ex.stop_tree()` → `ex.status is CANCELLED` at once; open the gate; `run()` returns; status CANCELLED; last event `cancelled`; no `paused`; `ex.pause()` then is a no-op; `ex.resume()` raises `RunStatusError` with `.status is RunStatus.CANCELLED`. |
| T13 | integration | `test_pause_noop_after_run_ends` (parametrized: COMPLETED after a clean run; FAILED after a failing node; CANCELLED after `stop_tree()` before `run()`) | R2: `ex.pause()` returns `None`; status, `events` (list equality) and `errors` unchanged; a counting clock was not called by `pause()`. For FAILED, `resume()` still works afterwards. |
| T14 | integration | `test_pause_clock_failure_fails_run` | Open point 4, R3 step 2, R6: a clock that works until a flag is set, then raises `RuntimeError`; a node sets the flag and calls `ex.pause()` from its coroutine. `pause()` does not raise; after `run()`: status FAILED; the `RuntimeError` is in `ex.errors`; `pause_requested` is in the log with `at` equal to the previous event's `at`; last event `failed`; no `paused`. |
| T15 | integration | `test_pause_again_during_resumed_run` | R9: chain `a → b → c`; `a`'s hook pauses on the first run, `b`'s hook pauses on its first run. `run()` → PAUSED; `resume()` → PAUSED again (b done, c not run); `resume()` → COMPLETED; every node `runs == 1`; two `pause_requested` and two `paused` events; `summary()["pauses"]` has two entries, both closed, both `by == "host"`; `seq` gapless. |

The whole existing suite must still pass without edits (C12). In particular
the exact event-type lists asserted in `tests/test_event_log.py` and
`tests/test_resume.py`, and the status rules in `tests/test_run_status.py` and
`tests/test_stop_on_error.py`, prove that a run that never calls `pause()`
gains no event and ends as before.

Verification gates (run under `timeout`, e.g. `timeout 300 uv run pytest -q tests/`):
`uv run pytest -q tests/`, `uv run ruff check .`, `uv run ruff format --check .`.
No type checker is configured.

## Files

- Modify: `grafo/executor.py` — `pause()` next to `stop_tree()` (R1-R3);
  `__mark_ended` handles PAUSING → PAUSED / FAILED (R5, R6); `stop_tree()`
  also turns PAUSING into CANCELLED (R7); docstrings (R11). The worker,
  `run()`, `yielding()` and `resume()` need no change.
- Modify: `grafo/state.py` — `Event` docstring only (R11).
- Modify: `docs/api-reference/executor.md` — status table rows, `stop_tree`
  paragraph, short `pause` section (R11).
- Create: `tests/test_pause.py` — T1-T15.

## Out of scope

- `raise Pause` from a node, the `Pause` exception and `pause_requested` with a
  node uuid: card e62ad122.
- `on_checkpoint` (a save when the run is PAUSED): card f2807659.
- The user-guide page `docs/user-guide/pause-and-resume.md` and the rest of
  the API reference for `resume()` / the event log: card c37b1491.
- `validate()`: card 2b0cecf5.
- Changing `resume()`, `snapshot()`, `restore()`, `summary()`, `RunState`,
  the readiness rule or the worker.
- Calling `run()` (instead of `resume()`) on a PAUSED executor: today it
  re-queues the roots and is not guarded; unchanged here, flagged for a later
  card.
- Resuming a state snapshotted while PAUSING (status `pausing`): `resume()`
  rejects it today; unchanged.
- A stale `by` in `summary()` when a `pause_requested` is followed by `failed`
  and a later `paused` has no request of its own: cannot happen with this card
  (each `paused` follows its own `pause_requested`); relevant only to card
  e62ad122 if it appends `paused` without a request.
- Calling `pause()` from another OS thread: not supported (asyncio objects are
  not thread-safe); not documented as supported.

## Handoff to planner

Two tasks, in order.

1. **`pause()` and the PAUSED end:** `pause()` (R1-R3), `__mark_ended`
   PAUSING handling (R5, R6), `stop_tree()` PAUSING → CANCELLED (R7), code
   docstrings incl. `Event` (R11). Tests T1-T15 (they all exercise this code;
   T7, T8, T10, T15 also prove resume on the same executor works unchanged).
2. **API reference:** `docs/api-reference/executor.md` edits (R11). No test;
   the gates (`ruff format --check` also formats markdown code fences in this
   repo, commit 4b6e945) must pass.

Implementation hint (not a requirement): `pause()` reuses the existing stop
flag (`self._stop.set()`) and the recovering `__log`; it must not call the
async `__shutdown`. In `__mark_ended`, accept PAUSING alongside RUNNING and
CANCELLED, keep the clock read before the decision, and for PAUSING with no
new error set PAUSED and append `paused` **without** setting
`_terminal_logged` (`paused` is not in `_TERMINAL_EVENTS`,
`grafo/executor.py:41`).

Review Focus candidates (inputs the tests above do not fully pin):

- `pause()` called after `queue.join()` returned but before the run decided
  its end (a node coroutine cannot do this, but a host task can): status is
  still RUNNING, so it pauses; the run ends PAUSED and `resume()` completes it
  (same as T10).
- A yielding (async-generator) node running when `pause()` is called: it keeps
  yielding chunks to the end; every chunk is returned / yielded; its children
  are not queued.
- `pause()` called from the `on_before_run` hook of the node itself: that node
  still runs to its end (it was already taken), as in T4.
- `ex.snapshot()` taken while PAUSING (for example from the hook that paused):
  it works and saves status `pausing`; existing snapshot behavior, unchanged.
- Many queued nodes at pause time (wide fan-out): all are dropped, the worker
  pool drains and `queue.join()` returns; no hang (the PR #30 path).

---

## File structure

| File | Change | Responsibility |
|---|---|---|
| `grafo/executor.py` | Modify | New `TreeExecutor.pause()` (just above `stop_tree()`); `__mark_ended` handles PAUSING → PAUSED / FAILED; `stop_tree()` turns PAUSING into CANCELLED; docstrings. |
| `grafo/state.py` | Modify | `Event` docstring only: the `pause_requested` and `paused` types and the `pause_requested` data. |
| `tests/test_pause.py` | Create | All tests of this card: spec T1-T15 plus the five Review Focus tests. |
| `docs/api-reference/executor.md` | Modify | `status` table rows for PAUSING / PAUSED, `### pause` section, `stop_tree` paragraph. |

Two tasks, in order. Task 2 only edits documentation and does not depend on Task 1's code, but its text describes Task 1's behavior.

---

### Task 1: `pause()` and the PAUSED end of a run

**Files:**
- Create: `tests/test_pause.py`
- Modify: `grafo/executor.py:808-837` (`__mark_ended` and `stop_tree`; `pause()` is added between them)
- Modify: `grafo/state.py:113-121` (`Event` docstring)

**Interfaces:**
- Consumes (existing, unchanged): `TreeExecutor.run() -> list[Node[N] | Chunk[N]]`, `TreeExecutor.yielding(latency: float = 0.01)`, `async TreeExecutor.resume() -> list[Node[N] | Chunk[N]]` (raises `RunStatusError` with `.status` unless FAILED or PAUSED), `async TreeExecutor.stop_tree() -> None`, `TreeExecutor.snapshot(codec=None) -> RunState`, `RunState.summary(now=None) -> dict`, `TreeExecutor.status -> RunStatus`, `TreeExecutor.events -> list[Event]` (a new copy on each read), `TreeExecutor.errors -> list[Exception]`; private `self._stop: asyncio.Event`, `self._errors_at_resume: int`, `self._terminal_logged: bool`, `self.__log(kind, node=None, data=None)`, `self.__stamp() -> datetime`, `self.__append(at, kind, node=None, data=None)`.
- Produces: `TreeExecutor.pause(self) -> None` (synchronous). Events `pause_requested` (`node=None`, `data={"by": "host"}`) and `paused` (`node=None`, `data=None`). Statuses `RunStatus.PAUSING` and `RunStatus.PAUSED` are now set.

- [ ] **Step 1: Write the failing tests (all but the `stop_tree()` one)**

Create `tests/test_pause.py` with exactly this content:

```python
"""`TreeExecutor.pause()` stops a run between nodes. It is synchronous: it
sets the status to PAUSING, appends `pause_requested` with `{"by": "host"}`
and sets the stop flag, then returns. No new node starts; the running nodes
finish; then `run()`, `yielding()` or `resume()` ends with status PAUSED and
one `paused` event. A later `resume()` on the same executor runs what is
left, so each node runs once across the pause. A pause is not an error."""

import asyncio
import inspect
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Any

import pytest

import grafo
from grafo import (
    HookRegistry,
    Node,
    NodeStatus,
    RunStatus,
    RunStatusError,
    TaskRegistry,
    TreeExecutor,
)

START = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)

# The public names of grafo before this change. pause() adds none.
EXPORTS = [
    "Chunk",
    "Codec",
    "EdgeState",
    "ErrorState",
    "Event",
    "HookRegistry",
    "HookState",
    "Node",
    "NodeState",
    "NodeStatus",
    "RestoredError",
    "RunState",
    "RunStatus",
    "RunStatusError",
    "TaskRegistry",
    "TreeExecutor",
    "UnregisteredTaskError",
    "UnserializableNodeError",
    "UnserializableValueError",
    "UnsupportedSchemaError",
    "hook",
    "task",
]


class TickClock:
    """A fake clock: the n-th call (n from 0) returns START + n seconds."""

    def __init__(self) -> None:
        self.calls = 0

    def __call__(self) -> datetime:
        value = START + timedelta(seconds=self.calls)
        self.calls += 1
        return value


class BreakableClock:
    """A fake clock that works like TickClock until `broken` is set, then
    raises RuntimeError("clock broke") on every call."""

    def __init__(self) -> None:
        self.calls = 0
        self.broken = False

    def __call__(self) -> datetime:
        if self.broken:
            raise RuntimeError("clock broke")
        value = START + timedelta(seconds=self.calls)
        self.calls += 1
        return value


@pytest.fixture(autouse=True)
def clean_registries():
    TaskRegistry.clear()
    HookRegistry.clear()
    yield
    TaskRegistry.clear()
    HookRegistry.clear()


def returns(name: str) -> Callable[..., Any]:
    """A new coroutine function that returns `name`."""

    async def coroutine() -> str:
        return name

    return coroutine


def registered(name: str) -> Callable[..., Any]:
    """`returns(name)`, registered in TaskRegistry as `name`, so that
    `snapshot()` can save a node that runs it."""
    coroutine = returns(name)
    TaskRegistry.register(name, coroutine)
    return coroutine


def pause_hook(
    holder: dict[str, TreeExecutor],
    seen: list[tuple[Any, RunStatus]],
    times: int = 1,
) -> Callable[..., Any]:
    """An `on_before_run` / `on_after_run` callback. On its first call only,
    it calls `holder["ex"].pause()` `times` times and appends
    `(return value, status after the call)` to `seen` each time."""
    calls: list[None] = []

    async def hook() -> None:
        calls.append(None)
        if len(calls) > 1:
            return
        executor = holder["ex"]
        for _ in range(times):
            seen.append((executor.pause(), executor.status))

    return hook


def node(name: str, **hooks: Any) -> Node:
    """A node with uuid `name` whose coroutine returns `name`. `hooks` maps
    `on_before_run` / `on_after_run` to a callback, passed as `(callback, None)`."""
    return Node(
        returns(name),
        uuid=name,
        timeout=5,
        **{slot: (callback, None) for slot, callback in hooks.items()},
    )


async def run(executor: TreeExecutor) -> list:
    """`executor.run()`, failing the test after 3 seconds."""
    return await asyncio.wait_for(executor.run(), timeout=3.0)


async def resume(executor: TreeExecutor) -> list:
    """`executor.resume()`, failing the test after 3 seconds."""
    return await asyncio.wait_for(executor.resume(), timeout=3.0)


def types(executor: TreeExecutor) -> list[str]:
    """The types of all events, in order."""
    return [e.type for e in executor.events]


def types_after(executor: TreeExecutor, seq: int) -> list[str]:
    """The types of the events with a `seq` greater than `seq`, in order."""
    return [e.type for e in executor.events if e.seq > seq]


def started(executor: TreeExecutor, uuid: str) -> int:
    """How many `node_started` events node `uuid` has."""
    return sum(
        1 for e in executor.events if e.type == "node_started" and e.node == uuid
    )


def assert_gapless(executor: TreeExecutor) -> None:
    """`seq` is 1, 2, ..., len(events)."""
    seqs = [e.seq for e in executor.events]
    assert seqs == list(range(1, len(seqs) + 1))


class Fan:
    """Root r with children a and b; a -> a2 and b -> b2. The coroutines of
    a and b set their own `started` event, wait on the shared `gate`, append
    `ex.status` to `seen`, then return their name (a raises ValueError
    instead when built with `fail_a=True`)."""

    def __init__(self) -> None:
        self.started_a = asyncio.Event()
        self.started_b = asyncio.Event()
        self.gate = asyncio.Event()
        self.seen: list[RunStatus] = []
        self.holder: dict[str, TreeExecutor] = {}
        self.nodes: dict[str, Node] = {}

    def gated(
        self, name: str, started_event: asyncio.Event, fail: bool
    ) -> Callable[..., Any]:
        async def coroutine() -> str:
            started_event.set()
            await self.gate.wait()
            self.seen.append(self.holder["ex"].status)
            if fail:
                raise ValueError(f"{name} broke")
            return name

        return coroutine

    async def build(self, fail_a: bool = False) -> TreeExecutor:
        r = node("r")
        a = Node(self.gated("a", self.started_a, fail_a), uuid="a", timeout=5)
        b = Node(self.gated("b", self.started_b, False), uuid="b", timeout=5)
        a2 = node("a2")
        b2 = node("b2")
        await r.connect(a)
        await r.connect(b)
        await a.connect(a2)
        await b.connect(b2)
        self.nodes = {"r": r, "a": a, "b": b, "a2": a2, "b2": b2}
        executor = TreeExecutor(roots=[r])
        self.holder["ex"] = executor
        return executor

    async def wait_running(self) -> None:
        """Waits until both a and b are inside their coroutines."""
        await asyncio.wait_for(
            asyncio.gather(self.started_a.wait(), self.started_b.wait()),
            timeout=3.0,
        )


# --- unit: pause() is synchronous and does nothing before a run --------------


def test_pause_is_sync_and_noop_when_created():
    clock = TickClock()
    root = node("r")
    executor = TreeExecutor(roots=[root], clock=clock)

    assert inspect.iscoroutinefunction(TreeExecutor.pause) is False
    assert executor.pause() is None

    assert executor.status is RunStatus.CREATED
    assert executor.events == []
    assert executor.errors == []
    assert clock.calls == 0
    assert not executor._stop.is_set()
    assert root.status is NodeStatus.PENDING
    assert root.runs == 0
    assert grafo.__all__ == EXPORTS


# --- integration: pause() with a live run ------------------------------------


@pytest.mark.asyncio
async def test_pause_before_run_has_no_effect():
    r = node("r")
    a = node("a")
    await r.connect(a)
    executor = TreeExecutor(roots=[r])

    executor.pause()
    await run(executor)

    assert executor.status is RunStatus.COMPLETED
    assert [r.runs, a.runs] == [1, 1]
    assert types(executor) == [
        "run_started",
        "node_started",
        "node_finished",
        "node_started",
        "node_finished",
        "completed",
    ]


@pytest.mark.asyncio
async def test_pause_from_host_while_siblings_run():
    fan = Fan()
    executor = await fan.build()
    task = asyncio.create_task(run(executor))
    await fan.wait_running()

    assert executor.pause() is None
    # no await between pause() and these reads
    assert executor.status is RunStatus.PAUSING
    last = executor.events[-1]
    assert last.type == "pause_requested"
    assert last.node is None
    assert last.data == {"by": "host"}

    fan.gate.set()
    out = await task

    n = fan.nodes
    assert executor.status is RunStatus.PAUSED
    assert fan.seen == [RunStatus.PAUSING, RunStatus.PAUSING]
    for name in ("a", "b"):
        assert n[name].status is NodeStatus.DONE
        assert n[name].runs == 1
    for name in ("a2", "b2"):
        assert n[name].runs == 0
        assert n[name].status is NodeStatus.PENDING
        assert started(executor, name) == 0
    assert len(out) == 3
    assert {id(item) for item in out} == {id(n["r"]), id(n["a"]), id(n["b"])}
    assert executor.errors == []
    pairs = [(e.type, e.node) for e in executor.events]
    assert pairs[:3] == [
        ("run_started", None),
        ("node_started", "r"),
        ("node_finished", "r"),
    ]
    assert sorted(pairs[3:5]) == [("node_started", "a"), ("node_started", "b")]
    assert pairs[5] == ("pause_requested", None)
    assert sorted(pairs[6:8]) == [("node_finished", "a"), ("node_finished", "b")]
    assert pairs[8:] == [("paused", None)]
    assert_gapless(executor)


@pytest.mark.asyncio
async def test_pause_drops_queued_node():
    holder: dict[str, TreeExecutor] = {}
    q_started_at_pause: list[int] = []

    async def before_p() -> None:
        executor = holder["ex"]
        # guard: q must still be on the queue, or the test proves nothing
        q_started_at_pause.append(started(executor, "q"))
        executor.pause()

    p = node("p", on_before_run=before_p)
    q = node("q")
    executor = TreeExecutor(roots=[p, q])
    holder["ex"] = executor

    out = await run(executor)

    assert q_started_at_pause == [0]
    assert executor.status is RunStatus.PAUSED
    assert p.runs == 1
    assert p.status is NodeStatus.DONE
    assert q.runs == 0
    assert q.status is NodeStatus.READY
    assert started(executor, "q") == 0
    assert [item.uuid for item in out] == ["p"]
    assert executor.errors == []


@pytest.mark.asyncio
async def test_pause_from_on_after_run_hook_no_deadlock():
    holder: dict[str, TreeExecutor] = {}
    seen: list[tuple[Any, RunStatus]] = []
    a = node("a", on_after_run=pause_hook(holder, seen))
    b = node("b")
    c = node("c")
    await a.connect(b)
    await b.connect(c)
    executor = TreeExecutor(roots=[a])
    holder["ex"] = executor

    out = await run(executor)  # a deadlock fails here after 3 seconds

    assert seen == [(None, RunStatus.PAUSING)]
    assert executor.status is RunStatus.PAUSED
    assert a.status is NodeStatus.DONE
    assert a.runs == 1
    assert a.output == "a"
    assert [b.runs, c.runs] == [0, 0]
    assert [(e.type, e.node) for e in executor.events] == [
        ("run_started", None),
        ("node_started", "a"),
        ("pause_requested", None),
        ("node_finished", "a"),
        ("paused", None),
    ]
    assert executor.events[2].data == {"by": "host"}
    assert [item.uuid for item in out] == ["a"]
    assert executor.errors == []


@pytest.mark.asyncio
async def test_pause_idempotent():
    holder: dict[str, TreeExecutor] = {}
    seen: list[tuple[Any, RunStatus]] = []
    a = node("a", on_after_run=pause_hook(holder, seen, times=2))
    b = node("b")
    await a.connect(b)
    executor = TreeExecutor(roots=[a])
    holder["ex"] = executor

    await run(executor)
    before = executor.events
    assert executor.pause() is None  # status is PAUSED now

    assert seen == [(None, RunStatus.PAUSING), (None, RunStatus.PAUSING)]
    assert executor.status is RunStatus.PAUSED
    assert executor.events == before
    assert types(executor).count("pause_requested") == 1
    assert types(executor).count("paused") == 1


@pytest.mark.asyncio
async def test_run_pause_resume_completes_each_node_once():
    holder: dict[str, TreeExecutor] = {}
    seen: list[tuple[Any, RunStatus]] = []
    r = node("r")
    a = node("a", on_after_run=pause_hook(holder, seen))
    b = node("b")
    c = node("c")
    q = node("q")
    await r.connect(a)
    await r.connect(b)
    await a.connect(c)
    await b.connect(c)
    executor = TreeExecutor(roots=[r, q])
    holder["ex"] = executor

    first = await run(executor)
    first_ids = {id(item) for item in first}
    assert executor.status is RunStatus.PAUSED
    paused_seq = executor.events[-1].seq

    out = await resume(executor)

    assert executor.status is RunStatus.COMPLETED
    assert seen == [(None, RunStatus.PAUSING)]
    for name, each in {"r": r, "a": a, "b": b, "c": c, "q": q}.items():
        assert each.runs == 1, name
        assert started(executor, name) == 1, name
    ran_in_resume = {
        e.node
        for e in executor.events
        if e.seq > paused_seq and e.type == "node_started"
    }
    assert "c" in ran_in_resume  # a paused before it could queue c
    assert len(out) == len(ran_in_resume)
    assert {item.uuid for item in out} == ran_in_resume
    assert not first_ids & {id(item) for item in out}
    assert executor.errors == []
    assert_gapless(executor)
    after = types_after(executor, paused_seq)
    assert after[0] == "resumed"
    assert after[-1] == "completed"


@pytest.mark.asyncio
async def test_summary_shows_pause_and_resume_times():
    holder: dict[str, TreeExecutor] = {}
    seen: list[tuple[Any, RunStatus]] = []
    hook = pause_hook(holder, seen)
    HookRegistry.register("pause_once", hook)
    r = Node(registered("r"), uuid="r", timeout=5)
    a = Node(registered("a"), uuid="a", timeout=5, on_after_run=(hook, None))
    b = Node(registered("b"), uuid="b", timeout=5)
    c = Node(registered("c"), uuid="c", timeout=5)
    q = Node(registered("q"), uuid="q", timeout=5)
    await r.connect(a)
    await r.connect(b)
    await a.connect(c)
    await b.connect(c)
    executor = TreeExecutor(roots=[r, q], clock=TickClock())
    holder["ex"] = executor

    await run(executor)
    paused_event = executor.events[-1]
    assert paused_event.type == "paused"

    summary = executor.snapshot().summary()
    assert summary["status"] == "paused"
    assert summary["pauses"] == [
        {
            "paused_at": paused_event.to_dict()["at"],
            "resumed_at": None,
            "by": "host",
        }
    ]

    await resume(executor)
    resumed_event = next(e for e in executor.events if e.type == "resumed")

    summary = executor.snapshot().summary()
    assert summary["status"] == "completed"
    assert summary["pauses"] == [
        {
            "paused_at": paused_event.to_dict()["at"],
            "resumed_at": resumed_event.to_dict()["at"],
            "by": "host",
        }
    ]
    assert summary["paused_seconds"] == (
        (resumed_event.at - paused_event.at).total_seconds()
    )
    assert summary["paused_seconds"] > 0


@pytest.mark.asyncio
async def test_pause_during_yielding():
    fan = Fan()
    executor = await fan.build()
    items: list[Any] = []

    async def consume() -> None:
        async for item in executor.yielding():
            items.append(item)

    task = asyncio.create_task(asyncio.wait_for(consume(), timeout=3.0))
    await fan.wait_running()
    executor.pause()
    fan.gate.set()
    await task

    n = fan.nodes
    assert executor.status is RunStatus.PAUSED
    assert len(items) == 3
    assert {id(item) for item in items} == {id(n["r"]), id(n["a"]), id(n["b"])}
    assert [n["a2"].runs, n["b2"].runs] == [0, 0]
    assert types(executor)[-1] == "paused"
    assert executor.errors == []


@pytest.mark.asyncio
async def test_pause_with_nothing_left_completes_on_resume():
    holder: dict[str, TreeExecutor] = {}
    seen: list[tuple[Any, RunStatus]] = []
    a = node("a", on_after_run=pause_hook(holder, seen))
    executor = TreeExecutor(roots=[a])
    holder["ex"] = executor

    await run(executor)

    assert executor.status is RunStatus.PAUSED
    assert types(executor)[-1] == "paused"
    assert "completed" not in types(executor)
    paused_seq = executor.events[-1].seq

    out = await resume(executor)

    assert out == []
    assert types_after(executor, paused_seq) == ["resumed", "completed"]
    assert executor.status is RunStatus.COMPLETED
    assert a.runs == 1


@pytest.mark.asyncio
async def test_node_error_while_pausing_fails():
    fan = Fan()
    executor = await fan.build(fail_a=True)
    task = asyncio.create_task(run(executor))
    await fan.wait_running()
    executor.pause()
    fan.gate.set()
    await task

    n = fan.nodes
    kinds = types(executor)
    assert executor.status is RunStatus.FAILED
    assert kinds[-1] == "failed"
    assert "paused" not in kinds
    assert kinds.count("pause_requested") == 1
    assert len(executor.errors) == 1
    assert isinstance(executor.errors[0], ValueError)
    assert n["a"].status is NodeStatus.FAILED

    n["a"].coroutine = returns("a")
    await resume(executor)

    assert executor.status is RunStatus.COMPLETED
    runs = {name: each.runs for name, each in n.items()}
    assert runs == {"r": 1, "a": 2, "b": 1, "a2": 1, "b2": 1}


@pytest.mark.asyncio
@pytest.mark.parametrize("end", ["completed", "failed", "cancelled"])
async def test_pause_noop_after_run_ends(end):
    clock = TickClock()

    async def broken() -> str:
        raise ValueError("boom")

    coroutine = broken if end == "failed" else returns("root")
    root = Node(coroutine, uuid="root", timeout=5)
    executor = TreeExecutor(roots=[root], clock=clock)
    if end == "cancelled":
        await executor.stop_tree()
    await run(executor)
    assert executor.status.value == end

    events = executor.events
    errors = list(executor.errors)
    calls = clock.calls
    assert executor.pause() is None

    assert executor.status.value == end
    assert executor.events == events
    assert executor.errors == errors
    assert clock.calls == calls
    if end == "failed":
        root.coroutine = returns("root")
        await resume(executor)
        assert executor.status is RunStatus.COMPLETED


@pytest.mark.asyncio
async def test_pause_clock_failure_fails_run():
    clock = BreakableClock()
    holder: dict[str, TreeExecutor] = {}
    returned: list[Any] = []

    async def breaker() -> str:
        clock.broken = True
        returned.append(holder["ex"].pause())  # must not raise
        return "a"

    a = Node(breaker, uuid="a", timeout=5)
    executor = TreeExecutor(roots=[a], clock=clock)
    holder["ex"] = executor

    await run(executor)

    assert returned == [None]
    assert executor.status is RunStatus.FAILED
    assert executor.errors
    assert all(isinstance(e, RuntimeError) for e in executor.errors)
    events = executor.events
    kinds = [e.type for e in events]
    index = kinds.index("pause_requested")
    assert events[index].at == events[index - 1].at
    assert events[index].data == {"by": "host"}
    assert kinds[-1] == "failed"
    assert "paused" not in kinds


@pytest.mark.asyncio
async def test_pause_again_during_resumed_run():
    holder: dict[str, TreeExecutor] = {}
    seen_a: list[tuple[Any, RunStatus]] = []
    seen_b: list[tuple[Any, RunStatus]] = []
    hook_a = pause_hook(holder, seen_a)
    hook_b = pause_hook(holder, seen_b)
    HookRegistry.register("pause_a", hook_a)
    HookRegistry.register("pause_b", hook_b)
    a = Node(registered("a"), uuid="a", timeout=5, on_after_run=(hook_a, None))
    b = Node(registered("b"), uuid="b", timeout=5, on_after_run=(hook_b, None))
    c = Node(registered("c"), uuid="c", timeout=5)
    await a.connect(b)
    await b.connect(c)
    executor = TreeExecutor(roots=[a], clock=TickClock())
    holder["ex"] = executor

    await run(executor)
    assert executor.status is RunStatus.PAUSED
    assert [a.runs, b.runs, c.runs] == [1, 0, 0]

    second = await resume(executor)
    assert executor.status is RunStatus.PAUSED
    assert [item.uuid for item in second] == ["b"]
    assert c.runs == 0

    third = await resume(executor)
    assert executor.status is RunStatus.COMPLETED
    assert [item.uuid for item in third] == ["c"]

    assert [a.runs, b.runs, c.runs] == [1, 1, 1]
    assert seen_a == [(None, RunStatus.PAUSING)]
    assert seen_b == [(None, RunStatus.PAUSING)]
    assert types(executor).count("pause_requested") == 2
    assert types(executor).count("paused") == 2
    assert_gapless(executor)
    pauses = executor.snapshot().summary()["pauses"]
    assert len(pauses) == 2
    assert all(p["resumed_at"] is not None for p in pauses)
    assert all(p["by"] == "host" for p in pauses)


# --- review focus: inputs the card's tests leave open -------------------------


@pytest.mark.asyncio
async def test_pause_while_yielding_node_streams():
    holder: dict[str, TreeExecutor] = {}

    async def stream():
        yield "one"
        holder["ex"].pause()
        yield "two"
        yield "three"

    g = Node(stream, uuid="g", timeout=5)
    child = node("child")
    await g.connect(child)
    executor = TreeExecutor(roots=[g])
    holder["ex"] = executor

    out = await run(executor)

    assert executor.status is RunStatus.PAUSED
    assert [chunk.output for chunk in out] == ["one", "two", "three"]
    assert g.status is NodeStatus.DONE
    assert g.aggregated_output == ["one", "two", "three"]
    assert child.runs == 0
    assert child.status is NodeStatus.PENDING
    assert executor.errors == []

    await resume(executor)
    assert executor.status is RunStatus.COMPLETED
    assert [g.runs, child.runs] == [1, 1]


@pytest.mark.asyncio
async def test_pause_drops_wide_fan_out():
    holder: dict[str, TreeExecutor] = {}
    seen: list[tuple[Any, RunStatus]] = []
    hook = pause_hook(holder, seen)  # pauses on its first call only
    r = node("r")
    children = [node(f"c{i}", on_before_run=hook) for i in range(20)]
    for child in children:
        await r.connect(child)
    executor = TreeExecutor(roots=[r])
    holder["ex"] = executor

    await run(executor)  # a hang fails here after 3 seconds

    assert executor.status is RunStatus.PAUSED
    assert seen == [(None, RunStatus.PAUSING)]
    ran = [child for child in children if child.runs == 1]
    dropped = [child for child in children if child.runs == 0]
    assert len(ran) + len(dropped) == 20
    assert len(dropped) > 0
    assert all(child.status is NodeStatus.DONE for child in ran)
    assert all(child.status is NodeStatus.READY for child in dropped)

    await resume(executor)
    assert executor.status is RunStatus.COMPLETED
    assert all(child.runs == 1 for child in children)
    assert r.runs == 1


@pytest.mark.asyncio
async def test_snapshot_while_pausing_saves_pausing():
    holder: dict[str, TreeExecutor] = {}
    saved: list[Any] = []

    async def pause_and_save() -> None:
        executor = holder["ex"]
        executor.pause()
        saved.append(executor.snapshot())

    HookRegistry.register("pause_and_save", pause_and_save)
    a = Node(registered("a"), uuid="a", timeout=5, on_after_run=(pause_and_save, None))
    b = Node(registered("b"), uuid="b", timeout=5)
    await a.connect(b)
    executor = TreeExecutor(roots=[a])
    holder["ex"] = executor

    await run(executor)

    assert executor.status is RunStatus.PAUSED
    assert len(saved) == 1
    assert saved[0].status is RunStatus.PAUSING
    assert saved[0].events[-1].type == "pause_requested"
    assert executor.errors == []


@pytest.mark.asyncio
async def test_pause_from_node_coroutine():
    holder: dict[str, TreeExecutor] = {}
    returned: list[Any] = []

    async def pauser() -> str:
        returned.append(holder["ex"].pause())
        returned.append(holder["ex"].status)
        return "a"

    a = Node(pauser, uuid="a", timeout=5)
    b = node("b")
    await a.connect(b)
    executor = TreeExecutor(roots=[a])
    holder["ex"] = executor

    out = await run(executor)

    assert returned == [None, RunStatus.PAUSING]
    assert executor.status is RunStatus.PAUSED
    assert a.status is NodeStatus.DONE
    assert a.output == "a"
    assert [item.uuid for item in out] == ["a"]
    assert b.runs == 0
    assert types(executor)[-1] == "paused"
    assert executor.errors == []


@pytest.mark.asyncio
async def test_node_timeout_while_pausing_fails():
    started_event = asyncio.Event()

    async def slow() -> str:
        started_event.set()
        await asyncio.sleep(1.0)
        return "slow"

    r = Node(slow, uuid="r", timeout=0.2)
    executor = TreeExecutor(roots=[r])
    task = asyncio.create_task(run(executor))
    await asyncio.wait_for(started_event.wait(), timeout=3.0)

    executor.pause()
    await task

    kinds = types(executor)
    assert executor.status is RunStatus.FAILED
    assert len(executor.errors) == 1
    assert r.status is NodeStatus.FAILED
    assert kinds[-1] == "failed"
    assert "paused" not in kinds
    assert kinds.count("pause_requested") == 1
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `timeout 120 uv run pytest -q tests/test_pause.py`
Expected: FAIL. 21 tests fail, most with `AttributeError: 'TreeExecutor' object has no attribute 'pause'` (some show an `AssertionError` or a FAILED status instead, because the `AttributeError` is raised inside a hook or a node and is recorded as a node error). Nothing hangs: every run is wrapped in a 3-second `wait_for`.

- [ ] **Step 3: Add `pause()` and teach `__mark_ended` the PAUSING case**

In `grafo/executor.py`, replace the whole `__mark_ended` method (currently lines 808-824):

```python
    def __mark_ended(self):
        """
        Decides the terminal status when a run ends. A node error gives FAILED,
        even after a user stop. Otherwise RUNNING becomes COMPLETED and
        CANCELLED stays CANCELLED. A terminal status never changes again.
        """
        if self._terminal_logged:
            return
        if self._status not in (RunStatus.RUNNING, RunStatus.CANCELLED):
            return
        at = self.__stamp()  # ? REASON: before the decision, so a clock error FAILs
        if len(self._errors) > self._errors_at_resume:
            self._status = RunStatus.FAILED
        elif self._status is RunStatus.RUNNING:
            self._status = RunStatus.COMPLETED
        self._terminal_logged = True
        self.__append(at, self._status.value)
```

with:

```python
    def __mark_ended(self):
        """
        Decides the status when a run ends. A node error (or a clock error)
        recorded since the latest `resume()` gives FAILED, even after a user
        stop or a pause. Otherwise RUNNING becomes COMPLETED, CANCELLED stays
        CANCELLED, and PAUSING becomes PAUSED with one `paused` event.
        `paused` is not terminal: `resume()` can run the run again. A
        terminal status never changes again.
        """
        if self._terminal_logged:
            return
        if self._status not in (
            RunStatus.RUNNING,
            RunStatus.PAUSING,
            RunStatus.CANCELLED,
        ):
            return
        at = self.__stamp()  # ? REASON: before the decision, so a clock error FAILs
        if len(self._errors) > self._errors_at_resume:
            self._status = RunStatus.FAILED
        elif self._status is RunStatus.PAUSING:
            self._status = RunStatus.PAUSED
            self.__append(at, "paused")  # ? REASON: not terminal; resume() goes on
            return
        elif self._status is RunStatus.RUNNING:
            self._status = RunStatus.COMPLETED
        self._terminal_logged = True
        self.__append(at, self._status.value)
```

Then, directly below `__mark_ended` and directly above `async def stop_tree(self) -> None:`, add the new method (keep one blank line between methods):

```python
    def pause(self) -> None:
        """
        Pauses a running tree between nodes. Synchronous and idempotent: it
        sets a flag and returns at once, and never raises.

        Does nothing unless `status` is RUNNING. While RUNNING it sets
        `status` to PAUSING, appends one `pause_requested` event with
        `data={"by": "host"}`, and stops the tree: no new node starts and no
        child is queued, while the nodes already running finish normally
        (their output, hooks and results are kept). Then `run()`,
        `yielding()` or `resume()` returns with `status` PAUSED and one
        `paused` event. Nodes taken off the queue without starting stay
        READY; `resume()` runs them and the rest of the tree.

        Safe to call from a hook or a node coroutine that holds the executor:
        it waits for nothing. A pause is not an error: it adds nothing to
        `errors`. If a node error is recorded before the run stops, the run
        ends FAILED instead. `stop_tree()` after `pause()` cancels the run.
        """
        if self._status is not RunStatus.RUNNING:
            return
        self._status = RunStatus.PAUSING
        self.__log("pause_requested", data={"by": "host"})
        self._stop.set()
```

Why this order: the status is PAUSING before the event so a clock error inside `__log` still leaves a PAUSING run that `__mark_ended` turns into FAILED; the stop flag is set last, and `__stamp` also sets it on a clock error.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `timeout 120 uv run pytest -q tests/test_pause.py`
Expected: PASS, `21 passed`.

- [ ] **Step 5: Write the failing `stop_tree()`-while-pausing test**

Append to the end of `tests/test_pause.py` (two blank lines before it):

```python
@pytest.mark.asyncio
async def test_stop_tree_while_pausing_cancels():
    fan = Fan()
    executor = await fan.build()
    task = asyncio.create_task(run(executor))
    await fan.wait_running()

    executor.pause()
    await executor.stop_tree()
    assert executor.status is RunStatus.CANCELLED

    fan.gate.set()
    await task

    kinds = types(executor)
    assert executor.status is RunStatus.CANCELLED
    assert kinds[-1] == "cancelled"
    assert "paused" not in kinds
    before = executor.events
    assert executor.pause() is None
    assert executor.events == before
    assert executor.status is RunStatus.CANCELLED
    with pytest.raises(RunStatusError) as info:
        await executor.resume()
    assert info.value.status is RunStatus.CANCELLED
```

- [ ] **Step 6: Run it to verify it fails**

Run: `timeout 120 uv run pytest -q tests/test_pause.py::test_stop_tree_while_pausing_cancels`
Expected: FAIL at `assert executor.status is RunStatus.CANCELLED` (the status is still `RunStatus.PAUSING`, because `stop_tree()` only cancels CREATED and RUNNING).

- [ ] **Step 7: Let `stop_tree()` cancel a pausing run**

In `grafo/executor.py`, replace the whole `stop_tree` method:

```python
    async def stop_tree(self) -> None:
        """
        Gracefully stops all workers. Running nodes finish; no new node starts.

        Sets `status` to CANCELLED at once when the run has not ended yet
        (CREATED or RUNNING). A node error recorded by the end of the run
        still turns it into FAILED. After the run has ended, `status` does
        not change.
        """
        await self.__shutdown()
        if self._status in (RunStatus.CREATED, RunStatus.RUNNING):
            self._status = RunStatus.CANCELLED
```

with:

```python
    async def stop_tree(self) -> None:
        """
        Gracefully stops all workers. Running nodes finish; no new node starts.

        Sets `status` to CANCELLED at once when the run has not ended yet
        (CREATED, RUNNING or PAUSING). A node error recorded by the end of the
        run still turns it into FAILED. After the run has ended, `status` does
        not change.
        """
        await self.__shutdown()
        if self._status in (RunStatus.CREATED, RunStatus.RUNNING, RunStatus.PAUSING):
            self._status = RunStatus.CANCELLED
```

- [ ] **Step 8: Run the pause tests to verify they all pass**

Run: `timeout 120 uv run pytest -q tests/test_pause.py`
Expected: PASS, `22 passed`.

- [ ] **Step 9: Document the two new event types on `Event`**

In `grafo/state.py`, in the `Event` class docstring, replace:

```text
    - type: `"run_started"`, `"node_started"`, `"node_finished"`,
      `"node_failed"`, `"resumed"` (appended by `TreeExecutor.resume()`),
      `"completed"`, `"failed"` or `"cancelled"`.
    - node: the node's uuid for node events; None for run events.
    - data: extra fields for the type, or None. `node_finished` has
      `{"runtime": float}`; `node_failed` has `{"type": str, "message": str}`.
```

with:

```text
    - type: `"run_started"`, `"node_started"`, `"node_finished"`,
      `"node_failed"`, `"pause_requested"` (appended by
      `TreeExecutor.pause()`), `"paused"` (appended when a pausing run
      stops), `"resumed"` (appended by `TreeExecutor.resume()`),
      `"completed"`, `"failed"` or `"cancelled"`.
    - node: the node's uuid for node events; None for run events.
    - data: extra fields for the type, or None. `node_finished` has
      `{"runtime": float}`; `node_failed` has `{"type": str, "message": str}`;
      `pause_requested` has `{"by": "host"}`.
```

(Docstring text only; no code in `grafo/state.py` changes.)

- [ ] **Step 10: Run every gate**

Run:

```bash
timeout 300 uv run pytest -q tests/
uv run ruff check .
uv run ruff format --check .
```

Expected: pytest reports `452 passed` (430 existing + 22 new) and no failure; the existing tests pass without edits. `ruff check` prints `All checks passed!`. `ruff format --check` reports every file already formatted. If `ruff format --check` flags `tests/test_pause.py` or `grafo/executor.py`, run `uv run ruff format tests/test_pause.py grafo/executor.py` (only those two files) and run the gates again.

- [ ] **Step 11: Commit**

```bash
git add tests/test_pause.py grafo/executor.py grafo/state.py
git commit -m "feat: add TreeExecutor.pause() ending the run PAUSED after the running nodes finish"
```

---

### Task 2: API reference for `pause()` and the new statuses

**Files:**
- Modify: `docs/api-reference/executor.md:125-126` (status table), `:297` (new `### pause` section above `### stop_tree`), `:309` (`stop_tree` paragraph)

**Interfaces:**
- Consumes: the behavior of `TreeExecutor.pause()`, `__mark_ended` and `stop_tree()` from Task 1.
- Produces: documentation only; nothing in code depends on it.

There is no unit test for documentation. The check is the gates: `ruff format --check .` also formats the Python code blocks inside `.md` files in this repo (commit 4b6e945), so every new ```` ```python ```` block must be valid, formatted Python.

- [ ] **Step 1: Update the two status table rows**

In `docs/api-reference/executor.md`, replace:

```text
| `PAUSING` | `"pausing"` | Reserved for a later release. Not set yet. |
| `PAUSED` | `"paused"` | Reserved for a later release. Not set yet. |
```

with:

```text
| `PAUSING` | `"pausing"` | `pause()` was called; running nodes finish, no new node starts. |
| `PAUSED` | `"paused"` | A pausing run stopped with no error; `resume()` continues it. |
```

- [ ] **Step 2: Name PAUSING in the `stop_tree` paragraph**

In the same file, in the paragraph under `### stop_tree` that starts with "Calling `stop_tree()` yourself", replace:

```text
if the run has not ended yet (`CREATED` or `RUNNING`).
```

with:

```text
if the run has not ended yet (`CREATED`, `RUNNING` or `PAUSING`).
```

- [ ] **Step 3: Add the `### pause` section**

In the same file, directly above the line `### stop_tree`, insert this block (it ends with one blank line, so `### stop_tree` follows after it):

````markdown
### pause

```python
def pause(self) -> None:
    """
    Pause a running tree between nodes. Synchronous and idempotent.
    """
```

`pause()` sets a flag and returns at once. It never waits and never raises, so a hook or a node coroutine that holds the executor can call it.

- It does nothing unless `executor.status` is `RunStatus.RUNNING`. A second call, a call before `run()`, and a call after the run has ended change nothing.
- While `RUNNING`, it sets `status` to `PAUSING` and appends one `pause_requested` event with `data == {"by": "host"}`.
- No new node starts and no child is queued. The nodes that are already running finish normally: their output is forwarded, their hooks run, and their results are returned. Queued nodes are dropped from the queue and stay `READY`.
- When the running nodes have finished, `run()`, `yielding()` or `resume()` returns with `status` `PAUSED` and one `paused` event. A pause is not an error: nothing is added to `executor.errors`.
- If a node raises before the run stops, the run ends `FAILED` instead. `stop_tree()` after `pause()` cancels the run.
- `await executor.resume()` on the same executor runs the rest of the tree. Each node runs once across the pause.

**Example:**
```python
async def pause_and_resume(executor: TreeExecutor) -> None:
    task = asyncio.create_task(executor.run())
    await asyncio.sleep(1)
    executor.pause()  # no await: returns at once
    await task  # returns when the running nodes have finished
    assert executor.status is RunStatus.PAUSED
    await executor.resume()
```

````

- [ ] **Step 4: Run every gate**

Run:

```bash
timeout 300 uv run pytest -q tests/
uv run ruff check .
uv run ruff format --check .
```

Expected: `452 passed`; `All checks passed!`; every file already formatted. If `ruff format --check` flags `docs/api-reference/executor.md`, the inserted Python blocks differ from the text above: copy them again exactly (do not run `ruff format` on the plan or spec files).

- [ ] **Step 5: Commit**

```bash
git add docs/api-reference/executor.md
git commit -m "docs: document TreeExecutor.pause() and the PAUSING and PAUSED statuses"
```

---

## Self-review against the spec

**Spec coverage.**

| Spec item | Where |
|---|---|
| R1 public surface (sync `pause`, returns `None`, no new export) | Task 1 Step 3; `test_pause_is_sync_and_noop_when_created` |
| R2 no-op unless RUNNING (CREATED, PAUSING, PAUSED, COMPLETED, FAILED, CANCELLED) | Task 1 Step 3 first line of `pause()`; T1, T2, T6, T12, T13 |
| R3 order: PAUSING, `pause_requested` via `__stamp`, stop flag; never raises | Task 1 Step 3; T3 (status and last event right after the call), T14 (clock failure) |
| R4 no new node starts, no child queued, running nodes finish and see PAUSING | Existing worker (unchanged); T3, T4, T5, T9 + Review Focus fan-out, yielding node, node coroutine |
| R5 PAUSED end for `run()`, `yielding()`, `resume()`; `paused` not terminal; nothing left to drop | Task 1 Step 3 `__mark_ended`; T3, T9, T10, T15 |
| R6 error while PAUSING ends FAILED, no `paused`, resumable | `__mark_ended` errors branch first; T11, T14 + Review Focus timeout |
| R7 `stop_tree()` while PAUSING cancels | Task 1 Step 7; T12 |
| R8 a pause is not an error | `executor.errors == []` asserted in T3, T4, T5, T7, T9 and Review Focus tests |
| R9 resume after a pause on the same executor; each node once; gapless `seq`; pause again | `resume()` unchanged; T7, T10, T15 |
| R10 `summary()` shows the pause | T8, T15 |
| R11 docstrings (`pause`, `stop_tree`, `__mark_ended`, `Event`) and API reference | Task 1 Steps 3, 7, 9; Task 2 |
| C12 no dependency, Python >= 3.10, API only grows, suite unchanged | Global Constraints; Task 1 Step 10 runs the untouched suite |

**Spec test numbers → test names (all in `tests/test_pause.py`, Task 1).**

| Spec | Test |
|---|---|
| T1 | `test_pause_is_sync_and_noop_when_created` |
| T2 | `test_pause_before_run_has_no_effect` |
| T3 | `test_pause_from_host_while_siblings_run` |
| T4 | `test_pause_drops_queued_node` |
| T5 | `test_pause_from_on_after_run_hook_no_deadlock` |
| T6 | `test_pause_idempotent` |
| T7 | `test_run_pause_resume_completes_each_node_once` |
| T8 | `test_summary_shows_pause_and_resume_times` |
| T9 | `test_pause_during_yielding` |
| T10 | `test_pause_with_nothing_left_completes_on_resume` |
| T11 | `test_node_error_while_pausing_fails` |
| T12 | `test_stop_tree_while_pausing_cancels` (Step 5) |
| T13 | `test_pause_noop_after_run_ends` (completed, failed, cancelled) |
| T14 | `test_pause_clock_failure_fails_run` |
| T15 | `test_pause_again_during_resumed_run` |
| Review Focus | `test_pause_while_yielding_node_streams`, `test_pause_drops_wide_fan_out`, `test_snapshot_while_pausing_saves_pausing`, `test_pause_from_node_coroutine`, `test_node_timeout_while_pausing_fails` |

**Choices this plan makes where the spec leaves room (for the reviewer).**

- T1 checks "no new export" as `grafo.__all__ == EXPORTS`, a literal copy of today's 22 names, and checks "stop flag untouched" by reading the private `executor._stop`.
- T4's guard ("q has no `node_started` yet") is recorded by the hook and asserted in the test body, not asserted inside the hook: an assertion inside a hook would only show up as a node error, which is harder to read.
- T8 and T15 call `executor.snapshot().summary()` as the spec says. `snapshot()` needs registered tasks and hooks, so those two tests (and the snapshot Review Focus test) register their coroutines and hooks; the autouse fixture clears the registries.
- T13's CANCELLED case calls `stop_tree()` before `run()` and then runs `run()` (the existing "stop before run" path, which ends CANCELLED with one `cancelled` event), so all three cases call `pause()` after a run's end.
- T14 uses a clock that fails on every call once broken, so `ex.errors` holds several `RuntimeError`s (from `pause()`, `node_finished` and the end); the test asserts all errors are `RuntimeError` and that `pause_requested` has the previous event's `at`.
- The plan was checked before it was written: the test file, the `executor.py` changes and the docs edit were applied to a scratch copy of this branch; `tests/test_pause.py` passed 22/22 five times in a row, `test_stop_tree_while_pausing_cancels` failed without the Step 7 change, the full suite passed (452), and `ruff check` / `ruff format --check` passed.
<!-- task-pipeline: validated -->
