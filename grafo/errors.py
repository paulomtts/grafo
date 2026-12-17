from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .state import RunStatus


class SafeExecutionError(Exception):
    """
    Exception raised when a method is called on a running node.
    """


class NotAsyncCallableError(Exception):
    """
    Exception raised when a method is called on a node that is not an async callable.
    """


class ForwardingOverrideError(Exception):
    """
    Exception raised when a node attempts to forward its output to a child that already has an argument with the same name.

    `node` and `slot` are set when `TreeExecutor.validate()` reports it: the uuid of the parent node and the edge, for example `forward['b']`. Otherwise they are None.
    """

    def __init__(
        self, message: str, *, node: str | None = None, slot: str | None = None
    ) -> None:
        super().__init__(message)
        self.node = node
        self.slot = slot


class ForwardingParameterError(Exception):
    """
    Exception raised when a node attempts to forward its output into a parameter that the child cannot accept.

    `node` and `slot` are set when `TreeExecutor.validate()` reports it: the uuid of the parent node and the edge, for example `forward['b']`. Otherwise they are None.
    """

    def __init__(
        self, message: str, *, node: str | None = None, slot: str | None = None
    ) -> None:
        super().__init__(message)
        self.node = node
        self.slot = slot


class AutoForwardError(Exception):
    """
    Exception raised when Node.AUTO forwarding cannot be resolved unambiguously.
    """


class MismatchChunkType(Exception):
    """
    Exception raised when a node's yield is a chunk of a different type than the node's output type.
    """


class UnregisteredTaskError(Exception):
    """
    Exception raised when a task or hook name (or function) is not found in its registry.
    """


class UnserializableNodeError(Exception):
    """
    Exception raised when `TreeExecutor.snapshot()` cannot save a node: its coroutine or one of its hooks is not registered (with `auto_register`: it cannot get an automatic name, or another function holds that name), or two different nodes share one uuid.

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


class PendingLambdaError(UnserializableValueError):
    """
    Exception raised by `TreeExecutor.restore()`, for a state that can go on, when a node that can run again (not done, or on a cycle) holds a `{"$lambda": ...}` marker in its kwargs, its hook kwargs or an `on_before_forward` kwargs, or when any node holds one in its `on_connect` / `on_disconnect` kwargs. Also raised by `run()`, `yielding()` and `resume()` before they would run a node that holds one; a node that a hook queues later fails with it.

    A save stores that marker for a lambda that read an output that was not final yet (the node had not finished, or it is on a cycle), so the lambda's value was not known. The lambda itself cannot be saved, so it cannot be rebuilt.

    `reads` holds the uuids of the nodes the lambda read. `path`, `node` and `slot` say where the marker is.
    """

    def __init__(
        self,
        message: str,
        *,
        path: str,
        node: str,
        slot: str,
        reads: list[str],
    ) -> None:
        super().__init__(message, path=path, node=node, slot=slot)
        self.reads = reads


class RestoredError(Exception):
    """
    Stands for an error loaded from a saved run by `TreeExecutor.restore()`. The original exception object is gone after a save; this keeps what was saved.

    `error_type` is the original exception's class name, for example `ValueError`. `traceback` is the saved traceback text. `str(error)` is the original message.
    """

    def __init__(self, message: str, *, error_type: str, traceback: str = "") -> None:
        super().__init__(message)
        self.error_type = error_type
        self.traceback = traceback


class UnsupportedSchemaError(ValueError):
    """
    Exception raised when a saved run's `schema` is missing or is not one this version of grafo reads.

    `schema` holds the value found, or None when the key was missing.
    """

    def __init__(self, message: str, *, schema: Any) -> None:
        super().__init__(message)
        self.schema = schema


class Pause(BaseException):
    """
    Control flow, not an error. Raise it inside a node, from its coroutine or
    one of its hooks, to pause the run: `raise grafo.Pause()`.

    It subclasses `BaseException` (like `asyncio.CancelledError`), not
    `Exception`, so an `except Exception:` block in the node does not catch it.

    The executor treats it as a pause request from that node, as if
    `TreeExecutor.pause()` had been called, but `pause_requested` has
    `data={"by": <node uuid>}`. The node is not done: it has no result, its
    children are not queued, and it goes back to READY. `run()`, `yielding()`
    or `resume()` returns with status PAUSED once the other running nodes
    finish, and `TreeExecutor.resume()` runs the node again from its start.
    Nothing is added to `errors`. Its message and arguments are not stored.
    """


class RunStatusError(RuntimeError):
    """
    Exception raised when a method is called while the run is in a status that does not allow it, for example `TreeExecutor.resume()` on a run that completed.

    `status` holds the run's status at the time of the call.
    """

    def __init__(self, message: str, *, status: "RunStatus") -> None:
        super().__init__(message)
        self.status = status


class ValidationError(Exception):
    """
    Exception raised by `TreeExecutor.validate()`, and by `run()`, `yielding()` and `resume()` when `on_checkpoint` is set, when the tree has problems that would make a checkpoint or a forward fail.

    `problems` holds every problem found, at least one, in the order they were found. Each is the exception the failing operation would raise (`UnserializableNodeError`, `UnserializableValueError`, `ForwardingOverrideError` or `ForwardingParameterError`), with `node` (a uuid) and `slot` set.
    """

    def __init__(self, message: str, *, problems: list[Exception]) -> None:
        super().__init__(message)
        self.problems = problems
