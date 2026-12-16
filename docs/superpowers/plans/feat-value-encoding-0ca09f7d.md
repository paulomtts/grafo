# Value Encoding with Node References and Codec Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add `grafo/_internal/encoding.py` with `encode`/`decode` (Python value ⇄ JSON-safe data, Nodes as `{"$node": uuid}`, lambdas called once at save time, other values through an optional `Codec` as `{"$codec": payload}`), plus `UnserializableValueError`, exporting `Codec` and `UnserializableValueError` from `grafo`.

**Architecture:** One new internal module holds a `typing.Protocol` `Codec` and two pure recursive functions. `encode` walks the value with a path string (`$`, `$['key']`, `$[0]`), checks rules in a fixed order (exact-type JSON scalars → `Node` → lambda → exact `list`/`tuple`/`dict` → codec → error) and tracks containers on the current recursion stack by `id()` to detect cycles. `decode` reverses the two single-key markers and rejects anything that is not JSON. Nothing in `Node`, `TreeExecutor` or any run path calls the module yet.

**Tech Stack:** Python >= 3.10 (stdlib only: `json`, `math`, `types`, `typing`), pytest, ruff, uv.

**Spec:** `docs/superpowers/specs/feat-value-encoding-0ca09f7d.md` (copied in full below, before the tasks).

## Global Constraints

