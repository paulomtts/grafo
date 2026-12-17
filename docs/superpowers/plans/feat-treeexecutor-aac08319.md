# `TreeExecutor.restore()` Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add the sync classmethod `TreeExecutor.restore(state, *, codec=None, clock=None) -> TreeExecutor`, which rebuilds a saved run (nodes, edges, forward targets, hooks, errors, event log, status) from a `RunState`, plus the public error stand-in `RestoredError`, which `snapshot()` saves with its original type name and traceback.

**Architecture:** `restore()` works in fixed passes, using module-level helpers in `grafo/executor.py` next to the `snapshot()` helpers: a structure check (`_check_structure`), pass 1 that creates every `Node` (`_create_node`), pass 2 that decodes kwargs, output and hooks (`_fill_node`, `_restore_hook`, `_restore_value`), then the edges, wired directly and never through `connect()` (`_wire_edge`). Then it builds the executor with `cls(...)` and sets its status, errors (`RestoredError`), event log copy and terminal flag. Because every node exists before any value is decoded, `{"$node": uuid}` references resolve whatever the order of nodes in the state. Failures are wrapped into `UnregisteredTaskError` / `UnserializableValueError` that name the node and the slot, the same way `snapshot()` names them.

**Tech Stack:** Python >= 3.10 (stdlib only: `copy`, `dataclasses.replace`, `inspect`), pytest + pytest-asyncio (strict mode: every async test needs `@pytest.mark.asyncio`), ruff 0.17, uv.

**Spec:** `docs/superpowers/specs/feat-treeexecutor-aac08319.md` (copied in full below, before the tasks).

## Global Constraints

- No new runtime dependency: `pyproject.toml` keeps `dependencies = []` (C9).
- The API only grows; code that uses none of the new features behaves as on 0.3.7 (C9). The whole existing suite passes **without edits**, including `tests/test_snapshot.py` (T17).
- Python >= 3.10 (C9).
- Every new public name is exported from `grafo/__init__.py`; `grafo.__all__ == sorted(grafo.__all__)` (C9, R2).
- `RestoredError` lives in `grafo/errors.py`; constructor `RestoredError(message: str, *, error_type: str, traceback: str = "")` (R2).
- Signature (exact): `restore(state, *, codec=None, clock=None)`, a `classmethod`, not `async`. `codec` and `clock` are keyword-only. No `on_checkpoint` argument in this card (C10).
- `codec` is used only for decoding and is **not** stored on the executor (spec "Codec storage").
- `grafo/executor.py` imports `decode` by full path `grafo._internal.encoding` (as `encode` already is) and `Metadata` from `grafo._internal`.
- `restore()` never calls the clock, never runs a hook, a task, `Node.connect` / `disconnect` / `redirect`, never changes `state` or the registries, and shares no mutable object with `state` (R3).
- Message formats (exact):
  - root: `f"Cannot restore run {state.run_id!r}: root {uuid!r} is not in nodes."`
  - edge: `f"Cannot restore run {state.run_id!r}: edge {i} {end} {uuid!r} is not in nodes."` with `end` `"from"` or `"to"`
  - names and values: `f"Cannot restore node {uuid!r}, {slot}: {original message}"`
  - yielding output: `f"Cannot restore node {uuid!r}, output: a yielding node's output must be a list, got {type name!r}."`
  - forward-hook slot: `f"on_before_forward[{child_uuid!r}]"`; hook-kwargs slot: `f"{hook_slot}.kwargs"`.
- Do not change `RunState` / `NodeState` / `Event` fields, `from_dict`, `encode` / `decode`, the registries, or how the executor runs nodes (Out of scope).
- Gates (run under `timeout`): `timeout 300 uv run pytest -q tests/`, `uv run ruff check .`, `uv run ruff format --check .`. No type checker.
- `ruff format --check .` also checks ```` ```python ```` blocks in Markdown files. An indented code fragment, or a block ruff would rewrap, must sit between `<!-- fmt:off -->` and `<!-- fmt:on -->` (the spec's R11 snippet already has its `<!-- fmt:off -->` marker).

## Review Focus

1. **A hand-edited state whose `nodes` order puts a referrer before the node it refers to** (`b` listed first with `kwargs={"parent": {"$node": "a"}}`, `a` listed after). Expected: `b.kwargs["parent"] is a`, no `UnserializableValueError`, because pass 1 creates every node before any value is decoded. Pinned by `test_restore_self_reference_cycle_and_duplicate_edge` (Task 2).
2. **A node saved with `timeout=None`.** Expected: restored with `_timeout is None`, not the `Node` default `60.0` (and `7.5` stays `7.5`). Pinned by `test_restore_keeps_timeout` (Task 2).
3. **A hook saved with `kwargs == {}`** (from fixed kwargs `None`, the common form). Expected: restored as `(callback, {})`, which `snapshot()` saves again as `HookState(hook=name, kwargs={})`. Pinned by `test_restore_hook_with_empty_kwargs` (Task 2).
4. **A yielding node whose chunks were saved through a codec.** Expected: each `{"$codec": ...}` item is decoded through the same codec into `_aggregated_output`, `_output` is the last decoded item, and the next snapshot writes the same list. Pinned by `test_restore_yielding_output_through_codec` (Task 2).
5. **A restored executor whose log already ends the run** (`completed`, `failed` or `cancelled` event). Expected: `_terminal_logged is True`, so a later run end does not append a second terminal event; a log without such an event gives `False`. Pinned by `test_restore_terminal_flag` (Task 2), and by T3 / T8 / T9.

## Notes for the implementer

- **Task split differs from the spec's handoff.** The handoff has two tasks (1: `RestoredError`; 2: all of `restore()`). This plan splits the second into Task 2 (`restore()` rebuilds the run: T2-T4, T6-T10, T14-T16, a diamond round trip and the Review Focus tests) and Task 3 (failures name the node and the slot: T5, T11, T12, T13). In Task 2 the helpers `_lookup` and `_restore_value` already take `uuid` and `slot` but do not wrap errors yet; Task 3 changes only their bodies, adds `_check_structure`, and adds the yielding-output check. A reviewer can accept the rebuild and reject the error messages separately. All three tasks edit `grafo/executor.py`, so run them in order.
- **T14 edge order.** The spec asks that `snapshot()` after the restore "gives the same edges". `snapshot()` writes edges grouped by parent in breadth-first order, so the hand-built state lists them in that order (`a→b`, `a→b`, `b→a`): it still has the cycle (`a→b`, `b→a`) and the duplicate edge.
- **On a forward hook without a forward target** (`forward is None`), `restore()` ignores the hook and does not look its name up (R7).
- **Python 3.10 and yielding nodes.** On Python 3.10, a node that yields plain values fails inside `Node._run_yielding` (`Chunk[N](...)` on a slotted generic dataclass). This bug was there before this branch (`tests/test_yielding.py::test_yielding_mixing_results_and_chunks` fails on 3.10 on `HEAD` too). T2 / T3 run such a node, so they fail on 3.10 for the same reason. The gates run on uv's default interpreter (3.13 here), where everything passes. Do not fix `Chunk` in this card.
- **Registries are global.** The test file clears both registries in an `autouse` fixture. Register inside each test, never at import time.
- **No running event loop needed.** `TreeExecutor.__init__` and `Node.__init__` create `asyncio.Queue` / `asyncio.Event` objects; on Python >= 3.10 that works without a running loop, so the plain-`def` unit tests call `restore()` directly.
- **Private attributes in tests.** The tests read `_event`, `_parent_events`, `_forward_map`, `_output`, `_aggregated_output`, `_timeout`, `_terminal_logged` and `_events`, as the spec's T3 / T7 / T9 / T14 do. This is deliberate: these are the parts `resume()` (card 75f62d6f) depends on.

---

## The spec

# Spec: `TreeExecutor.restore()`

- **Card:** aac08319 — "feat: TreeExecutor.restore()"
- **Parent card:** 1eefd143 — "Snapshot, restore and resume"
- **Milestone:** e0ae835d — "Durable runs: pause, resume and serializable runs"
- **Blocked by (done on this branch):** d05b2713 — `TreeExecutor.snapshot()` (commits 6979966, 7f4d737, 3a7a076, bc6ac8a)
- **Builds on (done):** 6435e02b (`RunState` and friends), a3d85321 (task and hook registries), 0ca09f7d (value encoding, `decode`), 7134fe25 (event log), 71dec6f8 (`RunStatus`), 79233229 (`NodeStatus`, `node.runs`), 25837feb (injectable clock)
- **Date:** 2026-12-16
- **Kind:** new feature, additive. One new sync classmethod on `TreeExecutor`, one new public error class, a small change to how `snapshot()` saves that class.

## Sources and inherited constraints

There is no parent spec file in the repository. The parent design lives in the
milestone and parent card descriptions and in the owner's design page "Grafo
durable runs" (Draft 12, 2026-12-16,
`https://claude.ai/artifact/JSsHDZZ8FP4Jr6CfanEY86`). Design page line numbers
below refer to the saved HTML copy of Draft 12 that has **542 lines**; the
sibling specs cite a 545-line copy of the same draft, whose line numbers are
1-3 higher for the same item (for example D7 is line 212 here, 213 there).
Sibling spec line numbers refer to the files in `docs/superpowers/specs/` on
this branch.

| # | Constraint | Source |
|---|---|---|
| C1 | `restore` is a classmethod. It rebuilds the Nodes, edges, forward maps and hooks, and sets the parent Events of nodes that are done. | Design page card A note (line 373); card text |
| C2 | A name that is no longer registered makes `restore()` raise `UnregisteredTaskError`. A resumed run follows the graph it saved, including edges hooks added or removed. | **D9** (line 214); `feat-task-and-hook-a3d85321.md` C3 (line 21) |
| C3 | `{"$node": uuid}` references and `{"$codec": ...}` values are decoded by `restore()` with `grafo._internal.encoding.decode`; `RunState.from_dict` does not decode them. | `feat-runstate-and-6435e02b.md` R5 (lines 225-226); `feat-value-encoding-0ca09f7d.md` line 41 |
| C4 | `restore()` loads the event log; `resume()` keeps adding to it, so stats carry on across processes. | **D15** (line 243) |
| C5 | A node that was running when saved was saved as `ready` and runs again from its start after a restore. | **D7** (line 212); line 173; `feat-ex-snapshot-d05b2713.md` R4 (line 140) |
| C6 | The queue is not saved; readiness is worked out from the graph and the log by `resume()` (card 75f62d6f). | **D20** (line 235); `feat-ex-snapshot-d05b2713.md` C9 (line 32), Out of scope (line 312) |
| C7 | Errors are saved as `{node, type, message, traceback}`, not as exception objects. | `feat-ex-snapshot-d05b2713.md` C7 (line 30), R8 (lines 211-229) |
| C8 | Tests prove "a round trip through `json.dumps`" and "a resume on a fresh executor with cleared registries refilled (this simulates a new process)". | Design page Files table, Tests row (line 449); card text |
| C9 | No new runtime dependency (`dependencies = []`); the API only grows; code that uses none of the new features behaves as on 0.3.7; Python >= 3.10; every new public name is exported from `grafo/__init__.py`. | Milestone and parent card "Rules for every card"; `feat-runstate-and-6435e02b.md` C11-C14 (lines 33-36) |
| C10 | Signature for this card: `restore(state, *, codec=None, clock=None)`. `on_checkpoint` is added by a later card. | Card text; design page card A note (line 373) shows the final `restore(state, *, on_checkpoint=None, codec=None)` |
| C11 | The snapshot format `restore()` reads: node fields, edge rules, slot names. | `feat-ex-snapshot-d05b2713.md` R3-R5 (lines 104-185) |

