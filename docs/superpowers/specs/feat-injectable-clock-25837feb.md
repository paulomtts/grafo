# Spec: injectable clock and `perf_counter` runtime

- Card: `25837feb-d90b-45bf-bf6c-909efb38d185` ("feat: injectable clock and perf_counter runtime"). Blocked by `79233229` ("feat: node status and run count"), which is done: commits `8cb2551`, `7ced8ba`.
- Parent card: `bafb2eb7-0fa7-4655-9995-a69105d7d286` ("Run status and event log"). Grandparent: `e0ae835d` ("Durable runs").
- The parent has **no design spec file** in this repository. Its constraints live in the parent card's description. The sibling spec `docs/superpowers/specs/feat-runstatus-and-ex-71dec6f8.md` numbers them P1-P7 at its lines 5-12, and `docs/superpowers/specs/feat-node-status-and-79233229.md` reuses those numbers at its lines 6-12. This spec cites them the same way:
  - **P3** (`feat-runstatus-and-ex-71dec6f8.md` line 8): no new runtime dependency (`dependencies = []`).
  - **P4** (line 9): the API only grows. `run()` and `yielding()` keep their return types, and code that uses none of the new features behaves exactly as on 0.3.7.
  - **P5** (line 10): Python >= 3.10.
  - **P7** (line 12): export every new public name from `grafo/__init__.py`.
- The two sibling specs assign this work to this card: `feat-runstatus-and-ex-71dec6f8.md` line 127 and `feat-node-status-and-79233229.md` line 145 ("The injectable clock and the `perf_counter` runtime (`metadata.runtime`): sibling card `25837feb`").
- Kind: new feature, additive. The card's line numbers for `components.py` are stale. The current sites are given below.

## Goal

A `TreeExecutor` can be given a clock, so a later card (the event log, `7134fe25`) can stamp events with times a test controls. The executor reads wall-clock time through exactly one place, and that place always gives an aware UTC `datetime`. Separately, node runtimes are measured with a monotonic, high-resolution counter instead of the wall clock, so a wall-clock jump can no longer make `metadata.runtime` wrong or negative.

## Required behaviour

### R1: the `clock` constructor argument

- `TreeExecutor.__init__` (`grafo/executor.py:31-36`) gets one new parameter, `clock: Callable[[], datetime] | None = None`, added **last**, after `roots`. The positions of `uuid`, `description` and `roots` do not change (P4).
- `clock=None` (the default) means the executor uses `datetime.now(timezone.utc)`.
- Any other value is stored as given. The constructor does not call it and does not check it. A wrong clock is reported when time is read (R2), not at construction.
- Use `datetime.timezone.utc`, not `datetime.UTC`, which needs Python 3.11 (P5). Only the standard library is used (P3).
- No new public name. `Callable` comes from `collections.abc` (already imported in `components.py`; `executor.py` imports only `AsyncGenerator` from it today, line 5). `grafo/__init__.py` and `grafo.__all__` do not change (P7 does not apply: nothing new is public except the parameter).

### R2: the single time-reading helper `_now()`

- `TreeExecutor` gets one private method, `_now(self) -> datetime`. It is the **only** place in the executor that reads wall-clock time. No other method in `executor.py` may call `datetime.now`, `datetime.utcnow`, `time.time` or the clock directly. (Elapsed-time measurements with `time.perf_counter` are not wall-clock reads; see R4.)
- `_now()` calls the clock once, with no arguments, and then:
  1. If the result is not a `datetime.datetime` instance, it raises `TypeError`. The message names the type that the clock returned. (Decision of this spec: the card does not mention this case, but returning a `date`, a float timestamp or `None` must not pass silently into event timestamps.)
  2. If the result is naive, it raises `ValueError`. "Naive" uses the Python definition: `tzinfo is None`, **or** `utcoffset()` returns `None`. The message says that the clock must return a timezone-aware datetime.
  3. Otherwise it returns `result.astimezone(timezone.utc)`. The returned value has `tzinfo is timezone.utc` and denotes the same instant as the clock's result. An aware value that is already UTC comes back equal (`==`) to the input.
- An exception that the clock itself raises propagates out of `_now()` unchanged (not wrapped).
- `_now()` has no side effects on the executor: it does not change `status`, `errors` or any node.
- In this card **nothing calls `_now()`** during `run()` or `yielding()`. The event log (sibling card `7134fe25`) is its first caller. So a bad clock does not break a run in this card, and the tests call `_now()` directly.

### R3: node runtime uses `time.perf_counter()`

- In `grafo/components.py`, the four `time.time()` calls that measure node runtime become `time.perf_counter()`:
  - `Node._run`: `start_time` at line 379, `end_time` at line 388 (`Metadata` at 389-391).
  - `Node._run_yielding`: `start_time` at line 399, `end_time` at line 450 (`Metadata` at 451-453).
