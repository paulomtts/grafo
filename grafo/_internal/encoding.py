"""
Encoding of Python values into JSON-safe data and back.

`encode` turns node kwargs, hook kwargs and outputs into data that
`json.dumps(..., allow_nan=False)` accepts: a `Node` becomes `{"$node": uuid}`,
and a value with no JSON form goes to an optional `Codec` as
`{"$codec": payload}`. A lambda (any plain Python function, as `Node` calls
any of them at run time) is called once while the `output` and
`aggregated_output` reads it makes are recorded. A node's output is not
final when `SaveScope.pending()` says so (not done, or on a cycle); reading it
then gives a `PendingOutput` proxy that raises on any use.

- it read exactly one node of the tree and returned that read untouched:
  `{"$output_of": uuid}`, decoded as a function that reads that output again;
- it read an output that is not final, or its owner is on a cycle and it read
  any node (and the rule above does not apply), also when it raised:
  `{"$lambda": {"reads": [uuid, ...]}}`. Its value is not known yet;
- otherwise its result is encoded.

`decode` reverses it.

This module is not imported by `grafo._internal` (it imports `grafo.components`,
which imports `grafo._internal`); import it by its full path.
"""

import inspect
import math
import types
from collections.abc import Iterable, Mapping
from typing import Any, Protocol

from grafo.components import Node, track_output_reads
from grafo.errors import Pause, UnserializableValueError
from grafo.state import NodeStatus

NODE_KEY = "$node"
CODEC_KEY = "$codec"
LAMBDA_KEY = "$lambda"
OUTPUT_OF_KEY = "$output_of"
_RESERVED_KEYS = (NODE_KEY, CODEC_KEY, LAMBDA_KEY, OUTPUT_OF_KEY)
_ROOT = "$"


class PendingLambda:
    """
    Stands for a lambda that a save stored as `{"$lambda": {"reads": [...]}}`:
    it read the output of a node that had not finished. `restore()` puts one
    in a node that is done (it never runs again), so a new save stores the
    same marker. It is not a function, so it is never called.

    `reads` holds the uuids of the unfinished nodes the lambda read.
    """

    __slots__ = ("reads",)

    def __init__(self, reads: tuple[str, ...]) -> None:
        self.reads = reads

    def __repr__(self) -> str:
        return f"PendingLambda(reads={list(self.reads)!r})"

    def __eq__(self, other: object) -> bool:
        return isinstance(other, PendingLambda) and other.reads == self.reads

    def __hash__(self) -> int:
        return hash(self.reads)


class Codec(Protocol):
    """
    Encodes values that the built-in rules do not handle, and decodes them back.

    `encode` must return plain JSON data (`None`, `bool`, `int`, `str`, finite
    `float`, `list`/`tuple` and `dict` with `str` keys).
    """

    def encode(self, value: Any) -> Any: ...

    def decode(self, data: Any) -> Any: ...


def _is_lambda(value: Any) -> bool:
    """
    True for any plain Python function (`types.FunctionType`), named or not,
    as `Node` calls each one in its kwargs when it runs. An `async def`
    function is not called: that would only make a coroutine nobody awaits.
    """
    return (
        isinstance(value, types.FunctionType)
        and not inspect.iscoroutinefunction(value)
        and not inspect.isasyncgenfunction(value)
    )


def _is_plain_scalar(value: Any) -> bool:
    if value is None or type(value) in (bool, int, str):
        return True
    return type(value) is float and math.isfinite(value)


def _is_reserved_marker(value: dict[Any, Any]) -> bool:
    return len(value) == 1 and next(iter(value)) in _RESERVED_KEYS


