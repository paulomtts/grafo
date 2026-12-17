import asyncio
import inspect
import time
from collections.abc import AsyncGenerator, Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import (
    Any,
    Generic,
    TypeVar,
    get_args,
)
from uuid import uuid4

from grafo._internal import (
    AwaitableCallback,
    Chunk,
    Metadata,
    OnForwardCallable,
    logger,
)
from grafo.errors import (
    AutoForwardError,
    ForwardingOverrideError,
    ForwardingParameterError,
    MismatchChunkType,
    NotAsyncCallableError,
    SafeExecutionError,
)

from .state import NodeStatus


def safe_execution(func: Callable[..., Any]) -> Callable[..., Any]:
    """
    Decorator that prevents a method from being called if the node is already running.
    """

    def wrapper(self: "Node", *args: Any, **kwargs: Any) -> Any:
        if not self._is_running:
            return func(self, *args, **kwargs)
        raise SafeExecutionError(
            f"Skipped <{func.__name__}> call because {self} is running."
        )  # NOTE: this error will stop the entire process

    return wrapper


N = TypeVar("N")

_AUTO_FORWARD_SENTINEL = object()


class PendingOutputUsed(Exception):
    """
    Raised inside a save-time lambda call when the lambda uses the output of
    a node whose output is not final yet (see `PendingOutput`). The save
    then stores the lambda as a `{"$lambda": ...}` marker. Never raised
    outside a save.
    """


class PendingOutput:
    """
    What `Node.output` and `Node.aggregated_output` return while a save calls
    a lambda, for a node whose output is not final (it has not finished, or
    it can run again). Each read gives a new one. Every use of it (truth
    value, attribute, item, comparison, iteration, `str()`, arithmetic,
    hashing...) raises `PendingOutputUsed`, so a lambda that only returns it
    untouched is the exact `lambda: node.output` form. It exists only during
    that call; the save never stores it.
    """

    __slots__ = ("_node_uuid",)

    def __init__(self, node_uuid: str) -> None:
        object.__setattr__(self, "_node_uuid", node_uuid)

    def __repr__(self) -> str:
        return f"<pending output of node {self._node_uuid!r}>"

    def __getattr__(self, name: str) -> Any:
        _refuse_pending(self)


def _refuse_pending(proxy: PendingOutput, *args: Any, **kwargs: Any) -> Any:
    raise PendingOutputUsed(
        f"the output of node {object.__getattribute__(proxy, '_node_uuid')!r} "
        f"is not final yet, so a save cannot use it."
    )


for _name in [
    "__bool__",
    "__len__",
    "__iter__",
    "__next__",
    "__reversed__",
    "__contains__",
    "__getitem__",
    "__setitem__",
    "__delitem__",
    "__eq__",
    "__ne__",
    "__lt__",
    "__le__",
    "__gt__",
    "__ge__",
    "__hash__",
    "__str__",
    "__format__",
    "__bytes__",
    "__int__",
    "__float__",
    "__complex__",
    "__index__",
    "__round__",
    "__trunc__",
    "__floor__",
    "__ceil__",
    "__abs__",
    "__neg__",
    "__pos__",
    "__invert__",
    "__call__",
    "__enter__",
    "__exit__",
    "__await__",
    "__aiter__",
    "__anext__",
    "__setattr__",
    "__delattr__",
    "__getstate__",
    "__reduce__",
    "__reduce_ex__",
    "__copy__",
    "__deepcopy__",
    "__fspath__",
    "__buffer__",
] + [
    f"__{prefix}{op}__"
    for op in [
        "add",
        "sub",
        "mul",
        "matmul",
        "truediv",
        "floordiv",
        "mod",
        "divmod",
        "pow",
        "lshift",
        "rshift",
        "and",
        "xor",
        "or",
    ]
    for prefix in ("", "r", "i")
]:
    setattr(PendingOutput, _name, _refuse_pending)
del _name


