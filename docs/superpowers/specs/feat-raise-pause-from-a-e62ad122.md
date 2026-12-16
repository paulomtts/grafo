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
