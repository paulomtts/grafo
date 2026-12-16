# Spec: `RunState` and `NodeState` with `to_dict` / `from_dict` and `summary()`

- **Card:** 6435e02b — "feat: RunState and NodeState with to_dict/from_dict and summary"
- **Parent card:** 1eefd143 — "Snapshot, restore and resume"
- **Milestone:** e0ae835d — "Durable runs: pause, resume and serializable runs"
- **Blocked by:** nothing. Builds on the done cards 7134fe25 (`Event`, event log) and 0ca09f7d (value encoding).
- **Date:** 2026-12-16
- **Kind:** new feature, additive. Pure data in `grafo/state.py`; no executor wiring.

## Sources and inherited constraints

There is no parent spec file in the repository. The parent design lives in the
milestone and parent card descriptions and in the owner's design page "Grafo
durable runs" (Draft 12, 2026-12-16,
`https://claude.ai/artifact/JSsHDZZ8FP4Jr6CfanEY86`). Line numbers for the
design page refer to its saved HTML copy (545 lines), the same copy that
`feat-value-encoding-0ca09f7d.md` and `feat-task-and-hook-a3d85321.md` cite.

| # | Constraint | Source |
|---|---|---|
| C1 | The saved run is plain JSON with `"schema": "grafo.run/1"`, `run_id`, `description`, `status`, `saved_at`, `roots`, `nodes` (by uuid: `task`, `status`, `runs`, `level`, `timeout`, `kwargs`, `output`, `runtime`, `hooks`), `edges` (`from`, `to`, `forward`, `on_before_forward`), `errors`, `events`. A hook is saved as `{"hook": <registered name>, "kwargs": <encoded fixed kwargs>}`. | Design page card C sample (line 405); note 3 (line 410) |
| C2 | Each object has its own `to_dict` / `from_dict` pair (the pygents shape); Grafo adds a `schema` field so later versions can read old runs. | Design page card C note 1 (line 408); pygents note (line 189) |
| C3 | A node's output is `_output`, or `_aggregated_output` for a yielding node. | Design page card C note 2 (line 409); card text "output (or aggregated output)" |
| C4 | Errors are saved as `{node, type, message, traceback}`, not as exception objects. | Design page card C note 5 (line 413); card text |
| C5 | Run stats come from the event log only; nothing else stores times. `summary()` returns status, started_at, pauses `[{paused_at, resumed_at, by}]`, running_seconds, paused_seconds, per-node `{runs, runtime, last_started_at, last_finished_at}`, and counts by status. A paused run with no `resumed` event counts its paused time up to now. | Design page **D15** (line 244); card C note 6 (line 414); card text |
| C6 | Event entries have `seq`, `at` (UTC datetime), `type`, optional `node` and `data`. Types: `run_started`, `node_started`, `node_finished`, `node_failed`, `pause_requested` (with `by`: `host` or a node uuid), `paused`, `resumed`, `completed`, `failed`, `cancelled`. | Design page **D15** (line 244); `Event` in `grafo/state.py:57-71`; `feat-append-only-event-7134fe25.md` R1 (lines 25-41), R3 (lines 51-81) |
| C7 | `pause_requested` carries `data == {"by": "host"}` from `ex.pause()` and `{"by": <node uuid>}` from `raise Pause`. | Sibling cards 154e564e and e62ad122 (descriptions) |
| C8 | Times are UTC; Grafo converts every time to UTC before storing it and rejects a naive datetime. | Design page **D16** (line 221); bafb2eb7 card text "Times are UTC" |
| C9 | A run can be saved at any time; a node that is still running is saved as ready (that conversion is `snapshot()`'s job). | Design page **D7** (line 213); parent card 1eefd143 decisions |
| C10 | Readiness from the graph and the log (D20) belongs to card 75f62d6f. | Design page **D20** (line 236); sibling card 75f62d6f |
| C11 | No new runtime dependency (`dependencies = []`). | Milestone and parent card "Rules for every card" |
| C12 | The API only grows; code that uses none of the new features behaves exactly as on 0.3.7. | Same |
| C13 | Python >= 3.10. | Same; `pyproject.toml` |
| C14 | Export every new public name from `grafo/__init__.py`. | Same |

**Conflicts and how this spec resolves them.**

- The exploration notes suggested a hook dict `{"name": ..., "kwargs": ...}`. The design page sample (line 405) uses `"hook"`. This spec follows the design page: `{"hook": ..., "kwargs": ...}`.
- The design page example for `summary()` (line 414) shows `"counts": {"done": 1, "ready": 1, "pending": 1}`, where `ready` comes from the D20 readiness rule. The card says `summary()` derives from the events only, and D20 belongs to card 75f62d6f (C10). This spec follows the card: node status in `summary()` comes from the events (R9), so a node that never started counts as `pending`, not `ready`. **Flagged for the card author** in the result note.

## Goal

A caller (and the later `snapshot()` / `restore()` / `resume()` cards) has one
data type, `RunState`, that holds a whole saved run, turns into JSON-safe
`dict`s with `to_dict()`, is built back with `RunState.from_dict()`, and can
compute run statistics with `summary()` from its event log alone. Nothing in
this card creates a `RunState` from an executor.

## Required behavior

### R1: public names

`grafo/state.py` defines these new dataclasses. Each is
`@dataclass(frozen=True, slots=True, kw_only=True)` (`kw_only` exists from
Python 3.10, C13): assigning a field raises `dataclasses.FrozenInstanceError`,
passing a field positionally raises `TypeError`, and two instances with equal
fields compare equal.

| Class | Holds |
|---|---|
| `HookState` | one hook: registered name and encoded fixed kwargs |
| `EdgeState` | one parent → child edge |
| `ErrorState` | one recorded error |
| `NodeState` | one node |
| `RunState` | the whole run |

`grafo/errors.py` defines `UnsupportedSchemaError(ValueError)` (R7).

All six names are importable from `grafo`, are the same objects as in their
modules (`grafo.RunState is grafo.state.RunState`), and are in
`grafo.__all__`, which stays sorted (`grafo.__all__ == sorted(grafo.__all__)`,
C14). `Event`, `RunStatus` and `NodeStatus` do not change. No new dependency:
only `copy`, `dataclasses`, `datetime`, `enum`, `typing` (C11).

The new classes hold only already-encoded data. `grafo/state.py` does not
import `grafo._internal.encoding`, and `to_dict()` does not encode or check
the values in `kwargs`, `output` or hook `kwargs`: producing JSON-safe values
there is the job of `snapshot()` (card d05b2713). A value that is not
JSON-safe passes through `to_dict()` unchanged and makes `json.dumps` fail.

### R2: fields

Fields in this order. "Default" means the field may be left out of the
constructor and out of the dict given to `from_dict()`. A field with no
default is required in both.

**`HookState`**

| Field | Type | Default | Dict key |
|---|---|---|---|
| `hook` | `str` | required | `"hook"` |
| `kwargs` | `dict[str, Any]` | `{}` (new dict each time) | `"kwargs"` |

**`EdgeState`**

| Field | Type | Default | Dict key |
|---|---|---|---|
| `parent` | `str` (parent uuid) | required | `"from"` |
| `child` | `str` (child uuid) | required | `"to"` |
| `forward` | `str \| None` (the child parameter the parent's output is forwarded into) | `None` | `"forward"` |
| `on_before_forward` | `HookState \| None` | `None` | `"on_before_forward"` |

The dict keys are `from` / `to` (C1); the Python names are `parent` / `child`
because `from` is a keyword.

**`ErrorState`**

| Field | Type | Default | Dict key |
|---|---|---|---|
| `node` | `str \| None` (failing node's uuid; `None` for an error not raised by a node, e.g. a clock error) | `None` | `"node"` |
| `type` | `str` (exception class name) | required | `"type"` |
| `message` | `str` | required | `"message"` |
| `traceback` | `str` | `""` | `"traceback"` |

**`NodeState`**

| Field | Type | Default | Dict key |
|---|---|---|---|
| `task` | `str` (registered task name) | required | `"task"` |
| `status` | `NodeStatus` | required | `"status"` (the `.value`) |
| `runs` | `int` | required | `"runs"` |
| `level` | `int` | required | `"level"` |
| `timeout` | `float \| None` | `None` | `"timeout"` |
| `kwargs` | `dict[str, Any]` (encoded) | `{}` | `"kwargs"` |
| `output` | `Any` (encoded `_output`, or the encoded `_aggregated_output` list for a yielding node, C3) | `None` | `"output"` |
| `runtime` | `float` | `0.0` | `"runtime"` |
| `on_connect` | `HookState \| None` | `None` | `"hooks"["on_connect"]` |
| `on_disconnect` | `HookState \| None` | `None` | `"hooks"["on_disconnect"]` |
| `on_before_run` | `HookState \| None` | `None` | `"hooks"["on_before_run"]` |
| `on_after_run` | `HookState \| None` | `None` | `"hooks"["on_after_run"]` |

The node's uuid is not a field: it is the key in `RunState.nodes`.

**`RunState`**

| Field | Type | Default | Dict key |
|---|---|---|---|
| `run_id` | `str` | required | `"run_id"` |
| `status` | `RunStatus` | required | `"status"` (the `.value`) |
| `saved_at` | `datetime` (aware) | required | `"saved_at"` |
| `description` | `str` | `""` | `"description"` |
| `roots` | `list[str]` (uuids) | `[]` | `"roots"` |
| `nodes` | `dict[str, NodeState]` (uuid → node) | `{}` | `"nodes"` |
| `edges` | `list[EdgeState]` | `[]` | `"edges"` |
| `errors` | `list[ErrorState]` | `[]` | `"errors"` |
| `events` | `list[Event]` | `[]` | `"events"` |

`RunState.SCHEMA` is a class-level constant equal to `"grafo.run/1"` (not a
dataclass field). Mutable defaults use `field(default_factory=...)`, so two
instances never share a default list or dict.

The constructors do not validate or convert values (an `int` `timeout` stays
an `int`; a string status stays a string). Conversion happens in
`from_dict()`.

### R3: time format

- Every time written by `to_dict()` (`saved_at`, each event's `at`) and by
  `summary()` is an ISO 8601 string in UTC with a `Z` suffix, made as
  `value.astimezone(timezone.utc).isoformat()` with the trailing `+00:00`
  replaced by `Z`. Examples: `datetime(2026, 1, 2, 3, 4, 5, tzinfo=utc)` →
  `"2026-01-02T03:04:05Z"`; with 20 ms → `"2026-01-02T03:04:05.020000Z"`;
  an aware time with offset `+05:00` is converted to its UTC instant first.
- A naive `datetime` in `saved_at` or in an event's `at` makes `to_dict()`
  raise `ValueError` whose message names the field (`saved_at`, or
  `events[i].at` with the index).
- `from_dict()` reads times written with `Z`, or with any `±HH:MM` offset,
  with or without fractional seconds (milliseconds such as `.020` are
  accepted), and returns an aware `datetime` whose `tzinfo is timezone.utc`,
  denoting the same instant. It must work on Python 3.10, whose
  `datetime.fromisoformat` does not accept `Z` (replace a trailing `Z` with
  `+00:00` before parsing). A string with no offset, or one that is not an
  ISO time, raises `ValueError`; a non-string raises `TypeError` or
  `ValueError`.

### R4: `to_dict()`

Every class in R1 and `Event` has `to_dict(self) -> dict[str, Any]`.

- Every key of the class's R2 table is always written, `None` as `None`.
  Exceptions: `NodeState.to_dict()` writes a `"hooks"` dict that holds only
  the hooks that are set (an empty dict when none are); `RunState.to_dict()`
  writes `"schema": "grafo.run/1"` first.
- Key order in `RunState.to_dict()`: `schema, run_id, description, status,
  saved_at, roots, nodes, edges, errors, events`. In `NodeState.to_dict()`:
  `task, status, runs, level, timeout, kwargs, output, runtime, hooks`, and
  inside `hooks` the order `on_connect, on_disconnect, on_before_run,
  on_after_run`. `EdgeState`: `from, to, forward, on_before_forward`.
  `ErrorState`: `node, type, message, traceback`. `HookState`: `hook,
  kwargs`. `Event`: `seq, at, type, node, data`. `nodes`, `edges`, `errors`,
  `events` and `roots` keep their order.
- Enums are written as their `.value` string; times as R3.
- The result shares no mutable object with the state: lists and dicts are new,
  and `kwargs`, `output`, hook `kwargs` and event `data` are deep copies. So
  changing the returned dict never changes the state, and changing the state's
  containers afterwards never changes a dict already returned.
- If every `kwargs` / `output` / hook `kwargs` / event `data` value is JSON
  data, `json.dumps(state.to_dict(), allow_nan=False)` succeeds.
- `Event.to_dict()` is new on the existing `Event` class (additive, C12).

### R5: `from_dict()`

Every class in R1 and `Event` has a classmethod `from_dict(data)` that
returns an instance equal to the one that produced `data`:

`X.from_dict(json.loads(json.dumps(x.to_dict()))) == x` for every `x` whose
times are UTC and whose values are JSON data (tuples are not JSON data; a
tuple comes back as a list).

- `data` must be a `Mapping`, else `TypeError`. For `RunState`, this mapping
  check comes first, then the schema check (R6), then everything else.
- A key with no default (R2) that is missing raises `KeyError` naming the
  key. A key with a default may be missing; the default is used. Unknown
  extra keys are ignored.
- `status` is converted with `RunStatus(value)` / `NodeStatus(value)`; an
  unknown value raises `ValueError`.
- `NodeState`: `"hooks"` may be missing or `None` (no hooks). A key in
  `"hooks"` other than the four hook names raises `ValueError` naming the
  key. A hook value of `None` means that hook is not set.
- `EdgeState.on_before_forward`: `None` or a hook dict.
- Times are parsed as R3.
- The returned instance shares no mutable object with `data`: `kwargs`,
  `output`, hook `kwargs`, event `data` and all lists and dicts are deep
  copies. Changing `data` after the call does not change the instance.
- `from_dict()` does not decode `$node` / `$codec` markers: that is
  `restore()`'s job (card aac08319) with `grafo._internal.encoding.decode`.

### R6: schema check

`RunState.from_dict(data)` reads `data["schema"]` before any other key. If
the key is missing, or its value is anything other than the exact string
`"grafo.run/1"` (another version such as `"grafo.run/2"`, `""`, `None`, a
number), it raises `UnsupportedSchemaError` and reads nothing else. So
`RunState.from_dict({"schema": "grafo.run/2"})` raises
`UnsupportedSchemaError`, not `KeyError`.

### R7: `UnsupportedSchemaError`

- Defined in `grafo/errors.py`, subclass of `ValueError` (so `except
  ValueError` catches it), with a docstring like the other errors there.
- Constructor `UnsupportedSchemaError(message: str, *, schema: Any)`; the
  attribute `schema` holds the value found (`None` when the key was missing).
- Message names the found value with `repr()` and the supported one, for
  example: `Unsupported run schema 'grafo.run/2'; expected 'grafo.run/1'.`
  When the key is missing: `Missing run schema; expected 'grafo.run/1'.`

### R8: `summary(now=None)`

`RunState.summary(self, now: datetime | None = None) -> dict[str, Any]`.

It reads only `self.events` and the keys of `self.nodes`. It never reads
`status`, `runs`, `runtime` or any other stored field of `RunState` or
`NodeState` (C5). It does not change the state. The result is a new plain dict
that `json.dumps(..., allow_nan=False)` accepts; times are R3 strings and
durations are `float` seconds.

**`now`**: the time that open intervals count up to. `None` means
`datetime.now(timezone.utc)`, read once per call. An aware `now` in any
time zone is accepted. A naive `now` raises `ValueError`.

**Event order**: events are processed in list order (which is `seq` order for
a log from the executor). Event types not listed below are ignored, so a
future type does not break `summary()`. Node events with `node is None` are
ignored.

**Run status** (`"status"`): the `.value` from the last run-level event:

| Event | Run status after it |
|---|---|
| (no run-level event) | `"created"` |
| `run_started` | `"running"` |
| `pause_requested` | `"pausing"` |
| `paused` | `"paused"` |
| `resumed` | `"running"` |
| `completed` / `failed` / `cancelled` | that type |

**`started_at`**: the `at` of the first `run_started` event, or `None`.

**Running time.** A running interval opens at `run_started` or `resumed` (when
none is open) and closes at the next `paused`, `completed`, `failed` or
`cancelled`. An interval still open after the last event closes at `now`.
`running_seconds` is the sum of the interval lengths. Time between a terminal
event and a later `resumed` (a FAILED run resumed, card 75f62d6f) counts as
neither running nor paused.

**Pauses.** A `paused` event opens a pause (when none is open; a second
`paused` while one is open is ignored). The next `resumed` closes it. Each
pause becomes one entry of `"pauses"`, in order:

- `paused_at`: the `paused` event's `at`.
- `resumed_at`: the closing `resumed` event's `at`, or `None` while open.
- `by`: `data["by"]` of the latest `pause_requested` event after the previous
  pause opened (or after the start of the log) and before this `paused`
  event; `None` if there is no such event or its `data` has no `"by"` (C7).

`paused_seconds` is the sum of pause lengths; an open pause counts up to
`now` (C5). A `resumed` with no open pause adds no entry.

**Clamping.** Each interval length (running or paused) is
`max(0.0, (end - start).total_seconds())`, so a `now` before an open
interval's start, or a clock that went backwards, never gives a negative
number.

**Per node** (`"nodes"`): one entry per uuid in `self.nodes` (in that order),
then one per uuid that appears only in events (in order of first appearance):

| Key | Value |
|---|---|
| `runs` | number of `node_started` events for the node |
| `runtime` | sum of `data["runtime"]` over its `node_finished` events (a missing `data` or key counts 0.0); `0.0` when none. This is total runtime across runs, not the last run's. |
| `last_started_at` | `at` of its last `node_started`, or `None` |
| `last_finished_at` | `at` of its last `node_finished` **or** `node_failed` (the last time a run of it ended), or `None` |

**Counts** (`"counts"`): a dict with every `NodeStatus` value as a key, in
enum order (`pending, ready, running, done, failed`), mapping to the number of
nodes in `"nodes"` with that derived status (zeros included). A node's derived
status comes from its last node event:

| Last node event | Derived status |
|---|---|
| none | `pending` |
| `node_finished` | `done` |
| `node_failed` | `failed` |
| `node_started`, and the run status is `running` or `pausing` | `running` |
| `node_started`, and the run status is anything else | `ready` (its run was cut off; it runs again, C9, D13) |

**Shape** (key order as listed):

<!-- fmt:off -->
```python
{
    "status": "paused",
    "started_at": "2026-01-02T03:04:05Z",
    "pauses": [{"paused_at": "...Z", "resumed_at": None, "by": "host"}],
    "running_seconds": 3.0,
    "paused_seconds": 30.0,
    "nodes": {"a": {"runs": 1, "runtime": 0.5, "last_started_at": "...Z", "last_finished_at": "...Z"}},
    "counts": {"pending": 0, "ready": 0, "running": 0, "done": 1, "failed": 0},
}
```

### Error paths (summary)

| Condition | Result |
|---|---|
| `RunState.from_dict` with schema missing / not `"grafo.run/1"` | `UnsupportedSchemaError` (a `ValueError`), `.schema` = found value or `None`; no other key read |
| `from_dict` given a non-mapping | `TypeError` |
| Required key missing | `KeyError` |
| Unknown run or node status string | `ValueError` |
| Unknown key inside `"hooks"` | `ValueError` naming it |
| Time string without offset, or not ISO | `ValueError` |
| Naive `saved_at` / event `at` in `to_dict()` | `ValueError` naming the field |
| Naive `now` in `summary()` | `ValueError` |
| Non-JSON value in `kwargs` / `output` | passes through `to_dict()`; `json.dumps` raises (not this card's check) |
| Assigning a field | `FrozenInstanceError` |
| Positional constructor argument | `TypeError` |

## Tests

One new file, `tests/test_run_state.py`, with a module docstring. Import style
`from grafo import ...` plus `import grafo`, `import grafo.state`,
`import grafo.errors`. Shared constants: `START = datetime(2026, 1, 2, 3, 4, 5,
tzinfo=timezone.utc)` and `def t(s: float) -> datetime: return START +
timedelta(seconds=s)` for hand-built events. A helper `ev(seq, s, type,
node=None, data=None) -> Event` builds `Event(seq, t(s), type, node, data)`.
A fixture-free builder `full_state() -> RunState` makes the state used by T3-T6:
two roots, three nodes (one plain with `output=5`, one yielding with
`output=[1, 2]`, one `pending` with `output=None`), every hook slot set on
one node and none on another, hook kwargs holding `{"$node": "a"}`, an edge
with `forward="x"` and an `on_before_forward` hook and one with neither, an
`ErrorState` with a node and one with `node=None`, and events covering
`node_finished` data and `pause_requested` data.

**Tier: unit, for every test.** The card is pure data: no event loop, no
executor, no file or process boundary. `json.dumps` / `json.loads` run in
memory, so the JSON round trip is still a unit test. No higher tier applies;
the executor-level round trip (snapshot → JSON → restore) belongs to card
aac08319.

| # | Test | Proves |
|---|---|---|
| T1 | `test_new_names_exported` | R1/C14: `HookState, EdgeState, ErrorState, NodeState, RunState, UnsupportedSchemaError` are in `grafo.__all__`, are the module objects, `__all__` is sorted; `issubclass(UnsupportedSchemaError, ValueError)`. |
| T2 | `test_dataclasses_frozen_and_keyword_only` | R1: for each class, assigning a field raises `FrozenInstanceError`; a positional argument raises `TypeError`; `dataclasses.fields(NodeState)` order matches R2; `RunState.SCHEMA == "grafo.run/1"` and `"SCHEMA"` is not a dataclass field; two default `RunState`s do not share their `roots` list. |
| T3 | `test_to_dict_exact_shape` | R2/R3/R4/C1: `full_state().to_dict()` equals a dict literal written out in the test, including `schema` first, `from`/`to` edge keys, `hooks` holding only set hooks (`{}` for the node with none), `status` strings, `Z` times, `None` values written; `list(d)` and `list(d["nodes"]["a"])` equal the R4 key orders. |
| T4 | `test_json_round_trip` | Card test "json round trip", R5: `RunState.from_dict(json.loads(json.dumps(full_state().to_dict(), allow_nan=False))) == full_state()`; event `at` values come back with `tzinfo is timezone.utc`; `status` fields are enum members (`is RunStatus.PAUSED`). Also each of `HookState`, `EdgeState`, `ErrorState`, `NodeState`, `Event` round trips on its own. |
| T5 | `test_round_trip_minimal_state` | R2 defaults: `RunState(run_id="r", status=RunStatus.CREATED, saved_at=START)` round trips; its dict has `description == ""` and empty `roots/nodes/edges/errors/events`. |
| T6 | `test_to_dict_and_from_dict_copy` | R4/R5: mutating the returned dict (a node's `kwargs`, an event's `data`, the `roots` list) leaves `full_state()`-equal state unchanged; mutating the input dict after `from_dict` leaves the built state unchanged. |
| T7 | `test_from_dict_rejects_unknown_schema` (parametrized: `"grafo.run/2"`, `""`, `None`, `1`, missing) | R6/R7: raises `UnsupportedSchemaError` (also caught as `ValueError`); `.schema` is the found value (`None` for missing); message contains `'grafo.run/1'`; with input `{"schema": "grafo.run/2"}` alone, the error is `UnsupportedSchemaError`, not `KeyError`. |
| T8 | `test_from_dict_rejects_non_mapping` | R5: `RunState.from_dict([])` raises `TypeError`. |
| T9 | `test_from_dict_bad_values` (parametrized) | R5 error rows: missing `run_id` → `KeyError`; status `"sleeping"` → `ValueError`; node status `"waiting"` → `ValueError`; `"hooks": {"on_finish": ...}` → `ValueError` mentioning `on_finish`; `saved_at` `"2026-01-02T03:04:05"` (no offset) → `ValueError`; `saved_at` `"yesterday"` → `ValueError`. |
| T10 | `test_from_dict_accepts_design_sample` | C1/R3/R5 defaults: a hand-written dict literal in the test file (the design page is not in the repository, so the test must not depend on it), shaped like the design page's card C sample: `"schema": "grafo.run/1"`, `"Z"` millisecond times (e.g. `"2026-12-16T09:00:01.141Z"`), events without `node`/`data`, nodes without `timeout`/`output`/`runtime`/`hooks`, one node `router` with `hooks: {"on_after_run": {"hook": "route", "kwargs": {"x": {"$node": "ok"}}}}`, and a node `ok`; it parses; `ok` has `timeout is None`, `output is None`, `runtime == 0.0`, no hooks; `router.on_after_run == HookState(hook="route", kwargs={...$node...})`; event 3 `at == datetime(2026, 12, 16, 9, 0, 1, 141000, tzinfo=timezone.utc)`. |
| T11 | `test_time_format` | R3: `saved_at` with offset `+05:00` is written as the UTC instant with `Z`; whole seconds have no fraction; a naive `saved_at` → `to_dict()` raises `ValueError` mentioning `saved_at`; a naive event `at` → `ValueError` mentioning `events[0].at`; `"2026-01-02T08:04:05+05:00"` reads back as `START`. |
| T12 | `test_summary_empty_log` | R8: no events, nodes `a`, `b` → status `"created"`, `started_at None`, `pauses == []`, both seconds `0.0`, each node `{runs: 0, runtime: 0.0, last_started_at: None, last_finished_at: None}`, counts `pending: 2`, others 0. |
| T13 | `test_summary_completed_run_exact` | R8: chain `a → b`, events at seconds 0..5 ending `completed`: the whole summary equals a literal dict (running_seconds `5.0`, paused `0.0`, both nodes `done`, runtimes from `node_finished` data, R3 strings); `json.dumps(summary, allow_nan=False)` works. |
| T14 | `test_summary_open_pause` | Card test "open pause", C5: `run_started@0, node_started a@1, node_finished a@2, pause_requested{by: host}@3, paused@4`, `now=t(34)` → status `"paused"`, pauses `[{paused_at: t(4), resumed_at: None, by: "host"}]`, running_seconds `4.0`, paused_seconds `30.0`. |
| T15 | `test_summary_closed_pause_then_complete` | R8: pause by a node uuid (`by == "a"`) from 4 to 10, resumed, run completes at 12 → `resumed_at` set, paused `6.0`, running `6.0`, status `"completed"`; two pauses in one log come back as two entries in order, each with its own `by`. |
| T16 | `test_summary_paused_without_request_has_no_by` | R8: `paused` with no preceding `pause_requested` → `by is None`; a `pause_requested` with `data=None` → `by is None`. |
| T17 | `test_summary_failed_then_resumed` | R8: `run_started@0, failed@2, resumed@10, completed@13` → no pause entries, running `5.0`, paused `0.0`, status `"completed"`. |
| T18 | `test_summary_running_counts_to_now` | R8: no terminal event, `now=t(9)` → running `9.0`; a node whose last event is `node_started` counts as `running`; with a `pause_requested` last, still `running` (status `"pausing"`). |
| T19 | `test_summary_cut_off_node_is_ready` | R8 counts: run paused (or failed) while node `b` has `node_started` and no end → `b` counts `ready`. |
| T20 | `test_summary_per_node_cycle_and_failure` | R8 per node: node `a` started twice and finished twice (runtimes 0.5, 0.25) → runs 2, runtime `0.75`, last times from the second run; node `c` with `node_started` then `node_failed` → `last_finished_at` = the `node_failed` time, counts `failed: 1`. |
| T21 | `test_summary_ignores_stored_fields` | R8/C5: a node stored as `status=DONE, runs=5, runtime=9.0` with no events → `runs 0`, `runtime 0.0`, counted `pending`; a stored `RunState.status=COMPLETED` with an empty log → summary status `"created"`. |
| T22 | `test_summary_node_only_in_events` | R8: a `node_started`/`node_finished` for `z` not in `self.nodes` → `z` listed after the stored nodes. |
| T23 | `test_summary_now_default_and_validation` | R8 `now`: an open pause at `datetime.now(utc) - 10 s`; `before`/`after` read around `summary()`; `paused_seconds` lies in `[10, 10 + (after - before) + 1]`; naive `now` → `ValueError`; `now` with offset `+05:00` gives the same result as its UTC instant. |
| T24 | `test_summary_clamps_negative` | R8: open pause starting at `t(10)` with `now=t(5)` → `paused_seconds == 0.0`; events with decreasing `at` give no negative seconds. |
| T25 | `test_summary_cancelled_only_and_unknown_types` | R8: log `[cancelled]` → status `"cancelled"`, `started_at None`, zeros; an event of type `"checkpoint"` (unknown) between others changes nothing; `summary()` leaves `state.events` equal to a copy taken before. |

The whole existing suite must still pass without edits (C12).

Verification gates (run under `timeout`, e.g. `timeout 300 uv run pytest -q tests/`):
`uv run pytest -q tests/`, `uv run ruff check .`, `uv run ruff format --check .`.
No type checker is configured.

## Files

- Modify: `grafo/state.py` — the five dataclasses (R1, R2), `Event.to_dict` / `Event.from_dict` (R4, R5), module-private time helpers (R3), `RunState.summary` (R8); module docstring mentions the saved-run types.
- Modify: `grafo/errors.py` — `UnsupportedSchemaError` (R7).
- Modify: `grafo/__init__.py` — import and export the six new names, `__all__` sorted.
- Create: `tests/test_run_state.py` — T1-T25.

## Out of scope

- Building a `RunState` from an executor, encoding values, the "running node saved as ready" rule, `UnserializableNodeError`: card d05b2713 (`snapshot()`).
- Rebuilding an executor, decoding `$node` / `$codec`, task lookup: card aac08319 (`restore()`).
- Readiness from the graph and the log (D20), `resume()`, the `resumed` event emission: card 75f62d6f.
- Emitting `pause_requested` / `paused`; `pause()`, `Pause`: cards 154e564e, e62ad122.
- `on_checkpoint`, `validate()`: cards f2807659, 2b0cecf5.
- Reading older or newer schemas, migrations.
- Any executor stats API (parent card: "Run stats live in RunState only").
- API-reference and user-guide pages: card c37b1491 documents the finished feature.
- Any change to `Event`'s fields, `RunStatus`, `NodeStatus`, or the executor.

## Handoff to planner

Two tasks are enough; both edit `grafo/state.py`, so run them in order.

1. **Data and JSON:** the five dataclasses, `UnsupportedSchemaError`, `Event.to_dict/from_dict`, the time helpers, all `to_dict` / `from_dict`, the exports. Tests T1-T11.
2. **`summary()`:** R8. Tests T12-T25.

Keep `ruff format` off plan code snippets that are shown indented inside list
items (commit c4f86fb).

Review Focus candidates (input classes the tests above do not fully pin):

- An event list that is not in `seq` order (hand-edited JSON): `summary()` processes list order; it must not crash or sort.
- A `node_finished` whose `data["runtime"]` is an `int` (e.g. `0` from a hand-written file): runtime sum is still a number and the summary stays JSON-safe.
- A `RunState` whose `nodes` dict is empty but `roots` lists uuids: round trip keeps `roots` as given; `summary()` lists no nodes for roots without events.
- A `from_dict` input where `"hooks"` maps a valid hook name to `None`: treated as "not set", and `to_dict()` then omits that key.
- Deeply nested `kwargs` / `output` values (lists in dicts in lists): deep-copied both ways, so editing an inner list of the returned dict does not change the state.
