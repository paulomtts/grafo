"""
Tests for value encoding: `encode`/`decode` in `grafo._internal.encoding`, the
`Codec` protocol and `UnserializableValueError`.
"""

import copy
import enum
import json
import re
from collections import OrderedDict, namedtuple
from datetime import datetime, timezone

import pytest

import grafo
from grafo import Codec, Node, UnserializableValueError
from grafo._internal.encoding import decode, encode


async def noop_coroutine():
    return None


def make_node(uuid: str) -> Node:
    return Node(coroutine=noop_coroutine, uuid=uuid)


def assert_error_path(excinfo, path: str) -> None:
    assert excinfo.value.path == path
    assert path in str(excinfo.value)


class DatetimeSetCodec:
    """Test codec: datetime -> ISO string, set -> sorted list."""

    def encode(self, value):
        if isinstance(value, datetime):
            return {"kind": "datetime", "iso": value.isoformat()}
        if isinstance(value, set):
            return {"kind": "set", "items": sorted(value)}
        raise TypeError(f"cannot encode {type(value).__qualname__}")

    def decode(self, data):
        if data["kind"] == "datetime":
            return datetime.fromisoformat(data["iso"])
        return set(data["items"])


class RecordingCodec:
    """Test codec that records every value it is asked to encode."""

    def __init__(self):
        self.seen = []

    def encode(self, value):
        self.seen.append(value)
        return "recorded"

    def decode(self, data):
        return data


class ReturningCodec:
    """Test codec whose `encode` returns a fixed payload and whose `decode`
    records what it was given."""

    def __init__(self, payload):
        self.payload = payload
        self.decoded = []

    def encode(self, value):
        return self.payload

    def decode(self, data):
        self.decoded.append(data)
        return "decoded"


class RaisingCodec:
    def encode(self, value):
        raise ValueError("codec encode failed")

    def decode(self, data):
        raise ValueError("codec decode failed")


WHEN = datetime(2026, 12, 16, 19, 50, tzinfo=timezone.utc)


# --- Plain JSON values (T1-T3, encode side) ---


@pytest.mark.parametrize("value", [None, True, False, 0, -7, 1.5, "", "héllo"])
def test_scalars_encode_as_themselves(value):
    encoded = encode(value)
    assert encoded == value
    assert type(encoded) is type(value)


def test_true_stays_true_not_one():
    assert encode(True) is True
    assert encode({"flag": False}) == {"flag": False}
    assert type(encode({"flag": False})["flag"]) is bool


@pytest.mark.parametrize(
    "value", [[1, [2, {"a": None}]], {"x": {"y": [1, "z"]}}], ids=["list", "dict"]
)
def test_nested_containers_encode_to_equal_new_data(value):
    encoded = encode(value)
    assert encoded == value
    assert encoded is not value
    json.dumps(encoded, allow_nan=False)


def test_tuples_encode_as_lists():
    assert encode((1, (2, 3))) == [1, [2, 3]]
    assert type(encode((1, (2, 3)))[1]) is list


# --- Nodes and lambdas (T4-T8, encode side) ---


def test_node_encodes_as_reference():
    assert encode(make_node("n1")) == {"$node": "n1"}


def test_node_subclass_encodes_as_reference():
    class MyNode(Node):
        pass

    assert encode(MyNode(coroutine=noop_coroutine, uuid="sub")) == {"$node": "sub"}


def test_lambda_returning_node_becomes_reference():
    node = make_node("n1")
    assert encode(lambda: node) == {"$node": "n1"}


def test_lambda_returning_data_is_saved_as_is():
    assert encode(lambda: {"k": [1]}) == {"k": [1]}


def test_lambda_is_called_exactly_once():
    calls = []

    def make_value():
        calls.append(1)
        return 2

    assert encode({"a": lambda: make_value()}) == {"a": 2}
    assert len(calls) == 1


def test_event_callbacks_hook_kwargs_encode_to_node_references():
    success_node = make_node("success")
    failure_node = make_node("failure")
    router = make_node("router")
    hook_kwargs = {
        "router_node": lambda: router,
        "success_node": success_node,
        "failure_node": failure_node,
    }

    encoded = encode(hook_kwargs)

    assert encoded == {
        "router_node": {"$node": "router"},
        "success_node": {"$node": "success"},
        "failure_node": {"$node": "failure"},
    }
    json.dumps(encoded, allow_nan=False)


# --- Lambda errors (T9-T10) ---


@pytest.mark.parametrize("codec", [None, RecordingCodec()], ids=["no-codec", "codec"])
def test_lambda_returning_lambda_raises(codec):
    with pytest.raises(UnserializableValueError, match="function") as excinfo:
        encode(lambda: lambda: 1, codec=codec)
    assert_error_path(excinfo, "$")
    if codec is not None:
        assert codec.seen == []