class _ReadTracker:
    """The reads of one save-time lambda call, and which nodes get a
    `PendingOutput` instead of their output."""

    __slots__ = ("pending", "reads")

    def __init__(self, pending: Callable[["Node"], bool]) -> None:
        self.reads: list[tuple[Node, Any]] = []
        self.pending = pending


# ? REASON: a save calls each lambda in kwargs while this holds a tracker; the
# `output` and `aggregated_output` getters record (node, value) in it, so the
# save knows which nodes the lambda read. None outside a save: no cost.
_output_reads: ContextVar[_ReadTracker | None] = ContextVar(
    "grafo_output_reads", default=None
)
_READ_FAILED = object()  # ? REASON: the value of a read that raised


def _not_done(node: "Node") -> bool:
    return node.status is not NodeStatus.DONE


@contextmanager
def track_output_reads(
    pending: Callable[["Node"], bool] = _not_done,
) -> Iterator[list[tuple["Node", Any]]]:
    """
    Records, in the yielded list, each `(node, value)` read through
    `Node.output` or `Node.aggregated_output` inside the block. For a node
    where `pending(node)` is true (by default: not done), the read returns,
    and records, a new `PendingOutput` instead of the output. A read that
    raised is recorded with a value that is no real output.
    """
    tracker = _ReadTracker(pending)
    token = _output_reads.set(tracker)
    try:
        yield tracker.reads
    finally:
        _output_reads.reset(token)


def _read(node: "Node", value: Any) -> Any:
    """The value a getter returns: `value`, or a `PendingOutput` during a
    save-time lambda call for a node whose output is not final."""
    tracker = _output_reads.get()
    if tracker is None:
        return value
    if value is not _READ_FAILED and tracker.pending(node):
        value = PendingOutput(node.uuid)
    tracker.reads.append((node, value))
    return value


