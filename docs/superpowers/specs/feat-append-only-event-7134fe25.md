# Spec: append-only event log (`Event`, `TreeExecutor.events`)

- Card: `7134fe25-bcfc-47b8-94c6-309aec63089a` ("feat: append-only event log"). Blocked by `25837feb` ("feat: injectable clock and perf_counter runtime"), which is done: commits `0e23589`, `8fb825b`.
- Parent card: `bafb2eb7-0fa7-4655-9995-a69105d7d286` ("Run status and event log"). Grandparent: `e0ae835d` ("Durable runs").
- The parent has **no design spec file** in this repository. Its constraints live in the parent card's description. `docs/superpowers/specs/feat-runstatus-and-ex-71dec6f8.md` numbers them P1-P7 at its lines 5-12, and the other sibling specs reuse those numbers. This spec cites them the same way:
  - **P2** (`feat-runstatus-and-ex-71dec6f8.md` line 7): `stop_tree()` called by the user gives CANCELLED.
  - **P3** (line 8): no new runtime dependency (`dependencies = []`).
  - **P4** (line 9): the API only grows. `run()` and `yielding()` keep their return types, and code that uses none of the new features behaves exactly as on 0.3.7.
  - **P5** (line 10): Python >= 3.10.
  - **P6** (line 11): one node failure stops the whole tree (no new node starts anywhere, running nodes finish, nothing is cancelled).
  - **P7** (line 12): export every new public name from `grafo/__init__.py`.
- Inherited from sibling specs (all done):
  - `feat-runstatus-and-ex-71dec6f8.md` line 128 assigns `Event`, `TreeExecutor.events` and the `run_started` / `completed` / `failed` / `cancelled` events to this card, and says the terminal status is decided in one place (today `TreeExecutor.__mark_ended`, `grafo/executor.py:261-272`).
  - `feat-node-status-and-79233229.md` line 122 assigns the node-level events to this card. Node transitions happen in `__worker` (`executor.py:177-230`).
  - `feat-injectable-clock-25837feb.md` lines 25-36 (R2): `_now()` (`executor.py:94-114`) is the only place the executor reads wall-clock time; it calls the clock once and returns an aware UTC `datetime`, raising `TypeError` / `ValueError` for a bad value. Line 36: this card is its first caller during a run.
  - `RunStatus` values (`grafo/state.py:20-26`): the terminal event types below are exactly `RunStatus.COMPLETED.value`, `RunStatus.FAILED.value`, `RunStatus.CANCELLED.value`.
- Kind: new feature, additive (P4).

## Goal

After (or during) a run, a caller can read `executor.events` and get the ordered history of the run: when it started, when each node started, finished or failed, and how the run ended. Each entry carries a gap-free sequence number and a timestamp from the executor's clock, so a test with a fake clock can assert the whole log exactly. The log is only ever appended to.

## Required behaviour

### R1: the `Event` dataclass

- `grafo/state.py` defines `Event`, a frozen dataclass (`@dataclass(frozen=True, slots=True)`, like `Metadata` in `grafo/_internal/dataclasses.py:7`; `slots` is fine on 3.10, P5) with these fields, in this order:

  | Field | Type | Default | Meaning |
  |---|---|---|---|
  | `seq` | `int` | required | Position in the log. The first event has `seq == 1`; each next event has the previous `seq + 1`. |
  | `at` | `datetime` | required | Aware UTC time from the executor's clock (`_now()`), see R4. |
  | `type` | `str` | required | One of the event types in R3. |
  | `node` | `str \| None` | `None` | The node's `uuid` (`Node.uuid` is a `str`, `components.py:91`) for node events; `None` for run events. |
  | `data` | `dict[str, Any] \| None` | `None` | Extra fields for the event type (R3); `None` when the type has none. |

