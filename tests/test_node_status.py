"""`Node.status` and `Node.runs` tell a caller where each node is in a run
(never queued, queued, running, finished, failed) and how many times it
started. Only `TreeExecutor` changes them."""

import json

import pytest

import grafo
import grafo.state
from grafo import Node, NodeStatus
from grafo.errors import SafeExecutionError


async def ok(node: Node) -> str:
    return node.uuid


# --- NodeStatus and the Node attributes (unit) --------------------------------


def test_node_status_members_and_values():
    assert [(member.name, member.value) for member in NodeStatus] == [
        ("PENDING", "pending"),
        ("READY", "ready"),
        ("RUNNING", "running"),
        ("DONE", "done"),
        ("FAILED", "failed"),
    ]
    assert issubclass(NodeStatus, str)
    assert NodeStatus.DONE == "done"
    assert NodeStatus.DONE.value == "done"
    assert json.dumps(NodeStatus.DONE) == '"done"'


def test_node_status_exported_from_package():
    assert "NodeStatus" in grafo.__all__
    assert grafo.NodeStatus is grafo.state.NodeStatus
    assert grafo.__all__ == sorted(grafo.__all__)


def test_new_node_is_pending_with_zero_runs():
    node = Node(coroutine=ok, uuid="fresh")
    assert node.status is NodeStatus.PENDING
    assert node.runs == 0


def test_status_and_runs_writable_while_running():
    node = Node(coroutine=ok, uuid="busy")
    node._is_running = True
    try:
        node.status = NodeStatus.DONE
        node.runs = 3
        assert node.status is NodeStatus.DONE
        assert node.runs == 3
        with pytest.raises(SafeExecutionError):
            node.uuid = "x"
    finally:
        node._is_running = False
    assert node.uuid == "busy"
