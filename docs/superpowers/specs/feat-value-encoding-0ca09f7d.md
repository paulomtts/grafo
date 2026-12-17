# Spec: value encoding with node references and codec

- **Card:** 0ca09f7d — "feat: value encoding with node references and codec"
- **Parent card:** ca607e86 — "Registry and value encoding"
- **Milestone:** e0ae835d — "Durable runs: pause, resume and serializable runs"
- **Blocked by (done on this branch):** a3d85321 — "feat: task and hook registries" (commit 866cf0b)
- **Date:** 2026-12-16

## Sources and inherited constraints

There is no parent spec file in the repository. The parent design lives in
the milestone and parent card descriptions and in the owner's design page
"Grafo durable runs" (Draft 12, 2026-12-16,
`https://claude.ai/artifact/JSsHDZZ8FP4Jr6CfanEY86`). Line numbers for the
design page refer to its saved HTML copy (545 lines), the same copy the
sibling spec `docs/superpowers/specs/feat-task-and-hook-a3d85321.md` cites.

| # | Constraint | Source |
|---|---|---|
| C1 | A Node in kwargs or hook kwargs is saved as `{"$node": "uuid"}`. A lambda is called once at save time: if it returns a Node, that becomes a reference; any other value is saved as it is. | Design page **D5** (line 211) |
| C2 | Values are JSON, plus an optional codec. A value that cannot be saved raises a clear error. | Design page **D8** (line 214) |
| C3 | `UnserializableValueError` is raised for a value that the codec cannot encode; it lives in `grafo/errors.py`. (Naming the *node* is the job of `snapshot()` in a later card; this card names the position inside the value.) | Design page Card A note 6 (line 373); Files table, Errors row (line 448) |
| C4 | The encoding must support the documented hook pattern: fixed kwargs such as `router_node=lambda: router, success_node=success_node`. | Parent card ca607e86; design page **F4** (lines 158-159); `docs/user-guide/event-callbacks.md:64-69` |
| C5 | Lambdas are evaluated at save time, as pygents does. | Parent card ca607e86, pointing to `pygents/turn.py:374-384`, `pygents/utils.py:54-61` |
| C6 | No new runtime dependency: `pyproject.toml` keeps `dependencies = []`. | Milestone and parent card "Rules for every card" |
| C7 | The API only grows; code that uses none of the new features behaves exactly as on 0.3.7. | Same |
| C8 | Python >= 3.10 (`requires-python = ">=3.10"`). | Same; `pyproject.toml` |
| C9 | Export every new public name from `grafo/__init__.py`. | Same |

**One conflict, resolved by the card.** The design page's Files table
(line 444) lists `Codec` in `grafo/state.py`. This card places it in
`grafo/_internal/encoding.py`. The card is the narrower and later
instruction, so `Codec` lives in `encoding.py` and is exported from the
package root; the later `state.py` card may re-export it but must not
define a second `Codec`.

## Goal

Add one module, `grafo/_internal/encoding.py`, that turns a Python value
into JSON-safe data and back. Later cards (`RunState.to_dict`/`from_dict`,
`snapshot()`, `restore()`, `validate()`) will call it for node kwargs, hook
kwargs and outputs. This card adds the module, its error class and its
protocol only: nothing in `Node`, `TreeExecutor` or any run path calls it
yet.

"JSON-safe" in this spec means: `json.dumps(result, allow_nan=False)`
succeeds with no `default=` hook, and `json.loads` of that text gives back
data equal to `result`.

## Behavior

### Public names

```python
from grafo import Codec, UnserializableValueError  # new, public
from grafo._internal.encoding import encode, decode, Codec  # internal module
```

- `grafo.__all__` gains `"Codec"` and `"UnserializableValueError"`, keeping
  the list alphabetical (`Chunk`, `Codec`, `HookRegistry`, `Node`,
  `TaskRegistry`, `TreeExecutor`, `UnregisteredTaskError`,
  `UnserializableValueError`, `hook`, `task`).
- `encode` and `decode` are **not** exported from `grafo`: they are internal
  helpers for later cards, which is why they live under `_internal`.
