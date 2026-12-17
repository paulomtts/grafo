import asyncio
import asyncio.log
import inspect
import time
from collections.abc import AsyncGenerator, Callable
from dataclasses import replace
from datetime import datetime, timezone
from typing import Any, Generic, TypeVar
from uuid import uuid4

from grafo._internal import logger

from .components import Chunk, Node
from .state import Event, NodeStatus, RunStatus

N = TypeVar("N")


class TreeExecutor(Generic[N]):
    """
    Processes a tree of nodes concurrently. Rules:
    - Each node is processed by a worker.
    - A worker executes the coroutine of a node and enqueues its children.
    - A worker stops when it receives a None from the queue.
    - The executor stops when all workers have stopped.

    Args:
        uuid: The UUID of the executor.
        description: The description of the executor.
        roots: The root node(s) of the tree. Can be a single Node or a list of Nodes.
        clock: Optional; a callable with no arguments that returns the current
            time as a timezone-aware datetime. Defaults to
            `datetime.now(timezone.utc)`. The executor reads wall-clock time only
            through it, converted to UTC. It is not called at construction.
    """

    def __init__(
        self,
        uuid: str | None = None,
        description: str | None = "",
        roots: list[Node] | None = None,
        clock: Callable[[], datetime] | None = None,
    ):
        self._uuid = uuid or str(uuid4())
        self._description = description
        self._roots = roots or []
        self._clock = clock

        self._workers = []
        self._busy = 0  # ? REASON: workers currently inside node.run(), never removable
        self._output: list[Node[N]] = []
        self._errors = []

        self._queue = asyncio.Queue()
        self._enqueued_nodes = set()  # ? REASON: avoid duplicate nodes being enqueued
        self._lock = asyncio.Lock()
        self._stop: asyncio.Event = asyncio.Event()
        # ? REASON: stop sentinels already queued. Once any are queued the pool
        # must not resize: its own pops and sentinels would mix with them and
        # leave some unconsumed, so queue.join() would never return.
        self._stop_sentinels = 0
        self._status: RunStatus = RunStatus.CREATED
        self._events: list[Event] = []
        self._terminal_logged = False  # ? REASON: one terminal event per executor

    def __repr__(self):
        expression = (
            f"UUID: {self._uuid}\nDescription: {self._description}\nStructure:\n"
        )
        for root in self._roots:
            expression += f"\tRoot {root.uuid}:\n"
            branch_expression, _ = self.__branch_depth_first_search(root)
            expression += branch_expression
        return expression

    @property
    def name(self):
        return self._uuid

    @property
    def description(self) -> str:
        return self._description or ""

    @property
    def roots(self) -> list[Node]:
        return self._roots

    @property
    def errors(self) -> list[Exception]:
        return self._errors

    @property
    def status(self) -> RunStatus:
        """Where the run is. Read-only; reading it never changes state."""
        return self._status

    @property
    def events(self) -> list[Event]:
        """
        The run's event log, oldest first. Read-only; each read returns a new
        list and new `data` dicts, so changing them does not change the log.
        Reading it never changes state and never calls the clock.
        """
        return [
            event if event.data is None else replace(event, data=dict(event.data))
            for event in self._events
        ]

    def _now(self) -> datetime:
        """
        The current time as an aware UTC datetime. The only place the executor
        reads wall-clock time. Calls the clock once.

        Raises:
            TypeError: the clock did not return a `datetime.datetime`.
            ValueError: the clock returned a naive datetime.
        """
        if self._clock is None:
            return datetime.now(timezone.utc)
        result = self._clock()
        if not isinstance(result, datetime):
            raise TypeError(
                f"clock must return a datetime.datetime, got {type(result).__name__}"
            )
        if result.tzinfo is None or result.utcoffset() is None:
            raise ValueError(
                f"clock must return a timezone-aware datetime, got naive {result!r}"
            )
        return result.astimezone(timezone.utc)

    def __stamp(self) -> datetime:
        """
        Reads the clock once for one event. If the clock fails and the log
        already has an event, the error is recorded and the tree stops like a
        node failure, and the previous event's time is used. With an empty log
        there is no previous time, so the error propagates.
        """
        try:
            return self._now()
        except Exception as e:
            if not self._events:
                raise
            # ? REASON: a worker killed here would never consume its stop
            # sentinel and queue.join() would wait forever. Record the error and
            # stop the tree like a node failure instead.
            self._errors.append(e)
            logger.error(f"Clock failed: {e}", exc_info=True)
            self._stop.set()
            return self._events[-1].at

    def __append(
        self,
        at: datetime,
        kind: str,
        node: str | None = None,
        data: dict[str, Any] | None = None,
    ) -> None:
        """Appends one event. Synchronous, so seq never has a gap or a duplicate."""
        self._events.append(
            Event(seq=len(self._events) + 1, at=at, type=kind, node=node, data=data)
        )

    def __log(
        self, kind: str, node: str | None = None, data: dict[str, Any] | None = None
    ) -> None:
        """Reads the clock and appends one event."""
        self.__append(self.__stamp(), kind, node, data)

    def __branch_depth_first_search(
        self, node: Node, expression: str = "", leaf_nodes: list[Node] | None = None
    ):
        if leaf_nodes is None:
            leaf_nodes = []
        if len(node.children) == 0:
            leaf_nodes.append(node)
        for child in node.children:
            expression += f"\t\t{node.uuid} -> {child.uuid}\n"
            expression, childless_nodes = self.__branch_depth_first_search(
                child, expression
            )
            leaf_nodes.extend(childless_nodes)
        return expression, leaf_nodes

    async def __set_initial_workers(self):
        """
        Sets the initial number of workers based on the number of root nodes.
        """
        self._workers = [
            asyncio.create_task(self.__worker())
            for _ in range(max(len(self._workers), len(self._roots)))
        ]

    async def __adjust_dynamic_workers(self, node: Node):
        """
        Adjusts the number of workers based on the queue size and current worker count.
        """
        async with self._lock:
            if self._stop_sentinels:
                return
            if self._queue.qsize() > len(self._workers):
                workers_to_add = len(node.children)
                for _ in range(workers_to_add):
                    self._workers.append(asyncio.create_task(self.__worker()))
                logger.debug(
                    f"Added {workers_to_add} workers. Current workers: {len(self._workers)}"
                )
            else:
                # ? REASON: a worker still inside node.run() is busy, not idle, and
                # must never be targeted by a sentinel -- only the idle count is a
                # safe upper bound on how many workers can exit right now.
                idle = len(self._workers) - self._busy
                workers_to_remove = max(0, idle - self._queue.qsize())
                for _ in range(workers_to_remove):
                    self._queue.put_nowait(None)
                    self._workers.pop()
                logger.debug(
                    f"Removed {workers_to_remove} workers. Current workers: {len(self._workers)}"
                )

    def __enqueue(self, node: Node) -> None:
        """Puts a node on the work queue and marks it READY."""
        node.status = NodeStatus.READY
        self._enqueued_nodes.add(node)
        self._queue.put_nowait(node)

    async def __worker(self):
        """
        A worker that executes the work contained in a Node.
        """
        while True:
            node: Node = await self._queue.get()
            if node is None:
                self._queue.task_done()
                break
            if self._stop.is_set():
                # ? REASON: stop means "run no more nodes", not "exit". Keep
                # draining so queue.join() returns; workers exit only on the
                # None sentinels, which keeps every sentinel consumed.
                self._queue.task_done()
                self._enqueued_nodes.discard(node)
                continue

            self._busy += 1
            node.status = NodeStatus.RUNNING
            node.runs += 1
            try:
                self.__log("node_started", node.uuid)
                # Run the node
                logger.info(
                    f"{'|   ' * node.metadata.level}\033[4m\033[93mRunning\033[0m {node}"
                )
                if inspect.isasyncgenfunction(node.coroutine):
                    async for result in node.run_yielding():
                        self._output.append(result)
                else:
                    await node.run()
                    self._output.append(node)
                node.status = NodeStatus.DONE
                self.__log(
                    "node_finished", node.uuid, {"runtime": node.metadata.runtime}
                )

                # Enqueue children only when all of each child's parents have completed
                for child in node.children:
                    if self._stop.is_set():
                        break
                    if child not in self._enqueued_nodes and all(
                        e.is_set() for e in child._parent_events
                    ):
                        self.__enqueue(child)
                logger.info(
                    f"{'|   ' * (node.metadata.level - 1) + ('|   ' if node.metadata.level > 0 else '')}\033[92m\033[4mCompleted\033[0m {node} in {node.metadata.runtime} seconds"
                )
            except Exception as e:  # noqa: BLE001 - isolate failing node coroutines; errors are recorded in executor.errors
                node.status = NodeStatus.FAILED
                self.__log(
                    "node_failed",
                    node.uuid,
                    {"type": type(e).__name__, "message": str(e)},
                )
                self._errors.append(e)
                logger.error(
                    f"{'|   ' * (node.metadata.level - 1) + ('|---' if node.metadata.level > 0 else '')}\033[4;31mError\033[0m on {node}: {e}",
                    exc_info=True,
                )
                self._stop.set()
            finally:
                self._busy -= 1  # before adjust, so this worker already reads as idle
                self._queue.task_done()
                self._enqueued_nodes.remove(node)
                await self.__adjust_dynamic_workers(node)

    def get_leaves(self) -> list[Node[N]]:
        """
        Returns the leaf nodes of the tree.

        ATTENTION: The node states are returned as they were during the time of this method's execution.
        """
        leaf_nodes = []
        for root in self._roots:
            _, branch_leaf_nodes = self.__branch_depth_first_search(root)
            for leaf in branch_leaf_nodes:
                if leaf not in leaf_nodes:
                    leaf_nodes.append(leaf)
        return leaf_nodes

    async def __shutdown(self):
        """
        Stops the tree: no new node starts, and each worker gets one None
        sentinel. Workers that already got theirs get no second one, because
        an unconsumed sentinel would keep queue.join() waiting forever.
        """
        self._stop.set()
        for _ in range(len(self._workers) - self._stop_sentinels):
            self._queue.put_nowait(None)
        self._stop_sentinels = max(self._stop_sentinels, len(self._workers))

    def __mark_running(self, at: datetime | None):
        """
        CREATED -> RUNNING, and appends `run_started` stamped `at`. A run
        stopped before it started stays CANCELLED and appends nothing.
        """
        if self._status is RunStatus.CREATED:
            self._status = RunStatus.RUNNING
            self.__append(at, "run_started")

    def __mark_ended(self):
        """
        Decides the terminal status when a run ends. A node error gives FAILED,
        even after a user stop. Otherwise RUNNING becomes COMPLETED and
        CANCELLED stays CANCELLED. A terminal status never changes again.
        """
        if self._terminal_logged:
            return
        if self._status not in (RunStatus.RUNNING, RunStatus.CANCELLED):
            return
        at = self.__stamp()  # ? REASON: before the decision, so a clock error FAILs
        if self._errors:
            self._status = RunStatus.FAILED
        elif self._status is RunStatus.RUNNING:
            self._status = RunStatus.COMPLETED
        self._terminal_logged = True
        self.__append(at, self._status.value)

    async def stop_tree(self) -> None:
        """
        Gracefully stops all workers. Running nodes finish; no new node starts.

        Sets `status` to CANCELLED at once when the run has not ended yet
        (CREATED or RUNNING). A node error recorded by the end of the run
        still turns it into FAILED. After the run has ended, `status` does
        not change.
        """
        await self.__shutdown()
        if self._status in (RunStatus.CREATED, RunStatus.RUNNING):
            self._status = RunStatus.CANCELLED

    async def run(self) -> list[Node[N] | Chunk[N]]:
        """C = TypeVar("C")
        Runs the tree with the specified number of workers.
        """
        levels = []
        for root in self._roots:
            levels.append(root.metadata.level)
        base_level = min(levels)

        # ? REASON: read the clock before any root is queued or any worker
        # exists, so a failing clock leaves the executor untouched.
        started_at = self.__stamp() if self._status is RunStatus.CREATED else None
        for root in self._roots:
            self.__enqueue(root)

        await self.__set_initial_workers()

        if len(self._workers) == 0:
            raise ValueError("No workers were created.")
        self.__mark_running(started_at)

        logger.info(
            f"{'|   ' * (base_level - 1) + ('|---' if base_level > 0 else '')}\033[4m\033[90mRunning {f'{self._uuid}' if self._uuid else ''} with {len(self._roots)} root node(s)...\033[0m"
        )
        start_time = time.perf_counter()

        await self._queue.join()
        await self.__shutdown()
        await asyncio.gather(*self._workers, return_exceptions=True)
        self.__mark_ended()

        end_time = time.perf_counter()
        logger.info(
            f"{'|   ' * (base_level - 1) + ('|---' if base_level > 0 else '')}\033[4m\033[90m{self._uuid} complete in {end_time - start_time:.2f} seconds.\033[0m"
        )
        return self._output

    async def yielding(
        self,
        latency: float = 0.01,
    ) -> AsyncGenerator[Node[N] | Chunk[N], None]:
        """
        Runs the tree with the specified number of workers and yields results as they are set.
        """
        levels = []
        for root in self._roots:
            levels.append(root.metadata.level)
        base_level = min(levels)

        # ? REASON: read the clock before any root is queued or any worker
        # exists, so a failing clock leaves the executor untouched.
        started_at = self.__stamp() if self._status is RunStatus.CREATED else None
        for root in self._roots:
            self.__enqueue(root)

        await self.__set_initial_workers()

        if len(self._workers) == 0:
            raise ValueError("No workers were created.")
        self.__mark_running(started_at)

        logger.info(
            f"{'|   ' * (base_level - 1) + ('|---' if base_level > 0 else '')}\033[4m\033[90mRunning {f'{self._uuid}' if self._uuid else ''} with {len(self._roots)} root node(s)...\033[0m"
        )
        start_time = time.perf_counter()

        while len(self._enqueued_nodes) > 0 or self._output:
            while self._output:
                yield self._output.pop(0)
            if self._stop.is_set() and not self._output:
                break
            await asyncio.sleep(latency)  # ? REASON: prevent busy-waiting

        await self._queue.join()
        await self.__shutdown()
        await asyncio.gather(*self._workers, return_exceptions=True)

        # ? REASON: Yield any remaining results safely
        while self._output:
            yield self._output.pop(0)
        self.__mark_ended()

        end_time = time.perf_counter()
        logger.info(
            f"{'|   ' * (base_level - 1) + ('|---' if base_level > 0 else '')}\033[4m\033[90m{self._uuid} complete in {end_time - start_time:.2f} seconds.\033[0m"
        )