- The two `time.monotonic()` calls at lines 403 and 419 are the `_run_yielding` timeout deadline. They do not change.
- `Metadata.runtime` (`grafo/_internal/dataclasses.py:9`) keeps its type and meaning: a `float`, the elapsed seconds from the start of the node's run to its end, including a run that raised. Only the clock that measures it changes. `metadata.level` is unchanged.
- `import time` stays in `components.py`.

### R4: the executor's "complete in N seconds" log lines

- `run()` (`executor.py:277`, `284`) and `yielding()` (`executor.py:312`, `330`) measure elapsed time with `time.time()` for one log line each. They become `time.perf_counter()`, for the same reason as R3. They are durations, not timestamps, so they do **not** go through `_now()`. The log text and format (`{:.2f} seconds`) do not change.
- After this change `executor.py` has no `time.time()` call. `import time` stays.

### R5: nothing else changes

- Return values of `run()` and `yielding()`, the order of yielded items, `executor.errors`, `executor.status`, node `status` / `runs`, worker scaling and log text are unchanged (P4). The whole existing suite passes without edits.

### Error paths

| Condition | Result |
|---|---|
| `clock` returns a naive `datetime` (`datetime(2026, 1, 1)`) | `_now()` raises `ValueError`. |
| `clock` returns a `datetime` whose `tzinfo.utcoffset()` returns `None` | `_now()` raises `ValueError` (same as naive). |
| `clock` returns a non-`datetime` (`date`, `float`, `None`, `str`) | `_now()` raises `TypeError`. |
| `clock` itself raises (for example `RuntimeError`) | That exception propagates from `_now()` unchanged. |
| `clock` is not callable (for example a `datetime` passed by mistake) | Construction succeeds; `_now()` raises the `TypeError` that calling a non-callable raises. |
| Any of the above during `run()` / `yielding()` | Not reachable in this card: nothing calls `_now()` during a run. |
| The wall clock jumps backwards during a node run | `metadata.runtime` is still the true elapsed time, `>= 0` (`perf_counter` is monotonic). |
| A node raises or times out | `metadata.runtime` is still set, as today (the `finally` blocks). |

## Tests

One new test file: `tests/test_clock.py`, with a module docstring like `tests/test_node_status.py`. Use `import pytest`, `from conftest import create_node` where a node is needed, and `from grafo import TreeExecutor`. Async tests use `@pytest.mark.asyncio`. Node coroutines take `node` as a keyword argument (`tests/conftest.py:12-31`). Keep sleeps at or below 0.2 s.

Tiers:
- **unit**: no event loop and no tree run. `_now()` is a pure function of the clock's return value, so calling it directly on a fresh `TreeExecutor` with a fake clock is the whole behaviour. There is nothing to integrate: no run reads the clock in this card.
- **integration (in-process)**: a real `Node` (and, where noted, a real `TreeExecutor`) on the pytest-asyncio loop. `metadata.runtime` is written in the `finally` block of a real node run, so only a real run shows it.

| # | Test | Tier | Proves |
|---|------|------|--------|
| T1 | `test_fixed_fake_clock_is_used` | unit | R1/R2: `fixed = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)`. A clock that records each call and returns `fixed`. `TreeExecutor(clock=clock)._now() == fixed`, `tzinfo is timezone.utc`, and the clock was called exactly once per `_now()` call (call it twice, count is 2). The card's "fixed fake clock" test. |
| T2 | `test_naive_datetime_raises_value_error` | unit | R2 step 2: a clock returning `datetime(2026, 1, 1)`. `pytest.raises(ValueError)` on `_now()`. The card's "naive datetime raises" test. |
| T3 | `test_tzinfo_without_offset_raises_value_error` | unit | R2 step 2, second half: a `tzinfo` subclass whose `utcoffset` returns `None`. `_now()` raises `ValueError`. |
| T4 | `test_non_utc_aware_is_converted_to_utc` | unit | R2 step 3: clock returns `datetime(2026, 1, 1, 12, 0, tzinfo=timezone(timedelta(hours=5)))`. Result is `datetime(2026, 1, 1, 7, 0, tzinfo=timezone.utc)`, `result.tzinfo is timezone.utc`, `result.utcoffset() == timedelta(0)`. Repeat with a negative offset: `datetime(2026, 1, 1, 22, 0, tzinfo=timezone(timedelta(hours=-3)))` gives `datetime(2026, 1, 2, 1, 0, tzinfo=timezone.utc)` (the date changes). The card's "non-UTC aware is converted" test. |
| T5 | `test_default_clock_is_aware_utc_now` | unit | R1 default: `TreeExecutor()._now()` has `tzinfo is timezone.utc` and lies between `datetime.now(timezone.utc)` taken just before and just after the call. |
| T6 | `test_non_datetime_raises_type_error` | unit | R2 step 1: parametrized over clocks returning `date(2026, 1, 1)`, `1.5`, `None`, `"2026-01-01"`. Each raises `TypeError`. |
| T7 | `test_clock_exception_propagates` | unit | R2: a clock that raises `RuntimeError("boom")`. `_now()` raises that `RuntimeError` (match `"boom"`). |
| T8 | `test_constructor_does_not_call_clock` | unit | R1: a clock that raises when called. `TreeExecutor(clock=clock)` succeeds. Also: `TreeExecutor("id", "desc", [])` (positional, old order) still works and `executor.description == "desc"` (P4). |
| T9 | `test_runtime_uses_perf_counter[run]` / `[yielding]` | integration | R3: monkeypatch `grafo.components.time.perf_counter` with a fake that returns `100.0`, `100.25`, ... (adds 0.25 per call). Run one node directly with `await node.run()` for `[run]`, and a node whose coroutine is an async generator consumed with `async for _ in node.run_yielding()` for `[yielding]`. `node.metadata.runtime == pytest.approx(0.25)`. This proves the measurement goes through `perf_counter`. The patch replaces the attribute on the shared `time` module, so another caller during the node run would consume a step. The implementer runs the test 30 times in a shell loop; if it is flaky, weaken the assertion to "`runtime` is a positive multiple of 0.25" and say so in the plan. |
| T10 | `test_runtime_is_seconds_in_real_run` | integration | R3 meaning: a `TreeExecutor` run of one root that sleeps 0.05 s. After `run()`, `root.metadata.runtime` is a `float`, `>= 0.04` and `< 1.0`. |
| T11 | `test_runtime_set_when_node_fails` | integration | R3/error paths: a node whose coroutine sleeps 0.02 s then raises `ValueError`, run with `await node.run()` inside `pytest.raises(ValueError)`. `metadata.runtime` is a `float` `>= 0.01`. |