- Assigning to a field of an `Event` raises `dataclasses.FrozenInstanceError`.
- Two events with equal fields compare equal (dataclass `__eq__`).
- `Event` is importable as `from grafo import Event`, `grafo.Event is grafo.state.Event`, and `"Event"` is in `grafo.__all__` (P7). `__all__` stays alphabetical: `["Chunk", "Event", "Node", "NodeStatus", "RunStatus", "TreeExecutor"]`.
- The `grafo/state.py` module docstring no longer says a sibling card adds `Event`.
- No new dependency (P3): only `dataclasses`, `datetime`, `typing`.

### R2: `TreeExecutor.events`

- A read-only property `events -> list[Event]`. There is no setter; `executor.events = []` raises `AttributeError`.
- A fresh executor has `events == []`.
- Each read returns a **new list** holding the events in `seq` order. Changing that list (append, clear, `del`) does not change what the next read returns. Each returned event's `data` is a new `dict` (shallow copy) or `None`, so `executor.events[0].data["runtime"] = -1` does not change the next read either.
- Reading `events` never changes state and never calls the clock.
- The log is append-only: an event, once in the log, is never edited, reordered or removed for the life of the executor. `seq` values in the log are always exactly `1..len(events)`.

### R3: event types and when each is appended

All types are lower-case strings. This card adds exactly these seven. (Later cards add `pause_requested`, `paused` and `resumed`; out of scope.)

| `type` | `node` | `data` | Appended when |
|---|---|---|---|
| `run_started` | `None` | `None` | The run moves from `CREATED` to `RUNNING` (`__mark_running`, `executor.py:256-259`), in `run()` and on the first iteration of `yielding()`. Before any `node_started`. |
| `node_started` | node uuid | `None` | A worker takes a node to run it: right after `node.status = RUNNING` and `node.runs += 1` (`executor.py:190-192`). Once per run of the node, so a node re-run in a cycle gets one per run. Not appended for a node the worker discards because the tree is stopping (`executor.py:181-188`). |
| `node_finished` | node uuid | `{"runtime": <float>}` | The node's `node.run()` / `node.run_yielding()` returned without raising (this includes its `on_after_run` hook), right after `node.status = DONE`, and **before** any of its children are queued. `runtime` equals `node.metadata.runtime` at that moment: the seconds of this run (`perf_counter`, `feat-injectable-clock-25837feb.md` R3). |
| `node_failed` | node uuid | `{"type": <exception class __name__>, "message": str(exception)}` | The node's run raised an `Exception` (coroutine, timeout, type validation, forwarding or a hook), right after `node.status = FAILED`, in the same `except` block that records the error (`executor.py:217-224`). |
| `completed` | `None` | `None` | The run ended with status `COMPLETED`. |
| `failed` | `None` | `None` | The run ended with status `FAILED`. |
| `cancelled` | `None` | `None` | The run ended with status `CANCELLED`. |

Rules for the run-level events:

1. **One terminal event per executor, at most.** `completed` / `failed` / `cancelled` is appended where the terminal status is decided at the end of a run (`__mark_ended`, called at `executor.py:311` and `:357`), and its type is the final `status.value`. It is appended at most once for the life of the executor. After it, no event is ever appended again.
2. **`stop_tree()` appends nothing by itself.** It sets `CANCELLED` at once (P2, `executor.py:274-285`), but the `cancelled` event is appended only when the run ends. So when a node error arrives after a user stop (status ends `FAILED`, `test_failed_beats_cancelled` in `tests/test_run_status.py:348`), the log holds `node_failed` then `failed`, and **no** `cancelled`. A `stop_tree()` after the run has ended appends nothing.
3. **`stop_tree()` before `run()`**: the status is `CANCELLED` before the run starts, so there is no `CREATED -> RUNNING` move and **no** `run_started`. No node runs. When that `run()` (or a full `yielding()` consumption) ends, the log is exactly `[cancelled]` (seq 1).
4. **Run started twice**: calling `run()` again on an executor whose run has ended appends no event.
5. **No roots**: `TreeExecutor(roots=[])` constructs fine; `run()` / `yielding()` raise `ValueError` as today (`min()` of no levels, `tests/test_run_status.py:428`), the log stays `[]`, and the clock is not called. So the `run_started` clock read (R5) must come **after** the point where an empty tree already raises.
6. **`yielding()` abandoned early**: a consumer that stops iterating before the end never reaches the terminal decision, so, as for `status` today, no terminal event is appended. (Matches the existing `status` behaviour; not changed here.)
7. A run that ends with unreached nodes (P1, a hook disconnected a branch) ends `completed`; unreached nodes have no events.

