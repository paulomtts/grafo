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

---

# Injectable clock and `perf_counter` runtime Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `TreeExecutor(clock=...)` lets a caller control the wall-clock time the executor reads through one private helper `_now()` (always an aware UTC `datetime`), and node runtimes are measured with `time.perf_counter()`.

**Architecture:** `TreeExecutor.__init__` stores an optional `clock` callable as `self._clock`. A new private method `_now()` calls it (or `datetime.now(timezone.utc)` when it is `None`), rejects non-`datetime` and naive results, and returns `result.astimezone(timezone.utc)`. Nothing calls `_now()` during a run in this card. Separately, the four `time.time()` runtime measurements in `grafo/components.py` and the four duration measurements in `grafo/executor.py` become `time.perf_counter()`.

**Tech Stack:** Python >= 3.10, standard library only (`datetime`, `time`, `collections.abc`), pytest + pytest-asyncio, ruff (lint and format, which also formats Python blocks inside Markdown files), `uv`.

**Spec:** `docs/superpowers/specs/feat-injectable-clock-25837feb.md` (prepended above).

## Global Constraints

- P3: no new runtime dependency (`dependencies = []`). Only the standard library.
- P4: the API only grows. `run()` and `yielding()` keep their return types, and code that uses none of the new features behaves exactly as on 0.3.7. The `clock` parameter is added **last**, after `roots`; `uuid`, `description`, `roots` keep their positions.
- P5: Python >= 3.10. Use `datetime.timezone.utc`, never `datetime.UTC` (3.11+).
- P7: export every new public name from `grafo/__init__.py`. This card adds no public name, so `grafo/__init__.py` and `grafo.__all__` do not change.
- `_now()` is the only place in `executor.py` that reads wall-clock time. No other method in `executor.py` calls `datetime.now`, `datetime.utcnow`, `time.time` or `self._clock`.
- The two `time.monotonic()` calls in `Node._run_yielding` (timeout deadline, `grafo/components.py:403`, `:419`) do not change.
- Log text and format (`{:.2f} seconds`) do not change.
- The whole existing suite passes without edits.
- Gates, run under `timeout`: `timeout 300 uv run pytest -q tests/`, `uv run ruff check .`, `uv run ruff format --check .`. ruff also formats Python code blocks inside `.md` files, so the docs changes are checked by the format gate. No type checker is configured.
- Do not use `pkill`, `killall` or `kill` with a pattern. Stop a stuck test with `timeout`.

## Review Focus

1. A clock that returns a `datetime` **subclass** with a non-UTC offset: `isinstance` accepts it and the result has `tzinfo is timezone.utc` and the same instant. Test: `test_datetime_subclass_is_accepted_and_converted` (Task 1).
2. A clock that uses `zoneinfo.ZoneInfo("America/Sao_Paulo")` (a real IANA zone): `_now()` gives the right UTC instant (09:00 local on 2026-01-15 is 12:00 UTC). Test: `test_zoneinfo_clock_is_converted_to_the_right_instant` (Task 1; skips when the machine has no time zone database).
3. An aware UTC value with microseconds: the microseconds survive unchanged and the value comes back equal. Test: `test_utc_microseconds_survive` (Task 1).
4. A clock that is a bound method or a `functools.partial`: it is called with no arguments and works. Test: `test_bound_method_and_partial_clocks_work` (Task 1).
5. A tree run inside a node of another executor (nested `level` / `base_level` log path): both runtimes are non-negative and the outer node's runtime covers the inner one. Test: `test_nested_executor_runtimes_are_non_negative` (Task 2).

Also covered from the spec's error-path table, beyond T1-T11: a non-callable clock fails on `_now()`, not at construction (`test_non_callable_clock_fails_on_now_not_construction`), and `_now()` does not change `status` or `errors` (`test_now_does_not_change_executor_state`). Both are in Task 1.

## File Structure

