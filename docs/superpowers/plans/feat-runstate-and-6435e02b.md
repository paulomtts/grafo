# RunState and NodeState with to_dict / from_dict and summary() Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add the saved-run data types `RunState`, `NodeState`, `EdgeState`, `ErrorState`, `HookState` (plus `UnsupportedSchemaError`) to grafo, each with `to_dict()` / `from_dict()` for plain JSON data with `"schema": "grafo.run/1"`, and `RunState.summary()` that computes run statistics from the event log alone.

**Architecture:** Pure data in `grafo/state.py`: five frozen, slotted, keyword-only dataclasses that hold already-encoded values, module-private time helpers (`_format_time` / `_parse_time`, UTC with a `Z` suffix, Python 3.10-safe), and `Event.to_dict` / `Event.from_dict` added to the existing `Event`. `RunState.summary()` is one pass over `self.events` in list order that tracks the run status, open running and paused intervals, and per-node stats; it never reads stored status/runs/runtime fields. Nothing in the executor changes.

**Tech Stack:** Python >= 3.10 (stdlib only: `copy`, `collections.abc`, `dataclasses`, `datetime`, `enum`, `typing`), pytest, ruff 0.17, uv.

**Spec:** `docs/superpowers/specs/feat-runstate-and-6435e02b.md` (copied in full below, before the tasks).

## Global Constraints

- No new runtime dependency: `pyproject.toml` keeps `dependencies = []` (C11).
- The API only grows; code that uses none of the new features behaves exactly as on 0.3.7 (C12). The whole existing suite passes without edits.
- Python >= 3.10 (C13): `datetime.fromisoformat` on 3.10 does not accept `Z`, so replace a trailing `Z` with `+00:00` before parsing.
- Export every new public name from `grafo/__init__.py`; `grafo.__all__` stays sorted (C14).
- `Event`'s fields, `RunStatus`, `NodeStatus` and the executor do not change; `Event` only gains `to_dict` / `from_dict`.
- `grafo/state.py` does not import `grafo._internal.encoding`; `to_dict()` / `from_dict()` neither encode nor decode values (`$node` / `$codec` markers pass through).
- Saved-run schema string: `"grafo.run/1"`. Hook dicts are `{"hook": ..., "kwargs": ...}`. Edge dict keys are `from` / `to`.
- Times are written as `value.astimezone(timezone.utc).isoformat()` with the trailing `+00:00` replaced by `Z`; a naive datetime is rejected with `ValueError`.
- Gates (run under `timeout`): `timeout 300 uv run pytest -q tests/`, `uv run ruff check .`, `uv run ruff format --check .`. No type checker.
- Ruff here enables `UP035`: import `Mapping` from `collections.abc`, not `typing` (`collections.abc` is stdlib, so C11 holds). `ruff format --check .` also checks ```` ```python ```` blocks inside Markdown files; an indented method snippet in a Markdown file must be preceded by `<!-- fmt:off -->`.

## Review Focus

1. **An event list not in `seq` order** (hand-edited JSON). Expected: `summary()` processes list order, does not crash and does not sort or change `state.events`. Pinned by `test_summary_events_out_of_seq_order` (Task 2).
2. **A `node_finished` whose `data["runtime"]` is an `int`, or missing** (hand-written file). Expected: the runtime sum is a `float`, missing counts 0.0, and the summary stays JSON-safe. Pinned by `test_summary_int_runtime_and_missing_runtime` (Task 2).
3. **A `RunState` whose `nodes` is empty but `roots` lists uuids.** Expected: the round trip keeps `roots` as given; `summary()` lists no nodes and all counts are 0. Pinned by `test_roots_without_nodes_round_trip` (Task 1) and `test_summary_roots_without_nodes_lists_no_nodes` (Task 2).
4. **A `"hooks"` dict that maps a valid hook name to `None`, or `"hooks": None`.** Expected: that hook is not set, and `to_dict()` then leaves that key out of `"hooks"`. Pinned by `test_hook_set_to_none_is_not_set` (Task 1).
5. **Deeply nested `kwargs` / `output` / event `data` values** (lists in dicts in lists). Expected: deep-copied both ways, so editing an inner list of the returned dict (or of the input dict after `from_dict`) does not change the state. Pinned by `test_deeply_nested_values_are_copied_both_ways` (Task 1).

---

## The spec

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

---

## File structure

| File | Change | Responsibility |
|---|---|---|
| `grafo/errors.py` | Modify | add `from typing import Any` at the top and `UnsupportedSchemaError(ValueError)` at the end |
| `grafo/state.py` | Modify (Task 1 replaces the file; Task 2 inserts helpers and appends a method) | time helpers, `Event.to_dict/from_dict`, the five saved-run dataclasses, `RunState.summary()` |
| `grafo/__init__.py` | Modify | import and export the six new names, `__all__` sorted |
| `tests/test_run_state.py` | Create (Task 1), append (Task 2) | unit tests T1-T25 plus the Review Focus tests |
| `docs/superpowers/specs/feat-runstate-and-6435e02b.md` | Modify (one line) | add `<!-- fmt:off -->` before its `python` shape block so `ruff format --check .` passes on the committed spec |

Every test here is a unit test (pure data, no event loop, no executor, no I/O); the JSON round trip uses `json.dumps` / `json.loads` in memory.

---

### Task 1: Saved-run dataclasses, schema error, JSON round trip

**Files:**
- Create: `tests/test_run_state.py`
- Modify: `grafo/errors.py` (top of file and end of file)
- Modify: `grafo/state.py` (whole file replaced; `RunStatus`, `NodeStatus` and `Event`'s fields and docstring stay byte-identical)
- Modify: `grafo/__init__.py` (whole file)
- Modify: `docs/superpowers/specs/feat-runstate-and-6435e02b.md` (one line added before the ```` ```python ```` block under `**Shape** (key order as listed):`)

**Interfaces:**
- Consumes: `Event(seq, at, type, node=None, data=None)`, `RunStatus`, `NodeStatus` from `grafo/state.py` (unchanged).
- Produces (Task 2 relies on these):
  - `grafo.state._format_time(value: datetime, name: str) -> str` — UTC ISO string with `Z`; `ValueError` naming `name` for naive.
  - `grafo.state._parse_time(value: Any, name: str) -> datetime`.
  - `RunState(*, run_id: str, status: RunStatus, saved_at: datetime, description: str = "", roots: list[str] = [], nodes: dict[str, NodeState] = {}, edges: list[EdgeState] = [], errors: list[ErrorState] = [], events: list[Event] = [])`, `RunState.SCHEMA == "grafo.run/1"`, `.to_dict() -> dict[str, Any]`, `RunState.from_dict(data) -> RunState`.
  - `NodeState(*, task: str, status: NodeStatus, runs: int, level: int, timeout=None, kwargs={}, output=None, runtime=0.0, on_connect=None, on_disconnect=None, on_before_run=None, on_after_run=None)`.
  - `HookState(*, hook: str, kwargs={})`, `EdgeState(*, parent: str, child: str, forward=None, on_before_forward=None)`, `ErrorState(*, node=None, type: str, message: str, traceback="")`, each with `to_dict()` / `from_dict()`.
  - `Event.to_dict()`, `Event.from_dict(data)`.
  - `grafo.errors.UnsupportedSchemaError(message: str, *, schema: Any)` with `.schema`.
  - Test helpers in `tests/test_run_state.py`: `START`, `t(s)`, `ev(seq, s, type, node=None, data=None)`, `full_state()`, `FULL_DICT`, `json_round_trip(value)`; imports `copy`, `dataclasses`, `json`, `datetime`, `timedelta`, `timezone`, `pytest`, `grafo`, `grafo.errors`, `grafo.state` and the nine names from `grafo`.

- [ ] **Step 1: Write the failing tests**

Create `tests/test_run_state.py` with exactly this content:

```python
"""`RunState` and the types inside it hold a whole saved run as plain data:
`to_dict()` turns it into JSON-safe dicts, `from_dict()` reads them back,
and `summary()` computes run statistics from the event log alone."""

import copy
import dataclasses
import json
from datetime import datetime, timedelta, timezone

import pytest

import grafo
import grafo.errors
import grafo.state
from grafo import (
    EdgeState,
    ErrorState,
    Event,
    HookState,
    NodeState,
    NodeStatus,
    RunState,
    RunStatus,
    UnsupportedSchemaError,
)

START = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)


def t(s: float) -> datetime:
    return START + timedelta(seconds=s)


def ev(
    seq: int,
    s: float,
    type: str,
    node: str | None = None,
    data: dict | None = None,
) -> Event:
    return Event(seq, t(s), type, node, data)


def full_state() -> RunState:
    """A state that sets every field: hooks, both edge kinds, both error kinds."""
    return RunState(
        run_id="run-1",
        status=RunStatus.PAUSED,
        saved_at=t(40),
        description="demo run",
        roots=["a", "c"],
        nodes={
            "a": NodeState(
                task="fetch",
                status=NodeStatus.DONE,
                runs=1,
                level=0,
                timeout=2.5,
                kwargs={"url": "https://x", "tries": [1, {"deep": [2, 3]}]},
                output=5,
                runtime=0.5,
                on_connect=HookState(hook="log", kwargs={"target": {"$node": "a"}}),
                on_disconnect=HookState(hook="log"),
                on_before_run=HookState(hook="check", kwargs={"n": 1}),
                on_after_run=HookState(hook="route", kwargs={"next": {"$node": "b"}}),
            ),
            "b": NodeState(
                task="stream",
                status=NodeStatus.DONE,
                runs=1,
                level=1,
                output=[1, 2],
                runtime=0.25,
            ),
            "c": NodeState(task="idle", status=NodeStatus.PENDING, runs=0, level=0),
        },
        edges=[
            EdgeState(
                parent="a",
                child="b",
                forward="x",
                on_before_forward=HookState(
                    hook="shape", kwargs={"src": {"$node": "a"}}
                ),
            ),
            EdgeState(parent="c", child="b"),
        ],
        errors=[
            ErrorState(
                node="b", type="RuntimeError", message="boom", traceback="Traceback\n"
            ),
            ErrorState(type="ClockError", message="clock broke"),
        ],
        events=[
            ev(1, 0, "run_started"),
            ev(2, 1, "node_started", "a"),
            ev(3, 1.5, "node_finished", "a", {"runtime": 0.5}),
            ev(4, 2, "node_started", "b"),
            ev(5, 2.25, "node_finished", "b", {"runtime": 0.25}),
            ev(6, 3, "pause_requested", data={"by": "host"}),
            ev(7, 4, "paused"),
        ],
    )


FULL_DICT = {
    "schema": "grafo.run/1",
    "run_id": "run-1",
    "description": "demo run",
    "status": "paused",
    "saved_at": "2026-01-02T03:04:45Z",
    "roots": ["a", "c"],
    "nodes": {
        "a": {
            "task": "fetch",
            "status": "done",
            "runs": 1,
            "level": 0,
            "timeout": 2.5,
            "kwargs": {"url": "https://x", "tries": [1, {"deep": [2, 3]}]},
            "output": 5,
            "runtime": 0.5,
            "hooks": {
                "on_connect": {"hook": "log", "kwargs": {"target": {"$node": "a"}}},
                "on_disconnect": {"hook": "log", "kwargs": {}},
                "on_before_run": {"hook": "check", "kwargs": {"n": 1}},
                "on_after_run": {"hook": "route", "kwargs": {"next": {"$node": "b"}}},
            },
        },
        "b": {
            "task": "stream",
            "status": "done",
            "runs": 1,
            "level": 1,
            "timeout": None,
            "kwargs": {},
            "output": [1, 2],
            "runtime": 0.25,
            "hooks": {},
        },
        "c": {
            "task": "idle",
            "status": "pending",
            "runs": 0,
            "level": 0,
            "timeout": None,
            "kwargs": {},
            "output": None,
            "runtime": 0.0,
            "hooks": {},
        },
    },
    "edges": [
        {
            "from": "a",
            "to": "b",
            "forward": "x",
            "on_before_forward": {"hook": "shape", "kwargs": {"src": {"$node": "a"}}},
        },
        {"from": "c", "to": "b", "forward": None, "on_before_forward": None},
    ],
    "errors": [
        {
            "node": "b",
            "type": "RuntimeError",
            "message": "boom",
            "traceback": "Traceback\n",
        },
        {
            "node": None,
            "type": "ClockError",
            "message": "clock broke",
            "traceback": "",
        },
    ],
    "events": [
        {
            "seq": 1,
            "at": "2026-01-02T03:04:05Z",
            "type": "run_started",
            "node": None,
            "data": None,
        },
        {
            "seq": 2,
            "at": "2026-01-02T03:04:06Z",
            "type": "node_started",
            "node": "a",
            "data": None,
        },
        {
            "seq": 3,
            "at": "2026-01-02T03:04:06.500000Z",
            "type": "node_finished",
            "node": "a",
            "data": {"runtime": 0.5},
        },
        {
            "seq": 4,
            "at": "2026-01-02T03:04:07Z",
            "type": "node_started",
            "node": "b",
            "data": None,
        },
        {
            "seq": 5,
            "at": "2026-01-02T03:04:07.250000Z",
            "type": "node_finished",
            "node": "b",
            "data": {"runtime": 0.25},
        },
        {
            "seq": 6,
            "at": "2026-01-02T03:04:08Z",
            "type": "pause_requested",
            "node": None,
            "data": {"by": "host"},
        },
        {
            "seq": 7,
            "at": "2026-01-02T03:04:09Z",
            "type": "paused",
            "node": None,
            "data": None,
        },
    ],
}


def json_round_trip(value: dict) -> dict:
    return json.loads(json.dumps(value, allow_nan=False))


# --- Names and dataclass shape (unit) -----------------------------------------


def test_new_names_exported():
    names = {
        "EdgeState": grafo.state.EdgeState,
        "ErrorState": grafo.state.ErrorState,
        "HookState": grafo.state.HookState,
        "NodeState": grafo.state.NodeState,
        "RunState": grafo.state.RunState,
        "UnsupportedSchemaError": grafo.errors.UnsupportedSchemaError,
    }
    for name, obj in names.items():
        assert name in grafo.__all__
        assert getattr(grafo, name) is obj
    assert grafo.__all__ == sorted(grafo.__all__)
    assert issubclass(UnsupportedSchemaError, ValueError)


def test_dataclasses_frozen_and_keyword_only():
    instances = [
        (HookState(hook="h"), "hook"),
        (EdgeState(parent="a", child="b"), "parent"),
        (ErrorState(type="E", message="m"), "message"),
        (NodeState(task="t", status=NodeStatus.PENDING, runs=0, level=0), "runs"),
        (RunState(run_id="r", status=RunStatus.CREATED, saved_at=START), "run_id"),
    ]
    for instance, name in instances:
        with pytest.raises(dataclasses.FrozenInstanceError):
            setattr(instance, name, "changed")

    with pytest.raises(TypeError):
        HookState("h")
    with pytest.raises(TypeError):
        EdgeState("a", "b")
    with pytest.raises(TypeError):
        ErrorState(None, "E", "m")
    with pytest.raises(TypeError):
        NodeState("t", NodeStatus.PENDING, 0, 0)
    with pytest.raises(TypeError):
        RunState("r", RunStatus.CREATED, START)

    assert [f.name for f in dataclasses.fields(NodeState)] == [
        "task",
        "status",
        "runs",
        "level",
        "timeout",
        "kwargs",
        "output",
        "runtime",
        "on_connect",
        "on_disconnect",
        "on_before_run",
        "on_after_run",
    ]
    assert RunState.SCHEMA == "grafo.run/1"
    assert "SCHEMA" not in [f.name for f in dataclasses.fields(RunState)]

    first = RunState(run_id="r", status=RunStatus.CREATED, saved_at=START)
    second = RunState(run_id="r", status=RunStatus.CREATED, saved_at=START)
    assert first.roots is not second.roots
    assert HookState(hook="h").kwargs is not HookState(hook="h").kwargs


# --- to_dict / from_dict (unit) -----------------------------------------------


def test_to_dict_exact_shape():
    d = full_state().to_dict()
    assert d == FULL_DICT
    assert list(d) == [
        "schema",
        "run_id",
        "description",
        "status",
        "saved_at",
        "roots",
        "nodes",
        "edges",
        "errors",
        "events",
    ]
    assert list(d["nodes"]["a"]) == [
        "task",
        "status",
        "runs",
        "level",
        "timeout",
        "kwargs",
        "output",
        "runtime",
        "hooks",
    ]
    assert list(d["nodes"]["a"]["hooks"]) == [
        "on_connect",
        "on_disconnect",
        "on_before_run",
        "on_after_run",
    ]
    assert list(d["edges"][0]) == ["from", "to", "forward", "on_before_forward"]
    assert list(d["errors"][0]) == ["node", "type", "message", "traceback"]
    assert list(d["events"][0]) == ["seq", "at", "type", "node", "data"]
    assert list(d["nodes"]["a"]["hooks"]["on_connect"]) == ["hook", "kwargs"]
    assert list(d["nodes"]) == ["a", "b", "c"]


def test_json_round_trip():
    state = full_state()
    back = RunState.from_dict(json_round_trip(state.to_dict()))
    assert back == state
    assert back.status is RunStatus.PAUSED
    assert back.nodes["a"].status is NodeStatus.DONE
    assert back.saved_at.tzinfo is timezone.utc
    assert all(event.at.tzinfo is timezone.utc for event in back.events)

    hook = HookState(hook="route", kwargs={"next": {"$node": "b"}})
    assert HookState.from_dict(json_round_trip(hook.to_dict())) == hook
    edge = state.edges[0]
    assert EdgeState.from_dict(json_round_trip(edge.to_dict())) == edge
    error = state.errors[1]
    assert ErrorState.from_dict(json_round_trip(error.to_dict())) == error
    node = state.nodes["a"]
    assert NodeState.from_dict(json_round_trip(node.to_dict())) == node
    event = state.events[2]
    assert Event.from_dict(json_round_trip(event.to_dict())) == event


def test_round_trip_minimal_state():
    state = RunState(run_id="r", status=RunStatus.CREATED, saved_at=START)
    d = state.to_dict()
    assert d["description"] == ""
    assert d["roots"] == []
    assert d["nodes"] == {}
    assert d["edges"] == []
    assert d["errors"] == []
    assert d["events"] == []
    assert RunState.from_dict(json_round_trip(d)) == state


def test_to_dict_and_from_dict_copy():
    state = full_state()
    d = state.to_dict()
    d["nodes"]["a"]["kwargs"]["url"] = "changed"
    d["nodes"]["a"]["kwargs"]["tries"][1]["deep"].append(99)
    d["nodes"]["a"]["hooks"]["on_connect"]["kwargs"]["target"]["$node"] = "z"
    d["events"][2]["data"]["runtime"] = 9.0
    d["roots"].append("z")
    assert state == full_state()

    source = full_state().to_dict()
    built = RunState.from_dict(source)
    source["nodes"]["a"]["kwargs"]["tries"][1]["deep"].append(99)
    source["nodes"]["b"]["output"].append(3)
    source["events"][2]["data"]["runtime"] = 9.0
    source["roots"].append("z")
    source["edges"][0]["on_before_forward"]["kwargs"]["src"]["$node"] = "z"
    assert built == full_state()


@pytest.mark.parametrize(
    ("data", "found"),
    [
        ({"schema": "grafo.run/2"}, "grafo.run/2"),
        ({"schema": ""}, ""),
        ({"schema": None}, None),
        ({"schema": 1}, 1),
        ({}, None),
    ],
    ids=["v2", "empty", "none", "number", "missing"],
)
def test_from_dict_rejects_unknown_schema(data, found):
    with pytest.raises(UnsupportedSchemaError) as info:
        RunState.from_dict(data)
    assert info.value.schema == found
    assert "'grafo.run/1'" in str(info.value)
    with pytest.raises(ValueError):
        RunState.from_dict(data)

    full = full_state().to_dict()
    if data:
        full["schema"] = data["schema"]
    else:
        del full["schema"]
    with pytest.raises(UnsupportedSchemaError):
        RunState.from_dict(full)


def test_schema_error_messages():
    with pytest.raises(UnsupportedSchemaError) as info:
        RunState.from_dict({"schema": "grafo.run/2"})
    assert str(info.value) == (
        "Unsupported run schema 'grafo.run/2'; expected 'grafo.run/1'."
    )
    with pytest.raises(UnsupportedSchemaError) as info:
        RunState.from_dict({})
    assert str(info.value) == "Missing run schema; expected 'grafo.run/1'."


def test_from_dict_rejects_non_mapping():
    with pytest.raises(TypeError):
        RunState.from_dict([])
    with pytest.raises(TypeError):
        NodeState.from_dict("node")
    with pytest.raises(TypeError):
        Event.from_dict(None)


def _without_run_id(d: dict) -> None:
    del d["run_id"]


def _bad_run_status(d: dict) -> None:
    d["status"] = "sleeping"


def _bad_node_status(d: dict) -> None:
    d["nodes"]["a"]["status"] = "waiting"


def _bad_hook_slot(d: dict) -> None:
    d["nodes"]["a"]["hooks"]["on_finish"] = {"hook": "x", "kwargs": {}}


def _saved_at_no_offset(d: dict) -> None:
    d["saved_at"] = "2026-01-02T03:04:05"


def _saved_at_not_iso(d: dict) -> None:
    d["saved_at"] = "yesterday"


@pytest.mark.parametrize(
    ("change", "error", "text"),
    [
        (_without_run_id, KeyError, "run_id"),
        (_bad_run_status, ValueError, "sleeping"),
        (_bad_node_status, ValueError, "waiting"),
        (_bad_hook_slot, ValueError, "on_finish"),
        (_saved_at_no_offset, ValueError, "saved_at"),
        (_saved_at_not_iso, ValueError, "saved_at"),
    ],
    ids=[
        "missing-run-id",
        "run-status",
        "node-status",
        "hook-slot",
        "no-offset",
        "not-iso",
    ],
)
def test_from_dict_bad_values(change, error, text):
    d = full_state().to_dict()
    change(d)
    with pytest.raises(error) as info:
        RunState.from_dict(d)
    assert text in str(info.value)


def test_from_dict_accepts_design_sample():
    sample = {
        "schema": "grafo.run/1",
        "run_id": "7c1e",
        "description": "nightly import",
        "status": "paused",
        "saved_at": "2026-12-16T09:00:03.002Z",
        "roots": ["router"],
        "nodes": {
            "router": {
                "task": "pick_route",
                "status": "done",
                "runs": 1,
                "level": 0,
                "kwargs": {"limit": 3},
                "output": "ok",
                "runtime": 0.14,
                "hooks": {
                    "on_after_run": {
                        "hook": "route",
                        "kwargs": {"x": {"$node": "ok"}},
                    }
                },
            },
            "ok": {"task": "store", "status": "pending", "runs": 0, "level": 1},
        },
        "edges": [{"from": "router", "to": "ok"}],
        "errors": [],
        "events": [
            {"seq": 1, "at": "2026-12-16T09:00:01.000Z", "type": "run_started"},
            {
                "seq": 2,
                "at": "2026-12-16T09:00:01.001Z",
                "type": "node_started",
                "node": "router",
            },
            {
                "seq": 3,
                "at": "2026-12-16T09:00:01.141Z",
                "type": "node_finished",
                "node": "router",
                "data": {"runtime": 0.14},
            },
            {
                "seq": 4,
                "at": "2026-12-16T09:00:02.500Z",
                "type": "pause_requested",
                "data": {"by": "host"},
            },
            {"seq": 5, "at": "2026-12-16T09:00:03.001Z", "type": "paused"},
        ],
    }
    state = RunState.from_dict(sample)
    ok = state.nodes["ok"]
    assert ok.timeout is None
    assert ok.output is None
    assert ok.runtime == 0.0
    assert ok.kwargs == {}
    assert (ok.on_connect, ok.on_disconnect, ok.on_before_run, ok.on_after_run) == (
        None,
        None,
        None,
        None,
    )
    assert state.nodes["router"].on_after_run == HookState(
        hook="route", kwargs={"x": {"$node": "ok"}}
    )
    assert state.edges == [EdgeState(parent="router", child="ok")]
    assert state.events[0].node is None
    assert state.events[0].data is None
    assert state.events[2].at == datetime(
        2026, 12, 16, 9, 0, 1, 141000, tzinfo=timezone.utc
    )
    assert state.saved_at == datetime(2026, 12, 16, 9, 0, 3, 2000, tzinfo=timezone.utc)


def test_time_format():
    plus_five = timezone(timedelta(hours=5))
    state = RunState(
        run_id="r",
        status=RunStatus.CREATED,
        saved_at=datetime(2026, 1, 2, 8, 4, 5, tzinfo=plus_five),
        events=[Event(1, t(0.02), "run_started")],
    )
    d = state.to_dict()
    assert d["saved_at"] == "2026-01-02T03:04:05Z"
    assert d["events"][0]["at"] == "2026-01-02T03:04:05.020000Z"

    naive = RunState(
        run_id="r", status=RunStatus.CREATED, saved_at=datetime(2026, 1, 2, 3, 4, 5)
    )
    with pytest.raises(ValueError, match="saved_at"):
        naive.to_dict()

    naive_event = RunState(
        run_id="r",
        status=RunStatus.CREATED,
        saved_at=START,
        events=[Event(1, datetime(2026, 1, 2, 3, 4, 5), "run_started")],
    )
    with pytest.raises(ValueError, match=r"events\[0\]\.at"):
        naive_event.to_dict()

    d = RunState(run_id="r", status=RunStatus.CREATED, saved_at=START).to_dict()
    d["saved_at"] = "2026-01-02T08:04:05+05:00"
    back = RunState.from_dict(d)
    assert back.saved_at == START
    assert back.saved_at.tzinfo is timezone.utc

    d["saved_at"] = "2026-01-02T03:04:05.020+00:00"
    assert RunState.from_dict(d).saved_at == t(0.02)

    d["saved_at"] = 12
    with pytest.raises((TypeError, ValueError)):
        RunState.from_dict(d)


# --- Review Focus: inputs the spec implies (unit) -----------------------------


def test_hook_set_to_none_is_not_set():
    d = full_state().to_dict()
    d["nodes"]["b"]["hooks"] = {"on_connect": None, "on_after_run": None}
    d["nodes"]["c"]["hooks"] = None
    del d["nodes"]["a"]["hooks"]["on_before_run"]
    d["nodes"]["a"]["hooks"]["on_disconnect"] = None
    state = RunState.from_dict(d)
    assert state.nodes["b"].on_connect is None
    assert state.nodes["b"].on_after_run is None
    assert state.nodes["c"].on_connect is None
    assert state.nodes["a"].on_before_run is None
    assert state.nodes["a"].on_disconnect is None
    out = state.to_dict()
    assert out["nodes"]["b"]["hooks"] == {}
    assert out["nodes"]["c"]["hooks"] == {}
    assert list(out["nodes"]["a"]["hooks"]) == ["on_connect", "on_after_run"]


def test_roots_without_nodes_round_trip():
    state = RunState(
        run_id="r", status=RunStatus.CREATED, saved_at=START, roots=["x", "y"]
    )
    back = RunState.from_dict(json_round_trip(state.to_dict()))
    assert back.roots == ["x", "y"]
    assert back.nodes == {}
    assert back == state


def test_deeply_nested_values_are_copied_both_ways():
    deep = {"a": [{"b": [1, [2, {"c": [3]}]]}]}
    node = NodeState(
        task="t",
        status=NodeStatus.DONE,
        runs=1,
        level=0,
        kwargs={"deep": copy.deepcopy(deep)},
        output=[copy.deepcopy(deep)],
    )
    d = node.to_dict()
    d["kwargs"]["deep"]["a"][0]["b"][1][1]["c"].append(4)
    d["output"][0]["a"][0]["b"].append(5)
    assert node.kwargs == {"deep": deep}
    assert node.output == [deep]

    source = node.to_dict()
    built = NodeState.from_dict(source)
    source["kwargs"]["deep"]["a"][0]["b"][1][1]["c"].append(4)
    source["output"][0]["a"].append(6)
    assert built.kwargs == {"deep": deep}
    assert built.output == [deep]

    event = Event(1, START, "node_finished", "a", {"nested": [[1], {"x": [2]}]})
    out = event.to_dict()
    out["data"]["nested"][1]["x"].append(3)
    assert event.data == {"nested": [[1], {"x": [2]}]}
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `timeout 300 uv run pytest -q tests/test_run_state.py`
Expected: collection error, `ImportError: cannot import name 'EdgeState' from 'grafo'`.

- [ ] **Step 3: Add `UnsupportedSchemaError` to `grafo/errors.py`**

At the very top of `grafo/errors.py` (before `class SafeExecutionError`), add the import followed by two blank lines:

```python
from typing import Any
```

Then append to the end of `grafo/errors.py` (after `UnserializableValueError`, two blank lines before it):

```python
class UnsupportedSchemaError(ValueError):
    """
    Exception raised when a saved run's `schema` is missing or is not one this version of grafo reads.

    `schema` holds the value found, or None when the key was missing.
    """

    def __init__(self, message: str, *, schema: Any) -> None:
        super().__init__(message)
        self.schema = schema
