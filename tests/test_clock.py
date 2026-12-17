"""`TreeExecutor(clock=...)` lets a caller control the wall-clock time the
executor reads. `_now()` is the only place that reads it, and it always
returns an aware UTC `datetime`. Node runtimes are measured with
`time.perf_counter()`, so a wall-clock jump cannot make them wrong."""

import asyncio
import functools
from datetime import date, datetime, timedelta, timezone, tzinfo

import pytest
from conftest import create_node

from grafo import Node, TreeExecutor

FIXED = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)


class NoOffset(tzinfo):
    """A tzinfo that does not know its offset: datetimes using it are naive."""

    def utcoffset(self, dt):
        return None

    def tzname(self, dt):
        return None

    def dst(self, dt):
        return None


def test_fixed_fake_clock_is_used():
    calls = []

    def clock() -> datetime:
        calls.append(None)
        return FIXED

    executor = TreeExecutor(clock=clock)
    first = executor._now()
    assert first == FIXED
    assert first.tzinfo is timezone.utc
    assert len(calls) == 1
    executor._now()
    assert len(calls) == 2


def test_naive_datetime_raises_value_error():
    executor = TreeExecutor(clock=lambda: datetime(2026, 1, 1))
    with pytest.raises(ValueError, match="timezone-aware"):
        executor._now()


def test_tzinfo_without_offset_raises_value_error():
    executor = TreeExecutor(clock=lambda: datetime(2026, 1, 1, tzinfo=NoOffset()))
    with pytest.raises(ValueError, match="timezone-aware"):
        executor._now()


def test_non_utc_aware_is_converted_to_utc():
    plus_five = timezone(timedelta(hours=5))
    executor = TreeExecutor(clock=lambda: datetime(2026, 1, 1, 12, 0, tzinfo=plus_five))
    result = executor._now()
    assert result == datetime(2026, 1, 1, 7, 0, tzinfo=timezone.utc)
    assert result.tzinfo is timezone.utc
    assert result.utcoffset() == timedelta(0)

    minus_three = timezone(timedelta(hours=-3))
    executor = TreeExecutor(
        clock=lambda: datetime(2026, 1, 1, 22, 0, tzinfo=minus_three)
    )
    result = executor._now()
    assert result == datetime(2026, 1, 2, 1, 0, tzinfo=timezone.utc)
    assert result.tzinfo is timezone.utc
    assert (result.year, result.month, result.day, result.hour) == (2026, 1, 2, 1)


def test_default_clock_is_aware_utc_now():
    executor = TreeExecutor()
    before = datetime.now(timezone.utc)
    result = executor._now()
    after = datetime.now(timezone.utc)
    assert result.tzinfo is timezone.utc
    assert before <= result <= after


@pytest.mark.parametrize(
    "value",
    [date(2026, 1, 1), 1.5, None, "2026-01-01"],
    ids=["date", "float", "none", "str"],
)
def test_non_datetime_raises_type_error(value):
    executor = TreeExecutor(clock=lambda: value)
    with pytest.raises(TypeError, match=type(value).__name__):
        executor._now()


def test_clock_exception_propagates():
    def clock() -> datetime:
        raise RuntimeError("boom")

    executor = TreeExecutor(clock=clock)
    with pytest.raises(RuntimeError, match="boom"):
        executor._now()


def test_constructor_does_not_call_clock():
    def clock() -> datetime:
        raise AssertionError("the constructor must not call the clock")

    TreeExecutor(clock=clock)

    executor = TreeExecutor("id", "desc", [])
    assert executor.name == "id"
    assert executor.description == "desc"
    assert executor.roots == []


def test_non_callable_clock_fails_on_now_not_construction():
    executor = TreeExecutor(clock=FIXED)
    with pytest.raises(TypeError):
        executor._now()


def test_now_does_not_change_executor_state():
    executor = TreeExecutor(clock=lambda: FIXED)
    status = executor.status
    executor._now()
    assert executor.status is status
    assert executor.errors == []


