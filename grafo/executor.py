import asyncio
import asyncio.log
import copy
import inspect
import time
import traceback
from collections import deque
from collections.abc import AsyncGenerator, Awaitable, Callable, Iterable, Iterator
from dataclasses import replace
from datetime import datetime, timezone
from types import ModuleType
from typing import Any, Generic, TypeVar
from uuid import uuid4

from grafo._internal import Metadata, logger
from grafo._internal.encoding import (
    Codec,
    PendingLambda,
    SaveScope,
    decode,
    encode,
)

from .components import Chunk, Node
from .errors import (
    ForwardingOverrideError,
    ForwardingParameterError,
    Pause,
    PendingLambdaError,
    RestoredError,
    RunStatusError,
    UnregisteredTaskError,
    UnserializableNodeError,
    UnserializableValueError,
    ValidationError,
)
from .registry import (
    HookRegistry,
    TaskRegistry,
    _AutomaticNameTaken,
    _module_functions,
    _NoAutomaticName,
)
from .state import (
    EdgeState,
    ErrorState,
    Event,
    HookState,
    NodeState,
    NodeStatus,
    RunState,
    RunStatus,
)

N = TypeVar("N")


_NODE_HOOK_SLOTS = ("on_connect", "on_disconnect", "on_before_run", "on_after_run")
_TERMINAL_EVENTS = ("completed", "failed", "cancelled")
_CONNECT_HOOK_SLOTS = ("on_connect.kwargs", "on_disconnect.kwargs")
# ? REASON: restored statuses that run() or resume() continues.
_CAN_GO_ON = (RunStatus.CREATED, RunStatus.RUNNING, RunStatus.PAUSED, RunStatus.FAILED)


def _label(fn: Any) -> str:
    """A function's `__qualname__`, or its repr when it has none."""
    return getattr(fn, "__qualname__", None) or repr(fn)


def _unregistered_task_error(uuid: str, coroutine: Any) -> UnserializableNodeError:
    """The error for node `uuid` whose coroutine is not in TaskRegistry."""
    return UnserializableNodeError(
        f"Cannot save node {uuid!r}, coroutine: {_label(coroutine)} is "
        f"not registered in the task registry; register it with @grafo.task.",
        node=uuid,
        slot="coroutine",
    )


def _unregistered_hook_error(
    uuid: str, slot: str, callback: Any
) -> UnserializableNodeError:
    """The error for hook `slot` of node `uuid` when HookRegistry lacks it."""
    return UnserializableNodeError(
        f"Cannot save node {uuid!r}, {slot}: {_label(callback)} is not "
        f"registered in the hook registry; register it with @grafo.hook.",
        node=uuid,
        slot=slot,
    )


def _name_in(
    registry: type[TaskRegistry] | type[HookRegistry],
    uuid: str,
    slot: str,
    fn: Any,
    auto: bool,
) -> str:
    """
    The registered name of `fn`, for slot `slot` of node `uuid`. With
    `auto`, an unregistered function is first registered under its
    automatic name. Raises UnserializableNodeError naming the node and slot.
    """
    if not auto:
        try:
            return registry.name_of(fn)
        except UnregisteredTaskError as exc:
            if registry is TaskRegistry:
                raise _unregistered_task_error(uuid, fn) from exc
            raise _unregistered_hook_error(uuid, slot, fn) from exc
    kind = registry._kind
    hint = (
        f"Register it by name with @grafo.{kind}('name') or "
        f"grafo.{registry.__name__}.register('name', fn)."
    )
    try:
        return registry._name_or_register(fn)
    except _NoAutomaticName as exc:
        raise UnserializableNodeError(
            f"Cannot save node {uuid!r}, {slot}: {_label(fn)} cannot get an "
            f"automatic name: {exc}. {hint}",
            node=uuid,
            slot=slot,
        ) from exc
    except _AutomaticNameTaken as exc:
        raise UnserializableNodeError(
            f"Cannot save node {uuid!r}, {slot}: cannot register {_label(fn)} "
            f"under its automatic name {exc.name!r}: the {kind} registry "
            f"already holds another function, {_label(exc.other)}, under that "
            f"name. {hint}",
            node=uuid,
            slot=slot,
        ) from exc


def _duplicate_uuid_error(uuid: str) -> UnserializableNodeError:
    """The error for two different nodes that share the uuid `uuid`."""
    return UnserializableNodeError(
        f"Cannot save node {uuid!r}, uuid: two different "
        f"nodes share the uuid {uuid!r}.",
        node=uuid,
        slot="uuid",
    )


def _output_of(node: Node) -> Any:
    """
    The output a save stores: the chunk list for an async generator
    coroutine, else the return value.
    """
    if inspect.isasyncgenfunction(node.coroutine):
        return node._aggregated_output
    return node._output


def _save_value(
    uuid: str,
    slot: str,
    value: Any,
    codec: Codec | None,
    found: list[Node],
    scope: SaveScope,
) -> Any:
    """
    Encodes one value of node `uuid` in `scope`. Appends each Node met to
    `found`. Raises UnserializableValueError naming the node and the slot.
    """
    try:
        return encode(value, codec=codec, found=found, scope=scope)
    except UnserializableValueError as exc:
        raise UnserializableValueError(
            f"Cannot save node {uuid!r}, {slot}: {exc}",
            path=exc.path,
            node=uuid,
            slot=slot,
        ) from exc


def _save_hook(
    uuid: str,
    slot: str,
    prop: tuple[Callable[..., Any], dict[str, Any] | None] | None,
    codec: Codec | None,
    found: list[Node],
    scope: SaveScope,
    auto: bool,
) -> HookState | None:
    """
    Saves one `(callback, fixed_kwargs)` hook tuple of node `uuid`, or None.
    Raises UnserializableNodeError when the callback is not registered (and,
    with `auto`, cannot be registered under its automatic name).
    """
    if prop is None:
        return None
    callback, fixed_kwargs = prop
    name = _name_in(HookRegistry, uuid, slot, callback, auto)
    kwargs = _save_value(
        uuid, f"{slot}.kwargs", fixed_kwargs or {}, codec, found, scope
    )
    return HookState(hook=name, kwargs=kwargs)


def _save_node(
    node: Node, codec: Codec | None, found: list[Node], scope: SaveScope, auto: bool
) -> tuple[NodeState, list[EdgeState]]:
    """
    Saves one node and the edges to its children, slot by slot in the
    order `coroutine`, `kwargs`, `output`, node hooks, forward hooks.
    Appends each Node met while encoding to `found`.
    """
    uuid = node.uuid
    scope.owner = node
    task_name = _name_in(TaskRegistry, uuid, "coroutine", node.coroutine, auto)
    kwargs = _save_value(uuid, "kwargs", node.kwargs, codec, found, scope)
    saved_output = _save_value(uuid, "output", _output_of(node), codec, found, scope)
    hooks = {
        slot: _save_hook(uuid, slot, getattr(node, slot), codec, found, scope, auto)
        for slot in _NODE_HOOK_SLOTS
    }
    edges = []
    for child in node.children:
        forward = None
        on_before_forward = None
        if child.uuid in node._forward_map:
            forward, prop = node._forward_map[child.uuid]
            slot = f"on_before_forward[{child.uuid!r}]"
            on_before_forward = _save_hook(uuid, slot, prop, codec, found, scope, auto)
        edges.append(
            EdgeState(
                parent=uuid,
                child=child.uuid,
                forward=forward,
                on_before_forward=on_before_forward,
            )
        )
    status = node.status
    if status is NodeStatus.RUNNING:
        status = NodeStatus.READY  # ? REASON: a running node runs again from its start
    state = NodeState(
        task=task_name,
        status=status,
        runs=node.runs,
        level=node.metadata.level,
        timeout=node._timeout,
        kwargs=kwargs,
        output=saved_output,
        runtime=float(node.metadata.runtime),
        **hooks,
    )
    return state, edges


