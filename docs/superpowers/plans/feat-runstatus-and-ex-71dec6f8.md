# Spec: `RunStatus` and `TreeExecutor.status`

- Card: `71dec6f8-fc0d-4214-94da-ab2ec8b19143` ("feat: RunStatus and ex.status"). Blocked by `5acf6a5b` (done: commit `1b76ff9`).
- Parent card: `bafb2eb7-0fa7-4655-9995-a69105d7d286` ("Run status and event log"). Grandparent: `e0ae835d-6a9e-468d-9a63-0366c254cec5` ("Durable runs").
- The parent has **no design spec file** in this repository. `docs/superpowers/specs/` holds only `fix-correct-the-no-5acf6a5b.md`, and that file says the same (its line 4). The parent's constraints live in the parent card's description, so this spec cites them as "parent card, rule N". The numbers follow the order of the sentences in that description:
  - **P1**: "a run that ends with nodes it never reached (a hook disconnected a branch) is COMPLETED and those nodes stay `pending`"
  - **P2**: "`stop_tree()` called by the user gives CANCELLED"
  - **P3**: "no new runtime dependency (pyproject `dependencies = []`)"
  - **P4**: "the API only grows, so `run()` and `yielding()` keep their return types and code that uses none of the new features behaves exactly as on 0.3.7"
  - **P5**: "Python >= 3.10"
  - **P6**: "one node failure stops the whole tree (no new node starts anywhere, running nodes finish, nothing is cancelled)"
  - **P7**: "Export every new public name from `grafo/__init__.py`."
- Kind: new feature, additive. The API only grows.

## Goal

A caller can read `executor.status` at any time and learn where the run is: not started, running, or ended in one of three ways (completed, failed, cancelled).

## Required behaviour

### R1: the `RunStatus` enum

- A new module, `grafo/state.py`, defines `class RunStatus(str, Enum)` with exactly these members and values, in this order:

  | Member | Value |
  |---|---|
  | `CREATED` | `"created"` |
  | `RUNNING` | `"running"` |
  | `PAUSING` | `"pausing"` |
  | `PAUSED` | `"paused"` |
  | `COMPLETED` | `"completed"` |
  | `FAILED` | `"failed"` |
  | `CANCELLED` | `"cancelled"` |

- It subclasses `str` and `Enum`, not `enum.StrEnum`, because `StrEnum` needs Python 3.11 (P5). So `RunStatus.COMPLETED == "completed"` is `True`.
- `PAUSING` and `PAUSED` exist but **no code path in this card sets them**. A later card sets them.
- `RunStatus` is importable as `from grafo import RunStatus` and is listed in `grafo.__all__` (P7). The module also leaves room for `NodeStatus` and `Event`, which sibling cards add to it. This card adds only `RunStatus`.
- No new dependency (P3). Only the standard-library `enum` is used.

### R2: the `TreeExecutor.status` property

- `TreeExecutor.status` is a read-only property that returns a `RunStatus`. It has no setter, so `executor.status = ...` raises `AttributeError`.
- Reading it never raises, never blocks and never changes state.

### R3: status over the life of a run

The value of `executor.status` must follow these rules.

| When | `status` |
|---|---|
| Right after `TreeExecutor(...)` returns | `CREATED` |
| From before the first node coroutine starts until the run ends, through `run()` or `yielding()` | `RUNNING` |
| After the run ends with no node error and no user `stop_tree()` call (R4) | `COMPLETED` |
| After the run ends and at least one node raised, so `executor.errors` is not empty | `FAILED` |
| After the user calls `stop_tree()` (R4) while the status is `CREATED` or `RUNNING`, and no node error is recorded by the end of the run | `CANCELLED` |

Notes on each rule:

1. **RUNNING is visible from inside a node.** A node coroutine that reads `executor.status` while it runs sees `RUNNING`. For `yielding()` this starts on the first iteration of the async generator, not when `yielding()` is called, because calling an async generator runs no code. A consumer that reads `executor.status` inside `async for ... in executor.yielding()` also sees `RUNNING` for every item, except possibly the last ones, which are yielded after the shutdown (`executor.py:268-270`). At that point `status` can already be terminal.
2. **"The run ends"** means: `run()` is about to return, or `yielding()` has finished its final drain (`executor.py:269-270`) and is about to stop. The terminal status is set before `run()` returns. A caller that awaits `run()` and then reads `status` sees the terminal value. A caller that runs `yielding()` to exhaustion and then reads `status` also sees it.
3. **Unreached nodes do not change the outcome (P1).** If a hook disconnects a branch so that a node, for example a join with two parents, is never queued, the run still ends `COMPLETED`. This already happens: a child is queued only when all its parent events are set (`executor.py:159-163`), and `queue.join()` still returns. No new code is needed. A test must pin it.
4. **FAILED beats CANCELLED.** A node can raise after the user calls `stop_tree()`, because running nodes finish (P6). If `executor.errors` is not empty when the run ends, the final status is `FAILED`, even when it was `CANCELLED` first.
5. **COMPLETED never replaces CANCELLED.** After a user `stop_tree()`, a run with no errors ends `CANCELLED`, not `COMPLETED`.
6. **Terminal states stay put.** After `COMPLETED`, `FAILED` or `CANCELLED`, nothing in this card changes `status` again. A later `stop_tree()` call is a no-op for `status`.

### R4: user `stop_tree()` versus the internal shutdown

- `run()` and `yielding()` call `stop_tree()` themselves at the end of every run (`executor.py:224` and `executor.py:265`). That internal shutdown **must not** set `CANCELLED`. A run that nobody stopped ends `COMPLETED` (or `FAILED`).
- When the **user** calls `await executor.stop_tree()`:
  - If `status` is `RUNNING`, it becomes `CANCELLED` **at once**, and stays so when the run ends (R3 note 5), unless a node error turns it into `FAILED` (R3 note 4). "At once" matters: the documented pattern `asyncio.wait_for(executor.run(), timeout=...)` followed by `await executor.stop_tree()` (`docs/api-reference/executor.md:219-233`) cancels the `run()` task, so `run()` never reaches its end. With "at once", that executor still reads `CANCELLED`, not `RUNNING` forever.
  - If `status` is `CREATED`, so `stop_tree()` was called before any run, it becomes `CANCELLED`. A later `run()` or `yielding()` then runs no node, which is the 0.3.7 behaviour because `_stop` is set (`executor.py:134-140`). `run()` returns `[]`, `yielding()` yields nothing, and `status` stays `CANCELLED`. It does not pass through `RUNNING`.
  - If `status` is terminal, `status` does not change (R3 note 6).
  - In all cases, the rest of what `stop_tree()` does (it sets `_stop` and puts one `None` sentinel per worker, `executor.py:194-200`) is unchanged (P4). Its signature (`async def stop_tree(self) -> None`) is unchanged.
