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