def _check_value(
    uuid: str,
    slot: str,
    value: Any,
    codec: Codec | None,
    found: list[Node],
    problems: list[Exception],
    scope: SaveScope,
) -> None:
    """
    `_save_value()` that appends its UnserializableValueError to `problems`
    instead of raising. Nodes met before a failing path stay in `found`.
    """
    try:
        _save_value(uuid, slot, value, codec, found, scope)
    except UnserializableValueError as exc:
        problems.append(exc)


def _check_hook(
    uuid: str,
    slot: str,
    prop: tuple[Callable[..., Any], dict[str, Any] | None] | None,
    codec: Codec | None,
    found: list[Node],
    problems: list[Exception],
    scope: SaveScope,
    auto: bool,
) -> None:
    """
    Checks one `(callback, fixed_kwargs)` hook tuple of node `uuid`, or
    nothing when it is None: the callback is registered (slot `slot`; with
    `auto`, registered now under its automatic name if it can be) and the
    fixed kwargs can be encoded (slot `<slot>.kwargs`). Both are checked.
    """
    if prop is None:
        return
    callback, fixed_kwargs = prop
    try:
        _name_in(HookRegistry, uuid, slot, callback, auto)
    except UnserializableNodeError as exc:
        problems.append(exc)
    _check_value(
        uuid, f"{slot}.kwargs", fixed_kwargs or {}, codec, found, problems, scope
    )


def _check_forward(
    parent: Node,
    child: Node,
    name: str,
    ran: set[str | None],
    problems: list[Exception],
) -> None:
    """
    Checks that `parent` can forward its output into `child` as `name`: no
    kwarg of `child` already has that name (only when `parent` never started,
    so `ran` does not hold its uuid), and `child`'s coroutine accepts it.
    """
    uuid = parent.uuid
    slot = f"forward[{child.uuid!r}]"
    if name in child.kwargs and uuid not in ran:
        problems.append(
            ForwardingOverrideError(
                f"Cannot run node {uuid!r}, {slot}: node {child.uuid!r} already "
                f"has a kwarg {name!r}, so the forwarded output would override it.",
                node=uuid,
                slot=slot,
            )
        )
    try:
        child._validate_forward_param_name(name)
    except ForwardingParameterError:
        problems.append(
            ForwardingParameterError(
                f"Cannot run node {uuid!r}, {slot}: {_label(child.coroutine)} of "
                f"node {child.uuid!r} has no parameter {name!r}.",
                node=uuid,
                slot=slot,
            )
        )


def _check_node(
    node: Node,
    codec: Codec | None,
    found: list[Node],
    ran: set[str | None],
    problems: list[Exception],
    scope: SaveScope,
    auto: bool,
) -> None:
    """
    Checks one node slot by slot, in the order `_save_node()` saves them,
    and then each forward edge. Appends every problem to `problems` and
    each Node met while encoding to `found`.
    """
    uuid = node.uuid
    scope.owner = node
    try:
        _name_in(TaskRegistry, uuid, "coroutine", node.coroutine, auto)
    except UnserializableNodeError as exc:
        problems.append(exc)
    _check_value(uuid, "kwargs", node.kwargs, codec, found, problems, scope)
    _check_value(uuid, "output", _output_of(node), codec, found, problems, scope)
    for slot in _NODE_HOOK_SLOTS:
        _check_hook(
            uuid, slot, getattr(node, slot), codec, found, problems, scope, auto
        )
    for child in node.children:
        target = node._forward_map.get(child.uuid)
        if target is None:
            continue
        name, prop = target
        slot = f"on_before_forward[{child.uuid!r}]"
        _check_hook(uuid, slot, prop, codec, found, problems, scope, auto)
        _check_forward(node, child, name, ran, problems)


def _save_error(error: Exception, node: str | None) -> ErrorState:
    """
    Saves one recorded error. A `RestoredError` keeps the type name and the
    traceback text it was restored with.
    """
    if isinstance(error, RestoredError):
        return ErrorState(
            node=node,
            type=error.error_type,
            message=str(error),
            traceback=error.traceback,
        )
    return ErrorState(
        node=node,
        type=type(error).__name__,
        message=str(error),
        traceback="".join(
            traceback.format_exception(type(error), error, error.__traceback__)
        ),
    )


def _lookup(
    registry: type[TaskRegistry] | type[HookRegistry],
    uuid: str,
    slot: str,
    name: str,
    extra: dict[str, Callable[..., Any]] | None = None,
) -> Callable[..., Any]:
    """
    The function registered as `name`, for slot `slot` of node `uuid`. When
    the registry has no `name`, the function of `extra` (the functions of
    the modules given to `restore()`, by automatic name) with that name.
    Raises UnregisteredTaskError naming the node and the slot.
    """
    try:
        return registry.get(name)
    except UnregisteredTaskError as exc:
        if extra is not None and name in extra:
            return extra[name]
        more = (
            " and no function in the given modules has that automatic name"
            if extra is not None
            else ""
        )
        raise UnregisteredTaskError(
            f"Cannot restore node {uuid!r}, {slot}: {exc}{more}"
        ) from exc


def _restore_value(
    uuid: str, slot: str, data: Any, nodes: dict[str, Node], codec: Codec | None
) -> Any:
    """
    Decodes one saved value of slot `slot` of node `uuid`.
    Raises UnserializableValueError naming the node and the slot.
    """
    try:
        return decode(data, nodes=nodes, codec=codec)
    except UnserializableValueError as exc:
        raise UnserializableValueError(
            f"Cannot restore node {uuid!r}, {slot}: {exc}",
            path=exc.path,
            node=uuid,
            slot=slot,
        ) from exc


def _placeholders(
    value: Any, path: str, seen: set[int]
) -> Iterator[tuple[str, PendingLambda]]:
    """Each `PendingLambda` inside `value`, with its path, depth first."""
    if isinstance(value, PendingLambda):
        yield path, value
    elif type(value) in (dict, list, tuple) and id(value) not in seen:
        seen.add(id(value))
        items = value.items() if type(value) is dict else enumerate(value)
        for key, item in items:
            label = repr(key) if type(value) is dict else key
            yield from _placeholders(item, f"{path}[{label}]", seen)


def _pending_in(node: Node) -> Iterator[tuple[str, str, PendingLambda]]:
    """
    Each `(slot, path, marker)` for a `PendingLambda` in the kwargs, the hook
    kwargs and the `on_before_forward` kwargs of `node`, in the order a save
    writes them.
    """
    for path, marker in _placeholders(node.kwargs, "$", set()):
        yield "kwargs", path, marker
    for slot in _NODE_HOOK_SLOTS:
        hook = getattr(node, slot)
        if hook is not None:
            for path, marker in _placeholders(hook[1] or {}, "$", set()):
                yield f"{slot}.kwargs", path, marker
    for child in node.children:
        target = node._forward_map.get(child.uuid)
        if target is not None and target[1] is not None:
            slot = f"on_before_forward[{child.uuid!r}].kwargs"
            for path, marker in _placeholders(target[1][1] or {}, "$", set()):
                yield slot, path, marker


