# Spec: correct the no-timeout warning and the Node docstring

- Card: `5acf6a5b-92d1-46de-a19c-c920cd9d38f8` ("fix: correct the no-timeout warning and the Node docstring")
- Parent card: `bafb2eb7-0fa7-4655-9995-a69105d7d286`. The parent has no design spec file in this repository (`docs/superpowers/specs/` held no file before this one). The constraints below come from the card description, cited as "card".
- Kind: correctness fix to user-facing text (a log message and a docstring). **No runtime behaviour change.**

## Problem

1. `grafo/components.py:113-116` — in `Node.__init__`, when `timeout` is falsy (`None` or `0`), the node logs
   `"Node %s was given no timeout. Defaulting to 60 seconds to avoid running indefinitely."`
   This is false. `self._timeout = timeout` (`components.py:105`) keeps the value as given, and `_run_coroutine_with_timeout` (`components.py:358-363`) wraps the coroutine in `asyncio.wait_for` only when `self._timeout is not None`. With `timeout=None` no timeout is applied and the node can run forever.
2. `grafo/components.py:58` — the class docstring says of `timeout`: "If not provided, a warning will be logged." This is false. The signature default is `timeout: float | None = 60.0` (`components.py:78`): omitting the argument gives 60 seconds and logs nothing. Only an explicit `None` (or `0`) logs the warning.
3. `grafo/components.py:69` — the class docstring says: "All coroutines and callbacks are automatically called with the node instance (self) as the first (positional) argument." This is false. The coroutine is called as `self.coroutine(**runtime_kwargs)` (`components.py:360, 363`) and event callbacks as `callback(**runtime_kwargs)` (`components.py:227`): keyword arguments only, built from the node's `kwargs` / the callback's `fixed_kwargs`. The node is never passed. The one exception is the `on_before_forward` callback of `connect()`, which receives the forwarded value as its first positional argument (or as keyword-only `forward_data`) — `_run_on_before_forward_callback`, `components.py:468-508`.

## Required behaviour

Inherited constraint (card): "Docs-only correctness fix, no behaviour change." Inherited constraint (card): "make the message say no timeout is applied" and "fix the docstring to match the code".

### R1 — no-timeout warning text

When `Node(...)` is constructed with `timeout=None`:
- Exactly one `WARNING` record is emitted on the `grafo` logger for that construction.
- Its rendered message (`record.getMessage()`) contains the node's `uuid`.
- It states that **no timeout will be applied** and that the node may run indefinitely. Required wording:
  `"Node %s was given no timeout. No timeout will be applied, so it may run indefinitely."`
- It does **not** contain `60` or the word `Defaulting`.

The condition that triggers the warning stays `if not timeout:` (so `timeout=0` still warns, unchanged). The value stored in `_timeout` and the `asyncio.wait_for` logic stay unchanged.

### R2 — no warning on the default

When `Node(...)` is constructed without a `timeout` argument (default `60.0`), no `WARNING` record mentioning "no timeout" is emitted on the `grafo` logger. (Already true today; pinned so the R1 edit cannot regress it.)

### R3 — `timeout` docstring (line 58)

The `:param timeout:` line states: the timeout in seconds for the node's coroutine; defaults to `60.0`; if `None`, no timeout is applied and a warning is logged.

### R4 — calling-convention docstring (line 69)

The **Important** note states: the coroutine and the event callbacks (`on_connect`, `on_disconnect`, `on_before_run`, `on_after_run`) are called with keyword arguments only — the coroutine with the node's `kwargs`, each callback with its `fixed_kwargs` — and the node instance is **not** passed to them. It also states the exception: an `on_before_forward` callback given to `connect()` receives the forwarded value as its first positional argument (or as the keyword-only argument `forward_data`).

### Error paths

None added or changed. Construction never raises because of `timeout`.

## Tests

One new test file: `tests/test_timeout_warning.py`. Tier: **unit** (pytest, synchronous, no executor, no event loop needed — constructing a `Node` creates an `asyncio.Event`, which is safe outside a running loop on the supported Python versions). Why unit: the behaviour under test is a single log record emitted by a constructor; nothing crosses a process, I/O, or the executor.