**Open points the card leaves, and how this spec settles them.**

- **Errors.** The original exception objects are gone after a save. The card
  says "restore errors" and its round-trip test compares the whole dict, which
  includes each error's `type` and `traceback`. This spec adds a public
  stand-in class `RestoredError` (R2) and makes `snapshot()` save it with the
  original type name and traceback (R9). **Flagged for the card author.**
- **Codec storage.** The design page (line 370) puts a `codec` argument on
  `TreeExecutor.__init__`. This card takes `codec` only to decode during
  `restore()` and does not store it on the executor (the snapshot spec put
  that argument with `restore()` / `on_checkpoint`, `feat-ex-snapshot-d05b2713.md`
  line 314; this spec hands it to the `on_checkpoint` card f2807659, which is
  the first user of a stored codec). **Flagged for the card author.**
- **A saved `running` node.** `snapshot()` never saves `running`, but a
  hand-written or older state might. This spec restores it as `ready` (R5),
  the same rule as C5.

## Goal

A caller who has a `RunState` — from `ex.snapshot()`, or from
`RunState.from_dict(json.loads(blob))` in a new process after re-registering
the same task and hook names — calls `TreeExecutor.restore(state)` and gets a
new `TreeExecutor` that holds the same run: the same nodes with their inputs,
outputs, statuses, run counts, levels, runtimes and hooks; the same edges and
forward targets; the same errors, event log and run status. Calling
`snapshot()` on it gives a state equal to the one it was restored from
(except `saved_at`, which is a new clock read). Restoring does not run any
node, any hook, or the clock.

## Required behavior

### R1: public names

```python
from grafo import RestoredError                    # new
TreeExecutor.restore(
    state: RunState,
    *,
    codec: Codec | None = None,
    clock: Callable[[], datetime] | None = None,
) -> TreeExecutor                                   # new classmethod, sync
```

- `restore` is a `classmethod` and is not `async`, so a caller needs no running
  event loop. `codec` and `clock` are keyword-only; passing them positionally
  raises `TypeError`.
- `codec` is passed to every `decode` call (R6). It is not stored on the
  executor.
- `clock` becomes the new executor's clock, exactly as the `clock` argument of
  `TreeExecutor(...)`. `restore()` never calls it.
- `cls(...)` is used to build the executor, so a subclass's `restore` returns
  an instance of that subclass.

### R2: `RestoredError`

- `RestoredError(Exception)` in `grafo/errors.py`, with a docstring like the
  other errors there, saying it stands for an error loaded from a saved run.
- Constructor `RestoredError(message: str, *, error_type: str, traceback: str = "")`.
  Attributes `error_type` and `traceback` hold the given values;
  `str(e) == message`. `error_type` and `traceback` are keyword-only.
- Exported from `grafo`, the same object as `grafo.errors.RestoredError`, in
  `grafo.__all__`, which stays sorted.

### R3: what `restore()` must not do

- It does not call `on_connect`, `on_disconnect` or any other hook, nor any
  coroutine, nor `Node.connect` / `disconnect` / `redirect`.