def _pending_lambda_error(
    uuid: str, slot: str, path: str, marker: PendingLambda, action: str = "restore"
) -> PendingLambdaError:
    """The error for a `{"$lambda": ...}` marker in a node that can run again."""
    names = ", ".join(repr(read) for read in marker.reads)
    return PendingLambdaError(
        f"Cannot {action} node {uuid!r}, {slot}: the lambda at {path} read "
        f"node(s) {names} while the value could still change (they had not "
        f"finished, or a cycle runs them or this node again), so it cannot be "
        f"rebuilt from this save. Forward the value with "
        f"connect(..., forward=...), use the exact form lambda: other.output, "
        f"or restore a save taken after {names} finished.",
        path=path,
        node=uuid,
        slot=slot,
        reads=list(marker.reads),
    )


def _refuse_placeholders(nodes: list[Node], action: str) -> None:
    """Raises PendingLambdaError for the first placeholder in `nodes`."""
    for node in nodes:
        for slot, path, marker in _pending_in(node):
            raise _pending_lambda_error(node.uuid, slot, path, marker, action)


def _restore_hook(
    uuid: str,
    slot: str,
    saved: HookState | None,
    nodes: dict[str, Node],
    codec: Codec | None,
    extra: dict[str, Callable[..., Any]] | None,
) -> tuple[Callable[..., Any], dict[str, Any]] | None:
    """Rebuilds one `(callback, fixed_kwargs)` hook tuple of node `uuid`, or None."""
    if saved is None:
        return None
    callback = _lookup(HookRegistry, uuid, slot, saved.hook, extra)
    kwargs = _restore_value(uuid, f"{slot}.kwargs", saved.kwargs, nodes, codec)
    return (callback, kwargs)


def _check_structure(state: RunState) -> None:
    """
    Raises ValueError when a root, or an edge's `from` or `to`, is not a key
    of `state.nodes`. Checks the roots in order, then the edges in order.
    """
    for uuid in state.roots:
        if uuid not in state.nodes:
            raise ValueError(
                f"Cannot restore run {state.run_id!r}: root {uuid!r} is not in nodes."
            )
    for index, edge in enumerate(state.edges):
        for end, uuid in (("from", edge.parent), ("to", edge.child)):
            if uuid not in state.nodes:
                raise ValueError(
                    f"Cannot restore run {state.run_id!r}: edge {index} {end} "
                    f"{uuid!r} is not in nodes."
                )


def _create_node(
    uuid: str, saved: NodeState, extra: dict[str, Callable[..., Any]] | None
) -> Node:
    """
    Pass 1 of `restore()`: a new Node with its task, timeout, status, run
    count, runtime and level. No kwargs, output or hooks yet.
    """
    coroutine = _lookup(TaskRegistry, uuid, "coroutine", saved.task, extra)
    node: Node[Any] = Node(coroutine=coroutine, uuid=uuid, timeout=saved.timeout)
    status = NodeStatus(saved.status)
    if status is NodeStatus.RUNNING:
        status = NodeStatus.READY  # ? REASON: a running node runs again from its start
    node.status = status
    node.runs = saved.runs
    node.metadata = Metadata(runtime=saved.runtime, level=saved.level)
    if status is NodeStatus.DONE:
        node._event.set()
    return node


def _fill_node(
    node: Node,
    saved: NodeState,
    nodes: dict[str, Node],
    codec: Codec | None,
    extra: dict[str, Callable[..., Any]] | None,
) -> None:
    """
    Pass 2 of `restore()`: decodes the kwargs, the output and the hooks of
    `node`, in that order. Every node in `nodes` already exists.
    """
    uuid = node.uuid
    node.kwargs = _restore_value(uuid, "kwargs", saved.kwargs, nodes, codec)
    output = _restore_value(uuid, "output", saved.output, nodes, codec)
    if inspect.isasyncgenfunction(node.coroutine):
        if not isinstance(output, list):
            raise UnserializableValueError(
                f"Cannot restore node {uuid!r}, output: a yielding node's output "
                f"must be a list, got {type(output).__name__!r}.",
                path="$",
                node=uuid,
                slot="output",
            )
        node._aggregated_output = output
        node._output = output[-1] if output else None
    else:
        node._output = output
    for slot in _NODE_HOOK_SLOTS:
        hook = _restore_hook(uuid, slot, getattr(saved, slot), nodes, codec, extra)
        setattr(node, slot, hook)


def _wire_edge(
    edge: EdgeState,
    nodes: dict[str, Node],
    codec: Codec | None,
    extra: dict[str, Callable[..., Any]] | None,
) -> None:
    """
    Adds one saved edge directly, as `connect()` would leave it, but runs no
    hook, changes no level and checks no forward parameter.
    """
    parent = nodes[edge.parent]
    child = nodes[edge.child]
    hook = None
    if edge.forward is not None:
        slot = f"on_before_forward[{edge.child!r}]"
        hook = _restore_hook(
            edge.parent, slot, edge.on_before_forward, nodes, codec, extra
        )
    parent.children.append(child)
    child._add_event(parent._event)
    if edge.forward is not None:
        parent._forward_map[child.uuid] = (edge.forward, hook)


def _ready_nodes(roots: list[Node], events: list[Event]) -> list[Node]:
    """
    The nodes `resume()` queues, worked out from the graph and the event log
    only. Pure: reads the nodes and the events and changes nothing.

    The graph is every node reached from `roots` through `children`. The
    parents of a node are the other graph nodes that hold it in their
    `children` (a node is not its own parent, so a self-loop never makes a
    node ready). With S and F the `seq` of a node's last `node_started` and
    `node_finished` event (0 when there is none), a node is ready when:

    - A: its status is FAILED;
    - B: S > 0 and F < S (its last run started and did not finish);
    - C: it is a root and S == 0 (a root that never ran);
    - D: it has a parent and every parent's F is greater than its S.

    Returns them in breadth-first order: the roots in order, then each node's
    children in list order, each node at its first visit.
    """
    graph: dict[Node, list[Node]] = {}
    queue: deque[Node] = deque(roots)
    while queue:
        node = queue.popleft()
        if node in graph:
            continue
        graph[node] = []
        queue.extend(node.children)
    for node in graph:
        for child in dict.fromkeys(node.children):
            if child is not node:
                graph[child].append(node)
    started: dict[str, int] = {}
    finished: dict[str, int] = {}
    for event in events:
        if event.node is None:
            continue
        if event.type == "node_started":
            started[event.node] = max(started.get(event.node, 0), event.seq)
        elif event.type == "node_finished":
            finished[event.node] = max(finished.get(event.node, 0), event.seq)
    root_set = set(roots)
    ready = []
    for node, parents in graph.items():
        last_start = started.get(node.uuid, 0)
        last_finish = finished.get(node.uuid, 0)
        if (
            node.status is NodeStatus.FAILED
            or (last_start > 0 and last_finish < last_start)
            or (node in root_set and last_start == 0)
            or (parents and all(finished.get(p.uuid, 0) > last_start for p in parents))
        ):
            ready.append(node)
    return ready