class SaveScope:
    """
    What one save knows about the tree.

    - `in_tree(node)`: the node is reached from the roots through
      `children`, so the save stores it. With `roots=None` every node is.
    - `on_cycle(node)`: the node lies on a directed cycle of `children`
      edges, so a resume can run it again even when it is done.
    - `pending(node)`: the node's output is not final: it is not done, or it
      is on a cycle.
    - `owner`: the node whose values are being encoded; set by the save
      before it encodes each node.
    """

    def __init__(self, roots: Iterable[Node] | None) -> None:
        self.owner: Node | None = None
        self._tree: set[Node] | None = None
        # ? REASON: Tarjan's SCC state, kept across calls so a node met
        # later (through a reference) extends it without redoing the tree.
        self._index: dict[Node, int] = {}
        self._cyclic: set[Node] = set()
        if roots is not None:
            roots = list(roots)
            self._tree = set()
            queue = list(roots)
            while queue:
                node = queue.pop()
                if node not in self._tree:
                    self._tree.add(node)
                    queue.extend(node.children)
            for root in roots:
                self._scan(root)

    def in_tree(self, node: Node) -> bool:
        return self._tree is None or node in self._tree

    def on_cycle(self, node: Node) -> bool:
        if node not in self._index:
            self._scan(node)
        return node in self._cyclic

    def pending(self, node: Node) -> bool:
        return node.status is not NodeStatus.DONE or self.on_cycle(node)

    def _scan(self, start: Node) -> None:
        """Iterative Tarjan from `start` over nodes not indexed yet."""
        if start in self._index:
            return
        low: dict[Node, int] = {}
        stack: list[Node] = []
        on_stack: set[Node] = set()
        work: list[tuple[Node, int]] = [(start, 0)]
        while work:
            node, next_child = work.pop()
            if next_child == 0:
                self._index[node] = low[node] = len(self._index)
                stack.append(node)
                on_stack.add(node)
            children = node.children
            if next_child < len(children):
                work.append((node, next_child + 1))
                child = children[next_child]
                if child not in self._index:
                    work.append((child, 0))
                elif child in on_stack:
                    low[node] = min(low[node], self._index[child])
                continue
            for child in children:
                if child in on_stack and child in low:
                    low[node] = min(low[node], low[child])
            if low[node] == self._index[node]:
                component = []
                while True:
                    member = stack.pop()
                    on_stack.discard(member)
                    component.append(member)
                    if member is node:
                        break
                if len(component) > 1 or node in node.children:
                    self._cyclic.update(component)


class _Context:
    """What the encoding functions pass down: the `found` list and the scope."""

    __slots__ = ("found", "scope")

    def __init__(self, found: list[Node] | None, scope: SaveScope) -> None:
        self.found = found
        self.scope = scope


def encode(
    value: Any,
    *,
    codec: Codec | None = None,
    found: list[Node] | None = None,
    scope: "SaveScope | None" = None,
) -> Any:
    """
    Return a JSON-safe copy of `value`.

    If `found` is a list, each `Node` met while encoding (also one a lambda
    returns) is appended to it, in the order it is met.

    `scope` tells which nodes are in the saved tree and whose output is not
    final; without it, every node counts as in the tree and a node's output
    is final once it is done.

    :raises UnserializableValueError: if a value cannot be encoded; `err.path`
        names its position, starting at `$`.
    """
    ctx = _Context(found, scope or SaveScope(None))
    return _encode(value, _ROOT, codec, set(), ctx)


def _encode(
    value: Any,
    path: str,
    codec: Codec | None,
    stack: set[int],
    ctx: "_Context",
) -> Any:
    if _is_plain_scalar(value):
        return value
    if isinstance(value, Node):
        if ctx.found is not None:
            ctx.found.append(value)
        return {NODE_KEY: value.uuid}
    if isinstance(value, PendingLambda):
        return {LAMBDA_KEY: {"reads": list(value.reads)}}
    if _is_lambda(value):
        return _encode_lambda(value, path, codec, stack, ctx)
    if type(value) in (list, tuple, dict):
        if id(value) in stack:
            raise UnserializableValueError(
                f"Cannot encode value at {path}: the container contains itself "
                f"(a cycle).",
                path=path,
            )
        stack.add(id(value))
        try:
            if type(value) is dict:
                return _encode_dict(value, path, codec, stack, ctx)
            return [
                _encode(item, f"{path}[{index}]", codec, stack, ctx)
                for index, item in enumerate(value)
            ]
        finally:
            stack.discard(id(value))
    if codec is None:
        raise UnserializableValueError(
            f"Cannot encode value at {path}: type {type(value).__qualname__!r} "
            f"is not JSON; a codec is needed to save it.",
            path=path,
        )
    return {CODEC_KEY: _encode_payload(value, path, codec)}


