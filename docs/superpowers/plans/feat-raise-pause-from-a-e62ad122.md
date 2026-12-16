# `raise Pause` from a node Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add `grafo.Pause`, an exception a node (its coroutine or one of its hooks) raises to pause the run: the node goes back to READY with no result, `pause_requested` carries `{"by": <node uuid>}`, the run ends PAUSED, and `resume()` runs that node again from its start.

**Architecture:** `class Pause(Exception)` lives in `grafo/errors.py` and is exported from `grafo`. The body of `TreeExecutor.pause()` moves into one private helper, `__request_pause(by: str)` (no-op unless RUNNING; PAUSING; `pause_requested` with `{"by": by}`; stop flag), which `pause()` calls with `"host"`. The worker `__worker` gets one `except Pause:` branch **before** `except Exception`: it sets the node READY, calls `__request_pause(node.uuid)`, sets the stop flag (also when the helper was a no-op), and logs at info level. Everything after the request is the shipped pause path; `components.py`, `resume()`, `summary()`, `snapshot()`, the readiness rule and the `finally` block do not change.

**Tech Stack:** Python >= 3.10, stdlib only; pytest + pytest-asyncio (strict mode: every async test needs `@pytest.mark.asyncio`); ruff (it also formats the Python code blocks of `.md` files in this repo, so code blocks that are not whole, formatted Python are marked `text`); uv.

**Spec:** `docs/superpowers/specs/feat-raise-pause-from-a-e62ad122.md` (copied in full below, under "The spec", before the tasks).

## Global Constraints

- The API only grows; code that never raises `Pause` behaves exactly as before; no runtime dependency (`pyproject.toml` keeps `dependencies = []`); Python >= 3.10 (C11). Do not use `enum.StrEnum`, `asyncio.TaskGroup` or `asyncio.timeout`.
- `class Pause(Exception)` in `grafo/errors.py`: a direct subclass of `Exception` (not of `RuntimeError` or any grafo error); control flow, not an error (C3, R1).
- `"Pause"` is the only name added to `grafo.__all__`, which stays sorted: `"NodeStatus"`, `"Pause"`, `"RestoredError"` (R1).
- The worker catches `Pause` before the generic `except Exception` (C7). Do not touch the `finally` block (spec handoff hint).
- `pause_requested` from a node: `node=None`, `data={"by": node.uuid}`; from `ex.pause()`: `data={"by": "host"}` (C6, R2 step 5).
- No new event type, no new status, no change to `resume()`, `summary()`, `snapshot()`, `restore()`, `RunState`, the readiness rule or the worker pool (spec Kind, Out of scope).
- No change to `grafo/components.py`: `Node._run` and `Node._run_yielding` already let `Pause` through; the tests pin it (spec Files).
- The only existing test that changes is `tests/test_pause.py` `EXPORTS` and its comment (spec Tests).
- Every `run()`, `resume()` and full `yielding()` iteration in a test is wrapped in `asyncio.wait_for(..., timeout=3.0)`; concurrent nodes are coordinated with `asyncio.Event` gates, not timed sleeps; test helpers are copied, never imported from another test module (spec Tests).
- Gates (run under `timeout`): `timeout 300 uv run pytest -q tests/`, `uv run ruff check .`, `uv run ruff format --check .`. No type checker is configured.

## Review Focus

- **A yielding node raises `Pause` while its `timeout` deadline is still well ahead (it awaits, then pauses).** A person expects a pause, not a timeout: the chunk already yielded stays, `errors == []`, the node is READY. Pinned by `test_yielding_pause_well_before_deadline_is_a_pause` (Task 1).
- **`Pause` raised from an `on_before_forward` hook after an earlier child already got its forwarded value.** A person expects the run to pause and `resume()` to rerun the node and forward to every child again without `ForwardingOverrideError`. Pinned by `test_pause_from_on_before_forward_reruns_without_override_error` (Task 1).
- **`Pause` raised from `on_after_run` of a node in the middle of a chain (its output was already forwarded).** A person expects the node not to be in the results, its child not to run, and `resume()` to rerun the node, forward again and run the child. Pinned by `test_pause_from_on_after_run_mid_chain_reruns_node` (Task 1).
- **A user-defined subclass of `Pause` (e.g. `class WaitForApproval(Pause)`) with a message.** A person expects it to pause exactly like `Pause`, with nothing in `errors`. Pinned by `test_pause_subclass_is_handled_as_pause` (Task 1).
- **A run paused by a node is saved with `snapshot()`, sent through `to_dict()` / `from_dict()`, restored and resumed.** A person expects the pausing node to be saved `ready` and to run again on the restored executor. Pinned by `test_restored_node_paused_run_reruns_pausing_node` (Task 1).

## Notes for the implementer