def test_lambda_that_raises_is_wrapped_with_cause():
    def fail():
        raise RuntimeError("boom")

    with pytest.raises(UnserializableValueError, match=re.escape("$['k']")) as excinfo:
        encode({"k": lambda: fail()})
    assert_error_path(excinfo, "$['k']")
    assert "lambda raised" in str(excinfo.value)
    assert isinstance(excinfo.value.__cause__, RuntimeError)


def test_lambda_needing_an_argument_is_wrapped_with_type_error_cause():
    with pytest.raises(UnserializableValueError) as excinfo:
        encode({"k": lambda x: x})
    assert_error_path(excinfo, "$['k']")
    assert isinstance(excinfo.value.__cause__, TypeError)


# --- Unsupported values without a codec (T11-T13) ---


def named_function():
    return 1


async def async_function():
    return 1


@pytest.mark.parametrize(
    "value",
    [async_function, set(), b"x", object(), WHEN],
    ids=["async-def", "set", "bytes", "object", "datetime"],
)
def test_unsupported_value_without_codec_names_its_type(value):
    with pytest.raises(UnserializableValueError, match="codec") as excinfo:
        encode(value)
    assert_error_path(excinfo, "$")
    assert type(value).__qualname__ in str(excinfo.value)


def test_named_function_is_called_like_a_lambda():
    # Node calls any plain function in its kwargs at run time, so encoding
    # does too (it used to need a codec, like an unsupported value).
    assert encode({"k": named_function}) == {"k": 1}


class Colour(enum.IntEnum):
    RED = 1


class Name(str):
    pass


Point = namedtuple("Point", ["x", "y"])


@pytest.mark.parametrize(
    "value",
    [Colour.RED, Point(1, 2), OrderedDict(a=1), Name("x")],
    ids=["int-enum", "namedtuple", "ordered-dict", "str-subclass"],
)
def test_subclasses_of_json_types_need_a_codec(value):
    with pytest.raises(UnserializableValueError) as excinfo:
        encode(value)
    assert_error_path(excinfo, "$")
    assert type(value).__qualname__ in str(excinfo.value)


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
def test_non_finite_floats_need_a_codec(value):
    with pytest.raises(UnserializableValueError) as excinfo:
        encode({"x": value})
    assert_error_path(excinfo, "$['x']")


# --- Paths, keys and reserved markers (T14-T17, encode side) ---


def test_error_path_text_names_nested_position():
    with pytest.raises(
        UnserializableValueError, match=re.escape("$['kwargs']['router_node'][1]")
    ) as excinfo:
        encode({"kwargs": {"router_node": [1, object()]}})
    assert_error_path(excinfo, "$['kwargs']['router_node'][1]")


@pytest.mark.parametrize(
    ("value", "path", "key_repr"),
    [({1: "a"}, "$", "1"), ({"a": {None: 1}}, "$['a']", "None")],
    ids=["int-key", "nested-none-key"],
)
def test_non_string_dict_key_raises_at_dict_path(value, path, key_repr):
    with pytest.raises(
        UnserializableValueError, match="keys must be strings"
    ) as excinfo:
        encode(value)
    assert_error_path(excinfo, path)
    assert key_repr in str(excinfo.value)


@pytest.mark.parametrize(
    ("value", "path", "key"),
    [
        ({"$node": "x"}, "$", "$node"),
        ({"$codec": 1}, "$", "$codec"),
        ({"a": {"$node": "x"}}, "$['a']", "$node"),
    ],
    ids=["node", "codec", "nested-node"],
)
def test_single_reserved_key_dict_raises(value, path, key):
    with pytest.raises(UnserializableValueError, match=re.escape(repr(key))) as excinfo:
        encode(value, codec=RecordingCodec())
    assert_error_path(excinfo, path)


def test_reserved_key_with_other_keys_is_ordinary_data():
    value = {"$node": "x", "other": 1}
    assert encode(value) == value


# --- Codec (T18-T21, encode side) ---


def test_codec_encodes_unsupported_values_as_codec_markers():
    encoded = encode({"when": WHEN, "tags": {"b", "a"}}, codec=DatetimeSetCodec())
    assert encoded == {
        "when": {"$codec": {"kind": "datetime", "iso": WHEN.isoformat()}},
        "tags": {"$codec": {"kind": "set", "items": ["a", "b"]}},
    }
    json.dumps(encoded, allow_nan=False)


def test_codec_is_consulted_only_for_unsupported_values():
    codec = RecordingCodec()
    encode([1, "s", None, make_node("n1"), lambda: 2, WHEN], codec=codec)
    assert codec.seen == [WHEN]


