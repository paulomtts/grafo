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