- No new runtime dependency: `pyproject.toml` keeps `dependencies = []`.
- The API only grows; code that uses none of the new features behaves exactly as on 0.3.7.
- Python >= 3.10 (`requires-python = ">=3.10"`).
- Export every new public name from `grafo/__init__.py`; `grafo.__all__` stays alphabetical: `Chunk`, `Codec`, `HookRegistry`, `Node`, `TaskRegistry`, `TreeExecutor`, `UnregisteredTaskError`, `UnserializableValueError`, `hook`, `task`.
- `encode` and `decode` are **not** exported from `grafo`.
- `UnserializableValueError` lives in `grafo/errors.py`, subclasses `Exception` directly, is constructed as `UnserializableValueError(message: str, *, path: str)`, has `err.path`, and its message always contains the path.
- `Codec` is defined only in `grafo/_internal/encoding.py` (a later `state.py` card may re-export it, never redefine it).
- Do **not** modify `grafo/_internal/__init__.py` (importing `encoding` there would be an import cycle), `grafo/components.py`, `grafo/executor.py` or `grafo/registry.py`.
- Gates: `uv run pytest -q tests/`, `uv run ruff check .`, `uv run ruff format --check .`. No type checker.
- Ruff here is 0.17: `ruff format --check .` also checks ```` ```python ```` blocks inside Markdown files, and `ruff check` enables `C408` (write `{...}` dict literals, not `dict(...)` calls).

## Review Focus

1. **A non-lambda callable in hook kwargs** — a builtin such as `print`, a bound method such as `node.run`, or a class such as `Node`. Expected: `UnserializableValueError` naming the type and saying a codec is needed; the callable is **never called** (calling `print` or `node.run` at save time would be a side effect). Pinned by `test_callables_that_are_not_lambdas_are_never_called` (Task 1).
2. **A lambda whose result holds another lambda** — e.g. `lambda: [lambda: router, 1]`. Expected: the inner lambda is an ordinary item and is called (only a lambda that *directly* returns a lambda is rejected), giving `[{"$node": "router"}, 1]`. Pinned by `test_lambda_inside_a_lambda_result_container_is_called` (Task 1).
3. **A lambda that returns its own enclosing container** — `kwargs["self_ref"] = lambda: kwargs`. Expected: a "cycle" `UnserializableValueError` at `$['self_ref']`, never `RecursionError`. Pinned by `test_lambda_returning_its_own_container_raises_cycle_error` (Task 1).
4. **A bad value inside a lambda's result** — `{"k": lambda: [1, object()]}`. Expected: the path continues from the lambda's own path, `$['k'][1]`. Pinned by `test_bad_value_inside_a_lambda_result_reports_its_nested_path` (Task 1).
5. **A lambda or codec producing codec-only or not-quite-JSON data** — `lambda: datetime` goes through the codec; a codec payload that is a tuple becomes a list; a payload holding `nan`, a non-`str` key or a `str` subclass is rejected at the original value's path. Pinned by `test_lambda_returning_a_codec_value_uses_the_codec`, `test_codec_payload_tuple_becomes_list`, `test_codec_payload_must_be_strict_json` (Task 1).

---

## The spec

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

---

## File Structure

| File | Change | Responsibility |
|---|---|---|
| `grafo/errors.py` | Modify (append after `UnregisteredTaskError`, the last class, which ends at line 40) | `UnserializableValueError` |
| `grafo/_internal/encoding.py` | Create (Task 1: `Codec` + `encode`; Task 2: append `decode`) | Value ⇄ JSON-safe data |
| `grafo/__init__.py` | Modify (whole file, 15 lines today) | Export `Codec`, `UnserializableValueError` |
| `tests/test_encoding.py` | Create (Task 1), extend (Task 2) | Unit tests T1–T27 + Review Focus |

Two tasks: Task 1 delivers `encode` with its error class and exports (a reviewer can judge the encoding rules on their own); Task 2 adds `decode` and the round-trip tests. Each ends green on all gates.

**How the module avoids an import cycle:** `grafo/__init__.py` imports `._internal.encoding` → which imports `grafo.components` → which imports `grafo._internal` (the package `__init__`, which does **not** import `encoding`) and `grafo.errors`. No module in that chain imports `encoding` back, so the cycle never closes. Do not add `encoding` to `grafo/_internal/__init__.py`.

---

### Task 1: `UnserializableValueError`, `Codec`, `encode` and exports

**Files:**
- Create: `tests/test_encoding.py`
- Modify: `grafo/errors.py` (append after line 40)
- Create: `grafo/_internal/encoding.py`
- Modify: `grafo/__init__.py:1-15`

**Interfaces:**
- Consumes: `grafo.components.Node(coroutine=..., uuid=...)` (existing; `node.uuid: str` attribute, set in `Node.__init__`); constructing a Node needs no event loop.
- Produces (Task 2 and later cards rely on these exact names):
  - `grafo.errors.UnserializableValueError(Exception)`, `__init__(self, message: str, *, path: str) -> None`, attribute `path: str`.
  - `grafo._internal.encoding.Codec` — `typing.Protocol` with `encode(self, value: Any) -> Any` and `decode(self, data: Any) -> Any`.
  - `grafo._internal.encoding.encode(value: Any, *, codec: Codec | None = None) -> Any`.
  - Module constants `NODE_KEY = "$node"`, `CODEC_KEY = "$codec"`, `_ROOT = "$"`; helper `_is_plain_scalar(value: Any) -> bool`.
  - `grafo.Codec`, `grafo.UnserializableValueError` exported and in `grafo.__all__`.
  - Test helpers in `tests/test_encoding.py` that Task 2 reuses: `make_node(uuid: str) -> Node`, `assert_error_path(excinfo, path: str) -> None`, codecs `DatetimeSetCodec`, `RecordingCodec`, `ReturningCodec(payload)` (records `decode` input in `.decoded`), `RaisingCodec`, constant `WHEN` (a UTC `datetime`), class `Name(str)`.

- [ ] **Step 1: Write the failing test file**

Create `tests/test_encoding.py` with exactly this content:

```python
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
from grafo._internal.encoding import encode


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
    [named_function, async_function, set(), b"x", object(), WHEN],
    ids=["def", "async-def", "set", "bytes", "object", "datetime"],
)
def test_unsupported_value_without_codec_names_its_type(value):
    with pytest.raises(UnserializableValueError, match="codec") as excinfo:
        encode(value)
    assert_error_path(excinfo, "$")
    assert type(value).__qualname__ in str(excinfo.value)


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
```

Notes for the engineer on this test file:
- `assert_error_path` checks both `err.path` and that the path text appears in `str(err)` (the spec requires the message to always contain the path).
- `pytest.raises(..., match=...)` uses `re.search`, so a path like `$['k']` must go through `re.escape` when used as `match`.
- `Node(...)` objects are created at import time in parametrize lists (`make_node("n1")`); this is fine — constructing a Node needs no event loop.
- `test_lambda_returning_lambda_raises[codec]` also checks the codec was never consulted for the inner lambda.

- [ ] **Step 2: Run the tests to verify they fail**

Run: `timeout 300 uv run pytest -q tests/test_encoding.py`
Expected: collection error — `ImportError: cannot import name 'Codec' from 'grafo'`.

- [ ] **Step 3: Add the error class**

Append to the end of `grafo/errors.py` (after `class UnregisteredTaskError`, keeping two blank lines between classes):

```python
class UnserializableValueError(Exception):
    """
    Exception raised when a value cannot be encoded to JSON-safe data, or data cannot be decoded back.

    `path` names where the value sits inside the top-level value, for example `$['kwargs']['router_node'][1]`.
    """

    def __init__(self, message: str, *, path: str) -> None:
        super().__init__(message)
        self.path = path