- `grafo/_internal/__init__.py` does **not** import `encoding` (that would be
  an import cycle: `encoding` imports `grafo.components.Node`, and
  `components` imports `grafo._internal`). Callers import it by its full path.

### `Codec`

A `typing.Protocol` with two methods:

```python
class Codec(Protocol):
    def encode(self, value: Any) -> Any: ...
    def decode(self, data: Any) -> Any: ...
```

Any object with these two methods works as a codec; `encode`/`decode` do not
check `isinstance(codec, Codec)`. The codec is consulted **only** for values
the built-in rules below do not handle; it never sees `None`, `bool`, `int`,
`float` (finite), `str`, `list`, `tuple`, `dict`, a `Node` or a lambda.

### `UnserializableValueError`

Appended to `grafo/errors.py`, subclassing `Exception` directly like the
other classes there, with a docstring:

- Constructed as `UnserializableValueError(message: str, *, path: str)`.
- `err.path` is the path string (format below).
- `str(err)` is the message, and the message always contains the path.

### Paths

A path names where a value sits inside the top-level value passed to
`encode`/`decode`:

- The top-level value is `$`.
- A dict entry appends `[<repr(key)>]`: `$['router_node']`.
- A list or tuple item appends `[<index>]`: `$['items'][2]`.
- A lambda's result has the lambda's own path (calling it adds nothing).

Example: in `encode({"a": [1, object()]})` the bad value's path is
`$['a'][1]`.

### `encode(value, *, codec=None) -> Any`

Returns new JSON-safe data. It never mutates `value` or anything inside it.
Rules, checked in this order for each value (recursively):

| # | Value | Result |
|---|---|---|
| E1 | `None`, or a value whose type is exactly `bool`, `int` or `str` | returned as is (`True` stays `True`, not `1`) |
| E2 | type exactly `float` and finite | returned as is |
| E3 | an instance of `grafo.Node` (subclasses included) | `{"$node": node.uuid}` |
| E4 | a lambda: `type(value) is types.FunctionType` and `value.__name__ == "<lambda>"` | called once with no arguments; its result is encoded by these same rules at the same path. If the result is itself a lambda, it is **not** called again: `UnserializableValueError` at that path, whether or not a codec is given (the codec never sees a lambda), the message naming the type `function`. |
| E5 | type exactly `list` or `tuple` | a new `list` of the encoded items (a tuple becomes a list) |
| E6 | type exactly `dict` | a new `dict` with the same keys and encoded values, subject to E6a and E6b |
| E6a | … a key whose type is not exactly `str` | `UnserializableValueError` at the dict's path; the message says keys must be strings and shows the key's `repr` |
| E6b | … the dict has exactly one key and that key is `"$node"` or `"$codec"` | `UnserializableValueError` at the dict's path; the message names the reserved key. (A dict with `"$node"` **and** other keys is ordinary data and is encoded as is.) |
| E7 | anything else, `codec` given | `{"$codec": payload}` where `payload = codec.encode(value)`; rules for `payload` below |
| E8 | anything else, no codec | `UnserializableValueError` at the value's path; the message names the type (`type(value).__qualname__`) and says a codec is needed |

"Anything else" includes, among others: `set`, `bytes`, `datetime`,
subclasses of `int`/`str`/`float`/`list`/`tuple`/`dict` (for example an
`enum.IntEnum`, a `namedtuple`, an `OrderedDict` — exact types only, so a
round trip never silently changes a type), a non-finite float (`nan`, `inf`,
`-inf`), a named function (`def`), an async function, a bound method, a
builtin, a class.

Why only lambdas are called (E4): a named function in kwargs is usually a
function value the user means to pass (and calling an `async def` would
produce an unawaited coroutine). The card and design (C1) say "a lambda";
pygents calls any `FunctionType`, and this spec is deliberately narrower.

**Lambda errors.** If calling the lambda raises (including `TypeError`
because it needs arguments), `encode` raises `UnserializableValueError` at
the lambda's path, whose message says the lambda raised, with the original
exception as `__cause__`.