- Run everything from the repository root with `uv run` (it uses the project's locked dev dependencies).
- `TreeExecutor` uses name-mangled private methods (`self.__log`, `self.__stamp`, `self.__request_pause`). Inside the class, call them with the double underscore exactly as written in the snippets.
- `Node._run` awaits a plain coroutine through `asyncio.wait_for` when `timeout` is set; `wait_for` passes the inner exception through, so `Pause` reaches the worker as `Pause`. `Node._run_yielding` runs the generator in a producer task; on `Pause` the producer's `finally` puts the sentinel, the consumer ends the stream, and `await producer_task` re-raises the `Pause`. Do not change either.
- **Known gap, flagged for the card author (not in this card's scope):** a yielding node's `_aggregated_output` is never reset when the node runs again, so after a `Pause` and `resume()` the value it forwards to its children holds the chunks of both runs (for `g` yielding `1, 2` twice, the child gets `[1, 2, 1, 2]`). The same already happens when a FAILED yielding node is resumed. The spec puts resetting it out of scope, so no test asserts the forwarded payload of a rerun yielding node.

## The spec

# Spec: `raise Pause` from a node

- **Card:** e62ad122 — "feat: raise Pause from a node"
- **Parent card:** bc6e8d0c (pause cards of milestone e0ae835d)
- **Milestone:** e0ae835d — "Durable runs: pause, resume and serializable runs"
- **Builds on (done on this branch):** 154e564e — `TreeExecutor.pause()`
  (commits 3bc8189, 07d2ed1; spec `docs/superpowers/specs/feat-ex-pause-154e564e.md`);
  75f62d6f — derived readiness and `resume()`; 6435e02b — `RunState.summary()`
  already reads `pause_requested` / `paused` and their `by`; 79233229 —
  `NodeStatus` and `runs`.
- **Date:** 2026-12-16
- **Kind:** new feature, additive. One new public exception class
  (`grafo.Pause`), one new `except` branch in the executor's worker. No new
  event type, no new status, no change to `resume()`, `summary()`,
  `snapshot()` or the readiness rule.

## Sources and inherited constraints

There is no parent spec file in the repository. The parent design is the
owner's design page "Grafo durable runs" (Draft 12, 2026-12-16,
`https://claude.ai/artifact/JSsHDZZ8FP4Jr6CfanEY86`). Design page line numbers
refer to a saved HTML copy of Draft 12 with 544 lines (`wc -l`), the same
copy `feat-ex-pause-154e564e.md` cites. Sibling spec line numbers refer to
the files in `docs/superpowers/specs/` on this branch. Code line numbers refer
to this branch at commit 07d2ed1.

| # | Constraint | Source |
|---|---|---|
| C1 | There are two ways to pause: anyone that holds the executor calls `ex.pause()`, or a node does `raise Pause()`. Both give the same result: the tree queues nothing new and stops once the running nodes finish. | **D10** (line 216); card B caption (line 382); lifecycle label "pause() · raise Pause" (line 316); PAUSING state box (line 325); host flow (line 427) |
| C2 | A node that raises `Pause` is not done. It has no output, so it runs again on resume. A node that should finish first and then pause uses a hook that calls `ex.pause()`. | **D13** (line 219); **Q1** answered (line 252) |
| C3 | `class Pause(Exception)` lives in `grafo/errors.py`; it is control flow, not an error. It is exported from `grafo` next to the other new names. | Card B code (line 384: `class Pause(Exception): ...  # control flow, not an error`); card B note (line 395); card A "After" import line (line 364); files table (line 448) |
| C4 | `Pause` must not be wrapped by the timeout path in `Node._run`. A `Pause` raised from a yielding node ends its stream, and the chunks already sent stay sent. | Card B note (line 395) |
| C5 | The node that raised `Pause` is saved as `ready`, with no output, while PAUSING and at PAUSED; after `resume()` the ready nodes are queued again. Running nodes finish, forward and run their hooks; their children are not queued; queued nodes are dropped and recovered by readiness. | Card B table (lines 386-390); **D20** (line 236) |
| C6 | `pause_requested` carries `by`: `"host"` or a node uuid. | **D15** (line 244) |
| C7 | The worker catches `Pause` before the generic `except Exception`. | Hero build note (line 337) |
| C8 | Pause reuses the existing stop path; the worker pool code stays the same. | Not-drawn list (line 266); **D17** (line 222); `feat-ex-pause-154e564e.md` C6 (line 29) |
| C9 | Everything `ex.pause()` does after the request is unchanged: status RUNNING → PAUSING → PAUSED, `paused` appended at the end, errors win (FAILED), `stop_tree()` wins (CANCELLED), a pause adds nothing to `errors`. | `feat-ex-pause-154e564e.md` R3-R8 (lines 109-215) |
| C10 | `resume()` treats a node whose last `node_started` has no later `node_finished` as ready (rule B). | `feat-derived-readiness-75f62d6f.md`; `grafo/executor.py:307-360` (`_ready_nodes`, rule B) |
| C11 | The API only grows; code that never raises `Pause` behaves exactly as before; no runtime dependency; Python >= 3.10. | **D3** (line 209); `feat-ex-pause-154e564e.md` C12 (line 35) |

**Superseded design text.** The hero build note (line 337) says the worker,
on `Pause`, "sets the flag and does not set `_stop`". The later decisions
D17 and D20 (lines 222, 236) and the shipped `pause()`
(`feat-ex-pause-154e564e.md` C6, R3 step 3) made the stop flag *the* pause
flag. This spec follows the shipped behavior: `raise Pause` sets the stop
flag exactly as `ex.pause()` does.

**Open points the card leaves, and how this spec settles them.** Each is
**flagged for the card author**.

- **Which code counts as "the node".** Everything the worker runs for one
  node: the `on_before_run` hook, the coroutine (plain or async generator),
  output forwarding with its `on_before_forward` hooks, and the
  `on_after_run` hook. A `Pause` from any of them is handled by the same
  rule (R2). The card's tests raise it from the coroutine; this spec adds one
  test for a hook (T7) because the rule is the same code path.
- **`node` field of the event.** `pause_requested` stays a run event:
  `node is None`, as for `ex.pause()`; the node uuid is in `data["by"]` only
  (C6; the `Event` docstring says `node` is None for run events,
  `grafo/state.py:120`).
- **`Pause` while the status is not RUNNING.** If the run is already
  PAUSING (the host paused, or another node raised `Pause` first), the node
  still goes back to READY, but no second `pause_requested` is appended. If
  the run is CANCELLED (`stop_tree()` was called), the node goes back to
  READY, nothing is appended and the run ends CANCELLED. This is the
  `ex.pause()` no-op rule (`feat-ex-pause-154e564e.md` R2) applied to the
  request part only.
- **`Pause` raised from `on_after_run`** (after the coroutine finished and
  output was forwarded). D13 says such a node should call `ex.pause()`
  instead; if it raises `Pause` anyway, the node still is not done: it goes
  back to READY, is not in the results, and runs again on resume (the
  values it already forwarded are removed by `resume()` before it reruns,
  `_clear_forwarded`, `grafo/executor.py:363`). The attribute `node.output`
  is not reset in this case; nothing reads it for readiness.
- **The `Pause` instance and its arguments.** `Pause()` takes the same
  arguments as `Exception`; its message and arguments are not stored or
  logged anywhere. There is no `Pause(output=...)` (Q1, line 252, rejected
  that option).

## Goal

A node coroutine (or one of its hooks) that decides the run must stop for
now does `raise grafo.Pause()`. The executor treats this as a pause request
from that node, not as a failure: the node goes back to READY with no
result, its children are not queued, the other running nodes finish, and
`run()`, `yielding()` or `resume()` returns with `ex.status is
RunStatus.PAUSED`. A later `await ex.resume()` runs the pausing node again
from its start, then the rest of the tree.

## Required behavior

### R1: public surface

- `grafo.errors.Pause` is a new class, a direct subclass of `Exception`
  (not of `RuntimeError` or any grafo error), with a docstring that says it
  is control flow, not an error: raising it inside a node pauses the run,
  the node is not done and runs again on `resume()`.
- `from grafo import Pause` works. `"Pause"` is added to `grafo.__all__`,
  which stays sorted (`"NodeStatus"`, `"Pause"`, `"RestoredError"`). No other
  name is added.
- `Pause()` and `Pause("any message")` construct without error.

### R2: what the worker does when a node raises `Pause`

When `Pause` (or a subclass of it) propagates out of the worker's call to
`node.run()` or `node.run_yielding()`, the worker, before it takes its next
node:

1. Sets `node.status` to `NodeStatus.READY`. `node.runs` keeps the
   increment of this run (the node did start).
2. Records nothing as an error: `ex.errors` and the error-node list are
   unchanged; no `node_failed` and no `node_finished` event is appended.
3. Adds no result for the node: a plain node is not appended to the run's
   results; a yielding node adds no item beyond the chunks it already
   yielded (R4).
4. Queues none of the node's children.
5. Requests the pause, with the same effects as `ex.pause()` but
   `by` = the node's uuid:
   - if `ex.status` is `RunStatus.RUNNING`: status becomes
     `RunStatus.PAUSING`, one event `type="pause_requested"`, `node=None`,
     `data={"by": node.uuid}` is appended (clock read through the same
     recovering read as every event, `grafo/executor.py:492-510`), and the
     stop flag is set;
   - otherwise (already PAUSING, or CANCELLED): no event, no status change;
     the stop flag is set (it already is in both cases).
6. Does the worker's normal bookkeeping (busy count, `task_done`, removal
   from the enqueued set, dynamic worker adjustment), as for any node.

The `Pause` exception does not leave the worker: `run()`, `yielding()` and
`resume()` never raise it, and it is not logged at error level.

Everything after the request is the shipped pause behavior (C9): other
running nodes finish normally; queued nodes are dropped and stay READY; the
run ends PAUSED with one `paused` event when no error was recorded since
the latest `resume()`, FAILED otherwise, CANCELLED if `stop_tree()` was
called.

### R3: plain node — not a timeout

For a node with a plain coroutine and a `timeout` set, a `Pause` raised
before the deadline reaches the worker as `Pause`, not as
`asyncio.TimeoutError`/`TimeoutError`: R2 applies, `ex.errors == []`. A node
with `timeout=None` behaves the same. (Today `asyncio.wait_for` passes the
inner exception through, `grafo/components.py:366-371`; the requirement is
that this stays true and is pinned by a test.)

### R4: yielding node

For a node whose coroutine is an async generator:

- Every chunk the generator yielded before it raised `Pause` is delivered
  as it is today: it is in the list `run()` / `resume()` returns, or is
  yielded by `ex.yielding()`, in order, and is not removed afterwards.
- After the `Pause`, the stream ends: no further chunk from that node.
- The node's output is not forwarded to its children, its `on_after_run`
  hook does not run, and R2 applies.
- With a `timeout` set, a `Pause` raised before the deadline is a pause,
  not a timeout (same as R3).
- On `resume()` the generator runs again from its start; the chunks it
  yields then are in that call's results.

### R5: resume reruns the pausing node

`await ex.resume()` on the PAUSED executor (unchanged method) queues the
pausing node (rule B: its last `node_started` has no later `node_finished`,
C10), runs it from its start (`runs` becomes 2), and then the rest of the
tree as usual. If the node completes this time, its children run, and the
run ends COMPLETED. If it raises `Pause` again, the run pauses again (a
second `pause_requested` with the same `by` and a second `paused`).

### R6: `summary()` shows the node as the pauser

No change to `summary()`. With the events of R2, while PAUSED,
`ex.snapshot().summary()` gives `status == "paused"`,
`pauses == [{"paused_at": <at of paused>, "resumed_at": None, "by": <node
uuid>}]`, and the pausing node counts as `ready` (its last node event is
`node_started` and the run is paused, `grafo/state.py:515-526`).

### R7: no change when nothing raises `Pause`

A run where no node raises `Pause` appends exactly the same events, ends in
the same status and returns the same results as before this card. A node
that raises any other exception (including `asyncio.TimeoutError` from its
deadline) still fails as today.

### R8: documentation

