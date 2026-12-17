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

---

# Append-only event log (`Event`, `TreeExecutor.events`) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `executor.events` returns the ordered, gap-free, clock-stamped history of a run (`run_started`, `node_started`, `node_finished`, `node_failed`, `completed` / `failed` / `cancelled`), and the log is only ever appended to.

**Architecture:** A frozen `Event` dataclass lives in `grafo/state.py`. `TreeExecutor` keeps a private `_events` list and appends to it through three private helpers: `__stamp()` (one `_now()` call, plus the R5 fallback), `__append()` (synchronous, assigns `seq = len + 1`) and `__log()` (both). Workers append node events; `__mark_running()` appends `run_started`; `__mark_ended()` appends the terminal event once. The public `events` property returns copies.

**Tech Stack:** Python >= 3.10, standard library only (`dataclasses`, `datetime`, `typing`), `asyncio`, pytest + pytest-asyncio, ruff, `uv`.

**Spec:** `docs/superpowers/specs/feat-append-only-event-7134fe25.md` (prepended above; read both).

## Global Constraints

- P3: no new runtime dependency (`dependencies = []` in `pyproject.toml` stays empty). Only `dataclasses`, `datetime`, `typing` in `grafo/state.py`.
- P4: the API only grows. `run()` and `yielding()` keep their return types, and code that uses none of the new features behaves exactly as on 0.3.7. The whole existing suite passes **without edits**.
- P5: Python >= 3.10. `@dataclass(frozen=True, slots=True)` is fine; use `timezone.utc`, never `datetime.UTC`.
- P7: export every new public name from `grafo/__init__.py`. `__all__ == ["Chunk", "Event", "Node", "NodeStatus", "RunStatus", "TreeExecutor"]` (alphabetical).
- R4: exactly one `_now()` call per appended event; no other clock call during a run. `_now()` itself is not changed.
- Event `type` strings are lower-case, exactly: `run_started`, `node_started`, `node_finished`, `node_failed`, `completed`, `failed`, `cancelled`.
- Comment style for a non-obvious choice: `# ? REASON: ...`.
- Tests: sleeps at or below 0.2 s; every run is wrapped in `asyncio.wait_for(..., timeout=3.0)` (the `drive()` helper).
- Verification gates (run under `timeout`): `timeout 300 uv run pytest -q tests/`, `uv run ruff check .`, `uv run ruff format --check .`.
- Never use `pkill`/`killall`/pattern `kill`. Stop a stuck test with `timeout`.

## Review Focus

These are inputs the spec implies but its T1-T20 table does not exercise. Each one has a test in Task 2 (section "Review Focus" of `tests/test_event_log.py`):

1. A yielding (async-generator) node: exactly one `node_started` / `node_finished` pair for it, `node_finished` after all its chunks and before its child's `node_started`, not one event per chunk. -> `test_yielding_node_finishes_once`.
2. A join node with two parents: exactly one `node_started`, after **both** parents' `node_finished`. -> `test_join_node_starts_once_after_both_parents`.
3. A node that calls `stop_tree()` from its `on_after_run` hook: the node still gets `node_finished` (its run succeeded), its children get no `node_started`, the log ends `cancelled`. -> `test_stop_from_hook_finishes_node_and_cancels`.
4. An exception whose `str()` is empty (`ValueError()`): `node_failed` data is `{"type": "ValueError", "message": ""}`; nothing crashes on the empty message. -> `test_empty_exception_message`.
5. Reading `executor.events` from inside a running node's coroutine: returns the events so far, ending with that node's own `node_started`, and the run still completes normally. -> `test_events_read_inside_a_running_node`.

## File Structure

| File | Change | Responsibility |
|---|---|---|
| `grafo/state.py` | Modify | `Event` frozen dataclass; module docstring. (Task 1) |
| `grafo/__init__.py` | Modify | Import and export `Event`. (Task 1) |
| `grafo/executor.py` | Modify | `_events`, `events` property (Task 1); `_terminal_logged`, `__stamp` / `__append` / `__log`, the seven emit points (Task 2); R5 clock fallback and clock read before roots are queued (Task 3). |
| `docs/api-reference/executor.md` | Modify | `clock` row; new `### events` section (Task 2); bad-clock rule (Task 3). |
| `tests/test_event_log.py` | Create | T1-T3 (Task 1); T4-T15, T19-T20 and Review Focus (Task 2); T16-T18b (Task 3). |

Background the engineer needs:

- `TreeExecutor` (`grafo/executor.py`) runs nodes in worker tasks (`__worker`). Private methods use double-underscore name mangling (`self.__enqueue`, `self.__mark_running`). Keep that style for the new helpers.
- `_now()` (`executor.py:94-114`) reads the clock once and returns an aware UTC `datetime`, or raises `TypeError` / `ValueError`; an exception the clock itself raises propagates unchanged.
- `node.metadata.runtime` is set in `Node._run` / `Node._run_yielding` (`components.py:386-391`, `448-453`), before `on_after_run` runs, and nothing changes it afterwards. So at `node.status = DONE` it is this run's runtime.
- `tests/conftest.py` provides `create_node(name, coroutine, timeout=None, on_after_run=None, on_after_run_kwargs=None, kwargs=None)` (sets `node.kwargs = {"node": node, **kwargs}`) and `cycle_coroutine(node, child_node)`, which connects `node -> child_node` and removes `child_node`'s children (makes a cycle run once more).
- Tests import `conftest` directly (`from conftest import ...`), as the other test files do.

---

### Task 1: `Event`, its export, and the read-only `events` property

**Files:**
- Modify: `grafo/state.py:1-6` (docstring, imports) and end of file (new class)
- Modify: `grafo/__init__.py:3-5`
- Modify: `grafo/executor.py:5-13` (imports), `:61` (`__init__`), `:89-92` (after `status`)
- Create: `tests/test_event_log.py`