Logging gotcha (must be handled in the test): the `grafo` logger (`grafo/_internal/logger.py:3-13`) has `propagate = False` and its own handler, so pytest's `caplog` does not see its records by default. The test must attach `caplog.handler` to the `grafo` logger object (`logging.getLogger("grafo")`, the same object `grafo._internal.logger` exports; note `grafo/_internal/logger.py` is also a module of that name) and remove it in a `finally` (or use `monkeypatch.setattr(logger, "propagate", True)`), and call `caplog.set_level(logging.WARNING, logger="grafo")`.

| Test | Tier | Proves |
|------|------|--------|
| `test_none_timeout_warns_that_no_timeout_is_applied` | unit | R1: `Node(coroutine=<async fn>, uuid="no-timeout-node", timeout=None)` emits one `WARNING` from logger `grafo` whose message contains `"no-timeout-node"`, contains `"No timeout will be applied"`, and contains neither `"60"` nor `"Defaulting"`. This is the card's required caplog test. |
| `test_default_timeout_does_not_warn` | unit | R2: `Node(coroutine=<async fn>, uuid="default-timeout-node")` emits no `WARNING` record whose message contains `"no timeout"`. |

R3 and R4 are docstring text; no test asserts docstring content (that would pin prose, not behaviour). They are checked in review against the code lines cited above.

Verification gates (from exploration): `uv run pytest -q tests/`, `uv run ruff check .`, `uv run ruff format --check .`. All must pass; the existing suite must pass unchanged.

## Files

- Modify: `grafo/components.py` — line 58 (`:param timeout:`), line 69 (**Important** note), lines 113-116 (warning text only).
- Create: `tests/test_timeout_warning.py`.

## Out of scope

- Any change to timeout behaviour: the `60.0` default, the `if not timeout:` condition, how `timeout=0` is treated (it warns and `wait_for(timeout=0)` times out at once — not touched here), and `_run_coroutine_with_timeout`.
- Passing the node to coroutines or callbacks (making the old docstring true). The card fixes the text to match the code, not the reverse.
- `docs/` site pages (`docs/api-reference/node.md`, `docs/index.md:75`, `docs/user-guide/*`). `docs/index.md:75` makes a related claim about `Node.AUTO` forwarding as a "first positional argument" of the child coroutine; checking and fixing that belongs to a separate card, not this one.
- Other subtasks of parent card `bafb2eb7-0fa7-4655-9995-a69105d7d286`.
- Logger configuration in `grafo/_internal/logger.py` (e.g. `propagate`).

## Handoff to planner

One task is enough: write the two failing tests, change the warning string, fix the two docstring lines, run the gates, commit. Follow the plan format in `writing-plans.md`. Review Focus candidates: `timeout=0` still warns (wording must read sensibly for it too — "no timeout" is acceptable per the out-of-scope note); the caplog-propagation gotcha (a test that passes with no records captured because the handler was never attached must be impossible — assert the record count is exactly 1 in the R1 test); the handler must be removed so other tests' logging is unaffected.

---

# No-Timeout Warning and Node Docstring Fix Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the `Node` no-timeout warning say that no timeout is applied, and make the `Node` class docstring match the code for `timeout` and for how coroutines/callbacks are called.

**Architecture:** Text-only change in `grafo/components.py` (one log message string, two docstring passages). Two new unit tests capture the `grafo` logger's records with `caplog` to pin the new warning text and the "default timeout does not warn" behaviour. No runtime behaviour changes.

**Tech Stack:** Python >= 3.10, pytest (+ pytest-asyncio installed, not needed here), ruff, `uv` for running everything.

**Spec:** `docs/superpowers/specs/fix-correct-the-no-5acf6a5b.md` (prepended above this plan).

## Global Constraints

- Docs-only correctness fix, no behaviour change (card).
- The warning condition stays `if not timeout:`; `self._timeout = timeout` and `_run_coroutine_with_timeout` stay unchanged; the `timeout: float | None = 60.0` default stays unchanged.
- Required warning wording, verbatim: `"Node %s was given no timeout. No timeout will be applied, so it may run indefinitely."`
- Do not touch `grafo/_internal/logger.py` (e.g. `propagate`) or any page under `docs/` other than the plan/spec.
- Gates that must all pass: `uv run pytest -q tests/`, `uv run ruff check .`, `uv run ruff format --check .`.

## Review Focus