class Node(Generic[N]):
    """
    A Node is a unit of work that can be executed concurrently. It contains a coroutine function that is executed by a worker.

    :param coroutine: The coroutine function to execute.
    :param kwargs: Optional; the keyword arguments to pass to the coroutine.
    :param uuid: The unique identifier of the node.
    :param metadata: Optional; a dict containing at least "name" and "description" for the node.
    :param timeout: Optional; the timeout in seconds for the node's coroutine. Defaults to 60.0. If None, no timeout is applied and a warning is logged.

    Additionally, the following optional event callback parameters can be provided as a tuple:
      (callback, fixed_kwargs)
    where fixed_kwargs is an optional dict of fixed keyword arguments (defaulting to an empty dict if not provided).

    :param on_connect: Optional; a tuple (callback, fixed_kwargs) triggered when `connect()` is called.
    :param on_disconnect: Optional; a tuple (callback, fixed_kwargs) triggered when `disconnect()` is called.
    :param on_before_run: Optional; a tuple (callback, fixed_kwargs) triggered before the node's coroutine is executed via `run()`.
    :param on_after_run: Optional; a tuple (callback, fixed_kwargs) triggered after the node's coroutine is executed via `run()`.

    **Important:** The coroutine and the event callbacks (`on_connect`, `on_disconnect`, `on_before_run`,
    `on_after_run`) are called with keyword arguments only: the coroutine with the node's `kwargs`, each
    callback with its `fixed_kwargs`. The node instance is not passed to them. The exception is an
    `on_before_forward` callback given to `connect()`: it receives the forwarded value as its first
    positional argument (or as the keyword-only argument `forward_data`).
    """

    AUTO = _AUTO_FORWARD_SENTINEL

    def __init__(
        self,
        coroutine: AwaitableCallback,
        kwargs: dict[str, Any] | None = None,
        uuid: str | None = None,
        timeout: float | None = 60.0,
        on_connect: tuple[AwaitableCallback, dict[str, Any] | None] | None = None,
        on_disconnect: tuple[AwaitableCallback, dict[str, Any] | None] | None = None,
        on_before_run: tuple[AwaitableCallback, dict[str, Any] | None] | None = None,
        on_after_run: tuple[AwaitableCallback, dict[str, Any] | None] | None = None,
    ):
        self.uuid: str = uuid or str(uuid4())
        self.coroutine: Callable = coroutine
        self.kwargs: dict[str, Any] = kwargs or {}
        self.metadata: Metadata = Metadata(runtime=0, level=0)
        self.children: list[Node] = []
        self.status: NodeStatus = NodeStatus.PENDING
        self.runs: int = 0

        # * Output
        self._output: N | None = None
        self._aggregated_output: list[N] = []

        # * Events
        self.on_connect = on_connect
        self.on_disconnect = on_disconnect
        self.on_before_run = on_before_run
        self.on_after_run = on_after_run

        # * Inner flags
        self._event: asyncio.Event = asyncio.Event()
        self._is_running: bool = False
        self._parent_events: list[asyncio.Event] = []
        self._timeout: float | None = timeout
        self._forward_map: dict[
            str,
            tuple[
                str,
                tuple[OnForwardCallable, dict[str, Any] | None] | None,
            ],
        ] = {}
        if not timeout:
            logger.warning(
                "Node %s was given no timeout. No timeout will be applied, so it may run indefinitely.",
                self.uuid,
            )

    def __repr__(self) -> str:
        return f"Node(uuid={self.uuid}, level={self.metadata.level})"

    def __setattr__(self, name: str, value: Any) -> None:
        # ? REASON: check if _is_running exists to avoid interfering during __init__
        if (
            name not in ["_level", "_is_running", "_output", "status", "runs"]
            and hasattr(self, "_is_running")
            and self._is_running
        ):
            raise SafeExecutionError(
                f"Cannot change property '{name}' while the node is running."
            )
        super().__setattr__(name, value)

    def _accepts_kwargs(self) -> bool:
        signature = inspect.signature(self.coroutine)
        return any(
            param.kind == inspect.Parameter.VAR_KEYWORD
            for param in signature.parameters.values()
        )

    def _validate_forward_param_name(self, param_name: str) -> None:
        if self._accepts_kwargs():
            return
        signature = inspect.signature(self.coroutine)
        if param_name not in signature.parameters:
            raise ForwardingParameterError(
                f"{self} cannot accept forwarded param '{param_name}'."
            )

    @staticmethod
    def _infer_auto_forward_param_name(
        child: "Node", already_forwarded: str | None = None
    ) -> str:
        """
        The one parameter of `child` that no kwarg fills. `already_forwarded`
        is a kwarg name that counts as free: the one an existing edge to
        `child` forwards into.
        """
        signature = inspect.signature(child.coroutine)
        eligible_param_names: list[str] = []
        for param_name, param in signature.parameters.items():
            if param.kind not in (
                inspect.Parameter.POSITIONAL_OR_KEYWORD,
                inspect.Parameter.KEYWORD_ONLY,
            ):
                continue
            if param_name in child.kwargs and param_name != already_forwarded:
                continue
            eligible_param_names.append(param_name)

        if len(eligible_param_names) == 1:
            return eligible_param_names[0]

        raise AutoForwardError(
            f"Cannot resolve Node.AUTO for {child}. Eligible params: {eligible_param_names}"
        )

    @property
    def output(self) -> N | None:
        if inspect.isasyncgenfunction(self.coroutine):
            _read(self, _READ_FAILED)
            raise NotAsyncCallableError(
                "Node contains a yielding coroutine. Use `aggregated_output` instead."
            )
        return _read(self, self._output)

    @property
    def aggregated_output(self) -> list[N]:
        if not inspect.isasyncgenfunction(self.coroutine):
            _read(self, _READ_FAILED)
            raise NotAsyncCallableError(
                "Node does not contain a yielding coroutine. Use `output` instead."
            )
        return _read(self, self._aggregated_output)

    def _add_event(self, event: asyncio.Event):
        """
        Adds an event to this node so that it waits for it to be set before running.
        """
        self._parent_events.append(event)

    def _remove_event(self, event: asyncio.Event):
        """
        Removes an event from this node so that it no longer waits for it to be set before running.
        """
        self._parent_events.remove(event)

    def set_level(self, level: int):
        """
        Sets the level of this node.
        """
        self.metadata = Metadata(runtime=self.metadata.runtime, level=level)

    def _eval_kwargs(self, kwargs: dict[str, Any]) -> dict[str, Any]:
        """
        Evaluates any lambda functions in kwargs, leaving other objects unchanged.
        Returns a new dict with evaluated values.
        """
        lambda_type = type(lambda: None)
        return {k: v() if isinstance(v, lambda_type) else v for k, v in kwargs.items()}

    async def _run_callback(
        self,
        prop: tuple[AwaitableCallback, dict[str, Any] | None],
        **kwargs,
    ):
        """
        Runs a callback with the given fixed kwargs.
        """
        callback, fixed_kwargs = prop
        if not inspect.iscoroutinefunction(callback):
            raise NotAsyncCallableError("Callback must be a coroutine function")
        runtime_kwargs = self._eval_kwargs(fixed_kwargs or {})
        if kwargs:
            runtime_kwargs.update(kwargs)
        return await callback(**runtime_kwargs)

    async def connect(
        self,
        child: "Node",
        *,
        forward: str | object | None = None,
        on_before_forward: (
            OnForwardCallable | tuple[OnForwardCallable, dict[str, Any] | None] | None
        ) = None,
    ):
        """
        Connects a child to this node.

        :param child: The child node to connect.
        :param forward: Optional; the name of the argument to forward the output to, or Node.AUTO.
        :param on_before_forward: Optional; either a callback or a tuple (callback, fixed_kwargs) triggered before the output is forwarded to the child.

        >>> async def node_a_coroutine():
        ...     return 1
        >>> async def node_b_coroutine(output: int):
        ...     return output + 1
        >>> async def on_before_forward(output: int):
        ...     return output + 1
        >>> node_a = Node(uuid="nodeA", coroutine=node_a_coroutine)
        >>> node_b = Node(uuid="nodeB", coroutine=node_b_coroutine)
        >>> await node_a.connect(node_b, forward="output", on_before_forward=on_before_forward)

        Connecting a node that is already a child adds no second edge and
        does not run `on_connect` again, so a hook that runs twice can call
        it safely. Without `forward` the edge keeps its forward settings;
        with `forward` they are checked and replaced.
        """
        known = child in self.children
        if not known:
            self.children.append(child)
            child._add_event(self._event)
        if self.metadata.level + 1 > child.metadata.level:
            child.set_level(self.metadata.level + 1)
        if self.on_connect and not known:
            await self._run_callback(self.on_connect)

        if forward is None:
            return

        # ? REASON: the same forward again on an existing edge is not an
        # override: the kwarg of that name is the one this edge forwarded.
        current = self._forward_map.get(child.uuid) if known else None
        if forward is Node.AUTO:
            forward_param_name = Node._infer_auto_forward_param_name(
                child, current[0] if current else None
            )
        elif isinstance(forward, str):
            forward_param_name = forward
        else:
            raise TypeError("forward must be a str, Node.AUTO, or None.")

        same_forward = current is not None and current[0] == forward_param_name
        if forward_param_name in child.kwargs and not same_forward:
            raise ForwardingOverrideError(
                f"{self} is trying to forward its output as `{forward_param_name}` to {child} but it already has an argument with that name."
            )
        child._validate_forward_param_name(forward_param_name)
        normalized_on_before_forward: (
            tuple[OnForwardCallable, dict[str, Any] | None] | None
        ) = None
        if on_before_forward is not None:
            if isinstance(on_before_forward, tuple):
                normalized_on_before_forward = on_before_forward
            else:
                normalized_on_before_forward = (on_before_forward, None)

        self._forward_map[child.uuid] = (
            forward_param_name,
            normalized_on_before_forward,
        )

    async def disconnect(self, child: "Node"):
        """
        Disconnects a child from this node.
        """
        if child not in self.children:
            logger.warning(
                f"{'|   ' * (self.metadata.level - 1) + ('|   ' if self.metadata.level > 0 else '')}\033[91m\033[4mWarning\033[0m {self} is trying to disconnect a child that is not in its children: {child}. No action taken."
            )
            return
        self.children.remove(child)
        child._remove_event(self._event)
        # ? NOTE: no level removal because nodes can have multiple parents
        if self.on_disconnect:
            await self._run_callback(self.on_disconnect)
        if child.uuid in self._forward_map:
            del self._forward_map[child.uuid]

    async def redirect(self, targets: list["Node"]):
        """
        Disconnects every child, then connects each target.

        A target that was already a child keeps its forward settings (the
        forward name and `on_before_forward`). A new target gets none; call
        `connect(target, forward=...)` yourself to forward into it.
        """
        kept = {
            target.uuid: self._forward_map[target.uuid]
            for target in targets
            if target in self.children and target.uuid in self._forward_map
        }
        # ? REASON: disconnect() removes from self.children; loop over a copy.
        for child in list(self.children):
            await self.disconnect(child)
        for target in targets:
            await self.connect(target)
            if target.uuid in kept:
                self._forward_map[target.uuid] = kept[target.uuid]

    async def _on_before_run(self):
        """
        Runs the on_before_run callback.
        """
        if self.on_before_run:
            await self._run_callback(self.on_before_run)

    async def _on_after_run(self):
        """
        Runs the on_after_run callback.
        """
        if self.on_after_run:
            await self._run_callback(self.on_after_run)

    def _get_expected_type(self) -> type[N] | None:
        """Extract the expected type from the node's generic parameters."""
        if hasattr(self, "__orig_class__"):
            args = get_args(self.__orig_class__)
            if args:
                return args[0]

        if hasattr(type(self), "__args__"):
            args = get_args(type(self))
            if args:
                return args[0]

        return None

    def _validate_type(self, value: Any) -> None:
        expected_type = self._get_expected_type()
        if expected_type is None or expected_type is Any:
            logger.warning(
                f"Node {self.uuid} has no expected type. Skipping type validation."
            )
            return

        if not isinstance(value, expected_type):
            raise MismatchChunkType(
                f"Node {self} yielded an output of type {type(value)} but expected {expected_type}"
            )

    def _run_coroutine_with_timeout(self, runtime_kwargs: dict[str, Any]):
        if self._timeout is not None:
            return asyncio.wait_for(
                self.coroutine(**runtime_kwargs), timeout=self._timeout
            )
        return self.coroutine(**runtime_kwargs)

    @safe_execution
    async def _run(self) -> Any:
        """
        Asynchronously runs the coroutine of in this node.
        """
        try:
            start_time = time.perf_counter()
            self._is_running = True
            runtime_kwargs = self._eval_kwargs(self.kwargs)
            result = await self._run_coroutine_with_timeout(runtime_kwargs)
            self._validate_type(result)
            self._output = result
            self._event.set()
        finally:
            self._is_running = False
            end_time = time.perf_counter()
            self.metadata = Metadata(
                runtime=end_time - start_time, level=self.metadata.level
            )

    @safe_execution
    async def _run_yielding(self) -> AsyncGenerator[Chunk[N], None]:
        """
        Asynchronously runs the coroutine of in this node.
        """
        # ? REASON: each run collects its own chunks; a run again after a
        # failure, a Pause or a restore must not append to the earlier list.
        self._aggregated_output = []
        try:
            start_time = time.perf_counter()
            self._is_running = True
            runtime_kwargs = self._eval_kwargs(self.kwargs)
            deadline = (
                time.monotonic() + self._timeout if self._timeout is not None else None
            )
            queue: asyncio.Queue[Any] = asyncio.Queue()
            sentinel = object()

            async def producer() -> None:
                try:
                    async for result in self.coroutine(**runtime_kwargs):
                        await queue.put(result)
                finally:
                    await queue.put(sentinel)

            producer_task = asyncio.create_task(producer())
            try:
                while True:
                    if deadline is not None and time.monotonic() > deadline:
                        producer_task.cancel()
                        try:
                            await producer_task
                        except asyncio.CancelledError:
                            pass
                        raise asyncio.TimeoutError()
                    try:
                        item = await asyncio.wait_for(queue.get(), timeout=0.05)
                    except asyncio.TimeoutError:
                        continue
                    if item is sentinel:
                        break
                    result = item
                    # ? REASON: only items the run takes from the queue, so
                    # aggregated_output always equals the chunks it yielded
                    # (items still queued at a timeout are dropped).
                    self._aggregated_output.append(result)
                    self._output = result
                    if not isinstance(result, Chunk):
                        yield Chunk[N](self.uuid, result)
                    else:
                        self._validate_type(result.output)
                        yield result
            finally:
                if not producer_task.done():
                    producer_task.cancel()
                    try:
                        await producer_task
                    except asyncio.CancelledError:
                        pass
            await producer_task
            self._event.set()
        finally:
            self._is_running = False
            end_time = time.perf_counter()
            self.metadata = Metadata(
                runtime=end_time - start_time, level=self.metadata.level
            )

    async def _forward_output(self):
        """
        Forwards the output of this node to a child.
        """
        for child in self.children:
            if child.uuid in self._forward_map:
                forward_as, on_before_forward = self._forward_map[child.uuid]
                if forward_as in child.kwargs:
                    raise ForwardingOverrideError(
                        f"{self} is trying to forward its output as `{forward_as}` to {child} but it already has an argument with that name."
                    )

                forward_data = self._output
                if inspect.isasyncgenfunction(self.coroutine):
                    forward_data = self._aggregated_output
                if on_before_forward:
                    forward_data = await self._run_on_before_forward_callback(
                        on_before_forward, forward_data
                    )
                child.kwargs[forward_as] = forward_data

    async def _run_on_before_forward_callback(
        self,
        prop: tuple[OnForwardCallable, dict[str, Any] | None],
        forward_data: Any,
    ) -> Any:
        callback, fixed_kwargs = prop
        if not inspect.iscoroutinefunction(callback):
            raise NotAsyncCallableError("Callback must be a coroutine function")

        runtime_kwargs = self._eval_kwargs(fixed_kwargs or {})
        signature = inspect.signature(callback)
        parameters = signature.parameters

        has_var_keyword = any(
            param.kind == inspect.Parameter.VAR_KEYWORD for param in parameters.values()
        )
        has_var_positional = any(
            param.kind == inspect.Parameter.VAR_POSITIONAL
            for param in parameters.values()
        )
        has_positional_slot = any(
            param.kind
            in (
                inspect.Parameter.POSITIONAL_ONLY,
                inspect.Parameter.POSITIONAL_OR_KEYWORD,
            )
            for param in parameters.values()
        )

        if has_var_positional or has_positional_slot:
            return await callback(forward_data, **runtime_kwargs)

        forward_data_param = parameters.get("forward_data")
        if has_var_keyword or (
            forward_data_param is not None
            and forward_data_param.kind == inspect.Parameter.KEYWORD_ONLY
        ):
            return await callback(forward_data=forward_data, **runtime_kwargs)

        raise TypeError(
            "on_before_forward callback must accept forwarded data as a positional argument "
            "or as a keyword-only argument named 'forward_data'."
        )

    async def run(self) -> None:
        """
        Wraps the run method to run the on_before_run and on_after_run callbacks.
        """
        await self._on_before_run()
        await self._run()
        await self._forward_output()
        await self._on_after_run()

    async def run_yielding(self) -> AsyncGenerator[Any, None]:
        """
        Wraps the run method to run the on_before_run and on_after_run callbacks.
        """
        await self._on_before_run()
        async for result in self._run_yielding():
            yield result
        await self._forward_output()
        await self._on_after_run()
