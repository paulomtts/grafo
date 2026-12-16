# `TreeExecutor.snapshot()` Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add `TreeExecutor.snapshot(codec=None) -> RunState`, a sync method that saves the whole run at any time as JSON-safe data, plus `UnserializableNodeError` and optional `node` / `slot` on `UnserializableValueError`.

**Architecture:** `snapshot()` reads the clock once, then walks the nodes breadth-first from the roots (children first, then each `Node` that `encode` met in the node's values), saving each node with module-level helpers in `grafo/executor.py` (`_save_node`, `_save_hook`, `_save_value`). `encode` gets an optional keyword-only `found` list, so the walk learns which Nodes a value refers to without calling lambdas twice. The worker records `(error, node uuid)` pairs when it appends a node error, so each saved `ErrorState` names its node. Failures are wrapped into `UnserializableNodeError` / `UnserializableValueError` that name the node and the slot.

**Tech Stack:** Python >= 3.10 (stdlib only: `collections.deque`, `traceback`, `inspect`), pytest + pytest-asyncio, ruff 0.17, uv.

**Spec:** `docs/superpowers/specs/feat-ex-snapshot-d05b2713.md` (copied in full below, before the tasks).

## Global Constraints

- No new runtime dependency: `pyproject.toml` keeps `dependencies = []` (C13).
- The API only grows; code that uses none of the new features behaves as on 0.3.7 (C13). The whole existing suite passes **without edits** (also `tests/test_encoding.py`).
- Python >= 3.10 (C13). Use `traceback.format_exception(type(e), e, e.__traceback__)` (the three-argument form).
- Every new public name is exported from `grafo/__init__.py`; `grafo.__all__ == sorted(grafo.__all__)` (C13).
- `UnserializableNodeError` lives in `grafo/errors.py` (C14).
- `grafo/executor.py` imports `encode` and `Codec` by full path `grafo._internal.encoding` (that module is not imported by `grafo._internal`).
- `snapshot()` is a plain (not `async`) method. It changes nothing on the executor or the nodes, appends no event, reads the clock exactly once, and calls each lambda once per call (R2).
- Message formats (exact): value errors `f"Cannot save node {uuid!r}, {slot}: {original message}"`; forward-hook slot `f"on_before_forward[{child_uuid!r}]"` (for child `b`: `on_before_forward['b']`); hook-kwargs slot `f"{hook_slot}.kwargs"`.
- Do not change `RunState` / `NodeState` / `Event` fields, `summary()`, `RunStatus`, `NodeStatus`, or how the executor runs nodes, except recording each error's node.
- Gates (run under `timeout`): `timeout 300 uv run pytest -q tests/`, `uv run ruff check .`, `uv run ruff format --check .`. No type checker.
- `ruff format --check .` also checks ```` ```python ```` blocks in Markdown files. An indented code fragment in a Markdown file must sit between `<!-- fmt:off -->` and `<!-- fmt:on -->`.

## Review Focus

1. **A Node whose `kwargs` holds the node itself** (`tests/conftest.py` `create_node` does `node.kwargs = {"node": node}`). Expected: saved as `{"$node": "<own uuid>"}`, the walk ends, and the node is saved once. Pinned by `test_snapshot_node_whose_kwargs_hold_itself` (Task 2).
2. **`snapshot()` called from a node's own coroutine while that node runs** (not from a hook). Expected: no `SafeExecutionError` (snapshot only reads), the run still completes, the node is saved as `ready` with `runs == 1`. Pinned by `test_snapshot_from_inside_a_running_node` (Task 2).
3. **A hook tuple whose fixed kwargs is `None`** (`(callback, None)`, the common form). Expected: saved as `HookState(hook=name, kwargs={})`. Pinned by `test_snapshot_hook_with_none_fixed_kwargs` (Task 2).
4. **`TreeExecutor(description=None)` and the same root listed twice.** Expected: `state.description == ""`, `state.roots` lists the uuid once and the node is saved once. Pinned by `test_snapshot_description_none_and_duplicate_roots` (Task 2).
5. **A yielding node that yields `Chunk` objects, with no codec.** Expected: `UnserializableValueError` with `node`, `slot == "output"`, `path == "$[0]"`, not a bare `TypeError`. Pinned by `test_snapshot_yielded_chunks_need_a_codec` (Task 3).

## Notes for the implementer

- **Task split differs from the spec's handoff.** The handoff puts the executor's error-node recording into task 1 and everything else into task 2. This plan records error nodes in Task 2, where T5 and T6 prove it (TDD: no untested code in Task 1), and it moves the error wrapping (T12, T13, T14, T16) into its own Task 3. A reviewer can accept the saving logic and reject the error messages separately.
- **Python 3.10 and yielding nodes.** On Python 3.10, a node that yields plain values fails inside `Node._run_yielding` (`Chunk[N](...)` on a slotted generic dataclass raises `TypeError: super(type, obj)`). This bug was there before this branch: `tests/test_yielding.py::test_yielding_mixing_results_and_chunks` fails on 3.10 on `HEAD` too. T4 (`test_snapshot_finished_run`) uses such a node, as the spec asks, so it fails on 3.10 for the same reason. The gates run on uv's default interpreter (3.13 here), where everything passes. Do not fix `Chunk` in this card.
- **Lambdas.** `encode` calls only real lambdas (`__name__ == "<lambda>"`). A named inner `def` in kwargs is not called; it is a non-JSON value. The tests therefore use `lambda: calls.append(1) or z` to count calls.
- **Registries are global.** Every test file that registers functions clears both registries in an `autouse` fixture. Register inside each test, never at import time.

---

## The spec

# Spec: `TreeExecutor.snapshot()`

- **Card:** d05b2713 — "feat: ex.snapshot()"
- **Parent card:** 1eefd143 — "Snapshot, restore and resume"
- **Milestone:** e0ae835d — "Durable runs: pause, resume and serializable runs"
- **Blocked by (done on this branch):** 6435e02b — `RunState`, `NodeState` and friends (commits b90e4e5, 6223597, cf2a4fc)
- **Builds on (done):** a3d85321 (task and hook registries), 0ca09f7d (value encoding), 7134fe25 (event log), 71dec6f8 (`RunStatus`, `ex.status`), 79233229 (`NodeStatus`, `node.runs`), 25837feb (injectable clock)
- **Date:** 2026-12-16
- **Kind:** new feature, additive. One new sync method on `TreeExecutor`, one new error class, two optional attributes on an existing error.

## Sources and inherited constraints

There is no parent spec file in the repository. The parent design lives in the
milestone and parent card descriptions and in the owner's design page "Grafo
durable runs" (Draft 12, 2026-12-16,
`https://claude.ai/artifact/JSsHDZZ8FP4Jr6CfanEY86`). Line numbers for the
design page refer to its saved HTML copy (545 lines), the same copy that the
sibling specs `feat-runstate-and-6435e02b.md`, `feat-value-encoding-0ca09f7d.md`
and `feat-task-and-hook-a3d85321.md` cite. Sibling spec line numbers refer to
the files in `docs/superpowers/specs/` on this branch.

| # | Constraint | Source |
|---|---|---|
| C1 | `snapshot() -> RunState` works at any time. It raises `UnserializableNodeError` for an unregistered coroutine or hook, and `UnserializableValueError` for a value that the codec cannot encode, **naming the node and the key**. | Design page card A note 6 (line 373); **D7** (line 213); **D8** (line 214) |
| C2 | A node that is still running is saved as `ready` (not done); after a restore it runs again from its start. | **D7** (line 213); F9 (line 175); node-state table "running: Saved as ready" (line 344); `feat-runstate-and-6435e02b.md` C9 (line 29) and Out of scope (line 451) |
| C3 | A Node in kwargs or hook kwargs is saved as `{"$node": "uuid"}`; a lambda is called once at save time, and a Node it returns becomes a reference. | **D5** (line 211); `feat-value-encoding-0ca09f7d.md` C1 |
| C4 | Functions are saved by registered name: coroutines in `TaskRegistry`, hooks in `HookRegistry`. A hook is saved as `{"hook": <name>, "kwargs": <encoded fixed kwargs>}`. | **D2** (line 208); card C note 3 (line 410); `feat-runstate-and-6435e02b.md` C1 (line 21) |
| C5 | The snapshot holds structure and state: the edges as they are now, including edges hooks added or removed, and the forward targets. | Alternatives **A2** (line 278); **D9** (line 215); card C note 5 (line 412) |
| C6 | A node's output is `_output`, or `_aggregated_output` for a yielding node. Level and runtime come from `metadata`, timeout from `_timeout`. | Card C note 2 (line 409); `feat-runstate-and-6435e02b.md` C3 (line 23) |
| C7 | Errors are saved as `{node, type, message, traceback}`, not as exception objects. | Card C note 6 (line 413); `feat-runstate-and-6435e02b.md` C4 and `ErrorState` table (lines 108-113) |
| C8 | The event log is part of the saved run; the executor adds no stats API — you read `ex.snapshot()`. | **D15** (line 244) |
| C9 | `snapshot()` saves no queue; readiness is worked out later (D20, card 75f62d6f). | **D20** (line 236) |
| C10 | Nodes never reached are listed as `pending` in the saved run. | **D14** (line 222); F7 (line 169); Q2 (line 253) |
| C11 | The sample saved run lists node `bad` (status `pending`) although the `router → bad` edge is gone after the redirect; `bad` is still referenced by `router`'s hook kwargs. | Card C sample (line 405) and note 5 (line 412) |
| C12 | `RunState` holds already-encoded values; producing JSON-safe values is `snapshot()`'s job. | `feat-runstate-and-6435e02b.md` R1 (lines 75-79) |
| C13 | No new runtime dependency (`dependencies = []`); the API only grows; code that uses none of the new features behaves as on 0.3.7; Python >= 3.10; every new public name is exported from `grafo/__init__.py`. | Milestone and parent card "Rules for every card"; `feat-runstate-and-6435e02b.md` C11-C14 (lines 33-36) |
| C14 | `UnserializableNodeError` lives in `grafo/errors.py`. | Design page Files table, Errors row (line 448) |

**Conflicts and how this spec resolves them.**

- **Which nodes are saved.** The card says "walks the nodes reachable from the
  roots". The design sample (C11) keeps a node that is no longer reachable
  through edges but is still referenced from a hook's kwargs. If `snapshot()`
  saved only edge-reachable nodes, the documented redirect pattern would save
  a `{"$node": "bad"}` reference to a node that is not in the saved run, and
  `restore()` (card aac08319, `decode`) could not resolve it. This spec keeps
  the card's walk and extends "reachable" to also follow Node references found
  while encoding (R3). Nodes reached by neither are not saved, as the card
  says. **Flagged for the card author** in the result note.
- **Value errors.** The card mentions only `UnserializableNodeError`. The
  design page (C1) also requires the value error to name the node and the key.
  This spec keeps the error type `UnserializableValueError` and adds the node
  and slot to it (R6).

## Goal

A caller can call `ex.snapshot()` at any time — before `run()`, from inside a
hook while nodes run, or after the run ended — and get one `RunState` that
holds the whole run as JSON-safe data: the nodes, their encoded inputs and
outputs, the registered names of their functions, the edges as they are now,
the errors with the node that raised each one, and the event log.
`json.dumps(ex.snapshot().to_dict(), allow_nan=False)` succeeds whenever
every saved value is JSON data or the codec can encode it.

## Required behavior

### R1: public names

```python
from grafo import UnserializableNodeError          # new
TreeExecutor.snapshot(self, codec: Codec | None = None) -> RunState   # new, sync
```

- `UnserializableNodeError(Exception)` in `grafo/errors.py`, with a docstring
  like the other errors there. Constructor
  `UnserializableNodeError(message: str, *, node: str, slot: str)`;
  attributes `node` (the node's uuid) and `slot` (R5) hold the given values.
- It is importable from `grafo`, is the same object as
  `grafo.errors.UnserializableNodeError`, and is in `grafo.__all__`, which stays
  sorted (`grafo.__all__ == sorted(grafo.__all__)`).
- `UnserializableValueError` gains two optional keyword-only constructor
  arguments and attributes, `node: str | None = None` and
  `slot: str | None = None`. Existing calls (`path=` only) keep working and
  give `node is None`, `slot is None` (C13).
- `snapshot` is a plain method (not `async`), so a sync caller and an `async`
  hook can both call it. `codec` is passed to every `encode` call it makes.

### R2: what `snapshot()` must not do

- It does not change the executor or any node: `ex.status`, `ex.events`,
  `ex.errors`, each node's `status`, `runs`, `kwargs`, `children`, output and
  hooks are the same before and after. It appends no event and never stops the
  tree.
- It reads the clock exactly once (for `saved_at`, through the executor's
  clock, converted to UTC). If the clock raises, or returns a naive or non-
  `datetime` value, that error propagates out of `snapshot()` unchanged (the
  same `TypeError` / `ValueError` as `ex._now()`), nothing is recorded in
  `ex.errors`, and no event is appended.
- It calls each lambda in the saved values once per `snapshot()` call (C3);
  what a lambda does as a side effect is the caller's concern.
- It does not import or construct anything outside the standard library and
  `grafo` (C13).

### R3: which nodes are saved, and in what order

A node is **saved** if it is a root, a child of a saved node, or a `Node`
found while encoding a saved node's values (kwargs, output, hook kwargs,
forward hook kwargs — including a Node returned by a lambda). Saved nodes are
found by a breadth-first walk with a visited set keyed by uuid, which ends on
cycles:

1. Start with the roots, in `ex.roots` order.
2. Take the next node from the front of the work list. If its uuid was already
   saved, skip it (see the duplicate-uuid rule below). Otherwise save it (R4).
3. Add to the back of the work list, in this order: its children in
   `node.children` order; then each `Node` met while encoding its slots, in
   the slot order of R5 and, inside one value, in `encode`'s order.

`RunState.nodes` keys are in the order the nodes were saved. `RunState.roots`
is `[root.uuid for root in ex.roots]` with later duplicates of the same uuid
dropped. With no roots, `roots`, `nodes` and `edges` are empty.

A node never saved (not a root, child or reference of a saved node) does not
appear anywhere in the state. After `snapshot()`, every `{"$node": u}`
marker in any saved `kwargs`, `output` or hook `kwargs` has `u in state.nodes`.

**Duplicate uuid.** If the walk meets a different `Node` object whose uuid
equals an already-saved node's uuid, `snapshot()` raises
`UnserializableNodeError` with `node` = that uuid and `slot = "uuid"`, and a
message saying two different nodes share the uuid. Meeting the same object
again is not an error.

### R4: one saved node (`NodeState`)

For each saved node `n`, `state.nodes[n.uuid]` is a `NodeState` with:

| Field | Value |
|---|---|
| `task` | `TaskRegistry.name_of(n.coroutine)` (R6 on failure) |
| `status` | `n.status`, except `NodeStatus.RUNNING` is saved as `NodeStatus.READY` (C2). `PENDING`, `READY`, `DONE`, `FAILED` are saved as they are. |
| `runs` | `n.runs`, unchanged (a running node's current run is counted, matching its `node_started` event) |
| `level` | `n.metadata.level` |
| `timeout` | `n._timeout` (may be `None`) |
| `kwargs` | `encode(n.kwargs, codec=codec)` — forwarded inputs already written into `kwargs` are saved with it |
| `output` | `encode(n._aggregated_output, codec=codec)` if `inspect.isasyncgenfunction(n.coroutine)`, else `encode(n._output, codec=codec)` (C6). Saved as it is now, also for a node saved as `ready`. |
| `runtime` | `float(n.metadata.runtime)` |
| `on_connect`, `on_disconnect`, `on_before_run`, `on_after_run` | `None` if the attribute is `None`; else, for the tuple `(callback, fixed_kwargs)`, `HookState(hook=HookRegistry.name_of(callback), kwargs=encode(fixed_kwargs or {}, codec=codec))` |

Registry lookups are by identity (`name_of`), so a function registered under
a name is saved by that name, and an equal-but-different object is
unregistered.

### R4b: edges (`EdgeState`)

For each saved node `p`, in saved order, and each `c` in `p.children`, in
order, one `EdgeState` is appended to `state.edges`:

- `parent = p.uuid`, `child = c.uuid`;
- if `c.uuid in p._forward_map`, with entry `(param, hook)`: `forward = param`,
  and `on_before_forward` is `None` when `hook is None`, else
  `HookState(hook=HookRegistry.name_of(cb), kwargs=encode(fixed or {}, codec=codec))`
  for `hook == (cb, fixed)`;
- otherwise `forward = None`, `on_before_forward = None` (a plain `connect`).

A child listed twice in `p.children` gives two edges. Entries in
`p._forward_map` for a uuid that is not a current child are ignored. `edges`
reflects the graph now (after any connect, disconnect or redirect done by
hooks), not the graph at construction (C5).

### R5: slots and the order they are processed

Every failure names the node and a **slot** string. Slots of one node are
processed in this order, and the first failure is raised:

| Order | Slot string | What |
|---|---|---|
| 1 | `coroutine` | the coroutine's registered name |
| 2 | `kwargs` | `n.kwargs` |
| 3 | `output` | the output value |
| 4-11 | `on_connect`, `on_connect.kwargs`, `on_disconnect`, `on_disconnect.kwargs`, `on_before_run`, `on_before_run.kwargs`, `on_after_run`, `on_after_run.kwargs` | each set hook: its name, then its fixed kwargs |
| 12+ | `on_before_forward[<child uuid>]`, `on_before_forward[<child uuid>].kwargs` | each edge from `n` with a forward hook, in `n.children` order; `node` is the parent's uuid |

Nodes are processed in the walk order of R3. So with several problems in one
tree, the error names the first problem in walk order, then slot order.

### R6: errors

| Condition | Raised | Attributes | Message |
|---|---|---|---|
| Coroutine not in `TaskRegistry` (by identity) | `UnserializableNodeError`, chained `from` the `UnregisteredTaskError` | `node` = uuid, `slot = "coroutine"` | names the uuid with `repr()`, the slot, the function's `__qualname__`, and says it is not registered in the task registry and to register it with `@grafo.task` |
| A hook callback (node hook or forward hook) not in `HookRegistry` | `UnserializableNodeError`, chained `from` the `UnregisteredTaskError` | `node` = uuid (the parent's for a forward hook), `slot` = hook slot (e.g. `"on_after_run"`, `"on_before_forward['b']"`) | names the uuid, the slot, the callback's `__qualname__`, and says to register it with `@grafo.hook` |
| A value in a `kwargs`, `output` or hook-kwargs slot cannot be encoded (non-JSON value with no codec, codec failure, lambda failure, non-`str` dict key, reserved marker, cycle) | a new `UnserializableValueError`, chained `from` the one `encode` raised | `node` = uuid, `slot` = the value slot (e.g. `"kwargs"`, `"on_after_run.kwargs"`), `path` = the original error's `path` unchanged | `f"Cannot save node {uuid!r}, {slot}: {original message}"` |
| Two different `Node` objects share a uuid | `UnserializableNodeError` | `node` = uuid, `slot = "uuid"` | says two different nodes share that uuid |
| The clock fails | the clock's error, unchanged | — | — |

When `snapshot()` raises, nothing is returned and nothing about the executor
or the nodes has changed (R2).

### R7: run-level fields

| Field | Value |
|---|---|
| `run_id` | `ex.name` (the executor's uuid) |
| `status` | `ex.status`, unchanged (a snapshot from inside a hook gives `RunStatus.RUNNING`) |
| `saved_at` | one clock read, aware UTC (R2) |
| `description` | `ex.description` (`""` when the executor's description is `None`) |
| `roots`, `nodes`, `edges` | R3, R4, R4b |
| `errors` | R8 |
| `events` | `ex.events` (a copy of the log, oldest first; C8) |

### R8: errors (`ErrorState`)

`state.errors` has one `ErrorState` per exception in `ex.errors`, in the same
order:

- `node`: the uuid of the node whose run raised that exception (the node the
  worker was running when it recorded the error: coroutine, timeout, hook,
  forwarding or type-check errors all count, matching that node's
  `node_failed` event); `None` for an error not raised by a node run (a clock
  error recorded by the executor). The executor must record which node each
  error came from at the moment it appends the error; pairing errors with
  `node_failed` events afterwards is not required. If the caller removed or
  added items in the public `ex.errors` list, an exception the executor did
  not record from a node gets `node=None`.
- `type`: `type(e).__name__` (the same string as the `node_failed` event's
  `data["type"]`).
- `message`: `str(e)`.
- `traceback`: `"".join(traceback.format_exception(type(e), e, e.__traceback__))`
  (the three-argument form works on Python 3.10).

## Error paths (summary)

| Condition | Result |
|---|---|
| Unregistered coroutine | `UnserializableNodeError`, `slot="coroutine"` |
| Unregistered node hook or forward hook | `UnserializableNodeError`, hook slot |
| Unencodable kwarg / output / hook kwarg | `UnserializableValueError` with `node`, `slot`, original `path` |
| Lambda in kwargs raises, or returns a lambda | `UnserializableValueError` with `node`, `slot` |
| Non-JSON value, `codec=None` | `UnserializableValueError`; with a codec it is saved as `{"$codec": ...}` |
| Two Node objects, one uuid | `UnserializableNodeError`, `slot="uuid"` |
| Clock error | propagates unchanged; nothing recorded |

## Tests

One new file, `tests/test_snapshot.py`, with a module docstring. Import style
as `tests/test_event_log.py`: `from grafo import ...`, `import grafo`,
`import grafo.errors`; `START` and a `TickClock` (copy the class from
`tests/test_event_log.py:19-28`; do not import from another test module).

Registries are class-level globals, so the file has an `autouse` fixture that
clears `TaskRegistry` and `HookRegistry`, yields, and clears them again (as
`tests/test_registry.py:27-33`). Each test registers the functions it needs
with `TaskRegistry.register(name, fn)` / `HookRegistry.register(name, fn)` or
the `@task` / `@hook` decorators applied inside the test; it must not rely on
registration at import time, because the fixture clears it.

A hook that calls `ex.snapshot()` gets the executor through a closure (for
example a `holder: dict` captured by the hook), **not** through hook kwargs: a
lambda returning the executor would be called by `encode` and fail as a
non-JSON value. Hook fixed kwargs in that test are `None`.

Every executor run is wrapped in `asyncio.wait_for(..., timeout=3.0)`, as in
`tests/test_event_log.py` `drive`.

**Tiers.**

- **unit**: no event loop, no executor run — the error class and export
  checks (T1, T2).
- **integration (in-process)**: everything else. A real `TreeExecutor` with
  real `Node`s on the pytest-asyncio loop (`@pytest.mark.asyncio`), because
  `connect`, `run()`, hooks and the worker's error recording only exist in a
  running executor. There is no I/O or process boundary, so no higher tier
  applies; the snapshot → JSON → restore round trip belongs to card aac08319.

| # | Tier | Test | Proves |
|---|---|---|---|
| T1 | unit | `test_unserializable_node_error_exported` | R1: `grafo.UnserializableNodeError is grafo.errors.UnserializableNodeError`; in `grafo.__all__`; `__all__` sorted; `UnserializableNodeError("m", node="a", slot="coroutine")` has `.node == "a"`, `.slot == "coroutine"`, `str(e) == "m"`; `node` and `slot` are keyword-only (`TypeError` when positional). |
| T2 | unit | `test_unserializable_value_error_node_and_slot_optional` | R1/C13: `UnserializableValueError("m", path="$")` has `node is None`, `slot is None`; with `node="a", slot="kwargs"` they are set. |
| T3 | integration | `test_snapshot_before_run` | R3/R4/R4b/R7: `a → b` (`forward="x"`, with a registered `on_before_forward` hook with kwargs `{"k": 1}`), `a → c` plain; not run. `state.status is RunStatus.CREATED`, `roots == ["a"]`, `list(state.nodes) == ["a", "b", "c"]`, all `PENDING`, `runs == 0`, `output is None`, `runtime == 0.0`, `task` names as registered, `level` 0/1/1, `timeout` as given; `edges == [EdgeState(parent="a", child="b", forward="x", on_before_forward=HookState(hook=..., kwargs={"k": 1})), EdgeState(parent="a", child="c")]`; `events == []`, `errors == []`; `saved_at == START` with a `TickClock` and the clock was called once; `ex.events` still empty. |
| T4 | integration | `test_snapshot_finished_run` | Card "finished run": chain `a → b` with `forward="x"`, one yielding node `y` (a second root yielding `1, 2`), a node with kwargs holding another Node. After `run()`: `state.status is RunStatus.COMPLETED`; every node `DONE`, `runs == 1`, `runtime > 0` and a `float`; `a`'s `output` is its return value; `y`'s `output == [1, 2]` (aggregated list); `b`'s `kwargs["x"]` holds `a`'s output (forwarded input); the Node kwarg is `{"$node": uuid}`; `state.events == ex.events`; `json.dumps(state.to_dict(), allow_nan=False)` succeeds and `RunState.from_dict(json.loads(...)) == state`. |
| T5 | integration | `test_snapshot_failed_run` | Card "failed run", R8: root `r` with children `bad` (raises `ValueError("boom")`) and `slow` (sleeps 0.1 s, has a child `late`). After `run()`: `status is RunStatus.FAILED`; `nodes["bad"].status is NodeStatus.FAILED`; `errors == [ErrorState(node="bad", type="ValueError", message="boom", traceback=<...>)]` with `"ValueError: boom"` in the traceback and `"Traceback"` at its start; `slow` is `DONE`; `late` is `PENDING` or `READY` exactly as `late.status` on the live node (saved as it is; no queue saved, C9); the `node_failed` event's `node == errors[0].node`. |
| T6 | integration | `test_snapshot_clock_error_has_no_node` | R8: `FailingClock` (copied from `tests/test_event_log.py:31-46`) failing only on its 2nd call, one root. After `run()`: `ex.errors` holds the `RuntimeError("clock")`; `state.errors[0].node is None`, `type == "RuntimeError"`, `message == "clock"`. |
| T7 | integration | `test_snapshot_mid_run_from_hook` | Card "mid-run from inside a hook", C2, R2: roots `a` (fast, with a registered `on_after_run` hook) and `s` (sleeps 0.2 s, so it is still running); the hook calls `holder["ex"].snapshot()` and stores the result. Then the run completes. In the stored state: `status is RunStatus.RUNNING`; `nodes["a"].status is NodeStatus.READY` and `runs == 1` (it was running: its hook had not returned); `nodes["s"].status is NodeStatus.READY` (running); no `completed` event; the events end with no `node_finished` for `a`. After the run: live `a.status is NodeStatus.DONE`, `ex.status is RunStatus.COMPLETED`, and `ex.events` has the same types it has in the same tree without the hook's snapshot (snapshot appended nothing). |
| T8 | integration | `test_snapshot_does_not_mutate` | R2: on a finished run, record `ex.status`, `ex.events`, `list(ex.errors)`, and each node's `status`, `runs`, `dict(kwargs)`, `list(children)`; call `snapshot()` twice; all equal after; the two states are equal except `saved_at`. With a `TickClock`, each `snapshot()` advances `clock.calls` by exactly 1. |
| T9 | integration | `test_snapshot_redirect_hook_pattern` | Card "redirect hook pattern", C3, C11, R3: the graph of `docs/user-guide/event-callbacks.md:47-72` with registered `router_coroutine`, `process_success(flag)`, `process_failure(flag)` and hook `redirect_callback`. Before the run: `nodes["router"].on_after_run == HookState(hook="redirect_callback", kwargs={"router_node": {"$node": "router"}, "success_node": {"$node": "success"}, "failure_node": {"$node": "failure"}})`; the two edges carry the `Node.AUTO`-resolved `forward` name `"flag"`. After the run (`data="input"`, so it redirects to `failure`): the same hook kwargs; `"success"` and `"failure"` are both in `state.nodes` (`success` is `PENDING`); every `$node` value found anywhere in the dict from `state.to_dict()` is a key of `state.nodes`. Do not assert the exact post-run edge list (see Out of scope: `redirect` bug). |
| T10 | integration | `test_snapshot_saves_referenced_unreachable_node` | R3: root `a` whose kwargs hold `lambda: z` and whose `on_before_run` hook kwargs hold Node `w`; `z` and `w` are not connected to anything, `z` has a child `zc`. `list(state.nodes) == ["a", "z", "w", "zc"]` (R3: `a`'s references in slot order — `kwargs` before `on_before_run.kwargs` — queue `z` then `w`; `zc` is queued when `z` is saved); `a`'s saved `kwargs` and hook kwargs hold `{"$node": "z"}` and `{"$node": "w"}`; a Node `u` not referenced anywhere is absent; the lambda was called once per `snapshot()` (counter). |
| T11 | integration | `test_snapshot_cycle_terminates` | R3: `a → b → a` (connect back), not run; `snapshot()` returns; `list(state.nodes) == ["a", "b"]`; edges `a→b`, `b→a`. |
| T12 | integration | `test_snapshot_unregistered_coroutine` | Card, R6: root `a` with an unregistered coroutine → `UnserializableNodeError` with `.node == "a"`, `.slot == "coroutine"`, `"'a'"` and `"coroutine"` and the function's `__qualname__` in the message, `isinstance(e.__cause__, UnregisteredTaskError)`. |
| T13 | integration | `test_snapshot_unregistered_hook` (parametrized over `on_connect`, `on_disconnect`, `on_before_run`, `on_after_run`, forward hook) | Card, R6: the coroutine registered, the hook not → `UnserializableNodeError` with `.node` the node's uuid (the parent's for the forward hook) and `.slot` the hook slot (`"on_before_forward['b']"` for the forward hook); cause is `UnregisteredTaskError`. A hook registered under a name but passed as a different object (a wrapper) also raises. |
| T14 | integration | `test_snapshot_unencodable_value_names_node_and_slot` (parametrized: kwargs `{"o": object()}`; hook kwargs `{"o": object()}`; output `object()` after a run; lambda that raises) | R6/C1: `UnserializableValueError` with `.node`, `.slot` (`"kwargs"`, `"on_after_run.kwargs"`, `"output"`, `"kwargs"`), `.path` equal to the path `encode` reports (e.g. `"$['o']"`), the message starts with `f"Cannot save node {uuid!r}, {slot}: "`, `__cause__` is an `UnserializableValueError`. |
| T15 | integration | `test_snapshot_with_codec` | R1 codec: a kwarg `Decimal("1.5")` with a codec that encodes `Decimal` as `str` → saved as `{"$codec": "1.5"}`; `snapshot()` with no codec on the same tree raises `UnserializableValueError` (default `codec=None`). |
| T16 | integration | `test_snapshot_duplicate_uuid` | R3: two different Nodes with uuid `"x"` both children of root `r` → `UnserializableNodeError`, `.node == "x"`, `.slot == "uuid"`; the same Node connected under two parents (a diamond) is saved once with two edges. |
| T17 | integration | `test_snapshot_no_roots` | R3/R7: `TreeExecutor()` → `roots == []`, `nodes == {}`, `edges == []`, `status is RunStatus.CREATED`, `description == ""`, `run_id == ex.name`. |

The whole existing suite must still pass without edits (C13).

Verification gates (run under `timeout`, e.g. `timeout 300 uv run pytest -q tests/`):
`uv run pytest -q tests/`, `uv run ruff check .`, `uv run ruff format --check .`.
No type checker is configured.

## Files

- Modify: `grafo/errors.py` — `UnserializableNodeError` (R1); optional `node` / `slot` on `UnserializableValueError` (R1).
- Modify: `grafo/__init__.py` — import and export `UnserializableNodeError`; `__all__` sorted.
- Modify: `grafo/executor.py` — `snapshot()` (R2-R8) and recording the failing node's uuid with each error appended in the worker (R8). Import `encode` and `Codec` by full path `grafo._internal.encoding` (that module's docstring: `grafo._internal` does not import it), the registries from `.registry`, the state classes from `.state`.
- Modify (if needed): `grafo/_internal/encoding.py` — a way for a caller to learn which `Node` objects `encode` met (e.g. an optional keyword-only collector argument, default `None`), so `snapshot()` finds referenced nodes without calling lambdas a second time (R2, R3). Behavior with the argument absent is unchanged; `tests/test_encoding.py` passes without edits.
- Create: `tests/test_snapshot.py` — T1-T17.

## Out of scope

- `TreeExecutor.restore()`, decoding `$node` / `$codec`, task lookup by name: card aac08319. A saved node with status `ready` whose children already hold its forwarded output in their `kwargs` (a node snapshotted from its own `on_after_run`) would raise `ForwardingOverrideError` if simply run again; handling that on resume is card 75f62d6f's / aac08319's concern, not `snapshot()`'s. This spec saves the live state as it is.
- Readiness from the graph and the log (D20), `resume()`: card 75f62d6f. `snapshot()` saves node statuses as they are on the live nodes (only `running` becomes `ready`); it does not compute readiness.
- `on_checkpoint` (calling `snapshot()` after each node): card f2807659. `validate()`: card 2b0cecf5. `pause()` / `Pause`: cards 154e564e, e62ad122.
- A `codec` argument on `TreeExecutor.__init__` (design card A note 4): belongs with `restore()` / `on_checkpoint`; this card takes the codec only as a `snapshot()` argument.
- Clearing or resetting a running node's partial output when it is saved as `ready`.
- The existing bug in `Node.redirect` (it removes from `self.children` while iterating it, so with two children only the first is disconnected): not this card; T9 avoids asserting the post-redirect edge list.
- API-reference and user-guide pages: card c37b1491.
- Any change to `RunState` / `NodeState` / `Event` fields, `summary()`, `RunStatus`, `NodeStatus`, or to how the executor runs nodes, other than recording each error's node.

## Handoff to planner

Two tasks are enough; both edit `grafo/executor.py`, so run them in order.

1. **Errors and exports, error-node tracking:** `UnserializableNodeError`, optional `node`/`slot` on `UnserializableValueError`, export, and the executor recording each error's node uuid. Tests T1, T2 (the error-node tracking is proven through `snapshot()` in task 2's T5/T6; a task-1 test may check it through a private helper only if the plan keeps that helper).
2. **`snapshot()`:** the encode collector (if used), the walk, nodes, edges, errors, events, error wrapping. Tests T3-T17.

Keep `ruff format` off plan code snippets that are shown indented inside list
items (commit ec6682b).

Review Focus candidates (input classes the tests above do not fully pin):

- A Node whose `kwargs` holds itself (`tests/conftest.py` `create_node` does this: `{"node": node}`): saved as a `$node` self-reference, no infinite walk.
- A yielding node that yields `Chunk` objects: `_aggregated_output` holds `Chunk`s, which are not JSON; with no codec, `snapshot()` raises `UnserializableValueError` with `slot="output"`, not a bare `TypeError`.
- `snapshot()` called from a node's own coroutine (not a hook) while that node runs: the node is saved `ready`, and `Node.__setattr__`'s running guard is never tripped because `snapshot()` only reads.
- A hook tuple whose fixed kwargs is `None`: saved as `HookState(kwargs={})`.
- A `TreeExecutor(description=None)`: `state.description == ""`.

---

## File structure

| File | Change | Responsibility |
|---|---|---|
| `grafo/errors.py` | Modify | New `UnserializableNodeError(message, *, node, slot)`; `UnserializableValueError` gains optional `node` / `slot`. |
| `grafo/__init__.py` | Modify | Import and export `UnserializableNodeError`; `__all__` stays sorted. |
| `grafo/_internal/encoding.py` | Modify | `encode(value, *, codec=None, found=None)`: appends each `Node` met to `found`. Unchanged when `found` is `None`. |
| `grafo/executor.py` | Modify | Module-level `_save_value`, `_save_hook`, `_save_node` (and `_label` in Task 3); `TreeExecutor._error_nodes`, `__error_node()`, `snapshot()`. |
| `tests/test_snapshot.py` | Create | T1-T17 plus the Review Focus tests. |

---

### Task 1: `UnserializableNodeError` and optional `node` / `slot` on `UnserializableValueError`

**Files:**
- Modify: `grafo/errors.py` (the `UnserializableValueError` class)
- Modify: `grafo/__init__.py`
- Create: `tests/test_snapshot.py`

**Interfaces:**
- Consumes: nothing new.
- Produces:
  - `grafo.errors.UnserializableNodeError(message: str, *, node: str, slot: str)` with attributes `.node: str`, `.slot: str`; exported as `grafo.UnserializableNodeError`.
  - `grafo.errors.UnserializableValueError(message: str, *, path: str, node: str | None = None, slot: str | None = None)` with attributes `.path`, `.node`, `.slot`.

- [ ] **Step 1: Write the failing tests**

Create `tests/test_snapshot.py` with exactly this content:

```python
"""`TreeExecutor.snapshot()` saves the whole run, at any time, as one
`RunState` of JSON-safe data: the nodes, their encoded inputs and outputs,
the registered names of their functions, the edges as they are now, the
errors with the node that raised each one, and the event log."""

import pytest

import grafo
import grafo.errors
from grafo import UnserializableNodeError, UnserializableValueError

# --- Error class and exports (unit) -------------------------------------------


def test_unserializable_node_error_exported():
    assert grafo.UnserializableNodeError is grafo.errors.UnserializableNodeError
    assert "UnserializableNodeError" in grafo.__all__
    assert grafo.__all__ == sorted(grafo.__all__)

    error = UnserializableNodeError("m", node="a", slot="coroutine")
    assert error.node == "a"
    assert error.slot == "coroutine"
    assert str(error) == "m"

    with pytest.raises(TypeError):
        UnserializableNodeError("m", "a", "coroutine")  # type: ignore[misc]


def test_unserializable_value_error_node_and_slot_optional():
    plain = UnserializableValueError("m", path="$")
    assert plain.path == "$"
    assert plain.node is None
    assert plain.slot is None

    named = UnserializableValueError("m", path="$['o']", node="a", slot="kwargs")
    assert named.path == "$['o']"
    assert named.node == "a"
    assert named.slot == "kwargs"
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `timeout 300 uv run pytest -q tests/test_snapshot.py`
Expected: FAIL. Collection error `ImportError: cannot import name 'UnserializableNodeError' from 'grafo'`.

- [ ] **Step 3: Add the error class and the optional attributes**

In `grafo/errors.py`, replace the whole `class UnserializableValueError(Exception):` block (from its `class` line to the line `        self.path = path`) with these two classes. `UnsupportedSchemaError` below it stays as it is.

```python
class UnserializableNodeError(Exception):
    """
    Exception raised when `TreeExecutor.snapshot()` cannot save a node: its coroutine or one of its hooks is not registered, or two different nodes share one uuid.

    `node` is the uuid of the node that cannot be saved (the parent's uuid for a forward hook). `slot` names the part of the node, for example `coroutine`, `on_after_run`, `on_before_forward['b']` or `uuid`.
    """

    def __init__(self, message: str, *, node: str, slot: str) -> None:
        super().__init__(message)
        self.node = node
        self.slot = slot


class UnserializableValueError(Exception):
    """
    Exception raised when a value cannot be encoded to JSON-safe data, or data cannot be decoded back.

    `path` names where the value sits inside the top-level value, for example `$['kwargs']['router_node'][1]`.
    `node` and `slot` are set when `TreeExecutor.snapshot()` raises it: the uuid of the node and the part of the node (for example `kwargs` or `on_after_run.kwargs`) that holds the value. Otherwise they are None.
    """

    def __init__(
        self,
        message: str,
        *,
        path: str,
        node: str | None = None,
        slot: str | None = None,
    ) -> None:
        super().__init__(message)
        self.path = path
        self.node = node
        self.slot = slot
```

- [ ] **Step 4: Export the new name**

Replace the whole content of `grafo/__init__.py` with:

```python
from ._internal.encoding import Codec
from .components import Chunk, Node
from .errors import (
    UnregisteredTaskError,
    UnserializableNodeError,
    UnserializableValueError,
    UnsupportedSchemaError,
)
from .executor import TreeExecutor
from .registry import HookRegistry, TaskRegistry, hook, task
from .state import (
    EdgeState,
    ErrorState,
    Event,
    HookState,
    NodeState,
    NodeStatus,
    RunState,
    RunStatus,
)

__all__ = [
    "Chunk",
    "Codec",
    "EdgeState",
    "ErrorState",
    "Event",
    "HookRegistry",
    "HookState",
    "Node",
    "NodeState",
    "NodeStatus",
    "RunState",
    "RunStatus",
    "TaskRegistry",
    "TreeExecutor",
    "UnregisteredTaskError",
    "UnserializableNodeError",
    "UnserializableValueError",
    "UnsupportedSchemaError",
    "hook",
    "task",
]
```

- [ ] **Step 5: Run the tests to verify they pass**

Run: `timeout 300 uv run pytest -q tests/test_snapshot.py`
Expected: PASS (2 passed).

- [ ] **Step 6: Run the gates**

Run: `timeout 300 uv run pytest -q tests/ && uv run ruff check . && uv run ruff format --check .`
Expected: all tests pass, `All checks passed!`, all files already formatted.

- [ ] **Step 7: Commit**

```bash
git add grafo/errors.py grafo/__init__.py tests/test_snapshot.py
git commit -m "feat: add UnserializableNodeError and node/slot on UnserializableValueError"
```

---

### Task 2: `snapshot()` saves nodes, edges, errors and events

**Files:**
- Modify: `grafo/_internal/encoding.py` (`encode`, `_encode`, `_encode_dict`)
- Modify: `grafo/executor.py` (imports; new module-level helpers before `class TreeExecutor`; `__init__`; the worker's `except` block; new `__error_node` and `snapshot` before `__branch_depth_first_search`)
- Modify: `tests/test_snapshot.py`

**Interfaces:**
- Consumes (Task 1): `UnserializableNodeError`, `UnserializableValueError` (tests only).
- Consumes (existing): `TaskRegistry.name_of(fn) -> str`, `HookRegistry.name_of(fn) -> str` (by identity; raise `UnregisteredTaskError`); `RunState`, `NodeState`, `EdgeState`, `ErrorState`, `HookState` from `grafo.state`; `TreeExecutor._now() -> datetime`; `TreeExecutor.events -> list[Event]` (a copy).
- Produces:
  - `grafo._internal.encoding.encode(value: Any, *, codec: Codec | None = None, found: list[Node] | None = None) -> Any`.
  - `grafo.executor._save_value(uuid: str, slot: str, value: Any, codec: Codec | None, found: list[Node]) -> Any`.
  - `grafo.executor._save_hook(uuid: str, slot: str, prop: tuple[Callable[..., Any], dict[str, Any] | None] | None, codec: Codec | None, found: list[Node]) -> HookState | None`.
  - `grafo.executor._save_node(node: Node, codec: Codec | None, found: list[Node]) -> tuple[NodeState, list[EdgeState]]`.
  - `TreeExecutor._error_nodes: list[tuple[Exception, str]]`, `TreeExecutor.__error_node(error) -> str | None`.
  - `TreeExecutor.snapshot(self, codec: Codec | None = None) -> RunState`.

- [ ] **Step 1: Write the failing tests**

1a. In `tests/test_snapshot.py`, replace the import block (the five lines from `import pytest` to `from grafo import UnserializableNodeError, UnserializableValueError`) with:

```python
import asyncio
import dataclasses
import json
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

import pytest

import grafo
import grafo.errors
from grafo import (
    EdgeState,
    ErrorState,
    HookRegistry,
    HookState,
    Node,
    NodeStatus,
    RunState,
    RunStatus,
    TaskRegistry,
    TreeExecutor,
    UnserializableNodeError,
    UnserializableValueError,
)
from grafo._internal.encoding import encode
```

1b. Directly after that import block, and before the line `# --- Error class and exports (unit) ---...`, insert this block. Leave one blank line between the last import line and `START = ...`, and two blank lines between the end of `node_refs` and the `# --- Error class` comment:

```python
START = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)


class TickClock:
    """A fake clock: the n-th call (n from 0) returns START + n seconds."""

    def __init__(self) -> None:
        self.calls = 0

    def __call__(self) -> datetime:
        value = START + timedelta(seconds=self.calls)
        self.calls += 1
        return value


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


class DecimalCodec:
    """Saves a Decimal as its string."""

    def encode(self, value: Any) -> Any:
        return str(value)

    def decode(self, data: Any) -> Any:
        return Decimal(data)


@pytest.fixture(autouse=True)
def clean_registries():
    TaskRegistry.clear()
    HookRegistry.clear()
    yield
    TaskRegistry.clear()
    HookRegistry.clear()


def registered_task(name: str) -> Callable[..., Any]:
    """A new coroutine function that returns `name`, registered as `name`."""

    async def coroutine(**kwargs: Any) -> str:
        return name

    TaskRegistry.register(name, coroutine)
    return coroutine


def registered_hook(name: str) -> Callable[..., Any]:
    """A new hook that does nothing, registered as `name`. Takes any arguments,
    so it also works as an `on_before_forward` hook."""

    async def callback(*args: Any, **kwargs: Any) -> None:
        return None

    HookRegistry.register(name, callback)
    return callback


async def drive(executor: TreeExecutor) -> list:
    """Run the tree, failing the test after 3 seconds."""
    return await asyncio.wait_for(executor.run(), timeout=3.0)


def node_refs(value: Any) -> list[str]:
    """Every uuid in a `{"$node": uuid}` marker anywhere inside `value`."""
    if isinstance(value, dict):
        if list(value) == ["$node"]:
            return [value["$node"]]
        return [uuid for item in value.values() for uuid in node_refs(item)]
    if isinstance(value, list):
        return [uuid for item in value for uuid in node_refs(item)]
    return []
```

1c. Append at the end of the file (two blank lines after the last test):

```python
# --- encode() collects the Nodes it meets (unit) ------------------------------


def test_encode_collects_nodes_in_order():
    a = Node(registered_task("a"), uuid="a", timeout=5)
    b = Node(registered_task("b"), uuid="b", timeout=5)
    calls: list[int] = []
    found: list[Node] = []

    data = encode({"x": a, "y": [lambda: calls.append(1) or b], "z": a}, found=found)

    assert data == {"x": {"$node": "a"}, "y": [{"$node": "b"}], "z": {"$node": "a"}}
    assert found == [a, b, a]
    assert calls == [1]
    assert encode({"x": a}) == {"x": {"$node": "a"}}


# --- What snapshot() saves (integration) --------------------------------------


@pytest.mark.asyncio
async def test_snapshot_before_run():
    async def b_task(x: Any) -> Any:
        return x

    TaskRegistry.register("b_task", b_task)
    forward_hook = registered_hook("double")
    a = Node(registered_task("a_task"), uuid="a", timeout=5)
    b = Node(b_task, uuid="b", timeout=7)
    c = Node(registered_task("c_task"), uuid="c", timeout=None)
    await a.connect(b, forward="x", on_before_forward=(forward_hook, {"k": 1}))
    await a.connect(c)
    clock = TickClock()
    executor = TreeExecutor(uuid="run-1", roots=[a], clock=clock)

    state = executor.snapshot()

    assert isinstance(state, RunState)
    assert state.run_id == "run-1"
    assert state.status is RunStatus.CREATED
    assert state.saved_at == START
    assert clock.calls == 1
    assert state.roots == ["a"]
    assert list(state.nodes) == ["a", "b", "c"]
    assert [n.task for n in state.nodes.values()] == ["a_task", "b_task", "c_task"]
    assert [n.level for n in state.nodes.values()] == [0, 1, 1]
    assert [n.timeout for n in state.nodes.values()] == [5, 7, None]
    for saved in state.nodes.values():
        assert saved.status is NodeStatus.PENDING
        assert saved.runs == 0
        assert saved.output is None
        assert saved.kwargs == {}
        assert saved.runtime == 0.0
        assert isinstance(saved.runtime, float)
    assert state.edges == [
        EdgeState(
            parent="a",
            child="b",
            forward="x",
            on_before_forward=HookState(hook="double", kwargs={"k": 1}),
        ),
        EdgeState(parent="a", child="c"),
    ]
    assert state.events == []
    assert state.errors == []
    assert executor.events == []


@pytest.mark.asyncio
async def test_snapshot_finished_run():
    async def produce() -> int:
        return 5

    async def consume(ref: Node, x: int) -> int:
        return x + 1

    async def count():
        yield 1
        yield 2

    TaskRegistry.register("produce", produce)
    TaskRegistry.register("consume", consume)
    TaskRegistry.register("count", count)
    a = Node(produce, uuid="a", timeout=5)
    b = Node(consume, uuid="b", kwargs={"ref": a}, timeout=5)
    y = Node(count, uuid="y", timeout=5)
    await a.connect(b, forward="x")
    executor = TreeExecutor(roots=[a, y])
    await drive(executor)

    state = executor.snapshot()

    assert state.status is RunStatus.COMPLETED
    assert list(state.nodes) == ["a", "y", "b"]
    for saved in state.nodes.values():
        assert saved.status is NodeStatus.DONE
        assert saved.runs == 1
        assert isinstance(saved.runtime, float)
        assert saved.runtime > 0
    assert state.nodes["a"].output == 5
    assert state.nodes["y"].output == [1, 2]
    assert state.nodes["b"].output == 6
    assert state.nodes["b"].kwargs == {"ref": {"$node": "a"}, "x": 5}
    assert state.edges == [EdgeState(parent="a", child="b", forward="x")]
    assert state.events == executor.events
    text = json.dumps(state.to_dict(), allow_nan=False)
    assert RunState.from_dict(json.loads(text)) == state


@pytest.mark.asyncio
async def test_snapshot_failed_run():
    async def bad_task() -> None:
        await asyncio.sleep(0.01)  # so that `slow` has started when this fails
        raise ValueError("boom")

    async def slow_task() -> str:
        await asyncio.sleep(0.1)
        return "slow"

    TaskRegistry.register("bad_task", bad_task)
    TaskRegistry.register("slow_task", slow_task)
    r = Node(registered_task("r_task"), uuid="r", timeout=5)
    bad = Node(bad_task, uuid="bad", timeout=5)
    slow = Node(slow_task, uuid="slow", timeout=5)
    late = Node(registered_task("late_task"), uuid="late", timeout=5)
    await r.connect(bad)
    await r.connect(slow)
    await slow.connect(late)
    executor = TreeExecutor(roots=[r])
    await drive(executor)

    state = executor.snapshot()

    assert state.status is RunStatus.FAILED
    assert state.nodes["r"].status is NodeStatus.DONE
    assert state.nodes["bad"].status is NodeStatus.FAILED
    assert state.nodes["slow"].status is NodeStatus.DONE
    assert state.nodes["late"].status is late.status
    assert state.nodes["late"].runs == 0
    assert len(state.errors) == 1
    error = state.errors[0]
    assert error == ErrorState(
        node="bad", type="ValueError", message="boom", traceback=error.traceback
    )
    assert error.traceback.startswith("Traceback")
    assert "ValueError: boom" in error.traceback
    failed = [event for event in state.events if event.type == "node_failed"]
    assert [event.node for event in failed] == [error.node]


@pytest.mark.asyncio
async def test_snapshot_clock_error_has_no_node():
    a = Node(registered_task("a_task"), uuid="a", timeout=5)
    executor = TreeExecutor(roots=[a], clock=FailingClock(fail_on=(2,)))
    await drive(executor)
    assert [str(e) for e in executor.errors] == ["clock"]

    state = executor.snapshot()

    assert len(state.errors) == 1
    assert state.errors[0].node is None
    assert state.errors[0].type == "RuntimeError"
    assert state.errors[0].message == "clock"


async def _mid_run_tree(take: bool) -> tuple[TreeExecutor, Node, dict[str, Any]]:
    """Roots `a` (fast; its `on_after_run` hook takes a snapshot when `take`)
    and `s` (sleeps 0.2 s, so it is still running then). Runs the tree."""
    holder: dict[str, Any] = {}

    async def fast() -> str:
        await asyncio.sleep(0.01)
        return "a"

    async def sleepy() -> str:
        await asyncio.sleep(0.2)
        return "s"

    async def take_snapshot() -> None:
        if take:
            holder["state"] = holder["ex"].snapshot()

    TaskRegistry.register("fast", fast)
    TaskRegistry.register("sleepy", sleepy)
    HookRegistry.register("take_snapshot", take_snapshot)
    a = Node(fast, uuid="a", timeout=5, on_after_run=(take_snapshot, None))
    s = Node(sleepy, uuid="s", timeout=5)
    executor = TreeExecutor(roots=[a, s])
    holder["ex"] = executor
    await drive(executor)
    TaskRegistry.clear()
    HookRegistry.clear()
    return executor, a, holder


@pytest.mark.asyncio
async def test_snapshot_mid_run_from_hook():
    executor, a, holder = await _mid_run_tree(take=True)
    plain, _, _ = await _mid_run_tree(take=False)

    state = holder["state"]
    assert state.status is RunStatus.RUNNING
    assert state.nodes["a"].status is NodeStatus.READY
    assert state.nodes["a"].runs == 1
    assert state.nodes["a"].on_after_run == HookState(hook="take_snapshot")
    assert state.nodes["s"].status is NodeStatus.READY
    assert state.nodes["s"].runs == 1
    types = [event.type for event in state.events]
    assert "completed" not in types
    assert "node_finished" not in types
    assert a.status is NodeStatus.DONE
    assert executor.status is RunStatus.COMPLETED
    assert [(e.type, e.node) for e in executor.events] == [
        (e.type, e.node) for e in plain.events
    ]


@pytest.mark.asyncio
async def test_snapshot_does_not_mutate():
    a = Node(registered_task("a_task"), uuid="a", kwargs={"n": 1}, timeout=5)
    b = Node(registered_task("b_task"), uuid="b", timeout=5)
    await a.connect(b)
    clock = TickClock()
    executor = TreeExecutor(roots=[a], clock=clock)
    await drive(executor)
    status = executor.status
    events = executor.events
    errors = list(executor.errors)
    nodes = [
        (n.status, n.runs, dict(n.kwargs), list(n.children), n._output) for n in (a, b)
    ]
    calls = clock.calls

    first = executor.snapshot()
    assert clock.calls == calls + 1
    second = executor.snapshot()
    assert clock.calls == calls + 2

    assert executor.status is status
    assert executor.events == events
    assert list(executor.errors) == errors
    assert [
        (n.status, n.runs, dict(n.kwargs), list(n.children), n._output) for n in (a, b)
    ] == nodes
    assert second.saved_at == first.saved_at + timedelta(seconds=1)
    assert dataclasses.replace(second, saved_at=first.saved_at) == first


@pytest.mark.asyncio
async def test_snapshot_redirect_hook_pattern():
    async def process_success(flag: bool) -> str:
        return f"Success: {flag}"

    async def process_failure(flag: bool) -> str:
        return f"Failure: {flag}"

    async def router_coroutine(data: str) -> bool:
        return len(data) > 5

    async def redirect_callback(
        router_node: Node, success_node: Node, failure_node: Node
    ) -> None:
        if router_node.output:
            await router_node.redirect([success_node])
        else:
            await router_node.redirect([failure_node])

    for fn in (process_success, process_failure, router_coroutine):
        TaskRegistry.register(fn.__name__, fn)
    HookRegistry.register("redirect_callback", redirect_callback)
    success = Node(process_success, uuid="success", timeout=5)
    failure = Node(process_failure, uuid="failure", timeout=5)
    router = Node(router_coroutine, uuid="router", kwargs={"data": "input"}, timeout=5)
    router.on_after_run = (
        redirect_callback,
        {
            "router_node": lambda: router,
            "success_node": success,
            "failure_node": failure,
        },
    )
    await router.connect(success, forward=Node.AUTO)
    await router.connect(failure, forward=Node.AUTO)
    executor = TreeExecutor(roots=[router])
    hook_state = HookState(
        hook="redirect_callback",
        kwargs={
            "router_node": {"$node": "router"},
            "success_node": {"$node": "success"},
            "failure_node": {"$node": "failure"},
        },
    )

    before = executor.snapshot()
    assert before.nodes["router"].on_after_run == hook_state
    assert before.edges == [
        EdgeState(parent="router", child="success", forward="flag"),
        EdgeState(parent="router", child="failure", forward="flag"),
    ]

    await drive(executor)
    after = executor.snapshot()

    assert after.nodes["router"].on_after_run == hook_state
    assert "success" in after.nodes
    assert "failure" in after.nodes
    assert after.nodes["success"].status is NodeStatus.PENDING
    refs = node_refs(after.to_dict())
    assert refs
    assert set(refs) <= set(after.nodes)


@pytest.mark.asyncio
async def test_snapshot_saves_referenced_unreachable_node():
    z = Node(registered_task("z_task"), uuid="z", timeout=5)
    w = Node(registered_task("w_task"), uuid="w", timeout=5)
    zc = Node(registered_task("zc_task"), uuid="zc", timeout=5)
    u = Node(registered_task("u_task"), uuid="u", timeout=5)
    await z.connect(zc)
    calls: list[int] = []
    a = Node(
        registered_task("a_task"),
        uuid="a",
        kwargs={"z": lambda: calls.append(1) or z},
        timeout=5,
        on_before_run=(registered_hook("before"), {"w": w}),
    )
    executor = TreeExecutor(roots=[a])

    state = executor.snapshot()

    assert list(state.nodes) == ["a", "z", "w", "zc"]
    assert u.uuid not in state.nodes
    assert state.nodes["a"].kwargs == {"z": {"$node": "z"}}
    assert state.nodes["a"].on_before_run == HookState(
        hook="before", kwargs={"w": {"$node": "w"}}
    )
    assert state.edges == [EdgeState(parent="z", child="zc")]
    assert calls == [1]
    executor.snapshot()
    assert calls == [1, 1]


@pytest.mark.asyncio
async def test_snapshot_cycle_terminates():
    a = Node(registered_task("a_task"), uuid="a", timeout=5)
    b = Node(registered_task("b_task"), uuid="b", timeout=5)
    await a.connect(b)
    await b.connect(a)
    executor = TreeExecutor(roots=[a])

    state = executor.snapshot()

    assert list(state.nodes) == ["a", "b"]
    assert state.edges == [
        EdgeState(parent="a", child="b"),
        EdgeState(parent="b", child="a"),
    ]


@pytest.mark.asyncio
async def test_snapshot_with_codec():
    a = Node(
        registered_task("a_task"),
        uuid="a",
        kwargs={"amount": Decimal("1.5")},
        timeout=5,
    )
    executor = TreeExecutor(roots=[a])

    state = executor.snapshot(codec=DecimalCodec())

    assert state.nodes["a"].kwargs == {"amount": {"$codec": "1.5"}}
    json.dumps(state.to_dict(), allow_nan=False)
    with pytest.raises(UnserializableValueError):
        executor.snapshot()


def test_snapshot_no_roots():
    executor = TreeExecutor()

    state = executor.snapshot()

    assert state.run_id == executor.name
    assert state.status is RunStatus.CREATED
    assert state.description == ""
    assert state.roots == []
    assert state.nodes == {}
    assert state.edges == []
    assert state.errors == []
    assert state.events == []


# --- Review Focus: inputs the spec implies (integration) ----------------------


@pytest.mark.asyncio
async def test_snapshot_node_whose_kwargs_hold_itself():
    a = Node(registered_task("a_task"), uuid="a", timeout=5)
    a.kwargs = {"node": a}
    executor = TreeExecutor(roots=[a])

    state = executor.snapshot()

    assert list(state.nodes) == ["a"]
    assert state.nodes["a"].kwargs == {"node": {"$node": "a"}}


@pytest.mark.asyncio
async def test_snapshot_from_inside_a_running_node():
    holder: dict[str, Any] = {}

    async def look() -> str:
        holder["state"] = holder["ex"].snapshot()
        return "done"

    TaskRegistry.register("look", look)
    a = Node(look, uuid="a", timeout=5)
    executor = TreeExecutor(roots=[a])
    holder["ex"] = executor
    await drive(executor)

    assert executor.errors == []
    assert a.status is NodeStatus.DONE
    state = holder["state"]
    assert state.status is RunStatus.RUNNING
    assert state.nodes["a"].status is NodeStatus.READY
    assert state.nodes["a"].runs == 1
    assert state.nodes["a"].output is None


def test_snapshot_hook_with_none_fixed_kwargs():
    a = Node(
        registered_task("a_task"),
        uuid="a",
        timeout=5,
        on_connect=(registered_hook("joined"), None),
    )
    executor = TreeExecutor(roots=[a])

    state = executor.snapshot()

    assert state.nodes["a"].on_connect == HookState(hook="joined", kwargs={})
    assert state.nodes["a"].on_disconnect is None


def test_snapshot_description_none_and_duplicate_roots():
    a = Node(registered_task("a_task"), uuid="a", timeout=5)
    executor = TreeExecutor(description=None, roots=[a, a])

    state = executor.snapshot()

    assert state.description == ""
    assert state.roots == ["a"]
    assert list(state.nodes) == ["a"]
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `timeout 300 uv run pytest -q tests/test_snapshot.py`
Expected: FAIL. `test_encode_collects_nodes_in_order` fails with `TypeError: encode() got an unexpected keyword argument 'found'`; every snapshot test fails with `AttributeError: 'TreeExecutor' object has no attribute 'snapshot'`. The two Task 1 tests still pass.

- [ ] **Step 3: Let `encode` report the Nodes it meets**

In `grafo/_internal/encoding.py`, replace everything from the line `def encode(value: Any, *, codec: Codec | None = None) -> Any:` down to (not including) the line `def _encode_payload(value: Any, path: str, codec: Codec) -> Any:` with:

```python
def encode(
    value: Any, *, codec: Codec | None = None, found: list[Node] | None = None
) -> Any:
    """
    Return a JSON-safe copy of `value`.

    If `found` is a list, each `Node` met while encoding (also one a lambda
    returns) is appended to it, in the order it is met.

    :raises UnserializableValueError: if a value cannot be encoded; `err.path`
        names its position, starting at `$`.
    """
    return _encode(value, _ROOT, codec, set(), found)


def _encode(
    value: Any,
    path: str,
    codec: Codec | None,
    stack: set[int],
    found: list[Node] | None,
) -> Any:
    if _is_plain_scalar(value):
        return value
    if isinstance(value, Node):
        if found is not None:
            found.append(value)
        return {NODE_KEY: value.uuid}
    if _is_lambda(value):
        try:
            result = value()
        except Exception as exc:
            raise UnserializableValueError(
                f"Cannot encode value at {path}: the lambda raised "
                f"{type(exc).__qualname__}: {exc}",
                path=path,
            ) from exc
        if _is_lambda(result):
            raise UnserializableValueError(
                f"Cannot encode value at {path}: the lambda returned a value of "
                f"type 'function' (another lambda), which is not called again.",
                path=path,
            )
        return _encode(result, path, codec, stack, found)
    if type(value) in (list, tuple, dict):
        if id(value) in stack:
            raise UnserializableValueError(
                f"Cannot encode value at {path}: the container contains itself "
                f"(a cycle).",
                path=path,
            )
        stack.add(id(value))
        try:
            if type(value) is dict:
                return _encode_dict(value, path, codec, stack, found)
            return [
                _encode(item, f"{path}[{index}]", codec, stack, found)
                for index, item in enumerate(value)
            ]
        finally:
            stack.discard(id(value))
    if codec is None:
        raise UnserializableValueError(
            f"Cannot encode value at {path}: type {type(value).__qualname__!r} "
            f"is not JSON; a codec is needed to save it.",
            path=path,
        )
    return {CODEC_KEY: _encode_payload(value, path, codec)}


def _encode_dict(
    value: dict[Any, Any],
    path: str,
    codec: Codec | None,
    stack: set[int],
    found: list[Node] | None,
) -> dict[str, Any]:
    for key in value:
        if type(key) is not str:
            raise UnserializableValueError(
                f"Cannot encode value at {path}: dict keys must be strings, "
                f"got {key!r}.",
                path=path,
            )
    if _is_reserved_marker(value):
        raise UnserializableValueError(
            f"Cannot encode value at {path}: a dict whose only key is "
            f"{next(iter(value))!r} is reserved by grafo.",
            path=path,
        )
    return {
        key: _encode(item, f"{path}[{key!r}]", codec, stack, found)
        for key, item in value.items()
    }
```

(`_encode_payload`, `_copy_plain_json`, `decode` and the rest do not change. A codec payload never holds Nodes, so `found` is not passed there.)

- [ ] **Step 4: Import what `snapshot()` needs in the executor**

In `grafo/executor.py`, replace the import block at the top (from `import asyncio` down to and including `from .state import Event, NodeStatus, RunStatus`) with:

```python
import asyncio
import asyncio.log
import inspect
import time
import traceback
from collections import deque
from collections.abc import AsyncGenerator, Callable
from dataclasses import replace
from datetime import datetime, timezone
from typing import Any, Generic, TypeVar
from uuid import uuid4

from grafo._internal import logger
from grafo._internal.encoding import Codec, encode

from .components import Chunk, Node
from .registry import HookRegistry, TaskRegistry
from .state import (
    EdgeState,
    ErrorState,
    Event,
    HookState,
    NodeState,
    NodeStatus,
    RunState,
    RunStatus,
)
```

- [ ] **Step 5: Add the module-level save helpers**

In `grafo/executor.py`, between the line `N = TypeVar("N")` and the line `class TreeExecutor(Generic[N]):`, insert (two blank lines before and after it):

```python
_NODE_HOOK_SLOTS = ("on_connect", "on_disconnect", "on_before_run", "on_after_run")


def _save_value(
    uuid: str, slot: str, value: Any, codec: Codec | None, found: list[Node]
) -> Any:
    """
    Encodes one value of node `uuid`. Appends each Node met to `found`.
    """
    return encode(value, codec=codec, found=found)


def _save_hook(
    uuid: str,
    slot: str,
    prop: tuple[Callable[..., Any], dict[str, Any] | None] | None,
    codec: Codec | None,
    found: list[Node],
) -> HookState | None:
    """
    Saves one `(callback, fixed_kwargs)` hook tuple of node `uuid`, or None.
    """
    if prop is None:
        return None
    callback, fixed_kwargs = prop
    name = HookRegistry.name_of(callback)
    kwargs = _save_value(uuid, f"{slot}.kwargs", fixed_kwargs or {}, codec, found)
    return HookState(hook=name, kwargs=kwargs)


def _save_node(
    node: Node, codec: Codec | None, found: list[Node]
) -> tuple[NodeState, list[EdgeState]]:
    """
    Saves one node and the edges to its children, slot by slot in the
    order `coroutine`, `kwargs`, `output`, node hooks, forward hooks.
    Appends each Node met while encoding to `found`.
    """
    uuid = node.uuid
    task_name = TaskRegistry.name_of(node.coroutine)
    kwargs = _save_value(uuid, "kwargs", node.kwargs, codec, found)
    if inspect.isasyncgenfunction(node.coroutine):
        output = node._aggregated_output
    else:
        output = node._output
    saved_output = _save_value(uuid, "output", output, codec, found)
    hooks = {
        slot: _save_hook(uuid, slot, getattr(node, slot), codec, found)
        for slot in _NODE_HOOK_SLOTS
    }
    edges = []
    for child in node.children:
        forward = None
        on_before_forward = None
        if child.uuid in node._forward_map:
            forward, prop = node._forward_map[child.uuid]
            slot = f"on_before_forward[{child.uuid!r}]"
            on_before_forward = _save_hook(uuid, slot, prop, codec, found)
        edges.append(
            EdgeState(
                parent=uuid,
                child=child.uuid,
                forward=forward,
                on_before_forward=on_before_forward,
            )
        )
    status = node.status
    if status is NodeStatus.RUNNING:
        status = NodeStatus.READY  # ? REASON: a running node runs again from its start
    state = NodeState(
        task=task_name,
        status=status,
        runs=node.runs,
        level=node.metadata.level,
        timeout=node._timeout,
        kwargs=kwargs,
        output=saved_output,
        runtime=float(node.metadata.runtime),
        **hooks,
    )
    return state, edges
```

- [ ] **Step 6: Record which node raised each error**

6a. In `TreeExecutor.__init__`, replace:

<!-- fmt:off -->
```python
        self._errors = []
```
<!-- fmt:on -->

with:

<!-- fmt:off -->
```python
        self._errors = []
        # ? REASON: (error, uuid of the node whose run raised it), so snapshot()
        # can name the node of each error in `errors`.
        self._error_nodes: list[tuple[Exception, str]] = []
```
<!-- fmt:on -->

6b. In `TreeExecutor.__worker`, in the `except Exception as e:` block, replace:

<!-- fmt:off -->
```python
                self._errors.append(e)
                logger.error(
```
<!-- fmt:on -->

with:

<!-- fmt:off -->
```python
                self._errors.append(e)
                self._error_nodes.append((e, node.uuid))
                logger.error(
```
<!-- fmt:on -->

Do not touch `__stamp`: a clock error it records has no node, so it is not in `_error_nodes` and is saved with `node=None`.

- [ ] **Step 7: Add `snapshot()`**

In `grafo/executor.py`, directly before the line `    def __branch_depth_first_search(` (inside `class TreeExecutor`), insert:

<!-- fmt:off -->
```python
    def __error_node(self, error: Exception) -> str | None:
        """The uuid of the node whose run raised `error`, or None."""
        for recorded, uuid in self._error_nodes:
            if recorded is error:
                return uuid
        return None

    def snapshot(self, codec: Codec | None = None) -> RunState:
        """
        Saves the whole run, now, as a `RunState` of JSON-safe data. Works at
        any time: before `run()`, from inside a hook or a node while nodes
        run, or after the run ended. Changes nothing and appends no event.

        Saves every root, every child of a saved node, and every Node that a
        saved node's kwargs, output or hook kwargs refer to. A node that is
        still running is saved as `ready`. `codec` encodes values that are not
        JSON data.

        Raises:
            UnserializableNodeError: a coroutine or hook is not registered, or
                two different nodes share one uuid.
            UnserializableValueError: a value cannot be encoded; `node` and
                `slot` say where it is.
        """
        saved_at = self._now()
        nodes: dict[str, NodeState] = {}
        saved: dict[str, Node] = {}
        edges: list[EdgeState] = []
        queue: deque[Node] = deque(self._roots)
        while queue:
            node = queue.popleft()
            if node.uuid in saved:
                continue
            found: list[Node] = []
            nodes[node.uuid], node_edges = _save_node(node, codec, found)
            saved[node.uuid] = node
            edges.extend(node_edges)
            queue.extend(node.children)
            queue.extend(found)
        errors = [
            ErrorState(
                node=self.__error_node(e),
                type=type(e).__name__,
                message=str(e),
                traceback="".join(
                    traceback.format_exception(type(e), e, e.__traceback__)
                ),
            )
            for e in self._errors
        ]
        return RunState(
            run_id=self.name,
            status=self._status,
            saved_at=saved_at,
            description=self.description,
            roots=list(dict.fromkeys(root.uuid for root in self._roots)),
            nodes=nodes,
            edges=edges,
            errors=errors,
            events=self.events,
        )
```
<!-- fmt:on -->

- [ ] **Step 8: Run the tests to verify they pass**

Run: `timeout 300 uv run pytest -q tests/test_snapshot.py`
Expected: PASS (18 passed).

- [ ] **Step 9: Run the gates**

Run: `timeout 300 uv run pytest -q tests/ && uv run ruff check . && uv run ruff format --check .`
Expected: all tests pass (`tests/test_encoding.py` unchanged and green), `All checks passed!`, all files already formatted.

- [ ] **Step 10: Commit**

```bash
git add grafo/_internal/encoding.py grafo/executor.py tests/test_snapshot.py
git commit -m "feat: add TreeExecutor.snapshot() saving nodes, edges, errors and events"
```

---

### Task 3: Failures name the node and the slot

**Files:**
- Modify: `grafo/executor.py` (imports; `_save_value`, `_save_hook`; the start of `_save_node`; the loop head in `snapshot`)
- Modify: `tests/test_snapshot.py`

**Interfaces:**
- Consumes (Task 1): `UnserializableNodeError(message, *, node, slot)`, `UnserializableValueError(message, *, path, node=None, slot=None)`.
- Consumes (Task 2): `_save_value`, `_save_hook`, `_save_node`, `snapshot` (signatures unchanged by this task).
- Produces: `grafo.executor._label(fn: Any) -> str`. `snapshot()` now raises:
  - `UnserializableNodeError(slot="coroutine")` chained from `UnregisteredTaskError` for an unregistered coroutine;
  - `UnserializableNodeError(slot=<hook slot>)` chained from `UnregisteredTaskError` for an unregistered node hook or forward hook (`node` = the parent for a forward hook);
  - `UnserializableValueError(node=uuid, slot=<value slot>, path=<original path>)` chained from the error `encode` raised;
  - `UnserializableNodeError(slot="uuid")` when two different `Node` objects share one uuid.

- [ ] **Step 1: Write the failing tests**

1a. In `tests/test_snapshot.py`, replace the `from grafo import (` block (from `from grafo import (` to its closing `)`) with:

```python
from grafo import (
    Chunk,
    EdgeState,
    ErrorState,
    HookRegistry,
    HookState,
    Node,
    NodeStatus,
    RunState,
    RunStatus,
    TaskRegistry,
    TreeExecutor,
    UnregisteredTaskError,
    UnserializableNodeError,
    UnserializableValueError,
)
```

1b. Append at the end of the file (two blank lines after the last test):

```python
# --- Failures name the node and the slot (integration) ------------------------


@pytest.mark.asyncio
async def test_snapshot_unregistered_coroutine():
    async def unknown_task() -> None:
        return None

    a = Node(unknown_task, uuid="a", timeout=5)
    executor = TreeExecutor(roots=[a])

    with pytest.raises(UnserializableNodeError) as info:
        executor.snapshot()

    error = info.value
    assert error.node == "a"
    assert error.slot == "coroutine"
    assert "'a'" in str(error)
    assert "coroutine" in str(error)
    assert unknown_task.__qualname__ in str(error)
    assert "@grafo.task" in str(error)
    assert isinstance(error.__cause__, UnregisteredTaskError)


HOOK_SLOTS = ["on_connect", "on_disconnect", "on_before_run", "on_after_run"]


@pytest.mark.asyncio
@pytest.mark.parametrize("slot", [*HOOK_SLOTS, "on_before_forward"])
async def test_snapshot_unregistered_hook(slot):
    async def unknown_hook(*args: Any, **kwargs: Any) -> None:
        return None

    async def b_task(x: Any) -> Any:
        return x

    TaskRegistry.register("b_task", b_task)
    if slot == "on_before_forward":
        a = Node(registered_task("a_task"), uuid="a", timeout=5)
        b = Node(b_task, uuid="b", timeout=5)
        await a.connect(b, forward="x", on_before_forward=unknown_hook)
        expected_slot = "on_before_forward['b']"
    else:
        a = Node(
            registered_task("a_task"),
            uuid="a",
            timeout=5,
            **{slot: (unknown_hook, None)},
        )
        expected_slot = slot
    executor = TreeExecutor(roots=[a])

    with pytest.raises(UnserializableNodeError) as info:
        executor.snapshot()

    error = info.value
    assert error.node == "a"
    assert error.slot == expected_slot
    assert expected_slot in str(error)
    assert unknown_hook.__qualname__ in str(error)
    assert "@grafo.hook" in str(error)
    assert isinstance(error.__cause__, UnregisteredTaskError)


def test_snapshot_hook_wrapper_is_unregistered():
    registered = registered_hook("notify")

    async def wrapper(**kwargs: Any) -> None:
        await registered(**kwargs)

    a = Node(
        registered_task("a_task"), uuid="a", timeout=5, on_after_run=(wrapper, None)
    )
    executor = TreeExecutor(roots=[a])

    with pytest.raises(UnserializableNodeError) as info:
        executor.snapshot()

    assert info.value.node == "a"
    assert info.value.slot == "on_after_run"


async def _object_kwarg() -> TreeExecutor:
    a = Node(registered_task("a_task"), uuid="a", kwargs={"o": object()}, timeout=5)
    return TreeExecutor(roots=[a])


async def _object_hook_kwarg() -> TreeExecutor:
    a = Node(
        registered_task("a_task"),
        uuid="a",
        timeout=5,
        on_after_run=(registered_hook("after"), {"o": object()}),
    )
    return TreeExecutor(roots=[a])


async def _object_output() -> TreeExecutor:
    async def make_object() -> object:
        return object()

    TaskRegistry.register("make_object", make_object)
    a = Node(make_object, uuid="a", timeout=5)
    executor = TreeExecutor(roots=[a])
    await drive(executor)
    return executor


async def _raising_lambda() -> TreeExecutor:
    a = Node(
        registered_task("a_task"), uuid="a", kwargs={"f": lambda: 1 / 0}, timeout=5
    )
    return TreeExecutor(roots=[a])


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("build", "slot", "path"),
    [
        (_object_kwarg, "kwargs", "$['o']"),
        (_object_hook_kwarg, "on_after_run.kwargs", "$['o']"),
        (_object_output, "output", "$"),
        (_raising_lambda, "kwargs", "$['f']"),
    ],
    ids=["kwargs", "hook-kwargs", "output", "raising-lambda"],
)
async def test_snapshot_unencodable_value_names_node_and_slot(build, slot, path):
    executor = await build()

    with pytest.raises(UnserializableValueError) as info:
        executor.snapshot()

    error = info.value
    assert error.node == "a"
    assert error.slot == slot
    assert error.path == path
    assert str(error).startswith(f"Cannot save node 'a', {slot}: ")
    assert isinstance(error.__cause__, UnserializableValueError)
    assert error.__cause__.path == path
    assert str(error) == f"Cannot save node 'a', {slot}: {error.__cause__}"


@pytest.mark.asyncio
async def test_snapshot_duplicate_uuid():
    r = Node(registered_task("r_task"), uuid="r", timeout=5)
    first = Node(registered_task("x1_task"), uuid="x", timeout=5)
    second = Node(registered_task("x2_task"), uuid="x", timeout=5)
    await r.connect(first)
    await r.connect(second)

    with pytest.raises(UnserializableNodeError) as info:
        TreeExecutor(roots=[r]).snapshot()

    assert info.value.node == "x"
    assert info.value.slot == "uuid"
    assert "two different nodes" in str(info.value)


@pytest.mark.asyncio
async def test_snapshot_diamond_saves_shared_node_once():
    r, p, q, d = (
        Node(registered_task(f"{uuid}_task"), uuid=uuid, timeout=5)
        for uuid in ("r", "p", "q", "d")
    )
    await r.connect(p)
    await r.connect(q)
    await p.connect(d)
    await q.connect(d)

    state = TreeExecutor(roots=[r]).snapshot()

    assert list(state.nodes) == ["r", "p", "q", "d"]
    assert state.edges == [
        EdgeState(parent="r", child="p"),
        EdgeState(parent="r", child="q"),
        EdgeState(parent="p", child="d"),
        EdgeState(parent="q", child="d"),
    ]


@pytest.mark.asyncio
async def test_snapshot_yielded_chunks_need_a_codec():
    async def chunks():
        yield Chunk("y", 1)

    TaskRegistry.register("chunks", chunks)
    y = Node(chunks, uuid="y", timeout=5)
    executor = TreeExecutor(roots=[y])
    await drive(executor)

    with pytest.raises(UnserializableValueError) as info:
        executor.snapshot()

    assert info.value.node == "y"
    assert info.value.slot == "output"
    assert info.value.path == "$[0]"
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `timeout 300 uv run pytest -q tests/test_snapshot.py`
Expected: FAIL, 13 failed and 19 passed. The unregistered-coroutine, unregistered-hook (5 cases) and wrapper tests fail because a bare `UnregisteredTaskError` escapes. The four unencodable-value cases and the Chunk test fail on `assert error.node == ...` (the bare error has `node is None`). `test_snapshot_duplicate_uuid` fails with `DID NOT RAISE`. `test_snapshot_diamond_saves_shared_node_once` already passes: it pins the existing walk, and Step 6 must keep it green.

- [ ] **Step 3: Import the error classes in the executor**

In `grafo/executor.py`, replace the line:

```python
from .components import Chunk, Node
```

with:

```python
from .components import Chunk, Node
from .errors import (
    UnregisteredTaskError,
    UnserializableNodeError,
    UnserializableValueError,
)
```

- [ ] **Step 4: Wrap hook and value failures**

In `grafo/executor.py`, replace the two functions `_save_value` and `_save_hook` (from the line `def _save_value(` down to the blank lines before `def _save_node(`) with:

```python
def _label(fn: Any) -> str:
    """A function's `__qualname__`, or its repr when it has none."""
    return getattr(fn, "__qualname__", None) or repr(fn)


def _save_value(
    uuid: str, slot: str, value: Any, codec: Codec | None, found: list[Node]
) -> Any:
    """
    Encodes one value of node `uuid`. Appends each Node met to `found`.
    Raises UnserializableValueError naming the node and the slot.
    """
    try:
        return encode(value, codec=codec, found=found)
    except UnserializableValueError as exc:
        raise UnserializableValueError(
            f"Cannot save node {uuid!r}, {slot}: {exc}",
            path=exc.path,
            node=uuid,
            slot=slot,
        ) from exc


def _save_hook(
    uuid: str,
    slot: str,
    prop: tuple[Callable[..., Any], dict[str, Any] | None] | None,
    codec: Codec | None,
    found: list[Node],
) -> HookState | None:
    """
    Saves one `(callback, fixed_kwargs)` hook tuple of node `uuid`, or None.
    Raises UnserializableNodeError when the callback is not registered.
    """
    if prop is None:
        return None
    callback, fixed_kwargs = prop
    try:
        name = HookRegistry.name_of(callback)
    except UnregisteredTaskError as exc:
        raise UnserializableNodeError(
            f"Cannot save node {uuid!r}, {slot}: {_label(callback)} is not "
            f"registered in the hook registry; register it with @grafo.hook.",
            node=uuid,
            slot=slot,
        ) from exc
    kwargs = _save_value(uuid, f"{slot}.kwargs", fixed_kwargs or {}, codec, found)
    return HookState(hook=name, kwargs=kwargs)
```

- [ ] **Step 5: Wrap an unregistered coroutine**

In `_save_node`, replace:

<!-- fmt:off -->
```python
    uuid = node.uuid
    task_name = TaskRegistry.name_of(node.coroutine)
```
<!-- fmt:on -->

with:

<!-- fmt:off -->
```python
    uuid = node.uuid
    try:
        task_name = TaskRegistry.name_of(node.coroutine)
    except UnregisteredTaskError as exc:
        raise UnserializableNodeError(
            f"Cannot save node {uuid!r}, coroutine: {_label(node.coroutine)} is "
            f"not registered in the task registry; register it with @grafo.task.",
            node=uuid,
            slot="coroutine",
        ) from exc
```
<!-- fmt:on -->

- [ ] **Step 6: Reject two different Nodes with one uuid**

In `TreeExecutor.snapshot`, replace:

<!-- fmt:off -->
```python
            node = queue.popleft()
            if node.uuid in saved:
                continue
```
<!-- fmt:on -->

with:

<!-- fmt:off -->
```python
            node = queue.popleft()
            known = saved.get(node.uuid)
            if known is not None:
                if known is not node:
                    raise UnserializableNodeError(
                        f"Cannot save node {node.uuid!r}, uuid: two different "
                        f"nodes share the uuid {node.uuid!r}.",
                        node=node.uuid,
                        slot="uuid",
                    )
                continue
```
<!-- fmt:on -->

- [ ] **Step 7: Run the tests to verify they pass**

Run: `timeout 300 uv run pytest -q tests/test_snapshot.py`
Expected: PASS (32 passed).

- [ ] **Step 8: Run the gates**

Run: `timeout 300 uv run pytest -q tests/ && uv run ruff check . && uv run ruff format --check .`
Expected: all tests pass, `All checks passed!`, all files already formatted.

- [ ] **Step 9: Commit**

```bash
git add grafo/executor.py tests/test_snapshot.py
git commit -m "feat: name the node and slot when snapshot() cannot save a node"
```

---

## Self-review against the spec

| Spec item | Where |
|---|---|
| R1 `UnserializableNodeError`, export, sorted `__all__`, keyword-only `node`/`slot` | Task 1 (T1) |
| R1 optional `node`/`slot` on `UnserializableValueError` | Task 1 (T2) |
| R1 `snapshot` sync, `codec` passed to every `encode` | Task 2 `_save_value` / `_save_hook`; T15 |
| R2 no mutation, one clock read, no event | Task 2 (T3 clock calls, T7 events, T8) |
| R2 clock error propagates unchanged, nothing recorded | Task 2: `snapshot()` calls `self._now()` (not `__stamp`), which raises without recording |
| R2 lambdas called once per call | Task 2 `found` collector; T10, `test_encode_collects_nodes_in_order` |
| R3 walk order, refs saved, cycles end, roots dedupe | Task 2 (T3, T10, T11, RF 1, RF 4) |
| R3 duplicate uuid | Task 3 (T16) |
| R4 node fields, running → ready, aggregated output | Task 2 (T3, T4, T7, RF 2) |
| R4b edges with forward and forward hooks, current graph | Task 2 (T3, T9, T11) and Task 3 diamond test |
| R5 slot order, first failure raised | Task 3 `_save_node` slot order (coroutine, kwargs, output, hooks, forward hooks) |
| R6 errors table | Task 3 (T12, T13, T14, T16) |
| R7 run-level fields | Task 2 (T3, T17, RF 4) |
| R8 `ErrorState` with node, `None` for clock error | Task 2 (T5, T6) |
| Tests T1-T17 | T1-T2: Task 1. T3-T11, T15, T17: Task 2. T12-T14, T16: Task 3 |

Behavior pinned only by reading the code (no dedicated test), checked here:
- A clock that fails inside `snapshot()`: `_now()` raises `TypeError` / `ValueError` / the clock's own error before anything else runs, and `snapshot()` has no `try` around it, so nothing is recorded.
- The forward-map entries for a uuid that is not a current child are ignored: the edge loop goes over `node.children` only.
<!-- task-pipeline: validated -->