```

- [ ] **Step 4: Create the encoding module (encode side)**

Create `grafo/_internal/encoding.py` with exactly this content:

```python
"""
Encoding of Python values into JSON-safe data and back.

`encode` turns node kwargs, hook kwargs and outputs into data that
`json.dumps(..., allow_nan=False)` accepts: a `Node` becomes `{"$node": uuid}`,
a lambda is called once and its result is encoded, and any other value goes to
an optional `Codec` as `{"$codec": payload}`. `decode` reverses it.

This module is not imported by `grafo._internal` (it imports `grafo.components`,
which imports `grafo._internal`); import it by its full path.
"""

import math
import types
from typing import Any, Protocol

from grafo.components import Node
from grafo.errors import UnserializableValueError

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
    return isinstance(value, types.FunctionType) and value.__name__ == "<lambda>"


def _is_plain_scalar(value: Any) -> bool:
    if value is None or type(value) in (bool, int, str):
        return True
    return type(value) is float and math.isfinite(value)


def _is_reserved_marker(value: dict[Any, Any]) -> bool:
    return len(value) == 1 and next(iter(value)) in _RESERVED_KEYS


def encode(value: Any, *, codec: Codec | None = None) -> Any:
    """
    Return a JSON-safe copy of `value`.

    :raises UnserializableValueError: if a value cannot be encoded; `err.path`
        names its position, starting at `$`.
    """
    return _encode(value, _ROOT, codec, set())


