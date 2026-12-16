"""`TreeExecutor.resume()` runs a FAILED or PAUSED run again from where it
stopped. The nodes to run are worked out from the graph and the event log
(`_ready_nodes`), never read from a queue: failed nodes, nodes whose last run
started and did not finish, roots that never ran, and nodes whose parents all
finished after the node last started. The event log goes on with one
`resumed` event and stays gapless however many times the run is resumed."""

import pytest

import grafo
import grafo.errors
from grafo import RunStatus, RunStatusError

# --- RunStatusError (unit) ------------------------------------------------------


def test_run_status_error_exported():
    assert grafo.RunStatusError is grafo.errors.RunStatusError
    assert "RunStatusError" in grafo.__all__
    assert grafo.__all__ == sorted(grafo.__all__)
    assert issubclass(RunStatusError, RuntimeError)

    error = RunStatusError("m", status=RunStatus.COMPLETED)

    assert str(error) == "m"
    assert error.status is RunStatus.COMPLETED
    with pytest.raises(TypeError):
        RunStatusError("m", RunStatus.COMPLETED)