**Interfaces:**
- Consumes: nothing from other tasks.
- Produces:
  - `grafo.state.Event(seq: int, at: datetime, type: str, node: str | None = None, data: dict[str, Any] | None = None)`, frozen, slots; also `grafo.Event`.
  - `TreeExecutor._events: list[Event]` (private, the log itself; only ever appended to).
  - `TreeExecutor.events -> list[Event]` (property, no setter; returns a new list, each `data` a new dict or `None`).
  - In `tests/test_event_log.py`: `START = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)` and class `TickClock` (attribute `calls: int`; the n-th call, n from 0, returns `START + timedelta(seconds=n)`).

- [ ] **Step 1: Write the failing tests (T1-T3)**

Create `tests/test_event_log.py` with exactly this content:

```python
"""`TreeExecutor.events` is the append-only history of a run: when it
started, when each node started, finished or failed, and how the run ended."""

import dataclasses
from datetime import datetime, timedelta, timezone

import pytest

import grafo
import grafo.state
from grafo import Event, TreeExecutor

START = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)


class TickClock:
    """A fake clock: the n-th call (n from 0) returns START + n seconds."""

    def __init__(self) -> None:
        self.calls = 0

    def __call__(self) -> datetime:
        value = START + timedelta(seconds=self.calls)
        self.calls += 1
        return value


# --- Event and the events property (unit) -------------------------------------


def test_event_fields_and_frozen():
    event = Event(seq=1, at=START, type="run_started")
    assert event.node is None
    assert event.data is None
    assert [f.name for f in dataclasses.fields(Event)] == [
        "seq",
        "at",
        "type",
        "node",
        "data",
    ]
    with pytest.raises(dataclasses.FrozenInstanceError):
        event.seq = 2  # type: ignore[misc]
    assert event == Event(seq=1, at=START, type="run_started", node=None, data=None)
    assert event != Event(seq=2, at=START, type="run_started")


def test_event_exported_from_package():
    assert grafo.Event is grafo.state.Event
    assert "Event" in grafo.__all__
    assert grafo.__all__ == sorted(grafo.__all__)


def test_events_empty_and_read_only():
    clock = TickClock()
    executor = TreeExecutor(clock=clock)

    assert executor.events == []
    assert clock.calls == 0
    with pytest.raises(AttributeError):
        executor.events = []  # type: ignore[misc]
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `timeout 300 uv run pytest -q tests/test_event_log.py`
Expected: collection ERROR, `ImportError: cannot import name 'Event' from 'grafo'`.

- [ ] **Step 3: Add `Event` to `grafo/state.py`**

Replace lines 1-6 of `grafo/state.py`:

```python
"""Run-level and node-level state types for grafo.

A sibling card adds `Event` to this module.
"""

from enum import Enum
```

with:

```python
"""Run-level and node-level state types for grafo, and the `Event` entries
of a `TreeExecutor`'s event log."""

from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import Any
```

Then append at the end of the file (after `NodeStatus`, two blank lines before it):

```python
@dataclass(frozen=True, slots=True)
class Event:
    """
    One entry of a `TreeExecutor`'s append-only event log (`executor.events`).

    - seq: position in the log. The first event has 1; each next one adds 1.
    - at: aware UTC time from the executor's clock when the event was appended.
    - type: `"run_started"`, `"node_started"`, `"node_finished"`,
      `"node_failed"`, `"completed"`, `"failed"` or `"cancelled"`.
    - node: the node's uuid for node events; None for run events.
    - data: extra fields for the type, or None. `node_finished` has
      `{"runtime": float}`; `node_failed` has `{"type": str, "message": str}`.
    """

    seq: int
    at: datetime
    type: str
    node: str | None = None
    data: dict[str, Any] | None = None
```

- [ ] **Step 4: Export `Event` from `grafo/__init__.py`**

Replace the whole file with:

```python
from .components import Chunk, Node
from .executor import TreeExecutor
from .state import Event, NodeStatus, RunStatus

__all__ = ["Chunk", "Event", "Node", "NodeStatus", "RunStatus", "TreeExecutor"]
```

- [ ] **Step 5: Add `_events` and the `events` property to `grafo/executor.py`**

5a. Imports. Replace:

```python
from datetime import datetime, timezone
```

with:

```python
from dataclasses import replace
from datetime import datetime, timezone
```

and replace:

```python
from .state import NodeStatus, RunStatus
```

with:

```python
from .state import Event, NodeStatus, RunStatus
```

5b. In `__init__`, replace:

```python
        self._status: RunStatus = RunStatus.CREATED
```

with:

```python
        self._status: RunStatus = RunStatus.CREATED
        self._events: list[Event] = []
```

5c. Directly after the `status` property (after `return self._status`, before `def _now`), add:

```python
    @property
    def events(self) -> list[Event]:
        """
        The run's event log, oldest first. Read-only; each read returns a new
        list and new `data` dicts, so changing them does not change the log.
        Reading it never changes state and never calls the clock.
        """
        return [
            event if event.data is None else replace(event, data=dict(event.data))
            for event in self._events
        ]
```

- [ ] **Step 6: Run the tests to verify they pass**

Run: `timeout 300 uv run pytest -q tests/test_event_log.py`
Expected: `3 passed`.

- [ ] **Step 7: Run all gates**

Run: `timeout 300 uv run pytest -q tests/ && uv run ruff check . && uv run ruff format --check .`
Expected: all tests pass (the existing suite unchanged), `All checks passed!`, all files already formatted.

- [ ] **Step 8: Commit**

```bash
git add grafo/state.py grafo/__init__.py grafo/executor.py tests/test_event_log.py
git commit -m "feat: add the Event dataclass and the read-only TreeExecutor.events"
```

---

### Task 2: Append the seven event types during a run, and document them

**Files:**
- Modify: `grafo/executor.py` (`__init__`, new helpers after `_now`, `__worker`, `__mark_running`, `__mark_ended`)
- Modify: `docs/api-reference/executor.md:38` (`clock` row) and after the `### status` section (before `## Methods`)
- Modify: `tests/test_event_log.py` (imports, helpers, T4-T15, T19, T20, Review Focus tests)