- `Pause` class docstring (R1).
- `TreeExecutor.pause()` docstring: add one sentence that a node can also
  pause the run by raising `grafo.Pause`, which requests the pause with
  `data={"by": <node uuid>}` and leaves that node READY to run again.
- `Event` docstring (`grafo/state.py:115-123`): `pause_requested` is
  appended by `TreeExecutor.pause()` or when a node raises `Pause`; its
  `data` is `{"by": "host"}` or `{"by": <node uuid>}`.
- `NodeStatus` docstring (`grafo/state.py:36-45`): READY also covers a node
  whose last run raised `Pause`.
- `docs/api-reference/executor.md`, `### pause` section (lines 297-325): a
  short paragraph or bullet on `raise Pause` from a node (R2 in two lines:
  node READY and rerun on resume, `by` is the node uuid, chunks already
  yielded stay). If the reference has an errors / exports list that names
  `RunStatusError`, add `Pause` there too.

## Error paths (summary)

| Condition | Result |
|---|---|
| node raises `Pause` while RUNNING | status PAUSING; `pause_requested` `{"by": uuid}`, `node=None`; node READY, `runs` kept; no result for it; children not queued; run ends PAUSED |
| node raises `Pause` while PAUSING (host or another node paused first) | node READY; no second `pause_requested`; run ends PAUSED; `by` in `summary()` stays the first requester |
| node raises `Pause` after `stop_tree()` (CANCELLED) | node READY; no event; run ends CANCELLED |
| node raises `Pause` while another running node raises `ValueError` | run ends FAILED (`failed` appended, no `paused`); `pause_requested` stays; pausing node READY, failing node FAILED; `resume()` reruns both |
| plain node with `timeout` raises `Pause` before the deadline | pause, not a timeout; `errors == []` |
| yielding node yields k chunks then raises `Pause` | the k chunks stay in the results; stream ends; node READY; no forward, no `on_after_run` |
| `Pause` from `on_before_run` | coroutine does not run; same as R2 |
| `Pause` from `on_after_run` | node READY, reruns on resume (open point above); a plain node is not in the results; a yielding node's chunks were already sent and stay |
| clock fails while appending `pause_requested` | error recorded, run ends FAILED (existing recovering read); `Pause` itself never escapes the worker |

## Tests

One new file, `tests/test_pause_from_node.py`, with a module docstring that
states the behavior in a few sentences. Same style as `tests/test_pause.py`:
copy (do not import from another test module) `START` and `TickClock`
(`tests/test_pause.py:27, 53-62`) if needed, and the `clean_registries`
autouse fixture only if a test registers tasks. Wrap every `run()`,
`resume()` and full `yielding()` iteration in `asyncio.wait_for(...,
timeout=3.0)` so a hang fails the test. Coordinate concurrent nodes with
`asyncio.Event` gates, not sleeps. Node coroutines are `async def` and
raise `Pause` from a closure-held flag (e.g. `state = {"pause": True}`) so
that the same node completes on resume.

One existing test changes: `tests/test_pause.py` `EXPORTS` (line 30) and
its comment ("pause() adds none") pin `grafo.__all__` exactly; add
`"Pause"` between `"NodeStatus"` and `"RestoredError"` and change the
comment to say the list includes `Pause` from card e62ad122. No other
existing test may change.

**Tiers.**

- **unit** (plain `def`, no event loop): R1 — the class, its base, the
  export and the sorted `__all__`. Nothing else is observable without a
  live worker.
- **integration (in-process)** (`@pytest.mark.asyncio`): R2-R7. The
  behavior exists only inside the worker of a live run; grafo has no I/O or
  process boundary, so no higher tier applies.

