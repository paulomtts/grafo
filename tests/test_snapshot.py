"""`TreeExecutor.snapshot()` saves the whole run, at any time, as one
`RunState` of JSON-safe data: the nodes, their encoded inputs and outputs,
the registered names of their functions, the edges as they are now, the
errors with the node that raised each one, and the event log."""

import pytest

import grafo
import grafo.errors
from grafo import UnserializableNodeError, UnserializableValueError

# --- Error class and exports (unit) -------------------------------------------


def test_unserializable_node_error_exported():
    assert grafo.UnserializableNodeError is grafo.errors.UnserializableNodeError
    assert "UnserializableNodeError" in grafo.__all__
    assert grafo.__all__ == sorted(grafo.__all__)

    error = UnserializableNodeError("m", node="a", slot="coroutine")
    assert error.node == "a"
    assert error.slot == "coroutine"
    assert str(error) == "m"

    with pytest.raises(TypeError):
        UnserializableNodeError("m", "a", "coroutine")  # type: ignore[misc]


def test_unserializable_value_error_node_and_slot_optional():
    plain = UnserializableValueError("m", path="$")
    assert plain.path == "$"
    assert plain.node is None
    assert plain.slot is None

    named = UnserializableValueError("m", path="$['o']", node="a", slot="kwargs")
    assert named.path == "$['o']"
    assert named.node == "a"
    assert named.slot == "kwargs"
