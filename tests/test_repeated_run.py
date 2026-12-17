"""run() and yielding() called again on a live executor whose run ended.

Grafo 0.3.7 allowed any number of further calls. 0.4.0 started counting the
stop sentinels already queued but never reset that count for a new set of
workers, so the third call left its workers without a sentinel and hung.
"""

import asyncio

import pytest

from grafo import Node, TreeExecutor


async def _one() -> int:
    return 1


@pytest.mark.asyncio
async def test_run_can_be_called_again_and_again():
    executor = TreeExecutor(roots=[Node(_one, uuid="a")])
    for _ in range(4):
        await asyncio.wait_for(executor.run(), timeout=2.0)


@pytest.mark.asyncio
async def test_yielding_can_be_called_again_and_again():
    executor = TreeExecutor(roots=[Node(_one, uuid="a")])

    async def drain() -> None:
        async for _ in executor.yielding():
            pass

    for _ in range(4):
        await asyncio.wait_for(drain(), timeout=2.0)
