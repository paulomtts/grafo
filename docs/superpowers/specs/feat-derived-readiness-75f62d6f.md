# Spec: derived readiness and `TreeExecutor.resume()`

- **Card:** 75f62d6f — "feat: derived readiness and resume()"
- **Parent card:** 1eefd143 — "Snapshot, restore and resume"
- **Milestone:** e0ae835d — "Durable runs: pause, resume and serializable runs"
- **Blocked by (done on this branch):** aac08319 — `TreeExecutor.restore()` (commits 42b32eb, 9afe97b, ca7e2b7, `a3945e3`)
- **Builds on (done):** d05b2713 (`snapshot()`), 6435e02b (`RunState`, `summary()`), 7134fe25 (event log), 71dec6f8 (`RunStatus`), 79233229 (`NodeStatus`, `node.runs`), 25837feb (injectable clock), PR #30 (stop fix, 0.3.7)
- **Date:** 2026-12-16
- **Kind:** new feature, additive. One new async method on `TreeExecutor`, one new public error class, one internal readiness helper, one change to how a run decides FAILED at its end.

## Sources and inherited constraints

There is no parent spec file in the repository. The parent design is the
owner's design page "Grafo durable runs" (Draft 12, 2026-12-16,
`https://claude.ai/artifact/JSsHDZZ8FP4Jr6CfanEY86`). Design page line numbers
below refer to the saved HTML copy of Draft 12 with **542 lines**, the same copy
`feat-treeexecutor-aac08319.md` cites (sibling specs that cite a 545-line copy
are 1-3 lines higher for the same item). Sibling spec line numbers refer to the
files in `docs/superpowers/specs/` on this branch.