- Implementation hint, not binding: move the current `stop_tree()` body into a private helper. `run()` and `yielding()` call the helper. The public `stop_tree()` calls the helper and then applies the status change. This keeps the two callers apart without a flag argument on the public method.

### R5: no change for callers who do not read `status` (P4)

- `run()` still returns `list[Node | Chunk]` with the same contents. `yielding()` still yields the same items in the same order.
- Error recording (`executor.errors`), the stop-on-error behaviour (P6), worker scaling and logging do not change.
- The whole existing suite passes without edits.

### Error paths

- **No roots.** `TreeExecutor(roots=[]).run()` or `.yielding()` raises at `min(levels)` (`executor.py:211` / `245`) before any worker exists, as on 0.3.7. The guard `ValueError("No workers were created.")` (`executor.py:215-216` / `249-250`) is only reached in the same case. The exception type and message must stay as they are today. `status` stays `CREATED`. It is never `RUNNING` with no workers, so set `RUNNING` only after the worker check.
- **The run task is cancelled from outside** (`asyncio.CancelledError`, for example by `wait_for`), or **the `yielding()` consumer stops early** (`break`, `aclose()`): the end-of-run code never executes, so `status` stays `RUNNING`, unless the user calls `stop_tree()`, which gives `CANCELLED` per R4. This card does not try to detect or repair these cases (see Out of scope). The `wait_for` + `stop_tree()` pattern is the one that must work, and it is tested.
- `status` never raises.

## Tests

One new test file: `tests/test_run_status.py`. Follow the repo's conventions: `import pytest`, `from conftest import create_node`, `from grafo import Node, RunStatus, TreeExecutor`, async tests marked `@pytest.mark.asyncio` as in `tests/test_stop_on_error.py`. Node coroutines take `node` as a keyword argument (`tests/conftest.py:12-31`). Keep sleeps short (≤ 0.3 s) so the file runs in under ~3 s.

Tiers:
- **unit**: pure Python with no event loop and no tree run. These tests check a value or a type, so nothing async is involved.
- **integration (in-process)**: builds real `Node`s, runs a real `TreeExecutor` on the pytest-asyncio loop, and checks `status`. That is the only way to see status transitions, because they come from the interaction of workers, the queue and `stop_tree()`. There is nothing to mock: the executor *is* the unit under test, and mocking its queue would test the mock.

| # | Test | Tier | Proves |
|---|------|------|--------|
| T1 | `test_run_status_members_and_values` | unit | R1: the seven members, in order, with the exact string values. `RunStatus.COMPLETED == "completed"`. `issubclass(RunStatus, str)`. |
| T2 | `test_run_status_exported_from_package` | unit | R1/P7: `"RunStatus" in grafo.__all__`, and `grafo.RunStatus is grafo.state.RunStatus`. |
| T3 | `test_status_is_created_after_init` | unit | R3 row 1: `TreeExecutor(roots=[a_node]).status is RunStatus.CREATED`. Build the node inside the test. `Node()` makes an `asyncio.Event`, which is safe with no running loop on 3.10+. |
| T4 | `test_status_is_read_only` | unit | R2: `executor.status = RunStatus.COMPLETED` raises `AttributeError`. |
| T5 | `test_status_is_running_inside_node[run]` / `[yielding]` | integration | R3 row 2 / note 1: a node coroutine records `executor.status` in a list. After the run, the list is `[RunStatus.RUNNING]`. Parametrize over `run()` and full consumption of `yielding()`. For `yielding`, also assert that the status read by the consumer on the first yielded item is `RUNNING`. |
| T6 | `test_status_completed[run]` / `[yielding]` | integration | R3 row 3: root → two children, no errors. Final status `COMPLETED`, `executor.errors == []`. This also proves R4: the internal `stop_tree()` did not cancel. |
| T7 | `test_status_completed_when_hook_disconnects_join[run]` / `[yielding]` | integration | R3 note 3 / P1. Tree: `root → a`, `root → b`, `a → join`, `b → join`. Root's `on_after_run` hook calls `await node.disconnect(b)`, using the pattern of `mockup_picker` in `tests/conftest.py:42-47`, so `b` never runs and `join` never gets all its parent events. Assert: `join`'s coroutine never ran (a `ran` list has no `"join"`), `b` never ran, and the final status is `COMPLETED`. This is the card's required test, through both `run()` and `yielding()`. |
| T8 | `test_status_failed[run]` / `[yielding]` | integration | R3 row 4: one child raises `ValueError`. Final status `FAILED`, and `len(executor.errors) == 1`. |
| T9 | `test_status_cancelled_by_user[run]` / `[yielding]` | integration | R3 row 5 / R4. Root → `slow` (sleeps 0.2 s) and `stopper`. `stopper` first sleeps 0.05 s, so `slow` has started and the dynamic workers are up, then awaits `executor.stop_tree()` and records `executor.status`. The recorded value is `CANCELLED`, which pins "at once". The final status after the run is `CANCELLED`, and `slow`'s children (give it one) never ran. |
| T10 | `test_status_cancelled_after_wait_for_timeout` | integration | R4 "at once": `asyncio.wait_for(executor.run(), timeout=0.05)` on a tree whose root sleeps 0.3 s raises `TimeoutError`, then `await executor.stop_tree()`. `status is RunStatus.CANCELLED`. Use `asyncio.TimeoutError` (the alias works on 3.10 and 3.11+). |
| T11 | `test_failed_beats_cancelled` | integration | R3 note 4: root → `stopper` (sleeps 0.05 s, then calls `stop_tree()`) and `late_bad` (sleeps 0.15 s, then raises). The `stopper` sleep is required: a coroutine that calls `stop_tree()` without suspending can run before the worker picks up `late_bad`, which would then be drained unrun and no error would be recorded. With the sleep, `late_bad` is already running when the stop happens, so it finishes and raises (P6). Final status `FAILED`. Run it via `run()` only: the precedence logic is shared, and T8/T9 already cover both entry points. |
| T12 | `test_stop_before_run_stays_cancelled` | integration | R4 CREATED branch: `await executor.stop_tree()` before `run()`. The status is `CANCELLED` at once. `await executor.run()` returns `[]`, no node coroutine ran, and the status is still `CANCELLED`. |
| T13 | `test_stop_after_completion_keeps_completed` | integration | R3 note 6: after a completed `run()`, `await executor.stop_tree()` leaves the status `COMPLETED`. |
| T14 | `test_no_roots_keeps_created` | integration | Error path: `TreeExecutor(roots=[]).run()` raises `ValueError` and the status is still `CREATED`. |

Verification gates (from exploration): `uv run pytest -q tests/`, `uv run ruff check .`, `uv run ruff format --check .`. All must pass, and the existing suite must pass unchanged (R5). No type checker is configured.