| File | Action | Responsibility |
|---|---|---|
| `grafo/executor.py` | Modify | Imports; `clock` parameter and `self._clock`; `_now()`; class docstring `clock:` line (Task 1). `time.time()` → `time.perf_counter()` at lines 277, 284, 312, 330 (Task 2). |
| `grafo/components.py` | Modify | `time.time()` → `time.perf_counter()` at lines 379, 388, 399, 450 (Task 2). |
| `docs/api-reference/executor.md` | Modify | Constructor block and Parameters table gain `clock` (Task 1). |
| `docs/api-reference/node.md` | Modify | `runtime` is measured with `time.perf_counter()` (Task 2). |
| `tests/test_clock.py` | Create | T1-T8 and Review Focus 1-4 (Task 1); T9-T11 and Review Focus 5 (Task 2). |

Planner's note: every code block below was run on a scratch copy of this worktree (Python 3.13.9, ruff 0.17.3). Before Task 1, all 17 Task 1 tests fail. After Task 1, they pass. After adding Task 2's tests, exactly the two `test_runtime_uses_perf_counter` cases fail (`assert 0.05... == approx(0.25)`); the other three Task 2 tests pass before the change too, because they pin meaning that must not change. After Task 2, all 22 tests in the new file pass, the full suite passes (113 tests), both ruff gates pass, and `test_runtime_uses_perf_counter` passed 30 out of 30 runs, so the spec's strict `pytest.approx(0.25)` assertion stays.

---

### Task 1: The `clock` argument, `_now()`, and its docs

**Files:**
- Create: `tests/test_clock.py`
- Modify: `grafo/executor.py:5` (imports), `:25-28` (docstring), `:31-39` (`__init__`), insert `_now()` after the `status` property (after line 85)
- Modify: `docs/api-reference/executor.md:21-36` (Constructor block and Parameters table)