**Codec payload.** `payload` must be plain JSON data: `None`, `bool`,
`int`, `str`, finite `float`, `list`/`tuple` (becomes `list`), and `dict`
with `str` keys, recursively. It is not run through E3/E4/E6b/E7: a Node,
lambda or other object in `payload` raises `UnserializableValueError` at the
**original value's** path, saying the codec returned a value that is not
JSON. A dict with the single key `"$node"` inside a payload is allowed
(it is never interpreted; see `decode`). If `codec.encode` raises, `encode`
raises `UnserializableValueError` at the value's path with the codec's
exception as `__cause__`.

**Cycles.** A list, tuple or dict that contains itself (directly or
through other containers) raises `UnserializableValueError` at the path where
the repeat is met, with a message that says "cycle" — never `RecursionError`.
The same object reached twice without a cycle (for example
`shared = [1]; {"a": shared, "b": shared}`) is encoded twice, no error.

### `decode(data, *, nodes, codec=None) -> Any`

`nodes` is a `Mapping[str, Node]` from uuid to Node. `data` is what
`json.loads` gives back for an `encode` result. Returns new data; never
mutates `data`.

| # | Data | Result |
|---|---|---|
| D1 | `None`, `bool`, `int`, `float`, `str` | returned as is |
| D2 | `list` | a new `list` of the decoded items |
| D3 | `dict` with exactly one key, `"$node"` | `nodes[uuid]` — the identical Node object (`is`) |
| D3a | … the value is not a `str` | `UnserializableValueError` at the dict's path |
| D3b | … the uuid is not in `nodes` | `UnserializableValueError` at the dict's path; the message contains the uuid's `repr` |
| D4 | `dict` with exactly one key, `"$codec"` | `codec.decode(payload)`, with `payload` passed exactly as found (not decoded further) |
| D4a | … `codec` is `None` | `UnserializableValueError` at the dict's path; the message says a codec is needed |
| D4b | … `codec.decode` raises | `UnserializableValueError` at the dict's path, the codec's exception as `__cause__` |
| D5 | any other `dict` with only `str` keys | a new `dict` with decoded values (a dict with `"$node"` plus other keys is ordinary data) |
| D6 | anything else (a tuple, a set, a non-`str` dict key, any object) | `UnserializableValueError` at that path; the message says the data is not JSON |

**Round trip.** For every value `v` that `encode` accepts:
`decode(json.loads(json.dumps(encode(v, codec=c))), nodes=m, codec=c)`
equals `v`, except that tuples come back as lists, each lambda comes back as
the (decoded) value it returned, and each Node comes back as `m[node.uuid]`
(the same object when `m` maps the uuid to the original Node).

## Error paths summary

| Situation | Where | Path in error |
|---|---|---|
| Unsupported type, no codec | `encode` | the value's path; message names the type |
| Non-`str` dict key | `encode` | the dict's path |
| User dict `{"$node": …}` or `{"$codec": …}` (only key) | `encode` | the dict's path |
| Lambda raises / needs arguments | `encode` | the lambda's path; `__cause__` set |
| Lambda returns a lambda | `encode` | the lambda's path; type `function` named |
| `codec.encode` raises | `encode` | the value's path; `__cause__` set |
| Codec returns non-JSON data | `encode` | the original value's path |
| Container cycle | `encode` | where the repeat is met; message says "cycle" |
| Non-finite float, no codec | `encode` | the value's path |
| `$node` uuid unknown / not a str | `decode` | the marker dict's path |
| `$codec` with no codec | `decode` | the marker dict's path |
| `codec.decode` raises | `decode` | the marker dict's path; `__cause__` set |
| Data that is not JSON | `decode` | that position |

## Tests

All tests go in a new flat file `tests/test_encoding.py` (pytest, module
docstring at top, matching `tests/test_registry.py`). Error text is checked
with `pytest.raises(UnserializableValueError, match=...)` using
`re.escape` on the expected path, plus an assertion on `err.value.path`.
Nodes are built with a trivial `async def` coroutine and an explicit `uuid`
(as in `docs/user-guide/event-callbacks.md:55-61`); no event loop is needed
to construct a Node.

