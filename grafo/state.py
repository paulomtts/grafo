"""Run-level and node-level state types for grafo.

A sibling card adds `Event` to this module.
"""

from enum import Enum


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