def test_datetime_subclass_is_accepted_and_converted():
    class MyDatetime(datetime):
        pass

    value = MyDatetime(2026, 1, 1, 12, 0, tzinfo=timezone(timedelta(hours=2)))
    result = TreeExecutor(clock=lambda: value)._now()
    assert result == datetime(2026, 1, 1, 10, 0, tzinfo=timezone.utc)
    assert result.tzinfo is timezone.utc


def test_zoneinfo_clock_is_converted_to_the_right_instant():
    zoneinfo = pytest.importorskip("zoneinfo")
    try:
        sao_paulo = zoneinfo.ZoneInfo("America/Sao_Paulo")
    except zoneinfo.ZoneInfoNotFoundError:
        pytest.skip("no time zone database on this machine")
    value = datetime(2026, 1, 15, 9, 0, tzinfo=sao_paulo)
    result = TreeExecutor(clock=lambda: value)._now()
    assert result == datetime(2026, 1, 15, 12, 0, tzinfo=timezone.utc)
    assert result.tzinfo is timezone.utc


def test_utc_microseconds_survive():
    value = datetime(2026, 1, 1, 0, 0, 0, 123456, tzinfo=timezone.utc)
    result = TreeExecutor(clock=lambda: value)._now()
    assert result == value
    assert result.microsecond == 123456


def test_bound_method_and_partial_clocks_work():
    class Source:
        def __init__(self, value: datetime):
            self.value = value

        def read(self) -> datetime:
            return self.value

    assert TreeExecutor(clock=Source(FIXED).read)._now() == FIXED

    def at(value: datetime) -> datetime:
        return value

    assert TreeExecutor(clock=functools.partial(at, FIXED))._now() == FIXED


async def sleep_then_return(node: Node) -> str:
    await asyncio.sleep(0.05)
    return node.uuid


async def yield_twice(node: Node):
    yield f"{node.uuid} 0"
    yield f"{node.uuid} 1"


async def sleep_then_fail(node: Node) -> str:
    await asyncio.sleep(0.02)
    raise ValueError(f"{node.uuid} failed")


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["run", "yielding"])
async def test_runtime_uses_perf_counter(monkeypatch, mode):
    ticks = []

    def fake_perf_counter() -> float:
        ticks.append(None)
        return 100.0 + 0.25 * (len(ticks) - 1)

    monkeypatch.setattr("grafo.components.time.perf_counter", fake_perf_counter)
    if mode == "run":
        node = create_node("perf", sleep_then_return)
        await node.run()
    else:
        node = create_node("perf", yield_twice)
        async for _ in node.run_yielding():
            pass
    assert node.metadata.runtime == pytest.approx(0.25)


@pytest.mark.asyncio
async def test_runtime_is_seconds_in_real_run():
    root = create_node("root", sleep_then_return)
    executor = TreeExecutor(uuid="tree", roots=[root])
    await executor.run()
    assert isinstance(root.metadata.runtime, float)
    assert 0.04 <= root.metadata.runtime < 1.0


@pytest.mark.asyncio
async def test_runtime_set_when_node_fails():
    node = create_node("bad", sleep_then_fail)
    with pytest.raises(ValueError, match="bad failed"):
        await node.run()
    assert isinstance(node.metadata.runtime, float)
    assert node.metadata.runtime >= 0.01


@pytest.mark.asyncio
async def test_nested_executor_runtimes_are_non_negative():
    inner_root = create_node("inner", sleep_then_return)

    async def run_inner_tree(node: Node) -> str:
        inner = TreeExecutor(uuid="inner tree", roots=[inner_root])
        await inner.run()
        return node.uuid

    outer_root = create_node("outer", run_inner_tree)
    await TreeExecutor(uuid="outer tree", roots=[outer_root]).run()
    assert inner_root.metadata.runtime >= 0.04
    assert outer_root.metadata.runtime >= inner_root.metadata.runtime