1. **Silent-pass caplog test** — the `grafo` logger has `propagate = False`, so a test that forgets to attach `caplog.handler` sees zero records and a "no warning" assertion passes vacuously. Expected: the R1 test asserts exactly one matching record, so it fails if capture is not wired. Pinned by `test_none_timeout_warns_that_no_timeout_is_applied` (`len(warnings) == 1`) and by `test_default_timeout_does_not_warn` first constructing a `timeout=None` node as a positive control in the same capture.
2. **`timeout=0`** — still falsy, so it must still warn, with the same (sensible) wording. Pinned by `test_zero_timeout_still_warns`.
3. **Handler leak into other tests** — the `grafo` logger's handler list must be exactly as it was after each test, so other tests' logging is unaffected. On pytest 9.x (the locked version is 9.2.0) `caplog.handler` is *already* attached to non-propagating loggers such as `grafo`; a naive `addHandler`/`removeHandler` pair would strip pytest's own attachment. The `_capture_grafo` helper therefore adds the handler only when it is missing and removes only what it added. Pinned by `test_fixture_restores_grafo_handlers` (handler list equal before and after; handler present inside).
4. **Stored timeout value unchanged** — a person passing `timeout=None` must still get no `wait_for` (value kept as `None`), and the default must still be `60.0`. Pinned by assertions on `node._timeout` in the R1 and R2 tests.
5. **Message rendering** — `%s` must still be filled with the node's uuid (a broken format string would raise at log time or render literally). Pinned by `record.getMessage()` containing the uuid in the R1 test.

---

### Task 1: Correct the no-timeout warning and the Node docstring

**Files:**
- Create: `tests/test_timeout_warning.py`
- Modify: `grafo/components.py:58` (`:param timeout:` line)
- Modify: `grafo/components.py:69` (**Important** note)
- Modify: `grafo/components.py:113-116` (warning text only)

**Interfaces:**
- Consumes: `grafo.Node(coroutine, kwargs=None, uuid=None, timeout=60.0, ...)`; `grafo._internal.logger` (the `logging.getLogger("grafo")` object).
- Produces: nothing new for other code. The log message text changes to `"Node %s was given no timeout. No timeout will be applied, so it may run indefinitely."`

- [ ] **Step 1: Write the failing tests**

Create `tests/test_timeout_warning.py` with exactly this content:

```python
import contextlib
import logging
from collections.abc import Iterator

import pytest

from grafo import Node
from grafo._internal import logger as grafo_logger


async def _noop() -> None:
    return None


@contextlib.contextmanager
def _capture_grafo(caplog: pytest.LogCaptureFixture) -> Iterator[None]:
    """
    The `grafo` logger has propagate=False and its own handler, so on older
    pytest versions caplog does not see its records unless caplog's handler is
    attached directly. Newer pytest (9.x) already attaches it; in that case
    leave it alone, and only remove the handler if this function added it.
    """
    caplog.set_level(logging.WARNING, logger="grafo")
    added = caplog.handler not in grafo_logger.handlers
    if added:
        grafo_logger.addHandler(caplog.handler)
    try:
        yield
    finally:
        if added:
            grafo_logger.removeHandler(caplog.handler)


@pytest.fixture
def grafo_records(
    caplog: pytest.LogCaptureFixture,
) -> Iterator[pytest.LogCaptureFixture]:
    with _capture_grafo(caplog):
        yield caplog


def _no_timeout_warnings(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [
        record
        for record in caplog.records
        if record.name == "grafo"
        and record.levelno == logging.WARNING
        and "no timeout" in record.getMessage().lower()
    ]


def test_none_timeout_warns_that_no_timeout_is_applied(grafo_records):
    node = Node(coroutine=_noop, uuid="no-timeout-node", timeout=None)

    warnings = [
        record
        for record in grafo_records.records
        if record.name == "grafo" and record.levelno == logging.WARNING
    ]
    assert len(warnings) == 1
    message = warnings[0].getMessage()
    assert "no-timeout-node" in message
    assert "No timeout will be applied" in message
    assert "may run indefinitely" in message
    assert "60" not in message
    assert "Defaulting" not in message
    # Behaviour unchanged: the value is kept as given, so no wait_for is applied.
    assert node._timeout is None


def test_zero_timeout_still_warns(grafo_records):
    Node(coroutine=_noop, uuid="zero-timeout-node", timeout=0)

    warnings = _no_timeout_warnings(grafo_records)
    assert len(warnings) == 1
    message = warnings[0].getMessage()
    assert "zero-timeout-node" in message
    assert "No timeout will be applied" in message


def test_default_timeout_does_not_warn(grafo_records):
    # Positive control: proves capture is wired, so the assertion below
    # cannot pass just because no records were captured at all.
    Node(coroutine=_noop, uuid="control-node", timeout=None)
    assert len(_no_timeout_warnings(grafo_records)) == 1
    grafo_records.clear()

    node = Node(coroutine=_noop, uuid="default-timeout-node")

    assert _no_timeout_warnings(grafo_records) == []
    assert node._timeout == 60.0


def test_fixture_restores_grafo_handlers(caplog):
    before = list(grafo_logger.handlers)
    with _capture_grafo(caplog):
        assert caplog.handler in grafo_logger.handlers
    assert grafo_logger.handlers == before
```