```

- [ ] **Step 4: Replace `grafo/state.py`**

Replace the whole content of `grafo/state.py` with exactly this (the `RunStatus` and `NodeStatus` classes and the `Event` fields and docstring are copied unchanged from the current file; `Event` gains two methods; everything else is new):

```python
"""Run-level and node-level state types for grafo, the `Event` entries of a
`TreeExecutor`'s event log, and the saved-run types (`RunState`, `NodeState`,
`EdgeState`, `ErrorState`, `HookState`) that turn into plain JSON data with
`to_dict()` and back with `from_dict()`."""

import copy
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, ClassVar

from .errors import UnsupportedSchemaError


class RunStatus(str, Enum):
    """
    Where a `TreeExecutor` run is.

    Subclasses `str` (not `enum.StrEnum`, which needs Python 3.11), so
    `RunStatus.COMPLETED == "completed"` and `json.dumps(status)` gives
    `'"completed"'`. Use `.value` for the plain string, never `f"{status}"`:
    its output for a `(str, Enum)` mixin differs between Python versions.
    """

    CREATED = "created"
    RUNNING = "running"
    PAUSING = "pausing"
    PAUSED = "paused"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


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


def _format_time(value: datetime, name: str) -> str:
    """
    Writes an aware datetime as an ISO 8601 UTC string with a `Z` suffix.
    Raises ValueError naming `name` for a naive datetime.
    """
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must be an aware datetime, got naive {value!r}.")
    text = value.astimezone(timezone.utc).isoformat()
    return text[: -len("+00:00")] + "Z"


