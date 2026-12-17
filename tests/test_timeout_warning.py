import contextlib
import logging
from collections.abc import Iterator

import pytest

from grafo import Node
from grafo._internal import logger as grafo_logger


async def _noop() -> None:
    return None


@contextlib.contextmanager
def _capture_grafo(caplog: pytest.LogCaptureFixture) -> Iterator[None]:
    """
    The `grafo` logger has propagate=False and its own handler, so on older
    pytest versions caplog does not see its records unless caplog's handler is
    attached directly. Newer pytest (9.x) already attaches it; in that case
    leave it alone, and only remove the handler if this function added it.
    """
    caplog.set_level(logging.WARNING, logger="grafo")
    added = caplog.handler not in grafo_logger.handlers
    if added:
        grafo_logger.addHandler(caplog.handler)
    try:
        yield
    finally:
        if added:
            grafo_logger.removeHandler(caplog.handler)


@pytest.fixture
def grafo_records(
    caplog: pytest.LogCaptureFixture,
) -> Iterator[pytest.LogCaptureFixture]:
    with _capture_grafo(caplog):
        yield caplog


def _no_timeout_warnings(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [
        record
        for record in caplog.records
        if record.name == "grafo"
        and record.levelno == logging.WARNING
        and "no timeout" in record.getMessage().lower()
    ]


def test_none_timeout_warns_that_no_timeout_is_applied(grafo_records):
    node = Node(coroutine=_noop, uuid="no-timeout-node", timeout=None)

    warnings = [
        record
        for record in grafo_records.records
        if record.name == "grafo" and record.levelno == logging.WARNING
    ]
    assert len(warnings) == 1
    message = warnings[0].getMessage()
    assert "no-timeout-node" in message
    assert "No timeout will be applied" in message
    assert "may run indefinitely" in message
    assert "60" not in message
    assert "Defaulting" not in message
    # Behaviour unchanged: the value is kept as given, so no wait_for is applied.
    assert node._timeout is None


def test_zero_timeout_still_warns(grafo_records):
    Node(coroutine=_noop, uuid="zero-timeout-node", timeout=0)

    warnings = _no_timeout_warnings(grafo_records)
    assert len(warnings) == 1
    message = warnings[0].getMessage()
    assert "zero-timeout-node" in message
    assert "No timeout will be applied" in message


def test_default_timeout_does_not_warn(grafo_records):
    # Positive control: proves capture is wired, so the assertion below
    # cannot pass just because no records were captured at all.
    Node(coroutine=_noop, uuid="control-node", timeout=None)
    assert len(_no_timeout_warnings(grafo_records)) == 1
    grafo_records.clear()

    node = Node(coroutine=_noop, uuid="default-timeout-node")

    assert _no_timeout_warnings(grafo_records) == []
    assert node._timeout == 60.0


def test_fixture_restores_grafo_handlers(caplog):
    before = list(grafo_logger.handlers)
    with _capture_grafo(caplog):
        assert caplog.handler in grafo_logger.handlers
    assert grafo_logger.handlers == before