- [ ] **Step 2: Run the tests to verify the right ones fail**

Run: `timeout 300 uv run pytest tests/test_timeout_warning.py -v`
Expected:
- `test_none_timeout_warns_that_no_timeout_is_applied` FAILS on `assert "No timeout will be applied" in message` (current message says "Defaulting to 60 seconds ...").
- `test_zero_timeout_still_warns` FAILS on the same assertion.
- `test_default_timeout_does_not_warn` PASSES (already true today; pinned against regression).
- `test_fixture_restores_grafo_handlers` PASSES.

If `test_none_timeout_warns_that_no_timeout_is_applied` fails instead on `assert len(warnings) == 1` with 0 records, the handler is not attached — fix the test, not the source.

- [ ] **Step 3: Change the warning text**

In `grafo/components.py`, replace:

```python
        if not timeout:
            logger.warning(
                "Node %s was given no timeout. Defaulting to 60 seconds to avoid running indefinitely.",
                self.uuid,
            )
```

with:

```python
        if not timeout:
            logger.warning(
                "Node %s was given no timeout. No timeout will be applied, so it may run indefinitely.",
                self.uuid,
            )
```

Do not change the `if not timeout:` condition or `self._timeout: float | None = timeout`.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `timeout 300 uv run pytest tests/test_timeout_warning.py -v`
Expected: 4 passed.

- [ ] **Step 5: Fix the `:param timeout:` docstring line (R3)**

In `grafo/components.py`, replace:

```python
    :param timeout: Optional; the timeout for the node. If not provided, a warning will be logged.
```

with:

```python
    :param timeout: Optional; the timeout in seconds for the node's coroutine. Defaults to 60.0. If None, no timeout is applied and a warning is logged.
```

- [ ] **Step 6: Fix the calling-convention note (R4)**

In `grafo/components.py`, replace:

```python
    **Important:** All coroutines and callbacks are automatically called with the node instance (self) as the first (positional) argument.
```

with:

```python
    **Important:** The coroutine and the event callbacks (`on_connect`, `on_disconnect`, `on_before_run`,
    `on_after_run`) are called with keyword arguments only: the coroutine with the node's `kwargs`, each
    callback with its `fixed_kwargs`. The node instance is not passed to them. The exception is an
    `on_before_forward` callback given to `connect()`: it receives the forwarded value as its first
    positional argument (or as the keyword-only argument `forward_data`).
```

Check it against the code: coroutine call `self.coroutine(**runtime_kwargs)` in `_run_coroutine_with_timeout`; event callbacks `callback(**runtime_kwargs)` in `_run_callback`; `on_before_forward` in `_run_on_before_forward_callback` (`callback(forward_data, **runtime_kwargs)` or `callback(forward_data=forward_data, **runtime_kwargs)`).

- [ ] **Step 7: Run all gates**

Run:
```bash
timeout 600 uv run pytest -q tests/
uv run ruff check .
uv run ruff format --check .
```
Expected: pytest reports `32 passed` (28 existing + 4 new), ruff check prints `All checks passed!`, ruff format reports all files already formatted. If `ruff format --check` flags `tests/test_timeout_warning.py`, run `uv run ruff format tests/test_timeout_warning.py` and re-run the three gates.

- [ ] **Step 8: Commit**

```bash
git add tests/test_timeout_warning.py grafo/components.py
git commit -m "fix: correct the no-timeout warning and the Node docstring"
```
<!-- task-pipeline: validated -->
