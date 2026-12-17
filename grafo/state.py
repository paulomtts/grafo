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
      (a failure or a `stop_tree()` stopped the run first), or its last run
      raised `Pause` (it runs again on `resume()`).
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


def _key(data: Mapping[str, Any], key: str, where: str) -> Any:
    """`data[key]`, or ValueError naming the missing key and `where` it is."""
    if key not in data:
        raise ValueError(f"Invalid saved run: {where} is missing key {key!r}.")
    return data[key]


def _int(data: Mapping[str, Any], key: str, where: str) -> int:
    """`_key()` that also checks the value is an int (not a bool)."""
    value = _key(data, key, where)
    if type(value) is not int:
        raise ValueError(
            f"Invalid saved run: {where} key {key!r} must be an int, got {value!r}."
        )
    return value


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
      `"node_failed"`, `"pause_requested"` (appended by
      `TreeExecutor.pause()` or when a node raises `Pause`), `"paused"`
      (appended when a pausing run stops), `"resumed"` (appended by
      `TreeExecutor.resume()`), `"checkpoint_failed"` (appended when an
      `on_checkpoint` save cannot be taken or the hook raises),
      `"completed"`, `"failed"` or `"cancelled"`.
    - node: the node's uuid for node events; None for run events.
    - data: extra fields for the type, or None. `node_finished` has
      `{"runtime": float}`; `node_failed` and
      `checkpoint_failed` have `{"type": str, "message": str}`;
      `pause_requested` has `{"by": "host"}` (from `TreeExecutor.pause()`)
      or `{"by": <node uuid>}` (from a node that raised `Pause`).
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
        """
        Builds an `Event` from the dict `to_dict()` returns. A missing key, or
        a `seq` that is not an int, raises ValueError.
        """
        return _event_from_dict(data, "event")


def _event_from_dict(data: Any, where: str) -> Event:
    data = _require_mapping(data, "Event")
    return Event(
        seq=_int(data, "seq", where),
        at=_parse_time(_key(data, "at", where), "at"),
        type=_key(data, "type", where),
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
        return _hook_state_from_dict(data, "hook")


def _hook_state_from_dict(data: Any, where: str) -> HookState:
    data = _require_mapping(data, "HookState")
    return HookState(
        hook=_key(data, "hook", where), kwargs=copy.deepcopy(data.get("kwargs", {}))
    )


def _hook_to_dict(hook: HookState | None) -> dict[str, Any] | None:
    return None if hook is None else hook.to_dict()


def _hook_from_dict(data: Any, where: str = "hook") -> HookState | None:
    return None if data is None else _hook_state_from_dict(data, where)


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
        return _edge_from_dict(data, "edge")


def _edge_from_dict(data: Any, where: str) -> EdgeState:
    data = _require_mapping(data, "EdgeState")
    return EdgeState(
        parent=_key(data, "from", where),
        child=_key(data, "to", where),
        forward=data.get("forward"),
        on_before_forward=_hook_from_dict(
            data.get("on_before_forward"), f"{where} on_before_forward"
        ),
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
        return _error_from_dict(data, "error")


def _error_from_dict(data: Any, where: str) -> ErrorState:
    data = _require_mapping(data, "ErrorState")
    return ErrorState(
        node=data.get("node"),
        type=_key(data, "type", where),
        message=_key(data, "message", where),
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
        that is not a hook name raises ValueError. A missing required key, or
        a `runs` or `level` that is not an int, raises ValueError.
        """
        return _node_from_dict(data, "node")


def _node_from_dict(data: Any, where: str) -> NodeState:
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
    saved_hooks = {
        slot: _hook_from_dict(hooks.get(slot), f"{where} hook {slot!r}")
        for slot in _HOOK_SLOTS
    }
    return NodeState(
        task=_key(data, "task", where),
        status=NodeStatus(_key(data, "status", where)),
        runs=_int(data, "runs", where),
        level=_int(data, "level", where),
        timeout=data.get("timeout"),
        kwargs=copy.deepcopy(data.get("kwargs", {})),
        output=copy.deepcopy(data.get("output")),
        runtime=data.get("runtime", 0.0),
        **saved_hooks,
    )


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
        `data["schema"]` before reading any other key. A missing required key
        raises ValueError naming it and where it is, for example
        `Invalid saved run: node 'a' is missing key 'runs'.`; so does a node
        `runs` or `level`, or an event `seq`, that is not an int. Unknown
        extra keys are ignored.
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
            run_id=_key(data, "run_id", "run"),
            status=RunStatus(_key(data, "status", "run")),
            saved_at=_parse_time(_key(data, "saved_at", "run"), "saved_at"),
            description=data.get("description", ""),
            roots=list(data.get("roots", [])),
            nodes={
                uuid: _node_from_dict(node, f"node {uuid!r}")
                for uuid, node in nodes.items()
            },
            edges=[
                _edge_from_dict(edge, f"edge {index}")
                for index, edge in enumerate(data.get("edges", []))
            ],
            errors=[
                _error_from_dict(error, f"error {index}")
                for index, error in enumerate(data.get("errors", []))
            ],
            events=[
                _event_from_dict(event, f"event {index}")
                for index, event in enumerate(data.get("events", []))
            ],
        )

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
