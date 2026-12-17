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