def test_codec_encode_failure_is_wrapped_with_cause():
    with pytest.raises(UnserializableValueError) as excinfo:
        encode({"when": WHEN}, codec=RaisingCodec())
    assert_error_path(excinfo, "$['when']")
    assert isinstance(excinfo.value.__cause__, ValueError)


@pytest.mark.parametrize(
    "payload",
    [object(), make_node("n1"), {"deep": [object()]}],
    ids=["object", "node", "nested-object"],
)
def test_codec_returning_non_json_raises_at_original_path(payload):
    with pytest.raises(UnserializableValueError, match="not JSON") as excinfo:
        encode({"a": [WHEN]}, codec=ReturningCodec(payload))
    assert_error_path(excinfo, "$['a'][0]")


def test_codec_payload_may_be_a_single_node_key_dict():
    codec = ReturningCodec({"$node": "x"})
    assert encode(WHEN, codec=codec) == {"$codec": {"$node": "x"}}


# --- Cycles and mutation (T22-T23) ---


def test_self_containing_list_raises_cycle_error():
    a = []
    a.append(a)
    with pytest.raises(UnserializableValueError, match="cycle") as excinfo:
        encode(a)
    assert_error_path(excinfo, "$[0]")


def test_self_containing_dict_raises_cycle_error():
    d = {}
    d["inner"] = {"back": d}
    with pytest.raises(UnserializableValueError, match="cycle") as excinfo:
        encode(d)
    assert_error_path(excinfo, "$['inner']['back']")


def test_shared_non_cyclic_container_is_encoded_twice():
    shared = [1]
    assert encode({"a": shared, "b": shared}) == {"a": [1], "b": [1]}


def test_encode_does_not_mutate_its_input():
    value = {"a": (1, [2, (3,)]), "b": {"c": [None]}, "f": lambda: 5}
    before = copy.deepcopy(value)

    encode(value)

    assert value == before
    assert type(value["a"]) is tuple
    assert type(value["a"][1][1]) is tuple


# --- Exports (T27) ---


def test_new_names_are_exported():
    assert "Codec" in grafo.__all__
    assert "UnserializableValueError" in grafo.__all__
    assert "encode" not in grafo.__all__
    assert "decode" not in grafo.__all__
    assert grafo.Codec is Codec
    assert issubclass(UnserializableValueError, Exception)
    assert UnserializableValueError.__mro__[1] is Exception
    err = UnserializableValueError("bad at $['x']", path="$['x']")
    assert err.path == "$['x']"
    assert str(err) == "bad at $['x']"


# --- Review Focus (encode side) ---


@pytest.mark.parametrize(
    "value",
    [print, len, make_node("n1").run, Node, str],
    ids=["builtin-print", "builtin-len", "bound-method", "class", "builtin-type"],
)
def test_callables_that_are_not_lambdas_are_never_called(value):
    with pytest.raises(UnserializableValueError, match="codec") as excinfo:
        encode({"hook": value})
    assert_error_path(excinfo, "$['hook']")


def test_lambda_inside_a_lambda_result_container_is_called():
    router = make_node("router")
    assert encode(lambda: [lambda: router, 1]) == [{"$node": "router"}, 1]


def test_lambda_returning_its_own_container_raises_cycle_error():
    kwargs = {}
    kwargs["self_ref"] = lambda: kwargs
    with pytest.raises(UnserializableValueError, match="cycle") as excinfo:
        encode(kwargs)
    assert_error_path(excinfo, "$['self_ref']")


def test_bad_value_inside_a_lambda_result_reports_its_nested_path():
    with pytest.raises(UnserializableValueError) as excinfo:
        encode({"k": lambda: [1, object()]})
    assert_error_path(excinfo, "$['k'][1]")


def test_lambda_returning_a_codec_value_uses_the_codec():
    encoded = encode({"when": lambda: WHEN}, codec=DatetimeSetCodec())
    assert encoded == {
        "when": {"$codec": {"kind": "datetime", "iso": WHEN.isoformat()}}
    }


def test_codec_payload_tuple_becomes_list():
    assert encode(WHEN, codec=ReturningCodec((1, (2,)))) == {"$codec": [1, [2]]}


@pytest.mark.parametrize(
    "payload",
    [float("nan"), {1: "a"}, Name("x")],
    ids=["nan", "int-key", "str-subclass"],
)
def test_codec_payload_must_be_strict_json(payload):
    with pytest.raises(UnserializableValueError, match="not JSON") as excinfo:
        encode({"when": WHEN}, codec=ReturningCodec(payload))
    assert_error_path(excinfo, "$['when']")


# --- decode: round trips (T1-T8, T17-T18, decode side) ---