Ordering guarantees (what tests may rely on):

- `run_started` is first when present; the terminal event is last when present.
- For each node run, `node_started` comes before its `node_finished` / `node_failed`, and exactly one of the two follows each `node_started` in a run that reached its end.
- A child's `node_started` comes after the `node_finished` of the parent run that queued it.
- Sibling nodes that run at the same time may interleave in any order. Tests must not assert an order between them.
- `seq` order is append order. Appending is synchronous (no `await` between reading the next `seq` and appending), so concurrent workers can never produce a gap or a duplicate `seq`.

### R4: timestamps come from the clock

- Every event's `at` is the value of one `_now()` call made when that event is appended (`feat-injectable-clock-25837feb.md` R2). Exactly one clock call per appended event: a run that appends N events calls the clock N times. No other code path during a run calls the clock.
- `at` is aware UTC (`at.tzinfo is timezone.utc`), because `_now()` converts it.
- The executor does not sort, adjust or check `at` values: with a clock that goes backwards, `at` goes backwards and `seq` still increases.

### R5: a bad clock during a run

The clock may raise, or return a naive / non-`datetime` value (then `_now()` raises `ValueError` / `TypeError`, clock spec R2). Behaviour:

| When the clock fails | Result |
|---|---|
| At `run_started` | The exception propagates out of `run()` (out of the first `__anext__` for `yielding()`), unchanged. Nothing has changed: `status` is still `CREATED`, `events == []`, every root is still `PENDING` with `runs == 0`, no node coroutine runs, and no worker task is left running. (The clock is read after the empty-roots check but before roots are queued and workers are created, and only when the status is `CREATED`.) |
| At any later event (`node_started`, `node_finished`, `node_failed`, terminal) | The run does not hang and `run()` / `yielding()` do not raise because of it. The exception is appended to `executor.errors`, and the tree stops like a node failure (P6): no new node starts, running nodes finish. The event is still appended, with `at` equal to the previous event's `at`. The run ends `FAILED` with a `failed` terminal event. A node whose own run succeeded keeps `status == DONE`. |
| At the terminal event | Same: the clock error is in `errors`, so the status and the terminal event are `failed` even if the nodes all succeeded. (The time is read before the terminal status is decided.) If the log is empty at that point (`stop_tree()` before `run()`, R3 rule 3, so there is no previous `at` to reuse), the exception propagates out of `run()` (out of the last `__anext__` for `yielding()`) unchanged, nothing is appended, `errors` and `status` (`CANCELLED`) are unchanged, and no worker task is left running. |

Decision of this spec: the card does not mention this case, but a clock failure inside a worker must not kill the worker, because a dead worker never consumes its stop sentinel and `queue.join()` would wait forever.

### R6: nothing else changes

- `run()` / `yielding()` return values and order, `executor.errors` (apart from R5), `executor.status`, node `status` / `runs`, worker scaling and log text are unchanged (P4). The whole existing suite passes without edits.
- With the default clock (`clock=None`), a run behaves as before and also fills `events`.

### Error paths (summary)

| Condition | Result |
|---|---|
| Node coroutine raises `ValueError("x")` | `node_failed` with `data == {"type": "ValueError", "message": "x"}`, then `failed`. |
| Node times out | `node_failed` whose `data["type"]` is the timeout exception's class name. |
| `on_after_run` hook raises | `node_failed` (not `node_finished`) for that node. |
| User `stop_tree()` during the run, no error | Last event `cancelled`; nodes discarded after the stop have no `node_started`. |
| User `stop_tree()`, then a running node raises | `node_failed`, then `failed`; no `cancelled`. |
| `stop_tree()` before `run()` | Log is `[cancelled]`. |
| `stop_tree()` after the run ended | Log unchanged. |
| No roots | Raises as today; log `[]`; clock not called. |
| Bad clock at start / mid-run | R5. |
| Caller mutates the list or an event's `data` from `events` | Next read unchanged (R2). |
| Caller assigns to an `Event` field | `FrozenInstanceError`. |

