"""
Encoding of Python values into JSON-safe data and back.

`encode` turns node kwargs, hook kwargs and outputs into data that
`json.dumps(..., allow_nan=False)` accepts: a `Node` becomes `{"$node": uuid}`,
a lambda (any plain Python function, as `Node` calls any of them at run time)
is called once and its result is encoded, and any other value goes to an
optional `Codec` as `{"$codec": payload}`. `decode` reverses it.

This module is not imported by `grafo._internal` (it imports `grafo.components`,
which imports `grafo._internal`); import it by its full path.
"""

import inspect
import math
import types
from collections.abc import Mapping
from typing import Any, Protocol

from grafo.components import Node
from grafo.errors import Pause, UnserializableValueError

NODE_KEY = "$node"
CODEC_KEY = "$codec"
_RESERVED_KEYS = (NODE_KEY, CODEC_KEY)
_ROOT = "$"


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


def _deferred_lambda_error(value: Any, path: str) -> UnserializableValueError:
    kind = "lambda" if value.__name__ == "<lambda>" else "function"
    return UnserializableValueError(
        f"the {kind} at {path} runs when the node runs, so its value cannot be "
        f"saved before then; forward the value with connect(..., forward=...) "
        f"instead.",
        path=path,
    )


def _is_plain_scalar(value: Any) -> bool:
    if value is None or type(value) in (bool, int, str):
        return True
    return type(value) is float and math.isfinite(value)


def _is_reserved_marker(value: dict[Any, Any]) -> bool:
    return len(value) == 1 and next(iter(value)) in _RESERVED_KEYS


def encode(
    value: Any,
    *,
    codec: Codec | None = None,
    found: list[Node] | None = None,
    runs_later: bool = False,
) -> Any:
    """
    Return a JSON-safe copy of `value`.

    If `found` is a list, each `Node` met while encoding (also one a lambda
    returns) is appended to it, in the order it is met.

    `runs_later=True` is for the kwargs of a node that has not finished (it
    will run again on resume): a lambda there is still called, but unless it
    returns a `Node` the value is refused, since the node would compute it
    later from other values.

    :raises UnserializableValueError: if a value cannot be encoded; `err.path`
        names its position, starting at `$`.
    """
    return _encode(value, _ROOT, codec, set(), found, runs_later)


def _encode(
    value: Any,
    path: str,
    codec: Codec | None,
    stack: set[int],
    found: list[Node] | None,
    runs_later: bool = False,
) -> Any:
    if _is_plain_scalar(value):
        return value
    if isinstance(value, Node):
        if found is not None:
            found.append(value)
        return {NODE_KEY: value.uuid}
    if _is_lambda(value):
        try:
            result = value()
        except (Exception, Pause) as exc:  # ? REASON: Pause is a BaseException
            if runs_later:
                raise _deferred_lambda_error(value, path) from exc
            raise UnserializableValueError(
                f"Cannot encode value at {path}: the lambda raised "
                f"{type(exc).__qualname__}: {exc}",
                path=path,
            ) from exc
        if runs_later and not isinstance(result, Node):
            raise _deferred_lambda_error(value, path)
        if _is_lambda(result):
            raise UnserializableValueError(
                f"Cannot encode value at {path}: the lambda returned a value of "
                f"type 'function' (another lambda), which is not called again.",
                path=path,
            )
        return _encode(result, path, codec, stack, found, runs_later)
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
                return _encode_dict(value, path, codec, stack, found, runs_later)
            return [
                _encode(item, f"{path}[{index}]", codec, stack, found, runs_later)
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


def _encode_dict(
    value: dict[Any, Any],
    path: str,
    codec: Codec | None,
    stack: set[int],
    found: list[Node] | None,
    runs_later: bool,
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
        key: _encode(item, f"{path}[{key!r}]", codec, stack, found, runs_later)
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


def decode(data: Any, *, nodes: Mapping[str, Node], codec: Codec | None = None) -> Any:
    """
    Return the value that `data` (an `encode` result after a JSON round trip)
    stands for. `{"$node": uuid}` becomes `nodes[uuid]`.

    :raises UnserializableValueError: if `data` cannot be decoded; `err.path`
        names its position, starting at `$`.
    """
    return _decode(data, _ROOT, nodes, codec)


def _decode(
    data: Any, path: str, nodes: Mapping[str, Node], codec: Codec | None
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
        return {
            key: _decode(item, f"{path}[{key!r}]", nodes, codec)
            for key, item in data.items()
        }
    raise UnserializableValueError(
        f"Cannot decode data at {path}: it is not JSON "
        f"(type {type(data).__qualname__!r}, or a dict key that is not a string).",
        path=path,
    )


def _decode_node(uuid: Any, path: str, nodes: Mapping[str, Node]) -> Node:
    if type(uuid) is not str:
        raise UnserializableValueError(
            f"Cannot decode data at {path}: a {NODE_KEY!r} reference must be a "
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