def _rebuilt_results(nodes: dict[str, Node], events: list[Event]) -> list[Any]:
    """
    The run's list of results, worked out by `restore()` from the event log
    and the restored nodes only. Pure: reads them and changes nothing.

    Walks the events in order. A normal node adds itself at each of its
    `node_finished` events, as a live run does. The saved state keeps only
    the chunks of a yielding node's last run, so a yielding node adds them
    (one `Chunk` per item of `_aggregated_output`) once, at the event that
    ended that run: its `node_finished` or `node_failed` event, or the
    `pause_requested` event its `Pause` logged. When no event ended that run
    (a crash save, or a `Pause` raised while the run was already pausing),
    they go at the end of the list. The chunks of its earlier runs are lost.
    """
    yielding = {
        uuid
        for uuid, node in nodes.items()
        if inspect.isasyncgenfunction(node.coroutine)
    }
    last_start: dict[str, int] = {}
    for event in events:
        if event.type == "node_started" and event.node in yielding:
            last_start[event.node] = event.seq
    # ? REASON: the seq of the event that ended each yielding node's last
    # run. A node_finished or node_failed wins over a pause_requested, so a
    # host pause is never taken for a node named "host".
    ended: dict[str, int] = {}
    paused: dict[str, int] = {}
    for event in events:
        if event.type in ("node_finished", "node_failed"):
            uuid = event.node
            target = ended
        elif event.type == "pause_requested" and event.data is not None:
            uuid = event.data.get("by")
            target = paused
        else:
            continue
        if uuid in last_start and event.seq > last_start[uuid]:
            target.setdefault(uuid, event.seq)
    place = {**paused, **ended}
    at_seq = {seq: uuid for uuid, seq in place.items()}

    def chunks(uuid: str) -> list[Any]:
        return [
            item if isinstance(item, Chunk) else Chunk(uuid, item)
            for item in nodes[uuid]._aggregated_output
        ]

    results: list[Any] = []
    for event in events:
        if event.seq in at_seq:
            results.extend(chunks(at_seq[event.seq]))
        elif (
            event.type == "node_finished"
            and event.node in nodes
            and event.node not in yielding
        ):
            results.append(nodes[event.node])
    for uuid in last_start:
        if uuid not in place:
            results.extend(chunks(uuid))
    return results


def _graph_nodes(roots: list[Node]) -> list[Node]:
    """Every node reached from `roots` through `children`, each once."""
    seen: dict[Node, None] = {}
    queue: deque[Node] = deque(roots)
    while queue:
        node = queue.popleft()
        if node in seen:
            continue
        seen[node] = None
        queue.extend(node.children)
    return list(seen)


def _clear_forwarded(node: Node) -> None:
    """
    Removes from each child's kwargs the value `node` forwarded into it on an
    earlier run, so `node` can run again without ForwardingOverrideError.
    Other kwargs are kept.
    """
    for child in node.children:
        target = node._forward_map.get(child.uuid)
        if target is not None:
            child.kwargs.pop(target[0], None)


def _check_on_checkpoint(value: Any) -> None:
    """Raises TypeError when `value` is neither None nor callable."""
    if value is not None and not callable(value):
        raise TypeError(
            "on_checkpoint must be an async callable or None, "
            f"got {type(value).__name__}"
        )