## Tests

One new test file: `tests/test_event_log.py`, with a module docstring like `tests/test_run_status.py:1-2`. Use `import pytest`, `from conftest import create_node, cycle_coroutine`, `from grafo import Event, Node, RunStatus, TreeExecutor`. Async tests use `@pytest.mark.asyncio`; run-mode tests are parametrized over `MODES = ["run", "yielding"]` with a `drive()` helper wrapped in `asyncio.wait_for(..., timeout=3.0)`, and a `make(name, ran, delay, fail, on_after_run)` node helper, both copied from `tests/test_run_status.py:14-45`. Keep sleeps at or below 0.2 s.

A shared fake clock: a class `TickClock` whose call returns `START + timedelta(seconds=n)` for the n-th call (n from 0), with `START = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)`, and which counts its calls. A helper `kinds(executor) -> list[tuple[str, str | None]]` returns `[(e.type, e.node) for e in executor.events]`.

Tiers:
- **unit**: no event loop and no tree run. The dataclass, the export, the empty initial log and the read-only property are plain Python.
- **integration (in-process)**: a real `TreeExecutor` running real `Node`s on the pytest-asyncio loop. Events are appended by the workers and the run methods, so only a real run shows them. There is no I/O or process boundary, so no higher tier exists.

| # | Test | Tier | Proves |
|---|------|------|--------|
| T1 | `test_event_fields_and_frozen` | unit | R1: `Event(seq=1, at=START, type="run_started")` has `node is None`, `data is None`; field order via `dataclasses.fields(Event)` is `seq, at, type, node, data`; assigning `event.seq = 2` raises `FrozenInstanceError`; equal fields compare equal. |
| T2 | `test_event_exported_from_package` | unit | R1/P7: `grafo.Event is grafo.state.Event`, `"Event" in grafo.__all__`, `grafo.__all__ == sorted(grafo.__all__)`. |
| T3 | `test_events_empty_and_read_only` | unit | R2: a fresh `TreeExecutor(clock=clock)` has `events == []`, the clock was not called, and `executor.events = []` raises `AttributeError`. |
| T4 | `test_chain_exact_sequence[run]` / `[yielding]` | integration | R3/R4, the card's "small tree": chain `root -> a -> b`, `TickClock`. `kinds(executor)` is exactly `[("run_started", None), ("node_started", "root"), ("node_finished", "root"), ("node_started", "a"), ("node_finished", "a"), ("node_started", "b"), ("node_finished", "b"), ("completed", None)]`. `[e.seq for e in events] == list(range(1, 9))`. `[e.at for e in events] == [START + timedelta(seconds=i) for i in range(8)]`, every `at.tzinfo is timezone.utc`, and the clock was called exactly 8 times. Each `node_finished` has `data.keys() == {"runtime"}`, `isinstance(runtime, float)`, `runtime >= 0`, and equals that node's `metadata.runtime`. |
| T5 | `test_failing_tree_exact_sequence[run]` / `[yielding]` | integration | R3, the card's "failing tree": chain `root -> bad -> never` where `bad` raises `ValueError("bad")`. Log is exactly `run_started, node_started root, node_finished root, node_started bad, node_failed bad, failed`. `node_failed` data is `{"type": "ValueError", "message": "bad"}`. `never` has no event. Last event type equals `executor.status.value`. |
| T6 | `test_root_failure_sequence` | integration | R3: a single failing root: `run_started, node_started, node_failed, failed` with seq 1..4. |
| T7 | `test_cycle_exact_sequence[run]` / `[yielding]` | integration | R3, the card's "cycle": `a -> b`, `b` uses `cycle_coroutine` with `child_node=a` (as `tests/test_node_status.py:185-202`), `a`'s coroutine returns at once. Log is exactly `run_started, node_started a, node_finished a, node_started b, node_finished b, node_started a, node_finished a, completed`; seq 1..8 with no gaps; the two `node_finished a` events carry each run's own runtime. |
| T8 | `test_hook_failure_is_node_failed` | integration | R3: a node whose `on_after_run` hook raises `RuntimeError("hook")`. That node has `node_started` then `node_failed` with `{"type": "RuntimeError", "message": "hook"}`, never `node_finished`; last event `failed`. |
| T9 | `test_parallel_siblings_per_node_order[run]` / `[yielding]` | integration | R3 ordering under concurrency: `root` with children `c0..c3` (delays 0.00-0.03 s). Without asserting sibling order: first event `run_started`, last `completed`, each child has exactly one `node_started` before exactly one `node_finished`, every child's `node_started` comes after `node_finished root`, and `seq` is `1..12` with no gaps or duplicates. |
| T10 | `test_user_stop_gives_cancelled_once[run]` / `[yielding]` | integration | R3 rule 1-2/P2: `root -> (stopper, slow)` where `stopper` calls `await executor.stop_tree()`, `slow` sleeps 0.05 s, and `slow` has a child that must not start. Last event is `cancelled`, exactly one terminal event, the child of `slow` has no `node_started`, status is `CANCELLED`. |
| T11 | `test_failed_after_stop_has_no_cancelled` | integration | R3 rule 2: as `tests/test_run_status.py:348` (`test_failed_beats_cancelled`): a node calls `stop_tree()` while a sibling later raises. Log contains that sibling's `node_failed`, ends with `failed`, contains no `cancelled`. |
| T12 | `test_stop_before_run_logs_only_cancelled[run]` / `[yielding]` | integration | R3 rule 3: `stop_tree()` then `drive()`. `kinds(executor) == [("cancelled", None)]`, `seq == 1`, clock called once. |
| T13 | `test_no_new_events_after_end` | integration | R3 rules 1 and 4: after a completed run, `stop_tree()` and a second `run()` leave `events` equal to the first read. |
| T14 | `test_no_roots_no_events[run]` / `[yielding]` | integration | R3 rule 5: `TreeExecutor(roots=[], clock=clock)` constructs, `drive()` raises `ValueError`, `events == []`, clock not called. |
| T15 | `test_events_returns_copies` | integration | R2: after a run, `got = executor.events; got.clear()` and `executor.events[k].data["runtime"] = -1.0` (on a `node_finished`) leave the next read unchanged (equal to a read taken before, and runtime still `>= 0`). `executor.events is not executor.events`. |
| T16 | `test_clock_failure_at_start` | integration | R5 row 1: a clock that raises `RuntimeError("clock")` on its first call. `drive()` raises `RuntimeError` (match `"clock"`) in both modes; `status is CREATED`, `events == []`, the root's `runs == 0` and its coroutine never ran (a `ran` list stays empty), and after `await asyncio.sleep(0)` no `__worker` task is alive (use `live_workers()` from `tests/test_run_status.py:48-54`). |
| T17 | `test_clock_failure_mid_run_does_not_hang[run]` / `[yielding]` | integration | R5 row 2: a chain `root -> a`, and a clock that works for call 1 and 2 then raises `RuntimeError("tick")` on call 3 (the `node_finished root` event) and works afterwards. The run returns within the `wait_for` timeout without raising; `executor.errors` contains the `RuntimeError`; `status is FAILED`; the third event is `node_finished root` with `at` equal to the second event's `at`; `a` has no `node_started`; last event `failed`; seq has no gaps. |
| T18 | `test_clock_failure_at_terminal_event` | integration | R5 row 3: one root that succeeds; clock raises only on the terminal read (call 4). Status `FAILED`, last event `failed` with `at` equal to the previous event's `at`, `root.status` is `DONE`. |
| T18b | `test_clock_failure_at_terminal_event_after_pre_run_stop` | integration | R5 row 3, empty log: `stop_tree()` before `run()` with a clock that always raises `RuntimeError("clock")`. `drive()` raises it in both modes; `events == []`, `errors == []`, status `CANCELLED`, no worker alive. |
| T19 | `test_clock_backwards_keeps_seq` | integration | R4: a clock that returns decreasing times. `at` values are exactly the clock's values in call order (decreasing) and `seq` is still `1..n`. |
| T20 | `test_non_utc_clock_gives_utc_at` | integration | R4: a clock returning times with `timezone(timedelta(hours=5))`. Every `at.tzinfo is timezone.utc` and denotes the same instant. |