**Interfaces:**
- Consumes (Task 1): `Event`, `TreeExecutor._events`, `TreeExecutor.events`, `START`, `TickClock`.
- Produces:
  - `TreeExecutor._terminal_logged: bool` (private; `True` once a terminal event is in the log).
  - `TreeExecutor.__stamp(self) -> datetime`: one `_now()` call. In this task it is just `return self._now()`; Task 3 adds the R5 fallback inside it.
  - `TreeExecutor.__append(self, at: datetime, kind: str, node: str | None = None, data: dict[str, Any] | None = None) -> None`: appends `Event(seq=len(self._events) + 1, ...)` synchronously.
  - `TreeExecutor.__log(self, kind: str, node: str | None = None, data: dict[str, Any] | None = None) -> None`: `self.__append(self.__stamp(), kind, node, data)`.
  - `TreeExecutor.__mark_running(self) -> None` appends `run_started` (Task 3 changes it to take `at`).
  - In `tests/test_event_log.py`: `MODES`, `make(...)`, `drive(executor, mode)`, `kinds(executor) -> list[tuple[str, str | None]]`.

- [ ] **Step 1: Replace the test file's import block and add the run helpers**

In `tests/test_event_log.py`, replace:

```python
import dataclasses
from datetime import datetime, timedelta, timezone

import pytest

import grafo
import grafo.state
from grafo import Event, TreeExecutor

START = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
```

with:

```python
import asyncio
import dataclasses
from datetime import datetime, timedelta, timezone

import pytest
from conftest import create_node, cycle_coroutine

import grafo
import grafo.state
from grafo import Event, Node, RunStatus, TreeExecutor

MODES = ["run", "yielding"]
START = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
```

Then, directly after the `TickClock` class (before the `# --- Event and the events property (unit)` comment), add:

```python
def make(
    name: str,
    ran: list[str],
    delay: float = 0.0,
    fail: bool = False,
    on_after_run=None,
) -> Node:
    """A node that records its name in `ran`, sleeps `delay`, then returns or raises."""

    async def coroutine(node: Node) -> str:
        ran.append(node.uuid)
        if delay:
            await asyncio.sleep(delay)
        if fail:
            raise ValueError(node.uuid)
        return node.uuid

    return create_node(name, coroutine, timeout=5, on_after_run=on_after_run)


async def drive(executor: TreeExecutor, mode: str) -> list:
    """Run the tree through `run()` or a full `yielding()` consumption."""
    if mode == "run":
        return await asyncio.wait_for(executor.run(), timeout=3.0)

    async def collect() -> list:
        return [item async for item in executor.yielding()]

    return await asyncio.wait_for(collect(), timeout=3.0)


def kinds(executor: TreeExecutor) -> list[tuple[str, str | None]]:
    return [(e.type, e.node) for e in executor.events]
```

- [ ] **Step 2: Write the failing run tests (T4-T15, T19, T20)**

Append to the end of `tests/test_event_log.py`:

```python
# --- What a run appends (integration) -----------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_chain_exact_sequence(mode):
    ran: list[str] = []
    root, a, b = make("root", ran), make("a", ran), make("b", ran)
    await root.connect(a)
    await a.connect(b)
    clock = TickClock()
    executor = TreeExecutor(roots=[root], clock=clock)

    await drive(executor, mode)

    events = executor.events
    assert kinds(executor) == [
        ("run_started", None),
        ("node_started", "root"),
        ("node_finished", "root"),
        ("node_started", "a"),
        ("node_finished", "a"),
        ("node_started", "b"),
        ("node_finished", "b"),
        ("completed", None),
    ]
    assert [e.seq for e in events] == list(range(1, 9))
    assert [e.at for e in events] == [START + timedelta(seconds=i) for i in range(8)]
    assert all(e.at.tzinfo is timezone.utc for e in events)
    assert clock.calls == 8
    by_uuid = {"root": root, "a": a, "b": b}
    for e in events:
        if e.type == "node_finished":
            assert e.data.keys() == {"runtime"}
            assert isinstance(e.data["runtime"], float)
            assert e.data["runtime"] >= 0
            assert e.data["runtime"] == by_uuid[e.node].metadata.runtime
        else:
            assert e.data is None


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_failing_tree_exact_sequence(mode):
    ran: list[str] = []
    root = make("root", ran)
    bad = make("bad", ran, fail=True)
    never = make("never", ran)
    await root.connect(bad)
    await bad.connect(never)
    executor = TreeExecutor(roots=[root], clock=TickClock())

    await drive(executor, mode)

    assert kinds(executor) == [
        ("run_started", None),
        ("node_started", "root"),
        ("node_finished", "root"),
        ("node_started", "bad"),
        ("node_failed", "bad"),
        ("failed", None),
    ]
    assert executor.events[4].data == {"type": "ValueError", "message": "bad"}
    assert executor.events[-1].type == executor.status.value
    assert "never" not in ran


@pytest.mark.asyncio
async def test_root_failure_sequence():
    executor = TreeExecutor(roots=[make("root", [], fail=True)], clock=TickClock())

    await drive(executor, "run")

    assert kinds(executor) == [
        ("run_started", None),
        ("node_started", "root"),
        ("node_failed", "root"),
        ("failed", None),
    ]
    assert [e.seq for e in executor.events] == [1, 2, 3, 4]


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_cycle_exact_sequence(mode):
    a_runtimes: list[float] = []

    async def ok(node: Node) -> str:
        return node.uuid

    async def record_runtime() -> None:
        a_runtimes.append(a.metadata.runtime)

    a = create_node("a", ok, timeout=5, on_after_run=record_runtime)
    b = create_node("b", cycle_coroutine, timeout=5, kwargs={"child_node": a})
    await a.connect(b)
    executor = TreeExecutor(roots=[a], clock=TickClock())

    await drive(executor, mode)

    assert kinds(executor) == [
        ("run_started", None),
        ("node_started", "a"),
        ("node_finished", "a"),
        ("node_started", "b"),
        ("node_finished", "b"),
        ("node_started", "a"),
        ("node_finished", "a"),
        ("completed", None),
    ]
    assert [e.seq for e in executor.events] == list(range(1, 9))
    a_finished = [
        e.data["runtime"]
        for e in executor.events
        if e.type == "node_finished" and e.node == "a"
    ]
    assert len(a_runtimes) == 2
    assert a_finished == a_runtimes


@pytest.mark.asyncio
async def test_hook_failure_is_node_failed():
    async def ok(node: Node) -> str:
        return node.uuid

    async def bad_hook() -> None:
        raise RuntimeError("hook")

    node = create_node("hooked", ok, timeout=5, on_after_run=bad_hook)
    executor = TreeExecutor(roots=[node], clock=TickClock())

    await drive(executor, "run")

    assert kinds(executor) == [
        ("run_started", None),
        ("node_started", "hooked"),
        ("node_failed", "hooked"),
        ("failed", None),
    ]
    assert executor.events[2].data == {"type": "RuntimeError", "message": "hook"}


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_parallel_siblings_per_node_order(mode):
    ran: list[str] = []
    root = make("root", ran)
    for i in range(4):
        await root.connect(make(f"c{i}", ran, delay=0.01 * i))
    executor = TreeExecutor(roots=[root], clock=TickClock())

    await drive(executor, mode)

    got = kinds(executor)
    assert got[0] == ("run_started", None)
    assert got[-1] == ("completed", None)
    assert [e.seq for e in executor.events] == list(range(1, 13))
    root_finished = got.index(("node_finished", "root"))
    for i in range(4):
        name = f"c{i}"
        assert got.count(("node_started", name)) == 1
        assert got.count(("node_finished", name)) == 1
        started = got.index(("node_started", name))
        assert root_finished < started < got.index(("node_finished", name))


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_user_stop_gives_cancelled_once(mode):
    ran: list[str] = []

    async def stopper(node: Node) -> str:
        await asyncio.sleep(0.02)  # slow must be running before the stop
        await executor.stop_tree()
        return node.uuid

    root = make("root", ran)
    slow = make("slow", ran, delay=0.1)
    await slow.connect(make("after_slow", ran))
    await root.connect(create_node("stopper", stopper, timeout=5))
    await root.connect(slow)
    executor = TreeExecutor(roots=[root], clock=TickClock())

    await drive(executor, mode)

    got = kinds(executor)
    terminal = [t for t, _ in got if t in ("completed", "failed", "cancelled")]
    assert terminal == ["cancelled"]
    assert got[-1] == ("cancelled", None)
    assert ("node_finished", "slow") in got
    assert ("node_started", "after_slow") not in got
    assert executor.status is RunStatus.CANCELLED


@pytest.mark.asyncio
async def test_failed_after_stop_has_no_cancelled():
    ran: list[str] = []

    async def stopper(node: Node) -> str:
        await asyncio.sleep(0.05)  # late_bad must be running before the stop
        await executor.stop_tree()
        return node.uuid

    root = make("root", ran)
    await root.connect(create_node("stopper", stopper, timeout=5))
    await root.connect(make("late_bad", ran, delay=0.15, fail=True))
    executor = TreeExecutor(roots=[root], clock=TickClock())

    await drive(executor, "run")

    got = kinds(executor)
    assert ("node_failed", "late_bad") in got
    assert got[-1] == ("failed", None)
    assert ("cancelled", None) not in got
    assert executor.status is RunStatus.FAILED


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_stop_before_run_logs_only_cancelled(mode):
    ran: list[str] = []
    root = make("root", ran)
    await root.connect(make("child", ran))
    clock = TickClock()
    executor = TreeExecutor(roots=[root], clock=clock)

    await executor.stop_tree()
    assert executor.events == []
    await drive(executor, mode)

    assert kinds(executor) == [("cancelled", None)]
    assert executor.events[0].seq == 1
    assert clock.calls == 1
    assert ran == []


@pytest.mark.asyncio
async def test_no_new_events_after_end():
    clock = TickClock()
    executor = TreeExecutor(roots=[make("root", [])], clock=clock)
    await drive(executor, "run")
    first = executor.events
    calls = clock.calls

    await executor.stop_tree()
    await drive(executor, "run")

    assert executor.events == first
    assert clock.calls == calls


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_no_roots_no_events(mode):
    clock = TickClock()
    executor = TreeExecutor(roots=[], clock=clock)

    with pytest.raises(ValueError):
        await drive(executor, mode)

    assert executor.events == []
    assert clock.calls == 0


@pytest.mark.asyncio
async def test_events_returns_copies():
    root = make("root", [])
    executor = TreeExecutor(roots=[root], clock=TickClock())
    await drive(executor, "run")
    before = executor.events

    got = executor.events
    got.clear()
    finished = next(
        k for k, e in enumerate(executor.events) if e.type == "node_finished"
    )
    executor.events[finished].data["runtime"] = -1.0

    assert executor.events == before
    assert executor.events[finished].data["runtime"] >= 0
    assert executor.events is not executor.events


@pytest.mark.asyncio
async def test_clock_backwards_keeps_seq():
    values = [START - timedelta(seconds=i) for i in range(10)]
    calls = iter(values)
    executor = TreeExecutor(roots=[make("root", [])], clock=lambda: next(calls))

    await drive(executor, "run")

    events = executor.events
    assert [e.at for e in events] == values[: len(events)]
    assert [e.seq for e in events] == list(range(1, len(events) + 1))
    assert len(events) == 4


@pytest.mark.asyncio
async def test_non_utc_clock_gives_utc_at():
    plus_five = timezone(timedelta(hours=5))
    local = datetime(2026, 1, 2, 8, 4, 5, tzinfo=plus_five)
    executor = TreeExecutor(roots=[make("root", [])], clock=lambda: local)

    await drive(executor, "run")

    assert len(executor.events) == 4
    for e in executor.events:
        assert e.at.tzinfo is timezone.utc
        assert e.at == local
        assert e.at == START
```

- [ ] **Step 3: Write the Review Focus tests**

