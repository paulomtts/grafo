# Spec: `NodeStatus`, `Node.status` and `Node.runs`

- Card: `79233229-ee24-49f8-91ae-dffc757d14fe` ("feat: node status and run count"). Blocked by `71dec6f8` ("feat: RunStatus and ex.status"), which is done: commits `4391ae2`, `ffeb55c`, `b5e06df`.
- Parent card: `bafb2eb7-0fa7-4655-9995-a69105d7d286` ("Run status and event log"). Grandparent: `e0ae835d` ("Durable runs").
- The parent has **no design spec file** in this repository. Its constraints live in the parent card's description. The sibling spec `docs/superpowers/specs/feat-runstatus-and-ex-71dec6f8.md` numbers them P1-P7 at its lines 5-12. This spec uses the same numbers and cites that file:
  - **P1** (sibling spec line 6): "a run that ends with nodes it never reached (a hook disconnected a branch) is COMPLETED and those nodes stay `pending`". The run-status half was done by `71dec6f8`. The "stay `pending`" half belongs to this card (sibling spec line 126).
  - **P3** (line 8): no new runtime dependency (`dependencies = []`).
  - **P4** (line 9): the API only grows. `run()` and `yielding()` keep their return types, and code that uses none of the new features behaves exactly as on 0.3.7.
  - **P5** (line 10): Python >= 3.10.
  - **P6** (line 11): one node failure stops the whole tree (no new node starts anywhere, running nodes finish, nothing is cancelled).
  - **P7** (line 12): export every new public name from `grafo/__init__.py`.
- Inherited from the sibling card's implementation: `grafo/state.py` holds `RunStatus(str, Enum)` (lines 8-24) and its docstring says sibling cards add `NodeStatus` to the module (line 3).
- Kind: new feature, additive.

## Goal

After (or during) a run, a caller can read `node.status` to learn where each node is (never queued, queued, running, finished, failed) and `node.runs` to learn how many times the node started.

## Required behaviour

### R1: the `NodeStatus` enum

- `grafo/state.py` defines `class NodeStatus(str, Enum)` with exactly these members and values, in this order:

  | Member | Value |
  |---|---|
  | `PENDING` | `"pending"` |
  | `READY` | `"ready"` |
  | `RUNNING` | `"running"` |
  | `DONE` | `"done"` |
  | `FAILED` | `"failed"` |

- It subclasses `str` and `Enum`, not `enum.StrEnum` (P5), in the same style as `RunStatus`, with a docstring that says what each member means. `NodeStatus.DONE == "done"` is `True`, and `json.dumps(NodeStatus.DONE) == '"done"'`. No code or test may depend on `f"{status}"` (see the `RunStatus` docstring, `grafo/state.py:13-16`).
- Update the module docstring (`grafo/state.py:1-4`) so it no longer says a sibling card adds `NodeStatus`. It still says a sibling card adds `Event`.
- `from grafo import NodeStatus` works, and `"NodeStatus"` is in `grafo.__all__` (P7). Keep `__all__` sorted: `["Chunk", "Node", "NodeStatus", "RunStatus", "TreeExecutor"]`.
- No new dependency (P3).

### R2: the `Node.status` and `Node.runs` attributes

- Every new `Node` has `node.status is NodeStatus.PENDING` and `node.runs == 0`, set in `Node.__init__`.
- Both are plain public attributes, not properties. User code may read them at any time, and reading never raises.
- The running-node guard in `Node.__setattr__` (`grafo/components.py:122-132`) raises `SafeExecutionError` for any attribute other than `_level`, `_is_running` and `_output` while `_is_running` is `True`. `status` and `runs` must be added to that allow list. Assigning `node.status` or `node.runs` while the node is running must not raise. All other attributes stay guarded exactly as today (P4).
- `Node.__repr__` does not change.

### R3: transitions made by `TreeExecutor`

The executor (`grafo/executor.py`), not `Node`, changes these attributes. Both `run()` and `yielding()` follow the same rules.

| Event | `status` becomes | `runs` |
|---|---|---|
| The node is put on the executor's work queue: a root at the start of `run()` / `yielding()` (`executor.py:254-257`, `290-293`), or a child whose parents are all done (`executor.py:172-176`) | `READY` | unchanged |
| A worker takes the node off the queue and starts it, that is, the stop flag is not set (`executor.py:147-153`) and the worker is about to call `node.run()` / `node.run_yielding()` (`executor.py:161-166`) | `RUNNING` | `+= 1` |
| `node.run()` returns, or `node.run_yielding()` is fully consumed, without an exception | `DONE` | unchanged |
| Anything in the node's run raises an `Exception` that the worker catches (`executor.py:180-186`): the coroutine, a timeout, a type mismatch, an `on_before_run` / `on_after_run` hook, an `on_before_forward` callback | `FAILED` | unchanged |

Rules:

1. **`RUNNING` and `runs` are set before any user code of that start runs.** That includes `on_before_run`. A node coroutine that reads its own `node.status` sees `RUNNING`, and its own `node.runs` already counts the current start (`1` on the first run).
2. **`DONE` is set only after the whole node run, including `on_after_run`.** Children are enqueued after the node's own status is `DONE`, so a child that reads its parent's status while it runs sees `DONE`.
3. **`FAILED` is set before the stop flag** (`self._stop.set()`, `executor.py:186`), so when the run ends a failed node always reads `FAILED`.
4. **`runs` counts starts, not successes.** A start that fails still counts. Nothing ever resets `runs` or decreases it.
5. **Cycles.** A node can be enqueued again after its run ended, because the worker's `finally` removes it from `_enqueued_nodes` (`executor.py:190`). A node that runs twice goes `PENDING → READY → RUNNING → DONE → READY → RUNNING → DONE` and ends with `runs == 2`.
6. **Never reached stays `PENDING` (P1).** A node that the run never put on the queue keeps `PENDING` and `runs == 0`. That includes a branch a hook disconnected, a join whose parents did not all finish, and the descendants of a failed node (P6: after a failure no child is enqueued, `executor.py:170-171`).
7. **Queued but never started stays `READY`.** After a failure or a user `stop_tree()`, a worker discards queued nodes without starting them (`executor.py:147-153`). Such a node was enqueued, so it keeps `READY` with `runs` unchanged. This is a decision of this spec: `READY` means "was queued and did not start", which the later pause/resume work can use. Do not reset it to `PENDING`.
8. **The `None` worker sentinels** (`executor.py:132`, `215`) are not nodes. No status is set for them.
9. **Nothing else changes.** Return values of `run()` and `yielding()`, the order of yielded items, `executor.errors`, `executor.status`, worker scaling and logging are unchanged (P4). The whole existing suite passes without edits.