## Files

- Create: `grafo/state.py`: `RunStatus` only.
- Modify: `grafo/__init__.py`: import and export `RunStatus` (P7).
- Modify: `grafo/executor.py`: add `_status` in `__init__` (lines 36-48); add a `status` property next to `errors` (lines 72-74); split `stop_tree()` (lines 194-200) into a private shutdown helper and the public method; set `RUNNING` in `run()` and `yielding()` after the worker check (lines 215-216 / 249-250), unless the status is already `CANCELLED`; set the terminal status after `gather` (line 225 / line 266) in `run()`, and after the final drain (line 270) in `yielding()`.
- Modify: `docs/api-reference/executor.md`: document the `status` property with the properties, and add a short `RunStatus` table and the rules from R3/R4. Say in the `stop_tree` section (lines 209-233) that a user call sets `CANCELLED`.
- Create: `tests/test_run_status.py` (T1-T14).

## Out of scope

- Setting `PAUSING` or `PAUSED`, and any pause or resume API. A later card in milestone `e0ae835d` does this.
- `NodeStatus`, `Node.status`, `Node.runs`, and the "unreached nodes stay `pending`" half of P1. These belong to sibling card `79233229` ("feat: node status and run count").
- The injectable clock and the `perf_counter` runtime. These belong to sibling card `25837feb`.
- The `Event` dataclass, `TreeExecutor.events`, and the `run_started` / `completed` / `failed` / `cancelled` events. These belong to sibling card `7134fe25`. This card adds no event emission. It only gives that card one place where the terminal status is decided.
- Detecting a run whose task was cancelled from outside, or a `yielding()` generator closed early, without a user `stop_tree()`. The status stays `RUNNING` (see Error paths).
- Running the same `TreeExecutor` twice. That is not supported on 0.3.7 (the queue, `_stop` and `_output` are never reset), and this card does not change it.
- Serialization of status. Nothing is serialized in this milestone (parent card: "Nothing is serialized yet").
- Waiting nodes, storage backends, branch skipping, a `fail_fast` flag, a dry-run mode (parent card, "Out of scope everywhere").

## Handoff to planner

Two tasks are enough:
1. `RunStatus` in `grafo/state.py`, plus its export. Tests T1-T2.
2. The `status` property, the split of `stop_tree()`, the transitions in `run()`/`yielding()`, and the docs page. Tests T3-T14.

Follow the plan format in `writing-plans.md`.

Review Focus candidates, as input classes the tests do not fully cover:
- A user `stop_tree()` called from **inside a node coroutine** while other workers are idle. The status must flip at once and the run must still end, with no hang. T9 covers one shape; keep the worker-drain behaviour from PR #30 intact.
- `yielding()` items yielded after the shutdown. A consumer may see a terminal status on the last items. That is allowed (R3 note 1), but the status must never go back from a terminal value to `RUNNING`.
- Two `stop_tree()` calls from the user, or one call during the internal shutdown. Status changes must be idempotent.
- A tree whose only root fails at once. The status must be `FAILED`, not `COMPLETED`, even though `queue.join()` returns quickly.
- `RunStatus` as a `str`: `json.dumps(executor.status)` must give `"\"completed\""`, and `executor.status.value` must give `"completed"`. Do **not** rely on `f"{status}"`. Its output for a `(str, Enum)` mixin differs across Python 3.10 and 3.12, so no code or test may depend on it. The event-log card and the serialization cards will rely on the first two.

---

# RunStatus and TreeExecutor.status Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A caller can read `executor.status` at any time and learn whether the run is not started, running, or ended as completed, failed or cancelled.

**Architecture:** A new `grafo/state.py` holds a `RunStatus(str, Enum)`. `TreeExecutor` keeps a private `_status`, exposes it through a read-only `status` property, and changes it at three points only: after the worker check in `run()`/`yielding()` (RUNNING), at the end of the run (COMPLETED/FAILED), and in the public `stop_tree()` (CANCELLED). The internal end-of-run shutdown moves into a private `__shutdown()` helper so that it never sets CANCELLED. A prerequisite fix (Task 2) makes a user `stop_tree()` during a run end the run instead of hanging, which the spec's cancel tests need.

**Tech Stack:** Python >= 3.10, asyncio, pytest + pytest-asyncio, ruff, uv.

**Spec:** `docs/superpowers/specs/feat-runstatus-and-ex-71dec6f8.md` (prepended in full above this plan).

## Global Constraints

- No new runtime dependency: pyproject keeps `dependencies = []` (P3). Only the standard-library `enum` is used.
- Python >= 3.10 (P5): `RunStatus` subclasses `str` and `Enum`, **not** `enum.StrEnum`.
- The API only grows: `run()` returns `list[Node | Chunk]` and `yielding()` yields the same items in the same order; code that does not read `status` behaves as on 0.3.7 (P4). The only exception is Task 2, which fixes a hang that 0.3.7 has (see "Deviation from the spec" below).
- One node failure stops the whole tree: no new node starts, running nodes finish, nothing is cancelled (P6).
- Every new public name is exported from `grafo/__init__.py` and listed in `grafo.__all__` (P7). This card adds only `RunStatus`.
- `stop_tree()` keeps its signature `async def stop_tree(self) -> None`.
- `PAUSING` and `PAUSED` exist, but no code in this plan sets them.
- No code or test may depend on `f"{status}"` or `str(status)`: their output for a `(str, Enum)` mixin differs between Python 3.10 and 3.12. Use `.value` or `json.dumps`.
- The existing suite passes without edits (R5).
- Gates, all must pass: `uv run pytest -q tests/`, `uv run ruff check .`, `uv run ruff format --check .`.
- Keep test sleeps <= 0.3 s. Wrap every run in a test with `asyncio.wait_for(..., timeout=3.0)` so a hang fails fast instead of blocking the suite.
- Process safety: never use `pkill`/`killall`/`kill` by pattern. Stop a stuck test with `timeout 300 uv run pytest ...`.

## Deviation from the spec (read this first)

The spec assumes (T9, T11, Review Focus line 1) that a user `stop_tree()` called while a run is in progress lets the run end. **On 0.3.7 it does not.** The planner reproduced this on commit `1b76ff9`: a tree `root -> slow (0.2 s), root -> stopper` where `stopper` sleeps 0.05 s and calls `await executor.stop_tree()` makes `run()` and `yielding()` hang forever.

Cause: `stop_tree()` queues one `None` per worker in `self._workers`. After that, when a busy worker finishes, `__adjust_dynamic_workers` still shrinks the pool: it pops workers from the list **and queues more `None`s**. There are now more `None`s in the queue than live workers. Each worker exits after one `None`, so the extra ones are never `task_done()`'d, and `queue.join()` waits forever. A second user `stop_tree()` call hangs the same way, because it queues a second `None` per worker.