Append to the end of `tests/test_event_log.py`:

```python
# --- Review Focus: inputs the spec implies -----------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_yielding_node_finishes_once(mode):
    async def produce(node: Node):
        for i in range(3):
            await asyncio.sleep(0.01)
            yield f"{node.uuid} {i}"

    gen = create_node("gen", produce, timeout=5)
    after = make("after", [])
    await gen.connect(after)
    executor = TreeExecutor(roots=[gen], clock=TickClock())

    await drive(executor, mode)

    assert kinds(executor) == [
        ("run_started", None),
        ("node_started", "gen"),
        ("node_finished", "gen"),
        ("node_started", "after"),
        ("node_finished", "after"),
        ("completed", None),
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_join_node_starts_once_after_both_parents(mode):
    ran: list[str] = []
    root = make("root", ran)
    left = make("left", ran, delay=0.01)
    right = make("right", ran, delay=0.03)
    join = make("join", ran)
    await root.connect(left)
    await root.connect(right)
    await left.connect(join)
    await right.connect(join)
    executor = TreeExecutor(roots=[root], clock=TickClock())

    await drive(executor, mode)

    got = kinds(executor)
    assert got.count(("node_started", "join")) == 1
    started = got.index(("node_started", "join"))
    assert got.index(("node_finished", "left")) < started
    assert got.index(("node_finished", "right")) < started
    assert got[-1] == ("completed", None)


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_stop_from_hook_finishes_node_and_cancels(mode):
    async def stop_hook() -> None:
        await executor.stop_tree()

    ran: list[str] = []
    root = make("root", ran, on_after_run=stop_hook)
    await root.connect(make("child", ran))
    executor = TreeExecutor(roots=[root], clock=TickClock())

    await drive(executor, mode)

    assert kinds(executor) == [
        ("run_started", None),
        ("node_started", "root"),
        ("node_finished", "root"),
        ("cancelled", None),
    ]
    assert ran == ["root"]


@pytest.mark.asyncio
async def test_empty_exception_message():
    async def blank(node: Node) -> None:
        raise ValueError()

    executor = TreeExecutor(
        roots=[create_node("blank", blank, timeout=5)], clock=TickClock()
    )

    await drive(executor, "run")

    failed = [e for e in executor.events if e.type == "node_failed"]
    assert len(failed) == 1
    assert failed[0].data == {"type": "ValueError", "message": ""}


@pytest.mark.asyncio
async def test_events_read_inside_a_running_node():
    seen: list[list[tuple[str, str | None]]] = []

    async def peek(node: Node) -> str:
        seen.append(kinds(executor))
        return node.uuid

    root = make("root", [])
    await root.connect(create_node("peek", peek, timeout=5))
    executor = TreeExecutor(roots=[root], clock=TickClock())

    await drive(executor, "run")

    assert seen == [
        [
            ("run_started", None),
            ("node_started", "root"),
            ("node_finished", "root"),
            ("node_started", "peek"),
        ]
    ]
    assert kinds(executor)[-1] == ("completed", None)
    assert len(executor.events) == 6
```

- [ ] **Step 4: Run the tests to verify they fail**

Run: `timeout 300 uv run pytest -q tests/test_event_log.py`
Expected: T1-T3 still pass; `test_no_roots_no_events[run]` / `[yielding]` and `test_no_new_events_after_end` pass already (they assert an empty or unchanged log, which an always-empty log satisfies; they pin behaviour for Steps 5-7); every other new test FAILS because `executor.events` is still `[]`, for example `assert [] == [('run_started', None), ...]` (or `StopIteration` in `test_events_returns_copies`, which finds no `node_finished`).

- [ ] **Step 5: Add the append helpers to `grafo/executor.py`**

5a. Imports. Replace:

```python
from typing import Generic, TypeVar
```

with:

```python
from typing import Any, Generic, TypeVar
```

5b. In `__init__`, replace:

```python
        self._events: list[Event] = []
```

with:

```python
        self._events: list[Event] = []
        self._terminal_logged = False  # ? REASON: one terminal event per executor
```

5c. Directly after `_now()` (after its `return result.astimezone(timezone.utc)`, before `def __branch_depth_first_search`), add:

<!-- fmt:off -->
```python
    def __stamp(self) -> datetime:
        """Reads the clock once for one event."""
        return self._now()

    def __append(
        self,
        at: datetime,
        kind: str,
        node: str | None = None,
        data: dict[str, Any] | None = None,
    ) -> None:
        """Appends one event. Synchronous, so seq never has a gap or a duplicate."""
        self._events.append(
            Event(seq=len(self._events) + 1, at=at, type=kind, node=node, data=data)
        )

    def __log(
        self, kind: str, node: str | None = None, data: dict[str, Any] | None = None
    ) -> None:
        """Reads the clock and appends one event."""
        self.__append(self.__stamp(), kind, node, data)
```
<!-- fmt:on -->

- [ ] **Step 6: Append the node events in `__worker`**

6a. `node_started`. Replace:

```python
            node.runs += 1
            try:
                # Run the node
```

with:

```python
            node.runs += 1
            try:
                self.__log("node_started", node.uuid)
                # Run the node
```

(Inside the `try`, so the `finally` that decrements `_busy` and calls `task_done()` always runs.)

6b. `node_finished`, before any child is queued. Replace:

```python
                node.status = NodeStatus.DONE
```

with:

<!-- fmt:off -->
```python
                node.status = NodeStatus.DONE
                self.__log(
                    "node_finished", node.uuid, {"runtime": node.metadata.runtime}
                )
```
<!-- fmt:on -->

6c. `node_failed`. Replace:

```python
                node.status = NodeStatus.FAILED
```

with:

```python
                node.status = NodeStatus.FAILED
                self.__log(
                    "node_failed",
                    node.uuid,
                    {"type": type(e).__name__, "message": str(e)},
                )
```

- [ ] **Step 7: Append `run_started` and the terminal event**

7a. Replace the whole `__mark_running` method:

