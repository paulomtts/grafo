"""Run-level and node-level state types for grafo, and the `Event` entries
of a `TreeExecutor`'s event log."""

from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import Any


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