def _parse_time(value: Any, name: str) -> datetime:
    """
    Reads an ISO 8601 string with a `Z` or `±HH:MM` offset and returns an
    aware datetime in UTC. Raises ValueError for a string with no offset or
    one that is not an ISO time, TypeError for a non-string.
    """
    if not isinstance(value, str):
        raise TypeError(f"{name} must be an ISO 8601 string, got {value!r}.")
    text = value[:-1] + "+00:00" if value.endswith("Z") else value
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise ValueError(f"{name} is not an ISO 8601 time: {value!r}.") from None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{name} has no UTC offset: {value!r}.")
    return parsed.astimezone(timezone.utc)


def _require_mapping(data: Any, name: str) -> Mapping[str, Any]:
    """Raises TypeError unless `data` is a mapping."""
    if not isinstance(data, Mapping):
        raise TypeError(
            f"{name}.from_dict() needs a mapping, got {type(data).__name__}."
        )
    return data


def _event_to_dict(event: "Event", name: str) -> dict[str, Any]:
    """`Event.to_dict()`, with `name` used for the `at` field in errors."""
    return {
        "seq": event.seq,
        "at": _format_time(event.at, name),
        "type": event.type,
        "node": event.node,
        "data": copy.deepcopy(event.data),
    }


@dataclass(frozen=True, slots=True)
class Event:
    """
    One entry of a `TreeExecutor`'s append-only event log (`executor.events`).

    - seq: position in the log. The first event has 1; each next one adds 1.
    - at: aware UTC time from the executor's clock when the event was appended.
    - type: `"run_started"`, `"node_started"`, `"node_finished"`,
      `"node_failed"`, `"completed"`, `"failed"` or `"cancelled"`.
    - node: the node's uuid for node events; None for run events.
    - data: extra fields for the type, or None. `node_finished` has
      `{"runtime": float}`; `node_failed` has `{"type": str, "message": str}`.
    """

    seq: int
    at: datetime
    type: str
    node: str | None = None
    data: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        """Returns `{seq, at, type, node, data}` with `at` as a UTC `Z` string."""
        return _event_to_dict(self, "at")

    @classmethod
    def from_dict(cls, data: Any) -> "Event":
        """Builds an `Event` from the dict `to_dict()` returns."""
        data = _require_mapping(data, "Event")
        return cls(
            seq=data["seq"],
            at=_parse_time(data["at"], "at"),
            type=data["type"],
            node=data.get("node"),
            data=copy.deepcopy(data.get("data")),
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class HookState:
    """
    One saved hook: its registered name and its encoded fixed kwargs.
    Saved as `{"hook": name, "kwargs": {...}}`.
    """

    hook: str
    kwargs: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Returns `{hook, kwargs}`; `kwargs` is a deep copy."""
        return {"hook": self.hook, "kwargs": copy.deepcopy(self.kwargs)}

    @classmethod
    def from_dict(cls, data: Any) -> "HookState":
        """Builds a `HookState` from the dict `to_dict()` returns."""
        data = _require_mapping(data, "HookState")
        return cls(hook=data["hook"], kwargs=copy.deepcopy(data.get("kwargs", {})))


def _hook_to_dict(hook: HookState | None) -> dict[str, Any] | None:
    return None if hook is None else hook.to_dict()


def _hook_from_dict(data: Any) -> HookState | None:
    return None if data is None else HookState.from_dict(data)


@dataclass(frozen=True, slots=True, kw_only=True)
class EdgeState:
    """
    One saved parent → child edge. Saved with the keys `from` and `to`
    (`from` is a Python keyword, so the fields are `parent` and `child`).

    - forward: the child parameter the parent's output is forwarded into.
    - on_before_forward: the hook that runs before forwarding, or None.
    """

    parent: str
    child: str
    forward: str | None = None
    on_before_forward: HookState | None = None

    def to_dict(self) -> dict[str, Any]:
        """Returns `{from, to, forward, on_before_forward}`."""
        return {
            "from": self.parent,
            "to": self.child,
            "forward": self.forward,
            "on_before_forward": _hook_to_dict(self.on_before_forward),
        }

    @classmethod
    def from_dict(cls, data: Any) -> "EdgeState":
        """Builds an `EdgeState` from the dict `to_dict()` returns."""
        data = _require_mapping(data, "EdgeState")
        return cls(
            parent=data["from"],
            child=data["to"],
            forward=data.get("forward"),
            on_before_forward=_hook_from_dict(data.get("on_before_forward")),
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class ErrorState:
    """
    One saved error: the failing node's uuid (None for an error not raised by
    a node), the exception class name, its message and its traceback text.
    """

    node: str | None = None
    type: str
    message: str
    traceback: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Returns `{node, type, message, traceback}`."""
        return {
            "node": self.node,
            "type": self.type,
            "message": self.message,
            "traceback": self.traceback,
        }

    @classmethod
    def from_dict(cls, data: Any) -> "ErrorState":
        """Builds an `ErrorState` from the dict `to_dict()` returns."""
        data = _require_mapping(data, "ErrorState")
        return cls(
            node=data.get("node"),
            type=data["type"],
            message=data["message"],
            traceback=data.get("traceback", ""),
        )