The whole existing suite must also pass without edits.

Verification gates: `uv run pytest -q tests/`, `uv run ruff check .`, `uv run ruff format --check .`. Run them under `timeout`, for example `timeout 300 uv run pytest -q tests/`. No type checker is configured.

## Files

- Modify: `grafo/state.py`: the `Event` dataclass (R1); module docstring.
- Modify: `grafo/__init__.py`: import and export `Event` (P7).
- Modify: `grafo/executor.py`: `self._events` in `__init__`; the `events` property next to `status` (`executor.py:89-92`); one private append helper (name-mangled, like `__mark_running`) that reads `_now()`, applies R5's fallback, and appends; the emit points in `__worker` (`executor.py:177-230`), `run()` (`:288-317`), `yielding()` (`:319-362`) and `__mark_ended` (`:261-272`); the terminal "already appended" guard. Use the `# ? REASON:` comment style for the R5 fallback and the clock read before queuing roots.
- Modify: `docs/api-reference/executor.md`: a new `### events` section under Properties (after `### status`, line 111 area) listing the seven event types, their `node` / `data`, the ordering guarantees of R3, and that `stop_tree()` before `run()` logs only `cancelled`; the `clock` row (line 38) no longer says "nothing reads it yet": the event log stamps each event with it.
- Create: `tests/test_event_log.py` (T1-T20).

