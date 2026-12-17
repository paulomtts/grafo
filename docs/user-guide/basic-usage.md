# Basic Usage

Common operations with nodes and executors.

## Creating Nodes

### Simple Node

```python
from grafo import Node


async def my_task():
    return "result"


node = Node(coroutine=my_task, uuid="task_1")
```

### Node with Parameters

```python
async def add_numbers(a: int, b: int):
    return a + b


node = Node(
    coroutine=add_numbers,
    uuid="adder",
    kwargs=dict(a=5, b=3),
    timeout=30,  # Optional timeout in seconds (default: 60)
)
```

## Connecting Nodes

### Basic Connection

```python
await parent.connect(child)
```

### Multiple Children (Parallel)

```python
await parent.connect(child_a)
await parent.connect(child_b)
await parent.connect(child_c)
# All children run in parallel after parent completes
```

### Multiple Parents (Fan-in)

```python
await parent_a.connect(child, forward="param_a")
await parent_b.connect(child, forward="param_b")
# Child waits for BOTH parents before running
```

## Executing Trees

### Basic Execution

```python
from grafo import TreeExecutor

executor = TreeExecutor(uuid="My Tree", roots=[root_node])
await executor.run()

# Access results
print(root_node.output)
```

### Multiple Roots

```python
executor = TreeExecutor(uuid="Multi-Root", roots=[root_a, root_b, root_c])
await executor.run()
# All roots start simultaneously
```

### Accessing Results

```python
await executor.run()

result = node.output  # Individual node output
runtime = node.metadata.runtime  # Execution time in seconds
level = node.metadata.level  # Tree depth (0 for roots)
```

!!! info "TreeExecutor Return Value"
    The `TreeExecutor.run()` method returns a new list with every result of the run: the `Node` of each node that finished, in the order they finished, and one `Chunk` per item a yielding node yielded. `executor.results` returns the same list at any time. This allows you to inspect all nodes after execution, including their outputs and metadata. For example:

    ```python
    results = await executor.run()
    for node in results:
        print(f"{node.uuid}: {node.output}")
    ```

## Disconnecting Nodes

```python
# Disconnect specific child
await parent.disconnect(child)

# Redirect to new children
await parent.redirect([new_child_a, new_child_b])
```

## Next Steps

- [Building Trees](building-trees.md) - Advanced tree structures
- [Forwarding Data](forwarding-data.md) - State passing patterns