| # | Constraint | Source |
|---|---|---|
| C1 | `resume()` moves a PAUSED or FAILED run back to RUNNING. "Resumed" is an action, not a state. CANCELLED cannot be resumed. | Design page lifecycle (line 287), state table (lines 325-327); card text |
| C2 | A failed run can be resumed: the failed node(s) are queued again together with the ready nodes; finished nodes do not run again. A run can hold several failed nodes; resume runs all of them again. | **D6** (line 211); **D18** (line 222, bullet line 226); node table `failed` (line 349) |
| C3 | Ready nodes are worked out from the graph and the event log, not read from a queue. "A node is ready when every parent has a node_finished event newer than this node's last node_started, or when the node never ran and all its parents have finished. Roots that never ran are ready. This also covers cycles, where a node that is done must run again." | **D20** (line 235); **Q4** (line 254); node table `ready` (line 346); `feat-treeexecutor-aac08319.md` C6 (line 30) |
| C4 | A node that was running when saved runs again from its start. A node that raises `Pause` is not done and runs again on resume. | **D7** (line 212); **D13** (line 218); `feat-treeexecutor-aac08319.md` C5 (line 29) |
| C5 | `resume()` queues the ready and failed nodes, then follows the `run()` path; the worker pool starts as it does in `run()`. It works on a restored executor and on the same in-memory executor. | Design page card A note (line 373); pause table "After resume()" (line 389); host flow (line 430) |
| C6 | The event log is append-only; `resume()` keeps adding to it and appends a `resumed` event (after a restore of the line-404 example it is `seq` 6). `seq` has no gaps across pause, restore, resume, fail and resume again. | **D15** (line 243); line 413; Tests row (line 449); `feat-treeexecutor-aac08319.md` C4 (line 28) |
| C7 | `summary()` already reads `resumed`: it opens a running interval, closes an open pause, and the time between a terminal event and a later `resumed` counts as neither running nor paused. | `feat-runstate-and-6435e02b.md` status table (line 274), "Running time" (lines 279-284), "Pauses" (lines 286-297), T17 (line 398) |
| C8 | `run()` and `yielding()` keep their return types; `resume()` returns what `run()` returns. | **D3** (line 208); design page example (line 363: `out = await ex.resume()`); card text |
| C9 | No new runtime dependency (`dependencies = []`); the API only grows; code that uses none of the new features behaves as on 0.3.7; Python >= 3.10; every new public name is exported from `grafo/__init__.py`. | Milestone and parent card "Rules for every card"; `feat-runstate-and-6435e02b.md` C11-C14 (lines 33-36) |
| C10 | A stopped tree (failure or stop) drops queued nodes and queues no child of a node that finishes late (PR #30); those nodes are recovered by readiness (C3), not by the queue. | **D17** (line 221); **D20** (line 235) |
| C11 | A saved node with status `ready` whose children already hold its forwarded output would raise `ForwardingOverrideError` if simply run again; `snapshot()` and `restore()` keep that state as it is and hand it to this card. | `feat-ex-snapshot-d05b2713.md` Out of scope (line 311); `feat-treeexecutor-aac08319.md` Out of scope (lines 328-332) |

**Open points the card leaves, and how this spec settles them.** Each is
**flagged for the card author**.

- **Error type for a wrong status.** No existing error fits. This spec adds a
  public `RunStatusError(RuntimeError)` with a `status` attribute (R2), named
  generally so the pause cards (154e564e, e62ad122) can reuse it.
- **A node that started and did not finish.** Read literally, D20 never makes
  such a node ready again, because its parents finished *before* it started.
  That contradicts C2 (failed node queued again) and C4 (a node cut off or
  paused by `raise Pause` runs again). This spec adds the rule "started and
  did not finish since" (R4 rule B), which is how the card's "a failed node
  is queued again" is met through the log.
- **A RUNNING saved state (crash recovery, D7, line 431).** The card says
  RUNNING raises. A state saved mid-run has status `running`, so
  `TreeExecutor.restore(state).resume()` raises `RunStatusError` for it. This
  spec follows the card; making crash snapshots resumable is left to the
  `on_checkpoint` card f2807659 or a later card.
- **Old errors.** Today a run ends FAILED when `ex.errors` is non-empty
  (`TreeExecutor.__mark_ended`, `grafo/executor.py:748`). After a resume, errors from earlier runs stay in
  `ex.errors` (history, saved by `snapshot()`), so that rule would end every
  resumed run FAILED. This spec decides FAILED from errors recorded **since
  the latest `resume()`** (R7).
- **Return value.** `run()` returns the executor's results list, which a
  restored executor does not have. `resume()` returns a **new** list holding
  only the results produced during that call (R6), so a live and a restored
  executor return the same thing, and the list an earlier `run()` returned is
  not changed.
- **Forwarded output already in a child (C11).** Before a node that ran
  before is queued again by `resume()`, the stale forwarded values are
  removed from its children (R5). Without this, a node that failed in its
  `on_after_run` hook (after forwarding) fails again on every resume with
  `ForwardingOverrideError`.
- **No ready node.** `resume()` does not raise; it appends `resumed`, then
  ends the run as `run()` would (COMPLETED, since no node ran) and returns
  `[]` (R6).

## Goal

A caller whose run ended FAILED, or whose run is PAUSED (today only through a
restored state; the pause cards add a live producer), calls
`await ex.resume()`. The executor works out which nodes are ready from the
graph and the event log, runs them and everything that follows, and ends
COMPLETED, FAILED (again) or CANCELLED, exactly as `run()` would. Finished
nodes do not run again unless the graph says they must (a cycle). The event
log goes on with one `resumed` event and stays gapless however many times the
run is resumed.

## Required behavior

### R1: public names

```python
from grafo import RunStatusError                         # new
async def TreeExecutor.resume(self) -> list[Node[N] | Chunk[N]]   # new
```

- `resume` takes no argument besides `self`.
- `RunStatusError` is exported from `grafo`, is the same object as
  `grafo.errors.RunStatusError`, and is in `grafo.__all__`, which stays
  sorted.

### R2: `RunStatusError` and the status gate

- `RunStatusError(RuntimeError)` in `grafo/errors.py`, with a docstring like the
  other errors there, saying it is raised when a method is called while the
  run is in a status that does not allow it. Constructor
  `RunStatusError(message: str, *, status: RunStatus)`; attribute `status`
  holds the given value; `str(e) == message`. `status` is keyword-only.
  (`grafo/errors.py` must not import `grafo/state.py` at runtime if that
  makes an import cycle; annotate with a string / `TYPE_CHECKING` import.)
- `resume()` is allowed only when `ex.status` is `RunStatus.FAILED` or
  `RunStatus.PAUSED`. For `CREATED`, `RUNNING`, `PAUSING`, `COMPLETED` and
  `CANCELLED` it raises
  `RunStatusError(f"Cannot resume run {ex.name!r}: its status is {status.value!r}; only 'failed' and 'paused' runs can be resumed.", status=status)`.
- The check is the first thing `resume()` does. When it raises, nothing has
  changed: no clock read, no event, no status change, no node touched, no
  worker started.

### R3: the `resumed` event and the reset

After the status check, in this order:

1. **Clock.** Read the clock once (`ex._now()`, not the recovering `__stamp`).
   If the clock raises (or returns a naive / non-datetime value), the error
   propagates out of `resume()` and nothing has changed (status, events,
   errors, nodes as before). This mirrors `run()` reading the clock before it
   queues anything (`grafo/executor.py:779-781`).
2. **Readiness.** Work out the ready nodes (R4).
3. **Reset of the stop state.** The stop flag is cleared, the count of stop
   sentinels is 0, the terminal-event flag is false (so this run end appends
   its own terminal event), the workers list is empty, the busy count is 0,
   the enqueued set is empty and the work queue is a new, empty queue.
   The errors-since-resume mark is set to `len(ex.errors)` (R7). The results
   list is a new empty list (R6).
4. **Status and event.** `ex.status` becomes `RUNNING`; one event
   `type="resumed"`, `node=None`, `data=None`, `at` = the time read in step 1,
   `seq = len(log) + 1` is appended. No `run_started` event is appended.
5. **Forward cleanup** (R5), then **queue** every ready node in readiness
   order: its status becomes `READY` and it goes on the queue once.
6. **Workers.** Start one worker per ready node, then follow the `run()` path
   unchanged: wait for the queue, shut down, gather the workers, decide the
   end (R7), return (R6). During the run, children are queued by the worker
   exactly as in `run()` (`grafo/executor.py:673-679`), so cycles, hooks that
   rewire the tree and the dynamic worker pool behave as in `run()`.

So the first event `resume()` appends is always `resumed`, and every
`node_started` of this call comes after it.

### R4: readiness (D20)

Readiness is computed from the current graph of the executor and its event
log only; it does not read the queue (there is none to read) and it does not
read `NodeStatus` except for `FAILED`.

**Graph.** The run's nodes are those reached from `ex.roots` by following
`children` (each node once; a node kept only as a `$node` reference in
someone's kwargs is not part of the graph). The **parents** of a node are the
distinct nodes of the graph that hold it in their `children`. A root can have
parents (a cycle back to a root).

**Log values**, per node uuid `u`:

- `S(u)`: the `seq` of the last `node_started` event with `node == u`, or 0 if
  there is none ("never ran").
- `F(u)`: the `seq` of the last `node_finished` event with `node == u`, or 0.

**Rule.** A node `n` of the graph is ready when **any** of these holds:

| Rule | Condition | Covers |
|---|---|---|
| A | `n.status is NodeStatus.FAILED` | C2, the card's "a failed node is queued again" (also for a hand-built state whose log lacks the `node_failed`) |
| B | `S(n) > 0` and `F(n) < S(n)` | its last run started and did not finish: it failed, was cut off (saved while running, C4), or raised `Pause` (D13) |
| C | `n` is in `ex.roots` and `S(n) == 0` | a root that never ran |
| D | `n` has at least one parent and **every** parent `p` has `F(p) > S(n)` | D20: every parent finished after this node last started; with `S(n) == 0` this is "never ran and all parents finished", which recovers children dropped by the stop path (C10); with `S(n) > 0` it is a done node in a cycle that must run again |

A node that matches none is not ready and keeps its status (for example a
finished root with no parents, a finished node whose parents all finished
before its last start, a child of a failed node, a node never reached).

**Order.** Ready nodes are listed in breadth-first order of the graph walk:
`ex.roots` in order, then each node's `children` in list order, each node at
its first visit. This order is the queue order.

**Internal helper** (for the planner; private, unit-testable without an event
loop): `_ready_nodes(roots: list[Node], events: list[Event]) -> list[Node]` at
module level in `grafo/executor.py`, pure: it reads nodes and events, changes
nothing, and returns the ready nodes in the order above.

### R5: forwarded values of a node that runs again

For every ready node `n` with `S(n) > 0` (it ran before), before it is queued:
for each child `c` in `n.children` whose uuid is in `n._forward_map` with
forward target `name`, if `name` is a key of `c.kwargs`, that key is removed
from `c.kwargs`. Nothing else in any kwargs changes. A ready node that never
ran (`S(n) == 0`) changes nothing. The node's run then forwards its new
output as usual.

So a node that failed in `on_after_run` (after it forwarded) and a done node
in a cycle that forwards both run again without `ForwardingOverrideError`.

### R6: return value

`resume()` returns a new `list` with the results produced during this call
only, the same way `run()` fills its list: a `Node` per finished non-yielding
node, each `Chunk` of a yielding node, in the order they were produced. With
no ready node it returns `[]`. The list an earlier `run()` or `resume()`
returned is not changed by a later call.

### R7: how the resumed run ends

- The end is decided as in `run()` (`__mark_ended`, `grafo/executor.py:737-753`)
  with one change: the run ends FAILED when **an error was recorded since the
  latest `resume()`** (that is, `len(ex.errors)` is greater than the mark set
  in R3 step 3), not when `ex.errors` is non-empty. For an executor that was
  never resumed the mark is 0, so `run()` and `yielding()` behave exactly as
  today (C9).
- A resumed run with no new error ends `COMPLETED` and appends `completed`;
  with a new node error (or clock error) it ends `FAILED` and appends
  `failed`; `stop_tree()` during it gives `CANCELLED` (or `FAILED` with a new
  error), as in `run()`. Exactly one terminal event is appended per
  `resume()` call that reaches its end.
- `ex.errors` keeps every earlier error, in order, and appends the new ones;
  `snapshot()` saves them all.
- A run that ends FAILED again can be resumed again; each call appends its own
  `resumed` and terminal event, and `seq` stays gapless (`1..len(log)`).

### R8: documentation in code

- `Event` docstring (`grafo/state.py`, the `type` bullet): add `"resumed"` to
  the list of types, with "appended by `TreeExecutor.resume()`".
- `resume()` docstring: what it does (R3-R7 in short), and a `Raises:` section
  naming `RunStatusError` and the clock errors (`TypeError`, `ValueError`, or
  whatever the clock raises).

## Error paths (summary)

| Condition | Result |
|---|---|
| Status `CREATED`, `RUNNING`, `PAUSING`, `COMPLETED` or `CANCELLED` | `RunStatusError` with `.status`; executor unchanged |
| `resume()` called while a `resume()` runs | status is `RUNNING` → `RunStatusError` |
| Clock raises or returns a bad value | that error propagates; executor unchanged |
| No ready node | `resumed` then `completed` appended; returns `[]` |
| A ready node fails again | run ends `FAILED`; `failed` appended; can be resumed again |

## Tests

One new file, `tests/test_resume.py`, with a module docstring. Same style as
`tests/test_restore.py`: copy (do not import from another test module)
`START`, `TickClock`, `FixedClock`, the autouse `clean_registries` fixture,
`registered_task`, `roundtrip` and `saved_node` from
`tests/test_restore.py:33-125`; every executor run or resume is wrapped in
`asyncio.wait_for(..., timeout=3.0)`. The readiness helper is imported as
`from grafo.executor import _ready_nodes`.

**Tiers.**

- **unit** (plain `def`, no event loop): the error class and export, and the
  readiness rule through the pure `_ready_nodes` helper on hand-built `Node`s
  and `Event`s. The rule is a table of cases; a pure function proves each case
  without workers or timing.
- **integration (in-process)** (`@pytest.mark.asyncio`): every test that calls
  `resume()`. `resume()` starts workers and runs coroutines, so it needs an
  event loop and the real worker path; a failed run's statuses, events and
  errors only exist after `run()`. grafo has no I/O or process boundary; "a new
  process" is simulated by a JSON round trip and clearing and refilling the
  registries (as `feat-treeexecutor-aac08319.md` C8), so no higher tier
  applies.

| # | Tier | Test | Proves |
|---|---|---|---|
| T1 | unit | `test_run_status_error_exported` | R1, R2: `grafo.RunStatusError is grafo.errors.RunStatusError`; it is in `grafo.__all__`; `__all__` sorted; subclass of `RuntimeError`; `RunStatusError("m", status=RunStatus.COMPLETED)` has `str == "m"` and `.status is RunStatus.COMPLETED`; positional `status` raises `TypeError`. |
| T2 | unit | `test_ready_roots_and_never_ran_children` | R4 rules C, D: chain `r → a → b` and root `q`; log `node_started r(1)`, `node_finished r(2)` → ready `[q, a]` in that order (q never ran; a's parent finished, a never ran); b is not ready. Empty log → `[r, q]`. |
| T3 | unit | `test_ready_failed_and_cut_off` | R4 rules A, B: `r → f`, `r → c`; log `start r, finish r, start f, failed f, start c` (c has no end) → `[f, c]`. A node with `status=FAILED` and no events at all is ready (rule A). A child of `f` (never ran, parent `F == 0`) is not ready. |
| T4 | unit | `test_ready_needs_every_parent` | R4 rule D: diamond `r → x`, `r → y`, `x → j`, `y → j`; log finishes `r` and `x` only → `j` not ready, `y` ready (it never ran and its parent finished). Add `finish y` → `j` ready. |
| T5 | unit | `test_ready_done_node_in_cycle` | R4 rule D with `S > 0`, C3 cycle: `a` root, edges `a → b`, `b → a`; log `start a(1), finish a(2), start b(3), finish b(4)` → `[a]` (b finished after a last started); b not ready (a finished before b started). Add `start a(5), finish a(6)` → `[b]` (a ran again after b last started, so b must run again; a is not ready because b finished before a's last start). A finished root with no parent is never ready. |
| T6 | unit | `test_ready_ignores_unreachable_and_reads_nothing_else` | R4 graph: a node only held in a root's kwargs, never connected, with `status=FAILED` is not returned; events for uuids not in the graph are ignored; a node listed twice in `children` appears once; `_ready_nodes` changes no node status and no list (compare before/after). |
| T7 | integration | `test_resume_failed_run_after_fixing_coroutine` | Card test, C2, R3, R6, R7: `r → ok`, `r → bad`, `bad → after`; `bad` raises `ValueError`. After `run()`: FAILED. Set `bad.coroutine` to a working coroutine; `out = await ex.resume()`. `ex.status is COMPLETED`; runs: `r 1, ok 1, bad 2, after 1`; `out == [bad, after]` (identity); `len(ex.errors) == 1` (the old one, kept); the list `run()` returned is unchanged; the log after the run's `failed` is `resumed, node_started bad, node_finished bad, node_started after, node_finished after, completed`. |
| T8 | integration | `test_resume_runs_children_dropped_by_the_stop` | R4 rule D with `S == 0`, C10: root `r` with children `bad` (raises at once) and `slow` (sleeps 0.1 s, child `late`). After `run()`: `late` never ran (PENDING). Fix `bad`, resume → `late.runs == 1`, `slow.runs == 1`, `bad.runs == 2`, COMPLETED. |
| T9 | integration | `test_resume_restored_paused_state` | Card test, C1, C6, C7: hand-built `RunState` with status `paused`, nodes `a` (done, runs 1) `→ b` (ready, runs 0) `→ c` (pending), registered tasks, events `run_started(1), node_started a(2), node_finished a(3), pause_requested{by: host}(4), paused(5)`. Pass it through `roundtrip`, clear and re-register the tasks, `TreeExecutor.restore(..., clock=TickClock())`, `await ex.resume()`. `a.runs == 1`; `b.runs == 1`; `c.runs == 1`; COMPLETED; the event at `seq` 6 is `resumed`; `snapshot().summary()["pauses"][0]["resumed_at"]` equals that event's `at`; the whole `seq` list is `1..n`. |
| T10 | integration | `test_resume_cycle_reruns_done_node` | Card test, R4 rule D (S > 0), R5: hand-built paused state: root `a` (done, runs 1), `b` (done, runs 1), edges `a → b` with `forward="x"` and `b → a`; `b.kwargs` holds `x` (forwarded earlier) and `$node` refs to `a` and itself; `b`'s task, on its second run, disconnects `b → a`; events `run_started, start a, finish a, start b, finish b, pause_requested, paused`. Restore and resume: no `ForwardingOverrideError`; `a.runs == 2`, `b.runs == 2`; `b.kwargs["x"]` is `a`'s new output; COMPLETED; `ex.errors == []`. |
| T11 | integration | `test_resuming_twice_keeps_one_gapless_log` | Card test, C6, R7: chain `r → b → c` with `TickClock`; `b` and `c` each fail on their first call only (a counter). `run()` → FAILED (b). `resume()` → FAILED again (c), returns `[b]`. `resume()` → COMPLETED, returns `[c]`. `[e.seq for e in ex.events] == list(range(1, len(ex.events) + 1))`; the type list equals exactly `run_started, node_started, node_finished, node_started, node_failed, failed, resumed, node_started, node_finished, node_started, node_failed, failed, resumed, node_started, node_finished, completed`; `at` values never decrease; `len(ex.errors) == 2`; `ex.snapshot().summary()["status"] == "completed"`. |
| T12 | integration | `test_resume_rejects_other_statuses` (parametrized: CREATED fresh executor, COMPLETED after a run, CANCELLED after `stop_tree()` before `run()`, RUNNING (called from inside a node while `run()` runs), PAUSING (restored state)) | R2: `pytest.raises(RunStatusError)` with `.status` equal to the status and the message naming it and the run; status, `events` and `errors` unchanged; a counting clock was not called by `resume()`. |
| T13 | integration | `test_resume_clock_failure_changes_nothing` | R3 step 1: FAILED run; then the clock raises `RuntimeError` → `resume()` raises it; `ex.status is FAILED`; `ex.events` and `ex.errors` unchanged; the failed node's status and runs unchanged. A clock returning a naive datetime → `ValueError`, same checks. |
| T14 | integration | `test_resume_with_no_ready_node_completes` | R3, R6, R7: restored paused state where every node is done and no rule matches; `resume()` returns `[]`; the log ends `resumed, completed`; COMPLETED. |
| T15 | integration | `test_resume_after_failure_in_on_after_run` | R5, C11: `a → b` with `forward="x"`; `a`'s `on_after_run` raises on its first call only. After `run()`: FAILED, `b.kwargs["x"]` set, `b` never ran. `resume()` → no `ForwardingOverrideError`; `a.runs == 2`, `b.runs == 1`; `b` received `a`'s output; COMPLETED; an unrelated key in `b.kwargs` is kept. |
| T16 | integration | `test_resume_restored_failed_run_new_process` | Card "restored state", aac08319 C8: run `r → bad` where `bad`'s registered task raises; snapshot; JSON blob; clear registries and register a **working** task under `bad`'s name; restore and resume → COMPLETED; `bad.runs == 2`; `ex.errors[0]` is a `RestoredError` (history kept), `len(ex.errors) == 1`. |
| T17 | integration | `test_resume_cut_off_node_runs_again` | R4 rule B, C4: restored paused state where node `n` has `node_started` and no end in the log and status `ready` (as a `raise Pause` or a cut-off would leave); resume → `n.runs` grows by 1 and the run COMPLETES. |
| T18 | integration | `test_stop_during_resume_cancels` | R7: FAILED run; fix the node; resume with the fixed node slow (0.2 s); call `stop_tree()` while it runs → ends `CANCELLED`, one `cancelled` event after `resumed`; a further `resume()` raises `RunStatusError`. |

The whole existing suite must still pass without edits (C9), which proves
`run()` / `yielding()` end FAILED and COMPLETED as before.

Verification gates (run under `timeout`, e.g. `timeout 300 uv run pytest -q tests/`):
`uv run pytest -q tests/`, `uv run ruff check .`, `uv run ruff format --check .`.
No type checker is configured.

## Files

- Modify: `grafo/errors.py` — `RunStatusError` (R2).
- Modify: `grafo/__init__.py` — import and export `RunStatusError`; `__all__` sorted.
- Modify: `grafo/executor.py` — `_ready_nodes` module-level helper (R4); `resume()` next to `run()` (R2, R3, R5, R6); the errors-since-resume mark in `__init__` (0) and in `__mark_ended` (R7).
- Modify: `grafo/state.py` — `Event` docstring (R8).
- Create: `tests/test_resume.py` — T1-T18.

## Out of scope

- Producing `PAUSING` / `PAUSED`, `pause()`, `pause_requested` / `paused`
  events and `raise Pause`: cards 154e564e, e62ad122. Here PAUSED is only
  tested through a restored state; those cards add live pause tests and may
  reuse `RunStatusError`.
- `on_checkpoint` (a save after each node and at the end): card f2807659.
  Resuming a state saved with status `running` (crash recovery, D7 line 431):
  not allowed by this card (R2); flagged above.
- `validate()`: card 2b0cecf5. User-guide and API-reference pages
  (`docs/user-guide/pause-and-resume.md`): card c37b1491.
- Resuming through `yielding()`; `yielding()` is unchanged.
- Any change to `RunState` / `NodeState` / `Event` fields, `summary()`,
  `snapshot()`, `restore()`, the registries, or how the worker runs a node and
  queues its children.
- Making the readiness rule fit hand-built states whose statuses contradict
  their log (other than rule A for `FAILED`).
- A yielding node that runs again keeps the chunks of its earlier run in its
  aggregated output (`Node._run_yielding` never clears `_aggregated_output`), so
  a forwarded or saved value then holds old and new chunks. This is the existing
  worker/node behaviour; `resume()` does not change it. Tests T7-T18 use
  non-yielding nodes only.
- The existing `Node.redirect` bug (`feat-ex-snapshot-d05b2713.md` line 316).

## Handoff to planner

Three tasks, in order (all but the first edit `grafo/executor.py`).

1. **`RunStatusError`:** class, export, docstring. Test T1.
2. **`_ready_nodes`:** the pure readiness helper (R4). Tests T2-T6.
3. **`resume()`:** status gate, clock read, reset, `resumed` event, forward
   cleanup, queueing, workers, return value, the errors-since-resume change in
   `__mark_ended`, the `Event` docstring. Tests T7-T18.

Keep `ruff format` off plan code snippets that are shown indented inside list
items (commit ec6682b).

Review Focus candidates (inputs the tests above do not fully pin):

- A ready node whose parent is itself (a self-loop `a → a`): rule D compares
  `F(a) > S(a)`, so a finished self-loop node is not ready; a failed one is
  (rule A).
- A resumed run where a hook disconnects a ready node before it is taken from
  the queue: it still runs (it is already queued), as in `run()`.
- `resume()` on a FAILED executor whose only error came from the clock (no
  failed node): readiness alone decides; the run can complete.
- A child that already holds a forwarded value from a parent that will **not**
  run again (another parent re-runs): only the re-running parent's targets
  are removed (R5); the other parent's value stays.
- Many ready nodes (wide fan-out after a stop): one worker per ready node at
  start, then the dynamic pool as in `run()`; no hang on `queue.join()`.