## Out of scope

- `pause_requested`, `paused`, `resumed` events and pause/resume: later cards of milestone `e0ae835d`.
- Serializing or persisting events (JSON, files, replay). No `to_dict()` in this card.
- Chunk-level events for yielding nodes (one event per yielded item).
- Events for worker scaling, node READY / queueing, or nodes discarded during a stop.
- Subscribing to events (callbacks, async iterators) and limiting the log size.
- A public `clock` / `now()` API and any change to `_now()` itself (card `25837feb`, done).
- Any change to `RunStatus`, `NodeStatus`, `status` or `runs` behaviour (cards `71dec6f8`, `79233229`, done), apart from R5's clock error, which is new and only reachable with a failing clock.
- Making `yielding()` append a terminal event when the consumer stops early.

## Handoff to planner

Three tasks are enough:
1. `Event` in `grafo/state.py`, the export, the `events` property returning copies, the empty log. Tests T1-T3.
2. The append helper and all seven emit points with the run-level rules (one terminal event, no `run_started` after a pre-run stop, nothing after the end) and the docs. Tests T4-T15, T19-T20.
3. R5: clock read before roots are queued, and the mid-run fallback that records the error and stops the tree. Tests T16-T18.

Follow the plan format in `writing-plans.md`.

Review Focus candidates, as input classes the tests do not fully cover:
- A yielding (async-generator) node in the tree: `node_finished` comes once, after all its chunks, not per chunk.
- A join node with two parents: exactly one `node_started`, after both parents' `node_finished`.
- A node that calls `stop_tree()` from its `on_after_run` hook: the node still gets `node_finished`, its children get no `node_started`, the log ends `cancelled`.
- An exception whose `str()` is empty (`ValueError()`): `node_failed` data `message == ""`, `type == "ValueError"`.
- Reading `executor.events` from inside a running node's coroutine: returns the events so far (ending with that node's `node_started`) and does not disturb the run.
