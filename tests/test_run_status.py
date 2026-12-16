"""`TreeExecutor.status` tells a caller where a run is: not started, running,
or ended as completed, failed or cancelled."""

import json

import grafo
import grafo.state
from grafo import RunStatus

# --- RunStatus ---------------------------------------------------------------


def test_run_status_members_and_values():
    assert [(member.name, member.value) for member in RunStatus] == [
        ("CREATED", "created"),
        ("RUNNING", "running"),
        ("PAUSING", "pausing"),
        ("PAUSED", "paused"),
        ("COMPLETED", "completed"),
        ("FAILED", "failed"),
        ("CANCELLED", "cancelled"),
    ]
    assert RunStatus.COMPLETED == "completed"
    assert issubclass(RunStatus, str)


def test_run_status_serializes_as_its_value():
    assert json.dumps(RunStatus.COMPLETED) == '"completed"'
    assert RunStatus.COMPLETED.value == "completed"


def test_run_status_exported_from_package():
    assert "RunStatus" in grafo.__all__
    assert grafo.RunStatus is grafo.state.RunStatus