Implementation hint, not binding: the three enqueue sites duplicate `put_nowait` + `_enqueued_nodes.add`. A private helper such as `__enqueue(node)` that also sets `READY` removes the duplication. Set `RUNNING` / `runs` right after `self._busy += 1` (`executor.py:155`), `DONE` after the run call returns and before the child loop, and `FAILED` at the top of the `except` block.

### Error paths

- **A node raises.** It reads `FAILED`, its `runs` counts the failed start, its not-yet-queued descendants read `PENDING`, and nodes already queued but not started read `READY`. A sibling that was already running when the error happened finishes (P6) and reads `DONE` or `FAILED` by its own outcome.
- **No roots.** `TreeExecutor(roots=[]).run()` raises as today before any node is queued. No status changes.
- **The run task is cancelled from outside** (`asyncio.CancelledError`, for example by `wait_for`), or the `yielding()` consumer stops early. `CancelledError` is not an `Exception`, so the worker's `except` does not catch it, and a node that was running then may keep `RUNNING`. This card does not repair this (see Out of scope). It must not raise anything new.
- Reading `status` or `runs` never raises.

## Tests

One new test file: `tests/test_node_status.py`. Follow `tests/test_run_status.py`: `import pytest`, `from conftest import create_node`, `from grafo import Node, NodeStatus, TreeExecutor`, a `MODES = ["run", "yielding"]` parametrization and a `drive(executor, mode)` helper that awaits `run()` or fully consumes `yielding()` under `asyncio.wait_for(..., timeout=3.0)`. Async tests use `@pytest.mark.asyncio`. Node coroutines take `node` as a keyword argument (`tests/conftest.py:12-31`). Keep sleeps at or below 0.2 s.

Tiers:
- **unit**: no event loop and no tree run. These tests check an enum, an export, an initial value or the `__setattr__` guard, which are plain Python behaviour.
- **integration (in-process)**: real `Node`s and a real `TreeExecutor` on the pytest-asyncio loop. The transitions come from the worker, the queue and the stop flag working together, so only a real run shows them. There is nothing to mock: the executor is the unit under test.

| # | Test | Tier | Proves |
|---|------|------|--------|
| T1 | `test_node_status_members_and_values` | unit | R1: the five members, in order, with exact values. `issubclass(NodeStatus, str)`. `json.dumps(NodeStatus.DONE) == '"done"'`. `NodeStatus.DONE.value == "done"`. |
| T2 | `test_node_status_exported_from_package` | unit | R1/P7: `"NodeStatus" in grafo.__all__`, `grafo.NodeStatus is grafo.state.NodeStatus`, and `grafo.__all__ == sorted(grafo.__all__)`. |
| T3 | `test_new_node_is_pending_with_zero_runs` | unit | R2: a new `Node` has `status is NodeStatus.PENDING` and `runs == 0`. |
| T4 | `test_status_and_runs_writable_while_running` | unit | R2: set `node._is_running = True` by hand, then `node.status = NodeStatus.DONE` and `node.runs = 3` do not raise, and `node.uuid = "x"` still raises `SafeExecutionError`. Reset `_is_running` to `False` at the end. |
| T5 | `test_statuses_after_normal_run[run]` / `[yielding]` | integration | R3 rows 1-3: root → two children → no errors. Every node reads `DONE` with `runs == 1`. The card's "normal run" test. |
| T6 | `test_node_sees_itself_running[run]` / `[yielding]` | integration | R3 rule 1: the root coroutine records `(node.status, node.runs)`. The record is `[(NodeStatus.RUNNING, 1)]`. A child records its parent's status, and it is `DONE` (rule 2). |
| T7 | `test_yielding_node_statuses[run]` / `[yielding]` | integration | R3 for an async-generator node (`run_yielding()` path): a root whose coroutine is an async generator that yields twice and records its own status on each step. Both records are `RUNNING`. After the run it reads `DONE`, `runs == 1`. |
| T8 | `test_failing_node[run]` / `[yielding]` | integration | R3 row 4 and rule 6 / P6: root → `bad` (raises `ValueError`) → `after`. `bad` reads `FAILED` with `runs == 1`. `after` reads `PENDING` with `runs == 0`. Root reads `DONE`. The card's "failing node" test. |
| T9 | `test_failing_hook_marks_failed` | integration | R3 row 4: a node whose `on_after_run` hook raises reads `FAILED`, `runs == 1`. `run()` only: the catch site is shared. |
| T10 | `test_cycle_runs_twice[run]` / `[yielding]` | integration | R3 rule 5: build the cycle of `test_manual_cycle` (`tests/test_tree_structure.py:199`): `a → b`, and `b`'s coroutine is `cycle_coroutine` (`tests/conftest.py:57`) with `child_node=a`, which connects `b → a` and disconnects `a → b`. Give `a` a fast coroutine (no 1 s sleep) that records `(node.status, node.runs)` on each run. After the run: `a.runs == 2`, `a.status is DONE`, `b.runs == 1`, `b.status is DONE`, and `a`'s records are `[(RUNNING, 1), (RUNNING, 2)]`. The card's cycle test. |
| T11 | `test_unreached_join_stays_pending[run]` / `[yielding]` | integration | R3 rule 6 / P1: `root → x`, `root → y`, `x → join`, `y → join`. Root's `on_after_run` hook disconnects `y` (pattern of `mockup_picker`, `tests/conftest.py:42-47`). `y` and `join` read `PENDING`, `runs == 0`. `root` and `x` read `DONE`. |
| T12 | `test_queued_but_discarded_stays_ready` | integration | R3 rule 7. Shape: one root `top` (one initial worker) with children `bad` then `waiting`, connected in that order. `bad`'s coroutine raises `ValueError` **without any `await` before the raise**, and every node is built with `timeout=None`, so `Node._run` calls the coroutine directly instead of through `asyncio.wait_for` (`components.py:362-367`), which on Python 3.10 wraps it in a new task and suspends. When `top` finishes, its worker enqueues both children and creates the dynamic workers, then takes `bad` from the queue and runs it with no suspension point, so `bad` sets the stop flag before any other worker runs. The same worker then takes `waiting` and discards it. Assert: `bad` reads `FAILED`, `waiting` reads `READY` with `runs == 0`, and `waiting`'s coroutine never ran. `run()` only. The implementer must confirm the shape is deterministic by running the test 30 times (`pytest --count` is not installed, so a loop in the shell). If a suspension point makes it flaky, change the shape, not the assertion. |
| T13 | `test_existing_behaviour_unchanged` | integration | P4/R3 rule 9: a normal run returns the same list of nodes as before (same members), `executor.errors == []` and `executor.status` is `COMPLETED`. This is a guard against the enqueue refactor breaking output. `run()` only. |