| # | Tier | Test | Proves |
|---|---|---|---|
| T1 | unit | `test_pause_is_exported_exception` | R1: `issubclass(grafo.Pause, Exception)`; `grafo.Pause.__bases__ == (Exception,)`; `grafo.Pause is grafo.errors.Pause`; `"Pause" in grafo.__all__`; `grafo.__all__ == sorted(grafo.__all__)`; `Pause()` and `Pause("x")` construct. |
| T2 | integration | `test_plain_node_raise_pause_pauses_run` | Card test 1, R2: chain `a → b`; `a` raises `Pause()` on its first run. After `run()`: `ex.status is PAUSED`; `ex.errors == []`; `a.status is NodeStatus.READY`, `a.runs == 1`; `b.runs == 0`, `b.status is NodeStatus.PENDING`; the returned list is `[]` (no item for `a`); event types are exactly `run_started, node_started, pause_requested, paused`; the `pause_requested` event has `node is None` and `data == {"by": a.uuid}`; no `node_failed`, no `node_finished`; `seq` is `1..n`. |
| T3 | integration | `test_pause_with_timeout_is_not_a_timeout` | R3: same as T2 with `a` built with `timeout=0.5` (and a second parametrized case with the node raising after `await asyncio.sleep(0)`). Status PAUSED, `ex.errors == []`, no `node_failed`; no `TimeoutError` anywhere. |
| T4 | integration | `test_yielding_node_raise_pause_keeps_sent_chunks` | Card test 2, R4: chain `g → c`; `g` is an async generator with `timeout=0.5` that yields `1` and `2` and then raises `Pause()` on its first run. After `run()`: PAUSED; `ex.errors == []`; the returned list holds exactly two `Chunk` items with outputs `[1, 2]`, in that order, both from `g.uuid`; `g.status is READY`; `c.runs == 0` and `"g" not in c.kwargs` (or whatever forward name is used: nothing forwarded); `g`'s `on_after_run` hook (a recording hook) did not run; events `run_started, node_started, pause_requested (by g.uuid), paused`. |
| T5 | integration | `test_yielding_node_raise_pause_during_yielding` | R4 with `ex.yielding()`: T4's tree driven by `async for item in ex.yielding()`; the items are the two chunks `1`, `2` in order; the generator ends; status PAUSED. |
| T6 | integration | `test_resume_reruns_pausing_node` | Card test 3, R5, R6: chain `a → b`, `a` forwards its output to `b`; `a` raises `Pause` while `state["pause"]` is true. `run()` → PAUSED; `summary()["pauses"] == [{"paused_at": ..., "resumed_at": None, "by": a.uuid}]` and the node counts show `a` ready. Flip the flag; `out = await ex.resume()` → COMPLETED; `a.runs == 2`, `b.runs == 1`; `b` received `a`'s output; `out` holds `a` and `b`; `ex.errors == []`; two `node_started` for `a`, one `node_finished` for `a`; after resume `summary()["pauses"][0]["resumed_at"]` is set and `by == a.uuid`. Second part (same test or `test_resume_reruns_yielding_pausing_node`): the yielding node of T4 resumed with the flag off yields its chunks again from the start and completes; `c` runs. |
| T7 | integration | `test_pause_from_on_before_run_hook` | Open point 1: node `a` whose `on_before_run` hook raises `Pause`; the coroutine never runs (a counter stays 0); `a` READY, run PAUSED, `by == a.uuid`; after `resume()` with the hook no longer raising, the coroutine runs once and the run is COMPLETED. |
| T8 | integration | `test_pause_from_node_while_siblings_run` | R2 step 5, C9: root `r` with children `p` and `s`, `s → s2`. `s` waits on a gate; `p` raises `Pause` (after `s` has started — use `s`'s `started` event). Then open the gate. After `run()`: PAUSED; `s` DONE, `s.runs == 1`, in the results; `s2.runs == 0` (not queued while PAUSING); `p` READY; one `pause_requested` (`by == p.uuid`) between `s`'s `node_started` and its `node_finished`. |
| T9 | integration | `test_second_pause_from_node_adds_no_request` | Open point 3, R2 step 5: two roots `p1`, `p2` that both wait on a gate after starting, then both raise `Pause`. After `run()`: exactly one `pause_requested` and one `paused`; both nodes READY with `runs == 1`; `by` is the uuid of the node whose `Pause` was handled first (assert it is one of the two). Variant in the same test or separate: host calls `ex.pause()` first, then a node raises `Pause` → one `pause_requested` with `by == "host"`, node READY. |
| T10 | integration | `test_pause_from_node_with_sibling_error_fails` | Error-path row 4: roots `p` and `f` both wait on a gate; `p` raises `Pause`, `f` raises `ValueError`. After `run()`: FAILED; last event `failed`; no `paused`; `pause_requested` present; `ex.errors` holds only the `ValueError`; `p.status is READY`, `f.status is FAILED`. Fix both and `resume()` → COMPLETED, each of `p`, `f` has `runs == 2`. |
| T11 | integration | `test_pause_from_node_after_stop_tree_cancels` | Error-path row 3: node `p` waits on a gate, host calls `await ex.stop_tree()`, opens the gate, `p` raises `Pause`. After `run()`: CANCELLED; last event `cancelled`; no `pause_requested`, no `paused`; `p.status is READY`; `ex.errors == []`. |

The whole existing suite must still pass, with only the `EXPORTS` edit in
`tests/test_pause.py` (C11, R7). The exact event-type lists in
`tests/test_event_log.py`, `tests/test_resume.py` and `tests/test_pause.py`
prove that runs that never raise `Pause` are unchanged.

Verification gates (run under `timeout`, e.g. `timeout 300 uv run pytest -q tests/`):
`uv run pytest -q tests/`, `uv run ruff check .`, `uv run ruff format --check .`.
No type checker is configured.

## Files

- Modify: `grafo/errors.py` — add `class Pause(Exception)` with its
  docstring (R1).
- Modify: `grafo/__init__.py` — import `Pause` from `.errors`; add it to
  `__all__`, sorted (R1).
- Modify: `grafo/executor.py` — in `__worker` (`grafo/executor.py:700-777`),
  an `except Pause` branch placed **before** `except Exception` (C7) that
  does R2 steps 1-5; the pause request shared with `pause()` (one private
  helper taking `by`, so both write the same event and status change);
  `pause()` docstring (R8).
- Modify: `grafo/state.py` — `Event` and `NodeStatus` docstrings only (R8).
- Modify: `docs/api-reference/executor.md` — `pause` section (R8).
- Modify: `tests/test_pause.py` — `EXPORTS` list and its comment only.
- Create: `tests/test_pause_from_node.py` — T1-T11.
- No change expected in `grafo/components.py`: `Node._run` and
  `Node._run_yielding` already let a `Pause` from the coroutine propagate
  unchanged (`grafo/components.py:366-392`, `394-474`); T3 and T4 pin it. If
  a test shows otherwise, the fix belongs in components.py and must keep
  the deadline behavior for real timeouts.

## Out of scope

- `ex.pause()` itself, PAUSING/PAUSED handling at the run's end,
  `stop_tree()` while PAUSING: card 154e564e (done).
- `on_checkpoint` (a save when the run is PAUSED): card f2807659.
- The user-guide page `docs/user-guide/pause-and-resume.md` and the rest of
  the API reference for `resume()` / the event log: card c37b1491.
- `validate()`: card 2b0cecf5.
- `Pause(output=...)` or any way to mark the pausing node done (rejected,
  Q1 line 252).
- Resetting `node.output` / `node._aggregated_output` / the node's parent
  gate event when it raises `Pause` (not observable through results,
  readiness or the event log; flagged above).
- Catching `Pause` that user code swallows with its own `except Exception`
  inside the coroutine: user code that catches it gets no pause; not
  documented as supported.
- Changing `resume()`, `snapshot()`, `restore()`, `summary()`, `RunState`,
  the readiness rule or the worker pool.

## Handoff to planner

Two tasks, in order.

1. **`Pause` and the worker branch:** R1-R7 in `grafo/errors.py`,
   `grafo/__init__.py`, `grafo/executor.py` (worker branch + shared request
   helper used by `pause()`), the `EXPORTS` edit in `tests/test_pause.py`,
   code docstrings (R8 for `Pause`, `pause()`, `Event`, `NodeStatus`).
   Tests T1-T11 in `tests/test_pause_from_node.py`.
2. **API reference:** `docs/api-reference/executor.md` `pause` section
   (R8). No test; the gates (`ruff format --check` also formats markdown
   code fences in this repo, commit 4b6e945) must pass.

Implementation hint (not a requirement): extract the body of `pause()`
into a private `__request_pause(by: str) -> None` (no-op unless RUNNING;
PAUSING; `self.__log("pause_requested", data={"by": by})`; `self._stop.set()`);
`pause()` calls it with `"host"`, the worker's `except Pause` branch sets
`node.status = NodeStatus.READY`, calls it with `node.uuid`, then calls
`self._stop.set()` so the stop flag is set also when the helper was a
no-op (harmless: in PAUSING and CANCELLED it is already set), and logs at
info level. Do not touch the `finally` block.

Review Focus candidates (inputs the tests above do not fully pin):

- A yielding node that raises `Pause` close to its `timeout` deadline: the
  consumer's deadline check (`grafo/components.py:425-432`) can fire before
  the sentinel is read, turning it into a timeout. Expected: a `Pause`
  raised before the deadline is a pause; if the deadline is passed before
  the stream is drained, today's timeout rule holds.
- `Pause` raised from `on_before_forward` (during forwarding): partially
  forwarded kwargs in some children; `resume()` must clear them via
  `_clear_forwarded` and the node reruns without `ForwardingOverrideError`.
- `Pause` raised from `on_after_run` of a node in the middle of a chain:
  node not in results, children not queued, rerun on resume forwards again
  without `ForwardingOverrideError`.
- A `Pause` subclass defined by the user: handled as `Pause`.
- `ex.snapshot()` / `restore()` of a run paused by a node, then `resume()`
  on the restored executor: the pausing node is saved as `ready` and runs
  again (rule B).

---

## File structure

| File | Change | Task |
|---|---|---|
| `grafo/errors.py` | Add `class Pause(Exception)` with its docstring, just before `class RunStatusError` | 1 |
| `grafo/__init__.py` | Import `Pause` from `.errors`; add `"Pause"` to `__all__` between `"NodeStatus"` and `"RestoredError"` | 1 |
| `grafo/executor.py` | Import `Pause`; `__request_pause(by)` helper; `pause()` calls it; `except Pause:` branch in `__worker` before `except Exception`; `pause()` docstring sentence | 1 |
| `grafo/state.py` | `NodeStatus` and `Event` docstrings only | 1 |
| `tests/test_pause.py` | `EXPORTS` list and its comment only | 1 |
| `tests/test_pause_from_node.py` | New: T1-T11 plus the Review Focus tests | 1 |
| `docs/api-reference/executor.md` | `### pause` section: a "Pausing from inside a node" part | 2 |

---

### Task 1: `Pause` and the worker branch

**Files:**
- Create: `tests/test_pause_from_node.py`
- Modify: `grafo/errors.py` (insert before `class RunStatusError(RuntimeError):`, line 109)
- Modify: `grafo/__init__.py:3-10` (the `from .errors import (...)` block) and `:34-35` (`__all__`)
- Modify: `grafo/executor.py:18-24` (imports), `:754` (worker `except Exception`), `:837-860` (`pause()`)
- Modify: `grafo/state.py:36-45` (`NodeStatus` docstring), `:115-123` (`Event` docstring)
- Modify: `tests/test_pause.py:29-53` (`EXPORTS` comment and list)

**Interfaces:**
- Consumes: the shipped `TreeExecutor.pause()`, `__log`, `__stamp`, `_stop`, `__mark_ended`, `resume()` (rule B of `_ready_nodes`), `RunState.summary()`, `TreeExecutor.snapshot()` / `restore()`, `TaskRegistry.register(name, fn)` / `TaskRegistry.get(name)`.
- Produces: `grafo.Pause` (also `grafo.errors.Pause`), `class Pause(Exception)`; private `TreeExecutor.__request_pause(self, by: str) -> None`. Task 2 documents `Pause` by name.

- [ ] **Step 1: Write the failing tests**

Create `tests/test_pause_from_node.py` with exactly this content:

```python
"""A node pauses the run with `raise grafo.Pause()`, from its coroutine or one
of its hooks. The executor treats it as a pause request from that node, not as
a failure: `pause_requested` has `{"by": <node uuid>}`, the node goes back to
READY with no result, its children are not queued, the other running nodes
finish, and the run ends PAUSED. Chunks a yielding node sent before the
`Pause` stay sent. `resume()` runs the pausing node again from its start."""

import asyncio
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Any

import pytest

import grafo
from grafo import (
    Chunk,
    HookRegistry,
    Node,
    NodeStatus,
    Pause,
    RunState,
    RunStatus,
    TaskRegistry,
    TreeExecutor,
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


def pauses_once(name: str, state: dict[str, bool]) -> Callable[..., Any]:
    """A new coroutine function that raises `Pause()` while `state["pause"]`
    is true, and returns `name` otherwise."""

    async def coroutine() -> str:
        if state["pause"]:
            raise Pause()
        return name

    return coroutine


async def run(executor: TreeExecutor) -> list:
    """`executor.run()`, failing the test after 3 seconds."""
    return await asyncio.wait_for(executor.run(), timeout=3.0)


async def resume(executor: TreeExecutor) -> list:
    """`executor.resume()`, failing the test after 3 seconds."""
    return await asyncio.wait_for(executor.resume(), timeout=3.0)


async def until(predicate: Callable[[], bool]) -> None:
    """Yields to the event loop until `predicate()` is true; fails the test
    after 3 seconds."""

    async def poll() -> None:
        while not predicate():
            await asyncio.sleep(0)

    await asyncio.wait_for(poll(), timeout=3.0)


def types(executor: TreeExecutor) -> list[str]:
    """The types of all events, in order."""
    return [e.type for e in executor.events]


def requests(executor: TreeExecutor) -> list[Any]:
    """The `data` of every `pause_requested` event, in order."""
    return [e.data for e in executor.events if e.type == "pause_requested"]


def started(executor: TreeExecutor, uuid: str) -> int:
    """How many `node_started` events node `uuid` has."""
    return sum(
        1 for e in executor.events if e.type == "node_started" and e.node == uuid
    )


def finished(executor: TreeExecutor, uuid: str) -> int:
    """How many `node_finished` events node `uuid` has."""
    return sum(
        1 for e in executor.events if e.type == "node_finished" and e.node == uuid
    )


def assert_gapless(executor: TreeExecutor) -> None:
    """`seq` is 1, 2, ..., len(events)."""
    seqs = [e.seq for e in executor.events]
    assert seqs == list(range(1, len(seqs) + 1))


def recording_hook(calls: list[str], name: str) -> Callable[..., Any]:
    """An `on_after_run` / `on_before_run` callback that appends `name` to `calls`."""

    async def hook() -> None:
        calls.append(name)

    return hook


# --- unit: the Pause class and its export ------------------------------------


def test_pause_is_exported_exception():
    assert issubclass(grafo.Pause, Exception)
    assert grafo.Pause.__bases__ == (Exception,)
    assert grafo.Pause is grafo.errors.Pause
    assert "Pause" in grafo.__all__
    assert grafo.__all__ == sorted(grafo.__all__)
    assert isinstance(Pause(), Pause)
    assert str(Pause("x")) == "x"


# --- integration: a node raises Pause in a live run --------------------------


@pytest.mark.asyncio
async def test_plain_node_raise_pause_pauses_run():
    state = {"pause": True}
    a = Node(pauses_once("a", state), uuid="a", timeout=5)
    b = Node(returns("b"), uuid="b", timeout=5)
    await a.connect(b)
    executor = TreeExecutor(roots=[a], clock=TickClock())

    out = await run(executor)

    assert executor.status is RunStatus.PAUSED
    assert executor.errors == []
    assert a.status is NodeStatus.READY
    assert a.runs == 1
    assert b.runs == 0
    assert b.status is NodeStatus.PENDING
    assert out == []
    assert types(executor) == [
        "run_started",
        "node_started",
        "pause_requested",
        "paused",
    ]
    request = executor.events[2]
    assert request.node is None
    assert request.data == {"by": "a"}
    assert_gapless(executor)


@pytest.mark.asyncio
@pytest.mark.parametrize("timeout", [0.5, None])
@pytest.mark.parametrize("after_await", [False, True])
async def test_pause_with_timeout_is_not_a_timeout(timeout, after_await):
    async def pauser() -> str:
        if after_await:
            await asyncio.sleep(0)
        raise Pause()

    a = Node(pauser, uuid="a", timeout=timeout)
    executor = TreeExecutor(roots=[a])

    await run(executor)

    kinds = types(executor)
    assert executor.status is RunStatus.PAUSED
    assert executor.errors == []
    assert "node_failed" not in kinds
    assert kinds == ["run_started", "node_started", "pause_requested", "paused"]
    assert requests(executor) == [{"by": "a"}]
    assert a.status is NodeStatus.READY


class Stream:
    """Yielding node g -> plain node c, with g forwarding as `data`. g yields
    1 and 2, then raises `Pause()` while `state["pause"]` is true, and stops
    otherwise. g's `on_after_run` appends "g" to `after`."""

    def __init__(self) -> None:
        self.state = {"pause": True}
        self.after: list[str] = []
        self.g_runs_seen: list[int] = []

    async def build(self) -> TreeExecutor:
        state = self.state

        async def stream():
            yield 1
            yield 2
            if state["pause"]:
                raise Pause()

        async def consume(data: Any) -> str:
            return "c"

        self.g = Node(
            stream,
            uuid="g",
            timeout=0.5,
            on_after_run=(recording_hook(self.after, "g"), None),
        )
        self.c = Node(consume, uuid="c", timeout=5)
        await self.g.connect(self.c, forward="data")
        return TreeExecutor(roots=[self.g])


@pytest.mark.asyncio
async def test_yielding_node_raise_pause_keeps_sent_chunks():
    stream = Stream()
    executor = await stream.build()

    out = await run(executor)

    assert executor.status is RunStatus.PAUSED
    assert executor.errors == []
    assert len(out) == 2
    assert all(isinstance(item, Chunk) for item in out)
    assert [item.output for item in out] == [1, 2]
    assert [item.uuid for item in out] == ["g", "g"]
    assert stream.g.status is NodeStatus.READY
    assert stream.g.runs == 1
    assert stream.c.runs == 0
    assert "data" not in stream.c.kwargs
    assert stream.after == []
    assert types(executor) == [
        "run_started",
        "node_started",
        "pause_requested",
        "paused",
    ]
    assert requests(executor) == [{"by": "g"}]


@pytest.mark.asyncio
async def test_yielding_node_raise_pause_during_yielding():
    stream = Stream()
    executor = await stream.build()
    items: list[Any] = []

    async def consume() -> None:
        async for item in executor.yielding():
            items.append(item)

    await asyncio.wait_for(consume(), timeout=3.0)

    assert [item.output for item in items] == [1, 2]
    assert [item.uuid for item in items] == ["g", "g"]
    assert executor.status is RunStatus.PAUSED
    assert executor.errors == []
    assert stream.g.status is NodeStatus.READY
    assert stream.c.runs == 0


@pytest.mark.asyncio
async def test_resume_reruns_pausing_node():
    state = {"pause": True}
    TaskRegistry.register("a", pauses_once("a", state))

    async def b_task(value: str) -> str:
        return f"b got {value}"

    TaskRegistry.register("b", b_task)
    a = Node(TaskRegistry.get("a"), uuid="a", timeout=5)
    b = Node(b_task, uuid="b", timeout=5)
    await a.connect(b, forward="value")
    executor = TreeExecutor(roots=[a], clock=TickClock())

    await run(executor)

    assert executor.status is RunStatus.PAUSED
    paused_at = executor.events[-1].to_dict()["at"]
    summary = executor.snapshot().summary()
    assert summary["status"] == "paused"
    assert summary["pauses"] == [
        {"paused_at": paused_at, "resumed_at": None, "by": "a"}
    ]
    assert summary["counts"]["ready"] == 1
    assert summary["counts"]["pending"] == 1

    state["pause"] = False
    out = await resume(executor)

    assert executor.status is RunStatus.COMPLETED
    assert executor.errors == []
    assert a.runs == 2
    assert b.runs == 1
    assert a.status is NodeStatus.DONE
    assert b.output == "b got a"
    assert [item.uuid for item in out] == ["a", "b"]
    assert started(executor, "a") == 2
    assert finished(executor, "a") == 1
    resumed_at = next(e for e in executor.events if e.type == "resumed")
    after = executor.snapshot().summary()
    assert after["pauses"] == [
        {
            "paused_at": paused_at,
            "resumed_at": resumed_at.to_dict()["at"],
            "by": "a",
        }
    ]
    assert_gapless(executor)


@pytest.mark.asyncio
async def test_node_pauses_again_after_resume():
    state = {"pause": True}
    a = Node(pauses_once("a", state), uuid="a", timeout=5)
    b = Node(returns("b"), uuid="b", timeout=5)
    await a.connect(b)
    executor = TreeExecutor(roots=[a])

    await run(executor)
    out = await resume(executor)  # state["pause"] is still true

    assert executor.status is RunStatus.PAUSED
    assert out == []
    assert requests(executor) == [{"by": "a"}, {"by": "a"}]
    assert types(executor).count("paused") == 2
    assert a.runs == 2
    assert a.status is NodeStatus.READY
    assert b.runs == 0

    state["pause"] = False
    await resume(executor)
    assert executor.status is RunStatus.COMPLETED
    assert [a.runs, b.runs] == [3, 1]


@pytest.mark.asyncio
async def test_resume_reruns_yielding_pausing_node():
    stream = Stream()
    executor = await stream.build()
    await run(executor)
    assert executor.status is RunStatus.PAUSED

    stream.state["pause"] = False
    out = await resume(executor)

    assert executor.status is RunStatus.COMPLETED
    assert executor.errors == []
    chunks = [item for item in out if isinstance(item, Chunk)]
    assert [item.output for item in chunks] == [1, 2]
    assert out[-1] is stream.c
    assert stream.g.runs == 2
    assert stream.c.runs == 1
    assert stream.g.status is NodeStatus.DONE
    assert stream.after == ["g"]


@pytest.mark.asyncio
async def test_pause_from_on_before_run_hook():
    state = {"pause": True}
    ran: list[str] = []

    async def before() -> None:
        if state["pause"]:
            raise Pause()

    async def work() -> str:
        ran.append("a")
        return "a"

    a = Node(work, uuid="a", timeout=5, on_before_run=(before, None))
    executor = TreeExecutor(roots=[a])

    await run(executor)

    assert executor.status is RunStatus.PAUSED
    assert ran == []
    assert a.status is NodeStatus.READY
    assert requests(executor) == [{"by": "a"}]
    assert executor.errors == []

    state["pause"] = False
    await resume(executor)

    assert executor.status is RunStatus.COMPLETED
    assert ran == ["a"]
    assert a.runs == 2


@pytest.mark.asyncio
async def test_pause_from_node_while_siblings_run():
    s_started = asyncio.Event()
    gate = asyncio.Event()

    async def sibling() -> str:
        s_started.set()
        await gate.wait()
        return "s"

    async def pauser() -> str:
        await s_started.wait()
        raise Pause()

    r = Node(returns("r"), uuid="r", timeout=5)
    p = Node(pauser, uuid="p", timeout=5)
    s = Node(sibling, uuid="s", timeout=5)
    s2 = Node(returns("s2"), uuid="s2", timeout=5)
    await r.connect(p)
    await r.connect(s)
    await s.connect(s2)
    executor = TreeExecutor(roots=[r])

    task = asyncio.create_task(run(executor))
    await until(lambda: executor.status is RunStatus.PAUSING)
    gate.set()
    out = await task

    assert executor.status is RunStatus.PAUSED
    assert executor.errors == []
    assert s.status is NodeStatus.DONE
    assert s.runs == 1
    assert any(item is s for item in out)
    assert all(item is not p for item in out)
    assert s2.runs == 0
    assert s2.status is NodeStatus.PENDING
    assert p.status is NodeStatus.READY
    assert p.runs == 1
    assert requests(executor) == [{"by": "p"}]
    seq = {(e.type, e.node): e.seq for e in executor.events}
    assert (
        seq[("node_started", "s")]
        < seq[("pause_requested", None)]
        < seq[("node_finished", "s")]
    )
    assert types(executor)[-1] == "paused"
    assert_gapless(executor)


@pytest.mark.asyncio
async def test_second_pause_from_node_adds_no_request():
    gate = asyncio.Event()
    started_events = {"p1": asyncio.Event(), "p2": asyncio.Event()}
    state = {"pause": True}

    def gated(name: str) -> Callable[..., Any]:
        async def coroutine() -> str:
            started_events[name].set()
            await gate.wait()
            if state["pause"]:
                raise Pause()
            return name

        return coroutine

    p1 = Node(gated("p1"), uuid="p1", timeout=5)
    p2 = Node(gated("p2"), uuid="p2", timeout=5)
    executor = TreeExecutor(roots=[p1, p2])

    task = asyncio.create_task(run(executor))
    await asyncio.wait_for(
        asyncio.gather(*(e.wait() for e in started_events.values())), timeout=3.0
    )
    gate.set()
    await task

    kinds = types(executor)
    assert executor.status is RunStatus.PAUSED
    assert kinds.count("pause_requested") == 1
    assert kinds.count("paused") == 1
    assert requests(executor)[0]["by"] in ("p1", "p2")
    for n in (p1, p2):
        assert n.status is NodeStatus.READY
        assert n.runs == 1
    assert executor.errors == []

    state["pause"] = False
    await resume(executor)
    assert executor.status is RunStatus.COMPLETED
    assert [p1.runs, p2.runs] == [2, 2]


@pytest.mark.asyncio
async def test_node_pause_after_host_pause_keeps_host_as_pauser():
    started_event = asyncio.Event()
    gate = asyncio.Event()

    async def pauser() -> str:
        started_event.set()
        await gate.wait()
        raise Pause()

    p = Node(pauser, uuid="p", timeout=5)
    executor = TreeExecutor(roots=[p])

    task = asyncio.create_task(run(executor))
    await asyncio.wait_for(started_event.wait(), timeout=3.0)
    executor.pause()
    gate.set()
    await task

    assert executor.status is RunStatus.PAUSED
    assert requests(executor) == [{"by": "host"}]
    assert types(executor).count("paused") == 1
    assert p.status is NodeStatus.READY
    assert executor.errors == []


@pytest.mark.asyncio
async def test_pause_from_node_with_sibling_error_fails():
    gate = asyncio.Event()
    started_events = {"p": asyncio.Event(), "f": asyncio.Event()}
    state = {"broken": True}

    async def pauser() -> str:
        started_events["p"].set()
        await gate.wait()
        if state["broken"]:
            raise Pause()
        return "p"

    async def failer() -> str:
        started_events["f"].set()
        await gate.wait()
        if state["broken"]:
            raise ValueError("f broke")
        return "f"

    p = Node(pauser, uuid="p", timeout=5)
    f = Node(failer, uuid="f", timeout=5)
    executor = TreeExecutor(roots=[p, f])

    task = asyncio.create_task(run(executor))
    await asyncio.wait_for(
        asyncio.gather(*(e.wait() for e in started_events.values())), timeout=3.0
    )
    gate.set()
    await task

    kinds = types(executor)
    assert executor.status is RunStatus.FAILED
    assert kinds[-1] == "failed"
    assert "paused" not in kinds
    assert requests(executor) == [{"by": "p"}]
    assert len(executor.errors) == 1
    assert isinstance(executor.errors[0], ValueError)
    assert p.status is NodeStatus.READY
    assert f.status is NodeStatus.FAILED

    state["broken"] = False
    await resume(executor)

    assert executor.status is RunStatus.COMPLETED
    assert [p.runs, f.runs] == [2, 2]
    assert len(executor.errors) == 1


@pytest.mark.asyncio
async def test_pause_from_node_after_stop_tree_cancels():
    started_event = asyncio.Event()
    gate = asyncio.Event()

    async def pauser() -> str:
        started_event.set()
        await gate.wait()
        raise Pause()

    p = Node(pauser, uuid="p", timeout=5)
    executor = TreeExecutor(roots=[p])

    task = asyncio.create_task(run(executor))
    await asyncio.wait_for(started_event.wait(), timeout=3.0)
    await executor.stop_tree()
    gate.set()
    await task

    kinds = types(executor)
    assert executor.status is RunStatus.CANCELLED
    assert kinds == ["run_started", "node_started", "cancelled"]
    assert p.status is NodeStatus.READY
    assert executor.errors == []


@pytest.mark.asyncio
async def test_pause_from_node_clock_failure_fails_run():
    clock = BreakableClock()

    async def breaker() -> str:
        clock.broken = True
        raise Pause()

    a = Node(breaker, uuid="a", timeout=5)
    executor = TreeExecutor(roots=[a], clock=clock)

    await run(executor)  # Pause never escapes the worker

    events = executor.events
    kinds = [e.type for e in events]
    assert executor.status is RunStatus.FAILED
    assert executor.errors
    assert all(isinstance(e, RuntimeError) for e in executor.errors)
    index = kinds.index("pause_requested")
    assert events[index].data == {"by": "a"}
    assert events[index].at == events[index - 1].at
    assert kinds[-1] == "failed"
    assert "paused" not in kinds
    assert a.status is NodeStatus.READY


# --- review focus: inputs the card's tests leave open -------------------------


@pytest.mark.asyncio
async def test_yielding_pause_well_before_deadline_is_a_pause():
    async def stream():
        yield 1
        await asyncio.sleep(0.1)
        raise Pause()

    g = Node(stream, uuid="g", timeout=0.6)
    executor = TreeExecutor(roots=[g])

    out = await run(executor)

    assert executor.status is RunStatus.PAUSED
    assert executor.errors == []
    assert [item.output for item in out] == [1]
    assert g.status is NodeStatus.READY


@pytest.mark.asyncio
async def test_pause_from_on_before_forward_reruns_without_override_error():
    state = {"pause": True}

    async def hold(data: str) -> str:
        if state["pause"]:
            raise Pause()
        return data

    async def take_x(x: str) -> str:
        return f"b1 got {x}"

    async def take_y(y: str) -> str:
        return f"b2 got {y}"

    a = Node(returns("a"), uuid="a", timeout=5)
    b1 = Node(take_x, uuid="b1", timeout=5)
    b2 = Node(take_y, uuid="b2", timeout=5)
    await a.connect(b1, forward="x")
    await a.connect(b2, forward="y", on_before_forward=hold)
    executor = TreeExecutor(roots=[a])

    out = await run(executor)

    assert executor.status is RunStatus.PAUSED
    assert out == []
    assert a.status is NodeStatus.READY
    assert [b1.runs, b2.runs] == [0, 0]
    assert requests(executor) == [{"by": "a"}]

    state["pause"] = False
    await resume(executor)

    assert executor.status is RunStatus.COMPLETED
    assert executor.errors == []
    assert a.runs == 2
    assert b1.output == "b1 got a"
    assert b2.output == "b2 got a"


@pytest.mark.asyncio
async def test_pause_from_on_after_run_mid_chain_reruns_node():
    state = {"pause": True}

    async def after() -> None:
        if state["pause"]:
            raise Pause()

    async def leaf_task(v: str) -> str:
        return f"leaf got {v}"

    r = Node(returns("r"), uuid="r", timeout=5)
    m = Node(returns("m"), uuid="m", timeout=5, on_after_run=(after, None))
    leaf = Node(leaf_task, uuid="leaf", timeout=5)
    await r.connect(m)
    await m.connect(leaf, forward="v")
    executor = TreeExecutor(roots=[r])

    out = await run(executor)

    assert executor.status is RunStatus.PAUSED
    assert [item.uuid for item in out] == ["r"]
    assert m.status is NodeStatus.READY
    assert leaf.runs == 0
    assert requests(executor) == [{"by": "m"}]

    state["pause"] = False
    out = await resume(executor)

    assert executor.status is RunStatus.COMPLETED
    assert executor.errors == []
    assert [item.uuid for item in out] == ["m", "leaf"]
    assert [r.runs, m.runs, leaf.runs] == [1, 2, 1]
    assert leaf.output == "leaf got m"


@pytest.mark.asyncio
async def test_pause_subclass_is_handled_as_pause():
    class WaitForApproval(Pause):
        pass

    async def pauser() -> str:
        raise WaitForApproval("needs a human")

    a = Node(pauser, uuid="a", timeout=5)
    executor = TreeExecutor(roots=[a])

    await run(executor)

    assert executor.status is RunStatus.PAUSED
    assert executor.errors == []
    assert requests(executor) == [{"by": "a"}]
    assert a.status is NodeStatus.READY


@pytest.mark.asyncio
async def test_restored_node_paused_run_reruns_pausing_node():
    state = {"pause": True}
    TaskRegistry.register("a", pauses_once("a", state))
    TaskRegistry.register("b", returns("b"))
    a = Node(TaskRegistry.get("a"), uuid="a", timeout=5)
    b = Node(TaskRegistry.get("b"), uuid="b", timeout=5)
    await a.connect(b)
    executor = TreeExecutor(roots=[a])
    await run(executor)
    assert executor.status is RunStatus.PAUSED

    saved = RunState.from_dict(executor.snapshot().to_dict())
    assert saved.nodes["a"].status is NodeStatus.READY
    assert saved.nodes["a"].runs == 1

    state["pause"] = False
    restored = TreeExecutor.restore(saved)
    out = await resume(restored)

    assert restored.status is RunStatus.COMPLETED
    assert restored.errors == []
    assert [item.uuid for item in out] == ["a", "b"]
    a2 = restored.roots[0]
    assert a2.runs == 2
    assert a2.children[0].runs == 1
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `timeout 300 uv run pytest -q tests/test_pause_from_node.py`
Expected: collection ERROR with `ImportError: cannot import name 'Pause' from 'grafo'`.

- [ ] **Step 3: Add the `Pause` class and export it**

In `grafo/errors.py`, insert this class directly above `class RunStatusError(RuntimeError):` (keep two blank lines before and after it):

```python
class Pause(Exception):
    """
    Control flow, not an error. Raise it inside a node, from its coroutine or
    one of its hooks, to pause the run: `raise grafo.Pause()`.

    The executor treats it as a pause request from that node, as if
    `TreeExecutor.pause()` had been called, but `pause_requested` has
    `data={"by": <node uuid>}`. The node is not done: it has no result, its
    children are not queued, and it goes back to READY. `run()`, `yielding()`
    or `resume()` returns with status PAUSED once the other running nodes
    finish, and `TreeExecutor.resume()` runs the node again from its start.
    Nothing is added to `errors`. Its message and arguments are not stored.
    """
```

In `grafo/__init__.py`, replace the `.errors` import block

```text
from .errors import (
    RestoredError,
```

with

```text
from .errors import (
    Pause,
    RestoredError,
```

and in `__all__` replace

```text
    "NodeStatus",
    "RestoredError",
```

with

```text
    "NodeStatus",
    "Pause",
    "RestoredError",
```

In `tests/test_pause.py`, replace the comment line

```text
# The public names of grafo before this change. pause() adds none.
```

with

```text
# The public names of grafo. pause() adds none; the list includes Pause,
# added by card e62ad122 (raise Pause from a node).
```

and in the `EXPORTS` list below it replace

```text
    "NodeStatus",
    "RestoredError",
```

with

```text
    "NodeStatus",
    "Pause",
    "RestoredError",
```

- [ ] **Step 4: Run the tests to see the worker branch is still missing**

Run: `timeout 300 uv run pytest -q tests/test_pause_from_node.py tests/test_pause.py`
Expected: `test_pause_is_exported_exception` and every test in `tests/test_pause.py` PASS; the other 22 tests in `tests/test_pause_from_node.py` FAIL — most with `assert <RunStatus.FAILED: 'failed'> is <RunStatus.PAUSED: 'paused'>` (today the worker records `Pause` as a node failure), `test_pause_from_node_while_siblings_run` with a `TimeoutError` from `until(...)` (the status never becomes PAUSING).

- [ ] **Step 5: Add the shared pause request and the worker branch**

In `grafo/executor.py`, add `Pause` to the `.errors` import, so it reads:

```text
from .errors import (
    Pause,
    RestoredError,
    RunStatusError,
    UnregisteredTaskError,
    UnserializableNodeError,
    UnserializableValueError,
)
```

Replace the whole `pause()` method (from `def pause(self) -> None:` to the line `self._stop.set()` that ends it, just before `async def stop_tree`) with these two methods:

```text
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

        A node can also pause the run by raising `grafo.Pause`: that requests
        the pause with `data={"by": <node uuid>}` and leaves that node READY,
        with no result, to run again on `resume()`.
        """
        self.__request_pause("host")

    def __request_pause(self, by: str) -> None:
        """
        The pause request shared by `pause()` (`by="host"`) and a node that
        raises `Pause` (`by=<node uuid>`). Does nothing unless `status` is
        RUNNING. While RUNNING: status PAUSING, one `pause_requested` event
        with `data={"by": by}`, then the stop flag.
        """
        if self._status is not RunStatus.RUNNING:
            return
        self._status = RunStatus.PAUSING
        self.__log("pause_requested", data={"by": by})
        self._stop.set()
```

(The first three docstring paragraphs of `pause()` are the existing text, unchanged; only the last paragraph is new.)

In `__worker`, insert this branch directly above the existing line `except Exception as e:  # noqa: BLE001 - isolate failing node coroutines; errors are recorded in executor.errors`, at the same indentation as that `except` (12 spaces). Leave the `except Exception` branch and the `finally` block exactly as they are:

```text
            except Pause:
                # ? REASON: control flow, not an error. The node is not done: it
                # goes back to READY with no result and runs again on resume().
                node.status = NodeStatus.READY
                self.__request_pause(node.uuid)
                self._stop.set()  # ? REASON: also when already PAUSING or CANCELLED
                logger.info(
                    f"{'|   ' * node.metadata.level}\033[4m\033[93mPaused\033[0m by {node}"
                )
```

Why each line: `node.runs` was already incremented when the node started, and stays (R2 step 1). Nothing is appended to `_errors` / `_error_nodes` and no `node_failed` / `node_finished` is logged (R2 step 2). The `self._output.append(node)` line and the child-enqueue loop sit after the raising call inside the `try`, so they are skipped (R2 steps 3-4). The `finally` block does the busy count, `task_done`, the enqueued-set removal and the worker adjustment (R2 step 6).

- [ ] **Step 6: Run the new tests to verify they pass**

Run: `timeout 300 uv run pytest -q tests/test_pause_from_node.py tests/test_pause.py`
Expected: all PASS (23 tests in `tests/test_pause_from_node.py`, counting the four `test_pause_with_timeout_is_not_a_timeout` cases).

- [ ] **Step 7: Update the `NodeStatus` and `Event` docstrings**

In `grafo/state.py`, in the `NodeStatus` docstring replace

```text
    - READY: on the work queue, or taken off it and discarded without starting
      (a failure or a `stop_tree()` stopped the run first).
```

with

```text
    - READY: on the work queue, or taken off it and discarded without starting
      (a failure or a `stop_tree()` stopped the run first), or its last run
      raised `Pause` (it runs again on `resume()`).
```

In the `Event` docstring replace

```text
    - type: `"run_started"`, `"node_started"`, `"node_finished"`,
      `"node_failed"`, `"pause_requested"` (appended by
      `TreeExecutor.pause()`), `"paused"` (appended when a pausing run
      stops), `"resumed"` (appended by `TreeExecutor.resume()`),
      `"completed"`, `"failed"` or `"cancelled"`.
```

with

```text
    - type: `"run_started"`, `"node_started"`, `"node_finished"`,
      `"node_failed"`, `"pause_requested"` (appended by
      `TreeExecutor.pause()` or when a node raises `Pause`), `"paused"`
      (appended when a pausing run stops), `"resumed"` (appended by
      `TreeExecutor.resume()`), `"completed"`, `"failed"` or `"cancelled"`.
```

and replace

```text
      `pause_requested` has `{"by": "host"}`.
```

with

```text
      `pause_requested` has `{"by": "host"}` (from `TreeExecutor.pause()`)
      or `{"by": <node uuid>}` (from a node that raised `Pause`).
```

- [ ] **Step 8: Run all gates**

Run: `timeout 300 uv run pytest -q tests/`
Expected: all PASS (475 tests at the time of writing; no existing test other than the `EXPORTS` edit changed).

Run: `uv run ruff check .`
Expected: `All checks passed!`

Run: `uv run ruff format --check .`
Expected: every file already formatted. If it reports `tests/test_pause_from_node.py`, run `uv run ruff format tests/test_pause_from_node.py` and re-run the tests.

- [ ] **Step 9: Commit**

```bash
git add grafo/errors.py grafo/__init__.py grafo/executor.py grafo/state.py tests/test_pause.py tests/test_pause_from_node.py
git commit -m "feat: let a node pause the run by raising grafo.Pause"
```

---

### Task 2: API reference for `raise Pause`

**Files:**
- Modify: `docs/api-reference/executor.md` (the `### pause` section, lines 297-325: insert after the closing fence of its `**Example:**` block, before `### stop_tree`)

**Interfaces:**
- Consumes: `grafo.Pause` (Task 1), `TreeExecutor.pause()`, `TreeExecutor.resume()`, `RunStatus`, `Node`.
- Produces: documentation only.

The API reference has no errors or exports list that names `RunStatusError` (checked: `grep -n RunStatusError docs/api-reference/*.md` finds nothing), so the `pause` section is the only place to change.

- [ ] **Step 1: Add the "Pausing from inside a node" part**

In `docs/api-reference/executor.md`, find the end of the `### pause` section — the existing example ending

```text
    assert executor.status is RunStatus.PAUSED
    await executor.resume()
```
````

followed by a blank line and `### stop_tree`. Insert this text between that closing fence and `### stop_tree` (one blank line before it and one after it):

````markdown
**Pausing from inside a node:** a node can also pause the run with `raise grafo.Pause()`, from its coroutine or from one of its hooks. `Pause` is control flow, not an error.

- The run pauses as with `pause()`, but the `pause_requested` event has `data == {"by": <node uuid>}`. Nothing is added to `executor.errors`.
- The node that raised `Pause` is not done: it goes back to `READY` with no result, and its children are not queued. `resume()` runs it again from its start.
- A yielding node keeps the chunks it yielded before the `Pause`; they stay in the results. Its stream ends there, and its output is not forwarded.
- If the run is already pausing, no second `pause_requested` is appended. After `stop_tree()`, the run still ends `CANCELLED`.

```python
from grafo import Node, Pause, RunStatus, TreeExecutor

approved = {"value": False}


async def wait_for_approval() -> str:
    if not approved["value"]:
        raise Pause()  # this node runs again on resume()
    return "approved"


async def pause_from_a_node() -> None:
    executor = TreeExecutor(roots=[Node(wait_for_approval, uuid="approval")])
    await executor.run()
    assert executor.status is RunStatus.PAUSED
    assert executor.events[-2].data == {"by": "approval"}

    approved["value"] = True
    await executor.resume()
    assert executor.status is RunStatus.COMPLETED
```
````

- [ ] **Step 2: Check the example runs**

Run:

```bash
uv run python -c '
import asyncio
from grafo import Node, Pause, RunStatus, TreeExecutor

approved = {"value": False}

async def wait_for_approval() -> str:
    if not approved["value"]:
        raise Pause()
    return "approved"

async def pause_from_a_node() -> None:
    executor = TreeExecutor(roots=[Node(wait_for_approval, uuid="approval")])
    await executor.run()
    assert executor.status is RunStatus.PAUSED
    assert executor.events[-2].data == {"by": "approval"}
    approved["value"] = True
    await executor.resume()
    assert executor.status is RunStatus.COMPLETED

asyncio.run(pause_from_a_node())
print("ok")
'
```

Expected: the last line printed is `ok` (a `Node approval has no expected type` warning before it is normal).

- [ ] **Step 3: Run the gates**

Run: `uv run ruff format --check .`
Expected: every file already formatted (ruff also formats the Python blocks in `.md` files; if it reports `docs/api-reference/executor.md`, run `uv run ruff format docs/api-reference/executor.md` and check the diff only touches the new block).

Run: `uv run ruff check .`
Expected: `All checks passed!`

Run: `timeout 300 uv run pytest -q tests/`
Expected: all PASS.

- [ ] **Step 4: Commit**

```bash
git add docs/api-reference/executor.md
git commit -m "docs: document raising grafo.Pause from a node"
```

---

## Self-review against the spec

| Spec item | Where |
|---|---|
| R1 public surface (class, base, docstring, export, sorted `__all__`, constructs with/without message) | Task 1 Step 3; T1 `test_pause_is_exported_exception`; `tests/test_pause.py` `EXPORTS` |
| R2 steps 1-6 (READY, `runs` kept, no error, no result, no children, request with `by`, bookkeeping), `Pause` never escapes | Task 1 Step 5; T2, T8, T9, T11, clock-failure test |
| R3 plain node with/without `timeout` is not a timeout | T3 (4 cases) |
| R4 yielding node (chunks kept, stream ends, no forward, no `on_after_run`, timeout, rerun from start) | T4, T5, `test_resume_reruns_yielding_pausing_node`, Review Focus 1 |
| R5 resume reruns the pausing node; pausing again pauses again | T6, `test_node_pauses_again_after_resume` |
| R6 `summary()` shows the node as pauser, node counted `ready` | T6 |
| R7 no change without `Pause`; other exceptions still fail | Unchanged existing suite (Task 1 Step 8); T10 (`ValueError` still FAILED) |
| R8 docs (`Pause`, `pause()`, `Event`, `NodeStatus`, API reference) | Task 1 Steps 3, 5, 7; Task 2 |
| Open point: `Pause` from hooks | T7 (`on_before_run`), Review Focus 2 (`on_before_forward`), Review Focus 3 (`on_after_run`) |
| Open point: `node` field is None | T2 |
| Open point: already PAUSING / CANCELLED | T9 (both variants), T11 |
| Error path: sibling `ValueError` → FAILED, resume reruns both | T10 |
| Error path: clock fails while appending `pause_requested` | `test_pause_from_node_clock_failure_fails_run` |
<!-- task-pipeline: validated -->