```python
    def __mark_running(self):
        """CREATED -> RUNNING. A run stopped before it started stays CANCELLED."""
        if self._status is RunStatus.CREATED:
            self._status = RunStatus.RUNNING
```

with:

```python
    def __mark_running(self):
        """
        CREATED -> RUNNING, and appends `run_started`. A run stopped before it
        started stays CANCELLED and appends nothing.
        """
        if self._status is RunStatus.CREATED:
            at = self.__stamp()
            self._status = RunStatus.RUNNING
            self.__append(at, "run_started")
```

(`run()` / `yielding()` already raise `ValueError` at `min(levels)` for an empty tree before they reach `__mark_running`, so a tree without roots never calls the clock, R3 rule 5.)

7b. In `__mark_ended`, replace:

```python
        if self._status not in (RunStatus.RUNNING, RunStatus.CANCELLED):
            return
        if self._errors:
            self._status = RunStatus.FAILED
        elif self._status is RunStatus.RUNNING:
            self._status = RunStatus.COMPLETED
```

with:

```python
        if self._terminal_logged:
            return
        if self._status not in (RunStatus.RUNNING, RunStatus.CANCELLED):
            return
        at = self.__stamp()  # ? REASON: before the decision, so a clock error FAILs
        if self._errors:
            self._status = RunStatus.FAILED
        elif self._status is RunStatus.RUNNING:
            self._status = RunStatus.COMPLETED
        self._terminal_logged = True
        self.__append(at, self._status.value)
```

(`_terminal_logged` matters for an executor that ended `CANCELLED`: without it a second `run()` would pass the status check again and append a second `cancelled`.)

- [ ] **Step 8: Run the tests to verify they pass**

Run: `timeout 300 uv run pytest -q tests/test_event_log.py`
Expected: all pass (`32 passed`). The whole suite is now 145 tests.

- [ ] **Step 9: Document the event log in `docs/api-reference/executor.md`**

9a. Replace the `clock` row (line 38):

```markdown
| `clock` | `Optional[Callable[[], datetime]]` | `None` | Source of wall-clock time, called with no arguments. `None` uses `datetime.now(timezone.utc)`. It must return a timezone-aware `datetime`, which the executor converts to UTC; a naive one raises `ValueError` and a non-`datetime` raises `TypeError` when time is read. In this version nothing reads it yet; the event log will. |
```

with:

```markdown
| `clock` | `Optional[Callable[[], datetime]]` | `None` | Source of wall-clock time, called with no arguments. `None` uses `datetime.now(timezone.utc)`. It must return a timezone-aware `datetime`, which the executor converts to UTC; a naive one raises `ValueError` and a non-`datetime` raises `TypeError` when time is read. The event log (`events`) stamps each event with it: one call per event, and no other call. |
```

9b. Directly before the line `## Methods`, insert (keep one blank line before `## Methods`):

````markdown
### events

```python
@property
def events(self) -> list[Event]:
    """The run's event log, oldest first. Read-only."""
```

`Event` is a frozen dataclass, importable as `from grafo import Event`:

| Field | Type | Meaning |
|---|---|---|
| `seq` | `int` | Position in the log: 1 for the first event, then 2, 3, ... with no gap. |
| `at` | `datetime` | Aware UTC time from the executor's `clock` when the event was appended. |
| `type` | `str` | The event type (below). |
| `node` | `str \| None` | The node's `uuid` for node events; `None` for run events. |
| `data` | `dict \| None` | Extra fields for the type; `None` when the type has none. |

Event types:

| `type` | `node` | `data` | Appended when |
|---|---|---|---|
| `"run_started"` | `None` | `None` | The run starts (`CREATED` -> `RUNNING`). For `yielding()`, on the first iteration. |
| `"node_started"` | uuid | `None` | A worker starts a node. Once per run of the node, so a node re-run in a cycle gets one per run. |
| `"node_finished"` | uuid | `{"runtime": float}` | The node's run, including its `on_after_run` hook, returned. `runtime` is this run's seconds (`node.metadata.runtime`). |
| `"node_failed"` | uuid | `{"type": str, "message": str}` | The node's run raised: `type` is the exception class name, `message` is `str(exception)`. |
| `"completed"` / `"failed"` / `"cancelled"` | `None` | `None` | The run ended; the type is `executor.status.value`. |

Rules:

- The log is append-only. Each read returns a new list (and new `data` dicts), so changing it does not change the log. Reading it never calls the clock.
- `run_started` is first and the terminal event is last. There is at most one terminal event per executor, and nothing is appended after it: `stop_tree()` after the end, or a second `run()`, appends nothing.
- `stop_tree()` appends nothing by itself; `cancelled` is appended when the run ends. If a running node then raises, the log ends `node_failed`, `failed`, with no `cancelled`.
- `stop_tree()` before `run()`: no `run_started` and no node runs, so the log is exactly `[cancelled]`.
- For each node run, `node_started` comes before its `node_finished` or `node_failed`. A child's `node_started` comes after its parent's `node_finished`. Nodes that run at the same time can interleave in any order.
- A `yielding()` consumer that stops iterating early gets no terminal event, as for `status`.
- `at` is never sorted or adjusted: a clock that goes backwards gives decreasing `at` values, and `seq` still increases.

**Example:**
```python
await executor.run()

for event in executor.events:
    print(event.seq, event.at.isoformat(), event.type, event.node or "")
```
````

- [ ] **Step 10: Run all gates**

Run: `timeout 300 uv run pytest -q tests/ && uv run ruff check . && uv run ruff format --check .`
Expected: all tests pass (existing suite unchanged), `All checks passed!`, all files already formatted. If `ruff format --check` reports `tests/test_event_log.py`, run `uv run ruff format tests/test_event_log.py` and re-run the gates.

- [ ] **Step 11: Commit**

```bash
git add grafo/executor.py docs/api-reference/executor.md tests/test_event_log.py
git commit -m "feat: append run and node events to TreeExecutor.events"
```

---

### Task 3: A bad clock during a run (R5)