The whole existing suite must also pass without edits.

Verification gates: `uv run pytest -q tests/`, `uv run ruff check .`, `uv run ruff format --check .`. Run them under `timeout`, for example `timeout 300 uv run pytest -q tests/`. No type checker is configured.

## Files

- Modify: `grafo/state.py`: add `NodeStatus`, update the module docstring.
- Modify: `grafo/__init__.py`: import and export `NodeStatus` (P7).
- Modify: `grafo/components.py`: import `NodeStatus` from `.state`; set `self.status` and `self.runs` in `Node.__init__` next to `self.metadata` / `self.children` (lines 89-93), before the `# * Inner flags` block; add `"status"` and `"runs"` to the `__setattr__` allow list (line 125).
- Modify: `grafo/executor.py`: set `READY` at the three enqueue sites, `RUNNING` / `runs` and `DONE` / `FAILED` in `__worker` (lines 138-191).
- Modify: `docs/api-reference/node.md`: add `status` and `runs` to the "Properties" section (line 61 on) with the `NodeStatus` table and the R3 rules in short form. Note that only the executor sets them, so calling `node.run()` directly does not change them.
- Create: `tests/test_node_status.py` (T1-T13).

## Out of scope

- Calling `node.run()` or `node.run_yielding()` directly, outside a `TreeExecutor`: `status` and `runs` do not change. The card puts the transitions in the executor.
- Resetting `status` or `runs` when a node is reused in a second executor or a second run. Running the same `TreeExecutor` twice is not supported on 0.3.7 (sibling spec, Out of scope).
- Repairing a node left `RUNNING` when the run task is cancelled from outside or a `yielding()` consumer stops early.
- A `SKIPPED`, `CANCELLED` or `WAITING` node status. Waiting nodes and branch skipping are out of scope for the whole milestone (parent card, "Out of scope everywhere"; sibling spec line 133).
- `RunStatus` and `TreeExecutor.status`: done by sibling card `71dec6f8`. This card must not change their behaviour.
- The injectable clock and the `perf_counter` runtime (`metadata.runtime`): sibling card `25837feb`.
- The `Event` dataclass, `TreeExecutor.events` and any node-level events such as "node started" or "node failed": sibling card `7134fe25`. This card emits no events. It only gives that card the places where node transitions happen.
- Serializing node status. Nothing is serialized in this milestone.
- Pause and resume, and using `READY` nodes to resume a run: a later card in milestone `e0ae835d`.

## Handoff to planner

Two tasks are enough:
1. `NodeStatus` in `grafo/state.py`, its export, `Node.status` / `Node.runs` in `__init__`, and the `__setattr__` allow list. Tests T1-T4.
2. The executor transitions (with the optional `__enqueue` helper), the docs page, and tests T5-T13.

Follow the plan format in `writing-plans.md`.

Review Focus candidates, as input classes the tests do not fully cover:
- A node that fails on its **second** run in a cycle: it must read `FAILED` with `runs == 2`, not `DONE` from the first run.
- A child enqueued by a parent while the stop flag is being set by another worker: the child is either `READY` (queued, then discarded) or `PENDING` (never queued), never `RUNNING` or `DONE` with `runs == 0`.
- A user `stop_tree()` called from inside a node: the calling node still finishes and reads `DONE`, its children stay `PENDING`, and no node status goes back from `DONE` / `FAILED` to an earlier value during the shutdown.
- A node timeout (`asyncio.TimeoutError` from `Node(timeout=...)`): it is an `Exception`, so the node reads `FAILED`.
- User code that writes `node.status` inside its own coroutine: the guard allows it, and the executor's `DONE` / `FAILED` write after the run wins.

---

# NodeStatus, Node.status and Node.runs Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** After (or during) a `TreeExecutor` run, `node.status` (a `NodeStatus`) says where each node is and `node.runs` says how many times it started.

**Architecture:** `NodeStatus(str, Enum)` joins `RunStatus` in `grafo/state.py` and is exported from `grafo`. `Node.__init__` sets `status = PENDING` and `runs = 0`, and the running-node guard in `Node.__setattr__` lets both through. `TreeExecutor` makes every transition: a private `__enqueue(node)` helper sets `READY` at all three enqueue sites, and `__worker` sets `RUNNING` / `runs += 1` before the node's run, `DONE` after it (before children are enqueued), and `FAILED` at the top of its `except` block (before the stop flag).

**Tech Stack:** Python >= 3.10, standard-library `asyncio` and `enum`, pytest + pytest-asyncio, ruff (lint and format, which also formats Python blocks inside Markdown files), `uv`.

**Spec:** `docs/superpowers/specs/feat-node-status-and-79233229.md` (prepended above).

## Global Constraints

- P3: no new runtime dependency. `pyproject.toml` keeps `dependencies = []`.
- P4: the API only grows. `run()` and `yielding()` keep their return types, and code that uses none of the new features behaves exactly as on 0.3.7. The whole existing suite passes without edits.
- P5: Python >= 3.10. Use `class NodeStatus(str, Enum)`, never `enum.StrEnum`. No code or test depends on `f"{status}"`.
- P6: one node failure stops the whole tree (no new node starts anywhere, running nodes finish, nothing is cancelled).
- P7: export every new public name from `grafo/__init__.py`. `__all__` stays sorted: `["Chunk", "Node", "NodeStatus", "RunStatus", "TreeExecutor"]`.
- `NodeStatus` members, in order: `PENDING = "pending"`, `READY = "ready"`, `RUNNING = "running"`, `DONE = "done"`, `FAILED = "failed"`.
- Only `TreeExecutor` changes `status` and `runs`. Calling `node.run()` directly does not change them.
- `RunStatus` and `TreeExecutor.status` behaviour must not change. `Node.__repr__` must not change.
- Test sleeps stay at or below 0.2 s. Async tests use `@pytest.mark.asyncio`.
- Gates, run under `timeout`: `timeout 300 uv run pytest -q tests/`, `uv run ruff check .`, `uv run ruff format --check .`. ruff 0.17 also formats Python code blocks inside `.md` files, so the docs change is checked by the format gate.
- Never use `pkill`, `killall` or `kill` with a pattern. Stop a stuck test with `timeout`.

