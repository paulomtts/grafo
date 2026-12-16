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