def _unfinished(reads: list[tuple[Node, Any]], scope: "SaveScope") -> list[str]:
    """The sorted, unique uuids of the nodes in `reads` whose output is not
    final (`scope.pending`)."""
    return sorted({node.uuid for node, _ in reads if scope.pending(node)})


def _all_reads(reads: list[tuple[Node, Any]]) -> list[str]:
    return sorted({node.uuid for node, _ in reads})


def _owner_on_cycle(scope: SaveScope) -> bool:
    return scope.owner is not None and scope.on_cycle(scope.owner)


def _encode_lambda(
    fn: Any,
    path: str,
    codec: Codec | None,
    stack: set[int],
    ctx: "_Context",
) -> Any:
    """Calls `fn` once, recording its output reads, and applies the rules in
    the module docstring."""
    scope = ctx.scope
    with track_output_reads(scope.pending) as reads:
        try:
            result = fn()
        except (Exception, Pause) as exc:  # ? REASON: Pause is a BaseException
            unfinished = _unfinished(reads, scope)
            if unfinished:
                return {LAMBDA_KEY: {"reads": unfinished}}
            if reads and _owner_on_cycle(scope):
                return {LAMBDA_KEY: {"reads": _all_reads(reads)}}
            raise UnserializableValueError(
                f"Cannot encode value at {path}: the lambda raised "
                f"{type(exc).__qualname__}: {exc}",
                path=path,
            ) from exc
    read_nodes = list(dict.fromkeys(node for node, _ in reads))
    if (
        len(read_nodes) == 1
        and scope.in_tree(read_nodes[0])
        and any(value is result for _, value in reads)
    ):
        return {OUTPUT_OF_KEY: read_nodes[0].uuid}
    unfinished = _unfinished(reads, scope)
    if unfinished:
        return {LAMBDA_KEY: {"reads": unfinished}}
    if reads and _owner_on_cycle(scope):
        # ? REASON: the owner runs again in its cycle; a value computed now
        # would be frozen, while the live run computes it again each time.
        return {LAMBDA_KEY: {"reads": _all_reads(reads)}}
    if _is_lambda(result):
        raise UnserializableValueError(
            f"Cannot encode value at {path}: the lambda returned a value of "
            f"type 'function' (another lambda), which is not called again.",
            path=path,
        )
    return _encode(result, path, codec, stack, ctx)


def _encode_dict(
    value: dict[Any, Any],
    path: str,
    codec: Codec | None,
    stack: set[int],
    ctx: "_Context",
) -> dict[str, Any]:
    for key in value:
        if type(key) is not str:
            raise UnserializableValueError(
                f"Cannot encode value at {path}: dict keys must be strings, "
                f"got {key!r}.",
                path=path,
            )
    if _is_reserved_marker(value):
        raise UnserializableValueError(
            f"Cannot encode value at {path}: a dict whose only key is "
            f"{next(iter(value))!r} is reserved by grafo.",
            path=path,
        )
    return {
        key: _encode(item, f"{path}[{key!r}]", codec, stack, ctx)
        for key, item in value.items()
    }


def _encode_payload(value: Any, path: str, codec: Codec) -> Any:
    try:
        payload = codec.encode(value)
    except Exception as exc:
        raise UnserializableValueError(
            f"Cannot encode value at {path}: the codec raised "
            f"{type(exc).__qualname__}: {exc}",
            path=path,
        ) from exc
    return _copy_plain_json(payload, path, set())


def _copy_plain_json(payload: Any, path: str, stack: set[int]) -> Any:
    """Copy a codec payload, accepting only plain JSON data. Errors use `path`,
    the original value's path."""
    if _is_plain_scalar(payload):
        return payload
    if type(payload) in (list, tuple, dict):
        if id(payload) in stack:
            raise UnserializableValueError(
                f"Cannot encode value at {path}: the codec returned a value "
                f"that is not JSON (a cycle).",
                path=path,
            )
        stack.add(id(payload))
        try:
            if type(payload) is dict:
                if any(type(key) is not str for key in payload):
                    raise UnserializableValueError(
                        f"Cannot encode value at {path}: the codec returned a "
                        f"value that is not JSON (a dict key is not a string).",
                        path=path,
                    )
                return {
                    key: _copy_plain_json(item, path, stack)
                    for key, item in payload.items()
                }
            return [_copy_plain_json(item, path, stack) for item in payload]
        finally:
            stack.discard(id(payload))
    raise UnserializableValueError(
        f"Cannot encode value at {path}: the codec returned a value that is not "
        f"JSON (type {type(payload).__qualname__!r}).",
        path=path,
    )


