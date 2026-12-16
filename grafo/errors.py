from typing import Any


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
    """


class ForwardingParameterError(Exception):
    """
    Exception raised when a node attempts to forward its output into a parameter that the child cannot accept.
    """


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


class UnserializableValueError(Exception):
    """
    Exception raised when a value cannot be encoded to JSON-safe data, or data cannot be decoded back.

    `path` names where the value sits inside the top-level value, for example `$['kwargs']['router_node'][1]`.
    """

    def __init__(self, message: str, *, path: str) -> None:
        super().__init__(message)
        self.path = path


class UnsupportedSchemaError(ValueError):
    """
    Exception raised when a saved run's `schema` is missing or is not one this version of grafo reads.

    `schema` holds the value found, or None when the key was missing.
    """

    def __init__(self, message: str, *, schema: Any) -> None:
        super().__init__(message)
        self.schema = schema