Fix (Task 2), checked by the planner against the whole suite:
1. `TreeExecutor` counts the stop sentinels it has queued (`self._stop_sentinels`).
2. `__adjust_dynamic_workers` returns at once when `self._stop_sentinels` is not zero. The pool does not resize after stop sentinels are queued.
3. `stop_tree()` queues `len(self._workers) - self._stop_sentinels` sentinels, so a worker never gets a second one.

The node-error path is unchanged by this: on an error, no stop sentinel is queued until `queue.join()` has returned, so `_stop_sentinels` is still 0 while workers adjust. `tests/test_stop_on_error.py` (PR #30) passes unchanged. A simpler fix, "skip the adjust whenever `_stop` is set", was tried and **breaks** `test_run_does_not_hang_when_a_node_fails_after_the_pool_resized` (it leaves 8 `None`s in the queue). Do not use it.

This changes R4's "puts one `None` sentinel per worker" in one case only: a second `stop_tree()` call (or the internal end-of-run shutdown after a user stop) queues no extra sentinel for a worker that already has one. On 0.3.7 that case hung, so no working caller sees a difference.

## Review Focus

1. **A user `stop_tree()` from inside a node while other workers are idle or busy.** The run must end and every worker must exit (no `None` left in the queue, no live worker task). Pinned in Task 2 by `test_user_stop_inside_node_ends_the_run[run|yielding]`, and the status side in Task 3 by `test_status_cancelled_by_user[run|yielding]`.
2. **Two user `stop_tree()` calls, or one before the internal shutdown.** Status changes are idempotent and the run must not hang. Pinned in Task 2 by `test_second_user_stop_does_not_hang`, and in Task 3 by `test_second_user_stop_keeps_cancelled`.
3. **A tree whose only root fails at once.** `queue.join()` returns quickly, and the status must be `FAILED`, not `COMPLETED`. Pinned in Task 3 by `test_status_failed_when_only_root_fails[run|yielding]`.
4. **`yielding()` items after the shutdown.** A consumer may read the status on every item. It must only see `RUNNING` or a terminal value, and never `RUNNING` after a terminal value. Pinned in Task 3 by `test_yielding_status_never_returns_to_running`.
5. **`RunStatus` as a `str`.** `json.dumps(executor.status)` gives `'"completed"'` and `executor.status.value` gives `"completed"`. Pinned in Task 1 by `test_run_status_serializes_as_its_value`, and on a real executor in Task 3 by `test_status_completed`.

## File Structure

- Create `grafo/state.py`: `RunStatus` only. Sibling cards add `NodeStatus` and `Event` here later.
- Modify `grafo/__init__.py`: import and export `RunStatus`.
- Modify `grafo/executor.py`: Task 2 adds the stop-sentinel count; Task 3 adds `_status`, the `status` property, `__shutdown()`, `__mark_running()`, `__mark_ended()`, and the new public `stop_tree()`.
- Modify `docs/api-reference/executor.md`: document `status`, `RunStatus` and the `stop_tree` status rule.
- Create `tests/test_run_status.py`: grows in each task. Task 1 creates it, Tasks 2 and 3 append to it.

---

### Task 1: `RunStatus` enum and its export

**Files:**
- Create: `grafo/state.py`
- Modify: `grafo/__init__.py:1-4`
- Test: `tests/test_run_status.py` (create)

**Interfaces:**
- Consumes: nothing.
- Produces: `grafo.state.RunStatus`, also importable as `from grafo import RunStatus`. Members, in order: `CREATED="created"`, `RUNNING="running"`, `PAUSING="pausing"`, `PAUSED="paused"`, `COMPLETED="completed"`, `FAILED="failed"`, `CANCELLED="cancelled"`.

- [ ] **Step 1: Write the failing tests**

Create `tests/test_run_status.py` with exactly this content:

```python
"""`TreeExecutor.status` tells a caller where a run is: not started, running,
or ended as completed, failed or cancelled."""

import json

import grafo
import grafo.state
from grafo import RunStatus

# --- RunStatus ---------------------------------------------------------------


def test_run_status_members_and_values():
    assert [(member.name, member.value) for member in RunStatus] == [
        ("CREATED", "created"),
        ("RUNNING", "running"),
        ("PAUSING", "pausing"),
        ("PAUSED", "paused"),
        ("COMPLETED", "completed"),
        ("FAILED", "failed"),
        ("CANCELLED", "cancelled"),
    ]
    assert RunStatus.COMPLETED == "completed"
    assert issubclass(RunStatus, str)


def test_run_status_serializes_as_its_value():
    assert json.dumps(RunStatus.COMPLETED) == '"completed"'
    assert RunStatus.COMPLETED.value == "completed"


def test_run_status_exported_from_package():
    assert "RunStatus" in grafo.__all__
    assert grafo.RunStatus is grafo.state.RunStatus
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `timeout 300 uv run pytest -q tests/test_run_status.py`
Expected: collection error, `ImportError: cannot import name 'RunStatus' from 'grafo'` (and `ModuleNotFoundError` for `grafo.state`).

- [ ] **Step 3: Create `grafo/state.py`**

```python
"""Run-level state types for grafo.

Sibling cards add `NodeStatus` and `Event` to this module.
"""

from enum import Enum


class RunStatus(str, Enum):
    """
    Where a `TreeExecutor` run is.

    Subclasses `str` (not `enum.StrEnum`, which needs Python 3.11), so
    `RunStatus.COMPLETED == "completed"` and `json.dumps(status)` gives
    `'"completed"'`. Use `.value` for the plain string, never `f"{status}"`:
    its output for a `(str, Enum)` mixin differs between Python versions.
    """

    CREATED = "created"
    RUNNING = "running"
    PAUSING = "pausing"
    PAUSED = "paused"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
```

- [ ] **Step 4: Export `RunStatus` from the package**

Replace the whole content of `grafo/__init__.py` (today 4 lines) with:

```python
from .components import Chunk, Node
from .executor import TreeExecutor
from .state import RunStatus

__all__ = ["Chunk", "Node", "RunStatus", "TreeExecutor"]
```

- [ ] **Step 5: Run the tests to verify they pass**

Run: `timeout 300 uv run pytest -q tests/test_run_status.py`
Expected: `3 passed`.

- [ ] **Step 6: Run all gates**

Run: `timeout 300 uv run pytest -q tests/ && uv run ruff check . && uv run ruff format --check .`
Expected: all tests pass (the 32 existing ones plus 3 new), `All checks passed!`, and no file would be reformatted.

- [ ] **Step 7: Commit**

```bash
git add grafo/state.py grafo/__init__.py tests/test_run_status.py
git commit -m "feat: add the RunStatus enum"
```

---

### Task 2: a user `stop_tree()` during a run ends the run

This is the prerequisite fix explained in "Deviation from the spec". Read that section first.

**Files:**
- Modify: `grafo/executor.py:48` (`__init__`), `grafo/executor.py:104-105` (`__adjust_dynamic_workers`), `grafo/executor.py:194-200` (`stop_tree`)
- Test: `tests/test_run_status.py` (replace the header, append tests)

**Interfaces:**
- Consumes: `RunStatus` from Task 1 (only through the test file's imports).
- Produces: `TreeExecutor._stop_sentinels: int`, the number of stop sentinels already queued. Task 3 keeps it and moves the sentinel loop into `__shutdown()`. Test helpers `make(name, ran, delay=0.0, fail=False, on_after_run=None) -> Node`, `drive(executor, mode) -> list` (mode is `"run"` or `"yielding"`), `live_workers() -> list[asyncio.Task]`, and the constant `MODES = ["run", "yielding"]`. Task 3's tests use all four.

- [ ] **Step 1: Replace the header of the test file with the full imports and the helpers**

In `tests/test_run_status.py`, replace everything **above** the line `# --- RunStatus ---...` (the module docstring and the three imports) with:

```python
"""`TreeExecutor.status` tells a caller where a run is: not started, running,
or ended as completed, failed or cancelled."""

import asyncio
import json

import pytest
from conftest import create_node

import grafo
import grafo.state
from grafo import Node, RunStatus, TreeExecutor

MODES = ["run", "yielding"]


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


def live_workers() -> list[asyncio.Task]:
    """Worker tasks that have not exited yet, tracked or popped."""
    return [
        task
        for task in asyncio.all_tasks()
        if "__worker" in task.get_coro().__qualname__ and not task.done()
    ]
```

The three `RunStatus` tests below that line stay as they are.

- [ ] **Step 2: Append the failing tests**

Append to the end of `tests/test_run_status.py`:

```python
# --- a user stop_tree() ends the run -----------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_user_stop_inside_node_ends_the_run(mode):
    """A node calls stop_tree() while a sibling still runs and the pool has
    grown. The run must end, and every worker must exit through its sentinel."""
    ran: list[str] = []

    async def stopper(node: Node) -> str:
        await asyncio.sleep(0.05)  # slow has started and the pool has grown
        await executor.stop_tree()
        return node.uuid

    root = make("root", ran)
    slow = make("slow", ran, delay=0.2)
    await root.connect(slow)
    await slow.connect(make("slow.child", ran))
    await root.connect(create_node("stopper", stopper, timeout=5))
    executor = TreeExecutor(roots=[root])

    await drive(executor, mode)

    assert executor.errors == []
    assert "slow" in ran
    assert "slow.child" not in ran
    assert executor._queue.qsize() == 0
    await asyncio.sleep(0)
    assert live_workers() == []


@pytest.mark.asyncio
async def test_second_user_stop_does_not_hang():
    ran: list[str] = []

    async def stopper(node: Node) -> str:
        await asyncio.sleep(0.05)
        await executor.stop_tree()
        await executor.stop_tree()
        return node.uuid

    root = make("root", ran)
    await root.connect(make("slow", ran, delay=0.2))
    await root.connect(create_node("stopper", stopper, timeout=5))
    executor = TreeExecutor(roots=[root])

    await drive(executor, "run")

    assert executor._queue.qsize() == 0
    await asyncio.sleep(0)
    assert live_workers() == []


@pytest.mark.asyncio
async def test_user_stop_after_wait_for_timeout_lets_workers_exit():
    ran: list[str] = []
    executor = TreeExecutor(roots=[make("root", ran, delay=0.3)])

    with pytest.raises(asyncio.TimeoutError):
        await asyncio.wait_for(executor.run(), timeout=0.05)
    await executor.stop_tree()

    # the root finishes, then every worker takes its sentinel and exits
    await asyncio.wait_for(
        asyncio.gather(*executor._workers, return_exceptions=True), timeout=2.0
    )
    await asyncio.sleep(0)
    assert live_workers() == []
    assert ran == ["root"]
```

- [ ] **Step 3: Run the tests to verify they fail**

Run: `timeout 300 uv run pytest -q tests/test_run_status.py`
Expected: 3 failed, 4 passed. The failures are `test_user_stop_inside_node_ends_the_run[run]`, `test_user_stop_inside_node_ends_the_run[yielding]` and `test_second_user_stop_does_not_hang`, each with `TimeoutError` (the run hangs and `drive`'s 3 s `wait_for` fires). `test_user_stop_after_wait_for_timeout_lets_workers_exit` already passes on 0.3.7 (one worker, no resize); it pins that the fix keeps it working.

- [ ] **Step 4: Add the sentinel counter in `__init__`**

In `grafo/executor.py`, replace:

```python
        self._stop: asyncio.Event = asyncio.Event()
```

with:

```python
        self._stop: asyncio.Event = asyncio.Event()
        # ? REASON: stop sentinels already queued. Once any are queued the pool
        # must not resize: its own pops and sentinels would mix with them and
        # leave some unconsumed, so queue.join() would never return.
        self._stop_sentinels = 0
```

- [ ] **Step 5: Stop resizing the pool once stop sentinels are queued**

In `__adjust_dynamic_workers`, replace:

```python
        async with self._lock:
            if self._queue.qsize() > len(self._workers):
```

with:

```python
        async with self._lock:
            if self._stop_sentinels:
                return
            if self._queue.qsize() > len(self._workers):
```

Do **not** use `if self._stop.is_set(): return` here. It breaks `tests/test_stop_on_error.py::test_run_does_not_hang_when_a_node_fails_after_the_pool_resized`.

- [ ] **Step 6: Queue at most one stop sentinel per worker**

Replace the whole `stop_tree` method:

```python
    async def stop_tree(self):
        """
        Gracefully stops all workers.
        """
        self._stop.set()
        for _ in range(len(self._workers)):
            self._queue.put_nowait(None)
```

with:

```python
    async def stop_tree(self):
        """
        Gracefully stops all workers.
        """
        self._stop.set()
        # ? REASON: each worker takes exactly one sentinel. Workers that already
        # got theirs get no second one: an unconsumed sentinel would keep
        # queue.join() waiting forever.
        for _ in range(len(self._workers) - self._stop_sentinels):
            self._queue.put_nowait(None)
        self._stop_sentinels = max(self._stop_sentinels, len(self._workers))
```

- [ ] **Step 7: Run the tests to verify they pass**

Run: `timeout 300 uv run pytest -q tests/test_run_status.py`
Expected: `7 passed`, in about 1 s.

- [ ] **Step 8: Run all gates**

Run: `timeout 300 uv run pytest -q tests/ && uv run ruff check . && uv run ruff format --check .`
Expected: all tests pass (in particular every test in `tests/test_stop_on_error.py` and `tests/test_dynamic_workers.py`), `All checks passed!`, no file would be reformatted.

- [ ] **Step 9: Commit**

```bash
git add grafo/executor.py tests/test_run_status.py
git commit -m "fix: let a user stop_tree() during a run end the run instead of hanging"
```

---

### Task 3: `TreeExecutor.status`, its transitions, and the docs

**Files:**
- Modify: `grafo/executor.py` (import, `__init__`, a property after `errors`, `stop_tree` split, `run()`, `yielding()`)
- Modify: `docs/api-reference/executor.md` (after the `errors` section, lines 91-107; the `stop_tree` section, lines 209-234)
- Test: `tests/test_run_status.py` (append)

**Interfaces:**
- Consumes: `RunStatus` (Task 1); `self._stop_sentinels` (Task 2); the test helpers `make`, `drive`, `live_workers`, `MODES` (Task 2).
- Produces: `TreeExecutor.status -> RunStatus` (read-only property); private `TreeExecutor.__shutdown() -> None` (async), `__mark_running() -> None`, `__mark_ended() -> None`. The sibling event-log card hooks its `run_started` / `completed` / `failed` / `cancelled` events into `__mark_running`, `__mark_ended` and `stop_tree`.

- [ ] **Step 1: Append the failing tests**

Append to the end of `tests/test_run_status.py`:

```python
# --- TreeExecutor.status -----------------------------------------------------


def test_status_is_created_after_init():
    executor = TreeExecutor(roots=[make("solo", [])])
    assert executor.status is RunStatus.CREATED


def test_status_is_read_only():
    executor = TreeExecutor(roots=[make("solo", [])])
    with pytest.raises(AttributeError):
        executor.status = RunStatus.COMPLETED


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_status_is_running_inside_node(mode):
    seen: list[RunStatus] = []

    async def probe(node: Node) -> str:
        seen.append(executor.status)
        return node.uuid

    executor = TreeExecutor(roots=[create_node("root", probe, timeout=5)])

    if mode == "run":
        await asyncio.wait_for(executor.run(), timeout=3.0)
    else:
        consumer_seen: list[RunStatus] = []

        async def collect() -> None:
            async for _ in executor.yielding():
                consumer_seen.append(executor.status)

        await asyncio.wait_for(collect(), timeout=3.0)
        assert consumer_seen[0] is RunStatus.RUNNING

    assert seen == [RunStatus.RUNNING]
    assert executor.status is RunStatus.COMPLETED


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_status_completed(mode):
    ran: list[str] = []
    root = make("root", ran)
    await root.connect(make("c1", ran))
    await root.connect(make("c2", ran))
    executor = TreeExecutor(roots=[root])

    await drive(executor, mode)

    assert sorted(ran) == ["c1", "c2", "root"]
    assert executor.errors == []
    assert executor.status is RunStatus.COMPLETED
    assert json.dumps(executor.status) == '"completed"'
    assert executor.status.value == "completed"


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_status_completed_when_hook_disconnects_join(mode):
    """root -> a -> join and root -> b -> join. root's on_after_run hook
    disconnects b, so b never runs and join never gets all its parent events."""
    ran: list[str] = []

    async def drop_b() -> None:
        await root.disconnect(b)

    root = make("root", ran, on_after_run=drop_b)
    a = make("a", ran)
    b = make("b", ran)
    join = make("join", ran)
    await root.connect(a)
    await root.connect(b)
    await a.connect(join)
    await b.connect(join)
    executor = TreeExecutor(roots=[root])

    await drive(executor, mode)

    assert "b" not in ran
    assert "join" not in ran
    assert ran == ["root", "a"]
    assert executor.errors == []
    assert executor.status is RunStatus.COMPLETED


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_status_failed(mode):
    ran: list[str] = []
    root = make("root", ran)
    await root.connect(make("good", ran))
    await root.connect(make("bad", ran, fail=True))
    executor = TreeExecutor(roots=[root])

    await drive(executor, mode)

    assert len(executor.errors) == 1
    assert isinstance(executor.errors[0], ValueError)
    assert executor.status is RunStatus.FAILED


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_status_failed_when_only_root_fails(mode):
    ran: list[str] = []
    executor = TreeExecutor(roots=[make("root", ran, fail=True)])

    output = await drive(executor, mode)

    assert output == []
    assert len(executor.errors) == 1
    assert executor.status is RunStatus.FAILED


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_status_cancelled_by_user(mode):
    """A node calls stop_tree() while a sibling is still running. The status
    flips to CANCELLED at once and stays so when the run ends."""
    ran: list[str] = []
    seen: list[RunStatus] = []

    async def stopper(node: Node) -> str:
        ran.append(node.uuid)
        await asyncio.sleep(0.05)  # slow has started and the pool has grown
        await executor.stop_tree()
        seen.append(executor.status)
        return node.uuid

    root = make("root", ran)
    slow = make("slow", ran, delay=0.2)
    await root.connect(slow)
    await slow.connect(make("slow.child", ran))
    await root.connect(create_node("stopper", stopper, timeout=5))
    executor = TreeExecutor(roots=[root])

    await drive(executor, mode)

    assert seen == [RunStatus.CANCELLED]
    assert executor.status is RunStatus.CANCELLED
    assert executor.errors == []
    assert "slow" in ran
    assert "slow.child" not in ran


@pytest.mark.asyncio
async def test_second_user_stop_keeps_cancelled():
    ran: list[str] = []
    seen: list[RunStatus] = []

    async def stopper(node: Node) -> str:
        await asyncio.sleep(0.05)
        await executor.stop_tree()
        await executor.stop_tree()
        seen.append(executor.status)
        return node.uuid

    root = make("root", ran)
    await root.connect(make("slow", ran, delay=0.2))
    await root.connect(create_node("stopper", stopper, timeout=5))
    executor = TreeExecutor(roots=[root])

    await drive(executor, "run")
    await executor.stop_tree()

    assert seen == [RunStatus.CANCELLED]
    assert executor.status is RunStatus.CANCELLED


@pytest.mark.asyncio
async def test_status_cancelled_after_wait_for_timeout():
    ran: list[str] = []
    executor = TreeExecutor(roots=[make("root", ran, delay=0.3)])

    with pytest.raises(asyncio.TimeoutError):
        await asyncio.wait_for(executor.run(), timeout=0.05)
    # run() was cancelled before its end, so nothing decided a terminal status
    assert executor.status is RunStatus.RUNNING

    await executor.stop_tree()
    assert executor.status is RunStatus.CANCELLED

    await asyncio.wait_for(
        asyncio.gather(*executor._workers, return_exceptions=True), timeout=2.0
    )
    assert executor.status is RunStatus.CANCELLED


@pytest.mark.asyncio
async def test_failed_beats_cancelled():
    """late_bad is already running when the user stops the tree, so it still
    finishes and raises. The error wins over the cancel."""
    ran: list[str] = []

    async def stopper(node: Node) -> str:
        await asyncio.sleep(0.05)  # late_bad must be running before the stop
        await executor.stop_tree()
        return node.uuid

    root = make("root", ran)
    await root.connect(create_node("stopper", stopper, timeout=5))
    await root.connect(make("late_bad", ran, delay=0.15, fail=True))
    executor = TreeExecutor(roots=[root])

    await drive(executor, "run")

    assert "late_bad" in ran
    assert len(executor.errors) == 1
    assert executor.status is RunStatus.FAILED


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_stop_before_run_stays_cancelled(mode):
    ran: list[str] = []
    root = make("root", ran)
    await root.connect(make("child", ran))
    executor = TreeExecutor(roots=[root])

    await executor.stop_tree()
    assert executor.status is RunStatus.CANCELLED

    output = await drive(executor, mode)

    assert output == []
    assert ran == []
    assert executor.status is RunStatus.CANCELLED


@pytest.mark.asyncio
async def test_stop_after_completion_keeps_completed():
    ran: list[str] = []
    executor = TreeExecutor(roots=[make("root", ran)])

    await drive(executor, "run")
    assert executor.status is RunStatus.COMPLETED

    await executor.stop_tree()
    assert executor.status is RunStatus.COMPLETED


@pytest.mark.asyncio
async def test_yielding_status_never_returns_to_running():
    """Every status a yielding() consumer reads is RUNNING or terminal, and
    once it is terminal it never goes back to RUNNING."""
    ran: list[str] = []
    root = make("root", ran)
    for i in range(3):
        await root.connect(make(f"c{i}", ran, delay=0.01 * i))
    await root.connect(make("bad", ran, delay=0.02, fail=True))
    executor = TreeExecutor(roots=[root])
    seen: list[RunStatus] = []

    async def collect() -> None:
        async for _ in executor.yielding():
            seen.append(executor.status)

    await asyncio.wait_for(collect(), timeout=3.0)
    seen.append(executor.status)

    terminal = {RunStatus.COMPLETED, RunStatus.FAILED, RunStatus.CANCELLED}
    assert set(seen) <= terminal | {RunStatus.RUNNING}
    first_terminal = next(i for i, s in enumerate(seen) if s in terminal)
    assert all(s in terminal for s in seen[first_terminal:])
    assert seen[-1] is RunStatus.FAILED


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_no_roots_keeps_created(mode):
    executor = TreeExecutor(roots=[])

    with pytest.raises(ValueError):
        await drive(executor, mode)

    assert executor.status is RunStatus.CREATED
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `timeout 300 uv run pytest -q tests/test_run_status.py`
Expected: `23 failed, 7 passed`. The 7 tests from Tasks 1-2 pass. `test_status_is_read_only` fails with `Failed: DID NOT RAISE AttributeError`, because assigning a plain attribute named `status` works today. Every other new test fails with `AttributeError: 'TreeExecutor' object has no attribute 'status'`.

- [ ] **Step 3: Import `RunStatus` in the executor**

In `grafo/executor.py`, replace:

```python
from .components import Chunk, Node
```

with:

```python
from .components import Chunk, Node
from .state import RunStatus
```

- [ ] **Step 4: Initialise the status**

In `__init__`, replace:

```python
        self._stop_sentinels = 0
```

with:

```python
        self._stop_sentinels = 0
        self._status: RunStatus = RunStatus.CREATED
```

- [ ] **Step 5: Add the read-only `status` property after `errors`**

Replace:

```python
    @property
    def errors(self) -> list[Exception]:
        return self._errors
```

with:

<!-- fmt:off -->
```python
    @property
    def errors(self) -> list[Exception]:
        return self._errors

    @property
    def status(self) -> RunStatus:
        """Where the run is. Read-only; reading it never changes state."""
        return self._status
```
<!-- fmt:on -->

- [ ] **Step 6: Split `stop_tree()` into the internal shutdown and the public stop**

Replace the whole `stop_tree` method (as left by Task 2):

```python
    async def stop_tree(self):
        """
        Gracefully stops all workers.
        """
        self._stop.set()
        # ? REASON: each worker takes exactly one sentinel. Workers that already
        # got theirs get no second one: an unconsumed sentinel would keep
        # queue.join() waiting forever.
        for _ in range(len(self._workers) - self._stop_sentinels):
            self._queue.put_nowait(None)
        self._stop_sentinels = max(self._stop_sentinels, len(self._workers))
```

with:

<!-- fmt:off -->
```python
    async def __shutdown(self):
        """
        Stops the tree: no new node starts, and each worker gets one None
        sentinel. Workers that already got theirs get no second one, because
        an unconsumed sentinel would keep queue.join() waiting forever.
        """
        self._stop.set()
        for _ in range(len(self._workers) - self._stop_sentinels):
            self._queue.put_nowait(None)
        self._stop_sentinels = max(self._stop_sentinels, len(self._workers))

    def __mark_running(self):
        """CREATED -> RUNNING. A run stopped before it started stays CANCELLED."""
        if self._status is RunStatus.CREATED:
            self._status = RunStatus.RUNNING

    def __mark_ended(self):
        """
        Decides the terminal status when a run ends. A node error gives FAILED,
        even after a user stop. Otherwise RUNNING becomes COMPLETED and
        CANCELLED stays CANCELLED. A terminal status never changes again.
        """
        if self._status not in (RunStatus.RUNNING, RunStatus.CANCELLED):
            return
        if self._errors:
            self._status = RunStatus.FAILED
        elif self._status is RunStatus.RUNNING:
            self._status = RunStatus.COMPLETED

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
<!-- fmt:on -->

- [ ] **Step 7: Set RUNNING and the terminal status in `run()`**

In `run()`, replace:

```python
        if len(self._workers) == 0:
            raise ValueError("No workers were created.")

        logger.info(
```

with:

```python
        if len(self._workers) == 0:
            raise ValueError("No workers were created.")
        self.__mark_running()

        logger.info(
```

This text appears twice, once in `run()` and once in `yielding()`. Apply it to **both**.

Then, in `run()` only, replace:

```python
        await self._queue.join()
        await self.stop_tree()
        await asyncio.gather(*self._workers, return_exceptions=True)

        end_time = time.time()
```

with:

```python
        await self._queue.join()
        await self.__shutdown()
        await asyncio.gather(*self._workers, return_exceptions=True)
        self.__mark_ended()

        end_time = time.time()
```

- [ ] **Step 8: Set the terminal status in `yielding()` after the final drain**

In `yielding()`, replace:

```python
        await self._queue.join()
        await self.stop_tree()
        await asyncio.gather(*self._workers, return_exceptions=True)

        # ? REASON: Yield any remaining results safely
        while self._output:
            yield self._output.pop(0)
```

with:

```python
        await self._queue.join()
        await self.__shutdown()
        await asyncio.gather(*self._workers, return_exceptions=True)

        # ? REASON: Yield any remaining results safely
        while self._output:
            yield self._output.pop(0)
        self.__mark_ended()
```

After this step, `grep -n "self.stop_tree()" grafo/executor.py` must print nothing: the executor itself never calls the public `stop_tree()`.

- [ ] **Step 9: Run the tests to verify they pass**

Run: `timeout 300 uv run pytest -q tests/test_run_status.py`
Expected: `30 passed`, in about 2 s. Run it three times to check for flakiness; all three runs must pass.

- [ ] **Step 10: Document `status` in `docs/api-reference/executor.md`**

Insert this block after the `errors` section's example (after the closing ```` ``` ```` of the `executor.errors` example, line 107) and before `## Methods`:

````markdown
### status

```python
@property
def status(self) -> RunStatus:
    """Where the run is. Read-only; reading it never changes state."""
```

`RunStatus` is a `str` enum, importable as `from grafo import RunStatus`:

| Member | Value | Meaning |
|---|---|---|
| `CREATED` | `"created"` | The executor exists and no run has started. |
| `RUNNING` | `"running"` | `run()` or `yielding()` is running nodes. |
| `PAUSING` | `"pausing"` | Reserved for a later release. Not set yet. |
| `PAUSED` | `"paused"` | Reserved for a later release. Not set yet. |
| `COMPLETED` | `"completed"` | The run ended with no node error and no user `stop_tree()` call. |
| `FAILED` | `"failed"` | The run ended and at least one node raised (`executor.errors` is not empty). |
| `CANCELLED` | `"cancelled"` | The user called `stop_tree()` before the run ended, and no node raised. |

Rules:

- `status` is `RUNNING` from before the first node starts until the run ends. A node coroutine that reads it sees `RUNNING`. For `yielding()`, this starts on the first iteration, not when `yielding()` is called.
- The terminal status is set before `run()` returns, and before `yielding()` stops after its last item.
- A node that is never reached (for example, a hook disconnected one of its parents) does not change the outcome: the run still ends `COMPLETED`.
- A user `stop_tree()` call sets `CANCELLED` at once. If a node that was still running then raises, the run ends `FAILED`: an error always wins over a cancel.
- A terminal status (`COMPLETED`, `FAILED`, `CANCELLED`) never changes again.
- `RunStatus.COMPLETED == "completed"`, and `json.dumps(executor.status)` gives `'"completed"'`. Use `executor.status.value` for the plain string. Do not use `f"{executor.status}"`: its output differs between Python versions.

**Example:**
```python
from grafo import RunStatus

await executor.run()

if executor.status is RunStatus.FAILED:
    print(f"{len(executor.errors)} node(s) failed")
```

````

- [ ] **Step 11: Document the status rule in the `stop_tree` section**

In `docs/api-reference/executor.md`, replace:

````markdown
```python
async def stop_tree(self) -> None:
    """
    Gracefully stop tree execution.

    Signals workers to stop processing new nodes.
    """
```
````

with:

````markdown
```python
async def stop_tree(self) -> None:
    """
    Gracefully stop tree execution.

    Signals workers to stop processing new nodes. Running nodes finish;
    no new node starts.
    """
```

Calling `stop_tree()` yourself sets `executor.status` to `RunStatus.CANCELLED` at once, if the run has not ended yet (`CREATED` or `RUNNING`). If a node that was still running raises after that, the run ends `FAILED`. A call after the run has ended does not change `status`. If you call `stop_tree()` before `run()`, the later `run()` runs no node and returns `[]`, and `status` stays `CANCELLED`.
````

Then, in the same section, after the `run_with_timeout` example (it ends with `await executor.stop_tree()` and a closing ```` ``` ````), add:

````markdown

After `stop_tree()` returns in this example, `executor.status` is `RunStatus.CANCELLED`, even though `run()` never reached its end.
````

- [ ] **Step 12: Run all gates**

Run: `timeout 300 uv run pytest -q tests/ && uv run ruff check . && uv run ruff format --check .`
Expected: all tests pass (32 existing + 30 in `tests/test_run_status.py` = 62), `All checks passed!`, no file would be reformatted.

- [ ] **Step 13: Commit**

```bash
git add grafo/executor.py docs/api-reference/executor.md tests/test_run_status.py
git commit -m "feat: add TreeExecutor.status"
```

---

## Self-review against the spec

| Spec item | Where |
|---|---|
| R1 enum, order, values, `str` subclass, no `StrEnum` | Task 1 (`state.py`, T1 `test_run_status_members_and_values`) |
| R1/P7 export | Task 1 (`__init__.py`, T2 `test_run_status_exported_from_package`) |
| R2 read-only property, never raises | Task 3 Step 5, T4 `test_status_is_read_only` |
| R3 row 1 CREATED | Task 3 Step 4, T3 `test_status_is_created_after_init` |
| R3 row 2 / note 1 RUNNING inside a node and for the yielding consumer | Task 3 Step 7, T5 `test_status_is_running_inside_node` |
| R3 row 3 COMPLETED, R4 internal shutdown does not cancel | Task 3 Steps 6-8, T6 `test_status_completed` |
| R3 note 3 / P1 hook disconnects a join | T7 `test_status_completed_when_hook_disconnects_join` (no new code) |
| R3 row 4 FAILED | `__mark_ended`, T8 `test_status_failed`, `test_status_failed_when_only_root_fails` |
| R3 row 5 / R4 CANCELLED at once | public `stop_tree`, T9 `test_status_cancelled_by_user`, T10 `test_status_cancelled_after_wait_for_timeout` |
| R3 note 4 FAILED beats CANCELLED | `__mark_ended`, T11 `test_failed_beats_cancelled` |
| R3 note 5 COMPLETED never replaces CANCELLED | `__mark_ended` (`elif RUNNING`), T9 |
| R3 note 6 / R4 terminal stays | `stop_tree` guard, `__mark_ended` guard, T13 `test_stop_after_completion_keeps_completed`, `test_second_user_stop_keeps_cancelled` |
| R4 CREATED branch | `__mark_running` only from CREATED, T12 `test_stop_before_run_stays_cancelled[run|yielding]` |
| R5 no change for other callers | Gate step: the whole existing suite passes unchanged |
| Error path: no roots keeps CREATED | `__mark_running` after the worker check, T14 `test_no_roots_keeps_created[run|yielding]` |
| Docs | Task 3 Steps 10-11 |

The planner ran every code block in this plan on a scratch copy of the worktree. After each task the gates passed, on Python 3.13 and (for `tests/test_run_status.py`) on 3.10. The Task 2 tests fail without the Task 2 fix, as Step 3 of Task 2 says.

<!-- task-pipeline: validated -->
