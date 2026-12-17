A simple library for building runnable async trees. Trees are a web of interconnected Nodes, which contain code to be run. **A node can only start executing once all its parents have finished running.**

## Features
- The number of workers is automatically managed - although you can parametrize this
- Trees can have any shape - including multiple roots - and can be dynamically altered during their runtime
- State can be passed between nodes manually (as lambda functions) or via forwarding
- Yielding coroutines produce `Chunk` objects that wrap intermediate results with the node's UUID
- Durable runs: pause a tree between nodes, save the run as plain JSON (with a full event log), and restore and resume it later, even in another process

## Installation
- `pip install grafo` to install on your environment
- `pytest` to run tests, add `-s` flag for tests to run `print` statements

## Use

**Basic tree execution**
```python
async def my_coroutine():
    return "result"


root_node = Node(coroutine=my_coroutine, uuid="root")
child_node = Node(coroutine=my_coroutine, uuid="child")

await root_node.connect(child_node)

executor = TreeExecutor(uuid="My Tree", roots=[root_node])
result = await executor.run()
```

**Yielding intermediate results**
```python
async def yielding_coroutine():
    for i in range(3):
        yield f"progress {i}"
    yield "completed"


node = Node(coroutine=yielding_coroutine)
executor = TreeExecutor(roots=[node])

async for item in executor.yielding():
    if isinstance(item, Node):
        print(f"Node {item.uuid} completed")
    else:  # Chunk
        print(f"Intermediate: {item.output}")
```

**Evaluating coroutine kwargs during runtime (manual forwarding)**
```python
node = Node(coroutine=my_coroutine, kwargs=dict(my_arg=lambda: get_dynamic_value()))
```

**Forwarding output between nodes (automatic forwarding)**
```python
async def producer():
    return "data"


async def consumer(data: str):
    return f"processed_{data}"


node_a = Node(coroutine=producer, uuid="producer")
node_b = Node(coroutine=consumer, uuid="consumer")

await node_a.connect(node_b, forward="data")
# node_b will receive node_a's output as the 'data' argument
```

**Type validation with generics**
```python
node = Node[str](coroutine=my_string_coroutine)
# The node will validate that the coroutine returns a string
```

**Pausing, saving and resuming a run**
```python
import json

import grafo
from grafo import Node, RunState, RunStatus, TreeExecutor


@grafo.task("fetch")  # saved runs refer to coroutines by registered name
async def fetch() -> int:
    return 42


# Called after every node; you choose the storage.
async def save(state: RunState) -> None:
    with open("run.json", "w") as f:
        json.dump(state.to_dict(), f)


executor = TreeExecutor(
    uuid="my-run", roots=[Node(fetch, uuid="fetch")], on_checkpoint=save
)
await executor.run()  # or call executor.pause() from the host while it runs
print(executor.status)  # RunStatus.COMPLETED, PAUSED, FAILED or CANCELLED

# Later, maybe in another process that imports the module with the @grafo.task functions:
with open("run.json") as f:
    state = RunState.from_dict(json.load(f))
if state.status in (RunStatus.PAUSED, RunStatus.FAILED):  # only these can be resumed
    executor = TreeExecutor.restore(state, on_checkpoint=save)
    await executor.resume()
```

Decorators are optional with `TreeExecutor(..., auto_register=True)`: Grafo then saves each undecorated task and hook under its module path, such as `"myapp.jobs.fetch"`, and a new process restores it with `TreeExecutor.restore(state, auto_register_from=[myapp.jobs])` (module objects you imported; Grafo never imports anything from a saved file). Lambdas, nested functions, `functools.wraps` wrappers, functions in `__main__`, bound methods (also classmethods), `functools.partial` objects and callable objects still need an explicit name. Pass `auto_register_from` only modules that hold tasks and hooks: a saved file can pick any async function in them. Renaming or moving a function changes its automatic name and breaks older saved runs, so prefer explicit names for runs that live across deployments.

A complete two-process example is in [`examples/checkpoint_restore.py`](examples/checkpoint_restore.py), and the [Pause and Resume guide](https://paulomtts.github.io/grafo/user-guide/pause-and-resume/) covers what is saved, what is not, and the errors you can get.

## Documentation

Full documentation is available at [https://paulomtts.github.io/grafo/](https://paulomtts.github.io/grafo/)

To build the documentation locally:

```bash
pip install mkdocs mkdocs-material "mkdocstrings[python]"
mkdocs serve
```

Then visit `http://localhost:8000`

## Developer's Zen
1. Follow established nomenclature: a Node is a Node.
2. Syntax sugar is sweet in moderation.
3. Give the programmer granular control.
