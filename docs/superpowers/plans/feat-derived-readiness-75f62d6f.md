# Derived readiness and `TreeExecutor.resume()` Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add `await TreeExecutor.resume()`, which runs a FAILED or PAUSED run again from where it stopped (on the same executor or on one built by `restore()`), working out the nodes to run from the graph and the event log, plus the public `RunStatusError` it raises for any other status.

**Architecture:** A pure module-level helper `_ready_nodes(roots, events)` in `grafo/executor.py` walks the graph breadth-first and applies the four readiness rules (A: FAILED status, B: last run started and did not finish, C: root that never ran, D: every parent finished after this node last started). `resume()` checks the status, reads the clock once, works out the ready nodes, resets the per-run state (stop flag, sentinels, terminal flag, workers, queue, output list, an "errors at resume" mark), appends `resumed`, clears the stale forwarded values of nodes that ran before (`_clear_forwarded`), queues the ready nodes, starts one worker per ready node and then follows the `run()` path unchanged. `__mark_ended` decides FAILED from errors recorded since the latest `resume()` (the mark is 0 for an executor that was never resumed, so `run()` and `yielding()` behave as today).

**Tech Stack:** Python >= 3.10, stdlib only; pytest + pytest-asyncio (strict mode: every async test needs `@pytest.mark.asyncio`); ruff; uv.

**Spec:** `docs/superpowers/specs/feat-derived-readiness-75f62d6f.md` (copied in full below, under "The spec", before the tasks).

## Global Constraints

- No new runtime dependency: `pyproject.toml` keeps `dependencies = []` (C9).
- The API only grows; code that uses none of the new features behaves as on 0.3.7 (C9). The whole existing suite passes **without edits**.
- Python >= 3.10 (C9). Do not use `enum.StrEnum`, `asyncio.TaskGroup` or `asyncio.timeout`.
- Every new public name is exported from `grafo/__init__.py`; `grafo.__all__ == sorted(grafo.__all__)` (C9, R1).
- `RunStatusError(RuntimeError)` in `grafo/errors.py`; constructor `RunStatusError(message: str, *, status: RunStatus)`; `status` is keyword-only (R2). `grafo/errors.py` must not import `grafo/state.py` at runtime (import cycle: `state.py` imports `errors.py`); use a `TYPE_CHECKING` import and a string annotation.
- Exact message: `f"Cannot resume run {ex.name!r}: its status is {status.value!r}; only 'failed' and 'paused' runs can be resumed."` (R2).
- Signature (exact): `async def resume(self) -> list[Node[N] | Chunk[N]]`, no argument besides `self` (R1).
- The status check is the first thing `resume()` does; then the clock is read once with `self._now()` (not `__stamp`) before anything changes (R2, R3).
- `resume()` appends exactly one `resumed` event (`node=None`, `data=None`) and never a `run_started` (R3).
- Readiness reads only the graph from `ex.roots` through `children`, the event log, and `NodeStatus.FAILED`; it never reads a queue (R4).
- Every executor run or resume in a test is wrapped in `asyncio.wait_for(..., timeout=3.0)` (spec Tests).
- Test helpers are copied into `tests/test_resume.py`, never imported from another test module (spec Tests).
- Do not change `RunState` / `NodeState` / `Event` fields, `summary()`, `snapshot()`, `restore()`, the registries, `yielding()`, or how the worker runs a node and queues its children (Out of scope).
- Gates (run under `timeout`): `timeout 300 uv run pytest -q tests/`, `uv run ruff check .`, `uv run ruff format --check .`. No type checker.
- Never run `ruff format` on this plan or the spec (commit ec6682b); it is only for `.py` files.

## Review Focus

- **A node whose only parent is itself (self-loop `a -> a`), finished.** A person expects resume not to run it again, because `run()` never re-queues a node from its own finish. Not ready; ready only when it FAILED. The spec's Review Focus line states this outcome; the literal rule D would make it ready (`F(a) > S(a)`), so `_ready_nodes` does not count a node as its own parent. Pinned by `test_ready_self_loop` (Task 2).
- **A child holding a value forwarded by a parent that does not run again, while another parent runs again.** Only the re-running parent's forward target is removed; the other parent's value stays and reaches the child. Pinned by `test_resume_keeps_value_from_parent_that_does_not_rerun` (Task 3).
- **A FAILED run whose only error came from the clock (no failed node).** Readiness alone decides; with nothing ready, resume appends `resumed, completed`, returns `[]` and the old error stays in `errors`. Pinned by `test_resume_after_clock_failure_with_no_failed_node` (Task 3).
- **Many ready nodes at once (a wide fan-out dropped by a stop).** Every dropped node runs once; no hang on `queue.join()`. Pinned by `test_resume_wide_fan_out_runs_every_dropped_node` (Task 3), 20 dropped children.
- **`resume()` called while a `resume()` runs.** The second call raises `RunStatusError` with status RUNNING and changes nothing; the first call completes normally with one `resumed` event. Pinned by `test_resume_while_resuming_is_rejected` (Task 3).

## Notes for the implementer

