"""Checkpoint a Grafo run to a file, stop, and resume it in a new process.

Run it twice, as two separate processes:

    python examples/checkpoint_restore.py start run.json
    python examples/checkpoint_restore.py resume run.json

`start` builds the tree, saves the run to `run.json` after every node, and
pauses the tree after the first node (as if the host were shutting down).
`resume` is a fresh process: it loads `run.json`, restores the executor and
runs the rest of the tree to completion.
"""

import asyncio
import json
import sys
from pathlib import Path

import grafo
from grafo import Node, RunState, TreeExecutor

# --- the tasks -------------------------------------------------------------
# Every coroutine in a run you save is registered by name, so a new process
# can find it again. Importing this module registers them.


@grafo.task("load_orders")
async def load_orders(day: str) -> list[int]:
    return [40, 25, 10]


@grafo.task("total")
async def total(orders: list[int]) -> int:
    return sum(orders)


@grafo.task("count")
async def count(orders: list[int]) -> int:
    return len(orders)


@grafo.task("report")
async def report(total: int, count: int) -> str:
    return f"{count} orders, total {total}"


async def build_tree() -> list[Node]:
    """load -> (total, count) -> report.

    Every node gets an explicit uuid: restore() matches nodes by uuid.
    """
    load = Node[list](load_orders, uuid="load", kwargs={"day": "2026-12-16"})
    total_node = Node[int](total, uuid="total")
    count_node = Node[int](count, uuid="count")
    report_node = Node[str](report, uuid="report")
    await load.connect(total_node, forward="orders")
    await load.connect(count_node, forward="orders")
    await total_node.connect(report_node, forward="total")
    await count_node.connect(report_node, forward="count")
    return [load]


def save_to(path: Path):
    """An on_checkpoint hook: write each new snapshot to `path` as JSON."""

    async def save(state: RunState) -> None:
        path.write_text(json.dumps(state.to_dict(), indent=2))

    return save


def show(state: RunState) -> None:
    for uuid in sorted(state.nodes):
        node = state.nodes[uuid]
        print(f"  {uuid:<7} {node.status.value:<8} output={node.output!r}")


# --- first process ---------------------------------------------------------


async def start(path: Path) -> None:
    save = save_to(path)
    executor: TreeExecutor | None = None

    async def save_and_stop_after_first_node(state: RunState) -> None:
        await save(state)
        # Simulate a shutdown request once "load" has finished. pause() only
        # sets a flag: nodes already running finish, no new node starts.
        if state.nodes["load"].status.value == "done":
            executor.pause()

    executor = TreeExecutor(
        uuid="orders-report",
        roots=await build_tree(),
        on_checkpoint=save_and_stop_after_first_node,
    )
    await executor.run()
    print(f"first process: run is {executor.status.value}, saved to {path.name}")
    show(executor.snapshot())


# --- second process --------------------------------------------------------


async def resume(path: Path) -> None:
    state = RunState.from_dict(json.loads(path.read_text()))
    executor = TreeExecutor.restore(state, on_checkpoint=save_to(path))
    print(f"second process: restored a {executor.status.value} run")
    await executor.resume()
    final = executor.snapshot()
    print(f"second process: run is {executor.status.value}")
    show(final)
    counts = final.summary()["counts"]
    print(f"  node counts: {counts}")


def main(argv: list[str]) -> None:
    if len(argv) != 3 or argv[1] not in ("start", "resume"):
        sys.exit(f"usage: {argv[0]} start|resume <file.json>")
    path = Path(argv[2])
    asyncio.run(start(path) if argv[1] == "start" else resume(path))


if __name__ == "__main__":
    main(sys.argv)