- It does not call the clock and appends no event.
- It does not change `state` or anything inside it: `state.to_dict()` is equal
  before and after. The restored executor shares no mutable object with
  `state`: later changes to `state` (for example to an event's `data` dict or a
  node's `kwargs` dict) do not change the executor, and the reverse.
- It does not change either registry (it only reads them).
- When it raises, no executor is returned; nothing outside the new objects has
  changed.

### R4: order of work and the error that wins

`restore()` works in this order; the first failure is raised:

1. **Structure check.** Every uuid in `state.roots`, and every `parent` and
   `child` of every edge in `state.edges`, must be a key of `state.nodes`
   (R8). Roots are checked in order, then edges in order, `parent` before
   `child`.
2. **Pass 1 — create the nodes**, in `state.nodes` order: look up the task name
   (slot `coroutine`) and create the `Node` (R5).
3. **Pass 2 — fill the nodes**, in `state.nodes` order, slot by slot in the
   snapshot slot order (`feat-ex-snapshot-d05b2713.md` R5, lines 170-185):
   `kwargs`, `output`, then for each set hook of `on_connect`, `on_disconnect`,
   `on_before_run`, `on_after_run`: its name (slot `<hook>`), then its kwargs
   (slot `<hook>.kwargs`).
4. **Edges**, in `state.edges` order: for an edge with an `on_before_forward`
   hook, its name (slot `on_before_forward[<child uuid repr>]`, for example
   `on_before_forward['b']`), then its kwargs (that slot plus `.kwargs`); the
   error's node is the edge's parent. Then wire the edge (R7).
5. **Executor** (R10).

Because every node exists after pass 1, a `{"$node": u}` marker resolves for
any `u` in `state.nodes`, whatever the order of nodes in the state, including
a node that refers to itself or to a node after it.

### R5: pass 1 — one node per `NodeState`

For each `(uuid, ns)` in `state.nodes.items()`:

- `coroutine = TaskRegistry.get(ns.task)` (R8 on failure).
- `node = Node(coroutine=coroutine, uuid=uuid, timeout=ns.timeout)`.
  `timeout=None` stays `None` (and `Node` logs its usual no-timeout warning).
  The node gets no kwargs and no hooks yet.
- `node.status = ns.status`, except `NodeStatus.RUNNING` becomes
  `NodeStatus.READY` (C5). `PENDING`, `READY`, `DONE`, `FAILED` are kept.
- `node.runs = ns.runs`.
- `node.metadata = Metadata(runtime=ns.runtime, level=ns.level)`. The level is
  the saved level; it is never recomputed from the edges.
- If the restored status is `NodeStatus.DONE`, `node._event` is set. For every
  other status it stays unset (a node that failed never set it during a run,
  `grafo/components.py:385,447`).

### R6: pass 2 — values and hooks

Every decode is `decode(data, nodes=<all restored nodes by uuid>, codec=codec)`
(`grafo/_internal/encoding.py:197`).

| Node part | Restored value |
|---|---|
| `node.kwargs` | `decode(ns.kwargs)` |
| output, coroutine **not** an async generator function | `node._output = decode(ns.output)`; `node._aggregated_output` stays `[]` |
| output, coroutine **is** an async generator function (`inspect.isasyncgenfunction`) | the decoded value must be a `list` (R8 otherwise); `node._aggregated_output = that list`; `node._output = its last item`, or `None` when it is empty (what a yielding run leaves, `grafo/components.py:433`) |
| `on_connect`, `on_disconnect`, `on_before_run`, `on_after_run` | `None` when the saved hook is `None`; otherwise the tuple `(HookRegistry.get(h.hook), decode(h.kwargs))` |

A `Node` inside the decoded values is the restored `Node` object for that
uuid (identity, not a copy). Lambdas were called at save time, so restored
values hold plain values, never lambdas.

### R7: edges — wired directly, never through `connect()`

For each `EdgeState e` in `state.edges` order, with `p = nodes[e.parent]`,
`c = nodes[e.child]`:

- `p.children.append(c)`;
- `c._parent_events.append(p._event)` (through `c._add_event`);
- if `e.forward is not None`: `p._forward_map[c.uuid] = (e.forward, hook)`,
  where `hook` is `None` when `e.on_before_forward is None`, else
  `(HookRegistry.get(h.hook), decode(h.kwargs))`;
- if `e.forward is None`, `e.on_before_forward` is ignored (snapshot never
  writes a hook without a forward target; this keeps `snapshot()` after
  `restore()` equal on every state `snapshot()` can produce).

So the children order is the saved edge order; an edge listed twice gives the
child twice in `children` and the parent's event twice in `_parent_events`,
exactly as two `connect` calls would. No level is changed, no `on_connect`
runs, no forward-parameter check runs (`ForwardingOverrideError` /
`ForwardingParameterError` are never raised by `restore()`).

### R8: errors

| Condition | Raised | Message |
|---|---|---|
| A root uuid not in `state.nodes` | `ValueError` | `f"Cannot restore run {state.run_id!r}: root {uuid!r} is not in nodes."` |
| An edge end not in `state.nodes` | `ValueError` | `f"Cannot restore run {state.run_id!r}: edge {i} {end} {uuid!r} is not in nodes."` where `i` is the 0-based edge index and `end` is `"from"` or `"to"` |
| Task name not in `TaskRegistry` | a new `UnregisteredTaskError`, chained `from` the registry's | `f"Cannot restore node {uuid!r}, coroutine: {original message}"` (the original names the task, e.g. `'fetch' is not registered in the task registry`) |
| Hook name not in `HookRegistry` (node hook or forward hook) | a new `UnregisteredTaskError`, chained `from` the registry's | `f"Cannot restore node {uuid!r}, {slot}: {original message}"`; for a forward hook `uuid` is the parent's |
| A value cannot be decoded (`$codec` with `codec=None`, codec `decode` raises, `$node` uuid not in `state.nodes`, malformed marker, non-JSON data) | a new `UnserializableValueError`, chained `from` the one `decode` raised | `f"Cannot restore node {uuid!r}, {slot}: {original message}"`; attributes `node=uuid`, `slot=slot`, `path=` the original `path` |
| A yielding node's decoded output is not a `list` | `UnserializableValueError` | `f"Cannot restore node {uuid!r}, output: a yielding node's output must be a list, got {type name!r}."`; `node=uuid`, `slot="output"`, `path="$"` |

`UnregisteredTaskError` keeps its current constructor (message only); this card
adds no attributes to it.

### R9: errors and the event log in the restored executor

- `ex.errors` holds one `RestoredError` per `ErrorState` in `state.errors`, in
  the same order, with `str(e) == es.message`, `e.error_type == es.type`,
  `e.traceback == es.traceback`.
- For each `ErrorState` with `node is not None`, the executor records that
  node uuid for that error (the same record the worker keeps,
  `grafo/executor.py:187,487`), so `snapshot()` reports `node` again. The uuid
  does not have to be a key of `state.nodes` (a failed node may have been
  disconnected later); it is kept as a string.
- `snapshot()` changes for one case only: for an error that is a
  `RestoredError`, `ErrorState.type` is `e.error_type` and
  `ErrorState.traceback` is `e.traceback` (not `"RestoredError"` and a fresh
  traceback). All other errors are saved exactly as today
  (`feat-ex-snapshot-d05b2713.md` R8).
- `ex.events` equals `state.events` (same `seq`, `at`, `type`, `node`, `data`),
  held as copies (R3).

### R10: the executor

The result is `cls(uuid=state.run_id, description=state.description, roots=[nodes[u] for u in state.roots], clock=clock)`, then:

| Attribute | Value |
|---|---|
| `ex.name` | `state.run_id` |
| `ex.description` | `state.description` |
| `ex.roots` | the restored nodes of `state.roots`, in order (identity with the nodes reached through edges and `$node` references) |
| `ex.status` | `state.status`, unchanged (also `RUNNING`, `PAUSING`, `PAUSED`; what to do with them is `resume()`'s job) |
| `ex.errors`, `ex.events` | R9 |
| internal terminal flag (`_terminal_logged`) | `True` iff `state.events` holds an event of type `completed`, `failed` or `cancelled`, so a later run end does not append a second terminal event |
| work queue, enqueued set, workers, stop flag, results list (`_output` of the executor) | empty / unset, as a new executor |

A node in `state.nodes` that is neither a root nor an edge end (kept because a
`$node` reference points at it, `feat-ex-snapshot-d05b2713.md` R3) is still
created and reachable through that reference.

### R11: round trip

For any executor `ex` on which `snapshot(codec=c)` succeeds, with the same
functions registered under the same names (or other functions registered
under those names) and a codec whose `decode` reverses its `encode`:

<!-- fmt:off -->
```python
s1 = ex.snapshot(codec=c)
s2 = TreeExecutor.restore(RunState.from_dict(json.loads(json.dumps(s1.to_dict()))), codec=c).snapshot(codec=c)
```

gives `s2.to_dict() == s1.to_dict()` except `saved_at` (equal too when both
executors use a clock that returns the same instant). This holds for finished,
failed, mid-run (from a hook) and never-run executors, cycles, diamonds, nodes
that refer to themselves, yielding nodes and nodes kept only by a `$node`
reference. A tuple saved as a list stays a list (the encoded form is the same).

## Error paths (summary)

| Condition | Result |
|---|---|
| Unregistered task name | `UnregisteredTaskError` naming node, `coroutine` and the task name |
| Unregistered hook name (node or forward) | `UnregisteredTaskError` naming node and hook slot |
| `$codec` value and `codec=None`, or codec fails | `UnserializableValueError` with `node`, `slot`, `path` |
| `$node` to a uuid not in the state | `UnserializableValueError` with `node`, `slot`, `path` |
| Root or edge end not in nodes | `ValueError` |
| Yielding node's output not a list | `UnserializableValueError`, `slot="output"` |

## Tests

One new file, `tests/test_restore.py`, with a module docstring. Same style as
`tests/test_snapshot.py`: `from grafo import ...`, `import grafo`,
`import grafo.errors`; copy (do not import from another test module) `START`,
`TickClock`, `DecimalCodec`, `registered_task`, `registered_hook` and `drive`
from `tests/test_snapshot.py:35-108`, and the autouse `clean_registries`
fixture. Add a `FixedClock` (always returns `START`, counts calls). Every run is
wrapped in `asyncio.wait_for(..., timeout=3.0)` (`drive`). Helper
`roundtrip(state) -> RunState` = `RunState.from_dict(json.loads(json.dumps(state.to_dict(), allow_nan=False)))`.

**Tiers.**

- **unit** (plain `def`, no event loop, no executor run): the error class and
  export, and every test that can build its `RunState` by hand. `restore()` is
  sync and builds no task, so it must work with no running loop — these tests
  prove that too.
- **integration (in-process)**: tests whose input state must come from a real
  run (`@pytest.mark.asyncio`): the worker's statuses, events, errors and
  forwarded values only exist after `run()`. No I/O or process boundary exists
  in grafo; "a new process" is simulated by clearing and refilling the
  registries with new function objects (C8), so no higher tier applies.

| # | Tier | Test | Proves |
|---|---|---|---|
| T1 | unit | `test_restored_error_exported` | R2: `grafo.RestoredError is grafo.errors.RestoredError`; in `grafo.__all__`; `__all__` sorted; `RestoredError("boom", error_type="ValueError", traceback="tb")` has `str(e) == "boom"`, `.error_type`, `.traceback`; positional `error_type` raises `TypeError`; `traceback` defaults to `""`. |
| T2 | integration | `test_round_trip_finished_run` | Card round trip, R11: registered tasks; `a → b` with `forward="x"` and a forward hook with kwargs `{"k": 1}`; `a → c` plain; a yielding root `y` (yields `1, 2`); `a` has `on_after_run` with kwargs holding Node `c` and `kwargs={"amount": Decimal("1.5")}` and a kwarg holding Node `z` (not connected). Run with `FixedClock`. `s1 = ex.snapshot(codec=DecimalCodec())`; `ex2 = TreeExecutor.restore(roundtrip(s1), codec=DecimalCodec(), clock=FixedClock())`; `ex2.snapshot(codec=DecimalCodec()).to_dict() == s1.to_dict()`. |
| T3 | integration | `test_restore_rebuilds_live_objects` | R5-R7, R10 on the T2 tree: `ex2.name == ex.name`; `ex2.roots` uuids in order; `ex2` nodes are new objects (not `ex`'s); `a2.children` are the restored `b2, c2` in order; `b2._parent_events == [a2._event]`; `a2._forward_map["b"] == ("x", (the registered hook, {"k": 1}))`; `a2.on_after_run[1]["node"] is c2`; `a2.kwargs["ref"] is z2`; `a2.kwargs["amount"] == Decimal("1.5")`; levels 0/1/1; `status is NodeStatus.DONE`, `runs == 1`, `metadata.runtime == s1.nodes[...].runtime`; `b2.kwargs["x"] == b.kwargs["x"]` (the forwarded value, as the forward hook returned it); `y2._aggregated_output == [1, 2]` and `y2._output == 2`; `_event.is_set()` for every DONE node and not for `z2` (PENDING); `ex2.status is RunStatus.COMPLETED`; `ex2.events == ex.events`; `ex2._terminal_logged is True`. |
| T4 | integration | `test_restore_after_registry_cleared_and_refilled` | C8, card "new process": run and snapshot as in T2 (simpler tree with a forward hook and a node hook); JSON blob; `TaskRegistry.clear()`, `HookRegistry.clear()`; register **new** function objects under the same names; restore from `RunState.from_dict(json.loads(blob))`. Each restored `node.coroutine` and hook callback `is` the new object; the second snapshot's dict equals the first (with `FixedClock`). |
| T5 | unit | `test_restore_unregistered_names` (parametrized: task, `on_after_run` hook, forward hook) | R8, D9: hand-built `RunState` naming `"missing"`; `pytest.raises(UnregisteredTaskError)`; message contains the node uuid repr, the slot (`"coroutine"`, `"on_after_run"`, `"on_before_forward['b']"`) and `"'missing'"`; `__cause__` is an `UnregisteredTaskError`; for the forward hook the named node is the parent. |
| T6 | unit | `test_restore_fires_no_hook_and_reads_no_clock` | R3: hand-built state with `on_connect`, `on_disconnect`, `on_before_run`, `on_after_run` and a forward hook all registered to counting callbacks, and an edge; after `restore(..., clock=TickClock())`: every counter is 0; `clock.calls == 0`; `ex.events == state.events`; `state.to_dict()` equal before and after. |
| T7 | unit | `test_restore_shares_nothing_with_state` | R3: after restore, mutate `state.events[0].data`, `state.nodes["a"].kwargs` and a hook's `kwargs` dict; the executor's `events`, `a.kwargs` and hook kwargs are unchanged; mutate `a.kwargs` and the state is unchanged. |
| T8 | integration | `test_round_trip_failed_run` | R9, R11: root `r` with children `bad` (raises `ValueError("boom")`) and `slow` (sleeps 0.1 s, child `late`). After the run, restore. `ex2.errors` is one `RestoredError` with `str == "boom"`, `error_type == "ValueError"`, `traceback == s1.errors[0].traceback`; second snapshot's `errors == s1.errors` (node `"bad"`); `bad2.status is NodeStatus.FAILED` and `bad2._event` unset; `ex2.status is RunStatus.FAILED`; whole dict equal (FixedClock). |
| T9 | integration | `test_round_trip_mid_run_snapshot` | C5, R10: the snapshot taken in an `on_after_run` hook of a fast root while a slow root runs (as `tests/test_snapshot.py` `test_snapshot_mid_run_from_hook`). Restored: `ex2.status is RunStatus.RUNNING`; both roots `READY` with `_event` unset; `ex2._terminal_logged is False`; second snapshot equals the stored one (except `saved_at`). |
| T10 | unit | `test_restore_running_status_becomes_ready` | R5: hand-built `NodeState(status=NodeStatus.RUNNING)` → restored `node.status is NodeStatus.READY`, `_event` unset. |
| T11 | unit | `test_restore_decode_errors_name_node_and_slot` (parametrized: kwargs `{"v": {"$codec": "1"}}` with `codec=None`; hook kwargs `{"n": {"$node": "ghost"}}`; output `{"$codec": "x"}` with a codec whose `decode` raises) | R8: `UnserializableValueError` with `.node`, `.slot` (`"kwargs"`, `"on_after_run.kwargs"`, `"output"`), `.path` equal to the path `decode` reports (e.g. `"$['v']"`), message starts with `f"Cannot restore node {uuid!r}, {slot}: "`, `__cause__` is an `UnserializableValueError`. |
| T12 | unit | `test_restore_structure_errors` (parametrized: root `"ghost"`; edge `from="ghost"`; edge `to="ghost"`) | R8: `ValueError` whose message names `'ghost'` and `"root"` / `"edge 0 from"` / `"edge 0 to"`. |
| T13 | unit | `test_restore_yielding_output_must_be_a_list` | R8: hand-built node whose task is an async generator function and whose `output` is `5` → `UnserializableValueError`, `.slot == "output"`, `.path == "$"`. And with `output == []`: `_aggregated_output == []`, `_output is None`. |
| T14 | unit | `test_restore_self_reference_cycle_and_duplicate_edge` | R4, R7: hand-built state: `a.kwargs == {"me": {"$node": "a"}}`, nodes listed `b` before `a`, edges `a→b`, `b→a`, `a→b` again. Restored `a.kwargs["me"] is a`; `a.children == [b, b]`; `b._parent_events == [a._event, a._event]`; `a._parent_events == [b._event]`; levels are the saved ones (e.g. saved `a.level == 0`, `b.level == 5` stay 0 and 5); `snapshot()` gives the same edges. |
| T15 | unit | `test_restore_empty_run_and_subclass` | R1, R10: `RunState(run_id="r1", status=RunStatus.CREATED, saved_at=START)` → `ex.name == "r1"`, `roots == []`, `errors == []`, `events == []`, `status is RunStatus.CREATED`, `description == ""`; `snapshot()` equals the state except `saved_at`. A `class MyExecutor(TreeExecutor)` gives `isinstance(MyExecutor.restore(state), MyExecutor)`. `restore(state, None)` (codec positional) raises `TypeError`. |
| T16 | unit | `test_restore_error_node_kept_when_not_in_nodes` | R9: hand-built state with `errors=[ErrorState(node="gone", type="KeyError", message="'k'", traceback="tb")]` and `node=None` errors; second snapshot's `errors` equals the state's (node `"gone"` and `None` kept). |
| T17 | unit | `test_snapshot_saves_restored_error_type_and_traceback` | R9 `snapshot()` change: put `RestoredError("m", error_type="TimeoutError", traceback="tb")` into a fresh executor's `ex.errors`; `ex.snapshot().errors == [ErrorState(node=None, type="TimeoutError", message="m", traceback="tb")]`. Existing `tests/test_snapshot.py` passes unchanged. |

The whole existing suite must still pass without edits (C9).

Verification gates (run under `timeout`, e.g. `timeout 300 uv run pytest -q tests/`):
`uv run pytest -q tests/`, `uv run ruff check .`, `uv run ruff format --check .`.
No type checker is configured.

## Files

- Modify: `grafo/errors.py` — `RestoredError` (R2).
- Modify: `grafo/__init__.py` — import and export `RestoredError`; `__all__` sorted.
- Modify: `grafo/executor.py` — `restore()` classmethod next to `snapshot()` (R1, R3-R10); in `snapshot()`, save a `RestoredError` with its `error_type` and `traceback` (R9). Import `decode` from `grafo._internal.encoding` (full path, as `encode` already is) and `Metadata` from `grafo._internal`.
- Create: `tests/test_restore.py` — T1-T17.

## Out of scope

- `resume()`, readiness from the graph and the log (D20), re-queueing `ready`
  and `failed` nodes, and what `run()` / `yielding()` do on a restored
  executor: card 75f62d6f. In particular, a node saved `ready` from its own
  `on_after_run` whose children already hold its forwarded output would hit
  `ForwardingOverrideError` when run again (`feat-ex-snapshot-d05b2713.md`
  line 311); `restore()` restores that state faithfully and does not clean it.
- `on_checkpoint` on `restore()` and `__init__`, and storing a `codec` on the
  executor: card f2807659. `validate()`: card 2b0cecf5. `pause()` / `Pause`:
  cards 154e564e, e62ad122.
- Rebuilding the executor's results list (`run()`'s return value): a restored
  executor starts with an empty one.
- Rebuilding original exception classes or traceback objects.
- Any change to `RunState` / `NodeState` / `Event` fields, `from_dict`,
  `encode` / `decode`, the registries, or how the executor runs nodes.
- API-reference and user-guide pages: card c37b1491.
- The existing `Node.redirect` bug (`feat-ex-snapshot-d05b2713.md` line 316).

## Handoff to planner

Two tasks; both edit `grafo/executor.py`, so run them in order.

1. **`RestoredError` and how `snapshot()` saves it:** the class, the export,
   the `snapshot()` branch. Tests T1, T17.
2. **`restore()`:** structure check, pass 1, pass 2, edges, executor state,
   error wrapping. Tests T2-T16.

Keep `ruff format` off plan code snippets that are shown indented inside list
items (commit ec6682b).

Review Focus candidates (inputs the tests above do not fully pin):

- A state whose `nodes` order puts a child before its parent or a referenced
  node after its referrer (e.g. a hand-edited JSON): `$node` still resolves
  (pass 1 creates all first).
- A node with `timeout=None`: restored with `None`, not the `Node` default
  `60.0` (passing `timeout=ns.timeout` explicitly).
- Hook kwargs saved as `{}` (from fixed kwargs `None`): restored as `(cb, {})`,
  which runs the same and snapshots to the same `{}`.
- A yielding node whose chunks were saved through a codec: decoded back
  through the same codec into `_aggregated_output`.
- A restored executor with status `COMPLETED`: `_terminal_logged` stops a
  second `completed` event if anything later ends the run again.

---

## File structure

| File | Change | Responsibility |
|---|---|---|
| `grafo/errors.py` | Modify | `RestoredError`, the stand-in for an error loaded from a saved run (Task 1). |
| `grafo/__init__.py` | Modify | Export `RestoredError` (Task 1). |
| `grafo/executor.py` | Modify | `_save_error` and its use in `snapshot()` (Task 1); restore helpers `_lookup`, `_restore_value`, `_restore_hook`, `_create_node`, `_fill_node`, `_wire_edge` and the `restore()` classmethod (Task 2); error wrapping and `_check_structure` (Task 3). The restore helpers sit next to the `snapshot()` helpers (`_save_value`, `_save_hook`, `_save_node`), before `class TreeExecutor`; `restore()` sits right after `snapshot()`. |
| `tests/test_restore.py` | Create | T1-T17 and the Review Focus tests. Created in Task 1; Tasks 2 and 3 widen its `from grafo import (...)` block and append tests. |

---

### Task 1: `RestoredError`, its export, and how `snapshot()` saves it

**Files:**
- Modify: `grafo/errors.py:79` (insert before `class UnsupportedSchemaError`)
- Modify: `grafo/__init__.py:3-8` (the `from .errors import (...)` block) and `grafo/__init__.py:22-43` (`__all__`)
- Modify: `grafo/executor.py:17-21` (the `from .errors import (...)` block), `grafo/executor.py:151` (insert `_save_error` before `class TreeExecutor`), `grafo/executor.py:351-361` (the `errors = [...]` list in `snapshot()`)
- Create: `tests/test_restore.py`

**Interfaces:**
- Consumes: `TreeExecutor.snapshot(codec=None) -> RunState`, `TreeExecutor.errors -> list[Exception]` (the executor's own list; appending to it records an error), `ErrorState(node, type, message, traceback)`.
- Produces:
  - `grafo.RestoredError` / `grafo.errors.RestoredError`: `RestoredError(message: str, *, error_type: str, traceback: str = "")`, attributes `error_type: str`, `traceback: str`; `str(e) == message`.
  - `grafo.executor._save_error(error: Exception, node: str | None) -> ErrorState` (module-level, private).
  - `tests/test_restore.py` with the shared helpers later tasks use: `START`, `TickClock`, `FixedClock` (always `START`, counts `calls`), `DecimalCodec`, the autouse `clean_registries` fixture, `registered_task(name)`, `registered_hook(name)`, `drive(executor)`, `roundtrip(state) -> RunState`, `saved_node(task="t", **fields) -> NodeState` (pending, runs 0, level 0, timeout 5), `without_saved_at(state) -> dict`.

- [ ] **Step 1: Write the failing tests**

Create `tests/test_restore.py` with exactly this content (the helpers at the top are used by Tasks 2 and 3):

```python
"""`TreeExecutor.restore(state)` builds a new executor that holds the run a
`RunState` saved: the same nodes, edges, forward targets, hooks, errors, event
log and status, with every task and hook looked up again by its registered
name. It runs nothing and never reads the clock, so `snapshot()` on the
restored executor gives back the state it was restored from."""

import asyncio
import json
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

import pytest

import grafo
import grafo.errors
from grafo import (
    ErrorState,
    HookRegistry,
    NodeState,
    NodeStatus,
    RestoredError,
    RunState,
    TaskRegistry,
    TreeExecutor,
)

START = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)


class TickClock:
    """A fake clock: the n-th call (n from 0) returns START + n seconds."""

    def __init__(self) -> None:
        self.calls = 0

    def __call__(self) -> datetime:
        value = START + timedelta(seconds=self.calls)
        self.calls += 1
        return value


class FixedClock:
    """A fake clock that always returns START. Counts its calls."""

    def __init__(self) -> None:
        self.calls = 0

    def __call__(self) -> datetime:
        self.calls += 1
        return START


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


def roundtrip(state: RunState) -> RunState:
    """`state` after `to_dict()`, a JSON text round trip and `from_dict()`."""
    return RunState.from_dict(json.loads(json.dumps(state.to_dict(), allow_nan=False)))


def saved_node(task: str = "t", **fields: Any) -> NodeState:
    """A hand-built `NodeState`: pending, never run, level 0, timeout 5."""
    values: dict[str, Any] = {
        "task": task,
        "status": NodeStatus.PENDING,
        "runs": 0,
        "level": 0,
        "timeout": 5,
    }
    values.update(fields)
    return NodeState(**values)


def without_saved_at(state: RunState) -> dict[str, Any]:
    """`state.to_dict()` without the `saved_at` key."""
    data = state.to_dict()
    del data["saved_at"]
    return data


# --- RestoredError and snapshot() (unit) ---------------------------------------


def test_restored_error_exported():
    assert grafo.RestoredError is grafo.errors.RestoredError
    assert "RestoredError" in grafo.__all__
    assert grafo.__all__ == sorted(grafo.__all__)

    error = RestoredError("boom", error_type="ValueError", traceback="tb")

    assert isinstance(error, Exception)
    assert str(error) == "boom"
    assert error.error_type == "ValueError"
    assert error.traceback == "tb"
    assert RestoredError("boom", error_type="ValueError").traceback == ""
    with pytest.raises(TypeError):
        RestoredError("boom", "ValueError")


def test_snapshot_saves_restored_error_type_and_traceback():
    executor = TreeExecutor(clock=FixedClock())
    executor.errors.append(
        RestoredError("m", error_type="TimeoutError", traceback="tb")
    )

    state = executor.snapshot()

    assert state.errors == [
        ErrorState(node=None, type="TimeoutError", message="m", traceback="tb")
    ]
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `timeout 120 uv run pytest -q tests/test_restore.py`
Expected: FAIL — collection error `ImportError: cannot import name 'RestoredError' from 'grafo'`.

- [ ] **Step 3: Add `RestoredError` to `grafo/errors.py`**

Insert this class right before `class UnsupportedSchemaError(ValueError):` (line 79):

```python
class RestoredError(Exception):
    """
    Stands for an error loaded from a saved run by `TreeExecutor.restore()`. The original exception object is gone after a save; this keeps what was saved.

    `error_type` is the original exception's class name, for example `ValueError`. `traceback` is the saved traceback text. `str(error)` is the original message.
    """

    def __init__(self, message: str, *, error_type: str, traceback: str = "") -> None:
        super().__init__(message)
        self.error_type = error_type
        self.traceback = traceback
```

- [ ] **Step 4: Export it from `grafo/__init__.py`**

Replace the whole file with (only `RestoredError` is new, in the import and in `__all__`, which stays sorted):

```python
from ._internal.encoding import Codec
from .components import Chunk, Node
from .errors import (
    RestoredError,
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
    "RestoredError",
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

- [ ] **Step 5: Run the tests; the snapshot test still fails**

Run: `timeout 120 uv run pytest -q tests/test_restore.py`
Expected: `test_restored_error_exported` PASSES; `test_snapshot_saves_restored_error_type_and_traceback` FAILS with `type='RestoredError'` (and a fresh traceback) where `type='TimeoutError'` was expected.

- [ ] **Step 6: Save a `RestoredError` with its own type and traceback in `snapshot()`**

In `grafo/executor.py`, add `RestoredError` to the errors import (lines 17-21):

```python
from .errors import (
    RestoredError,
    UnregisteredTaskError,
    UnserializableNodeError,
    UnserializableValueError,
)
```

Insert this function right before `class TreeExecutor(Generic[N]):` (line 151), after `_save_node`:

```python
def _save_error(error: Exception, node: str | None) -> ErrorState:
    """
    Saves one recorded error. A `RestoredError` keeps the type name and the
    traceback text it was restored with.
    """
    if isinstance(error, RestoredError):
        return ErrorState(
            node=node,
            type=error.error_type,
            message=str(error),
            traceback=error.traceback,
        )
    return ErrorState(
        node=node,
        type=type(error).__name__,
        message=str(error),
        traceback="".join(
            traceback.format_exception(type(error), error, error.__traceback__)
        ),
    )
```

In `snapshot()`, replace the `errors = [...]` list (lines 351-361):

<!-- fmt:off -->
```python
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
```
<!-- fmt:on -->

with:

<!-- fmt:off -->
```python
        errors = [_save_error(e, self.__error_node(e)) for e in self._errors]
```
<!-- fmt:on -->

The `import traceback` at the top of the file stays: `_save_error` uses it.

- [ ] **Step 7: Run the tests to verify they pass**

Run: `timeout 120 uv run pytest -q tests/test_restore.py tests/test_snapshot.py`
Expected: PASS (2 new tests; every `tests/test_snapshot.py` test unchanged and passing).

- [ ] **Step 8: Run all gates**

Run: `timeout 300 uv run pytest -q tests/ && uv run ruff check . && uv run ruff format --check .`
Expected: all tests pass, `All checks passed!`, all files formatted.

- [ ] **Step 9: Commit**

```bash
git add grafo/errors.py grafo/__init__.py grafo/executor.py tests/test_restore.py
git commit -m "feat: add RestoredError and save it with its original type and traceback"
```

---

### Task 2: `TreeExecutor.restore()` rebuilds the saved run

**Files:**
- Modify: `grafo/executor.py` — imports (lines 1-14), the constants after `_NODE_HOOK_SLOTS` (line 37), new helpers before `class TreeExecutor`, new `restore()` classmethod right after `snapshot()`
- Modify: `tests/test_restore.py` — the `from grafo import (...)` block; append tests

**Interfaces:**
- Consumes (from Task 1): `RestoredError(message, *, error_type, traceback="")`; `_save_error` (so `snapshot()` after `restore()` writes the saved type and traceback); test helpers `START`, `TickClock`, `FixedClock`, `DecimalCodec`, `registered_task`, `registered_hook`, `drive`, `roundtrip`, `saved_node`, `without_saved_at`.
  From the codebase: `decode(data, *, nodes: Mapping[str, Node], codec: Codec | None = None) -> Any` (`grafo/_internal/encoding.py:197`); `TaskRegistry.get(name)` / `HookRegistry.get(name)` (raise `UnregisteredTaskError`); `Metadata(runtime: float, level: int)` (frozen); `Node._add_event(event)`; `Node._forward_map: dict[str, tuple[str, tuple[callable, dict | None] | None]]`.
- Produces (Task 3 changes the bodies of the first two and adds a check to `_fill_node` and `restore`):
  - `_lookup(registry, uuid: str, slot: str, name: str) -> Callable[..., Any]`
  - `_restore_value(uuid: str, slot: str, data: Any, nodes: dict[str, Node], codec: Codec | None) -> Any`
  - `_restore_hook(uuid, slot, saved: HookState | None, nodes, codec) -> tuple[Callable, dict] | None`
  - `_create_node(uuid: str, saved: NodeState) -> Node`
  - `_fill_node(node: Node, saved: NodeState, nodes: dict[str, Node], codec: Codec | None) -> None`
  - `_wire_edge(edge: EdgeState, nodes: dict[str, Node], codec: Codec | None) -> None`
  - `TreeExecutor.restore(state: RunState, *, codec: Codec | None = None, clock: Callable[[], datetime] | None = None) -> TreeExecutor` (classmethod)
  - `_TERMINAL_EVENTS = ("completed", "failed", "cancelled")`

- [ ] **Step 1: Widen the test imports**

In `tests/test_restore.py`, replace the `from grafo import (...)` block with:

```python
from grafo import (
    EdgeState,
    ErrorState,
    Event,
    HookRegistry,
    HookState,
    Node,
    NodeState,
    NodeStatus,
    RestoredError,
    RunState,
    RunStatus,
    TaskRegistry,
    TreeExecutor,
)
```

- [ ] **Step 2: Append the failing tests**

Append to the end of `tests/test_restore.py` (two blank lines before the first new line):

```python
# --- Round trips from real runs (integration) ----------------------------------


async def run_finished_tree() -> tuple[TreeExecutor, dict[str, Node], RunState]:
    """Runs this tree with a FixedClock and returns the executor, its nodes by
    uuid and `snapshot(codec=DecimalCodec())`:

    - root `a` (kwargs: `amount` a Decimal, `ref` the unconnected node `z`;
      `on_after_run` hook `after` whose kwargs hold node `c`);
    - `a -> b` forwarding into `x` through the hook `shout` with kwargs `{"k": 1}`;
    - `a -> c` plain;
    - root `y`, a yielding node that yields 1 then 2.
    """

    async def count():
        yield 1
        yield 2

    async def shout(value: Any, k: int) -> str:
        return f"{value}:{k}"

    TaskRegistry.register("count", count)
    HookRegistry.register("shout", shout)
    after = registered_hook("after")
    z = Node(registered_task("z_task"), uuid="z", timeout=5)
    c = Node(registered_task("c_task"), uuid="c", timeout=5)
    a = Node(
        registered_task("a_task"),
        uuid="a",
        timeout=5,
        kwargs={"amount": Decimal("1.5"), "ref": z},
        on_after_run=(after, {"node": c}),
    )
    b = Node(registered_task("b_task"), uuid="b", timeout=None)
    y = Node(count, uuid="y", timeout=5)
    await a.connect(b, forward="x", on_before_forward=(shout, {"k": 1}))
    await a.connect(c)
    executor = TreeExecutor(uuid="run-1", roots=[a, y], clock=FixedClock())
    await drive(executor)
    state = executor.snapshot(codec=DecimalCodec())
    return executor, {"a": a, "b": b, "c": c, "y": y, "z": z}, state


@pytest.mark.asyncio
async def test_round_trip_finished_run():
    _, _, state = await run_finished_tree()

    restored = TreeExecutor.restore(
        roundtrip(state), codec=DecimalCodec(), clock=FixedClock()
    )

    assert restored.snapshot(codec=DecimalCodec()).to_dict() == state.to_dict()


@pytest.mark.asyncio
async def test_restore_rebuilds_live_objects():
    executor, old, state = await run_finished_tree()

    restored = TreeExecutor.restore(
        roundtrip(state), codec=DecimalCodec(), clock=FixedClock()
    )

    assert restored.name == executor.name == "run-1"
    assert [root.uuid for root in restored.roots] == ["a", "y"]
    a2, y2 = restored.roots
    b2, c2 = a2.children
    z2 = a2.kwargs["ref"]
    assert [b2.uuid, c2.uuid, z2.uuid] == ["b", "c", "z"]
    for node in (a2, b2, c2, y2, z2):
        assert node is not old[node.uuid]
    assert a2.coroutine is old["a"].coroutine
    assert b2._timeout is None
    assert len(b2._parent_events) == 1
    assert b2._parent_events[0] is a2._event
    assert a2._forward_map["b"] == ("x", (HookRegistry.get("shout"), {"k": 1}))
    assert "c" not in a2._forward_map
    assert a2.on_after_run[0] is HookRegistry.get("after")
    assert a2.on_after_run[1]["node"] is c2
    assert a2.kwargs["amount"] == Decimal("1.5")
    assert b2.kwargs["x"] == old["b"].kwargs["x"] == "a_task:1"
    assert [n.metadata.level for n in (a2, b2, c2, y2, z2)] == [0, 1, 1, 0, 0]
    for node in (a2, b2, c2, y2):
        assert node.status is NodeStatus.DONE
        assert node.runs == 1
        assert node.metadata.runtime == state.nodes[node.uuid].runtime
        assert node._event.is_set()
    assert z2.status is NodeStatus.PENDING
    assert z2.runs == 0
    assert not z2._event.is_set()
    assert a2._output == "a_task"
    assert y2._aggregated_output == [1, 2]
    assert y2._output == 2
    assert restored.status is RunStatus.COMPLETED
    assert restored.events == executor.events
    assert restored._terminal_logged is True
    assert restored.errors == []


@pytest.mark.asyncio
async def test_restore_after_registry_cleared_and_refilled():
    async def src() -> int:
        return 3

    async def dst(**kwargs: Any) -> Any:
        return kwargs

    async def inc(value: int, by: int) -> int:
        return value + by

    async def note() -> None:
        return None

    TaskRegistry.register("src", src)
    TaskRegistry.register("dst", dst)
    HookRegistry.register("inc", inc)
    HookRegistry.register("note", note)
    s = Node(src, uuid="s", timeout=5, on_before_run=(note, None))
    d = Node(dst, uuid="d", timeout=5)
    await s.connect(d, forward="v", on_before_forward=(inc, {"by": 2}))
    executor = TreeExecutor(uuid="run-2", roots=[s], clock=FixedClock())
    await drive(executor)
    blob = json.dumps(executor.snapshot().to_dict())
    first = json.loads(blob)

    # A new process: empty registries, new function objects under the same names.
    TaskRegistry.clear()
    HookRegistry.clear()

    async def new_src() -> int:
        return 3

    async def new_dst(**kwargs: Any) -> Any:
        return kwargs

    async def new_inc(value: int, by: int) -> int:
        return value + by

    async def new_note() -> None:
        return None

    TaskRegistry.register("src", new_src)
    TaskRegistry.register("dst", new_dst)
    HookRegistry.register("inc", new_inc)
    HookRegistry.register("note", new_note)

    restored = TreeExecutor.restore(
        RunState.from_dict(json.loads(blob)), clock=FixedClock()
    )

    s2 = restored.roots[0]
    d2 = s2.children[0]
    assert s2.coroutine is new_src
    assert d2.coroutine is new_dst
    assert s2.on_before_run == (new_note, {})
    assert s2._forward_map["d"] == ("v", (new_inc, {"by": 2}))
    assert d2.kwargs == {"v": 5}
    assert restored.snapshot().to_dict() == first


@pytest.mark.asyncio
async def test_round_trip_failed_run():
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
    executor = TreeExecutor(uuid="run-3", roots=[r], clock=FixedClock())
    await drive(executor)
    state = executor.snapshot()

    restored = TreeExecutor.restore(roundtrip(state), clock=FixedClock())

    assert len(restored.errors) == 1
    error = restored.errors[0]
    assert isinstance(error, RestoredError)
    assert str(error) == "boom"
    assert error.error_type == "ValueError"
    assert error.traceback == state.errors[0].traceback
    second = restored.snapshot()
    assert second.errors == state.errors
    assert second.errors[0].node == "bad"
    bad2 = restored.roots[0].children[0]
    assert bad2.uuid == "bad"
    assert bad2.status is NodeStatus.FAILED
    assert not bad2._event.is_set()
    assert restored.status is RunStatus.FAILED
    assert restored._terminal_logged is True
    assert second.to_dict() == state.to_dict()


@pytest.mark.asyncio
async def test_round_trip_mid_run_snapshot():
    holder: dict[str, Any] = {}

    async def fast() -> str:
        await asyncio.sleep(0.01)
        return "a"

    async def sleepy() -> str:
        await asyncio.sleep(0.2)
        return "s"

    async def take_snapshot() -> None:
        holder["state"] = holder["ex"].snapshot()

    TaskRegistry.register("fast", fast)
    TaskRegistry.register("sleepy", sleepy)
    HookRegistry.register("take_snapshot", take_snapshot)
    a = Node(fast, uuid="a", timeout=5, on_after_run=(take_snapshot, None))
    s = Node(sleepy, uuid="s", timeout=5)
    executor = TreeExecutor(uuid="run-4", roots=[a, s])
    holder["ex"] = executor
    await drive(executor)
    state = holder["state"]

    restored = TreeExecutor.restore(roundtrip(state))

    assert restored.status is RunStatus.RUNNING
    for root in restored.roots:
        assert root.status is NodeStatus.READY
        assert root.runs == 1
        assert not root._event.is_set()
    assert restored._terminal_logged is False
    assert without_saved_at(restored.snapshot()) == without_saved_at(state)


@pytest.mark.asyncio
async def test_round_trip_diamond():
    r = Node(registered_task("r_task"), uuid="r", timeout=5)
    p = Node(registered_task("p_task"), uuid="p", timeout=5)
    q = Node(registered_task("q_task"), uuid="q", timeout=5)
    d = Node(registered_task("d_task"), uuid="d", timeout=5)
    await r.connect(p)
    await r.connect(q)
    await p.connect(d)
    await q.connect(d)
    executor = TreeExecutor(uuid="run-5", roots=[r], clock=FixedClock())
    await drive(executor)
    state = executor.snapshot()

    restored = TreeExecutor.restore(roundtrip(state), clock=FixedClock())

    p2, q2 = restored.roots[0].children
    assert p2.children[0] is q2.children[0]
    d2 = p2.children[0]
    assert len(d2._parent_events) == 2
    assert d2._parent_events[0] is p2._event
    assert d2._parent_events[1] is q2._event
    assert d2.metadata.level == 2
    assert restored.snapshot().to_dict() == state.to_dict()


# --- Hand-built states (unit, no event loop) ----------------------------------


def test_restore_fires_no_hook_and_reads_no_clock():
    calls: dict[str, int] = {}

    def counting(name: str) -> Callable[..., Any]:
        calls[name] = 0

        async def callback(*args: Any, **kwargs: Any) -> None:
            calls[name] += 1

        return callback

    TaskRegistry.register("t", counting("task"))
    for name in ("conn", "disc", "before", "after", "fwd"):
        HookRegistry.register(name, counting(name))
    state = RunState(
        run_id="r1",
        status=RunStatus.RUNNING,
        saved_at=START,
        roots=["a"],
        nodes={
            "a": saved_node(
                on_connect=HookState(hook="conn"),
                on_disconnect=HookState(hook="disc"),
                on_before_run=HookState(hook="before"),
                on_after_run=HookState(hook="after", kwargs={"n": 1}),
            ),
            "b": saved_node(level=1),
        },
        edges=[
            EdgeState(
                parent="a",
                child="b",
                forward="x",
                on_before_forward=HookState(hook="fwd"),
            )
        ],
        events=[
            Event(seq=1, at=START, type="run_started"),
            Event(seq=2, at=START, type="node_started", node="a", data={"k": 1}),
        ],
    )
    before = state.to_dict()
    clock = TickClock()

    restored = TreeExecutor.restore(state, clock=clock)

    assert calls == {"task": 0, "conn": 0, "disc": 0, "before": 0, "after": 0, "fwd": 0}
    assert clock.calls == 0
    assert restored.events == state.events
    assert state.to_dict() == before
    assert restored.roots[0].children[0].uuid == "b"


def test_restore_shares_nothing_with_state():
    registered_task("t")
    registered_hook("h")
    state = RunState(
        run_id="r1",
        status=RunStatus.RUNNING,
        saved_at=START,
        roots=["a"],
        nodes={
            "a": saved_node(
                kwargs={"items": [1, 2]},
                on_after_run=HookState(hook="h", kwargs={"opts": {"v": 1}}),
            )
        },
        events=[Event(seq=1, at=START, type="run_started", data={"k": 1})],
    )
    before = state.to_dict()

    # Changes to the restored executor do not reach the state.
    restored = TreeExecutor.restore(state)
    a = restored.roots[0]
    a.kwargs["items"].append(4)
    a.on_after_run[1]["opts"]["v"] = 9
    restored._events[0].data["k"] = 9
    assert state.to_dict() == before

    # Changes to the state do not reach a restored executor.
    restored = TreeExecutor.restore(state)
    a = restored.roots[0]
    state.events[0].data["k"] = 99
    state.nodes["a"].kwargs["items"].append(3)
    state.nodes["a"].on_after_run.kwargs["opts"]["v"] = 2
    assert restored.events[0].data == {"k": 1}
    assert a.kwargs == {"items": [1, 2]}
    assert a.on_after_run[1] == {"opts": {"v": 1}}


def test_restore_running_status_becomes_ready():
    registered_task("t")
    state = RunState(
        run_id="r1",
        status=RunStatus.RUNNING,
        saved_at=START,
        roots=["a"],
        nodes={"a": saved_node(status=NodeStatus.RUNNING, runs=1)},
    )

    restored = TreeExecutor.restore(state)

    a = restored.roots[0]
    assert a.status is NodeStatus.READY
    assert a.runs == 1
    assert not a._event.is_set()
    assert restored.snapshot().nodes["a"].status is NodeStatus.READY


def test_restore_self_reference_cycle_and_duplicate_edge():
    registered_task("t")
    state = RunState(
        run_id="r1",
        status=RunStatus.CREATED,
        saved_at=START,
        roots=["a"],
        # `b` is listed first and refers to `a`, which comes after it.
        nodes={
            "b": saved_node(level=5, kwargs={"parent": {"$node": "a"}}),
            "a": saved_node(level=0, kwargs={"me": {"$node": "a"}}),
        },
        # The order `snapshot()` writes: `a`'s edges, then `b`'s.
        edges=[
            EdgeState(parent="a", child="b"),
            EdgeState(parent="a", child="b"),
            EdgeState(parent="b", child="a"),
        ],
    )

    restored = TreeExecutor.restore(state)

    a = restored.roots[0]
    b = a.children[0]
    assert a.kwargs["me"] is a
    assert b.kwargs["parent"] is a
    assert len(a.children) == 2
    assert a.children[1] is b
    assert len(b._parent_events) == 2
    assert all(event is a._event for event in b._parent_events)
    assert len(a._parent_events) == 1
    assert a._parent_events[0] is b._event
    assert b.children == [a]
    assert a.metadata.level == 0
    assert b.metadata.level == 5
    assert restored.snapshot().edges == state.edges


def test_restore_empty_run_and_subclass():
    state = RunState(run_id="r1", status=RunStatus.CREATED, saved_at=START)

    restored = TreeExecutor.restore(state)

    assert type(restored) is TreeExecutor
    assert restored.name == "r1"
    assert restored.description == ""
    assert restored.roots == []
    assert restored.errors == []
    assert restored.events == []
    assert restored.status is RunStatus.CREATED
    assert restored._terminal_logged is False
    assert without_saved_at(restored.snapshot()) == without_saved_at(state)

    class MyExecutor(TreeExecutor):
        pass

    assert isinstance(MyExecutor.restore(state), MyExecutor)
    with pytest.raises(TypeError):
        TreeExecutor.restore(state, None)


def test_restore_error_node_kept_when_not_in_nodes():
    errors = [
        ErrorState(node="gone", type="KeyError", message="'k'", traceback="tb"),
        ErrorState(node=None, type="RuntimeError", message="clock", traceback="tb2"),
    ]
    state = RunState(
        run_id="r1", status=RunStatus.FAILED, saved_at=START, errors=errors
    )

    restored = TreeExecutor.restore(state)

    assert [type(e) for e in restored.errors] == [RestoredError, RestoredError]
    assert [str(e) for e in restored.errors] == ["'k'", "clock"]
    assert restored.snapshot().errors == errors


def test_restore_keeps_timeout():
    registered_task("t")
    state = RunState(
        run_id="r1",
        status=RunStatus.CREATED,
        saved_at=START,
        roots=["a", "b"],
        nodes={"a": saved_node(timeout=None), "b": saved_node(timeout=7.5)},
    )

    restored = TreeExecutor.restore(state)

    assert [root._timeout for root in restored.roots] == [None, 7.5]


def test_restore_hook_with_empty_kwargs():
    hook = registered_hook("h")
    registered_task("t")
    state = RunState(
        run_id="r1",
        status=RunStatus.CREATED,
        saved_at=START,
        roots=["a"],
        nodes={"a": saved_node(on_after_run=HookState(hook="h"))},
    )

    restored = TreeExecutor.restore(state)

    assert restored.roots[0].on_after_run == (hook, {})
    assert restored.snapshot().nodes["a"].on_after_run == HookState(hook="h")


def test_restore_yielding_output_through_codec():
    async def gen():
        yield Decimal("0.5")

    TaskRegistry.register("gen", gen)
    state = RunState(
        run_id="r1",
        status=RunStatus.COMPLETED,
        saved_at=START,
        roots=["y"],
        nodes={
            "y": saved_node(
                "gen",
                status=NodeStatus.DONE,
                runs=1,
                output=[{"$codec": "1.5"}, {"$codec": "2.5"}],
            )
        },
    )

    restored = TreeExecutor.restore(state, codec=DecimalCodec())

    y = restored.roots[0]
    assert y._aggregated_output == [Decimal("1.5"), Decimal("2.5")]
    assert y._output == Decimal("2.5")
    assert y._event.is_set()
    saved = restored.snapshot(codec=DecimalCodec()).nodes["y"]
    assert saved.output == [{"$codec": "1.5"}, {"$codec": "2.5"}]


@pytest.mark.parametrize(
    ("last_event", "terminal"),
    [
        ("completed", True),
        ("failed", True),
        ("cancelled", True),
        ("node_started", False),
    ],
)
def test_restore_terminal_flag(last_event, terminal):
    state = RunState(
        run_id="r1",
        status=RunStatus.RUNNING,
        saved_at=START,
        events=[
            Event(seq=1, at=START, type="run_started"),
            Event(seq=2, at=START, type=last_event, node="a"),
        ],
    )

    restored = TreeExecutor.restore(state)

    assert restored._terminal_logged is terminal
```

- [ ] **Step 3: Run the tests to verify they fail**

Run: `timeout 120 uv run pytest -q tests/test_restore.py`
Expected: 19 FAIL with `AttributeError: type object 'TreeExecutor' has no attribute 'restore'`; the 2 Task 1 tests pass.

- [ ] **Step 4: Add the imports and the constant**

In `grafo/executor.py`, the top imports become (new: `import copy`, `Metadata`, `decode`):

```python
import asyncio
import asyncio.log
import copy
import inspect
import time
import traceback
from collections import deque
from collections.abc import AsyncGenerator, Callable
from dataclasses import replace
from datetime import datetime, timezone
from typing import Any, Generic, TypeVar
from uuid import uuid4

from grafo._internal import Metadata, logger
from grafo._internal.encoding import Codec, decode, encode
```

Below `_NODE_HOOK_SLOTS = (...)` (line 37) add:

```python
_TERMINAL_EVENTS = ("completed", "failed", "cancelled")
```

- [ ] **Step 5: Add the restore helpers**

Insert these functions right before `class TreeExecutor(Generic[N]):`, after `_save_error`:

```python
def _lookup(
    registry: type[TaskRegistry] | type[HookRegistry], uuid: str, slot: str, name: str
) -> Callable[..., Any]:
    """The function registered as `name`, for slot `slot` of node `uuid`."""
    return registry.get(name)


def _restore_value(
    uuid: str, slot: str, data: Any, nodes: dict[str, Node], codec: Codec | None
) -> Any:
    """Decodes one saved value of slot `slot` of node `uuid`."""
    return decode(data, nodes=nodes, codec=codec)


def _restore_hook(
    uuid: str,
    slot: str,
    saved: HookState | None,
    nodes: dict[str, Node],
    codec: Codec | None,
) -> tuple[Callable[..., Any], dict[str, Any]] | None:
    """Rebuilds one `(callback, fixed_kwargs)` hook tuple of node `uuid`, or None."""
    if saved is None:
        return None
    callback = _lookup(HookRegistry, uuid, slot, saved.hook)
    kwargs = _restore_value(uuid, f"{slot}.kwargs", saved.kwargs, nodes, codec)
    return (callback, kwargs)


def _create_node(uuid: str, saved: NodeState) -> Node:
    """
    Pass 1 of `restore()`: a new Node with its task, timeout, status, run
    count, runtime and level. No kwargs, output or hooks yet.
    """
    coroutine = _lookup(TaskRegistry, uuid, "coroutine", saved.task)
    node = Node(coroutine=coroutine, uuid=uuid, timeout=saved.timeout)
    status = NodeStatus(saved.status)
    if status is NodeStatus.RUNNING:
        status = NodeStatus.READY  # ? REASON: a running node runs again from its start
    node.status = status
    node.runs = saved.runs
    node.metadata = Metadata(runtime=saved.runtime, level=saved.level)
    if status is NodeStatus.DONE:
        node._event.set()
    return node


def _fill_node(
    node: Node, saved: NodeState, nodes: dict[str, Node], codec: Codec | None
) -> None:
    """
    Pass 2 of `restore()`: decodes the kwargs, the output and the hooks of
    `node`, in that order. Every node in `nodes` already exists.
    """
    uuid = node.uuid
    node.kwargs = _restore_value(uuid, "kwargs", saved.kwargs, nodes, codec)
    output = _restore_value(uuid, "output", saved.output, nodes, codec)
    if inspect.isasyncgenfunction(node.coroutine):
        node._aggregated_output = output
        node._output = output[-1] if output else None
    else:
        node._output = output
    for slot in _NODE_HOOK_SLOTS:
        hook = _restore_hook(uuid, slot, getattr(saved, slot), nodes, codec)
        setattr(node, slot, hook)


def _wire_edge(edge: EdgeState, nodes: dict[str, Node], codec: Codec | None) -> None:
    """
    Adds one saved edge directly, as `connect()` would leave it, but runs no
    hook, changes no level and checks no forward parameter.
    """
    parent = nodes[edge.parent]
    child = nodes[edge.child]
    hook = None
    if edge.forward is not None:
        slot = f"on_before_forward[{edge.child!r}]"
        hook = _restore_hook(edge.parent, slot, edge.on_before_forward, nodes, codec)
    parent.children.append(child)
    child._add_event(parent._event)
    if edge.forward is not None:
        parent._forward_map[child.uuid] = (edge.forward, hook)
```

- [ ] **Step 6: Add the `restore()` classmethod**

Insert this method in `class TreeExecutor`, right after `snapshot()` ends (after its `return RunState(...)`) and before `def __branch_depth_first_search`:

<!-- fmt:off -->
```python
    @classmethod
    def restore(
        cls,
        state: RunState,
        *,
        codec: Codec | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> "TreeExecutor":
        """
        Builds a new executor that holds the run saved in `state`: the same
        nodes, edges, forward targets, hooks, errors, event log and status.
        Runs no node and no hook, never calls the clock, and changes neither
        `state` nor the registries. The new executor shares no mutable object
        with `state`.

        Task and hook names are looked up in `TaskRegistry` and
        `HookRegistry`. `codec` decodes `{"$codec": ...}` values; it is not
        stored. `clock` becomes the new executor's clock. A node saved as
        `running` is restored as `ready`. Each saved error becomes a
        `RestoredError`.

        Raises:
            ValueError: a root or an edge end is not in `state.nodes`.
            UnregisteredTaskError: a task or hook name is not registered.
            UnserializableValueError: a value cannot be decoded; `node` and
                `slot` say where it is.
        """
        nodes: dict[str, Node] = {}
        for uuid, saved in state.nodes.items():
            nodes[uuid] = _create_node(uuid, saved)
        for uuid, saved in state.nodes.items():
            _fill_node(nodes[uuid], saved, nodes, codec)
        for edge in state.edges:
            _wire_edge(edge, nodes, codec)
        executor = cls(
            uuid=state.run_id,
            description=state.description,
            roots=[nodes[uuid] for uuid in state.roots],
            clock=clock,
        )
        executor._status = RunStatus(state.status)
        for saved_error in state.errors:
            error = RestoredError(
                saved_error.message,
                error_type=saved_error.type,
                traceback=saved_error.traceback,
            )
            executor._errors.append(error)
            if saved_error.node is not None:
                executor._error_nodes.append((error, saved_error.node))
        executor._events = [
            replace(event, data=copy.deepcopy(event.data)) for event in state.events
        ]
        executor._terminal_logged = any(
            event.type in _TERMINAL_EVENTS for event in executor._events
        )
        return executor
```
<!-- fmt:on -->

- [ ] **Step 7: Run the tests to verify they pass**

Run: `timeout 120 uv run pytest -q tests/test_restore.py`
Expected: PASS (21 tests).

- [ ] **Step 8: Run all gates**

Run: `timeout 300 uv run pytest -q tests/ && uv run ruff check . && uv run ruff format --check .`
Expected: all tests pass, `All checks passed!`, all files formatted.

- [ ] **Step 9: Commit**

```bash
git add grafo/executor.py tests/test_restore.py
git commit -m "feat: add TreeExecutor.restore() rebuilding nodes, edges, hooks, errors and events"
```

---

### Task 3: `restore()` failures name the node and the slot

**Files:**
- Modify: `grafo/executor.py` — `_lookup`, `_restore_value`, `_fill_node` (yielding-output check), new `_check_structure`, first line of `restore()`'s body
- Modify: `tests/test_restore.py` — the `from grafo import (...)` block; append tests

**Interfaces:**
- Consumes (from Task 2): `_lookup(registry, uuid, slot, name)`, `_restore_value(uuid, slot, data, nodes, codec)`, `_fill_node(node, saved, nodes, codec)`, `TreeExecutor.restore(state, *, codec=None, clock=None)`; test helpers `START`, `saved_node`, `registered_task`, `registered_hook`.
  From the codebase: `UnserializableValueError(message, *, path, node=None, slot=None)`; `UnregisteredTaskError(message)` (message only; this card adds no attributes).
- Produces: `_check_structure(state: RunState) -> None` (raises `ValueError`); the same signatures as Task 2, now raising the wrapped errors of R8.

- [ ] **Step 1: Widen the test imports**

In `tests/test_restore.py`, replace the `from grafo import (...)` block with:

```python
from grafo import (
    EdgeState,
    ErrorState,
    Event,
    HookRegistry,
    HookState,
    Node,
    NodeState,
    NodeStatus,
    RestoredError,
    RunState,
    RunStatus,
    TaskRegistry,
    TreeExecutor,
    UnregisteredTaskError,
    UnserializableValueError,
)
```

- [ ] **Step 2: Append the failing tests**

Append to the end of `tests/test_restore.py` (two blank lines before the first new line):

```python
# --- Failures (unit) ----------------------------------------------------------


def missing_task() -> RunState:
    """Node `a` names the task `missing`."""
    return RunState(
        run_id="r1",
        status=RunStatus.CREATED,
        saved_at=START,
        roots=["a"],
        nodes={"a": saved_node("missing")},
    )


def missing_node_hook() -> RunState:
    """Node `a` has an `on_after_run` hook named `missing`."""
    registered_task("t")
    return RunState(
        run_id="r1",
        status=RunStatus.CREATED,
        saved_at=START,
        roots=["a"],
        nodes={"a": saved_node(on_after_run=HookState(hook="missing"))},
    )


def missing_forward_hook() -> RunState:
    """The edge `a -> b` forwards through a hook named `missing`."""
    registered_task("t")
    return RunState(
        run_id="r1",
        status=RunStatus.CREATED,
        saved_at=START,
        roots=["a"],
        nodes={"a": saved_node(), "b": saved_node(level=1)},
        edges=[
            EdgeState(
                parent="a",
                child="b",
                forward="x",
                on_before_forward=HookState(hook="missing"),
            )
        ],
    )


@pytest.mark.parametrize(
    ("build", "slot"),
    [
        (missing_task, "coroutine"),
        (missing_node_hook, "on_after_run"),
        (missing_forward_hook, "on_before_forward['b']"),
    ],
    ids=["task", "node-hook", "forward-hook"],
)
def test_restore_unregistered_names(build, slot):
    state = build()

    with pytest.raises(UnregisteredTaskError) as info:
        TreeExecutor.restore(state)

    message = str(info.value)
    assert message.startswith(f"Cannot restore node 'a', {slot}: ")
    assert "'missing'" in message
    cause = info.value.__cause__
    assert isinstance(cause, UnregisteredTaskError)
    assert cause is not info.value
    assert message.endswith(str(cause))


class BrokenCodec:
    """A codec whose `decode` always raises."""

    def encode(self, value: Any) -> Any:
        return str(value)

    def decode(self, data: Any) -> Any:
        raise ValueError("bad payload")


@pytest.mark.parametrize(
    ("fields", "codec", "slot", "path"),
    [
        ({"kwargs": {"v": {"$codec": "1"}}}, None, "kwargs", "$['v']"),
        (
            {"on_after_run": HookState(hook="h", kwargs={"n": {"$node": "ghost"}})},
            None,
            "on_after_run.kwargs",
            "$['n']",
        ),
        ({"output": {"$codec": "x"}}, BrokenCodec(), "output", "$"),
    ],
    ids=["kwargs-no-codec", "hook-kwargs-unknown-node", "output-codec-raises"],
)
def test_restore_decode_errors_name_node_and_slot(fields, codec, slot, path):
    registered_task("t")
    registered_hook("h")
    state = RunState(
        run_id="r1",
        status=RunStatus.CREATED,
        saved_at=START,
        roots=["a"],
        nodes={"a": saved_node(**fields)},
    )

    with pytest.raises(UnserializableValueError) as info:
        TreeExecutor.restore(state, codec=codec)

    assert info.value.node == "a"
    assert info.value.slot == slot
    assert info.value.path == path
    cause = info.value.__cause__
    assert isinstance(cause, UnserializableValueError)
    assert cause.path == path
    assert str(info.value) == f"Cannot restore node 'a', {slot}: {cause}"


@pytest.mark.parametrize(
    ("roots", "edges", "message"),
    [
        (["ghost"], [], "Cannot restore run 'r1': root 'ghost' is not in nodes."),
        (
            ["a"],
            [EdgeState(parent="ghost", child="a")],
            "Cannot restore run 'r1': edge 0 from 'ghost' is not in nodes.",
        ),
        (
            ["a"],
            [EdgeState(parent="a", child="ghost")],
            "Cannot restore run 'r1': edge 0 to 'ghost' is not in nodes.",
        ),
    ],
    ids=["root", "edge-from", "edge-to"],
)
def test_restore_structure_errors(roots, edges, message):
    # `missing` is not registered: the structure check must run first.
    state = RunState(
        run_id="r1",
        status=RunStatus.CREATED,
        saved_at=START,
        roots=roots,
        nodes={"a": saved_node("missing")},
        edges=edges,
    )

    with pytest.raises(ValueError) as info:
        TreeExecutor.restore(state)

    assert str(info.value) == message


def test_restore_yielding_output_must_be_a_list():
    async def gen():
        yield 1

    TaskRegistry.register("gen", gen)

    def state_with_output(output: Any) -> RunState:
        return RunState(
            run_id="r1",
            status=RunStatus.CREATED,
            saved_at=START,
            roots=["y"],
            nodes={"y": saved_node("gen", output=output)},
        )

    with pytest.raises(UnserializableValueError) as info:
        TreeExecutor.restore(state_with_output(5))

    assert str(info.value) == (
        "Cannot restore node 'y', output: a yielding node's output must be a "
        "list, got 'int'."
    )
    assert info.value.node == "y"
    assert info.value.slot == "output"
    assert info.value.path == "$"

    restored = TreeExecutor.restore(state_with_output([]))

    y = restored.roots[0]
    assert y._aggregated_output == []
    assert y._output is None
```

- [ ] **Step 3: Run the tests to verify they fail**

Run: `timeout 120 uv run pytest -q tests/test_restore.py`
Expected: 10 FAIL — the unregistered-name tests with a bare `'missing' is not registered in the task registry` (no `Cannot restore node` prefix); the decode tests with `.node is None`; the structure tests with `UnregisteredTaskError` (no structure check yet, so the unregistered task `missing` is hit first); the yielding test with `TypeError: 'int' object is not subscriptable`. The 21 earlier tests pass.

- [ ] **Step 4: Wrap registry errors in `_lookup`**

Replace `_lookup` in `grafo/executor.py` with:

```python
def _lookup(
    registry: type[TaskRegistry] | type[HookRegistry], uuid: str, slot: str, name: str
) -> Callable[..., Any]:
    """
    The function registered as `name`, for slot `slot` of node `uuid`.
    Raises UnregisteredTaskError naming the node and the slot.
    """
    try:
        return registry.get(name)
    except UnregisteredTaskError as exc:
        raise UnregisteredTaskError(
            f"Cannot restore node {uuid!r}, {slot}: {exc}"
        ) from exc
```

- [ ] **Step 5: Wrap decode errors in `_restore_value`**

Replace `_restore_value` with:

```python
def _restore_value(
    uuid: str, slot: str, data: Any, nodes: dict[str, Node], codec: Codec | None
) -> Any:
    """
    Decodes one saved value of slot `slot` of node `uuid`.
    Raises UnserializableValueError naming the node and the slot.
    """
    try:
        return decode(data, nodes=nodes, codec=codec)
    except UnserializableValueError as exc:
        raise UnserializableValueError(
            f"Cannot restore node {uuid!r}, {slot}: {exc}",
            path=exc.path,
            node=uuid,
            slot=slot,
        ) from exc
```

- [ ] **Step 6: Check a yielding node's output in `_fill_node`**

Replace `_fill_node` with:

```python
def _fill_node(
    node: Node, saved: NodeState, nodes: dict[str, Node], codec: Codec | None
) -> None:
    """
    Pass 2 of `restore()`: decodes the kwargs, the output and the hooks of
    `node`, in that order. Every node in `nodes` already exists.
    """
    uuid = node.uuid
    node.kwargs = _restore_value(uuid, "kwargs", saved.kwargs, nodes, codec)
    output = _restore_value(uuid, "output", saved.output, nodes, codec)
    if inspect.isasyncgenfunction(node.coroutine):
        if not isinstance(output, list):
            raise UnserializableValueError(
                f"Cannot restore node {uuid!r}, output: a yielding node's output "
                f"must be a list, got {type(output).__name__!r}.",
                path="$",
                node=uuid,
                slot="output",
            )
        node._aggregated_output = output
        node._output = output[-1] if output else None
    else:
        node._output = output
    for slot in _NODE_HOOK_SLOTS:
        hook = _restore_hook(uuid, slot, getattr(saved, slot), nodes, codec)
        setattr(node, slot, hook)
```

- [ ] **Step 7: Add `_check_structure` and call it first**

Insert this function right before `def _create_node(`:

```python
def _check_structure(state: RunState) -> None:
    """
    Raises ValueError when a root, or an edge's `from` or `to`, is not a key
    of `state.nodes`. Checks the roots in order, then the edges in order.
    """
    for uuid in state.roots:
        if uuid not in state.nodes:
            raise ValueError(
                f"Cannot restore run {state.run_id!r}: root {uuid!r} is not in nodes."
            )
    for index, edge in enumerate(state.edges):
        for end, uuid in (("from", edge.parent), ("to", edge.child)):
            if uuid not in state.nodes:
                raise ValueError(
                    f"Cannot restore run {state.run_id!r}: edge {index} {end} "
                    f"{uuid!r} is not in nodes."
                )
```

In `TreeExecutor.restore()`, make `_check_structure(state)` the first statement of the body, so its start reads:

<!-- fmt:off -->
```python
        _check_structure(state)
        nodes: dict[str, Node] = {}
        for uuid, saved in state.nodes.items():
            nodes[uuid] = _create_node(uuid, saved)
```
<!-- fmt:on -->

- [ ] **Step 8: Run the tests to verify they pass**

Run: `timeout 120 uv run pytest -q tests/test_restore.py`
Expected: PASS (31 tests).

- [ ] **Step 9: Run all gates**

Run: `timeout 300 uv run pytest -q tests/ && uv run ruff check . && uv run ruff format --check .`
Expected: all tests pass (403 on this branch at the time of writing), `All checks passed!`, all files formatted.

- [ ] **Step 10: Commit**

```bash
git add grafo/executor.py tests/test_restore.py
git commit -m "feat: name the node and slot when restore() cannot rebuild a node"
```

---

## Self-review against the spec

| Spec item | Where |
|---|---|
| R1 classmethod, sync, keyword-only `codec` / `clock`, `cls(...)`, codec not stored | Task 2 `restore()`; T15 (`MyExecutor`, positional `None` → `TypeError`) |
| R2 `RestoredError`, export, sorted `__all__` | Task 1; T1 |
| R3 no hook, no coroutine, no clock, no event; state unchanged; nothing shared; registries only read | Task 2; T6, T7 (both directions), T4 (registries read) |
| R4 order: structure, pass 1, pass 2, edges, executor; `$node` to any node | Tasks 2-3; T12 (structure check before task lookup), T14 (referrer before referent, self-reference) |
| R5 pass 1: task lookup, `timeout`, status (RUNNING → READY), runs, saved level/runtime, `_event` set iff DONE | Task 2 `_create_node`; T3, T8, T9, T10, T14, `test_restore_keeps_timeout` |
| R6 pass 2: kwargs, output (plain / yielding), hooks; Node identity | Task 2 `_fill_node`, `_restore_hook`; T3, T13 (empty list), `test_restore_yielding_output_through_codec`, `test_restore_hook_with_empty_kwargs` |
| R7 edges wired directly, forward map, duplicate edges, no level change, hook ignored without forward | Task 2 `_wire_edge`; T3, T4, T14 |
| R8 all six error rows | Task 3; T5, T11, T12, T13 |
| R9 `RestoredError` per `ErrorState`, error nodes (also not in `nodes`), `snapshot()` branch, events copied | Task 1 `_save_error`; Task 2 `restore()`; T8, T16, T17, T3 (`events`) |
| R10 executor attributes, `_terminal_logged`, empty queue / results, unreferenced-by-edge node | Task 2; T3 (`z`), T9, T15, `test_restore_terminal_flag` |
| R11 round trip (finished, failed, mid-run, never-run, cycles, diamonds, self-reference, yielding, `$node`-only node) | T2, T4, T8, T9, T14, T15, `test_round_trip_diamond` (extra, Task 2) |
| C8 JSON round trip and cleared-and-refilled registries | T2 / T8 / T9 (`roundtrip`), T4 |
| C9 no dependency, suite unchanged | Global Constraints; gates in every task |

Placeholder scan: no "TBD", "TODO", "similar to", or code steps without code. Type consistency: `_lookup`, `_restore_value`, `_restore_hook`, `_create_node`, `_fill_node`, `_wire_edge`, `_check_structure`, `_save_error`, `_TERMINAL_EVENTS` and the test helpers have the same names and signatures in every task that uses them. Review Focus: the five lines above each have a test in Task 2.
<!-- task-pipeline: validated -->