**Interfaces:**
- Consumes: nothing from other tasks. Existing: `TreeExecutor(uuid=None, description="", roots=None)`, `TreeExecutor.status -> RunStatus`, `TreeExecutor.errors -> list[Exception]`, `TreeExecutor.name`, `.description`, `.roots`.
- Produces:
  - `TreeExecutor.__init__(self, uuid: str | None = None, description: str | None = "", roots: list[Node] | None = None, clock: Callable[[], datetime] | None = None)`; stores `self._clock = clock` unchanged.
  - `TreeExecutor._now(self) -> datetime`: aware UTC datetime (`tzinfo is timezone.utc`). Raises `TypeError` (message contains the returned type's `__name__`) for a non-`datetime`, `ValueError` (message contains `"timezone-aware"`) for a naive one. Exceptions from the clock propagate unchanged. The event-log card (`7134fe25`) is its first caller.
  - `tests/test_clock.py` with the imports and the `FIXED` / `NoOffset` helpers that Task 2 extends.

- [ ] **Step 1: Write the failing tests**

Create `tests/test_clock.py` with exactly this content:

```python
"""`TreeExecutor(clock=...)` lets a caller control the wall-clock time the
executor reads. `_now()` is the only place that reads it, and it always
returns an aware UTC `datetime`. Node runtimes are measured with
`time.perf_counter()`, so a wall-clock jump cannot make them wrong."""

import functools
from datetime import date, datetime, timedelta, timezone, tzinfo

import pytest

from grafo import TreeExecutor

FIXED = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)


class NoOffset(tzinfo):
    """A tzinfo that does not know its offset: datetimes using it are naive."""

    def utcoffset(self, dt):
        return None

    def tzname(self, dt):
        return None

    def dst(self, dt):
        return None


def test_fixed_fake_clock_is_used():
    calls = []

    def clock() -> datetime:
        calls.append(None)
        return FIXED

    executor = TreeExecutor(clock=clock)
    first = executor._now()
    assert first == FIXED
    assert first.tzinfo is timezone.utc
    assert len(calls) == 1
    executor._now()
    assert len(calls) == 2


def test_naive_datetime_raises_value_error():
    executor = TreeExecutor(clock=lambda: datetime(2026, 1, 1))
    with pytest.raises(ValueError, match="timezone-aware"):
        executor._now()


def test_tzinfo_without_offset_raises_value_error():
    executor = TreeExecutor(clock=lambda: datetime(2026, 1, 1, tzinfo=NoOffset()))
    with pytest.raises(ValueError, match="timezone-aware"):
        executor._now()


def test_non_utc_aware_is_converted_to_utc():
    plus_five = timezone(timedelta(hours=5))
    executor = TreeExecutor(clock=lambda: datetime(2026, 1, 1, 12, 0, tzinfo=plus_five))
    result = executor._now()
    assert result == datetime(2026, 1, 1, 7, 0, tzinfo=timezone.utc)
    assert result.tzinfo is timezone.utc
    assert result.utcoffset() == timedelta(0)

    minus_three = timezone(timedelta(hours=-3))
    executor = TreeExecutor(
        clock=lambda: datetime(2026, 1, 1, 22, 0, tzinfo=minus_three)
    )
    result = executor._now()
    assert result == datetime(2026, 1, 2, 1, 0, tzinfo=timezone.utc)
    assert result.tzinfo is timezone.utc
    assert (result.year, result.month, result.day, result.hour) == (2026, 1, 2, 1)


def test_default_clock_is_aware_utc_now():
    executor = TreeExecutor()
    before = datetime.now(timezone.utc)
    result = executor._now()
    after = datetime.now(timezone.utc)
    assert result.tzinfo is timezone.utc
    assert before <= result <= after


@pytest.mark.parametrize(
    "value",
    [date(2026, 1, 1), 1.5, None, "2026-01-01"],
    ids=["date", "float", "none", "str"],
)
def test_non_datetime_raises_type_error(value):
    executor = TreeExecutor(clock=lambda: value)
    with pytest.raises(TypeError, match=type(value).__name__):
        executor._now()


def test_clock_exception_propagates():
    def clock() -> datetime:
        raise RuntimeError("boom")

    executor = TreeExecutor(clock=clock)
    with pytest.raises(RuntimeError, match="boom"):
        executor._now()


def test_constructor_does_not_call_clock():
    def clock() -> datetime:
        raise AssertionError("the constructor must not call the clock")

    TreeExecutor(clock=clock)

    executor = TreeExecutor("id", "desc", [])
    assert executor.name == "id"
    assert executor.description == "desc"
    assert executor.roots == []


def test_non_callable_clock_fails_on_now_not_construction():
    executor = TreeExecutor(clock=FIXED)
    with pytest.raises(TypeError):
        executor._now()


def test_now_does_not_change_executor_state():
    executor = TreeExecutor(clock=lambda: FIXED)
    status = executor.status
    executor._now()
    assert executor.status is status
    assert executor.errors == []


def test_datetime_subclass_is_accepted_and_converted():
    class MyDatetime(datetime):
        pass

    value = MyDatetime(2026, 1, 1, 12, 0, tzinfo=timezone(timedelta(hours=2)))
    result = TreeExecutor(clock=lambda: value)._now()
    assert result == datetime(2026, 1, 1, 10, 0, tzinfo=timezone.utc)
    assert result.tzinfo is timezone.utc


def test_zoneinfo_clock_is_converted_to_the_right_instant():
    zoneinfo = pytest.importorskip("zoneinfo")
    try:
        sao_paulo = zoneinfo.ZoneInfo("America/Sao_Paulo")
    except zoneinfo.ZoneInfoNotFoundError:
        pytest.skip("no time zone database on this machine")
    value = datetime(2026, 1, 15, 9, 0, tzinfo=sao_paulo)
    result = TreeExecutor(clock=lambda: value)._now()
    assert result == datetime(2026, 1, 15, 12, 0, tzinfo=timezone.utc)
    assert result.tzinfo is timezone.utc


def test_utc_microseconds_survive():
    value = datetime(2026, 1, 1, 0, 0, 0, 123456, tzinfo=timezone.utc)
    result = TreeExecutor(clock=lambda: value)._now()
    assert result == value
    assert result.microsecond == 123456


def test_bound_method_and_partial_clocks_work():
    class Source:
        def __init__(self, value: datetime):
            self.value = value

        def read(self) -> datetime:
            return self.value

    assert TreeExecutor(clock=Source(FIXED).read)._now() == FIXED

    def at(value: datetime) -> datetime:
        return value

    assert TreeExecutor(clock=functools.partial(at, FIXED))._now() == FIXED
```

Notes for the engineer:
- `_now()` is private, but the spec says tests call it directly: nothing calls it during a run in this card.
- `NoOffset` makes a datetime that has a `tzinfo` but is still naive by Python's definition (`utcoffset()` returns `None`).
- `match=type(value).__name__` gives `"date"`, `"float"`, `"NoneType"`, `"str"`; the `TypeError` message must contain it.

- [ ] **Step 2: Run the tests to verify they fail**

Run: `timeout 120 uv run pytest -q tests/test_clock.py`
Expected: `17 failed`. Each failure is `TypeError: TreeExecutor.__init__() got an unexpected keyword argument 'clock'` or, for the default-clock test, `AttributeError: 'TreeExecutor' object has no attribute '_now'`.

- [ ] **Step 3: Update the imports in `grafo/executor.py`**

Replace line 5:

```python
from collections.abc import AsyncGenerator
```

with:

```python
from collections.abc import AsyncGenerator, Callable
from datetime import datetime, timezone
```

(`import time` on line 4 stays.)

- [ ] **Step 4: Add the `clock` parameter and its docstring line**

In the `TreeExecutor` class docstring, replace:

<!-- fmt:off -->
```text
        roots: The root node(s) of the tree. Can be a single Node or a list of Nodes.
    """
```
<!-- fmt:on -->

with:

<!-- fmt:off -->
```text
        roots: The root node(s) of the tree. Can be a single Node or a list of Nodes.
        clock: Optional; a callable with no arguments that returns the current
            time as a timezone-aware datetime. Defaults to
            `datetime.now(timezone.utc)`. The executor reads wall-clock time only
            through it, converted to UTC. It is not called at construction.
    """
```
<!-- fmt:on -->

Then replace the start of `__init__`:

<!-- fmt:off -->
```python
        roots: list[Node] | None = None,
    ):
        self._uuid = uuid or str(uuid4())
        self._description = description
        self._roots = roots or []
```
<!-- fmt:on -->

with:

<!-- fmt:off -->
```python
        roots: list[Node] | None = None,
        clock: Callable[[], datetime] | None = None,
    ):
        self._uuid = uuid or str(uuid4())
        self._description = description
        self._roots = roots or []
        self._clock = clock
```
<!-- fmt:on -->

Do not call or check `clock` here (spec R1: a wrong clock is reported when time is read).

- [ ] **Step 5: Add `_now()`**

Insert this method right after the `status` property (after `return self._status`, before `def __branch_depth_first_search`), with one blank line before and after:

<!-- fmt:off -->
```python
    def _now(self) -> datetime:
        """
        The current time as an aware UTC datetime. The only place the executor
        reads wall-clock time. Calls the clock once.

        Raises:
            TypeError: the clock did not return a `datetime.datetime`.
            ValueError: the clock returned a naive datetime.
        """
        if self._clock is None:
            return datetime.now(timezone.utc)
        result = self._clock()
        if not isinstance(result, datetime):
            raise TypeError(
                f"clock must return a datetime.datetime, got {type(result).__name__}"
            )
        if result.tzinfo is None or result.utcoffset() is None:
            raise ValueError(
                f"clock must return a timezone-aware datetime, got naive {result!r}"
            )
        return result.astimezone(timezone.utc)
```
<!-- fmt:on -->

Why each line matters:
- `self._clock is None`, not `not self._clock`: a falsy non-callable must still fail on the call (spec error table), not silently fall back to the default.
- The naive check must come **before** `astimezone`: `astimezone` on a naive datetime treats it as local time instead of failing.
- The clock call is not wrapped in `try`: its exceptions propagate unchanged. Calling a non-callable raises Python's own `TypeError`, which is what the spec wants.
- `astimezone(timezone.utc)` returns a value whose `tzinfo is timezone.utc`, for subclasses and `ZoneInfo` values too (checked on 3.13).

- [ ] **Step 6: Run the tests to verify they pass**

Run: `timeout 120 uv run pytest -q tests/test_clock.py`
Expected: `17 passed`.

- [ ] **Step 7: Document `clock` in `docs/api-reference/executor.md`**

Replace the Constructor block and Parameters table (lines 21-36):

````markdown
```python
TreeExecutor(
    *,
    uuid: str,
    description: Optional[str] = None,
    roots: Optional[list[Node]] = None
)
```

### Parameters

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `uuid` | `str` | Required | Unique identifier for the executor |
| `description` | `Optional[str]` | `None` | Optional description of the tree |
| `roots` | `Optional[list[Node]]` | `None` | List of root nodes to start execution from |
````

with:

````markdown
```python
TreeExecutor(
    *,
    uuid: str,
    description: Optional[str] = None,
    roots: Optional[list[Node]] = None,
    clock: Optional[Callable[[], datetime]] = None,
)
```

### Parameters

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `uuid` | `str` | Required | Unique identifier for the executor |
| `description` | `Optional[str]` | `None` | Optional description of the tree |
| `roots` | `Optional[list[Node]]` | `None` | List of root nodes to start execution from |
| `clock` | `Optional[Callable[[], datetime]]` | `None` | Source of wall-clock time, called with no arguments. `None` uses `datetime.now(timezone.utc)`. It must return a timezone-aware `datetime`, which the executor converts to UTC; a naive one raises `ValueError` and a non-`datetime` raises `TypeError` when time is read. In this version nothing reads it yet; the event log will. |
````

(The outer four-backtick fences are only for this plan; paste what is between them. The Python block is already formatted for `ruff format`.)

- [ ] **Step 8: Run all gates**

Run: `timeout 300 uv run pytest -q tests/ && uv run ruff check . && uv run ruff format --check .`
Expected: `108 passed` (91 existing + 17 new), `All checks passed!`, and `files already formatted` with no file listed as needing reformatting.

- [ ] **Step 9: Commit**

```bash
git add grafo/executor.py tests/test_clock.py docs/api-reference/executor.md
git commit -m "feat: add the TreeExecutor clock argument and _now()"
```

---

### Task 2: Measure runtimes with `time.perf_counter()`

**Files:**
- Modify: `tests/test_clock.py` (imports at the top; new tests appended at the end)
- Modify: `grafo/components.py:379, 388, 399, 450`
- Modify: `grafo/executor.py` the four `time.time()` lines in `run()` and `yielding()` (lines 277, 284, 312, 330 before Task 1; after Task 1's inserts they are about 29 lines lower: find them with `grep -n "time.time()" grafo/executor.py`)
- Modify: `docs/api-reference/node.md:114`

**Interfaces:**
- Consumes: from Task 1, `tests/test_clock.py` (its module docstring, imports and `FIXED` / `NoOffset` helpers) and `TreeExecutor(uuid=..., roots=[...])`. Existing: `create_node(name, coroutine)` from `tests/conftest.py` (sets `node.kwargs = {"node": node}`), `Node.run() -> None`, `Node.run_yielding() -> AsyncGenerator`, `Node.metadata.runtime: float`.
- Produces: `Metadata.runtime` measured with `time.perf_counter()`; same type (`float`) and meaning (elapsed seconds, also set when the run raises).

- [ ] **Step 1: Extend the test file's imports**

In `tests/test_clock.py`, replace:

```python
import functools
```

with:

```python
import asyncio
import functools
```

and replace:

```python
import pytest

from grafo import TreeExecutor
```

with:

```python
import pytest
from conftest import create_node

from grafo import Node, TreeExecutor
```

- [ ] **Step 2: Write the failing tests**

Append to the end of `tests/test_clock.py` (two blank lines after `test_bound_method_and_partial_clocks_work`):

```python
async def sleep_then_return(node: Node) -> str:
    await asyncio.sleep(0.05)
    return node.uuid


async def yield_twice(node: Node):
    yield f"{node.uuid} 0"
    yield f"{node.uuid} 1"


async def sleep_then_fail(node: Node) -> str:
    await asyncio.sleep(0.02)
    raise ValueError(f"{node.uuid} failed")


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["run", "yielding"])
async def test_runtime_uses_perf_counter(monkeypatch, mode):
    ticks = []

    def fake_perf_counter() -> float:
        ticks.append(None)
        return 100.0 + 0.25 * (len(ticks) - 1)

    monkeypatch.setattr("grafo.components.time.perf_counter", fake_perf_counter)
    if mode == "run":
        node = create_node("perf", sleep_then_return)
        await node.run()
    else:
        node = create_node("perf", yield_twice)
        async for _ in node.run_yielding():
            pass
    assert node.metadata.runtime == pytest.approx(0.25)


@pytest.mark.asyncio
async def test_runtime_is_seconds_in_real_run():
    root = create_node("root", sleep_then_return)
    executor = TreeExecutor(uuid="tree", roots=[root])
    await executor.run()
    assert isinstance(root.metadata.runtime, float)
    assert 0.04 <= root.metadata.runtime < 1.0


@pytest.mark.asyncio
async def test_runtime_set_when_node_fails():
    node = create_node("bad", sleep_then_fail)
    with pytest.raises(ValueError, match="bad failed"):
        await node.run()
    assert isinstance(node.metadata.runtime, float)
    assert node.metadata.runtime >= 0.01


@pytest.mark.asyncio
async def test_nested_executor_runtimes_are_non_negative():
    inner_root = create_node("inner", sleep_then_return)

    async def run_inner_tree(node: Node) -> str:
        inner = TreeExecutor(uuid="inner tree", roots=[inner_root])
        await inner.run()
        return node.uuid

    outer_root = create_node("outer", run_inner_tree)
    await TreeExecutor(uuid="outer tree", roots=[outer_root]).run()
    assert inner_root.metadata.runtime >= 0.04
    assert outer_root.metadata.runtime >= inner_root.metadata.runtime
```

Notes for the engineer:
- `test_runtime_uses_perf_counter` patches `time.perf_counter` on the shared `time` module (that is what `grafo.components.time` is). The fake returns `100.0`, `100.25`, `100.5`, ...; the node's start and end reads are two consecutive calls, so `runtime` is `0.25`. asyncio's own timing uses `time.monotonic`, not `perf_counter`, so nothing else consumes a step during the node run. `monkeypatch` restores the real function after the test.
- `test_runtime_is_seconds_in_real_run`, `test_runtime_set_when_node_fails` and `test_nested_executor_runtimes_are_non_negative` pass before **and** after the change: they pin that the meaning (seconds, set on failure, non-negative, nested) does not change.
- `create_node(...)` passes `timeout=None`, so each node logs a "no timeout" warning. That is expected.

- [ ] **Step 3: Run the tests to verify the right ones fail**

Run: `timeout 120 uv run pytest -q tests/test_clock.py`
Expected: `2 failed, 20 passed`. The two failures are `test_runtime_uses_perf_counter[run]` and `test_runtime_uses_perf_counter[yielding]`, each with an assertion like `assert 0.05... == 0.25 ± 2.5e-07` (the real `time.time()` elapsed time, not the fake's step).

- [ ] **Step 4: Switch the node runtime to `perf_counter` in `grafo/components.py`**

In `Node._run`, replace (line 379):

<!-- fmt:off -->
```python
            start_time = time.time()
```
<!-- fmt:on -->

with:

<!-- fmt:off -->
```python
            start_time = time.perf_counter()
```
<!-- fmt:on -->

and replace (line 388):

<!-- fmt:off -->
```python
            end_time = time.time()
```
<!-- fmt:on -->

with:

<!-- fmt:off -->
```python
            end_time = time.perf_counter()
```
<!-- fmt:on -->

Make the same two replacements in `Node._run_yielding` (line 399 `start_time = time.time()` → `start_time = time.perf_counter()`, line 450 `end_time = time.time()` → `end_time = time.perf_counter()`). Do **not** touch `time.monotonic()` at lines 403 and 419: that is the timeout deadline. `import time` stays.

Check: `grep -n "time\.time()\|perf_counter\|monotonic" grafo/components.py` prints exactly lines 379, 388, 399, 450 (`perf_counter`) and 403, 419 (`monotonic`).

- [ ] **Step 5: Run the tests to verify they pass**

Run: `timeout 120 uv run pytest -q tests/test_clock.py`
Expected: `22 passed`.

- [ ] **Step 6: Switch the executor's "complete in N seconds" lines to `perf_counter`**

In `grafo/executor.py`, both `run()` and `yielding()` contain:

<!-- fmt:off -->
```python
        start_time = time.time()
```
<!-- fmt:on -->

and later:

<!-- fmt:off -->
```python
        end_time = time.time()
```
<!-- fmt:on -->

Replace all four with `time.perf_counter()`:

<!-- fmt:off -->
```python
        start_time = time.perf_counter()
```
<!-- fmt:on -->

<!-- fmt:off -->
```python
        end_time = time.perf_counter()
```
<!-- fmt:on -->

These are durations, not timestamps, so they do **not** go through `_now()`. Leave the `logger.info(... complete in {end_time - start_time:.2f} seconds ...)` lines unchanged. `import time` stays.

Check: `grep -n "time\.time()" grafo/executor.py grafo/components.py` prints nothing, and `grep -n "perf_counter" grafo/executor.py` prints exactly four lines (two in `run()`, two in `yielding()`).

- [ ] **Step 7: Update `docs/api-reference/node.md`**

Replace line 114:

```markdown
- `runtime`: Execution time in seconds (float)
```

with:

```markdown
- `runtime`: Execution time in seconds (float), measured with `time.perf_counter()`, so a wall-clock change cannot make it wrong or negative. Set even when the run raises.
```

- [ ] **Step 8: Check the fake-`perf_counter` test is not flaky**

Run: `for i in $(seq 30); do timeout 60 uv run pytest -q "tests/test_clock.py::test_runtime_uses_perf_counter" 2>&1 | tail -1; done | sort | uniq -c`
Expected: every line reads `2 passed` (30 in total). If any run fails, change the assertion in `test_runtime_uses_perf_counter` to:

```python
steps = node.metadata.runtime / 0.25
assert node.metadata.runtime > 0
assert steps == pytest.approx(round(steps))
```

and say so in the commit message. (On the planner's scratch run it passed 30 of 30, so the strict assertion is expected to stay.)

- [ ] **Step 9: Run all gates**

Run: `timeout 300 uv run pytest -q tests/ && uv run ruff check . && uv run ruff format --check .`
Expected: `113 passed`, `All checks passed!`, and no file listed as needing reformatting.

- [ ] **Step 10: Commit**

```bash
git add grafo/components.py grafo/executor.py tests/test_clock.py docs/api-reference/node.md
git commit -m "feat: measure node and run durations with time.perf_counter()"
```

---

## Self-review (planner)

- Spec coverage: R1 → Task 1 Steps 3-4, 7 (T5, T8, non-callable test). R2 → Task 1 Step 5 (T1-T4, T6, T7, state test). R3 → Task 2 Step 4 (T9-T11). R4 → Task 2 Step 6 (no dedicated test, per spec; full suite plus T10 and the nested test run `run()`). R5 → Task 1 Step 8 and Task 2 Step 9 (full suite unchanged). Files list → both tasks. Out-of-scope items: no task adds a `_now()` caller, a public `now()`/`clock` property, construction-time validation, or touches `time.monotonic()`.
- Placeholder scan: none.
- Type consistency: `clock: Callable[[], datetime] | None`, `self._clock`, `_now() -> datetime` are the same in both tasks, the docs and the tests.
- Review Focus: five lines, each with a test in the owning task.
<!-- task-pipeline: validated -->