**Tier: unit.** Every test below is a unit test: `encode`/`decode` are pure
functions over in-memory values with no I/O, no event loop and no executor.
"Round trip" means `decode(json.loads(json.dumps(encode(v, codec=c),
allow_nan=False)), nodes=..., codec=c)`, which proves the JSON-safe claim
through the real `json` module rather than a mock.

| # | Test | Proves |
|---|---|---|
| T1 | Round trip of `None`, `True`, `False`, `0`, `-7`, `1.5`, `""`, `"héllo"` (parametrized); `encode(True) is True` | E1, E2, D1; bool not turned into int |
| T2 | Round trip of nested `[1, [2, {"a": None}]]` and `{"x": {"y": [1, "z"]}}` | E5, E6, D2, D5 |
| T3 | `encode((1, (2, 3)))` → `[1, [2, 3]]`; round trip gives lists | tuple → list |
| T4 | `encode(node)` → `{"$node": "n1"}`; round trip with `nodes={"n1": node}` returns the identical object (`is`) | E3, D3 |
| T5 | A Node subclass instance encodes as a reference | E3 subclasses |
| T6 | Lambda returning a Node → `{"$node": uuid}`; lambda returning `{"k": [1]}` → `{"k": [1]}` | E4, C1 |
| T7 | Lambda is called exactly once per encode (counter in a closure) | "called once" |
| T8 | **Event-callbacks pattern:** `dict(router_node=lambda: router, success_node=success_node, failure_node=failure_node)` encodes to three `$node` refs with uuids `router`/`success`/`failure`; `json.dumps` succeeds; decode with `{n.uuid: n for n in (router, success_node, failure_node)}` gives a dict whose values are the identical Nodes | C4, the card's named test |
| T9 | Lambda returning a lambda → `UnserializableValueError`, path `$`, message names `function`; same with a codec given | E4 "not called again" |
| T10 | Lambda that raises `RuntimeError` → `UnserializableValueError` at `$['k']`, `__cause__` is the `RuntimeError`; lambda needing an argument → `UnserializableValueError` with `TypeError` cause | lambda errors |
| T11 | Named `def` function, async function, `set()`, `b"x"`, `object()`, `datetime` (parametrized) with no codec → `UnserializableValueError` at `$`, message contains the type's `__qualname__` | E8 |
| T12 | `IntEnum` member, `namedtuple`, `OrderedDict`, `str` subclass (parametrized) with no codec → `UnserializableValueError` | exact types only |
| T13 | `float("nan")`, `float("inf")`, `float("-inf")` with no codec → `UnserializableValueError` | non-finite floats are not JSON-safe |
| T14 | **Path text:** `encode({"kwargs": {"router_node": [1, object()]}})` → error with `err.path == "$['kwargs']['router_node'][1]"` and that path in `str(err)` | path format, the card's "error path text" test |
| T15 | `{1: "a"}` → error at `$`; `{"a": {None: 1}}` → error at `$['a']`; message mentions string keys | E6a |
| T16 | `{"$node": "x"}` and `{"$codec": 1}` → error naming the reserved key; nested `{"a": {"$node": "x"}}` → path `$['a']` | E6b, the card's reserved-key rule |
| T17 | `{"$node": "x", "other": 1}` round trips as ordinary data | E6b applies only to single-key dicts |
| T18 | A test codec handling `datetime` (ISO string) and `set` (sorted list): round trip of `{"when": dt, "tags": {"b", "a"}}` gives equal values; the encoded form is `{"$codec": ...}` | E7, D4, C2 |
| T19 | Recording codec: encode `[1, "s", None, node, lambda: 2, datetime]` → codec's `encode` saw only the `datetime` | codec consulted only as last resort |
| T20 | Codec whose `encode` raises `ValueError` → `UnserializableValueError` at the value's path, `__cause__` set | codec failure |
| T21 | Codec returning `object()`, or returning a Node → `UnserializableValueError` at the original value's path; codec returning `{"$node": "x"}` is accepted and `decode` passes it to `codec.decode` unchanged | payload rules |
| T22 | Self-containing list `a = []; a.append(a)` and self-containing dict → `UnserializableValueError` mentioning "cycle"; shared non-cyclic sublist encodes twice with no error | cycles |
| T23 | `encode` does not mutate its input (deep-copy before, compare after) for a nested dict with tuples and a lambda | no mutation |
| T24 | `decode({"$node": "missing"}, nodes={})` → error containing `'missing'`; `decode({"$node": 5}, nodes={})` → error | D3a, D3b |
| T25 | `decode({"$codec": 1}, nodes={})` with no codec → error saying a codec is needed; codec whose `decode` raises → error with `__cause__` | D4a, D4b |
| T26 | `decode((1, 2), nodes={})`, `decode({1: "a"}, nodes={})`, `decode({"a": object()}, nodes={})` → errors at `$`, `$`, `$['a']` | D6 |
| T27 | `from grafo import Codec, UnserializableValueError` works; both are in `grafo.__all__`; `encode`/`decode` are not in `grafo.__all__`; `UnserializableValueError` subclasses `Exception` and `err.path` is set | exports (C9) |