The whole existing suite must also pass without edits. No test asserts on `time.time` today, so the switch breaks nothing. R4 (log lines) has no dedicated test: it changes only a log value, and T10 plus the full suite run cover that `run()` / `yielding()` still work.

Verification gates: `uv run pytest -q tests/`, `uv run ruff check .`, `uv run ruff format --check .`. Run them under `timeout`, for example `timeout 300 uv run pytest -q tests/`. No type checker is configured.

## Files

- Modify: `grafo/executor.py`: imports (`from collections.abc import AsyncGenerator, Callable`, `from datetime import datetime, timezone`); the `clock` parameter and `self._clock` in `__init__` (lines 31-36 and the body); `_now()`; the `Args:` docstring (lines 25-28) gets a `clock:` line; `time.time()` → `time.perf_counter()` at lines 277, 284, 312, 330.
- Modify: `grafo/components.py`: `time.time()` → `time.perf_counter()` at lines 379, 388, 399, 450.
- Modify: `docs/api-reference/executor.md`: the Constructor block (lines 21-28) and the Parameters table (lines 32-36) gain `clock`, with the default and the R2 rules in one or two sentences (aware datetime required, converted to UTC, naive raises `ValueError`). Say that in this version nothing reads it yet; the event log will.
- Modify: `docs/api-reference/node.md` lines 114 and 120 area: `runtime` is "elapsed seconds measured with `time.perf_counter()`" (one phrase; the meaning does not change).
- Create: `tests/test_clock.py` (T1-T11).

## Out of scope

- Any caller of `_now()`: event timestamps, `Event`, `TreeExecutor.events`, run start/end times. Sibling card `7134fe25`.
- A public `now()` method or a public `clock` property. Only the constructor argument is public.
- Validating the clock at construction time (callable check, trial call).
- Making `Metadata` carry start/end wall-clock timestamps.
- Changing the `_run_yielding` deadline (`time.monotonic()`, `components.py:403`, `419`).
- `RunStatus` / `executor.status` (card `71dec6f8`) and `NodeStatus` / `node.status` / `node.runs` (card `79233229`): done, and this card must not change their behaviour.
- Serialization of times. Nothing is serialized in this milestone.
- Pause and resume: a later card in milestone `e0ae835d`.

## Handoff to planner

Two tasks are enough:
1. The `clock` parameter, `_now()`, the `TreeExecutor` docstring and `docs/api-reference/executor.md`. Tests T1-T8.
2. `perf_counter` in `components.py` (four sites) and in the executor log lines (four sites), the `node.md` note. Tests T9-T11.

Follow the plan format in `writing-plans.md`.

Review Focus candidates, as input classes the tests do not fully cover:
- A clock returning a `datetime` subclass (for example `pandas.Timestamp`-like or a user subclass): `isinstance` accepts it, and `astimezone(timezone.utc)` must give a value with `tzinfo is timezone.utc`.
- A clock using `zoneinfo.ZoneInfo("America/Sao_Paulo")` (a DST-aware zone, stdlib on 3.9+): converts to the right UTC instant.
- An aware UTC input with microseconds: the microseconds survive the conversion unchanged.
- A clock that is a bound method or a `functools.partial`: it is called with no arguments and works.
- A node run nested inside another executor's node (the `level` / `base_level` log path): the log line still prints a non-negative duration.