**Files:**
- Modify: `grafo/executor.py` (`__stamp`, `__mark_running`, the start of `run()` and of `yielding()`)
- Modify: `docs/api-reference/executor.md` (one more rule in the `### events` section)
- Modify: `tests/test_event_log.py` (`FailingClock`, `live_workers`, T16-T18b)

**Interfaces:**
- Consumes (Task 2): `__stamp()`, `__append()`, `__log()`, `_terminal_logged`, `make`, `drive`, `kinds`, `MODES`, `START`.
- Produces:
  - `TreeExecutor.__stamp(self) -> datetime` with the R5 fallback: if `_now()` raises and the log is not empty, append the exception to `self._errors`, log it, `self._stop.set()`, return `self._events[-1].at`; if the log is empty, re-raise unchanged.
  - `TreeExecutor.__mark_running(self, at: datetime | None) -> None` (now takes the time read earlier).
  - In `tests/test_event_log.py`: class `FailingClock(fail_on: tuple[int, ...] = (), always: bool = False)` and `live_workers() -> list[asyncio.Task]`.

- [ ] **Step 1: Add the failing-clock helpers to the test file**

In `tests/test_event_log.py`, directly after the `TickClock` class (before `def make(`), add:

```python
class FailingClock:
    """Like TickClock, but raises RuntimeError("clock") on the call numbers in
    `fail_on` (1-based), or on every call with `always=True`."""

    def __init__(self, fail_on: tuple[int, ...] = (), always: bool = False) -> None:
        self.calls = 0
        self.fail_on = fail_on
        self.always = always

    def __call__(self) -> datetime:
        self.calls += 1
        if self.always or self.calls in self.fail_on:
            raise RuntimeError("clock")
        return START + timedelta(seconds=self.calls - 1)
```

and directly after the `drive` function (before `def kinds(`), add:

```python
def live_workers() -> list[asyncio.Task]:
    """Worker tasks that have not exited yet, tracked or popped."""
    return [
        task
        for task in asyncio.all_tasks()
        if "__worker" in task.get_coro().__qualname__ and not task.done()
    ]
```

- [ ] **Step 2: Write the failing tests (T16, T17, T18, T18b)**

Append to the end of `tests/test_event_log.py`:

```python
# --- A bad clock during a run (integration) ----------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_clock_failure_at_start(mode):
    ran: list[str] = []
    root = make("root", ran)
    executor = TreeExecutor(roots=[root], clock=FailingClock(always=True))

    with pytest.raises(RuntimeError, match="clock"):
        await drive(executor, mode)
    await asyncio.sleep(0)

    assert executor.status is RunStatus.CREATED
    assert executor.events == []
    assert executor.errors == []
    assert root.status.value == "pending"
    assert root.runs == 0
    assert ran == []
    assert live_workers() == []


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_clock_failure_mid_run_does_not_hang(mode):
    ran: list[str] = []
    root, a = make("root", ran), make("a", ran)
    await root.connect(a)
    executor = TreeExecutor(roots=[root], clock=FailingClock(fail_on=(3,)))

    await drive(executor, mode)

    events = executor.events
    assert len(executor.errors) == 1
    assert isinstance(executor.errors[0], RuntimeError)
    assert executor.status is RunStatus.FAILED
    assert kinds(executor) == [
        ("run_started", None),
        ("node_started", "root"),
        ("node_finished", "root"),
        ("failed", None),
    ]
    assert events[2].at == events[1].at
    assert [e.seq for e in events] == [1, 2, 3, 4]
    assert root.status.value == "done"
    assert ran == ["root"]


@pytest.mark.asyncio
async def test_clock_failure_at_terminal_event():
    root = make("root", [])
    executor = TreeExecutor(roots=[root], clock=FailingClock(fail_on=(4,)))

    await drive(executor, "run")

    events = executor.events
    assert executor.status is RunStatus.FAILED
    assert len(executor.errors) == 1
    assert [e.type for e in events] == [
        "run_started",
        "node_started",
        "node_finished",
        "failed",
    ]
    assert events[-1].at == events[-2].at
    assert root.status.value == "done"


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_clock_failure_at_terminal_event_after_pre_run_stop(mode):
    executor = TreeExecutor(roots=[make("root", [])], clock=FailingClock(always=True))
    await executor.stop_tree()

    with pytest.raises(RuntimeError, match="clock"):
        await drive(executor, mode)
    await asyncio.sleep(0)

    assert executor.events == []
    assert executor.errors == []
    assert executor.status is RunStatus.CANCELLED
    assert live_workers() == []
```

- [ ] **Step 3: Run the tests to verify they fail**

Run: `timeout 300 uv run pytest -q tests/test_event_log.py -k clock_failure`
Expected:
- `test_clock_failure_at_start[run]` / `[yielding]` FAIL: the `RuntimeError` is raised, but only after the root was queued and workers were created, so a worker ran the root (and its `node_started` read failed too): `AssertionError: assert 'failed' == 'pending'`.
- `test_clock_failure_mid_run_does_not_hang[run]` / `[yielding]` FAIL: the clock error escapes `node_finished` into the worker's `except`, so `kinds(executor)` shows `("node_failed", "root")` instead of `("node_finished", "root")`.
- `test_clock_failure_at_terminal_event` FAILS with `RuntimeError: clock` raised out of `run()`.
- `test_clock_failure_at_terminal_event_after_pre_run_stop[run]` / `[yielding]` already PASS (with an empty log the error already propagates). They pin that behaviour for Step 4.

- [ ] **Step 4: Add the R5 fallback to `__stamp`**

Replace:

<!-- fmt:off -->
```python
    def __stamp(self) -> datetime:
        """Reads the clock once for one event."""
        return self._now()
```
<!-- fmt:on -->

with:

<!-- fmt:off -->
```python
    def __stamp(self) -> datetime:
        """
        Reads the clock once for one event. If the clock fails and the log
        already has an event, the error is recorded and the tree stops like a
        node failure, and the previous event's time is used. With an empty log
        there is no previous time, so the error propagates.
        """
        try:
            return self._now()
        except Exception as e:
            if not self._events:
                raise
            # ? REASON: a worker killed here would never consume its stop
            # sentinel and queue.join() would wait forever. Record the error and
            # stop the tree like a node failure instead.
            self._errors.append(e)
            logger.error(f"Clock failed: {e}", exc_info=True)
            self._stop.set()
            return self._events[-1].at
```
<!-- fmt:on -->

(Do not add a `# noqa: BLE001` here: ruff reports it as an unused `noqa` (RUF100).)

- [ ] **Step 5: Read the clock before roots are queued**

5a. Replace the whole `__mark_running` method from Task 2:

```python
    def __mark_running(self):
        """
        CREATED -> RUNNING, and appends `run_started`. A run stopped before it
        started stays CANCELLED and appends nothing.
        """
        if self._status is RunStatus.CREATED:
            at = self.__stamp()
            self._status = RunStatus.RUNNING
            self.__append(at, "run_started")
```

with:

```python
    def __mark_running(self, at: datetime | None):
        """
        CREATED -> RUNNING, and appends `run_started` stamped `at`. A run
        stopped before it started stays CANCELLED and appends nothing.
        """
        if self._status is RunStatus.CREATED:
            self._status = RunStatus.RUNNING
            self.__append(at, "run_started")
```

5b. The same block appears twice, at the start of `run()` and at the start of `yielding()`. Replace **both** occurrences of:

```python
        levels = []
        for root in self._roots:
            levels.append(root.metadata.level)
            self.__enqueue(root)
        base_level = min(levels)

        await self.__set_initial_workers()

        if len(self._workers) == 0:
            raise ValueError("No workers were created.")
        self.__mark_running()
```

with:

```python
        levels = []
        for root in self._roots:
            levels.append(root.metadata.level)
        base_level = min(levels)

        # ? REASON: read the clock before any root is queued or any worker
        # exists, so a failing clock leaves the executor untouched.
        started_at = self.__stamp() if self._status is RunStatus.CREATED else None
        for root in self._roots:
            self.__enqueue(root)

        await self.__set_initial_workers()

        if len(self._workers) == 0:
            raise ValueError("No workers were created.")
        self.__mark_running(started_at)
```

(The log is empty when `run_started` is stamped, so `__stamp` re-raises a clock error unchanged here. `min(levels)` still raises first for an empty tree, so the clock is not called. `__set_initial_workers` never suspends, so nothing can change `status` between the read and `__mark_running`.)

- [ ] **Step 6: Run the tests to verify they pass**

Run: `timeout 300 uv run pytest -q tests/test_event_log.py`
Expected: all pass (`39 passed`). The whole suite is now 152 tests.

- [ ] **Step 7: Document the bad-clock rule**

In `docs/api-reference/executor.md`, in the `### events` "Rules:" list, after the line that starts with `` - `at` is never sorted or adjusted``, add:

```markdown
- A clock that raises (or returns a naive or non-`datetime` value) when the run starts: the error propagates out of `run()` (or the first iteration of `yielding()`) and nothing changes: `status` stays `CREATED`, `events` stays empty, no node runs. Later in the run: the error is added to `executor.errors`, the tree stops as for a node failure, the event is still appended with the previous event's `at`, and the run ends `failed`.
```

- [ ] **Step 8: Run all gates**

Run: `timeout 300 uv run pytest -q tests/ && uv run ruff check . && uv run ruff format --check .`
Expected: all tests pass (the existing suite unchanged, 152 in total), `All checks passed!`, all files already formatted.

- [ ] **Step 9: Commit**

```bash
git add grafo/executor.py docs/api-reference/executor.md tests/test_event_log.py
git commit -m "feat: keep a run alive when the clock fails mid-run"
```

---

## Self-review (planner)

**Spec coverage:**
- R1 (`Event` fields/order/defaults, frozen, equality, export, alphabetical `__all__`, docstring, no new dependency): Task 1, T1-T2.
- R2 (read-only property, empty initially, copies of list and `data`, no clock call on read, append-only, `seq` = `1..n`): Task 1 (property, T3) and Task 2 (T15; `seq` checked in T4-T7, T9, T19).
- R3 (seven types and their emit points; rules 1-7; ordering guarantees): Task 2. Rule 1 / 4 -> T10, T13; rule 2 -> T11; rule 3 -> T12; rule 5 -> T14; rule 6 is unchanged behaviour (no code); rule 7 -> covered by the existing `test_unreached_join_stays_pending` plus the `__mark_ended` decision, unchanged. Ordering -> T4, T7, T9, Review Focus 1-2.
- R4 (one clock call per event, UTC, no sorting): T4 (`clock.calls == 8`), T12 (`== 1`), T13, T14 (`== 0`), T19, T20.
- R5 (bad clock at start, mid-run, at the terminal event, terminal with empty log): Task 3, T16, T17, T18, T18b.
- R6 (nothing else changes): the "whole suite" gate in every task.
- Files section: `state.py`, `__init__.py`, `executor.py`, `docs/api-reference/executor.md` (clock row, events section), `tests/test_event_log.py` -- all covered.

**Placeholder scan:** no TBD/TODO; every code step has the full code.

**Type consistency:** `__stamp() -> datetime`, `__append(at, kind, node=None, data=None)`, `__log(kind, node=None, data=None)`, `__mark_running()` (Task 2) -> `__mark_running(at)` (Task 3, all call sites changed in the same step), `_terminal_logged`, `TickClock.calls`, `FailingClock(fail_on: tuple[int, ...], always: bool)`, `kinds()`, `drive()`, `make()`, `live_workers()` -- names match across tasks.

**Verified:** the plan's code was run in scratch copies of the repository. End of Task 2: `145 passed` (113 existing + 32 new), and the Task 3 tests fail as Step 3 of Task 3 says (5 failed, 2 passed). End of Task 3: `152 passed`, the 39 new tests pass three times in a row (about 0.7 s), and `ruff check` / `ruff format --check` are clean.
<!-- task-pipeline: validated -->