## Review Focus

- A node that fails on its **second** run in a cycle must read `FAILED` with `runs == 2`, not `DONE` from its first run. Test: `test_cycle_second_run_fails` (Task 2).
- After a failure, a sibling that was already running finishes (P6) and reads `DONE`, its child stays `PENDING`, and no node ends with `runs == 0` and a status of `RUNNING` / `DONE` / `FAILED` (or `runs > 0` and `PENDING` / `READY`). Test: `test_failure_lets_running_sibling_finish` (Task 2).
- A user `stop_tree()` called from inside a node: the calling node finishes and reads `DONE`, its child stays `PENDING`. Test: `test_stop_tree_inside_node` (Task 2).
- A node timeout (`asyncio.TimeoutError` from `Node(timeout=...)`) is an `Exception`, so the node reads `FAILED` with `runs == 1`, on both the `run()` and the `run_yielding()` timeout paths. Test: `test_timeout_marks_failed` (Task 2).
- User code that writes `node.status` / `node.runs` inside its own coroutine: the guard allows it, and the executor's `DONE` write after the run wins (the executor does not overwrite `runs` after the start). Test: `test_executor_status_write_wins_over_user_write` (Task 2).

## File Structure

| File | Change | Responsibility |
|---|---|---|
| `grafo/state.py` | Modify | Add `NodeStatus`; module docstring no longer promises `NodeStatus`. |
| `grafo/__init__.py` | Modify | Export `NodeStatus` (P7). |
| `grafo/components.py` | Modify | Import `NodeStatus`; `Node.__init__` sets `status` / `runs`; `__setattr__` allow list gains `"status"`, `"runs"`. |
| `grafo/executor.py` | Modify | `__enqueue` helper (sets `READY`); `__worker` sets `RUNNING` / `runs`, `DONE`, `FAILED`. |
| `docs/api-reference/node.md` | Modify | Document `status` and `runs` under "Properties". |
| `tests/test_node_status.py` | Create | T1-T4 (Task 1), T5-T13 and the Review Focus tests (Task 2). |

Planner's note: every code block below was run on a scratch copy of this worktree (Python 3.13.9, ruff 0.17.3). With Task 1 only, Task 1's four tests pass and 24 of Task 2's 25 tests fail (`test_existing_behaviour_unchanged` is a guard and passes before and after). With both tasks, all 29 tests in the new file pass, the full suite passes (91 tests), both ruff gates pass, and `test_queued_but_discarded_stays_ready` passed 30 out of 30 runs.

---

### Task 1: `NodeStatus`, its export, and the `Node.status` / `Node.runs` attributes

**Files:**
- Modify: `grafo/state.py:1-4` (docstring) and end of file (new class)
- Modify: `grafo/__init__.py:3,5`
- Modify: `grafo/components.py:20-27` (import), `:93` (after `self.children`), `:129` (allow list)
- Create: `tests/test_node_status.py`

**Interfaces:**
- Consumes: nothing from other tasks. `RunStatus` already exists in `grafo/state.py`.
- Produces:
  - `grafo.state.NodeStatus(str, Enum)` with members `PENDING`, `READY`, `RUNNING`, `DONE`, `FAILED`; exported as `grafo.NodeStatus`.
  - `Node.status: NodeStatus` (initially `NodeStatus.PENDING`) and `Node.runs: int` (initially `0`), plain public attributes, writable while the node runs.
  - `tests/test_node_status.py` with the module docstring, an `ok(node)` coroutine and the four unit tests. Task 2 extends this file.

- [ ] **Step 1: Write the failing unit tests**

Create `tests/test_node_status.py` with exactly this content:

```python
"""`Node.status` and `Node.runs` tell a caller where each node is in a run
(never queued, queued, running, finished, failed) and how many times it
started. Only `TreeExecutor` changes them."""

import json

import pytest

import grafo
import grafo.state
from grafo import Node, NodeStatus
from grafo.errors import SafeExecutionError


async def ok(node: Node) -> str:
    return node.uuid


# --- NodeStatus and the Node attributes (unit) --------------------------------


def test_node_status_members_and_values():
    assert [(member.name, member.value) for member in NodeStatus] == [
        ("PENDING", "pending"),
        ("READY", "ready"),
        ("RUNNING", "running"),
        ("DONE", "done"),
        ("FAILED", "failed"),
    ]
    assert issubclass(NodeStatus, str)
    assert NodeStatus.DONE == "done"
    assert NodeStatus.DONE.value == "done"
    assert json.dumps(NodeStatus.DONE) == '"done"'


def test_node_status_exported_from_package():
    assert "NodeStatus" in grafo.__all__
    assert grafo.NodeStatus is grafo.state.NodeStatus
    assert grafo.__all__ == sorted(grafo.__all__)


def test_new_node_is_pending_with_zero_runs():
    node = Node(coroutine=ok, uuid="fresh")
    assert node.status is NodeStatus.PENDING
    assert node.runs == 0


def test_status_and_runs_writable_while_running():
    node = Node(coroutine=ok, uuid="busy")
    node._is_running = True
    try:
        node.status = NodeStatus.DONE
        node.runs = 3
        assert node.status is NodeStatus.DONE
        assert node.runs == 3
        with pytest.raises(SafeExecutionError):
            node.uuid = "x"
    finally:
        node._is_running = False
    assert node.uuid == "busy"
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `timeout 120 uv run pytest -q tests/test_node_status.py`
Expected: collection ERROR with `ImportError: cannot import name 'NodeStatus' from 'grafo'`.

- [ ] **Step 3: Add `NodeStatus` to `grafo/state.py`**

Replace the module docstring at `grafo/state.py:1-4`:

```python
"""Run-level state types for grafo.

Sibling cards add `NodeStatus` and `Event` to this module.
"""
```

with:

```python
"""Run-level and node-level state types for grafo.

A sibling card adds `Event` to this module.
"""
```

Then append this class at the end of `grafo/state.py`, after `RunStatus` (two blank lines before `class`):

```python
class NodeStatus(str, Enum):
    """
    Where a `Node` is in a `TreeExecutor` run. Only the executor sets it.

    - PENDING: never put on the executor's work queue.
    - READY: on the work queue, or taken off it and discarded without starting
      (a failure or a `stop_tree()` stopped the run first).
    - RUNNING: a worker started it and its run has not ended.
    - DONE: its last run ended without an exception.
    - FAILED: its last run raised an exception.

    Subclasses `str` (not `enum.StrEnum`, which needs Python 3.11), so
    `NodeStatus.DONE == "done"` and `json.dumps(status)` gives `'"done"'`.
    Use `.value` for the plain string, never `f"{status}"`: its output for a
    `(str, Enum)` mixin differs between Python versions.
    """

    PENDING = "pending"
    READY = "ready"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"