def round_trip(value, *, nodes=None, codec=None):
    text = json.dumps(encode(value, codec=codec), allow_nan=False)
    return decode(json.loads(text), nodes=nodes or {}, codec=codec)


@pytest.mark.parametrize("value", [None, True, False, 0, -7, 1.5, "", "héllo"])
def test_scalars_round_trip(value):
    result = round_trip(value)
    assert result == value
    assert type(result) is type(value)


@pytest.mark.parametrize(
    "value", [[1, [2, {"a": None}]], {"x": {"y": [1, "z"]}}], ids=["list", "dict"]
)
def test_nested_containers_round_trip(value):
    assert round_trip(value) == value


def test_tuples_round_trip_as_lists():
    assert round_trip((1, (2, 3))) == [1, [2, 3]]


def test_node_reference_round_trips_to_identical_node():
    node = make_node("n1")
    assert round_trip(node, nodes={"n1": node}) is node


def test_lambda_round_trips_as_its_result():
    node = make_node("n1")
    assert round_trip(
        {"n": lambda: node, "d": lambda: {"k": [1]}}, nodes={"n1": node}
    ) == {
        "n": node,
        "d": {"k": [1]},
    }


def test_event_callbacks_hook_kwargs_round_trip_to_identical_nodes():
    success_node = make_node("success")
    failure_node = make_node("failure")
    router = make_node("router")
    hook_kwargs = {
        "router_node": lambda: router,
        "success_node": success_node,
        "failure_node": failure_node,
    }
    nodes = {n.uuid: n for n in (router, success_node, failure_node)}

    result = round_trip(hook_kwargs, nodes=nodes)

    assert list(result) == ["router_node", "success_node", "failure_node"]
    assert result["router_node"] is router
    assert result["success_node"] is success_node
    assert result["failure_node"] is failure_node


def test_reserved_key_with_other_keys_round_trips_as_data():
    value = {"$node": "x", "other": 1}
    assert round_trip(value) == value


def test_codec_values_round_trip():
    value = {"when": WHEN, "tags": {"b", "a"}}
    assert round_trip(value, codec=DatetimeSetCodec()) == value


def test_codec_payload_with_node_key_is_passed_to_codec_decode_unchanged():
    codec = ReturningCodec({"$node": "x"})
    assert round_trip(WHEN, codec=codec) == "decoded"
    assert codec.decoded == [{"$node": "x"}]


def test_decode_does_not_mutate_its_input():
    data = {"a": [1, {"b": None}], "n": {"$node": "n1"}}
    before = copy.deepcopy(data)
    decode(data, nodes={"n1": make_node("n1")})
    assert data == before


def test_decode_returns_new_containers():
    data = {"a": [1, {"b": None}]}
    result = decode(data, nodes={})
    assert result == data
    assert result is not data
    assert result["a"] is not data["a"]


# --- decode: errors (T24-T26) ---


def test_decode_unknown_node_uuid_raises_with_uuid():
    with pytest.raises(
        UnserializableValueError, match=re.escape("'missing'")
    ) as excinfo:
        decode({"$node": "missing"}, nodes={})
    assert_error_path(excinfo, "$")


def test_decode_non_string_node_uuid_raises():
    with pytest.raises(UnserializableValueError) as excinfo:
        decode({"a": [{"$node": 5}]}, nodes={})
    assert_error_path(excinfo, "$['a'][0]")


def test_decode_codec_marker_without_codec_raises():
    with pytest.raises(UnserializableValueError, match="codec is needed") as excinfo:
        decode({"$codec": 1}, nodes={})
    assert_error_path(excinfo, "$")


def test_decode_codec_failure_is_wrapped_with_cause():
    with pytest.raises(UnserializableValueError) as excinfo:
        decode({"w": {"$codec": 1}}, nodes={}, codec=RaisingCodec())
    assert_error_path(excinfo, "$['w']")
    assert isinstance(excinfo.value.__cause__, ValueError)


@pytest.mark.parametrize(
    ("data", "path"),
    [
        ((1, 2), "$"),
        ({1: "a"}, "$"),
        ({"a": object()}, "$['a']"),
        ({"s": {1}}, "$['s']"),
    ],
    ids=["tuple", "int-key", "object", "set"],
)
def test_decode_non_json_data_raises_at_its_position(data, path):
    with pytest.raises(UnserializableValueError, match="not JSON") as excinfo:
        decode(data, nodes={})
    assert_error_path(excinfo, path)


def test_codec_payload_cycle_raises_instead_of_recursing():
    payload = []
    payload.append(payload)
    with pytest.raises(UnserializableValueError, match="cycle") as excinfo:
        encode({"when": WHEN}, codec=ReturningCodec(payload))
    assert_error_path(excinfo, "$['when']")
