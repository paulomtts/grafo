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