```

- [ ] **Step 4: Export `NodeStatus` from `grafo/__init__.py`**

The whole file becomes:

```python
from .components import Chunk, Node
from .executor import TreeExecutor
from .state import NodeStatus, RunStatus

__all__ = ["Chunk", "Node", "NodeStatus", "RunStatus", "TreeExecutor"]
```

- [ ] **Step 5: Add the attributes to `Node` in `grafo/components.py`**

5a. After the `from grafo.errors import (...)` block (ends at line 27 with `)`), add a blank line and the relative import, so the imports end like this:

```python
from grafo.errors import (
    AutoForwardError,
    ForwardingOverrideError,
    ForwardingParameterError,
    MismatchChunkType,
    NotAsyncCallableError,
    SafeExecutionError,
)

from .state import NodeStatus
```

(`grafo/state.py` imports nothing from `grafo`, so there is no import cycle. ruff's import sorter wants the relative import in its own block after a blank line, as `grafo/executor.py` does.)

5b. In `Node.__init__`, replace:

<!-- fmt:off -->
```python
        self.metadata: Metadata = Metadata(runtime=0, level=0)
        self.children: list[Node] = []

        # * Output
```
<!-- fmt:on -->

with:

<!-- fmt:off -->
```python
        self.metadata: Metadata = Metadata(runtime=0, level=0)
        self.children: list[Node] = []
        self.status: NodeStatus = NodeStatus.PENDING
        self.runs: int = 0

        # * Output
```
<!-- fmt:on -->

5c. In `Node.__setattr__`, replace:

<!-- fmt:off -->
```python
            name not in ["_level", "_is_running", "_output"]
```
<!-- fmt:on -->

with:

<!-- fmt:off -->
```python
            name not in ["_level", "_is_running", "_output", "status", "runs"]
```
<!-- fmt:on -->

Do not change anything else in `__setattr__` or `__repr__`.

- [ ] **Step 6: Run the tests to verify they pass**

Run: `timeout 120 uv run pytest -q tests/test_node_status.py`
Expected: `4 passed`.

- [ ] **Step 7: Run all the gates**

Run: `timeout 300 uv run pytest -q tests/ && uv run ruff check . && uv run ruff format --check .`
Expected: all tests pass (the existing suite is untouched), `All checks passed!`, and `... files already formatted`.

- [ ] **Step 8: Commit**

```bash
git add grafo/state.py grafo/__init__.py grafo/components.py tests/test_node_status.py
git commit -m "feat: add NodeStatus and the Node.status / Node.runs attributes"
```

---

### Task 2: executor transitions, docs, and the integration tests

**Files:**
- Modify: `grafo/executor.py:12` (import), `:137` (new `__enqueue` before `__worker`), `:155-186` (`__worker`), `:254-257` (`run()` roots), `:290-293` (`yielding()` roots)
- Modify: `docs/api-reference/node.md` (new `### status` and `### runs` sections before `### parents`, line 124)
- Modify: `tests/test_node_status.py` (import block, `drive` / `state` helpers, integration tests)

**Interfaces:**
- Consumes (from Task 1): `from grafo import NodeStatus`; `Node.status: NodeStatus` starting at `NodeStatus.PENDING`; `Node.runs: int` starting at `0`; both writable while `node._is_running` is `True`. `tests/test_node_status.py` already defines `ok(node: Node) -> str`.
- Consumes (existing): `from conftest import create_node, cycle_coroutine` (`tests/conftest.py:12`, `:57`). `create_node(name, coroutine, timeout=None, on_after_run=None, on_after_run_kwargs=None, kwargs=None)` builds a `Node` whose `kwargs` include `{"node": <itself>}`. `cycle_coroutine(node, child_node)` connects `node → child_node` and disconnects all of `child_node`'s children. `RunStatus` and `TreeExecutor.status`, `TreeExecutor.errors`, `TreeExecutor.stop_tree()`.
- Produces: `TreeExecutor.__enqueue(self, node: Node) -> None` (private, name-mangled). No new public names.

- [ ] **Step 1: Write the failing integration tests**

1a. In `tests/test_node_status.py`, replace the import block:

```python
import json

import pytest

import grafo
import grafo.state
from grafo import Node, NodeStatus
from grafo.errors import SafeExecutionError
```

with:

```python
import asyncio
import json

import pytest
from conftest import create_node, cycle_coroutine

import grafo
import grafo.state
from grafo import Node, NodeStatus, RunStatus, TreeExecutor
from grafo.errors import SafeExecutionError

MODES = ["run", "yielding"]
```

1b. Replace:

```python
async def ok(node: Node) -> str:
    return node.uuid
```

with:

```python
async def ok(node: Node) -> str:
    return node.uuid


async def drive(executor: TreeExecutor, mode: str) -> list:
    """Run the tree through `run()` or a full `yielding()` consumption."""
    if mode == "run":
        return await asyncio.wait_for(executor.run(), timeout=3.0)

    async def collect() -> list:
        return [item async for item in executor.yielding()]

    return await asyncio.wait_for(collect(), timeout=3.0)


def state(node: Node) -> tuple[NodeStatus, int]:
    return node.status, node.runs
```

1c. Append these tests at the end of the file:

```python
# --- transitions made by TreeExecutor (integration) ---------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_statuses_after_normal_run(mode):
    root = create_node("root", ok, timeout=5)
    c1 = create_node("c1", ok, timeout=5)
    c2 = create_node("c2", ok, timeout=5)
    await root.connect(c1)
    await root.connect(c2)
    executor = TreeExecutor(roots=[root])

    await drive(executor, mode)

    assert executor.errors == []
    for node in (root, c1, c2):
        assert state(node) == (NodeStatus.DONE, 1)


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_node_sees_itself_running(mode):
    root_seen: list[tuple[NodeStatus, int]] = []
    parent_seen: list[NodeStatus] = []

    async def record_self(node: Node) -> str:
        root_seen.append((node.status, node.runs))
        return node.uuid

    async def record_parent(node: Node, parent: Node) -> str:
        parent_seen.append(parent.status)
        return node.uuid

    root = create_node("root", record_self, timeout=5)
    child = create_node("child", record_parent, timeout=5, kwargs={"parent": root})
    await root.connect(child)
    executor = TreeExecutor(roots=[root])

    await drive(executor, mode)

    assert root_seen == [(NodeStatus.RUNNING, 1)]
    assert parent_seen == [NodeStatus.DONE]


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_yielding_node_statuses(mode):
    seen: list[NodeStatus] = []

    async def gen(node: Node):
        for step in range(2):
            seen.append(node.status)
            await asyncio.sleep(0.01)
            yield f"{node.uuid} {step}"

    root = create_node("gen", gen, timeout=5)
    executor = TreeExecutor(roots=[root])

    await drive(executor, mode)

    assert seen == [NodeStatus.RUNNING, NodeStatus.RUNNING]
    assert state(root) == (NodeStatus.DONE, 1)


async def boom(node: Node) -> str:
    raise ValueError(node.uuid)


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_failing_node(mode):
    root = create_node("root", ok, timeout=5)
    bad = create_node("bad", boom, timeout=5)
    after = create_node("after", ok, timeout=5)
    await root.connect(bad)
    await bad.connect(after)
    executor = TreeExecutor(roots=[root])

    await drive(executor, mode)

    assert len(executor.errors) == 1
    assert state(root) == (NodeStatus.DONE, 1)
    assert state(bad) == (NodeStatus.FAILED, 1)
    assert state(after) == (NodeStatus.PENDING, 0)


@pytest.mark.asyncio
async def test_failing_hook_marks_failed():
    async def bad_hook() -> None:
        raise RuntimeError("hook failed")

    node = create_node("hooked", ok, timeout=5, on_after_run=bad_hook)
    executor = TreeExecutor(roots=[node])

    await drive(executor, "run")

    assert len(executor.errors) == 1
    assert state(node) == (NodeStatus.FAILED, 1)


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_cycle_runs_twice(mode):
    a_seen: list[tuple[NodeStatus, int]] = []

    async def record(node: Node) -> str:
        a_seen.append((node.status, node.runs))
        return node.uuid

    a = create_node("a", record, timeout=5)
    b = create_node("b", cycle_coroutine, timeout=5, kwargs={"child_node": a})
    await a.connect(b)
    executor = TreeExecutor(roots=[a])

    await drive(executor, mode)

    assert executor.errors == []
    assert a_seen == [(NodeStatus.RUNNING, 1), (NodeStatus.RUNNING, 2)]
    assert state(a) == (NodeStatus.DONE, 2)
    assert state(b) == (NodeStatus.DONE, 1)


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_unreached_join_stays_pending(mode):
    async def drop_second_child(node: Node) -> None:
        await node.disconnect(node.children[1])

    root = create_node("root", ok, timeout=5)
    root.on_after_run = (drop_second_child, {"node": root})
    x = create_node("x", ok, timeout=5)
    y = create_node("y", ok, timeout=5)
    join = create_node("join", ok, timeout=5)
    await root.connect(x)
    await root.connect(y)
    await x.connect(join)
    await y.connect(join)
    executor = TreeExecutor(roots=[root])

    await drive(executor, mode)

    assert executor.errors == []
    assert executor.status is RunStatus.COMPLETED
    assert state(root) == (NodeStatus.DONE, 1)
    assert state(x) == (NodeStatus.DONE, 1)
    assert state(y) == (NodeStatus.PENDING, 0)
    assert state(join) == (NodeStatus.PENDING, 0)


@pytest.mark.asyncio
async def test_queued_but_discarded_stays_ready():
    # Every node has timeout=None and `bad` raises before any await, so the
    # worker that finishes `top` takes `bad`, fails it and sets the stop flag
    # with no suspension point. The same worker then discards `waiting`.
    started: list[str] = []

    async def raise_at_once(node: Node) -> str:
        raise ValueError(node.uuid)

    async def never(node: Node) -> str:
        started.append(node.uuid)
        return node.uuid

    top = create_node("top", ok, timeout=None)
    bad = create_node("bad", raise_at_once, timeout=None)
    waiting = create_node("waiting", never, timeout=None)
    await top.connect(bad)
    await top.connect(waiting)
    executor = TreeExecutor(roots=[top])

    await drive(executor, "run")

    assert state(top) == (NodeStatus.DONE, 1)
    assert state(bad) == (NodeStatus.FAILED, 1)
    assert state(waiting) == (NodeStatus.READY, 0)
    assert started == []


@pytest.mark.asyncio
async def test_existing_behaviour_unchanged():
    root = create_node("root", ok, timeout=5)
    c1 = create_node("c1", ok, timeout=5)
    c2 = create_node("c2", ok, timeout=5)
    await root.connect(c1)
    await root.connect(c2)
    executor = TreeExecutor(roots=[root])

    result = await drive(executor, "run")

    assert sorted(node.uuid for node in result) == ["c1", "c2", "root"]
    assert all(isinstance(node, Node) for node in result)
    assert executor.errors == []
    assert executor.status is RunStatus.COMPLETED


# --- Review Focus ---------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_cycle_second_run_fails(mode):
    async def fail_second_time(node: Node) -> str:
        if node.runs == 2:
            raise ValueError(node.uuid)
        return node.uuid

    a = create_node("a", fail_second_time, timeout=5)
    b = create_node("b", cycle_coroutine, timeout=5, kwargs={"child_node": a})
    await a.connect(b)
    executor = TreeExecutor(roots=[a])

    await drive(executor, mode)

    assert len(executor.errors) == 1
    assert state(a) == (NodeStatus.FAILED, 2)
    assert state(b) == (NodeStatus.DONE, 1)


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_failure_lets_running_sibling_finish(mode):
    async def boom_later(node: Node) -> str:
        await asyncio.sleep(0.05)
        raise ValueError(node.uuid)

    async def slow(node: Node) -> str:
        await asyncio.sleep(0.15)
        return node.uuid

    root = create_node("root", ok, timeout=5)
    bad = create_node("bad", boom_later, timeout=5)
    sibling = create_node("sibling", slow, timeout=5)
    grandchild = create_node("grandchild", ok, timeout=5)
    await root.connect(bad)
    await root.connect(sibling)
    await sibling.connect(grandchild)
    executor = TreeExecutor(roots=[root])

    await drive(executor, mode)

    assert state(bad) == (NodeStatus.FAILED, 1)
    assert state(sibling) == (NodeStatus.DONE, 1)
    assert state(grandchild) == (NodeStatus.PENDING, 0)
    for node in (root, bad, sibling, grandchild):
        # A node that never started is PENDING or READY; a node that
        # started is DONE or FAILED once the run has ended.
        if node.runs == 0:
            assert node.status in (NodeStatus.PENDING, NodeStatus.READY)
        else:
            assert node.status in (NodeStatus.DONE, NodeStatus.FAILED)


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_stop_tree_inside_node(mode):
    async def stopper(node: Node) -> str:
        await executor.stop_tree()
        return node.uuid

    root = create_node("root", stopper, timeout=5)
    child = create_node("child", ok, timeout=5)
    await root.connect(child)
    executor = TreeExecutor(roots=[root])

    await drive(executor, mode)

    assert executor.status is RunStatus.CANCELLED
    assert state(root) == (NodeStatus.DONE, 1)
    assert state(child) == (NodeStatus.PENDING, 0)


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_timeout_marks_failed(mode):
    async def too_slow(node: Node) -> str:
        await asyncio.sleep(0.2)
        return node.uuid

    node = create_node("slow", too_slow, timeout=0.05)
    executor = TreeExecutor(roots=[node])

    await drive(executor, mode)

    assert len(executor.errors) == 1
    assert isinstance(executor.errors[0], asyncio.TimeoutError)
    assert state(node) == (NodeStatus.FAILED, 1)


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_executor_status_write_wins_over_user_write(mode):
    async def overwrite(node: Node) -> str:
        node.status = NodeStatus.FAILED
        node.runs = 99
        return node.uuid

    node = create_node("selfish", overwrite, timeout=5)
    executor = TreeExecutor(roots=[node])

    await drive(executor, mode)

    assert executor.errors == []
    assert node.status is NodeStatus.DONE
    assert node.runs == 99
```

