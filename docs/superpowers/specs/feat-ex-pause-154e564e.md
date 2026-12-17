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