_HOOK_SLOTS = ("on_connect", "on_disconnect", "on_before_run", "on_after_run")


@dataclass(frozen=True, slots=True, kw_only=True)
class NodeState:
    """
    One saved node. Its uuid is not a field: it is the key in `RunState.nodes`.

    - task: the registered task name.
    - kwargs: the encoded kwargs.
    - output: the encoded output, or the encoded aggregated output list for a
      yielding node.
    - on_connect, on_disconnect, on_before_run, on_after_run: the saved hooks,
      written together under `"hooks"` (only the ones that are set).
    """

    task: str
    status: NodeStatus
    runs: int
    level: int
    timeout: float | None = None
    kwargs: dict[str, Any] = field(default_factory=dict)
    output: Any = None
    runtime: float = 0.0
    on_connect: HookState | None = None
    on_disconnect: HookState | None = None
    on_before_run: HookState | None = None
    on_after_run: HookState | None = None

    def to_dict(self) -> dict[str, Any]:
        """
        Returns `{task, status, runs, level, timeout, kwargs, output, runtime,
        hooks}`; `hooks` holds only the hooks that are set.
        """
        hooks: dict[str, Any] = {}
        for slot in _HOOK_SLOTS:
            hook = getattr(self, slot)
            if hook is not None:
                hooks[slot] = hook.to_dict()
        return {
            "task": self.task,
            "status": NodeStatus(self.status).value,
            "runs": self.runs,
            "level": self.level,
            "timeout": self.timeout,
            "kwargs": copy.deepcopy(self.kwargs),
            "output": copy.deepcopy(self.output),
            "runtime": self.runtime,
            "hooks": hooks,
        }

    @classmethod
    def from_dict(cls, data: Any) -> "NodeState":
        """
        Builds a `NodeState` from the dict `to_dict()` returns. `"hooks"` may
        be missing or None; a hook set to None is not set; a key in `"hooks"`
        that is not a hook name raises ValueError.
        """
        data = _require_mapping(data, "NodeState")
        hooks = data.get("hooks")
        if hooks is None:
            hooks = {}
        hooks = _require_mapping(hooks, "NodeState hooks")
        for slot in hooks:
            if slot not in _HOOK_SLOTS:
                raise ValueError(
                    f"Unknown hook {slot!r} in node hooks; "
                    f"expected one of {', '.join(_HOOK_SLOTS)}."
                )
        return cls(
            task=data["task"],
            status=NodeStatus(data["status"]),
            runs=data["runs"],
            level=data["level"],
            timeout=data.get("timeout"),
            kwargs=copy.deepcopy(data.get("kwargs", {})),
            output=copy.deepcopy(data.get("output")),
            runtime=data.get("runtime", 0.0),
            on_connect=_hook_from_dict(hooks.get("on_connect")),
            on_disconnect=_hook_from_dict(hooks.get("on_disconnect")),
            on_before_run=_hook_from_dict(hooks.get("on_before_run")),
            on_after_run=_hook_from_dict(hooks.get("on_after_run")),
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class RunState:
    """
    A whole saved run, as plain data. `to_dict()` gives JSON-safe dicts
    (when the encoded values are JSON data) with `"schema": "grafo.run/1"`;
    `RunState.from_dict()` reads them back and rejects any other schema with
    `UnsupportedSchemaError`.

    The values in node kwargs, outputs and hook kwargs are already encoded;
    this class neither encodes nor decodes them.
    """

    SCHEMA: ClassVar[str] = "grafo.run/1"

    run_id: str
    status: RunStatus
    saved_at: datetime
    description: str = ""
    roots: list[str] = field(default_factory=list)
    nodes: dict[str, NodeState] = field(default_factory=dict)
    edges: list[EdgeState] = field(default_factory=list)
    errors: list[ErrorState] = field(default_factory=list)
    events: list[Event] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """
        Returns `{schema, run_id, description, status, saved_at, roots, nodes,
        edges, errors, events}`. Shares no mutable object with the state.
        Raises ValueError for a naive `saved_at` or event `at`.
        """
        return {
            "schema": self.SCHEMA,
            "run_id": self.run_id,
            "description": self.description,
            "status": RunStatus(self.status).value,
            "saved_at": _format_time(self.saved_at, "saved_at"),
            "roots": list(self.roots),
            "nodes": {uuid: node.to_dict() for uuid, node in self.nodes.items()},
            "edges": [edge.to_dict() for edge in self.edges],
            "errors": [error.to_dict() for error in self.errors],
            "events": [
                _event_to_dict(event, f"events[{index}].at")
                for index, event in enumerate(self.events)
            ],
        }

    @classmethod
    def from_dict(cls, data: Any) -> "RunState":
        """
        Builds a `RunState` from the dict `to_dict()` returns. Checks
        `data["schema"]` before reading any other key.
        """
        data = _require_mapping(data, "RunState")
        if "schema" not in data:
            raise UnsupportedSchemaError(
                f"Missing run schema; expected {cls.SCHEMA!r}.", schema=None
            )
        schema = data["schema"]
        if type(schema) is not str or schema != cls.SCHEMA:
            raise UnsupportedSchemaError(
                f"Unsupported run schema {schema!r}; expected {cls.SCHEMA!r}.",
                schema=schema,
            )
        nodes = _require_mapping(data.get("nodes", {}), "RunState nodes")
        return cls(
            run_id=data["run_id"],
            status=RunStatus(data["status"]),
            saved_at=_parse_time(data["saved_at"], "saved_at"),
            description=data.get("description", ""),
            roots=list(data.get("roots", [])),
            nodes={uuid: NodeState.from_dict(node) for uuid, node in nodes.items()},
            edges=[EdgeState.from_dict(edge) for edge in data.get("edges", [])],
            errors=[ErrorState.from_dict(error) for error in data.get("errors", [])],
            events=[Event.from_dict(event) for event in data.get("events", [])],
        )
```

Notes for the implementer:
- `grafo/state.py` imports `.errors`, which imports nothing from grafo, so there is no import cycle.
- `kw_only=True` with `slots=True` and `frozen=True` works on Python 3.10.
- `SCHEMA: ClassVar[str]` is not a dataclass field.
- Constructors do not validate or convert; `to_dict()` writes `RunStatus(self.status).value` / `NodeStatus(self.status).value`, which works for an enum member or its string.
- `RunState.from_dict()` checks the mapping first, then `"schema"`, and reads no other key before the schema passes.

- [ ] **Step 5: Export the new names from `grafo/__init__.py`**

Replace the whole content of `grafo/__init__.py` with:

```python
from ._internal.encoding import Codec
from .components import Chunk, Node
from .errors import (
    UnregisteredTaskError,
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
    "UnserializableValueError",
    "UnsupportedSchemaError",
    "hook",
    "task",
]
```

- [ ] **Step 6: Keep `ruff format` off the spec's shape snippet**

In `docs/superpowers/specs/feat-runstate-and-6435e02b.md`, under the line `**Shape** (key order as listed):`, insert one line `<!-- fmt:off -->` directly before the ```` ```python ```` fence, so the section reads:

````markdown
**Shape** (key order as listed):

<!-- fmt:off -->
```python
{
    "status": "paused",
````

(Without it `uv run ruff format --check .` reports the spec file as "would be reformatted" because its `"nodes": {...}` line is longer than 88 characters.)

- [ ] **Step 7: Run the tests to verify they pass**

Run: `timeout 300 uv run pytest -q tests/test_run_state.py`
Expected: `24 passed`.

Run: `timeout 300 uv run pytest -q tests/`
Expected: all tests pass (the existing suite plus the 24 new ones), no failures.

Run: `uv run ruff check . && uv run ruff format --check .`
Expected: `All checks passed!` and no file reported as "would be reformatted".

- [ ] **Step 8: Commit**

```bash
git add grafo/errors.py grafo/state.py grafo/__init__.py tests/test_run_state.py docs/superpowers/specs/feat-runstate-and-6435e02b.md
git commit -m "feat: add RunState, NodeState and friends with to_dict/from_dict"
```

---

### Task 2: `RunState.summary()` from the event log

**Files:**
- Modify: `grafo/state.py` (insert helpers directly before `@dataclass(frozen=True, slots=True, kw_only=True)` / `class RunState:`; append a method at the end of `RunState`, which is the end of the file)
- Modify: `tests/test_run_state.py` (append)

**Interfaces:**
- Consumes (from Task 1): `_format_time(value: datetime, name: str) -> str`; `Mapping` (imported from `collections.abc` in `grafo/state.py`); `RunState`, `NodeState`, `Event`, `RunStatus`, `NodeStatus`; test helpers `START`, `t`, `ev`, and the module imports `copy`, `json`, `datetime`, `timedelta`, `timezone`, `pytest`.
- Produces: `RunState.summary(self, now: datetime | None = None) -> dict[str, Any]` returning keys `status, started_at, pauses, running_seconds, paused_seconds, nodes, counts` (R8). Test helpers `make_state(nodes, events)`, `iso(s)`, `NO_RUNS`.

- [ ] **Step 1: Write the failing tests**

Append to the end of `tests/test_run_state.py` (two blank lines after the last test of Task 1):

```python
# --- summary() (unit) ---------------------------------------------------------


def make_state(nodes: list[str], events: list[Event]) -> RunState:
    """A state with plain pending nodes and the given log."""
    return RunState(
        run_id="r",
        status=RunStatus.CREATED,
        saved_at=START,
        nodes={
            uuid: NodeState(task="t", status=NodeStatus.PENDING, runs=0, level=0)
            for uuid in nodes
        },
        events=events,
    )


def iso(s: float) -> str:
    """The R3 string `summary()` writes for t(s)."""
    return t(s).astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


NO_RUNS = {
    "runs": 0,
    "runtime": 0.0,
    "last_started_at": None,
    "last_finished_at": None,
}


def test_summary_empty_log():
    summary = make_state(["a", "b"], []).summary(now=t(100))
    assert summary == {
        "status": "created",
        "started_at": None,
        "pauses": [],
        "running_seconds": 0.0,
        "paused_seconds": 0.0,
        "nodes": {"a": NO_RUNS, "b": NO_RUNS},
        "counts": {"pending": 2, "ready": 0, "running": 0, "done": 0, "failed": 0},
    }


def test_summary_completed_run_exact():
    state = make_state(
        ["a", "b"],
        [
            ev(1, 0, "run_started"),
            ev(2, 1, "node_started", "a"),
            ev(3, 2, "node_finished", "a", {"runtime": 0.5}),
            ev(4, 3, "node_started", "b"),
            ev(5, 4, "node_finished", "b", {"runtime": 0.25}),
            ev(6, 5, "completed"),
        ],
    )
    summary = state.summary(now=t(100))
    assert summary == {
        "status": "completed",
        "started_at": "2026-01-02T03:04:05Z",
        "pauses": [],
        "running_seconds": 5.0,
        "paused_seconds": 0.0,
        "nodes": {
            "a": {
                "runs": 1,
                "runtime": 0.5,
                "last_started_at": "2026-01-02T03:04:06Z",
                "last_finished_at": "2026-01-02T03:04:07Z",
            },
            "b": {
                "runs": 1,
                "runtime": 0.25,
                "last_started_at": "2026-01-02T03:04:08Z",
                "last_finished_at": "2026-01-02T03:04:09Z",
            },
        },
        "counts": {"pending": 0, "ready": 0, "running": 0, "done": 2, "failed": 0},
    }
    assert list(summary) == [
        "status",
        "started_at",
        "pauses",
        "running_seconds",
        "paused_seconds",
        "nodes",
        "counts",
    ]
    json.dumps(summary, allow_nan=False)


def test_summary_open_pause():
    state = make_state(
        ["a"],
        [
            ev(1, 0, "run_started"),
            ev(2, 1, "node_started", "a"),
            ev(3, 2, "node_finished", "a", {"runtime": 1.0}),
            ev(4, 3, "pause_requested", data={"by": "host"}),
            ev(5, 4, "paused"),
        ],
    )
    summary = state.summary(now=t(34))
    assert summary["status"] == "paused"
    assert summary["pauses"] == [
        {"paused_at": iso(4), "resumed_at": None, "by": "host"}
    ]
    assert list(summary["pauses"][0]) == ["paused_at", "resumed_at", "by"]
    assert summary["running_seconds"] == 4.0
    assert summary["paused_seconds"] == 30.0


def test_summary_closed_pause_then_complete():
    state = make_state(
        ["a"],
        [
            ev(1, 0, "run_started"),
            ev(2, 1, "node_started", "a"),
            ev(3, 2, "node_finished", "a", {"runtime": 1.0}),
            ev(4, 3, "pause_requested", data={"by": "a"}),
            ev(5, 4, "paused"),
            ev(6, 10, "resumed"),
            ev(7, 12, "completed"),
        ],
    )
    summary = state.summary(now=t(100))
    assert summary["status"] == "completed"
    assert summary["pauses"] == [
        {"paused_at": iso(4), "resumed_at": iso(10), "by": "a"}
    ]
    assert summary["paused_seconds"] == 6.0
    assert summary["running_seconds"] == 6.0

    two = make_state(
        [],
        [
            ev(1, 0, "run_started"),
            ev(2, 1, "pause_requested", data={"by": "host"}),
            ev(3, 2, "paused"),
            ev(4, 5, "resumed"),
            ev(5, 6, "pause_requested", data={"by": "b"}),
            ev(6, 7, "paused"),
            ev(7, 9, "resumed"),
            ev(8, 10, "completed"),
        ],
    )
    summary = two.summary(now=t(100))
    assert summary["pauses"] == [
        {"paused_at": iso(2), "resumed_at": iso(5), "by": "host"},
        {"paused_at": iso(7), "resumed_at": iso(9), "by": "b"},
    ]
    assert summary["paused_seconds"] == 5.0
    assert summary["running_seconds"] == 5.0


def test_summary_paused_without_request_has_no_by():
    bare = make_state([], [ev(1, 0, "run_started"), ev(2, 1, "paused")])
    assert bare.summary(now=t(5))["pauses"] == [
        {"paused_at": iso(1), "resumed_at": None, "by": None}
    ]

    no_data = make_state(
        [],
        [
            ev(1, 0, "run_started"),
            ev(2, 1, "pause_requested", data={"by": "host"}),
            ev(3, 2, "pause_requested"),
            ev(4, 3, "paused"),
        ],
    )
    assert no_data.summary(now=t(5))["pauses"][0]["by"] is None

    old_request = make_state(
        [],
        [
            ev(1, 0, "run_started"),
            ev(2, 1, "pause_requested", data={"by": "host"}),
            ev(3, 2, "paused"),
            ev(4, 3, "resumed"),
            ev(5, 4, "paused"),
        ],
    )
    assert [p["by"] for p in old_request.summary(now=t(5))["pauses"]] == [
        "host",
        None,
    ]


def test_summary_failed_then_resumed():
    state = make_state(
        [],
        [
            ev(1, 0, "run_started"),
            ev(2, 2, "failed"),
            ev(3, 10, "resumed"),
            ev(4, 13, "completed"),
        ],
    )
    summary = state.summary(now=t(100))
    assert summary["pauses"] == []
    assert summary["running_seconds"] == 5.0
    assert summary["paused_seconds"] == 0.0
    assert summary["status"] == "completed"


def test_summary_running_counts_to_now():
    events = [ev(1, 0, "run_started"), ev(2, 1, "node_started", "a")]
    summary = make_state(["a"], events).summary(now=t(9))
    assert summary["status"] == "running"
    assert summary["running_seconds"] == 9.0
    assert summary["counts"]["running"] == 1

    pausing = events + [ev(3, 2, "pause_requested", data={"by": "host"})]
    summary = make_state(["a"], pausing).summary(now=t(9))
    assert summary["status"] == "pausing"
    assert summary["running_seconds"] == 9.0
    assert summary["counts"]["running"] == 1


@pytest.mark.parametrize("end", ["paused", "failed", "cancelled"])
def test_summary_cut_off_node_is_ready(end):
    state = make_state(
        ["a", "b"],
        [
            ev(1, 0, "run_started"),
            ev(2, 1, "node_started", "a"),
            ev(3, 2, "node_finished", "a", {"runtime": 1.0}),
            ev(4, 3, "node_started", "b"),
            ev(5, 4, end),
        ],
    )
    counts = state.summary(now=t(10))["counts"]
    assert counts == {"pending": 0, "ready": 1, "running": 0, "done": 1, "failed": 0}


def test_summary_per_node_cycle_and_failure():
    state = make_state(
        ["a", "c"],
        [
            ev(1, 0, "run_started"),
            ev(2, 1, "node_started", "a"),
            ev(3, 2, "node_finished", "a", {"runtime": 0.5}),
            ev(4, 3, "node_started", "a"),
            ev(5, 4, "node_finished", "a", {"runtime": 0.25}),
            ev(6, 5, "node_started", "c"),
            ev(7, 6, "node_failed", "c", {"type": "RuntimeError", "message": "x"}),
            ev(8, 7, "failed"),
        ],
    )
    summary = state.summary(now=t(10))
    assert summary["nodes"] == {
        "a": {
            "runs": 2,
            "runtime": 0.75,
            "last_started_at": iso(3),
            "last_finished_at": iso(4),
        },
        "c": {
            "runs": 1,
            "runtime": 0.0,
            "last_started_at": iso(5),
            "last_finished_at": iso(6),
        },
    }
    assert summary["counts"] == {
        "pending": 0,
        "ready": 0,
        "running": 0,
        "done": 1,
        "failed": 1,
    }


def test_summary_ignores_stored_fields():
    state = RunState(
        run_id="r",
        status=RunStatus.COMPLETED,
        saved_at=START,
        nodes={
            "a": NodeState(
                task="t", status=NodeStatus.DONE, runs=5, level=0, runtime=9.0
            )
        },
    )
    summary = state.summary(now=t(10))
    assert summary["status"] == "created"
    assert summary["nodes"] == {"a": NO_RUNS}
    assert summary["counts"]["pending"] == 1
    assert summary["counts"]["done"] == 0


def test_summary_node_only_in_events():
    state = make_state(
        ["a"],
        [
            ev(1, 0, "run_started"),
            ev(2, 1, "node_started", "z"),
            ev(3, 2, "node_finished", "z", {"runtime": 1.0}),
            ev(4, 3, "node_started", None),
            ev(5, 4, "completed"),
        ],
    )
    summary = state.summary(now=t(10))
    assert list(summary["nodes"]) == ["a", "z"]
    assert summary["nodes"]["z"]["runs"] == 1
    assert summary["counts"] == {
        "pending": 1,
        "ready": 0,
        "running": 0,
        "done": 1,
        "failed": 0,
    }


def test_summary_now_default_and_validation():
    opened = datetime.now(timezone.utc) - timedelta(seconds=10)
    state = RunState(
        run_id="r",
        status=RunStatus.PAUSED,
        saved_at=START,
        events=[Event(1, opened, "paused")],
    )
    before = datetime.now(timezone.utc)
    summary = state.summary()
    after = datetime.now(timezone.utc)
    slack = (after - before).total_seconds() + 1
    assert 10 <= summary["paused_seconds"] <= 10 + slack

    with pytest.raises(ValueError):
        state.summary(now=datetime(2026, 1, 2, 3, 4, 5))

    run = make_state([], [ev(1, 0, "run_started"), ev(2, 1, "paused")])
    plus_five = timezone(timedelta(hours=5))
    assert run.summary(now=t(30).astimezone(plus_five)) == run.summary(now=t(30))


def test_summary_clamps_negative():
    early = make_state([], [ev(1, 0, "run_started"), ev(2, 10, "paused")])
    summary = early.summary(now=t(5))
    assert summary["paused_seconds"] == 0.0
    assert summary["running_seconds"] == 10.0

    backwards = make_state(
        [],
        [
            ev(1, 10, "run_started"),
            ev(2, 5, "paused"),
            ev(3, 2, "resumed"),
            ev(4, 1, "completed"),
        ],
    )
    summary = backwards.summary(now=t(0))
    assert summary["running_seconds"] == 0.0
    assert summary["paused_seconds"] == 0.0


def test_summary_cancelled_only_and_unknown_types():
    cancelled = make_state([], [ev(1, 0, "cancelled")]).summary(now=t(10))
    assert cancelled["status"] == "cancelled"
    assert cancelled["started_at"] is None
    assert cancelled["running_seconds"] == 0.0
    assert cancelled["paused_seconds"] == 0.0

    events = [
        ev(1, 0, "run_started"),
        ev(2, 1, "node_started", "a"),
        ev(3, 2, "node_finished", "a", {"runtime": 1.0}),
        ev(4, 3, "completed"),
    ]
    with_unknown = events[:2] + [ev(9, 1.5, "checkpoint", "a", {"k": 1})] + events[2:]
    plain = make_state(["a"], events).summary(now=t(10))
    state = make_state(["a"], with_unknown)
    kept = copy.deepcopy(state.events)
    assert state.summary(now=t(10)) == plain
    assert state.events == kept


# --- Review Focus: summary inputs the spec implies (unit) ---------------------


def test_summary_events_out_of_seq_order():
    state = make_state(
        ["a"],
        [
            ev(2, 1, "node_started", "a"),
            ev(1, 0, "run_started"),
            ev(3, 2, "node_finished", "a", {"runtime": 1.0}),
        ],
    )
    summary = state.summary(now=t(10))
    assert summary["status"] == "running"
    assert summary["running_seconds"] == 10.0
    assert summary["nodes"]["a"]["runs"] == 1
    assert summary["counts"]["done"] == 1
    assert [event.seq for event in state.events] == [2, 1, 3]


def test_summary_int_runtime_and_missing_runtime():
    state = make_state(
        ["a"],
        [
            ev(1, 0, "run_started"),
            ev(2, 1, "node_started", "a"),
            ev(3, 2, "node_finished", "a", {"runtime": 0}),
            ev(4, 3, "node_started", "a"),
            ev(5, 4, "node_finished", "a", {"runtime": 2}),
            ev(6, 5, "node_started", "a"),
            ev(7, 6, "node_finished", "a"),
            ev(8, 7, "node_started", "a"),
            ev(9, 8, "node_finished", "a", {}),
            ev(10, 9, "completed"),
        ],
    )
    summary = state.summary(now=t(10))
    assert summary["nodes"]["a"]["runtime"] == 2.0
    assert isinstance(summary["nodes"]["a"]["runtime"], float)
    json.dumps(summary, allow_nan=False)


def test_summary_roots_without_nodes_lists_no_nodes():
    state = RunState(
        run_id="r", status=RunStatus.CREATED, saved_at=START, roots=["x", "y"]
    )
    summary = state.summary(now=t(1))
    assert summary["nodes"] == {}
    assert summary["counts"] == {
        "pending": 0,
        "ready": 0,
        "running": 0,
        "done": 0,
        "failed": 0,
    }
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `timeout 300 uv run pytest -q tests/test_run_state.py`
Expected: the 24 Task 1 tests pass; the new summary tests FAIL with `AttributeError: 'RunState' object has no attribute 'summary'`.

- [ ] **Step 3: Add the summary helpers to `grafo/state.py`**

Insert this block directly before the line `@dataclass(frozen=True, slots=True, kw_only=True)` that decorates `class RunState:` (after `NodeState`; keep two blank lines before and after it):

```python
_NODE_EVENTS = ("node_started", "node_finished", "node_failed")
_RUN_ENDS = ("completed", "failed", "cancelled")


def _seconds(start: datetime, end: datetime) -> float:
    """The length of an interval in seconds; never negative."""
    return max(0.0, (end - start).total_seconds())


def _time_or_none(value: datetime | None, name: str) -> str | None:
    return None if value is None else _format_time(value, name)


def _node_runtime(data: dict[str, Any] | None) -> float:
    """`data["runtime"]` of a `node_finished` event, or 0.0 when it is missing."""
    if not isinstance(data, Mapping):
        return 0.0
    return data.get("runtime", 0.0)


def _pause_by(data: dict[str, Any] | None) -> Any:
    """`data["by"]` of a `pause_requested` event, or None when it is missing."""
    if not isinstance(data, Mapping):
        return None
    return data.get("by")


def _new_node_stats() -> dict[str, Any]:
    return {
        "runs": 0,
        "runtime": 0.0,
        "last_started_at": None,
        "last_finished_at": None,
    }
```

- [ ] **Step 4: Add `RunState.summary()`**

Append this method at the end of `grafo/state.py`, inside `class RunState` (after `from_dict`, one blank line before it, indented four spaces as shown):

<!-- fmt:off -->
```python
    def summary(self, now: datetime | None = None) -> dict[str, Any]:
        """
        Run statistics computed from `events` alone (and the keys of `nodes`):
        status, started_at, pauses, running_seconds, paused_seconds, per-node
        runs/runtime/last times, and node counts by status. An interval still
        open after the last event counts up to `now` (default: the current
        UTC time). Raises ValueError for a naive `now`.
        """
        if now is None:
            now = datetime.now(timezone.utc)
        elif now.tzinfo is None or now.utcoffset() is None:
            raise ValueError(f"now must be an aware datetime, got naive {now!r}.")

        status = RunStatus.CREATED.value
        started_at: datetime | None = None
        running_since: datetime | None = None
        running_seconds = 0.0
        paused_seconds = 0.0
        pauses: list[dict[str, Any]] = []
        open_pause: dict[str, Any] | None = None
        requested_by: Any = None
        nodes = {uuid: _new_node_stats() for uuid in self.nodes}
        last_node_event: dict[str, str] = {}

        for event in self.events:
            kind = event.type
            if kind in _NODE_EVENTS:
                if event.node is None:
                    continue
                if event.node not in nodes:
                    nodes[event.node] = _new_node_stats()
                stats = nodes[event.node]
                last_node_event[event.node] = kind
                if kind == "node_started":
                    stats["runs"] += 1
                    stats["last_started_at"] = event.at
                else:
                    stats["last_finished_at"] = event.at
                    if kind == "node_finished":
                        stats["runtime"] += _node_runtime(event.data)
            elif kind == "run_started" or kind == "resumed":
                status = RunStatus.RUNNING.value
                if kind == "run_started" and started_at is None:
                    started_at = event.at
                if running_since is None:
                    running_since = event.at
                if kind == "resumed" and open_pause is not None:
                    open_pause["resumed_at"] = event.at
                    paused_seconds += _seconds(open_pause["paused_at"], event.at)
                    open_pause = None
            elif kind == "pause_requested":
                status = RunStatus.PAUSING.value
                requested_by = _pause_by(event.data)
            elif kind == "paused" or kind in _RUN_ENDS:
                status = kind
                if running_since is not None:
                    running_seconds += _seconds(running_since, event.at)
                    running_since = None
                if kind == "paused" and open_pause is None:
                    open_pause = {
                        "paused_at": event.at,
                        "resumed_at": None,
                        "by": requested_by,
                    }
                    pauses.append(open_pause)
                    requested_by = None

        if running_since is not None:
            running_seconds += _seconds(running_since, now)
        if open_pause is not None:
            paused_seconds += _seconds(open_pause["paused_at"], now)

        counts = {member.value: 0 for member in NodeStatus}
        for uuid in nodes:
            last = last_node_event.get(uuid)
            if last is None:
                derived = NodeStatus.PENDING
            elif last == "node_finished":
                derived = NodeStatus.DONE
            elif last == "node_failed":
                derived = NodeStatus.FAILED
            elif status in (RunStatus.RUNNING.value, RunStatus.PAUSING.value):
                derived = NodeStatus.RUNNING
            else:
                derived = NodeStatus.READY
            counts[derived.value] += 1

        return {
            "status": status,
            "started_at": _time_or_none(started_at, "started_at"),
            "pauses": [
                {
                    "paused_at": _format_time(pause["paused_at"], "paused_at"),
                    "resumed_at": _time_or_none(pause["resumed_at"], "resumed_at"),
                    "by": pause["by"],
                }
                for pause in pauses
            ],
            "running_seconds": running_seconds,
            "paused_seconds": paused_seconds,
            "nodes": {
                uuid: {
                    "runs": stats["runs"],
                    "runtime": stats["runtime"],
                    "last_started_at": _time_or_none(
                        stats["last_started_at"], "last_started_at"
                    ),
                    "last_finished_at": _time_or_none(
                        stats["last_finished_at"], "last_finished_at"
                    ),
                }
                for uuid, stats in nodes.items()
            },
            "counts": counts,
        }
```

How it maps to the spec (R8): `run_started` / `resumed` open a running interval when none is open; `paused` and the three end events close it; `paused` opens a pause only when none is open, taking `by` from the latest `pause_requested` since the previous pause opened; `resumed` closes an open pause; open intervals close at `now`; every interval length is clamped at 0.0 by `_seconds`; unknown event types and node events with `node is None` are skipped.

- [ ] **Step 5: Run the tests to verify they pass**

Run: `timeout 300 uv run pytest -q tests/test_run_state.py`
Expected: `43 passed`.

Run: `timeout 300 uv run pytest -q tests/`
Expected: all tests pass, no failures.

Run: `uv run ruff check . && uv run ruff format --check .`
Expected: `All checks passed!` and no file reported as "would be reformatted".

- [ ] **Step 6: Commit**

```bash
git add grafo/state.py tests/test_run_state.py
git commit -m "feat: add RunState.summary() computed from the event log"
```

---

## Self-review against the spec

| Spec item | Where |
|---|---|
| R1 names, exports, sorted `__all__`, no encoding import | Task 1 Steps 3-5; T1 `test_new_names_exported` |
| R2 fields, order, defaults, `SCHEMA` ClassVar, no shared defaults, frozen, keyword-only | Task 1 Step 4; T2 `test_dataclasses_frozen_and_keyword_only` |
| R3 time format (write `Z`, naive rejected naming field, read `Z`/offset/ms, 3.10-safe) | `_format_time` / `_parse_time`; T11 `test_time_format`, T9, T10 |
| R4 `to_dict()` keys, order, hooks only-set, copies | T3 `test_to_dict_exact_shape`, T6 `test_to_dict_and_from_dict_copy`, Review Focus 4 and 5 |
| R5 `from_dict()` mapping check, defaults, errors, copies | T4, T5, T8, T9, T10, T6 |
| R6 schema check first | T7 `test_from_dict_rejects_unknown_schema` |
| R7 `UnsupportedSchemaError(ValueError)`, `.schema`, messages | T1, T7, `test_schema_error_messages` |
| R8 `summary()` status, started_at, running/paused, pauses + `by`, clamping, per node, counts, `now` | Task 2; T12-T25 and Review Focus 1-3 |
| Spec file passes `ruff format --check .` | Task 1 Step 6 |
<!-- task-pipeline: validated -->