Notes for the implementer:
- `test_unreached_join_stays_pending` sets `root.on_after_run` after `create_node`, because the hook needs `root` itself as a fixed kwarg. Do not use `mockup_picker` from `conftest.py`: it reads `node.children[2]`, which this two-child root does not have.
- `test_queued_but_discarded_stays_ready` depends on `timeout=None` on **every** node: with a timeout, `Node._run_coroutine_with_timeout` (`grafo/components.py:362-367`) goes through `asyncio.wait_for`, which on Python 3.10 wraps the coroutine in a new task and suspends, letting other workers start `waiting`. If it is ever flaky, change the shape, never the assertion.
- `test_executor_status_write_wins_over_user_write` asserts `runs == 99`: the executor increments `runs` once before the run and never writes it again, so a user write to `runs` stands.

- [ ] **Step 2: Run the tests to verify they fail**

Run: `timeout 120 uv run pytest -q tests/test_node_status.py`
Expected: `24 failed, 5 passed`. The four Task 1 tests and `test_existing_behaviour_unchanged` pass (the latter is a P4 guard and passes before and after). Every other test fails with an `AssertionError` such as `assert (<NodeStatus.PENDING: 'pending'>, 0) == (<NodeStatus.DONE: 'done'>, 1)`.

- [ ] **Step 3: Import `NodeStatus` in `grafo/executor.py`**

Replace line 12:

```python
from .state import RunStatus
```

with:

```python
from .state import NodeStatus, RunStatus
```

- [ ] **Step 4: Add the `__enqueue` helper**

Insert this method directly before `async def __worker(self):` (after `__adjust_dynamic_workers`), with one blank line on each side:

<!-- fmt:off -->
```python
    def __enqueue(self, node: Node) -> None:
        """Puts a node on the work queue and marks it READY."""
        node.status = NodeStatus.READY
        self._enqueued_nodes.add(node)
        self._queue.put_nowait(node)
```
<!-- fmt:on -->

- [ ] **Step 5: Use `__enqueue` at the three enqueue sites**

5a. In `run()` **and** in `yielding()` (two identical blocks, `executor.py:254-257` and `:290-293`), replace:

<!-- fmt:off -->
```python
        for root in self._roots:
            levels.append(root.metadata.level)
            self._queue.put_nowait(root)
            self._enqueued_nodes.add(root)
```
<!-- fmt:on -->

with:

<!-- fmt:off -->
```python
        for root in self._roots:
            levels.append(root.metadata.level)
            self.__enqueue(root)
```
<!-- fmt:on -->

5b. In `__worker`, replace the child enqueue:

<!-- fmt:off -->
```python
                    if child not in self._enqueued_nodes and all(
                        e.is_set() for e in child._parent_events
                    ):
                        self._enqueued_nodes.add(child)
                        self._queue.put_nowait(child)
```
<!-- fmt:on -->

with:

<!-- fmt:off -->
```python
                    if child not in self._enqueued_nodes and all(
                        e.is_set() for e in child._parent_events
                    ):
                        self.__enqueue(child)
```
<!-- fmt:on -->

Do not touch the `None` sentinel `put_nowait` calls in `__adjust_dynamic_workers` and `__shutdown`: sentinels are not nodes (spec R3 rule 8).

- [ ] **Step 6: Set `RUNNING` / `runs`, `DONE` and `FAILED` in `__worker`**

6a. Replace:

<!-- fmt:off -->
```python
            self._busy += 1
            try:
```
<!-- fmt:on -->

with:

<!-- fmt:off -->
```python
            self._busy += 1
            node.status = NodeStatus.RUNNING
            node.runs += 1
            try:
```
<!-- fmt:on -->

This is after the `if self._stop.is_set(): ... continue` discard branch, so a discarded node keeps `READY` and its `runs` (rule 7), and before `node.run()` / `node.run_yielding()`, so `on_before_run` and the coroutine already see `RUNNING` and the new count (rule 1).

6b. Replace:

<!-- fmt:off -->
```python
                else:
                    await node.run()
                    self._output.append(node)

                # Enqueue children only when all of each child's parents have completed
```
<!-- fmt:on -->

with:

<!-- fmt:off -->
```python
                else:
                    await node.run()
                    self._output.append(node)
                node.status = NodeStatus.DONE

                # Enqueue children only when all of each child's parents have completed
```
<!-- fmt:on -->

`node.status = NodeStatus.DONE` is at the indentation of the `if inspect.isasyncgenfunction(...)` line, so it runs after both branches, after `on_after_run` (inside `node.run()` / `node.run_yielding()`), and before any child is enqueued (rule 2).

6c. Replace:

<!-- fmt:off -->
```python
            except Exception as e:  # noqa: BLE001 - isolate failing node coroutines; errors are recorded in executor.errors
                self._errors.append(e)
```
<!-- fmt:on -->

with:

<!-- fmt:off -->
```python
            except Exception as e:  # noqa: BLE001 - isolate failing node coroutines; errors are recorded in executor.errors
                node.status = NodeStatus.FAILED
                self._errors.append(e)
```
<!-- fmt:on -->

This is before `self._stop.set()` at the end of the `except` block (rule 3). Leave the `finally` block unchanged.

- [ ] **Step 7: Run the new tests to verify they pass**

Run: `timeout 120 uv run pytest -q tests/test_node_status.py`
Expected: `29 passed`.

- [ ] **Step 8: Confirm `test_queued_but_discarded_stays_ready` is deterministic (30 runs)**

Run:

```bash
fails=0
for i in $(seq 30); do
  timeout 60 uv run pytest -q "tests/test_node_status.py::test_queued_but_discarded_stays_ready" >/dev/null 2>&1 || fails=$((fails+1))
done
echo "fails=$fails"
```

Expected: `fails=0`. If it is not 0, change the tree's shape (keep the assertions) until it is.

- [ ] **Step 9: Document `status` and `runs` in `docs/api-reference/node.md`**

Insert the following directly before the `### parents` heading (line 124, right after the `metadata` example's closing fence and its blank line):

````markdown
### status

```python
status: NodeStatus
```

Where the node is in a `TreeExecutor` run. A plain attribute: read it at any time, during or after a run. Reading it never raises.

| Value | Meaning |
|---|---|
| `NodeStatus.PENDING` (`"pending"`) | Never put on the executor's work queue. Every new node starts here. |
| `NodeStatus.READY` (`"ready"`) | On the work queue, or taken off it and discarded without starting because a failure or `stop_tree()` stopped the run first. |
| `NodeStatus.RUNNING` (`"running"`) | A worker started it and its run has not ended. |
| `NodeStatus.DONE` (`"done"`) | Its last run ended without an exception. |
| `NodeStatus.FAILED` (`"failed"`) | Its last run raised an exception (coroutine, timeout, type mismatch, hook or `on_before_forward` callback). |

Rules:

- Only the executor changes `status`. Calling `node.run()` directly does not change it.
- `RUNNING` is set before any user code of the run, including `on_before_run`, so a coroutine that reads its own `node.status` sees `RUNNING`.
- `DONE` is set after the whole run, including `on_after_run`, and before the children are queued, so a child that reads its parent's status sees `DONE`.
- A node the run never queued (a branch a hook disconnected, a join whose parents did not all finish, the descendants of a failed node) stays `PENDING`.
- A node in a cycle goes `READY → RUNNING → DONE` again on each run.

`NodeStatus` subclasses `str`, so `node.status == "done"` works and `json.dumps(node.status)` gives `'"done"'`. Use `node.status.value` for the plain string.

**Example:**
```python
from grafo import NodeStatus

await executor.run()
failed = [n for n in nodes if n.status is NodeStatus.FAILED]
```

### runs

```python
runs: int
```

How many times the executor started this node. `0` for a new node. It counts starts, not successes: a start that fails still counts. The executor never resets or decreases it. A node in a cycle that runs twice ends with `runs == 2`. Inside the node's own coroutine, `node.runs` already counts the current start (`1` on the first run).
````

(The outer four-backtick fence above is only for this plan; paste what is between the four-backtick lines. The `ruff format --check .` gate also checks these Python blocks; they are already formatted.)

- [ ] **Step 10: Run all the gates**

Run: `timeout 300 uv run pytest -q tests/ && uv run ruff check . && uv run ruff format --check .`
Expected: every test passes (the existing suite needs no edits; 91 tests on the planner's run), `All checks passed!`, and `... files already formatted`.

- [ ] **Step 11: Commit**

```bash
git add grafo/executor.py docs/api-reference/node.md tests/test_node_status.py
git commit -m "feat: track node status and run count in TreeExecutor"
```

---

## Self-review against the spec

| Spec item | Where |
|---|---|
| R1: `NodeStatus` members, values, order, `(str, Enum)`, docstring | Task 1 Step 3; test T1 `test_node_status_members_and_values` |
| R1: module docstring keeps only `Event` | Task 1 Step 3 |
| R1 / P7: export, sorted `__all__` | Task 1 Step 4; test T2 |
| R2: `PENDING` / `0` in `__init__`, plain attributes | Task 1 Step 5b; test T3 |
| R2: `__setattr__` allow list, other attributes still guarded | Task 1 Step 5c; test T4 |
| R2: `__repr__` unchanged | Task 1 Step 5 ("Do not change ... `__repr__`") |
| R3 row 1: `READY` at the three enqueue sites | Task 2 Steps 4-5; tests T5, T10, T12 |
| R3 row 2 / rule 1: `RUNNING` + `runs += 1` before user code | Task 2 Step 6a; tests T6, T7 |
| R3 row 3 / rule 2: `DONE` after `on_after_run`, before children | Task 2 Step 6b; tests T5, T6 |
| R3 row 4 / rule 3: `FAILED` before the stop flag | Task 2 Step 6c; tests T8, T9, timeout test |
| Rule 4: `runs` counts starts, never reset | Task 2 Step 6a; tests T8, T10, `test_cycle_second_run_fails` |
| Rule 5: cycles | Task 2; test T10, `test_cycle_second_run_fails` |
| Rule 6 / P1: never reached stays `PENDING` | tests T8, T11, `test_failure_lets_running_sibling_finish`, `test_stop_tree_inside_node` |
| Rule 7: queued then discarded stays `READY` | Task 2 Step 6a placement; test T12 + Step 8 (30 runs) |
| Rule 8: sentinels untouched | Task 2 Step 5 note |
| Rule 9 / P4: nothing else changes | test T13; Step 10 full suite without edits |
| Error path: no roots | unchanged code path (`min([])` raises before any enqueue); covered by the existing suite |
| Error path: external cancel may leave `RUNNING` | out of scope; no new code raises anything |
| Docs page | Task 2 Step 9 |
| T1-T13 | Task 1 Step 1 (T1-T4), Task 2 Step 1 (T5-T13) |
| P3: no new dependency | only `enum` / `asyncio` used |
| P5: Python >= 3.10 | `(str, Enum)`, no 3.11-only APIs; T12 designed around 3.10 `wait_for` |
<!-- task-pipeline: validated -->
