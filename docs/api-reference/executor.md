# TreeExecutor API Reference

Complete API documentation for the `TreeExecutor` class.

## Class Definition

```python
class TreeExecutor(Generic[N]):
    """
    Orchestrates execution of async node trees.

    Manages worker pool, dependency resolution, and result streaming.

    Type Parameters:
        N: The type of nodes in the tree
    """
```

## Constructor

```python
TreeExecutor(
    *,
    uuid: str,
    description: Optional[str] = None,
    roots: Optional[list[Node]] = None,
    clock: Optional[Callable[[], datetime]] = None,
    on_checkpoint: Optional[Callable[[RunState], Awaitable[Any]]] = None,
    *,
    codec: Optional[Codec] = None,
    auto_register: bool = False,
)
```

### Parameters

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `uuid` | `str` | Required | Unique identifier for the executor |
| `description` | `Optional[str]` | `None` | Optional description of the tree |
| `roots` | `Optional[list[Node]]` | `None` | List of root nodes to start execution from |
| `clock` | `Optional[Callable[[], datetime]]` | `None` | Source of wall-clock time, called with no arguments. `None` uses `datetime.now(timezone.utc)`. It must return a timezone-aware `datetime`, which the executor converts to UTC; a naive one raises `ValueError` and a non-`datetime` raises `TypeError` when time is read. The event log (`events`) stamps each event with it: one call per event, and no other call. |
| `on_checkpoint` | `Optional[Callable[[RunState], Awaitable[Any]]]` | `None` | Awaited with a new `snapshot()` after every node and when the run ends. See [Save Automatically with `on_checkpoint`](../user-guide/pause-and-resume.md#save-automatically-with-on_checkpoint). |
| `codec` | `Optional[Codec]` | `None` | Keyword-only. Encodes values that are not JSON data in saves. See [The codec](../user-guide/pause-and-resume.md#the-codec). |
| `auto_register` | `bool` | `False` | Keyword-only. When `True`, a save (`snapshot()`, `validate()`, a checkpoint) registers each unregistered task and hook under its automatic name `module.qualname`. A function already registered keeps its name. The function must be the object stored at that path in its imported module, so `functools.wraps` wrappers and functions made by a factory or in a loop are refused. Lambdas, nested functions, functions in `__main__`, bound methods (also classmethods), `functools.partial` and callable objects have no automatic name either; all of these raise `UnserializableNodeError`. Automatic entries live in the process-wide registries, so afterwards executors with `auto_register=False` can save those functions too. Renaming or moving a function changes its automatic name, so use explicit names for runs that must live across deployments. See [Automatic names with `auto_register`](../user-guide/pause-and-resume.md#automatic-names-with-auto_register). |

### Example

```python
from grafo import TreeExecutor, Node

root_a = Node(coroutine=task_a, uuid="root_a")
root_b = Node(coroutine=task_b, uuid="root_b")

executor = TreeExecutor(
    uuid="My Tree",
    description="Multi-root data processing tree",
    roots=[root_a, root_b],
)
```

## Properties

### name

```python
@property
def name(self) -> str:
    """The UUID of the executor."""
```

**Example:**
```python
print(f"Executing tree: {executor.name}")
```

### description

```python
@property
def description(self) -> Optional[str]:
    """Optional description of the executor."""
```

### roots

```python
@property
def roots(self) -> list[Node]:
    """List of root nodes."""
```

**Example:**
```python
print(f"Tree has {len(executor.roots)} root nodes")
for root in executor.roots:
    print(f"  - {root.uuid}")
```

### errors

```python
@property
def errors(self) -> list[Exception]:
    """List of errors encountered during execution."""
```

**Example:**
```python
await executor.run()

if executor.errors:
    print("Errors occurred:")
    for error in executor.errors:
        print(f"  - {error}")
```

### status

```python
@property
def status(self) -> RunStatus:
    """Where the run is. Read-only; reading it never changes state."""
```

`RunStatus` is a `str` enum, importable as `from grafo import RunStatus`:

| Member | Value | Meaning |
|---|---|---|
| `CREATED` | `"created"` | The executor exists and no run has started. |
| `RUNNING` | `"running"` | `run()` or `yielding()` is running nodes. |
| `PAUSING` | `"pausing"` | `pause()` was called; running nodes finish, no new node starts. |
| `PAUSED` | `"paused"` | A pausing run stopped with no error; `resume()` continues it. |
| `COMPLETED` | `"completed"` | The run ended with no node error and no user `stop_tree()` call. |
| `FAILED` | `"failed"` | The run ended and at least one node raised (`executor.errors` is not empty). |
| `CANCELLED` | `"cancelled"` | The user called `stop_tree()` before the run ended, and no node raised. |

Rules:

- `status` is `RUNNING` from before the first node starts until the run ends. A node coroutine that reads it sees `RUNNING`. For `yielding()`, this starts on the first iteration, not when `yielding()` is called.
- The terminal status is set before `run()` returns, and before `yielding()` stops after its last item.
- A node that is never reached (for example, a hook disconnected one of its parents) does not change the outcome: the run still ends `COMPLETED`.
- A user `stop_tree()` call sets `CANCELLED` at once. If a node that was still running then raises, the run ends `FAILED`: an error always wins over a cancel.
- A terminal status (`COMPLETED`, `FAILED`, `CANCELLED`) never changes again.
- `RunStatus.COMPLETED == "completed"`, and `json.dumps(executor.status)` gives `'"completed"'`. Use `executor.status.value` for the plain string. Do not use `f"{executor.status}"`: its output differs between Python versions.

**Example:**
```python
from grafo import RunStatus

await executor.run()

if executor.status is RunStatus.FAILED:
    print(f"{len(executor.errors)} node(s) failed")
```

### events

```python
@property
def events(self) -> list[Event]:
    """The run's event log, oldest first. Read-only."""
```

`Event` is a frozen dataclass, importable as `from grafo import Event`:

| Field | Type | Meaning |
|---|---|---|
| `seq` | `int` | Position in the log: 1 for the first event, then 2, 3, ... with no gap. |
| `at` | `datetime` | Aware UTC time from the executor's `clock` when the event was appended. |
| `type` | `str` | The event type (below). |
| `node` | `str \| None` | The node's `uuid` for node events; `None` for run events. |
| `data` | `dict \| None` | Extra fields for the type; `None` when the type has none. |

Event types:

| `type` | `node` | `data` | Appended when |
|---|---|---|---|
| `"run_started"` | `None` | `None` | The run starts (`CREATED` -> `RUNNING`). For `yielding()`, on the first iteration. |
| `"node_started"` | uuid | `None` | A worker starts a node. Once per run of the node, so a node re-run in a cycle gets one per run. |
| `"node_finished"` | uuid | `{"runtime": float}` | The node's run, including its `on_after_run` hook, returned. `runtime` is this run's seconds (`node.metadata.runtime`). |
| `"node_failed"` | uuid | `{"type": str, "message": str}` | The node's run raised: `type` is the exception class name, `message` is `str(exception)`. |
| `"checkpoint_failed"` | `None` | `{"type": str, "message": str}` | An `on_checkpoint` save could not be taken (`snapshot()` raised) or the hook raised. The error is also in `errors`, and the run ends `failed`. |
| `"completed"` / `"failed"` / `"cancelled"` | `None` | `None` | The run ended; the type is `executor.status.value`. |

Rules:

- The log is append-only. Each read returns a new list (and new `data` dicts), so changing it does not change the log. Reading it never calls the clock.
- `run_started` is first and the terminal event is last. There is at most one terminal event per executor, and nothing is appended after it: `stop_tree()` after the end, or a second `run()`, appends nothing.
- `stop_tree()` appends nothing by itself; `cancelled` is appended when the run ends. If a running node then raises, the log ends `node_failed`, `failed`, with no `cancelled`.
- `stop_tree()` before `run()`: no `run_started` and no node runs, so the log is exactly `[cancelled]`.
- For each node run, `node_started` comes before its `node_finished` or `node_failed`. A child's `node_started` comes after its parent's `node_finished`. Nodes that run at the same time can interleave in any order.
- A `yielding()` consumer that stops iterating early gets no terminal event, as for `status`.
- `at` is never sorted or adjusted: a clock that goes backwards gives decreasing `at` values, and `seq` still increases.
- A clock that raises (or returns a naive or non-`datetime` value) when the run starts: the error propagates out of `run()` (or the first iteration of `yielding()`) and nothing changes: `status` stays `CREATED`, `events` stays empty, no node runs. Later in the run: the error is added to `executor.errors`, the tree stops as for a node failure, the event is still appended with the previous event's `at`, and the run ends `failed`.

**Example:**
```python
await executor.run()

for event in executor.events:
    print(event.seq, event.at.isoformat(), event.type, event.node or "")
```

### results

```python
@property
def results(self) -> list[Node | Chunk]:
    """Every result of the whole run, oldest first. Read-only."""
```

The executor keeps one list of results for the whole run and never empties it:

- A normal node adds its `Node` each time it finishes. A node that fails or raises `Pause` adds nothing.
- A yielding node adds one `Chunk` per item it yields, also when it later fails or raises `Pause`.
- `run()`, `resume()` and `yielding()` add to the same list. `run()` and `resume()` return a copy of all of it, so `resume()` also returns the results from before the pause or failure.
- The list is never emptied, so a long cycle or many resumes make it grow without limit. Each read, and each `run()` or `resume()` call, copies the whole list, so its cost grows with the list.
- Each read returns a new list, so changing it does not change the executor's list. The `Node` and `Chunk` objects in it are not copied.
- After `TreeExecutor.restore()`, the list is rebuilt from the saved event log. The saved state keeps only the last run of each node, so the chunks of a yielding node's earlier runs are lost, and a node that left the tree after it finished is not saved, so its results are lost. See [Results of the whole run](../user-guide/pause-and-resume.md#results-of-the-whole-run).

**Example:**
```python
await executor.run()

for item in executor.results:
    print(item.uuid)
```

## Methods

### run

```python
async def run(self) -> list[Node | Chunk]:
    """
    Execute the tree and return a copy of every result of the run.
    """
```

It waits for all nodes to complete. The list holds the `Node` of each normal node that finished and one `Chunk` per item a yielding node yielded, in the order they were made. It is a new list with the same items as `results`.

**Example:**
```python
executor = TreeExecutor(uuid="Tree", roots=[root])

results = await executor.run()

for item in results:
    if isinstance(item, Chunk):
        print(f"[{item.uuid}] chunk: {item.output}")
    else:
        print(f"{item.uuid}: {item.output}")
```

### yielding

```python
async def yielding(
    self, latency: float = 0.2
) -> AsyncGenerator[Union[Node, Chunk], None]:
    """
    Execute the tree and stream results as they complete.

    Args:
        latency: Check interval in seconds (default: 0.2)

    Yields:
        Node objects when nodes complete, or Chunk objects for intermediate results

    Raises:
        Exceptions from node execution propagate normally
    """
```

**Example:**
```python
executor = TreeExecutor(uuid="Streaming Tree", roots=[root])

async for item in executor.yielding(latency=0.1):
    if isinstance(item, Chunk):
        print(f"[{item.uuid}] Progress: {item.output}")
    elif isinstance(item, Node):
        print(f"Node {item.uuid} completed: {item.output}")
```

`yielding()` reads the run's results list from its start and does not take items out, so `results` still holds every item afterwards. A new `yielding()` call yields the whole list so far, then new items. It ends when the run stops, fails or pauses.

**Latency Parameter:**

- Lower latency = more responsive but higher CPU usage
- Higher latency = less CPU usage but slower response
- Default (0.2s) is a good balance for most use cases

### get_leaves

```python
def get_leaves(self) -> list[Node]:
    """
    Get all leaf nodes (nodes with no children).

    Returns:
        List of leaf nodes in the tree

    Raises:
        ValueError: If roots list is empty
    """
```

**Example:**
```python
executor = TreeExecutor(uuid="Tree", roots=[root])

# Get leaf nodes
leaves = executor.get_leaves()

print(f"Found {len(leaves)} leaf nodes:")
for leaf in leaves:
    print(f"  - {leaf.uuid}")
```

### pause

```python
def pause(self) -> None:
    """
    Pause a running tree between nodes. Synchronous and idempotent.
    """
```

`pause()` sets a flag and returns at once. It never waits and never raises, so a hook or a node coroutine that holds the executor can call it.

- It does nothing unless `executor.status` is `RunStatus.RUNNING`. A second call, a call before `run()`, and a call after the run has ended change nothing.
- While `RUNNING`, it sets `status` to `PAUSING` and appends one `pause_requested` event with `data == {"by": "host"}`.
- No new node starts and no child is queued. The nodes that are already running finish normally: their output is forwarded, their hooks run, and their results are returned. Queued nodes are dropped from the queue and stay `READY`.
- When the running nodes have finished, `run()`, `yielding()` or `resume()` returns with `status` `PAUSED` and one `paused` event. A pause is not an error: nothing is added to `executor.errors`.
- If a node raises before the run stops, the run ends `FAILED` instead. `stop_tree()` after `pause()` cancels the run.
- `await executor.resume()` on the same executor runs the rest of the tree. Each node runs once across the pause.

**Example:**
```python
async def pause_and_resume(executor: TreeExecutor) -> None:
    task = asyncio.create_task(executor.run())
    await asyncio.sleep(1)
    executor.pause()  # no await: returns at once
    await task  # returns when the running nodes have finished
    assert executor.status is RunStatus.PAUSED
    await executor.resume()
```

**Pausing from inside a node:** a node can also pause the run with `raise grafo.Pause()`, from its coroutine or from one of its hooks. `Pause` is control flow, not an error.

- The run pauses as with `pause()`, but the `pause_requested` event has `data == {"by": <node uuid>}`. Nothing is added to `executor.errors`.
- The node that raised `Pause` is not done: it goes back to `READY` with no result, and its children are not queued. `resume()` runs it again from its start.
- A yielding node keeps the chunks it yielded before the `Pause`; they stay in the results. Its stream ends there, and its output is not forwarded.
- If the run is already pausing, no second `pause_requested` is appended. After `stop_tree()`, the run still ends `CANCELLED`.

```python
from grafo import Node, Pause, RunStatus, TreeExecutor

approved = {"value": False}


async def wait_for_approval() -> str:
    if not approved["value"]:
        raise Pause()  # this node runs again on resume()
    return "approved"


async def pause_from_a_node() -> None:
    executor = TreeExecutor(roots=[Node(wait_for_approval, uuid="approval")])
    await executor.run()
    assert executor.status is RunStatus.PAUSED
    assert executor.events[-2].data == {"by": "approval"}

    approved["value"] = True
    await executor.resume()
    assert executor.status is RunStatus.COMPLETED
```

### stop_tree

```python
async def stop_tree(self) -> None:
    """
    Gracefully stop tree execution.

    Signals workers to stop processing new nodes. Running nodes finish;
    no new node starts.
    """
```

Calling `stop_tree()` yourself sets `executor.status` to `RunStatus.CANCELLED` at once, if the run has not ended yet (`CREATED`, `RUNNING` or `PAUSING`). If a node that was still running raises after that, the run ends `FAILED`. A call after the run has ended does not change `status`. If you call `stop_tree()` before `run()`, the later `run()` runs no node and returns `[]`, and `status` stays `CANCELLED`.

**Example:**
```python
import asyncio


async def run_with_timeout():
    executor = TreeExecutor(roots=[root])

    # Run for maximum 10 seconds
    try:
        await asyncio.wait_for(executor.run(), timeout=10)
    except asyncio.TimeoutError:
        print("Execution timed out, stopping...")
        await executor.stop_tree()
```

After `stop_tree()` returns in this example, `executor.status` is `RunStatus.CANCELLED`, even though `run()` never reached its end.

### restore

```python
@classmethod
def restore(
    cls,
    state: RunState,
    *,
    codec: Optional[Codec] = None,
    clock: Optional[Callable[[], datetime]] = None,
    on_checkpoint: Optional[Callable[[RunState], Awaitable[Any]]] = None,
    auto_register: bool = False,
    auto_register_from: Optional[Iterable[ModuleType]] = None,
) -> TreeExecutor:
    """Build a new executor that holds the run saved in `state`."""
```

Task and hook names are looked up in `TaskRegistry` and `HookRegistry` only. `restore()` never imports a module and never resolves a dotted name from `state`.

- `auto_register_from`: module objects that you imported. A saved name that the registries do not have is matched against the automatic names (`module.qualname`) of the async functions defined in those modules, at module level or in a class body. These functions are an allow-list: a changed save file can pick any of them for any task or hook, so pass modules that hold only tasks and hooks. The registries always win, and nothing is added to them. Passing it also turns `auto_register` on for the new executor. A string, or a single module that is not in a list, raises `TypeError`.
- `auto_register`: the new executor's `auto_register` flag, as in the constructor.

See [Save and Restore a Run](../user-guide/pause-and-resume.md#save-and-restore-a-run) for the other parameters and the errors.

## Execution Behavior

### Worker Management

The executor automatically manages a pool of async workers:

- Workers scale dynamically based on queue size
- No manual configuration needed
- Efficient resource utilization

### Dependency Resolution

Nodes execute according to these rules:

1. Root nodes start immediately
2. A node is only run once all its parents have completed (the executor enqueues a node only when all its parents have completed)
3. Independent branches execute concurrently
4. Execution continues until there are no children left to be enqueued

### Example Execution Flow

```python
# Tree structure:
#     A
#    / \
#   B   C
#    \ /
#     D

# Execution order:
# 1. A starts (root)
# 2. A completes
# 3. B and C start concurrently
# 4. B and C complete
# 5. D starts once both B and C have completed
# 6. D completes
```

## Return Values

### run() Return Value

```python
results = await executor.run()

# results: list[Node | Chunk], a copy of executor.results
# - The Node of each normal node run that finished
# - One Chunk per item a yielding node yielded
# - Access node.output for results
# - Access node.metadata for execution info
# resume() returns the same kind of list for the whole run, including the
# results from before the pause or failure.
```

### yielding() Yield Values

```python
async for item in executor.yielding():
    if isinstance(item, Chunk):
        # Intermediate result from yielding node
        source_uuid = item.uuid
        value = item.output

    elif isinstance(item, Node):
        # Node completed
        result = item.output
        runtime = item.metadata.runtime
```

## See Also

- [Node](node.md) - Node API documentation
- [Chunk](chunk.md) - Chunk data structure