def decode(
    data: Any,
    *,
    nodes: Mapping[str, Node],
    codec: Codec | None = None,
) -> Any:
    """
    Return the value that `data` (an `encode` result after a JSON round trip)
    stands for. `{"$node": uuid}` becomes `nodes[uuid]`, `{"$output_of": uuid}`
    a function that returns that node's output when called, and
    `{"$lambda": ...}` a `PendingLambda`.

    :raises UnserializableValueError: if `data` cannot be decoded; `err.path`
        names its position, starting at `$`.
    """
    return _decode(data, _ROOT, nodes, codec)


def _decode(
    data: Any,
    path: str,
    nodes: Mapping[str, Node],
    codec: Codec | None,
) -> Any:
    if data is None or type(data) in (bool, int, float, str):
        return data
    if type(data) is list:
        return [
            _decode(item, f"{path}[{index}]", nodes, codec)
            for index, item in enumerate(data)
        ]
    if type(data) is dict and all(type(key) is str for key in data):
        if list(data) == [NODE_KEY]:
            return _decode_node(data[NODE_KEY], path, nodes)
        if list(data) == [CODEC_KEY]:
            return _decode_codec(data[CODEC_KEY], path, codec)
        if list(data) == [OUTPUT_OF_KEY]:
            node = _decode_node(data[OUTPUT_OF_KEY], path, nodes, OUTPUT_OF_KEY)
            return _output_reference(node)
        if list(data) == [LAMBDA_KEY]:
            return _decode_pending(data[LAMBDA_KEY], path)
        return {
            key: _decode(item, f"{path}[{key!r}]", nodes, codec)
            for key, item in data.items()
        }
    raise UnserializableValueError(
        f"Cannot decode data at {path}: it is not JSON "
        f"(type {type(data).__qualname__!r}, or a dict key that is not a string).",
        path=path,
    )


def _output_reference(node: Node) -> Any:
    """
    A plain function that returns `node`'s output (`aggregated_output` for a
    yielding node), as `lambda: node.output` would. `Node` calls it at run
    time, and a save stores it as `{"$output_of": uuid}` again.
    """

    def output_of() -> Any:
        if inspect.isasyncgenfunction(node.coroutine):
            return node.aggregated_output
        return node.output

    output_of.__qualname__ = f"output_of({node.uuid!r})"
    return output_of


def _decode_pending(payload: Any, path: str) -> PendingLambda:
    reads = payload.get("reads") if type(payload) is dict else None
    if (
        type(payload) is not dict
        or list(payload) != ["reads"]
        or type(reads) is not list
        or not all(type(uuid) is str for uuid in reads)
    ):
        raise UnserializableValueError(
            f"Cannot decode data at {path}: a {LAMBDA_KEY!r} marker must be "
            f'{{"reads": [uuid, ...]}}, got {payload!r}.',
            path=path,
        )
    return PendingLambda(tuple(reads))


def _decode_node(
    uuid: Any, path: str, nodes: Mapping[str, Node], key: str = NODE_KEY
) -> Node:
    if type(uuid) is not str:
        raise UnserializableValueError(
            f"Cannot decode data at {path}: a {key!r} reference must be a "
            f"string uuid, got {uuid!r}.",
            path=path,
        )
    if uuid not in nodes:
        raise UnserializableValueError(
            f"Cannot decode data at {path}: no node with uuid {uuid!r} was given.",
            path=path,
        )
    return nodes[uuid]


def _decode_codec(payload: Any, path: str, codec: Codec | None) -> Any:
    if codec is None:
        raise UnserializableValueError(
            f"Cannot decode data at {path}: it was saved by a codec; a codec is "
            f"needed to decode it.",
            path=path,
        )
    try:
        return codec.decode(payload)
    except Exception as exc:
        raise UnserializableValueError(
            f"Cannot decode data at {path}: the codec raised "
            f"{type(exc).__qualname__}: {exc}",
            path=path,
        ) from exc
