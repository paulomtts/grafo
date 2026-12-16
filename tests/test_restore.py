"""`TreeExecutor.restore(state)` builds a new executor that holds the run a
`RunState` saved: the same nodes, edges, forward targets, hooks, errors, event
log and status, with every task and hook looked up again by its registered
name. It runs nothing and never reads the clock, so `snapshot()` on the
restored executor gives back the state it was restored from."""

import asyncio
import json
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

import pytest

import grafo
import grafo.errors
from grafo import (
    ErrorState,
    HookRegistry,
    NodeState,
    NodeStatus,
    RestoredError,
    RunState,
    TaskRegistry,
    TreeExecutor,
)

START = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)


class TickClock:
    """A fake clock: the n-th call (n from 0) returns START + n seconds."""

    def __init__(self) -> None:
        self.calls = 0

    def __call__(self) -> datetime:
        value = START + timedelta(seconds=self.calls)
        self.calls += 1
        return value


class FixedClock:
    """A fake clock that always returns START. Counts its calls."""

    def __init__(self) -> None:
        self.calls = 0

    def __call__(self) -> datetime:
        self.calls += 1
        return START


class DecimalCodec:
    """Saves a Decimal as its string."""

    def encode(self, value: Any) -> Any:
        return str(value)

    def decode(self, data: Any) -> Any:
        return Decimal(data)


@pytest.fixture(autouse=True)
def clean_registries():
    TaskRegistry.clear()
    HookRegistry.clear()
    yield
    TaskRegistry.clear()
    HookRegistry.clear()


def registered_task(name: str) -> Callable[..., Any]:
    """A new coroutine function that returns `name`, registered as `name`."""

    async def coroutine(**kwargs: Any) -> str:
        return name

    TaskRegistry.register(name, coroutine)
    return coroutine


def registered_hook(name: str) -> Callable[..., Any]:
    """A new hook that does nothing, registered as `name`. Takes any arguments,
    so it also works as an `on_before_forward` hook."""

    async def callback(*args: Any, **kwargs: Any) -> None:
        return None

    HookRegistry.register(name, callback)
    return callback


async def drive(executor: TreeExecutor) -> list:
    """Run the tree, failing the test after 3 seconds."""
    return await asyncio.wait_for(executor.run(), timeout=3.0)


def roundtrip(state: RunState) -> RunState:
    """`state` after `to_dict()`, a JSON text round trip and `from_dict()`."""
    return RunState.from_dict(json.loads(json.dumps(state.to_dict(), allow_nan=False)))


def saved_node(task: str = "t", **fields: Any) -> NodeState:
    """A hand-built `NodeState`: pending, never run, level 0, timeout 5."""
    values: dict[str, Any] = {
        "task": task,
        "status": NodeStatus.PENDING,
        "runs": 0,
        "level": 0,
        "timeout": 5,
    }
    values.update(fields)
    return NodeState(**values)


def without_saved_at(state: RunState) -> dict[str, Any]:
    """`state.to_dict()` without the `saved_at` key."""
    data = state.to_dict()
    del data["saved_at"]
    return data


# --- RestoredError and snapshot() (unit) ---------------------------------------


def test_restored_error_exported():
    assert grafo.RestoredError is grafo.errors.RestoredError
    assert "RestoredError" in grafo.__all__
    assert grafo.__all__ == sorted(grafo.__all__)

    error = RestoredError("boom", error_type="ValueError", traceback="tb")

    assert isinstance(error, Exception)
    assert str(error) == "boom"
    assert error.error_type == "ValueError"
    assert error.traceback == "tb"
    assert RestoredError("boom", error_type="ValueError").traceback == ""
    with pytest.raises(TypeError):
        RestoredError("boom", "ValueError")


def test_snapshot_saves_restored_error_type_and_traceback():
    executor = TreeExecutor(clock=FixedClock())
    executor.errors.append(
        RestoredError("m", error_type="TimeoutError", traceback="tb")
    )

    state = executor.snapshot()

    assert state.errors == [
        ErrorState(node=None, type="TimeoutError", message="m", traceback="tb")
    ]