- Run everything from the repository root with `uv run` (it uses the project's locked dev dependencies).
- `TreeExecutor` uses name-mangled private methods (`self.__append`, `self.__enqueue`, `self.__worker`, `self.__shutdown`, `self.__mark_ended`). Inside the class you call them with the double underscore exactly as written in the snippets; outside the class they are not reachable, which is why `_ready_nodes` and `_clear_forwarded` are module-level functions.
- `Node` has no `__eq__`/`__hash__`, so it hashes by identity; sets and dict keys of nodes are safe.
- A node's `_event` (an `asyncio.Event`) is set when its coroutine succeeds and is never cleared. The worker queues a child only when all of the child's `_parent_events` are set. That is why a child of a node that ran again is queued again after it.
- In the tests, the fake clocks count their calls in `.calls`; this is how a test proves `resume()` did not read the clock.
- The 4 tests in `tests/test_timeout_warning.py` need pytest's logging plugin (`caplog`); never pass `-p no:logging` when you run the whole suite.
- The spec numbers its tests T1-T18. The map from those numbers to test names is in the self-review at the end of this plan.

## The spec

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

## File structure

| File | Change | Responsibility |
|---|---|---|
| `grafo/errors.py` | Modify | `RunStatusError` (Task 1) |
| `grafo/__init__.py` | Modify | import and export `RunStatusError` (Task 1) |
| `grafo/executor.py` | Modify | `_ready_nodes` (Task 2); `_clear_forwarded`, `_errors_at_resume`, `__mark_ended` change, `resume()` (Task 3) |
| `grafo/state.py` | Modify | `Event` docstring lists `"resumed"` (Task 3) |
| `tests/test_resume.py` | Create (Task 1), extend (Tasks 2, 3) | every test of this card |

---

### Task 1: `RunStatusError` and its export

**Files:**
- Modify: `grafo/errors.py:1` (imports) and the end of the file (after `UnsupportedSchemaError`, line 103)
- Modify: `grafo/__init__.py:3-9` (the `.errors` import) and `grafo/__init__.py:23-45` (`__all__`)
- Create: `tests/test_resume.py`

**Interfaces:**
- Consumes: `grafo.state.RunStatus` (exists).
- Produces: `grafo.errors.RunStatusError(message: str, *, status: RunStatus)`, a `RuntimeError` subclass with attribute `status`; exported as `grafo.RunStatusError`. Task 3 raises it from `resume()`.

- [ ] **Step 1: Write the failing test**

Create `tests/test_resume.py` with exactly this content:

```python
"""`TreeExecutor.resume()` runs a FAILED or PAUSED run again from where it
stopped. The nodes to run are worked out from the graph and the event log
(`_ready_nodes`), never read from a queue: failed nodes, nodes whose last run
started and did not finish, roots that never ran, and nodes whose parents all
finished after the node last started. The event log goes on with one
`resumed` event and stays gapless however many times the run is resumed."""

import pytest

import grafo
import grafo.errors
from grafo import RunStatus, RunStatusError

# --- RunStatusError (unit) ------------------------------------------------------


def test_run_status_error_exported():
    assert grafo.RunStatusError is grafo.errors.RunStatusError
    assert "RunStatusError" in grafo.__all__
    assert grafo.__all__ == sorted(grafo.__all__)
    assert issubclass(RunStatusError, RuntimeError)

    error = RunStatusError("m", status=RunStatus.COMPLETED)

    assert str(error) == "m"
    assert error.status is RunStatus.COMPLETED
    with pytest.raises(TypeError):
        RunStatusError("m", RunStatus.COMPLETED)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `timeout 120 uv run pytest -q tests/test_resume.py`
Expected: FAIL — collection error `ImportError: cannot import name 'RunStatusError' from 'grafo'`.

- [ ] **Step 3: Write minimal implementation**

In `grafo/errors.py`, replace the first line

```python
from typing import Any
```

with

```python
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .state import RunStatus
```

and append this class at the end of the file (after `UnsupportedSchemaError`, keeping two blank lines before it):

```python
class RunStatusError(RuntimeError):
    """
    Exception raised when a method is called while the run is in a status that does not allow it, for example `TreeExecutor.resume()` on a run that completed.

    `status` holds the run's status at the time of the call.
    """

    def __init__(self, message: str, *, status: "RunStatus") -> None:
        super().__init__(message)
        self.status = status
```

In `grafo/__init__.py`, change the `.errors` import to

```python
from .errors import (
    RestoredError,
    RunStatusError,
    UnregisteredTaskError,
    UnserializableNodeError,
    UnserializableValueError,
    UnsupportedSchemaError,
)
```

and in `__all__` add `"RunStatusError",` directly after `"RunStatus",` (that keeps the list sorted):

```python
    "RunStatus",
    "RunStatusError",
    "TaskRegistry",
```

- [ ] **Step 4: Run test to verify it passes**

Run: `timeout 120 uv run pytest -q tests/test_resume.py`
Expected: PASS (1 passed).

Run: `timeout 300 uv run pytest -q tests/ && uv run ruff check . && uv run ruff format --check .`
Expected: all tests pass; `All checks passed!`; `already formatted`.

- [ ] **Step 5: Commit**

```bash
git add grafo/errors.py grafo/__init__.py tests/test_resume.py
git commit -m "feat: add RunStatusError for a method called in the wrong run status"
```

---

### Task 2: `_ready_nodes`, the pure readiness rule

**Files:**
- Modify: `grafo/executor.py:306` (insert a module-level function directly above `class TreeExecutor(Generic[N]):`)
- Modify: `tests/test_resume.py` (import block, helpers, new section at the end)

**Interfaces:**
- Consumes: `grafo.components.Node` (`uuid`, `status`, `children`), `grafo.state.Event` (`seq`, `type`, `node`), `grafo.state.NodeStatus` — all already imported in `grafo/executor.py`, as is `collections.deque`.
- Produces: `_ready_nodes(roots: list[Node], events: list[Event]) -> list[Node]` at module level in `grafo/executor.py`. Pure. Returns the ready nodes in breadth-first order (roots in order, then each node's children in list order, each node at its first visit). Task 3 calls it as `_ready_nodes(self._roots, self._events)`.

- [ ] **Step 1: Write the failing tests**

In `tests/test_resume.py`, replace the import block (everything from `import pytest` down to `from grafo import RunStatus, RunStatusError`) with:

```python
from datetime import datetime, timezone
from typing import Any

import pytest

import grafo
import grafo.errors
from grafo import Event, Node, NodeStatus, RunStatus, RunStatusError
from grafo.executor import _ready_nodes
```

Insert this block between the import block and the line `# --- RunStatusError (unit) ---...` (one blank line after the imports, two blank lines before the section comment):

```python
START = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)


def log(*entries: tuple[str, str | None]) -> list[Event]:
    """Events from `(type, node)` pairs, with `seq` 1, 2, ... and `at` START.
    `node_finished` gets `{"runtime": 0.0}`; `pause_requested` gets
    `{"by": "host"}`."""
    events = []
    for seq, (kind, node) in enumerate(entries, start=1):
        data: dict[str, Any] | None = None
        if kind == "node_finished":
            data = {"runtime": 0.0}
        elif kind == "pause_requested":
            data = {"by": "host"}
        events.append(Event(seq=seq, at=START, type=kind, node=node, data=data))
    return events


async def noop() -> None:
    return None


def plain(uuid: str, status: NodeStatus = NodeStatus.PENDING) -> Node:
    """A node for the pure readiness tests; it is never run."""
    node = Node(noop, uuid=uuid, timeout=5)
    node.status = status
    return node


def link(parent: Node, child: Node) -> None:
    """Adds `child` to `parent.children`. `_ready_nodes` reads only that."""
    parent.children.append(child)
```

Append this section at the end of the file (two blank lines before it):

```python
# --- _ready_nodes (unit) --------------------------------------------------------


def test_ready_roots_and_never_ran_children():
    r, a, b, q = plain("r"), plain("a"), plain("b"), plain("q")
    link(r, a)
    link(a, b)

    ready = _ready_nodes([r, q], log(("node_started", "r"), ("node_finished", "r")))

    assert ready == [q, a]
    assert _ready_nodes([r, q], []) == [r, q]


def test_ready_failed_and_cut_off():
    r, f, c, g = plain("r"), plain("f"), plain("c"), plain("g")
    link(r, f)
    link(r, c)
    link(f, g)
    events = log(
        ("node_started", "r"),
        ("node_finished", "r"),
        ("node_started", "f"),
        ("node_failed", "f"),
        ("node_started", "c"),
    )

    assert _ready_nodes([r], events) == [f, c]

    lone = plain("lone", NodeStatus.FAILED)
    assert _ready_nodes([lone], log(("node_started", "x"))) == [lone]
    lone.status = NodeStatus.PENDING
    assert _ready_nodes([lone], log(("node_started", "lone"))) == [lone]


def test_ready_needs_every_parent():
    r, x, y, j = plain("r"), plain("x"), plain("y"), plain("j")
    link(r, x)
    link(r, y)
    link(x, j)
    link(y, j)
    entries = [
        ("node_started", "r"),
        ("node_finished", "r"),
        ("node_started", "x"),
        ("node_finished", "x"),
    ]

    assert _ready_nodes([r], log(*entries)) == [y]

    entries += [("node_started", "y"), ("node_finished", "y")]
    assert _ready_nodes([r], log(*entries)) == [j]


def test_ready_done_node_in_cycle():
    a, b = plain("a"), plain("b")
    link(a, b)
    link(b, a)
    entries = [
        ("node_started", "a"),
        ("node_finished", "a"),
        ("node_started", "b"),
        ("node_finished", "b"),
    ]

    assert _ready_nodes([a], log(*entries)) == [a]

    entries += [("node_started", "a"), ("node_finished", "a")]
    assert _ready_nodes([a], log(*entries)) == [b]

    done_root = plain("c")
    events = log(("node_started", "c"), ("node_finished", "c"))
    assert _ready_nodes([done_root], events) == []


def test_ready_self_loop():
    a = plain("a")
    link(a, a)
    events = log(("node_started", "a"), ("node_finished", "a"))

    assert _ready_nodes([a], events) == []

    a.status = NodeStatus.FAILED
    assert _ready_nodes([a], events) == [a]


def test_ready_ignores_unreachable_and_reads_nothing_else():
    loose = plain("loose", NodeStatus.FAILED)
    r = Node(noop, uuid="r", timeout=5, kwargs={"ref": loose})
    a = plain("a")
    link(r, a)
    link(r, a)
    events = log(
        ("node_started", "r"),
        ("node_finished", "r"),
        ("node_started", "ghost"),
        ("node_failed", "loose"),
    )
    children_before = list(r.children)
    statuses_before = [r.status, a.status, loose.status]
    events_before = list(events)

    ready = _ready_nodes([r], events)

    assert ready == [a]
    assert r.children == children_before
    assert [r.status, a.status, loose.status] == statuses_before
    assert events == events_before
```

The whole file must now read exactly:

```python
"""`TreeExecutor.resume()` runs a FAILED or PAUSED run again from where it
stopped. The nodes to run are worked out from the graph and the event log
(`_ready_nodes`), never read from a queue: failed nodes, nodes whose last run
started and did not finish, roots that never ran, and nodes whose parents all
finished after the node last started. The event log goes on with one
`resumed` event and stays gapless however many times the run is resumed."""

from datetime import datetime, timezone
from typing import Any

import pytest

import grafo
import grafo.errors
from grafo import Event, Node, NodeStatus, RunStatus, RunStatusError
from grafo.executor import _ready_nodes

START = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)


def log(*entries: tuple[str, str | None]) -> list[Event]:
    """Events from `(type, node)` pairs, with `seq` 1, 2, ... and `at` START.
    `node_finished` gets `{"runtime": 0.0}`; `pause_requested` gets
    `{"by": "host"}`."""
    events = []
    for seq, (kind, node) in enumerate(entries, start=1):
        data: dict[str, Any] | None = None
        if kind == "node_finished":
            data = {"runtime": 0.0}
        elif kind == "pause_requested":
            data = {"by": "host"}
        events.append(Event(seq=seq, at=START, type=kind, node=node, data=data))
    return events


async def noop() -> None:
    return None


def plain(uuid: str, status: NodeStatus = NodeStatus.PENDING) -> Node:
    """A node for the pure readiness tests; it is never run."""
    node = Node(noop, uuid=uuid, timeout=5)
    node.status = status
    return node


def link(parent: Node, child: Node) -> None:
    """Adds `child` to `parent.children`. `_ready_nodes` reads only that."""
    parent.children.append(child)


# --- RunStatusError (unit) ------------------------------------------------------


def test_run_status_error_exported():
    assert grafo.RunStatusError is grafo.errors.RunStatusError
    assert "RunStatusError" in grafo.__all__
    assert grafo.__all__ == sorted(grafo.__all__)
    assert issubclass(RunStatusError, RuntimeError)

    error = RunStatusError("m", status=RunStatus.COMPLETED)

    assert str(error) == "m"
    assert error.status is RunStatus.COMPLETED
    with pytest.raises(TypeError):
        RunStatusError("m", RunStatus.COMPLETED)


# --- _ready_nodes (unit) --------------------------------------------------------


def test_ready_roots_and_never_ran_children():
    r, a, b, q = plain("r"), plain("a"), plain("b"), plain("q")
    link(r, a)
    link(a, b)

    ready = _ready_nodes([r, q], log(("node_started", "r"), ("node_finished", "r")))

    assert ready == [q, a]
    assert _ready_nodes([r, q], []) == [r, q]


def test_ready_failed_and_cut_off():
    r, f, c, g = plain("r"), plain("f"), plain("c"), plain("g")
    link(r, f)
    link(r, c)
    link(f, g)
    events = log(
        ("node_started", "r"),
        ("node_finished", "r"),
        ("node_started", "f"),
        ("node_failed", "f"),
        ("node_started", "c"),
    )

    assert _ready_nodes([r], events) == [f, c]

    lone = plain("lone", NodeStatus.FAILED)
    assert _ready_nodes([lone], log(("node_started", "x"))) == [lone]
    lone.status = NodeStatus.PENDING
    assert _ready_nodes([lone], log(("node_started", "lone"))) == [lone]


def test_ready_needs_every_parent():
    r, x, y, j = plain("r"), plain("x"), plain("y"), plain("j")
    link(r, x)
    link(r, y)
    link(x, j)
    link(y, j)
    entries = [
        ("node_started", "r"),
        ("node_finished", "r"),
        ("node_started", "x"),
        ("node_finished", "x"),
    ]

    assert _ready_nodes([r], log(*entries)) == [y]

    entries += [("node_started", "y"), ("node_finished", "y")]
    assert _ready_nodes([r], log(*entries)) == [j]


def test_ready_done_node_in_cycle():
    a, b = plain("a"), plain("b")
    link(a, b)
    link(b, a)
    entries = [
        ("node_started", "a"),
        ("node_finished", "a"),
        ("node_started", "b"),
        ("node_finished", "b"),
    ]

    assert _ready_nodes([a], log(*entries)) == [a]

    entries += [("node_started", "a"), ("node_finished", "a")]
    assert _ready_nodes([a], log(*entries)) == [b]

    done_root = plain("c")
    events = log(("node_started", "c"), ("node_finished", "c"))
    assert _ready_nodes([done_root], events) == []


def test_ready_self_loop():
    a = plain("a")
    link(a, a)
    events = log(("node_started", "a"), ("node_finished", "a"))

    assert _ready_nodes([a], events) == []

    a.status = NodeStatus.FAILED
    assert _ready_nodes([a], events) == [a]


def test_ready_ignores_unreachable_and_reads_nothing_else():
    loose = plain("loose", NodeStatus.FAILED)
    r = Node(noop, uuid="r", timeout=5, kwargs={"ref": loose})
    a = plain("a")
    link(r, a)
    link(r, a)
    events = log(
        ("node_started", "r"),
        ("node_finished", "r"),
        ("node_started", "ghost"),
        ("node_failed", "loose"),
    )
    children_before = list(r.children)
    statuses_before = [r.status, a.status, loose.status]
    events_before = list(events)

    ready = _ready_nodes([r], events)

    assert ready == [a]
    assert r.children == children_before
    assert [r.status, a.status, loose.status] == statuses_before
    assert events == events_before
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `timeout 120 uv run pytest -q tests/test_resume.py`
Expected: FAIL — collection error `ImportError: cannot import name '_ready_nodes' from 'grafo.executor'`.

- [ ] **Step 3: Write minimal implementation**

In `grafo/executor.py`, insert this function directly above `class TreeExecutor(Generic[N]):` (two blank lines before and after it):

```python
def _ready_nodes(roots: list[Node], events: list[Event]) -> list[Node]:
    """
    The nodes `resume()` queues, worked out from the graph and the event log
    only. Pure: reads the nodes and the events and changes nothing.

    The graph is every node reached from `roots` through `children`. The
    parents of a node are the other graph nodes that hold it in their
    `children` (a node is not its own parent, so a self-loop never makes a
    node ready). With S and F the `seq` of a node's last `node_started` and
    `node_finished` event (0 when there is none), a node is ready when:

    - A: its status is FAILED;
    - B: S > 0 and F < S (its last run started and did not finish);
    - C: it is a root and S == 0 (a root that never ran);
    - D: it has a parent and every parent's F is greater than its S.

    Returns them in breadth-first order: the roots in order, then each node's
    children in list order, each node at its first visit.
    """
    graph: dict[Node, list[Node]] = {}
    queue: deque[Node] = deque(roots)
    while queue:
        node = queue.popleft()
        if node in graph:
            continue
        graph[node] = []
        queue.extend(node.children)
    for node in graph:
        for child in dict.fromkeys(node.children):
            if child is not node:
                graph[child].append(node)
    started: dict[str, int] = {}
    finished: dict[str, int] = {}
    for event in events:
        if event.node is None:
            continue
        if event.type == "node_started":
            started[event.node] = max(started.get(event.node, 0), event.seq)
        elif event.type == "node_finished":
            finished[event.node] = max(finished.get(event.node, 0), event.seq)
    root_set = set(roots)
    ready = []
    for node, parents in graph.items():
        last_start = started.get(node.uuid, 0)
        last_finish = finished.get(node.uuid, 0)
        if (
            node.status is NodeStatus.FAILED
            or (last_start > 0 and last_finish < last_start)
            or (node in root_set and last_start == 0)
            or (parents and all(finished.get(p.uuid, 0) > last_start for p in parents))
        ):
            ready.append(node)
    return ready
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `timeout 120 uv run pytest -q tests/test_resume.py`
Expected: PASS (7 passed).

Run: `timeout 300 uv run pytest -q tests/ && uv run ruff check . && uv run ruff format --check .`
Expected: all tests pass; `All checks passed!`; `already formatted`. (If `ruff format --check` reports `grafo/executor.py`, run `uv run ruff format grafo/executor.py` and re-run the tests; the snippet above is already in ruff's format.)

- [ ] **Step 5: Commit**

```bash
git add grafo/executor.py tests/test_resume.py
git commit -m "feat: derive ready nodes from the graph and the event log"
```

---

### Task 3: `TreeExecutor.resume()`

**Files:**
- Modify: `grafo/executor.py:18-23` (the `.errors` import)
- Modify: `grafo/executor.py` — insert `_clear_forwarded` between `_ready_nodes` (Task 2) and `class TreeExecutor`
- Modify: `grafo/executor.py:354` (`__init__`, after `self._terminal_logged = ...`)
- Modify: `grafo/executor.py:748` (`__mark_ended`, the `if self._errors:` line)
- Modify: `grafo/executor.py:805` (insert `resume()` directly above `async def yielding(`)
- Modify: `grafo/state.py:115-116` (`Event` docstring, the `type` bullet)
- Modify: `tests/test_resume.py` (import block, helpers, two new sections at the end)

**Interfaces:**
- Consumes: `_ready_nodes(roots: list[Node], events: list[Event]) -> list[Node]` (Task 2); `RunStatusError(message: str, *, status: RunStatus)` (Task 1); existing `TreeExecutor` internals `self._now()`, `self.__append(at, kind)`, `self.__enqueue(node)`, `self.__worker()`, `self.__shutdown()`, `self.__mark_ended()`; `Node._forward_map: dict[str, tuple[str, hook | None]]` (child uuid → (forward target name, hook)).
- Produces: `async def TreeExecutor.resume(self) -> list[Node[N] | Chunk[N]]`; `_clear_forwarded(node: Node) -> None` (module level, private); `TreeExecutor._errors_at_resume: int` (private; 0 until a `resume()` sets it to `len(errors)`).

- [ ] **Step 1: Write the failing tests**

In `tests/test_resume.py`, replace the import block (everything from `from datetime import datetime, timezone` down to `from grafo.executor import _ready_nodes`) with:

```python
import asyncio
import json
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Any

import pytest

import grafo
import grafo.errors
from grafo import (
    EdgeState,
    Event,
    HookRegistry,
    Node,
    NodeState,
    NodeStatus,
    RestoredError,
    RunState,
    RunStatus,
    RunStatusError,
    TaskRegistry,
    TreeExecutor,
)
from grafo.executor import _ready_nodes
```

Insert this block directly above the line `# --- RunStatusError (unit) ---...` (that is, after the `link` helper; two blank lines before and after it):

```python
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


class SwitchClock:
    """A fake clock that returns START, raises RuntimeError("clock broke")
    or returns a naive datetime, as `mode` says. Counts its calls."""

    def __init__(self) -> None:
        self.calls = 0
        self.mode = "ok"

    def __call__(self) -> datetime:
        self.calls += 1
        if self.mode == "raise":
            raise RuntimeError("clock broke")
        if self.mode == "naive":
            return datetime(2026, 1, 2, 3, 4, 5)
        return START


class FailOnCallClock:
    """A fake clock that returns START, but raises RuntimeError on its n-th
    call (n from 1) only."""

    def __init__(self, fail_on: int) -> None:
        self.calls = 0
        self.fail_on = fail_on

    def __call__(self) -> datetime:
        self.calls += 1
        if self.calls == self.fail_on:
            raise RuntimeError("clock broke")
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


def roundtrip(state: RunState) -> RunState:
    """`state` after `to_dict()`, a JSON text round trip and `from_dict()`."""
    return RunState.from_dict(json.loads(json.dumps(state.to_dict(), allow_nan=False)))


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


def restored(state: RunState, clock: Callable[[], datetime]) -> TreeExecutor:
    """`state` saved as JSON text, the registries cleared and every task in
    `state.nodes` registered again under its name (a new process), then
    `TreeExecutor.restore()` with `clock`."""
    blob = json.dumps(state.to_dict(), allow_nan=False)
    names = {node.task: TaskRegistry.get(node.task) for node in state.nodes.values()}
    TaskRegistry.clear()
    for name, fn in names.items():
        TaskRegistry.register(name, fn)
    return TreeExecutor.restore(RunState.from_dict(json.loads(blob)), clock=clock)


async def run(executor: TreeExecutor) -> list:
    """`executor.run()`, failing the test after 3 seconds."""
    return await asyncio.wait_for(executor.run(), timeout=3.0)


async def resume(executor: TreeExecutor) -> list:
    """`executor.resume()`, failing the test after 3 seconds."""
    return await asyncio.wait_for(executor.resume(), timeout=3.0)


def types_after(executor: TreeExecutor, seq: int) -> list[str]:
    """The types of the events with a `seq` greater than `seq`, in order."""
    return [e.type for e in executor.events if e.seq > seq]


def assert_gapless(executor: TreeExecutor) -> None:
    seqs = [e.seq for e in executor.events]
    assert seqs == list(range(1, len(seqs) + 1))
```

Append these two sections at the end of the file (two blank lines before them):

```python
# --- resume() on a live executor (integration) ---------------------------------


@pytest.mark.asyncio
async def test_resume_failed_run_after_fixing_coroutine():
    async def broken() -> str:
        await asyncio.sleep(0.01)  # so that `ok` has finished when this fails
        raise ValueError("boom")

    async def fixed() -> str:
        return "fixed"

    r = Node(registered_task("r"), uuid="r", timeout=5)
    ok = Node(registered_task("ok"), uuid="ok", timeout=5)
    bad = Node(broken, uuid="bad", timeout=5)
    after = Node(registered_task("after"), uuid="after", timeout=5)
    await r.connect(ok)
    await r.connect(bad)
    await bad.connect(after)
    executor = TreeExecutor(uuid="run-7", roots=[r], clock=TickClock())
    first = await run(executor)
    first_copy = list(first)
    assert executor.status is RunStatus.FAILED
    failed_seq = executor.events[-1].seq

    bad.coroutine = fixed
    out = await resume(executor)

    assert executor.status is RunStatus.COMPLETED
    assert [r.runs, ok.runs, bad.runs, after.runs] == [1, 1, 2, 1]
    assert len(out) == 2
    assert out[0] is bad
    assert out[1] is after
    assert len(executor.errors) == 1
    assert isinstance(executor.errors[0], ValueError)
    assert first == first_copy
    assert out is not first
    assert types_after(executor, failed_seq) == [
        "resumed",
        "node_started",
        "node_finished",
        "node_started",
        "node_finished",
        "completed",
    ]
    assert [e.node for e in executor.events if e.seq > failed_seq] == [
        None,
        "bad",
        "bad",
        "after",
        "after",
        None,
    ]
    assert_gapless(executor)


async def stopped_tree(
    late_count: int,
) -> tuple[TreeExecutor, Node, Node, Node, list[Node]]:
    """Runs `r -> bad`, `r -> slow`, `slow -> late0..` where `bad` fails while
    `slow` sleeps, so the stop drops every `late` node. Returns the executor,
    `r`, `bad`, `slow` and the `late` nodes. The run ended FAILED."""

    async def broken() -> str:
        await asyncio.sleep(0.01)  # so that `slow` has started when this fails
        raise ValueError("boom")

    async def sleepy() -> str:
        await asyncio.sleep(0.1)
        return "slow"

    r = Node(registered_task("r"), uuid="r", timeout=5)
    bad = Node(broken, uuid="bad", timeout=5)
    slow = Node(sleepy, uuid="slow", timeout=5)
    lates = [
        Node(registered_task(f"late{i}"), uuid=f"late{i}", timeout=5)
        for i in range(late_count)
    ]
    await r.connect(bad)
    await r.connect(slow)
    for late in lates:
        await slow.connect(late)
    executor = TreeExecutor(uuid="run-8", roots=[r], clock=TickClock())
    await run(executor)
    assert executor.status is RunStatus.FAILED
    assert slow.runs == 1
    assert all(late.runs == 0 for late in lates)
    assert all(late.status is NodeStatus.PENDING for late in lates)
    return executor, r, bad, slow, lates


@pytest.mark.asyncio
async def test_resume_runs_children_dropped_by_the_stop():
    executor, r, bad, slow, (late,) = await stopped_tree(1)

    bad.coroutine = registered_task("fixed")
    await resume(executor)

    assert executor.status is RunStatus.COMPLETED
    assert late.runs == 1
    assert late.status is NodeStatus.DONE
    assert slow.runs == 1
    assert bad.runs == 2
    assert r.runs == 1


@pytest.mark.asyncio
async def test_resume_wide_fan_out_runs_every_dropped_node():
    executor, _, bad, _, lates = await stopped_tree(20)

    bad.coroutine = registered_task("fixed")
    out = await resume(executor)

    assert executor.status is RunStatus.COMPLETED
    assert all(late.runs == 1 for late in lates)
    assert len(out) == 21
    assert {node.uuid for node in out} == {"bad"} | {late.uuid for late in lates}
    assert_gapless(executor)


@pytest.mark.asyncio
async def test_resuming_twice_keeps_one_gapless_log():
    calls = {"b": 0, "c": 0}

    def fails_once(name: str) -> Callable[..., Any]:
        async def coroutine() -> str:
            calls[name] += 1
            if calls[name] == 1:
                raise ValueError(f"{name} first call")
            return name

        TaskRegistry.register(name, coroutine)  # so that snapshot() can save it
        return coroutine

    r = Node(registered_task("r"), uuid="r", timeout=5)
    b = Node(fails_once("b"), uuid="b", timeout=5)
    c = Node(fails_once("c"), uuid="c", timeout=5)
    await r.connect(b)
    await b.connect(c)
    executor = TreeExecutor(uuid="run-11", roots=[r], clock=TickClock())

    await run(executor)
    assert executor.status is RunStatus.FAILED
    second = await resume(executor)
    assert executor.status is RunStatus.FAILED
    assert second == [b]
    third = await resume(executor)
    assert executor.status is RunStatus.COMPLETED
    assert third == [c]

    assert_gapless(executor)
    assert [e.type for e in executor.events] == [
        "run_started",
        "node_started",
        "node_finished",
        "node_started",
        "node_failed",
        "failed",
        "resumed",
        "node_started",
        "node_finished",
        "node_started",
        "node_failed",
        "failed",
        "resumed",
        "node_started",
        "node_finished",
        "completed",
    ]
    times = [e.at for e in executor.events]
    assert times == sorted(times)
    assert len(executor.errors) == 2
    assert executor.snapshot().summary()["status"] == "completed"


async def assert_rejected(
    executor: TreeExecutor, clock: FixedClock, status: RunStatus
) -> None:
    """`resume()` raises RunStatusError for `status` and changes nothing."""
    events_before = executor.events
    errors_before = list(executor.errors)
    calls_before = clock.calls

    with pytest.raises(RunStatusError) as info:
        await executor.resume()

    assert info.value.status is status
    assert str(info.value) == (
        f"Cannot resume run {executor.name!r}: its status is {status.value!r}; "
        f"only 'failed' and 'paused' runs can be resumed."
    )
    assert executor.status is status
    assert executor.events == events_before
    assert executor.errors == errors_before
    assert clock.calls == calls_before


async def reject_created(clock: FixedClock) -> None:
    a = Node(registered_task("a"), uuid="a", timeout=5)
    executor = TreeExecutor(uuid="run-created", roots=[a], clock=clock)
    await assert_rejected(executor, clock, RunStatus.CREATED)
    assert a.runs == 0


async def reject_completed(clock: FixedClock) -> None:
    a = Node(registered_task("a"), uuid="a", timeout=5)
    executor = TreeExecutor(uuid="run-completed", roots=[a], clock=clock)
    await run(executor)
    await assert_rejected(executor, clock, RunStatus.COMPLETED)
    assert a.runs == 1


async def reject_cancelled(clock: FixedClock) -> None:
    a = Node(registered_task("a"), uuid="a", timeout=5)
    executor = TreeExecutor(uuid="run-cancelled", roots=[a], clock=clock)
    await executor.stop_tree()
    await assert_rejected(executor, clock, RunStatus.CANCELLED)
    assert a.runs == 0


async def reject_running(clock: FixedClock) -> None:
    holder: dict[str, Any] = {}

    async def probe() -> None:
        await assert_rejected(holder["executor"], clock, RunStatus.RUNNING)
        holder["checked"] = True

    a = Node(probe, uuid="a", timeout=5)
    executor = TreeExecutor(uuid="run-running", roots=[a], clock=clock)
    holder["executor"] = executor
    await run(executor)
    assert executor.errors == []
    assert holder.get("checked") is True
    assert executor.status is RunStatus.COMPLETED


async def reject_pausing(clock: FixedClock) -> None:
    registered_task("t")
    state = RunState(
        run_id="run-pausing",
        status=RunStatus.PAUSING,
        saved_at=START,
        roots=["a"],
        nodes={"a": saved_node(status=NodeStatus.READY)},
        events=log(
            ("run_started", None),
            ("pause_requested", None),
        ),
    )
    executor = TreeExecutor.restore(roundtrip(state), clock=clock)
    await assert_rejected(executor, clock, RunStatus.PAUSING)
    assert executor.roots[0].runs == 0


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "case",
    [
        reject_created,
        reject_completed,
        reject_cancelled,
        reject_running,
        reject_pausing,
    ],
    ids=["created", "completed", "cancelled", "running", "pausing"],
)
async def test_resume_rejects_other_statuses(case):
    await asyncio.wait_for(case(FixedClock()), timeout=3.0)


@pytest.mark.asyncio
async def test_resume_while_resuming_is_rejected():
    async def broken() -> str:
        raise ValueError("boom")

    async def slow_fix() -> str:
        await asyncio.sleep(0.05)
        return "fixed"

    bad = Node(broken, uuid="bad", timeout=5)
    clock = FixedClock()
    executor = TreeExecutor(uuid="run-twice", roots=[bad], clock=clock)
    await run(executor)
    bad.coroutine = slow_fix

    first = asyncio.create_task(executor.resume())
    await asyncio.sleep(0.01)
    await assert_rejected(executor, clock, RunStatus.RUNNING)
    out = await asyncio.wait_for(first, timeout=3.0)

    assert out == [bad]
    assert executor.status is RunStatus.COMPLETED
    assert [e.type for e in executor.events].count("resumed") == 1
    assert bad.runs == 2


@pytest.mark.asyncio
async def test_resume_clock_failure_changes_nothing():
    async def broken() -> str:
        raise ValueError("boom")

    r = Node(registered_task("r"), uuid="r", timeout=5)
    bad = Node(broken, uuid="bad", timeout=5)
    await r.connect(bad)
    clock = SwitchClock()
    executor = TreeExecutor(uuid="run-13", roots=[r], clock=clock)
    await run(executor)
    assert executor.status is RunStatus.FAILED
    events_before = executor.events
    errors_before = list(executor.errors)

    for mode, error in (("raise", RuntimeError), ("naive", ValueError)):
        clock.mode = mode
        with pytest.raises(error):
            await resume(executor)

        assert executor.status is RunStatus.FAILED
        assert executor.events == events_before
        assert executor.errors == errors_before
        assert bad.status is NodeStatus.FAILED
        assert bad.runs == 1

    clock.mode = "ok"
    bad.coroutine = registered_task("fixed")
    await resume(executor)
    assert executor.status is RunStatus.COMPLETED
    assert bad.runs == 2


@pytest.mark.asyncio
async def test_resume_after_clock_failure_with_no_failed_node():
    r = Node(registered_task("r"), uuid="r", timeout=5)
    # Calls: run_started 1, node_started 2, node_finished 3, the run's end 4.
    executor = TreeExecutor(uuid="run-clock", roots=[r], clock=FailOnCallClock(4))
    await run(executor)
    assert executor.status is RunStatus.FAILED
    assert r.status is NodeStatus.DONE
    failed_seq = executor.events[-1].seq

    out = await resume(executor)

    assert out == []
    assert executor.status is RunStatus.COMPLETED
    assert types_after(executor, failed_seq) == ["resumed", "completed"]
    assert len(executor.errors) == 1
    assert r.runs == 1


@pytest.mark.asyncio
async def test_resume_after_failure_in_on_after_run():
    calls = {"after": 0}

    async def after_hook() -> None:
        calls["after"] += 1
        if calls["after"] == 1:
            raise ValueError("after failed")

    async def a_task() -> str:
        return "a-output"

    async def b_task(x: str, keep: str) -> str:
        return f"{x}+{keep}"

    a = Node(a_task, uuid="a", timeout=5, on_after_run=(after_hook, None))
    b = Node(b_task, uuid="b", timeout=5, kwargs={"keep": "k"})
    await a.connect(b, forward="x")
    executor = TreeExecutor(uuid="run-15", roots=[a], clock=TickClock())
    await run(executor)
    assert executor.status is RunStatus.FAILED
    assert b.kwargs["x"] == "a-output"
    assert b.runs == 0

    await resume(executor)

    assert executor.status is RunStatus.COMPLETED
    assert a.runs == 2
    assert b.runs == 1
    assert b.kwargs == {"keep": "k", "x": "a-output"}
    assert b.output == "a-output+k"


@pytest.mark.asyncio
async def test_stop_during_resume_cancels():
    async def broken() -> str:
        raise ValueError("boom")

    async def slow_fix() -> str:
        await asyncio.sleep(0.2)
        return "fixed"

    bad = Node(broken, uuid="bad", timeout=5)
    clock = FixedClock()
    executor = TreeExecutor(uuid="run-18", roots=[bad], clock=clock)
    await run(executor)
    failed_seq = executor.events[-1].seq
    bad.coroutine = slow_fix

    task = asyncio.create_task(executor.resume())
    await asyncio.sleep(0.05)
    await executor.stop_tree()
    await asyncio.wait_for(task, timeout=3.0)

    assert executor.status is RunStatus.CANCELLED
    types = types_after(executor, failed_seq)
    assert types[0] == "resumed"
    assert types[-1] == "cancelled"
    assert types.count("cancelled") == 1
    assert len(executor.errors) == 1
    await assert_rejected(executor, clock, RunStatus.CANCELLED)


# --- resume() on a restored executor (integration) ------------------------------


@pytest.mark.asyncio
async def test_resume_restored_paused_state():
    for name in ("a", "b", "c"):
        registered_task(name)
    state = RunState(
        run_id="run-9",
        status=RunStatus.PAUSED,
        saved_at=START,
        roots=["a"],
        nodes={
            "a": saved_node("a", status=NodeStatus.DONE, runs=1, output="a"),
            "b": saved_node("b", status=NodeStatus.READY, level=1),
            "c": saved_node("c", level=2),
        },
        edges=[EdgeState(parent="a", child="b"), EdgeState(parent="b", child="c")],
        events=log(
            ("run_started", None),
            ("node_started", "a"),
            ("node_finished", "a"),
            ("pause_requested", None),
            ("paused", None),
        ),
    )
    executor = restored(state, TickClock())
    a = executor.roots[0]
    b = a.children[0]
    c = b.children[0]

    out = await resume(executor)

    assert [a.runs, b.runs, c.runs] == [1, 1, 1]
    assert out == [b, c]
    assert executor.status is RunStatus.COMPLETED
    resumed = executor.events[5]
    assert resumed.seq == 6
    assert resumed.type == "resumed"
    summary = executor.snapshot().summary()
    assert summary["pauses"][0]["resumed_at"] == resumed.to_dict()["at"]
    assert summary["status"] == "completed"
    assert_gapless(executor)


@pytest.mark.asyncio
async def test_resume_cycle_reruns_done_node():
    async def a_task() -> str:
        return "new-a"

    async def b_task(x: str, me: Node, back: Node) -> str:
        # The first run of `b` is only in the hand-built log; this call is
        # its second run, which ends the cycle.
        await me.disconnect(back)
        return f"b saw {x}"

    TaskRegistry.register("a_task", a_task)
    TaskRegistry.register("b_task", b_task)
    state = RunState(
        run_id="run-10",
        status=RunStatus.PAUSED,
        saved_at=START,
        roots=["a"],
        nodes={
            "a": saved_node("a_task", status=NodeStatus.DONE, runs=1, output="old-a"),
            "b": saved_node(
                "b_task",
                status=NodeStatus.DONE,
                runs=1,
                level=1,
                kwargs={"x": "old-a", "me": {"$node": "b"}, "back": {"$node": "a"}},
                output="b saw old-a",
            ),
        },
        edges=[
            EdgeState(parent="a", child="b", forward="x"),
            EdgeState(parent="b", child="a"),
        ],
        events=log(
            ("run_started", None),
            ("node_started", "a"),
            ("node_finished", "a"),
            ("node_started", "b"),
            ("node_finished", "b"),
            ("pause_requested", None),
            ("paused", None),
        ),
    )
    executor = restored(state, TickClock())
    a = executor.roots[0]
    b = a.children[0]

    await resume(executor)

    assert executor.errors == []
    assert executor.status is RunStatus.COMPLETED
    assert a.runs == 2
    assert b.runs == 2
    assert b.kwargs["x"] == "new-a"
    assert b.output == "b saw new-a"
    assert b.children == []


@pytest.mark.asyncio
async def test_resume_keeps_value_from_parent_that_does_not_rerun():
    async def c_task(x: str, y: str) -> str:
        return f"{x}/{y}"

    registered_task("p1")
    registered_task("p2")
    TaskRegistry.register("c_task", c_task)
    state = RunState(
        run_id="run-two-parents",
        status=RunStatus.PAUSED,
        saved_at=START,
        roots=["p1", "p2"],
        nodes={
            "p1": saved_node("p1", status=NodeStatus.READY, runs=1),
            "p2": saved_node("p2", status=NodeStatus.DONE, runs=1, output="p2"),
            "c": saved_node("c_task", level=1, kwargs={"x": "stale", "y": "old-p2"}),
        },
        edges=[
            EdgeState(parent="p1", child="c", forward="x"),
            EdgeState(parent="p2", child="c", forward="y"),
        ],
        events=log(
            ("run_started", None),
            ("node_started", "p1"),
            ("node_started", "p2"),
            ("node_finished", "p2"),
            ("pause_requested", None),
            ("paused", None),
        ),
    )
    executor = restored(state, TickClock())
    p1, p2 = executor.roots
    c = p1.children[0]

    await resume(executor)

    assert executor.errors == []
    assert executor.status is RunStatus.COMPLETED
    assert [p1.runs, p2.runs, c.runs] == [2, 1, 1]
    assert c.kwargs == {"x": "p1", "y": "old-p2"}
    assert c.output == "p1/old-p2"


@pytest.mark.asyncio
async def test_resume_with_no_ready_node_completes():
    registered_task("t")
    state = RunState(
        run_id="run-14",
        status=RunStatus.PAUSED,
        saved_at=START,
        roots=["a"],
        nodes={
            "a": saved_node(status=NodeStatus.DONE, runs=1),
            "b": saved_node(status=NodeStatus.DONE, runs=1, level=1),
        },
        edges=[EdgeState(parent="a", child="b")],
        events=log(
            ("run_started", None),
            ("node_started", "a"),
            ("node_finished", "a"),
            ("node_started", "b"),
            ("node_finished", "b"),
            ("pause_requested", None),
            ("paused", None),
        ),
    )
    executor = restored(state, TickClock())

    out = await resume(executor)

    assert out == []
    assert executor.status is RunStatus.COMPLETED
    assert [e.type for e in executor.events][-2:] == ["resumed", "completed"]
    a = executor.roots[0]
    assert [a.runs, a.children[0].runs] == [1, 1]
    assert_gapless(executor)


@pytest.mark.asyncio
async def test_resume_restored_failed_run_new_process():
    async def broken() -> str:
        raise ValueError("boom")

    async def working() -> str:
        return "works"

    TaskRegistry.register("bad_task", broken)
    r = Node(registered_task("r_task"), uuid="r", timeout=5)
    bad = Node(broken, uuid="bad", timeout=5)
    await r.connect(bad)
    live = TreeExecutor(uuid="run-16", roots=[r], clock=FixedClock())
    await run(live)
    assert live.status is RunStatus.FAILED
    blob = json.dumps(live.snapshot().to_dict(), allow_nan=False)

    TaskRegistry.clear()
    registered_task("r_task")
    TaskRegistry.register("bad_task", working)
    executor = TreeExecutor.restore(
        RunState.from_dict(json.loads(blob)), clock=FixedClock()
    )
    out = await resume(executor)

    bad2 = executor.roots[0].children[0]
    assert executor.status is RunStatus.COMPLETED
    assert out == [bad2]
    assert bad2.runs == 2
    assert executor.roots[0].runs == 1
    assert len(executor.errors) == 1
    assert isinstance(executor.errors[0], RestoredError)
    assert str(executor.errors[0]) == "boom"


@pytest.mark.asyncio
async def test_resume_cut_off_node_runs_again():
    registered_task("t")
    state = RunState(
        run_id="run-17",
        status=RunStatus.PAUSED,
        saved_at=START,
        roots=["a"],
        nodes={
            "a": saved_node(status=NodeStatus.DONE, runs=1),
            "n": saved_node(status=NodeStatus.READY, runs=1, level=1),
        },
        edges=[EdgeState(parent="a", child="n")],
        events=log(
            ("run_started", None),
            ("node_started", "a"),
            ("node_finished", "a"),
            ("node_started", "n"),
            ("pause_requested", None),
            ("paused", None),
        ),
    )
    executor = restored(state, TickClock())
    n = executor.roots[0].children[0]

    out = await resume(executor)

    assert out == [n]
    assert n.runs == 2
    assert executor.roots[0].runs == 1
    assert executor.status is RunStatus.COMPLETED
```

The whole file must now read exactly:

```python
"""`TreeExecutor.resume()` runs a FAILED or PAUSED run again from where it
stopped. The nodes to run are worked out from the graph and the event log
(`_ready_nodes`), never read from a queue: failed nodes, nodes whose last run
started and did not finish, roots that never ran, and nodes whose parents all
finished after the node last started. The event log goes on with one
`resumed` event and stays gapless however many times the run is resumed."""

import asyncio
import json
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Any

import pytest

import grafo
import grafo.errors
from grafo import (
    EdgeState,
    Event,
    HookRegistry,
    Node,
    NodeState,
    NodeStatus,
    RestoredError,
    RunState,
    RunStatus,
    RunStatusError,
    TaskRegistry,
    TreeExecutor,
)
from grafo.executor import _ready_nodes

START = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)


def log(*entries: tuple[str, str | None]) -> list[Event]:
    """Events from `(type, node)` pairs, with `seq` 1, 2, ... and `at` START.
    `node_finished` gets `{"runtime": 0.0}`; `pause_requested` gets
    `{"by": "host"}`."""
    events = []
    for seq, (kind, node) in enumerate(entries, start=1):
        data: dict[str, Any] | None = None
        if kind == "node_finished":
            data = {"runtime": 0.0}
        elif kind == "pause_requested":
            data = {"by": "host"}
        events.append(Event(seq=seq, at=START, type=kind, node=node, data=data))
    return events


async def noop() -> None:
    return None


def plain(uuid: str, status: NodeStatus = NodeStatus.PENDING) -> Node:
    """A node for the pure readiness tests; it is never run."""
    node = Node(noop, uuid=uuid, timeout=5)
    node.status = status
    return node


def link(parent: Node, child: Node) -> None:
    """Adds `child` to `parent.children`. `_ready_nodes` reads only that."""
    parent.children.append(child)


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


class SwitchClock:
    """A fake clock that returns START, raises RuntimeError("clock broke")
    or returns a naive datetime, as `mode` says. Counts its calls."""

    def __init__(self) -> None:
        self.calls = 0
        self.mode = "ok"

    def __call__(self) -> datetime:
        self.calls += 1
        if self.mode == "raise":
            raise RuntimeError("clock broke")
        if self.mode == "naive":
            return datetime(2026, 1, 2, 3, 4, 5)
        return START


class FailOnCallClock:
    """A fake clock that returns START, but raises RuntimeError on its n-th
    call (n from 1) only."""

    def __init__(self, fail_on: int) -> None:
        self.calls = 0
        self.fail_on = fail_on

    def __call__(self) -> datetime:
        self.calls += 1
        if self.calls == self.fail_on:
            raise RuntimeError("clock broke")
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


def roundtrip(state: RunState) -> RunState:
    """`state` after `to_dict()`, a JSON text round trip and `from_dict()`."""
    return RunState.from_dict(json.loads(json.dumps(state.to_dict(), allow_nan=False)))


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


def restored(state: RunState, clock: Callable[[], datetime]) -> TreeExecutor:
    """`state` saved as JSON text, the registries cleared and every task in
    `state.nodes` registered again under its name (a new process), then
    `TreeExecutor.restore()` with `clock`."""
    blob = json.dumps(state.to_dict(), allow_nan=False)
    names = {node.task: TaskRegistry.get(node.task) for node in state.nodes.values()}
    TaskRegistry.clear()
    for name, fn in names.items():
        TaskRegistry.register(name, fn)
    return TreeExecutor.restore(RunState.from_dict(json.loads(blob)), clock=clock)


async def run(executor: TreeExecutor) -> list:
    """`executor.run()`, failing the test after 3 seconds."""
    return await asyncio.wait_for(executor.run(), timeout=3.0)


async def resume(executor: TreeExecutor) -> list:
    """`executor.resume()`, failing the test after 3 seconds."""
    return await asyncio.wait_for(executor.resume(), timeout=3.0)


def types_after(executor: TreeExecutor, seq: int) -> list[str]:
    """The types of the events with a `seq` greater than `seq`, in order."""
    return [e.type for e in executor.events if e.seq > seq]


def assert_gapless(executor: TreeExecutor) -> None:
    seqs = [e.seq for e in executor.events]
    assert seqs == list(range(1, len(seqs) + 1))


# --- RunStatusError (unit) ------------------------------------------------------


def test_run_status_error_exported():
    assert grafo.RunStatusError is grafo.errors.RunStatusError
    assert "RunStatusError" in grafo.__all__
    assert grafo.__all__ == sorted(grafo.__all__)
    assert issubclass(RunStatusError, RuntimeError)

    error = RunStatusError("m", status=RunStatus.COMPLETED)

    assert str(error) == "m"
    assert error.status is RunStatus.COMPLETED
    with pytest.raises(TypeError):
        RunStatusError("m", RunStatus.COMPLETED)


# --- _ready_nodes (unit) --------------------------------------------------------


def test_ready_roots_and_never_ran_children():
    r, a, b, q = plain("r"), plain("a"), plain("b"), plain("q")
    link(r, a)
    link(a, b)

    ready = _ready_nodes([r, q], log(("node_started", "r"), ("node_finished", "r")))

    assert ready == [q, a]
    assert _ready_nodes([r, q], []) == [r, q]


def test_ready_failed_and_cut_off():
    r, f, c, g = plain("r"), plain("f"), plain("c"), plain("g")
    link(r, f)
    link(r, c)
    link(f, g)
    events = log(
        ("node_started", "r"),
        ("node_finished", "r"),
        ("node_started", "f"),
        ("node_failed", "f"),
        ("node_started", "c"),
    )

    assert _ready_nodes([r], events) == [f, c]

    lone = plain("lone", NodeStatus.FAILED)
    assert _ready_nodes([lone], log(("node_started", "x"))) == [lone]
    lone.status = NodeStatus.PENDING
    assert _ready_nodes([lone], log(("node_started", "lone"))) == [lone]


def test_ready_needs_every_parent():
    r, x, y, j = plain("r"), plain("x"), plain("y"), plain("j")
    link(r, x)
    link(r, y)
    link(x, j)
    link(y, j)
    entries = [
        ("node_started", "r"),
        ("node_finished", "r"),
        ("node_started", "x"),
        ("node_finished", "x"),
    ]

    assert _ready_nodes([r], log(*entries)) == [y]

    entries += [("node_started", "y"), ("node_finished", "y")]
    assert _ready_nodes([r], log(*entries)) == [j]


def test_ready_done_node_in_cycle():
    a, b = plain("a"), plain("b")
    link(a, b)
    link(b, a)
    entries = [
        ("node_started", "a"),
        ("node_finished", "a"),
        ("node_started", "b"),
        ("node_finished", "b"),
    ]

    assert _ready_nodes([a], log(*entries)) == [a]

    entries += [("node_started", "a"), ("node_finished", "a")]
    assert _ready_nodes([a], log(*entries)) == [b]

    done_root = plain("c")
    events = log(("node_started", "c"), ("node_finished", "c"))
    assert _ready_nodes([done_root], events) == []


def test_ready_self_loop():
    a = plain("a")
    link(a, a)
    events = log(("node_started", "a"), ("node_finished", "a"))

    assert _ready_nodes([a], events) == []

    a.status = NodeStatus.FAILED
    assert _ready_nodes([a], events) == [a]


def test_ready_ignores_unreachable_and_reads_nothing_else():
    loose = plain("loose", NodeStatus.FAILED)
    r = Node(noop, uuid="r", timeout=5, kwargs={"ref": loose})
    a = plain("a")
    link(r, a)
    link(r, a)
    events = log(
        ("node_started", "r"),
        ("node_finished", "r"),
        ("node_started", "ghost"),
        ("node_failed", "loose"),
    )
    children_before = list(r.children)
    statuses_before = [r.status, a.status, loose.status]
    events_before = list(events)

    ready = _ready_nodes([r], events)

    assert ready == [a]
    assert r.children == children_before
    assert [r.status, a.status, loose.status] == statuses_before
    assert events == events_before


# --- resume() on a live executor (integration) ---------------------------------


@pytest.mark.asyncio
async def test_resume_failed_run_after_fixing_coroutine():
    async def broken() -> str:
        await asyncio.sleep(0.01)  # so that `ok` has finished when this fails
        raise ValueError("boom")

    async def fixed() -> str:
        return "fixed"

    r = Node(registered_task("r"), uuid="r", timeout=5)
    ok = Node(registered_task("ok"), uuid="ok", timeout=5)
    bad = Node(broken, uuid="bad", timeout=5)
    after = Node(registered_task("after"), uuid="after", timeout=5)
    await r.connect(ok)
    await r.connect(bad)
    await bad.connect(after)
    executor = TreeExecutor(uuid="run-7", roots=[r], clock=TickClock())
    first = await run(executor)
    first_copy = list(first)
    assert executor.status is RunStatus.FAILED
    failed_seq = executor.events[-1].seq

    bad.coroutine = fixed
    out = await resume(executor)

    assert executor.status is RunStatus.COMPLETED
    assert [r.runs, ok.runs, bad.runs, after.runs] == [1, 1, 2, 1]
    assert len(out) == 2
    assert out[0] is bad
    assert out[1] is after
    assert len(executor.errors) == 1
    assert isinstance(executor.errors[0], ValueError)
    assert first == first_copy
    assert out is not first
    assert types_after(executor, failed_seq) == [
        "resumed",
        "node_started",
        "node_finished",
        "node_started",
        "node_finished",
        "completed",
    ]
    assert [e.node for e in executor.events if e.seq > failed_seq] == [
        None,
        "bad",
        "bad",
        "after",
        "after",
        None,
    ]
    assert_gapless(executor)


async def stopped_tree(
    late_count: int,
) -> tuple[TreeExecutor, Node, Node, Node, list[Node]]:
    """Runs `r -> bad`, `r -> slow`, `slow -> late0..` where `bad` fails while
    `slow` sleeps, so the stop drops every `late` node. Returns the executor,
    `r`, `bad`, `slow` and the `late` nodes. The run ended FAILED."""

    async def broken() -> str:
        await asyncio.sleep(0.01)  # so that `slow` has started when this fails
        raise ValueError("boom")

    async def sleepy() -> str:
        await asyncio.sleep(0.1)
        return "slow"

    r = Node(registered_task("r"), uuid="r", timeout=5)
    bad = Node(broken, uuid="bad", timeout=5)
    slow = Node(sleepy, uuid="slow", timeout=5)
    lates = [
        Node(registered_task(f"late{i}"), uuid=f"late{i}", timeout=5)
        for i in range(late_count)
    ]
    await r.connect(bad)
    await r.connect(slow)
    for late in lates:
        await slow.connect(late)
    executor = TreeExecutor(uuid="run-8", roots=[r], clock=TickClock())
    await run(executor)
    assert executor.status is RunStatus.FAILED
    assert slow.runs == 1
    assert all(late.runs == 0 for late in lates)
    assert all(late.status is NodeStatus.PENDING for late in lates)
    return executor, r, bad, slow, lates


@pytest.mark.asyncio
async def test_resume_runs_children_dropped_by_the_stop():
    executor, r, bad, slow, (late,) = await stopped_tree(1)

    bad.coroutine = registered_task("fixed")
    await resume(executor)

    assert executor.status is RunStatus.COMPLETED
    assert late.runs == 1
    assert late.status is NodeStatus.DONE
    assert slow.runs == 1
    assert bad.runs == 2
    assert r.runs == 1


@pytest.mark.asyncio
async def test_resume_wide_fan_out_runs_every_dropped_node():
    executor, _, bad, _, lates = await stopped_tree(20)

    bad.coroutine = registered_task("fixed")
    out = await resume(executor)

    assert executor.status is RunStatus.COMPLETED
    assert all(late.runs == 1 for late in lates)
    assert len(out) == 21
    assert {node.uuid for node in out} == {"bad"} | {late.uuid for late in lates}
    assert_gapless(executor)


@pytest.mark.asyncio
async def test_resuming_twice_keeps_one_gapless_log():
    calls = {"b": 0, "c": 0}

    def fails_once(name: str) -> Callable[..., Any]:
        async def coroutine() -> str:
            calls[name] += 1
            if calls[name] == 1:
                raise ValueError(f"{name} first call")
            return name

        TaskRegistry.register(name, coroutine)  # so that snapshot() can save it
        return coroutine

    r = Node(registered_task("r"), uuid="r", timeout=5)
    b = Node(fails_once("b"), uuid="b", timeout=5)
    c = Node(fails_once("c"), uuid="c", timeout=5)
    await r.connect(b)
    await b.connect(c)
    executor = TreeExecutor(uuid="run-11", roots=[r], clock=TickClock())

    await run(executor)
    assert executor.status is RunStatus.FAILED
    second = await resume(executor)
    assert executor.status is RunStatus.FAILED
    assert second == [b]
    third = await resume(executor)
    assert executor.status is RunStatus.COMPLETED
    assert third == [c]

    assert_gapless(executor)
    assert [e.type for e in executor.events] == [
        "run_started",
        "node_started",
        "node_finished",
        "node_started",
        "node_failed",
        "failed",
        "resumed",
        "node_started",
        "node_finished",
        "node_started",
        "node_failed",
        "failed",
        "resumed",
        "node_started",
        "node_finished",
        "completed",
    ]
    times = [e.at for e in executor.events]
    assert times == sorted(times)
    assert len(executor.errors) == 2
    assert executor.snapshot().summary()["status"] == "completed"


async def assert_rejected(
    executor: TreeExecutor, clock: FixedClock, status: RunStatus
) -> None:
    """`resume()` raises RunStatusError for `status` and changes nothing."""
    events_before = executor.events
    errors_before = list(executor.errors)
    calls_before = clock.calls

    with pytest.raises(RunStatusError) as info:
        await executor.resume()

    assert info.value.status is status
    assert str(info.value) == (
        f"Cannot resume run {executor.name!r}: its status is {status.value!r}; "
        f"only 'failed' and 'paused' runs can be resumed."
    )
    assert executor.status is status
    assert executor.events == events_before
    assert executor.errors == errors_before
    assert clock.calls == calls_before


async def reject_created(clock: FixedClock) -> None:
    a = Node(registered_task("a"), uuid="a", timeout=5)
    executor = TreeExecutor(uuid="run-created", roots=[a], clock=clock)
    await assert_rejected(executor, clock, RunStatus.CREATED)
    assert a.runs == 0


async def reject_completed(clock: FixedClock) -> None:
    a = Node(registered_task("a"), uuid="a", timeout=5)
    executor = TreeExecutor(uuid="run-completed", roots=[a], clock=clock)
    await run(executor)
    await assert_rejected(executor, clock, RunStatus.COMPLETED)
    assert a.runs == 1


async def reject_cancelled(clock: FixedClock) -> None:
    a = Node(registered_task("a"), uuid="a", timeout=5)
    executor = TreeExecutor(uuid="run-cancelled", roots=[a], clock=clock)
    await executor.stop_tree()
    await assert_rejected(executor, clock, RunStatus.CANCELLED)
    assert a.runs == 0


async def reject_running(clock: FixedClock) -> None:
    holder: dict[str, Any] = {}

    async def probe() -> None:
        await assert_rejected(holder["executor"], clock, RunStatus.RUNNING)
        holder["checked"] = True

    a = Node(probe, uuid="a", timeout=5)
    executor = TreeExecutor(uuid="run-running", roots=[a], clock=clock)
    holder["executor"] = executor
    await run(executor)
    assert executor.errors == []
    assert holder.get("checked") is True
    assert executor.status is RunStatus.COMPLETED


async def reject_pausing(clock: FixedClock) -> None:
    registered_task("t")
    state = RunState(
        run_id="run-pausing",
        status=RunStatus.PAUSING,
        saved_at=START,
        roots=["a"],
        nodes={"a": saved_node(status=NodeStatus.READY)},
        events=log(
            ("run_started", None),
            ("pause_requested", None),
        ),
    )
    executor = TreeExecutor.restore(roundtrip(state), clock=clock)
    await assert_rejected(executor, clock, RunStatus.PAUSING)
    assert executor.roots[0].runs == 0


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "case",
    [
        reject_created,
        reject_completed,
        reject_cancelled,
        reject_running,
        reject_pausing,
    ],
    ids=["created", "completed", "cancelled", "running", "pausing"],
)
async def test_resume_rejects_other_statuses(case):
    await asyncio.wait_for(case(FixedClock()), timeout=3.0)


@pytest.mark.asyncio
async def test_resume_while_resuming_is_rejected():
    async def broken() -> str:
        raise ValueError("boom")

    async def slow_fix() -> str:
        await asyncio.sleep(0.05)
        return "fixed"

    bad = Node(broken, uuid="bad", timeout=5)
    clock = FixedClock()
    executor = TreeExecutor(uuid="run-twice", roots=[bad], clock=clock)
    await run(executor)
    bad.coroutine = slow_fix

    first = asyncio.create_task(executor.resume())
    await asyncio.sleep(0.01)
    await assert_rejected(executor, clock, RunStatus.RUNNING)
    out = await asyncio.wait_for(first, timeout=3.0)

    assert out == [bad]
    assert executor.status is RunStatus.COMPLETED
    assert [e.type for e in executor.events].count("resumed") == 1
    assert bad.runs == 2


@pytest.mark.asyncio
async def test_resume_clock_failure_changes_nothing():
    async def broken() -> str:
        raise ValueError("boom")

    r = Node(registered_task("r"), uuid="r", timeout=5)
    bad = Node(broken, uuid="bad", timeout=5)
    await r.connect(bad)
    clock = SwitchClock()
    executor = TreeExecutor(uuid="run-13", roots=[r], clock=clock)
    await run(executor)
    assert executor.status is RunStatus.FAILED
    events_before = executor.events
    errors_before = list(executor.errors)

    for mode, error in (("raise", RuntimeError), ("naive", ValueError)):
        clock.mode = mode
        with pytest.raises(error):
            await resume(executor)

        assert executor.status is RunStatus.FAILED
        assert executor.events == events_before
        assert executor.errors == errors_before
        assert bad.status is NodeStatus.FAILED
        assert bad.runs == 1

    clock.mode = "ok"
    bad.coroutine = registered_task("fixed")
    await resume(executor)
    assert executor.status is RunStatus.COMPLETED
    assert bad.runs == 2


@pytest.mark.asyncio
async def test_resume_after_clock_failure_with_no_failed_node():
    r = Node(registered_task("r"), uuid="r", timeout=5)
    # Calls: run_started 1, node_started 2, node_finished 3, the run's end 4.
    executor = TreeExecutor(uuid="run-clock", roots=[r], clock=FailOnCallClock(4))
    await run(executor)
    assert executor.status is RunStatus.FAILED
    assert r.status is NodeStatus.DONE
    failed_seq = executor.events[-1].seq

    out = await resume(executor)

    assert out == []
    assert executor.status is RunStatus.COMPLETED
    assert types_after(executor, failed_seq) == ["resumed", "completed"]
    assert len(executor.errors) == 1
    assert r.runs == 1


@pytest.mark.asyncio
async def test_resume_after_failure_in_on_after_run():
    calls = {"after": 0}

    async def after_hook() -> None:
        calls["after"] += 1
        if calls["after"] == 1:
            raise ValueError("after failed")

    async def a_task() -> str:
        return "a-output"

    async def b_task(x: str, keep: str) -> str:
        return f"{x}+{keep}"

    a = Node(a_task, uuid="a", timeout=5, on_after_run=(after_hook, None))
    b = Node(b_task, uuid="b", timeout=5, kwargs={"keep": "k"})
    await a.connect(b, forward="x")
    executor = TreeExecutor(uuid="run-15", roots=[a], clock=TickClock())
    await run(executor)
    assert executor.status is RunStatus.FAILED
    assert b.kwargs["x"] == "a-output"
    assert b.runs == 0

    await resume(executor)

    assert executor.status is RunStatus.COMPLETED
    assert a.runs == 2
    assert b.runs == 1
    assert b.kwargs == {"keep": "k", "x": "a-output"}
    assert b.output == "a-output+k"


@pytest.mark.asyncio
async def test_stop_during_resume_cancels():
    async def broken() -> str:
        raise ValueError("boom")

    async def slow_fix() -> str:
        await asyncio.sleep(0.2)
        return "fixed"

    bad = Node(broken, uuid="bad", timeout=5)
    clock = FixedClock()
    executor = TreeExecutor(uuid="run-18", roots=[bad], clock=clock)
    await run(executor)
    failed_seq = executor.events[-1].seq
    bad.coroutine = slow_fix

    task = asyncio.create_task(executor.resume())
    await asyncio.sleep(0.05)
    await executor.stop_tree()
    await asyncio.wait_for(task, timeout=3.0)

    assert executor.status is RunStatus.CANCELLED
    types = types_after(executor, failed_seq)
    assert types[0] == "resumed"
    assert types[-1] == "cancelled"
    assert types.count("cancelled") == 1
    assert len(executor.errors) == 1
    await assert_rejected(executor, clock, RunStatus.CANCELLED)


# --- resume() on a restored executor (integration) ------------------------------


@pytest.mark.asyncio
async def test_resume_restored_paused_state():
    for name in ("a", "b", "c"):
        registered_task(name)
    state = RunState(
        run_id="run-9",
        status=RunStatus.PAUSED,
        saved_at=START,
        roots=["a"],
        nodes={
            "a": saved_node("a", status=NodeStatus.DONE, runs=1, output="a"),
            "b": saved_node("b", status=NodeStatus.READY, level=1),
            "c": saved_node("c", level=2),
        },
        edges=[EdgeState(parent="a", child="b"), EdgeState(parent="b", child="c")],
        events=log(
            ("run_started", None),
            ("node_started", "a"),
            ("node_finished", "a"),
            ("pause_requested", None),
            ("paused", None),
        ),
    )
    executor = restored(state, TickClock())
    a = executor.roots[0]
    b = a.children[0]
    c = b.children[0]

    out = await resume(executor)

    assert [a.runs, b.runs, c.runs] == [1, 1, 1]
    assert out == [b, c]
    assert executor.status is RunStatus.COMPLETED
    resumed = executor.events[5]
    assert resumed.seq == 6
    assert resumed.type == "resumed"
    summary = executor.snapshot().summary()
    assert summary["pauses"][0]["resumed_at"] == resumed.to_dict()["at"]
    assert summary["status"] == "completed"
    assert_gapless(executor)


@pytest.mark.asyncio
async def test_resume_cycle_reruns_done_node():
    async def a_task() -> str:
        return "new-a"

    async def b_task(x: str, me: Node, back: Node) -> str:
        # The first run of `b` is only in the hand-built log; this call is
        # its second run, which ends the cycle.
        await me.disconnect(back)
        return f"b saw {x}"

    TaskRegistry.register("a_task", a_task)
    TaskRegistry.register("b_task", b_task)
    state = RunState(
        run_id="run-10",
        status=RunStatus.PAUSED,
        saved_at=START,
        roots=["a"],
        nodes={
            "a": saved_node("a_task", status=NodeStatus.DONE, runs=1, output="old-a"),
            "b": saved_node(
                "b_task",
                status=NodeStatus.DONE,
                runs=1,
                level=1,
                kwargs={"x": "old-a", "me": {"$node": "b"}, "back": {"$node": "a"}},
                output="b saw old-a",
            ),
        },
        edges=[
            EdgeState(parent="a", child="b", forward="x"),
            EdgeState(parent="b", child="a"),
        ],
        events=log(
            ("run_started", None),
            ("node_started", "a"),
            ("node_finished", "a"),
            ("node_started", "b"),
            ("node_finished", "b"),
            ("pause_requested", None),
            ("paused", None),
        ),
    )
    executor = restored(state, TickClock())
    a = executor.roots[0]
    b = a.children[0]

    await resume(executor)

    assert executor.errors == []
    assert executor.status is RunStatus.COMPLETED
    assert a.runs == 2
    assert b.runs == 2
    assert b.kwargs["x"] == "new-a"
    assert b.output == "b saw new-a"
    assert b.children == []


@pytest.mark.asyncio
async def test_resume_keeps_value_from_parent_that_does_not_rerun():
    async def c_task(x: str, y: str) -> str:
        return f"{x}/{y}"

    registered_task("p1")
    registered_task("p2")
    TaskRegistry.register("c_task", c_task)
    state = RunState(
        run_id="run-two-parents",
        status=RunStatus.PAUSED,
        saved_at=START,
        roots=["p1", "p2"],
        nodes={
            "p1": saved_node("p1", status=NodeStatus.READY, runs=1),
            "p2": saved_node("p2", status=NodeStatus.DONE, runs=1, output="p2"),
            "c": saved_node("c_task", level=1, kwargs={"x": "stale", "y": "old-p2"}),
        },
        edges=[
            EdgeState(parent="p1", child="c", forward="x"),
            EdgeState(parent="p2", child="c", forward="y"),
        ],
        events=log(
            ("run_started", None),
            ("node_started", "p1"),
            ("node_started", "p2"),
            ("node_finished", "p2"),
            ("pause_requested", None),
            ("paused", None),
        ),
    )
    executor = restored(state, TickClock())
    p1, p2 = executor.roots
    c = p1.children[0]

    await resume(executor)

    assert executor.errors == []
    assert executor.status is RunStatus.COMPLETED
    assert [p1.runs, p2.runs, c.runs] == [2, 1, 1]
    assert c.kwargs == {"x": "p1", "y": "old-p2"}
    assert c.output == "p1/old-p2"


@pytest.mark.asyncio
async def test_resume_with_no_ready_node_completes():
    registered_task("t")
    state = RunState(
        run_id="run-14",
        status=RunStatus.PAUSED,
        saved_at=START,
        roots=["a"],
        nodes={
            "a": saved_node(status=NodeStatus.DONE, runs=1),
            "b": saved_node(status=NodeStatus.DONE, runs=1, level=1),
        },
        edges=[EdgeState(parent="a", child="b")],
        events=log(
            ("run_started", None),
            ("node_started", "a"),
            ("node_finished", "a"),
            ("node_started", "b"),
            ("node_finished", "b"),
            ("pause_requested", None),
            ("paused", None),
        ),
    )
    executor = restored(state, TickClock())

    out = await resume(executor)

    assert out == []
    assert executor.status is RunStatus.COMPLETED
    assert [e.type for e in executor.events][-2:] == ["resumed", "completed"]
    a = executor.roots[0]
    assert [a.runs, a.children[0].runs] == [1, 1]
    assert_gapless(executor)


@pytest.mark.asyncio
async def test_resume_restored_failed_run_new_process():
    async def broken() -> str:
        raise ValueError("boom")

    async def working() -> str:
        return "works"

    TaskRegistry.register("bad_task", broken)
    r = Node(registered_task("r_task"), uuid="r", timeout=5)
    bad = Node(broken, uuid="bad", timeout=5)
    await r.connect(bad)
    live = TreeExecutor(uuid="run-16", roots=[r], clock=FixedClock())
    await run(live)
    assert live.status is RunStatus.FAILED
    blob = json.dumps(live.snapshot().to_dict(), allow_nan=False)

    TaskRegistry.clear()
    registered_task("r_task")
    TaskRegistry.register("bad_task", working)
    executor = TreeExecutor.restore(
        RunState.from_dict(json.loads(blob)), clock=FixedClock()
    )
    out = await resume(executor)

    bad2 = executor.roots[0].children[0]
    assert executor.status is RunStatus.COMPLETED
    assert out == [bad2]
    assert bad2.runs == 2
    assert executor.roots[0].runs == 1
    assert len(executor.errors) == 1
    assert isinstance(executor.errors[0], RestoredError)
    assert str(executor.errors[0]) == "boom"


@pytest.mark.asyncio
async def test_resume_cut_off_node_runs_again():
    registered_task("t")
    state = RunState(
        run_id="run-17",
        status=RunStatus.PAUSED,
        saved_at=START,
        roots=["a"],
        nodes={
            "a": saved_node(status=NodeStatus.DONE, runs=1),
            "n": saved_node(status=NodeStatus.READY, runs=1, level=1),
        },
        edges=[EdgeState(parent="a", child="n")],
        events=log(
            ("run_started", None),
            ("node_started", "a"),
            ("node_finished", "a"),
            ("node_started", "n"),
            ("pause_requested", None),
            ("paused", None),
        ),
    )
    executor = restored(state, TickClock())
    n = executor.roots[0].children[0]

    out = await resume(executor)

    assert out == [n]
    assert n.runs == 2
    assert executor.roots[0].runs == 1
    assert executor.status is RunStatus.COMPLETED
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `timeout 120 uv run pytest -q tests/test_resume.py`
Expected: FAIL — the 7 unit tests pass; every integration test fails with `AttributeError: 'TreeExecutor' object has no attribute 'resume'` (20 failed, 7 passed).

- [ ] **Step 3: Write the implementation**

In `grafo/executor.py`:

(a) Change the `.errors` import (lines 18-23) to

```python
from .errors import (
    RestoredError,
    RunStatusError,
    UnregisteredTaskError,
    UnserializableNodeError,
    UnserializableValueError,
)
```

(b) Insert this function between `_ready_nodes` and `class TreeExecutor(Generic[N]):` (two blank lines before and after it):

```python
def _clear_forwarded(node: Node) -> None:
    """
    Removes from each child's kwargs the value `node` forwarded into it on an
    earlier run, so `node` can run again without ForwardingOverrideError.
    Other kwargs are kept.
    """
    for child in node.children:
        target = node._forward_map.get(child.uuid)
        if target is not None:
            child.kwargs.pop(target[0], None)
```

(c) In `TreeExecutor.__init__`, replace

```python
        self._terminal_logged = False  # ? REASON: one terminal event per executor
```

with

```python
        self._terminal_logged = False  # ? REASON: one terminal event per run end
        # ? REASON: len(errors) when the latest resume() started. Errors before
        # it are history, so only errors past this mark make a run FAILED.
        self._errors_at_resume = 0
```

(d) In `__mark_ended`, replace

```python
        if self._errors:
            self._status = RunStatus.FAILED
```

with

```python
        if len(self._errors) > self._errors_at_resume:
            self._status = RunStatus.FAILED
```

(e) Insert this method directly above `    async def yielding(` (after `run()`, one blank line before and after it):

```python
    async def resume(self) -> list[Node[N] | Chunk[N]]:
        """
        Runs a FAILED or PAUSED run again from where it stopped, on this
        executor or on one built by `restore()`, and returns a new list with
        the results produced during this call only (`[]` when no node is
        ready).

        The nodes to run are worked out from the graph and the event log:
        failed nodes, nodes whose last run started and did not finish, roots
        that never ran, and nodes whose parents all finished after the node
        last started (this also runs a finished node in a cycle again). Before
        a node that ran before is queued, the values it forwarded into its
        children are removed so it can forward again. Appends one `resumed`
        event, then runs like `run()`. The run ends FAILED only when an error
        is recorded during this call; earlier errors stay in `errors`.

        Raises:
            RunStatusError: the status is not FAILED or PAUSED. Nothing changes.
            TypeError: the clock did not return a `datetime.datetime`.
            ValueError: the clock returned a naive datetime.
            Any error the clock raises. On a clock error nothing changes.
        """
        status = self._status
        if status not in (RunStatus.FAILED, RunStatus.PAUSED):
            raise RunStatusError(
                f"Cannot resume run {self.name!r}: its status is {status.value!r}; "
                f"only 'failed' and 'paused' runs can be resumed.",
                status=status,
            )
        # ? REASON: read the clock before anything changes, so a failing clock
        # leaves the executor untouched.
        resumed_at = self._now()
        ready = _ready_nodes(self._roots, self._events)
        ran_before = {e.node for e in self._events if e.type == "node_started"}

        self._stop.clear()
        self._stop_sentinels = 0
        self._terminal_logged = False
        self._workers = []
        self._busy = 0
        self._enqueued_nodes = set()
        self._queue = asyncio.Queue()
        self._errors_at_resume = len(self._errors)
        self._output = []

        self._status = RunStatus.RUNNING
        self.__append(resumed_at, "resumed")
        for node in ready:
            if node.uuid in ran_before:
                _clear_forwarded(node)
        for node in ready:
            self.__enqueue(node)
        self._workers = [asyncio.create_task(self.__worker()) for _ in ready]
        logger.info(f"Resuming {self._uuid} with {len(ready)} ready node(s)...")

        await self._queue.join()
        await self.__shutdown()
        await asyncio.gather(*self._workers, return_exceptions=True)
        self.__mark_ended()
        return self._output
```

In `grafo/state.py`, in the `Event` docstring, replace

```python
    - type: `"run_started"`, `"node_started"`, `"node_finished"`,
      `"node_failed"`, `"completed"`, `"failed"` or `"cancelled"`.
```

with

```python
    - type: `"run_started"`, `"node_started"`, `"node_finished"`,
      `"node_failed"`, `"resumed"` (appended by `TreeExecutor.resume()`),
      `"completed"`, `"failed"` or `"cancelled"`.
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `timeout 120 uv run pytest -q tests/test_resume.py`
Expected: PASS (27 passed).

Run: `timeout 300 uv run pytest -q tests/ && uv run ruff check . && uv run ruff format --check .`
Expected: all tests pass (430 passed, no existing test edited); `All checks passed!`; `already formatted`.

Run the timing-based tests a few times to be sure they are stable:
`for i in 1 2 3 4 5; do timeout 120 uv run pytest -q tests/test_resume.py | tail -1; done`
Expected: `27 passed` five times.

- [ ] **Step 5: Commit**

```bash
git add grafo/executor.py grafo/state.py tests/test_resume.py
git commit -m "feat: add TreeExecutor.resume() running ready and failed nodes again"
```

---

## Self-review against the spec

**Spec coverage.**

| Spec item | Where |
|---|---|
| R1 public names (`RunStatusError` export, `resume()` signature) | Task 1 (export), Task 3 (method) |
| R2 error class, status gate, exact message, nothing changes on reject | Task 1; Task 3 `resume()` first lines; `test_resume_rejects_other_statuses`, `test_resume_while_resuming_is_rejected` |
| R3 step 1 clock read before any change | Task 3 `resumed_at = self._now()`; `test_resume_clock_failure_changes_nothing` |
| R3 steps 2-6 readiness, reset, `resumed` event, cleanup, queue, workers | Task 3 `resume()` body |
| R4 readiness rules A-D, graph, order, pure helper | Task 2 `_ready_nodes`; T2-T6 + `test_ready_self_loop` |
| R5 forwarded values of a node that runs again | Task 3 `_clear_forwarded`; `test_resume_after_failure_in_on_after_run`, `test_resume_cycle_reruns_done_node`, `test_resume_keeps_value_from_parent_that_does_not_rerun` |
| R6 return value (new list, this call only, `[]` when none ready) | Task 3 `self._output = []`; T7, T11, T14 |
| R7 end decided from errors since the latest resume | Task 3 `_errors_at_resume` + `__mark_ended`; T7, T11, T16, T18; existing suite unchanged |
| R8 `Event` docstring, `resume()` docstring with `Raises:` | Task 3 |
| C9 no dependency, Python >= 3.10, API only grows | Global Constraints; no `pyproject.toml` change |

**Spec test numbers → test names.**

| Spec | Test | Task |
|---|---|---|
| T1 | `test_run_status_error_exported` | 1 |
| T2 | `test_ready_roots_and_never_ran_children` | 2 |
| T3 | `test_ready_failed_and_cut_off` | 2 |
| T4 | `test_ready_needs_every_parent` | 2 |
| T5 | `test_ready_done_node_in_cycle` | 2 |
| T6 | `test_ready_ignores_unreachable_and_reads_nothing_else` | 2 |
| T7 | `test_resume_failed_run_after_fixing_coroutine` | 3 |
| T8 | `test_resume_runs_children_dropped_by_the_stop` | 3 |
| T9 | `test_resume_restored_paused_state` | 3 |
| T10 | `test_resume_cycle_reruns_done_node` | 3 |
| T11 | `test_resuming_twice_keeps_one_gapless_log` | 3 |
| T12 | `test_resume_rejects_other_statuses` (created, completed, cancelled, running, pausing) | 3 |
| T13 | `test_resume_clock_failure_changes_nothing` | 3 |
| T14 | `test_resume_with_no_ready_node_completes` | 3 |
| T15 | `test_resume_after_failure_in_on_after_run` | 3 |
| T16 | `test_resume_restored_failed_run_new_process` | 3 |
| T17 | `test_resume_cut_off_node_runs_again` | 3 |
| T18 | `test_stop_during_resume_cancels` | 3 |
| Review Focus | `test_ready_self_loop`, `test_resume_keeps_value_from_parent_that_does_not_rerun`, `test_resume_after_clock_failure_with_no_failed_node`, `test_resume_wide_fan_out_runs_every_dropped_node`, `test_resume_while_resuming_is_rejected` | 2, 3 |

**Choices this plan makes where the spec is open or inconsistent (for the reviewer).**

- **Self-loop.** In rule D, `_ready_nodes` does not count a node as its own parent. The spec's Review Focus says a finished self-loop node is not ready, but the literal rule D (`F(a) > S(a)` for a finished node) would make it ready on every resume. `run()` never re-queues a node from its own finish (the node is still in the enqueued set), so this plan follows the stated outcome, which is also how `run()` behaves. Documented in the `_ready_nodes` docstring and pinned by `test_ready_self_loop`.
- **T4 "Add `finish y`".** The test adds `node_started y` and `node_finished y`. A `node_finished` with no `node_started` would leave `y` ready by rule D (never ran, parent finished), so the expected result would be `[y, j]`, not the `j` the spec means.
- **T10 "on its second run".** `b`'s first run exists only in the hand-built log, so `b`'s task disconnects `b -> a` on every call; it is called once.
- **T13.** After the two clock failures, the test also sets the clock back to normal and resumes once more, which proves the rejected calls left a resumable executor.
- **`_clear_forwarded`** is a second private module-level helper (spec R5 behavior); the spec's file list names only `_ready_nodes`.
- **The `_terminal_logged` comment** in `__init__` changes from "per executor" to "per run end", because `resume()` resets the flag.

**Placeholder scan.** No "TBD", "TODO", "similar to", or step without code. Every code step shows the full code.

**Type consistency.** `_ready_nodes(roots: list[Node], events: list[Event]) -> list[Node]` (Task 2) is called as `_ready_nodes(self._roots, self._events)` in Task 3. `RunStatusError(message, *, status=...)` (Task 1) is raised the same way in Task 3 and checked through `.status` in the tests. `_errors_at_resume` is set in `__init__` and `resume()` and read in `__mark_ended`.

**Verification.** All three stages of this plan were applied in a scratch copy of this branch: after Task 1, 2 and 3, `uv run ruff check .` and `uv run ruff format --check .` are clean. After Task 3 the full suite passes (430 passed) on Python 3.13, `tests/test_resume.py` passes on Python 3.10, and it passed 15 runs in a row.
<!-- task-pipeline: validated -->
