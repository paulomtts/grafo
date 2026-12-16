"""Run-level state types for grafo.

Sibling cards add `NodeStatus` and `Event` to this module.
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