def _check_auto_register(value: Any) -> None:
    if not isinstance(value, bool):
        raise TypeError(f"auto_register must be a bool, got {type(value).__name__}")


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
        on_checkpoint: Optional; an async callable that takes a `RunState`.
            It is awaited with a new `snapshot()` after every `node_finished`
            and `node_failed` event and once when the run ends; two calls
            never overlap, and a slow save slows the tree. An exception from
            it is recorded in `errors` and fails the run like a node error.
            When it is set, `run()`, `yielding()` and `resume()` first call
            `validate()`, so a tree that a checkpoint cannot save fails with
            `ValidationError` before any node starts.
        codec: Optional; the `Codec` for values that are not JSON data. It
            is used by the checkpoint saves and their automatic `validate()`,
            and by `snapshot()` and `validate()` when they get no codec.
        auto_register: Keyword-only; default False. When True, a save
            (`snapshot()`, `validate()`, a checkpoint) that meets a node
            coroutine or hook that is not registered registers it under its
            automatic name, `module.qualname` (for example
            `myapp.jobs.fetch_orders`). A function that is already
            registered keeps its name. The function must be the object
            stored at that path in its imported module, so wrappers made
            with `functools.wraps`, functions made by a factory or in a loop
            are refused. A lambda, a function defined inside
            another function, a function defined in `__main__`, a bound
            method, a `functools.partial` or a callable object has no
            automatic name: the save raises `UnserializableNodeError` (and
            `validate()` lists it). Automatic names follow the module
            layout, so renaming or moving the function breaks saved runs;
            register it with an explicit name to avoid that.
    """

    def __init__(
        self,
        uuid: str | None = None,
        description: str | None = "",
        roots: list[Node] | None = None,
        clock: Callable[[], datetime] | None = None,
        on_checkpoint: Callable[[RunState], Awaitable[Any]] | None = None,
        *,
        codec: Codec | None = None,
        auto_register: bool = False,
    ):
        _check_on_checkpoint(on_checkpoint)
        _check_auto_register(auto_register)
        self._uuid = uuid or str(uuid4())
        self._description = description
        self._roots = roots or []
        self._clock = clock
        self._on_checkpoint = on_checkpoint
        self._codec = codec
        self._auto_register = auto_register

        self._workers: list[asyncio.Task[None]] = []
        self._busy = 0  # ? REASON: workers currently inside node.run(), never removable
        # ? REASON: every result of the whole run. run(), resume() and
        # yielding() add to it and never empty it; they hand out copies.
        self._output: list[Node[N] | Chunk[N]] = []
        self._errors: list[Exception] = []
        # ? REASON: (error, uuid of the node whose run raised it), so snapshot()
        # can name the node of each error in `errors`.
        self._error_nodes: list[tuple[Exception, str]] = []

        self._queue: asyncio.Queue[Node | None] = asyncio.Queue()
        # ? REASON: avoid duplicate nodes being enqueued
        self._enqueued_nodes: set[Node] = set()
        self._lock = asyncio.Lock()
        self._stop: asyncio.Event = asyncio.Event()
        # ? REASON: stop sentinels already queued. Once any are queued the pool
        # must not resize: its own pops and sentinels would mix with them and
        # leave some unconsumed, so queue.join() would never return.
        self._stop_sentinels = 0
        self._status: RunStatus = RunStatus.CREATED
        self._events: list[Event] = []
        self._terminal_logged = False  # ? REASON: one terminal event per run end
        # ? REASON: len(errors) when the latest resume() started. Errors before
        # it are history, so only errors past this mark make a run FAILED.
        self._errors_at_resume = 0
        # ? REASON: on_checkpoint calls never overlap. Not `_lock` (the
        # worker-pool lock), so a hook that stops the tree cannot deadlock.
        self._checkpoint_lock = asyncio.Lock()
        # ? REASON: restore() built this executor from a state saved while the
        # run was RUNNING (a crash save). resume() accepts it once.
        self._restored_running = False
        # ? REASON: restore() put a PendingLambda placeholder in some node;
        # then each node is checked before it runs.
        self._has_placeholders = False
        # ? REASON: True while run(), resume() or yielding() is driving the
        # workers, so stop_tree() knows whether a run end will log `cancelled`.
        self._in_call = False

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

    @property
    def results(self) -> list[Node[N] | Chunk[N]]:
        """
        Every result of the whole run, oldest first: the Node of each normal
        node run that finished, and one `Chunk` per item a yielding node
        yielded. `run()`, `resume()` and `yielding()` add to the same list and
        never empty it. Read-only; each read returns a new list, so changing
        it does not change the executor's list. The Node and Chunk objects
        are not copied.
        """
        return list(self._output)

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

    def __error_node(self, error: Exception) -> str | None:
        """The uuid of the node whose run raised `error`, or None."""
        for recorded, uuid in self._error_nodes:
            if recorded is error:
                return uuid
        return None

    def snapshot(self, codec: Codec | None = None) -> RunState:
        """
        Saves the whole run, now, as a `RunState` of JSON-safe data. Works at
        any time: before `run()`, from inside a hook or a node while nodes
        run, or after the run ended. Changes nothing and appends no event.

        Saves every root, every child of a saved node, and every Node that a
        saved node's kwargs, output or hook kwargs refer to. A node that is
        still running is saved as `ready`. `codec` encodes values that are not
        JSON data; when it is None, the executor's own `codec` is used.

        A lambda (any plain function) in kwargs, hook kwargs or
        `on_before_forward` kwargs is called once, and the nodes whose
        `output` or `aggregated_output` it reads are recorded. The output of
        a node that is not done or is on a cycle is not final: reading it
        gives a stand-in that raises on any use. If the lambda read one node
        of the tree and returned that read untouched, it is saved as
        `{"$output_of": uuid}`. Else, if it read an output that is not final
        (or its node is on a cycle and it read any node), also when it then
        raised, it is saved as `{"$lambda": {"reads": [...]}}`, which
        `restore()` refuses on a node that can run again. Else its value is
        saved; an exception raises UnserializableValueError. Reads of other
        attributes or of outside state are not recorded: such a value is
        saved as it is now.

        With `auto_register` on, it registers each unregistered coroutine
        and hook under its automatic name first (see `TreeExecutor`).

        Raises:
            UnserializableNodeError: a coroutine or hook is not registered
                (with `auto_register`: cannot get an automatic name, or that
                name belongs to another function), or two different nodes
                share one uuid.
            UnserializableValueError: a value cannot be encoded; `node` and
                `slot` say where it is.
        """
        if codec is None:
            codec = self._codec
        saved_at = self._now()
        nodes: dict[str, NodeState] = {}
        saved: dict[str, Node] = {}
        edges: list[EdgeState] = []
        scope = SaveScope(self._roots)
        queue: deque[Node] = deque(self._roots)
        while queue:
            node = queue.popleft()
            known = saved.get(node.uuid)
            if known is not None:
                if known is not node:
                    raise _duplicate_uuid_error(node.uuid)
                continue
            found: list[Node] = []
            nodes[node.uuid], node_edges = _save_node(
                node, codec, found, scope, self._auto_register
            )
            saved[node.uuid] = node
            edges.extend(node_edges)
            queue.extend(node.children)
            queue.extend(found)
        errors = [_save_error(e, self.__error_node(e)) for e in self._errors]
        return RunState(
            run_id=self.name,
            status=self._status,
            saved_at=saved_at,
            description=self.description,
            roots=list(dict.fromkeys(root.uuid for root in self._roots)),
            nodes=nodes,
            edges=edges,
            errors=errors,
            events=self.events,
        )

    def validate(self, codec: Codec | None = None) -> None:
        """
        Checks, now, that a checkpoint could save the whole run and that
        every stored forward target works, and reports every problem at
        once. Visits the same nodes as `snapshot()`, in the same order.
        Changes nothing (except the registries, with `auto_register`),
        appends no event, never calls the clock or `on_checkpoint`, and
        works in every status, also during a run.

        With `auto_register` on, it registers each unregistered coroutine
        and hook that has an automatic name, like `snapshot()`; that is the
        only change it makes. For each node it checks: no other node has its
        uuid; its coroutine and hooks are registered (or, with
        `auto_register`, can be); its kwargs, output and hook kwargs can be
        encoded with `codec` (the executor's own `codec` when it is None);
        for each forward edge, the child has no kwarg
        of the forward name (unless this node already started once, see
        `events`) and the child's coroutine accepts it.

        Like `snapshot()`, it calls each lambda in a visited node's kwargs or
        hook kwargs once per call, and reports what `snapshot()` would raise.
        A lambda that read a node that has not finished is not a problem: it
        is saved as a `{"$lambda": ...}` marker, and the run goes on.

        It checks the tree as it is when called. It cannot see what the run
        will produce: an output that cannot be encoded, a hook that connects
        a node whose coroutine is not registered, or a hook that connects
        with a `Node.AUTO` that does not resolve. Those still fail the run
        at the checkpoint or at the forward.

        Raises:
            ValidationError: one or more problems; `problems` lists them all.
        """
        if codec is None:
            codec = self._codec
        problems: list[Exception] = []
        ran = {event.node for event in self._events if event.type == "node_started"}
        seen: dict[str, Node] = {}
        reported: set[int] = set()  # ? REASON: each duplicate node reported once
        scope = SaveScope(self._roots)
        queue: deque[Node] = deque(self._roots)
        while queue:
            node = queue.popleft()
            known = seen.get(node.uuid)
            if known is not None:
                if known is not node and id(node) not in reported:
                    reported.add(id(node))
                    problems.append(_duplicate_uuid_error(node.uuid))
                continue
            seen[node.uuid] = node
            found: list[Node] = []
            _check_node(node, codec, found, ran, problems, scope, self._auto_register)
            queue.extend(node.children)
            queue.extend(found)
        if problems:
            lines = "".join(f"\n- {problem}" for problem in problems)
            raise ValidationError(
                f"Run {self.name!r} is not valid: {len(problems)} problem(s) "
                f"found.{lines}",
                problems=problems,
            )

    @classmethod
    def restore(
        cls,
        state: RunState,
        *,
        codec: Codec | None = None,
        clock: Callable[[], datetime] | None = None,
        on_checkpoint: Callable[[RunState], Awaitable[Any]] | None = None,
        auto_register: bool = False,
        auto_register_from: Iterable[ModuleType] | None = None,
    ) -> "TreeExecutor[Any]":
        """
        Builds a new executor that holds the run saved in `state`: the same
        nodes, edges, forward targets, hooks, errors, event log and status.
        Runs no node and no hook, never calls the clock, and changes neither
        `state` nor the registries. The new executor shares no mutable object
        with `state`.

        Task and hook names are looked up in `TaskRegistry` and
        `HookRegistry`. `restore()` never imports a module and never
        resolves a dotted name from `state`. `auto_register_from` is a list
        of module objects that the caller imported: a name the registries
        do not have is then matched against the automatic names
        (`module.qualname`) of the async functions defined in those modules
        (at module level or in a class body). Those functions are an
        allow-list: a changed save can pick any of them for any slot. A match is used for the node
        but not added to the registries; the registries always win.
        Passing `auto_register_from` also turns `auto_register` on for the
        new executor, so its next save registers those functions.
        `auto_register` alone sets the new executor's flag, as in
        `TreeExecutor()`. `codec` decodes `{"$codec": ...}` values and becomes
        the new executor's `codec`, so its checkpoints and snapshots encode
        with it; it is not stored in `state`. `clock` becomes the new executor's clock. A node saved as
        `running` is restored as `ready`. Each saved error becomes a
        `RestoredError`. `on_checkpoint` becomes the new executor's hook; it
        is not stored in `state` and `restore()` never calls it. A state
        saved with status `running` (a crash save) can be resumed once with
        `resume()`. A state that ended (completed, failed or cancelled)
        behaves like a live executor whose run ended: `run()` and
        `yielding()` run no node and return the results unchanged, while
        `resume()` still runs a failed one again.

        `results` is rebuilt from the event log: the restored Node at each
        `node_finished` event of a normal node, and one `Chunk` per saved
        `aggregated_output` item of a yielding node. The saved state keeps
        only the last run of each node, so a node that ran more than once
        appears once per `node_finished` event as the same Node showing its
        latest output, and only the last run's chunks of a yielding node are
        rebuilt, at the event that ended that run (at the end of the list
        when no event did, as after a crash). Earlier runs' chunks are lost.
        A node that finished and then left the tree is not saved by
        `snapshot()`, so its results are not rebuilt.

        Raises:
            TypeError: `on_checkpoint` is neither None nor callable,
                `auto_register` is not a bool, or `auto_register_from` is
                not a list of module objects (a str or a single module is
                refused).
            ValueError: a root or an edge end is not in `state.nodes`.
            UnregisteredTaskError: a task or hook name is not registered.
            UnserializableValueError: a value cannot be decoded; `node` and
                `slot` say where it is.
            PendingLambdaError: the state can go on (created, running,
                paused or failed) and a node that can run again (not done,
                or on a cycle) holds a `{"$lambda": ...}` marker, or any node
                holds one in its `on_connect` / `on_disconnect` kwargs. Such
                a lambda cannot be rebuilt. A completed, cancelled or pausing
                state restores with the markers as placeholders, for
                inspection; `run()` then refuses them. A subclass of
                UnserializableValueError.
        """
        _check_on_checkpoint(on_checkpoint)
        _check_auto_register(auto_register)
        extra = None
        if auto_register_from is not None:
            extra = _module_functions(auto_register_from)
            auto_register = True
        _check_structure(state)
        nodes: dict[str, Node] = {}
        for uuid, saved in state.nodes.items():
            nodes[uuid] = _create_node(uuid, saved, extra)
        for uuid, saved in state.nodes.items():
            _fill_node(nodes[uuid], saved, nodes, codec, extra)
        for edge in state.edges:
            _wire_edge(edge, nodes, codec, extra)
        # ? REASON: after the edges, so cycles are known. A node that can run
        # again (not done, or on a cycle) cannot use a lambda that was saved
        # as a marker. A run that cannot go on (completed, cancelled,
        # pausing) is restored for inspection with its placeholders; run()
        # on it refuses them. on_connect and on_disconnect run whenever a hook
        # connects or disconnects a node, so they count for every node.
        if RunStatus(state.status) in _CAN_GO_ON:
            scope = SaveScope(nodes.values())
            for node in nodes.values():
                for slot, path, marker in _pending_in(node):
                    if scope.pending(node) or slot in _CONNECT_HOOK_SLOTS:
                        raise _pending_lambda_error(node.uuid, slot, path, marker)
        has_placeholders = any(
            next(_pending_in(node), None) is not None for node in nodes.values()
        )
        executor = cls(
            uuid=state.run_id,
            description=state.description,
            roots=[nodes[uuid] for uuid in state.roots],
            clock=clock,
            on_checkpoint=on_checkpoint,
            codec=codec,
            auto_register=auto_register,
        )
        executor._status = RunStatus(state.status)
        executor._has_placeholders = has_placeholders
        executor._restored_running = executor._status is RunStatus.RUNNING
        for saved_error in state.errors:
            error = RestoredError(
                saved_error.message,
                error_type=saved_error.type,
                traceback=saved_error.traceback,
            )
            executor._errors.append(error)
            if saved_error.node is not None:
                executor._error_nodes.append((error, saved_error.node))
        executor._events = [
            replace(event, data=copy.deepcopy(event.data)) for event in state.events
        ]
        executor._terminal_logged = any(
            event.type in _TERMINAL_EVENTS for event in executor._events
        )
        executor._output = _rebuilt_results(nodes, executor._events)
        if executor._status in (
            RunStatus.COMPLETED,
            RunStatus.FAILED,
            RunStatus.CANCELLED,
        ):
            # ? REASON: as on a live executor whose run ended, a second run()
            # or yielding() runs no node; resume() clears the flag.
            executor._stop.set()
        return executor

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
        # ? REASON: the workers of an earlier call have all exited and used
        # their sentinels; this new set of workers has none queued yet.
        self._stop_sentinels = 0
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
        # ? REASON: resume() gives the executor a new queue. A worker of an
        # earlier run that wakes up late must mark its item done on the queue
        # it took it from, or the new run's queue.join() returns too early.
        queue = self._queue
        while True:
            node: Node = await queue.get()
            if node is None:
                queue.task_done()
                break
            if self._stop.is_set():
                # ? REASON: stop means "run no more nodes", not "exit". Keep
                # draining so queue.join() returns; workers exit only on the
                # None sentinels, which keeps every sentinel consumed.
                queue.task_done()
                self._enqueued_nodes.discard(node)
                continue

            self._busy += 1
            node.status = NodeStatus.RUNNING
            node.runs += 1
            finished = False
            paused = False
            try:
                try:
                    self.__log("node_started", node.uuid)
                    if self._has_placeholders:
                        # ? REASON: a node that a hook queued later (for
                        # example by connecting it again) must not get a
                        # placeholder as an argument.
                        _refuse_placeholders([node], "run")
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
                    finished = True
                except Pause:
                    # ? REASON: control flow, not an error. The node is not done: it
                    # goes back to READY with no result and runs again on resume().
                    node.status = NodeStatus.READY
                    self.__request_pause(node.uuid)
                    self._stop.set()  # ? REASON: also when already PAUSING or CANCELLED
                    paused = True
                    logger.info(
                        f"{'|   ' * node.metadata.level}\033[4m\033[93mPaused\033[0m by {node}"
                    )
                except Exception as e:  # noqa: BLE001 - isolate failing node coroutines; errors are recorded in executor.errors
                    node.status = NodeStatus.FAILED
                    self.__log(
                        "node_failed",
                        node.uuid,
                        {"type": type(e).__name__, "message": str(e)},
                    )
                    self._errors.append(e)
                    self._error_nodes.append((e, node.uuid))
                    logger.error(
                        f"{'|   ' * (node.metadata.level - 1) + ('|---' if node.metadata.level > 0 else '')}\033[4;31mError\033[0m on {node}: {e}",
                        exc_info=True,
                    )
                    self._stop.set()

                # ? REASON: outside the node's try, so a failing save is not a
                # node failure; while this worker is still busy, so queue.join()
                # cannot return during the call; and before any child is
                # queued, so a failing save stops the tree before a child starts.
                # A node that raised Pause logged neither node_finished nor
                # node_failed, so it gets no call here; the run's end saves it.
                if not paused:
                    await self.__checkpoint()

                if finished:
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
            finally:
                self._busy -= 1  # before adjust, so this worker already reads as idle
                queue.task_done()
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
        self.__stop_workers()

    def __stop_workers(self) -> None:
        """The synchronous body of `__shutdown()`."""
        self._stop.set()
        for _ in range(len(self._workers) - self._stop_sentinels):
            self._queue.put_nowait(None)
        self._stop_sentinels = max(self._stop_sentinels, len(self._workers))

    def __mark_running(self, at: datetime | None):
        """
        CREATED -> RUNNING, and appends `run_started` stamped `at`. A run
        stopped before it started stays CANCELLED and appends nothing.
        """
        if self._status is RunStatus.CREATED and at is not None:
            self._status = RunStatus.RUNNING
            self.__append(at, "run_started")

    def __mark_ended(self) -> bool:
        """
        Decides the status when a run ends. A node error (or a clock error)
        recorded since the latest `resume()` gives FAILED, even after a user
        stop or a pause. Otherwise RUNNING becomes COMPLETED, CANCELLED stays
        CANCELLED, and PAUSING becomes PAUSED with one `paused` event.
        `paused` is not terminal: `resume()` can run the run again. A
        terminal status never changes again.
        Returns True when it appended the terminal or `paused` event.
        """
        if self._terminal_logged:
            return False
        if self._status not in (
            RunStatus.RUNNING,
            RunStatus.PAUSING,
            RunStatus.CANCELLED,
        ):
            return False
        at = self.__stamp()  # ? REASON: before the decision, so a clock error FAILs
        if len(self._errors) > self._errors_at_resume:
            self._status = RunStatus.FAILED
        elif self._status is RunStatus.PAUSING:
            self._status = RunStatus.PAUSED
            self.__append(at, "paused")  # ? REASON: not terminal; resume() goes on
            return True
        elif self._status is RunStatus.RUNNING:
            self._status = RunStatus.COMPLETED
        self._terminal_logged = True
        self.__append(at, self._status.value)
        return True

    async def __checkpoint(self) -> bool:
        """
        Awaits `on_checkpoint` once with a new `snapshot()`, taken inside
        `_checkpoint_lock` so calls never overlap and each call sees every
        event the previous one saw. Does nothing without a hook.

        Any Exception (from the hook, from `snapshot()`, or because the hook
        returned something not awaitable) is recorded in `errors` with no
        node, logged, appended as a `checkpoint_failed` event (data: `type`,
        `message`), and stops the tree like a node error. A `Pause` raised
        by the hook cannot pause the run; it is recorded as a RuntimeError.
        Returns False when the call failed, True otherwise.
        """
        if self._on_checkpoint is None:
            return True
        async with self._checkpoint_lock:
            try:
                try:
                    await self._on_checkpoint(self.snapshot())
                except Pause as pause:  # ? REASON: Pause is a BaseException
                    raise RuntimeError(
                        "on_checkpoint raised Pause; a checkpoint cannot pause the run."
                    ) from pause
            except Exception as e:  # noqa: BLE001 - a failing save stops the tree like a node error
                self._errors.append(e)
                logger.error(f"Checkpoint failed: {e}", exc_info=True)
                self.__log(
                    "checkpoint_failed",
                    data={"type": type(e).__name__, "message": str(e)},
                )
                self._stop.set()
                return False
        return True

    async def __end_run(self) -> None:
        """
        Ends a run: `__mark_ended()`, then, when it appended the terminal
        or `paused` event, the final `on_checkpoint` call. If that call
        fails, a COMPLETED, CANCELLED or PAUSED run becomes FAILED with one
        more `failed` event (the hook already saw the earlier event); the
        hook is not called again.
        """
        if not self.__mark_ended():
            return
        if await self.__checkpoint():
            return
        if self._status in (
            RunStatus.COMPLETED,
            RunStatus.CANCELLED,
            RunStatus.PAUSED,
        ):
            at = self.__stamp()
            self._status = RunStatus.FAILED
            self._terminal_logged = True
            self.__append(at, RunStatus.FAILED.value)

    def pause(self) -> None:
        """
        Pauses a running tree between nodes. Synchronous and idempotent: it
        sets a flag and returns at once, and never raises.

        Does nothing unless `status` is RUNNING. While RUNNING it sets
        `status` to PAUSING, appends one `pause_requested` event with
        `data={"by": "host"}`, and stops the tree: no new node starts and no
        child is queued, while the nodes already running finish normally
        (their output, hooks and results are kept). Then `run()`,
        `yielding()` or `resume()` returns with `status` PAUSED and one
        `paused` event. Nodes taken off the queue without starting stay
        READY; `resume()` runs them and the rest of the tree.

        Safe to call from a hook or a node coroutine that holds the executor:
        it waits for nothing. A pause is not an error: it adds nothing to
        `errors`. If a node error is recorded before the run stops, the run
        ends FAILED instead. `stop_tree()` after `pause()` cancels the run.

        A node can also pause the run by raising `grafo.Pause`: that requests
        the pause with `data={"by": <node uuid>}` and leaves that node READY,
        with no result, to run again on `resume()`.
        """
        self.__request_pause("host")

    def __request_pause(self, by: str) -> None:
        """
        The pause request shared by `pause()` (`by="host"`) and a node that
        raises `Pause` (`by=<node uuid>`). Does nothing unless `status` is
        RUNNING. While RUNNING: status PAUSING, one `pause_requested` event
        with `data={"by": by}`, then the stop flag.
        """
        if self._status is not RunStatus.RUNNING:
            return
        self._status = RunStatus.PAUSING
        self.__log("pause_requested", data={"by": by})
        self._stop.set()

    async def stop_tree(self) -> None:
        """
        Gracefully stops all workers. Running nodes finish; no new node starts.

        Sets `status` to CANCELLED at once when the run has not ended yet
        (CREATED, RUNNING or PAUSING). A node error recorded by the end of the
        run still turns it into FAILED. After the run has ended, `status` does
        not change.

        When no `run()`, `resume()` or `yielding()` call is driving the run
        (for example on an executor that `restore()` built from a crash save),
        no run end follows, so it appends the `cancelled` event itself.
        """
        was = self._status
        await self.__shutdown()
        if was in (RunStatus.CREATED, RunStatus.RUNNING, RunStatus.PAUSING):
            self._status = RunStatus.CANCELLED
            if (
                was is not RunStatus.CREATED
                and not self._in_call
                and not self._terminal_logged
            ):
                self._terminal_logged = True
                self.__log(RunStatus.CANCELLED.value)

    def __cancelled(self) -> None:
        """
        The task that awaits `run()`, `resume()` or `yielding()` was
        cancelled. Stops the tree like `stop_tree()` (running nodes are not
        cancelled; no new node starts) and, unless the run already ended or
        paused, sets CANCELLED and appends the `cancelled` event.
        """
        self.__stop_workers()
        if self._terminal_logged or self._status is RunStatus.PAUSED:
            return
        self._status = RunStatus.CANCELLED
        self._terminal_logged = True
        self.__log(RunStatus.CANCELLED.value)

    def __check_can_run(self, method: str) -> None:
        """
        Raises RunStatusError when `run()` or `yielding()` would start the
        roots again over a run that is paused, pausing or still running.
        CREATED, COMPLETED, FAILED and CANCELLED keep their 0.3.7 behaviour.
        """
        status = self._status
        if status in (RunStatus.PAUSED, RunStatus.PAUSING, RunStatus.RUNNING):
            raise RunStatusError(
                f"Cannot call {method}() on run {self.name!r}: its status is "
                f"{status.value!r}; call resume() to go on from where it stopped.",
                status=status,
            )

    async def run(self) -> list[Node[N] | Chunk[N]]:
        """
        Runs the tree with the specified number of workers and returns a new
        list with every result of the whole run (the same as `results`): the
        Node of each normal node run that finished and one `Chunk` per item
        a yielding node yielded, oldest first.

        Raises:
            RunStatusError: the status is PAUSED, PAUSING or RUNNING (for
                example a run that `restore()` built from a paused save);
                call `resume()` instead. Nothing changes.
            ValidationError: `on_checkpoint` is set and `validate()` found a
                problem. Raised before any node starts; nothing changes.
        """
        self.__check_can_run("run")
        if self._on_checkpoint is not None:
            self.validate()
        # ? REASON: run() starts every node again, done ones too.
        _refuse_placeholders(_graph_nodes(self._roots), "run")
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

        await self.__drive()

        end_time = time.perf_counter()
        logger.info(
            f"{'|   ' * (base_level - 1) + ('|---' if base_level > 0 else '')}\033[4m\033[90m{self._uuid} complete in {end_time - start_time:.2f} seconds.\033[0m"
        )
        return list(self._output)

    async def resume(self) -> list[Node[N] | Chunk[N]]:
        """
        Runs a FAILED or PAUSED run again from where it stopped, on this
        executor or on one built by `restore()`, and returns a new list with
        every result of the whole run (the same as `results`): the results
        from before the pause or failure, then the results of this call.
        After a crash, an executor that `restore()` built from a
        state saved while the run was `running` (for example by
        `on_checkpoint`) can be resumed once too.

        The nodes to run are worked out from the graph and the event log:
        failed nodes, nodes whose last run started and did not finish, roots
        that never ran, and nodes whose parents all finished after the node
        last started (this also runs a finished node in a cycle again). Before
        a node that ran before is queued, the values it forwarded into its
        children are removed so it can forward again. Appends one `resumed`
        event, then runs like `run()`. The run ends FAILED only when an error
        is recorded during this call; earlier errors stay in `errors`.

        Raises:
            RunStatusError: the status is not FAILED or PAUSED, and this is
                not an executor that `restore()` built from a `running` state
                and that no `resume()` has started on yet. Nothing changes.
            ValidationError: `on_checkpoint` is set and `validate()` found a
                problem. Checked after the status; nothing changes, so a
                crash save can still be resumed once the problem is fixed.
            TypeError: the clock did not return a `datetime.datetime`.
            ValueError: the clock returned a naive datetime.
            Any error the clock raises. On a clock error nothing changes.
        """
        status = self._status
        crash_save = status is RunStatus.RUNNING and self._restored_running
        if status not in (RunStatus.FAILED, RunStatus.PAUSED) and not crash_save:
            raise RunStatusError(
                f"Cannot resume run {self.name!r}: its status is {status.value!r}; "
                f"only 'failed' and 'paused' runs can be resumed.",
                status=status,
            )
        if self._on_checkpoint is not None:
            self.validate()
        scope = SaveScope(self._roots)
        _refuse_placeholders(
            [n for n in _graph_nodes(self._roots) if scope.pending(n)], "run"
        )
        # ? REASON: read the clock before anything changes, so a failing clock
        # leaves the executor untouched.
        resumed_at = self._now()
        self._restored_running = False  # ? REASON: a crash save resumes once
        ready = _ready_nodes(self._roots, self._events)
        ran_before = {e.node for e in self._events if e.type == "node_started"}

        self._stop.clear()
        self._stop_sentinels = 0
        self._terminal_logged = False
        self._workers = []
        self._busy = 0
        self._enqueued_nodes = set()
        self._queue = asyncio.Queue()
        # ? REASON: a lock that made a call wait is bound to that event loop;
        # resume() may run in a new one (a new asyncio.run()).
        self._checkpoint_lock = asyncio.Lock()
        self._errors_at_resume = len(self._errors)

        self._status = RunStatus.RUNNING
        self.__append(resumed_at, "resumed")
        # ? REASON: a node that failed or paused after it set its done-event
        # (in forwarding or on_after_run) must not let a child start early.
        # restore() sets the event only for DONE nodes; do the same here.
        for node in _graph_nodes(self._roots):
            if node.status is not NodeStatus.DONE:
                node._event.clear()
        for node in ready:
            if node.uuid in ran_before:
                _clear_forwarded(node)
        for node in ready:
            self.__enqueue(node)
        self._workers = [asyncio.create_task(self.__worker()) for _ in ready]
        logger.info(f"Resuming {self._uuid} with {len(ready)} ready node(s)...")

        await self.__drive()
        return list(self._output)

    async def __drive(self) -> None:
        """
        Waits for the queued work, stops the workers and ends the run. If the
        awaiting task is cancelled, the run is cancelled (`__cancelled()`)
        and CancelledError propagates.
        """
        self._in_call = True
        try:
            await self._queue.join()
            await self.__shutdown()
            await asyncio.gather(*self._workers, return_exceptions=True)
            await self.__end_run()
        except asyncio.CancelledError:
            self.__cancelled()
            raise
        finally:
            self._in_call = False

    async def yielding(
        self,
        latency: float = 0.01,
    ) -> AsyncGenerator[Node[N] | Chunk[N], None]:
        """
        Runs the tree with the specified number of workers and yields results as they are set.

        Reads the run's results list from its start and never takes items
        out, so `results` still holds every item afterwards. A new
        `yielding()` call yields the whole list so far, then new items. It
        ends when the run stops, fails or pauses, after the remaining items.

        Raises:
            RunStatusError: the status is PAUSED, PAUSING or RUNNING; call
                `resume()` instead. Raised by the first `__anext__()`;
                nothing changes.
            ValidationError: `on_checkpoint` is set and `validate()` found a
                problem. Raised by the first `__anext__()`, before any node
                starts; nothing changes.
        """
        self.__check_can_run("yielding")
        if self._on_checkpoint is not None:
            self.validate()
        _refuse_placeholders(_graph_nodes(self._roots), "run")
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

        self._in_call = True
        # ? REASON: walk the list with a local index and never take items out,
        # so the list keeps every result of the run.
        index = 0
        try:
            while len(self._enqueued_nodes) > 0 or index < len(self._output):
                while index < len(self._output):
                    index += 1
                    yield self._output[index - 1]
                if self._stop.is_set() and index >= len(self._output):
                    break
                await asyncio.sleep(latency)  # ? REASON: prevent busy-waiting

            await self._queue.join()
            await self.__shutdown()
            await asyncio.gather(*self._workers, return_exceptions=True)

            # ? REASON: Yield any remaining results safely
            while index < len(self._output):
                index += 1
                yield self._output[index - 1]
            await self.__end_run()
        except asyncio.CancelledError:
            self.__cancelled()
            raise
        finally:
            self._in_call = False

        end_time = time.perf_counter()
        logger.info(
            f"{'|   ' * (base_level - 1) + ('|---' if base_level > 0 else '')}\033[4m\033[90m{self._uuid} complete in {end_time - start_time:.2f} seconds.\033[0m"
        )