**Regression tier:** the whole existing suite (`uv run pytest -q tests/`)
passes unchanged, proving C7. No integration test with `TreeExecutor` is
needed: nothing in this card is called from a run path.

**Gates:** `uv run pytest -q tests/`, `uv run ruff check .`,
`uv run ruff format --check .`. There is no type checker configured.

## Files

- Create `grafo/_internal/encoding.py` — `Codec`, `encode`, `decode`.
- Modify `grafo/errors.py` — append `UnserializableValueError`.
- Modify `grafo/__init__.py` — import and export `Codec` and
  `UnserializableValueError`.
- Create `tests/test_encoding.py`.
- Do **not** modify `grafo/_internal/__init__.py`, `grafo/components.py`,
  `grafo/executor.py` or `grafo/registry.py`.

## Out of scope

- **Using the encoding** anywhere: `RunState`/`NodeState`, `to_dict`/
  `from_dict`, the `grafo.run/1` schema, `snapshot()`, `restore()`,
  `validate()`, `TreeExecutor(codec=...)` — later milestone cards. Naming the
  *node* in an error (C3, design line 373) belongs to `snapshot()`, which can
  catch `UnserializableValueError` and prefix the node and key using
  `err.path`.
- **Saving functions by name** (registered tasks and hooks as values),
  `UnserializableNodeError` — later cards; registries are sibling card
  a3d85321 (done).
- Encoding outputs of type `Chunk`, `Node` objects in full (only references
  here), or Node identity across processes beyond the `nodes` mapping.
- Built-in support for `datetime`, `set`, `bytes`, enums, dataclasses or
  Pydantic models — that is what the user's codec is for.
- A `path`/root-name argument on `encode`/`decode`, `default=`-style hooks,
  multiple codecs, codec registries.
- Documentation pages in `docs/` (the design page says user-guide pages come
  later, line 451).
- Milestone-wide exclusions: waiting nodes, a storage backend or RunStore,
  branch skipping or decision nodes, a `fail_fast` flag, a dry-run mode.

## Notes for the planner

- Use exact-type tests (`type(v) in (bool, int, str)`, `type(v) is float`)
  rather than `isinstance`, so `True` stays `True` and subclasses fall
  through to the codec. Check `isinstance(value, Node)` before the lambda
  check and before the generic fallback.
- Detect lambdas with `isinstance(v, types.FunctionType) and
  v.__name__ == "<lambda>"` (`types.LambdaType` is the same type as
  `FunctionType`, so the name check is what excludes `def` functions).
- Track cycles with a set of `id()`s of the containers on the current
  recursion stack (add on entry, remove on exit), so shared non-cyclic
  references are allowed.
- Build paths with `f"{path}[{key!r}]"` and `f"{path}[{index}]"`.
- `encoding.py` imports `from grafo.components import Node` at module level;
  this is safe because `grafo/_internal/__init__.py` does not import
  `encoding`.
- Use `math.isfinite` for E2; `json.dumps(..., allow_nan=False)` in tests
  proves the result is strict JSON.
- Suggested single task: error class + module + exports + tests form one
  small reviewable unit. Splitting into "encode" and "decode" tasks is
  optional.