def _encode(value: Any, path: str, codec: Codec | None, stack: set[int]) -> Any:
    if _is_plain_scalar(value):
        return value
    if isinstance(value, Node):
        return {NODE_KEY: value.uuid}
    if _is_lambda(value):
        try:
            result = value()
        except Exception as exc:
            raise UnserializableValueError(
                f"Cannot encode value at {path}: the lambda raised "
                f"{type(exc).__qualname__}: {exc}",
                path=path,
            ) from exc
        if _is_lambda(result):
            raise UnserializableValueError(
                f"Cannot encode value at {path}: the lambda returned a value of "
                f"type 'function' (another lambda), which is not called again.",
                path=path,
            )
        return _encode(result, path, codec, stack)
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
                return _encode_dict(value, path, codec, stack)
            return [
                _encode(item, f"{path}[{index}]", codec, stack)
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
    value: dict[Any, Any], path: str, codec: Codec | None, stack: set[int]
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
        key: _encode(item, f"{path}[{key!r}]", codec, stack)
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
```

Why each piece is shaped this way (do not "simplify" these away):
- `_is_plain_scalar` uses **exact** types (`type(value) in (bool, int, str)`, `type(value) is float`), so `True` stays `True` and subclasses (`IntEnum`, `str` subclasses) fall through to the codec. `math.isfinite` sends `nan`/`inf` to the codec too.
- `isinstance(value, Node)` comes before the lambda check and before the container check (rule order E3 → E4 → E5/E6).
- `_is_lambda` needs the `__name__ == "<lambda>"` check: `types.LambdaType is types.FunctionType`, so without it every `def` function would be called.
- The cycle `stack` holds `id()`s of containers on the **current recursion path only** (added on entry, discarded in `finally`), so a shared, non-cyclic sublist is encoded twice with no error. A lambda's result is encoded with the **same** stack, so a lambda that returns its enclosing container is a cycle.
- `_encode_dict` checks keys before the reserved-marker rule, and both before encoding any value, so the error path is the dict's own path.
- The codec payload goes through `_copy_plain_json`, not `_encode`: no Node/lambda/codec rules, every error uses the **original value's** path, and a single-key `{"$node": ...}` dict is allowed inside a payload.
- Every wrapped exception uses `raise ... from exc` so `__cause__` is set.

- [ ] **Step 5: Export the new public names**

Replace the whole of `grafo/__init__.py` with exactly this content (ruff's import sorting puts `._internal.encoding` first; `__all__` stays alphabetical):

```python
from ._internal.encoding import Codec
from .components import Chunk, Node
from .errors import UnregisteredTaskError, UnserializableValueError
from .executor import TreeExecutor
from .registry import HookRegistry, TaskRegistry, hook, task

__all__ = [
    "Chunk",
    "Codec",
    "HookRegistry",
    "Node",
    "TaskRegistry",
    "TreeExecutor",
    "UnregisteredTaskError",
    "UnserializableValueError",
    "hook",
    "task",
]
```

- [ ] **Step 6: Run the tests to verify they pass**

Run: `timeout 300 uv run pytest -q tests/test_encoding.py`
Expected: `67 passed`.

- [ ] **Step 7: Run all gates**

Run: `timeout 600 uv run pytest -q tests/`
Expected: all pass (the existing suite is unchanged; no failures).

Run: `uv run ruff check . && uv run ruff format --check .`
Expected: `All checks passed!` then `... files already formatted`. If `ruff format --check` fails, run `uv run ruff format grafo tests` and re-run.

Run: `git diff --stat -- grafo/_internal/__init__.py grafo/components.py grafo/executor.py grafo/registry.py pyproject.toml`
Expected: no output (those files are untouched).

- [ ] **Step 8: Commit**

```bash
git add grafo/errors.py grafo/_internal/encoding.py grafo/__init__.py tests/test_encoding.py
git commit -m "feat: add value encoding with node references, lambdas and codec"
```

---

### Task 2: `decode` and round trips

**Files:**
- Modify: `tests/test_encoding.py` (import line 17; append at end of file)
- Modify: `grafo/_internal/encoding.py` (import block lines 13-15; append at end of file)

**Interfaces:**
- Consumes (from Task 1): `encode(value, *, codec=None)`, `Codec`, `NODE_KEY`, `CODEC_KEY`, `_ROOT`, `UnserializableValueError(message, *, path=...)`; test helpers `make_node`, `assert_error_path`, `DatetimeSetCodec`, `ReturningCodec` (with `.decoded`), `RaisingCodec`, `WHEN`.
- Produces (later cards — `RunState.from_dict`, `restore()` — rely on this): `grafo._internal.encoding.decode(data: Any, *, nodes: Mapping[str, Node], codec: Codec | None = None) -> Any`.

- [ ] **Step 1: Write the failing tests**

In `tests/test_encoding.py`, change the import line

```python
from grafo._internal.encoding import encode
```

to

```python
from grafo._internal.encoding import decode, encode
```

Then append this to the end of the file (two blank lines before the first comment):

```python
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
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `timeout 300 uv run pytest -q tests/test_encoding.py`
Expected: collection error — `ImportError: cannot import name 'decode' from 'grafo._internal.encoding'`.

- [ ] **Step 3: Implement `decode`**

In `grafo/_internal/encoding.py`, change the import block

```python
import math
import types
from typing import Any, Protocol
```

to

```python
import math
import types
from collections.abc import Mapping
from typing import Any, Protocol
```

Then append this to the end of the file (two blank lines after `_copy_plain_json`):

```python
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
```

Why: `decode` checks exact types (`type(data) is list`), so a tuple, a set or any object is "not JSON" (D6). A dict is a marker only when its key list is exactly `["$node"]` or `["$codec"]`; a dict with a marker key plus other keys is ordinary data (D5). The `$codec` payload is handed to `codec.decode` exactly as found — it is **not** decoded further (D4), which is why a payload of `{"$node": "x"}` reaches the codec unchanged. `nodes[uuid]` returns the identical Node object (D3).

- [ ] **Step 4: Run the tests to verify they pass**

Run: `timeout 300 uv run pytest -q tests/test_encoding.py`
Expected: `94 passed`.

- [ ] **Step 5: Run all gates**

Run: `timeout 600 uv run pytest -q tests/`
Expected: all pass, no failures.

Run: `uv run ruff check . && uv run ruff format --check .`
Expected: `All checks passed!` then `... files already formatted`.

Run: `git diff --stat main -- grafo/_internal/__init__.py grafo/components.py grafo/executor.py grafo/registry.py pyproject.toml`
Expected: no output.

- [ ] **Step 6: Commit**

```bash
git add grafo/_internal/encoding.py tests/test_encoding.py
git commit -m "feat: add decode for encoded values with node and codec markers"
```

---

## Spec coverage check

| Spec item | Where |
|---|---|
| Public names, `__all__` order, `encode`/`decode` not exported (C9) | Task 1 Step 5; T27 `test_new_names_are_exported` |
| `grafo/_internal/__init__.py` does not import `encoding` | Task 1 Step 7 / Task 2 Step 5 `git diff --stat` check |
| `Codec` protocol, no `isinstance` check | Task 1 Step 4 (`Codec`); test codecs are plain classes not subclassing `Codec` |
| `UnserializableValueError(message, *, path)`, `err.path`, message has path (C3) | Task 1 Step 3; `assert_error_path` in every error test; T27 |
| Path format `$`, `[repr(key)]`, `[index]`, lambda keeps its path | T14 `test_error_path_text_names_nested_position`; T10; Review Focus 4 |
| E1/E2 exact scalars, bool stays bool | T1 `test_scalars_encode_as_themselves`, `test_true_stays_true_not_one`, `test_scalars_round_trip` |
| E3 Node + subclasses | T4 `test_node_encodes_as_reference`, T5 `test_node_subclass_encodes_as_reference` |
| E4 lambda called once; lambda→lambda error; lambda errors (C1, C5) | T6, T7 `test_lambda_is_called_exactly_once`, T9 `test_lambda_returning_lambda_raises`, T10 two tests |
| C4 event-callbacks pattern | T8 `test_event_callbacks_hook_kwargs_encode_to_node_references` + `..._round_trip_to_identical_nodes` |
| E5 list/tuple → list | T2, T3 |
| E6/E6a/E6b dicts, keys, reserved markers | T2, T15, T16, T17 |
| E7 codec / E8 no codec (C2) | T18, T19, T11, T12, T13 |
| Codec payload rules, codec raises | T20, T21, Review Focus 5 |
| Cycles vs shared references | T22 (three tests), Review Focus 3 |
| No mutation (encode and decode) | T23 `test_encode_does_not_mutate_its_input`, `test_decode_does_not_mutate_its_input`, `test_decode_returns_new_containers` |
| D1–D6 | round-trip tests; T24, T25, T26 |
| Round trip property | Task 2 `round_trip` helper uses real `json.dumps(..., allow_nan=False)` |
| No new dependency (C6), API only grows (C7), Python >= 3.10 (C8) | stdlib only; full suite in Step 7 / Step 5; no 3.11+ syntax or APIs |
<!-- task-pipeline: validated -->
