# Event Callbacks

Hook into node lifecycle events for monitoring, logging, and custom behaviors. Grafo provides callbacks at key lifecycle points:

- `on_connect` - When a node connects to a child
- `on_disconnect` - When a node disconnects from a child
- `on_before_run` - Before node execution
- `on_after_run` - After node execution
- `on_before_forward` - Before forwarding data (given to `connect()`)

Callbacks are tuples of `(async_function, kwargs_dict)`. The kwargs dict can contain lambdas for dynamic evaluation.

## Basic Usage

```python
async def log_start(node: Node):
    print(f"Starting {node.uuid}")


async def log_complete(node: Node):
    print(f"Completed {node.uuid} in {node.metadata.runtime}s")


node = Node(coroutine=my_task, uuid="task")
node.on_before_run = (log_start, dict(node=node))
node.on_after_run = (log_complete, dict(node=node))
```

## Modifying Tree Structure Dynamically

A hook can connect and disconnect other nodes while the tree runs. This lets the tree change its shape based on what a node returned.

In this example, `router` passes its output to both branches with `forward=Node.AUTO`. Its `on_after_run` hook then calls `redirect()` to keep only one branch, so only that branch runs:

```python
import asyncio

from grafo import Node, TreeExecutor


async def process_success(data: str) -> str:
    return f"Success: {data}"


async def process_failure(data: str) -> str:
    return f"Failure: {data}"


async def router_coroutine(data: str) -> str:
    return data.strip()


async def redirect_callback(router_node: Node, success_node: Node, failure_node: Node):
    if len(router_node.output) > 5:
        await router_node.redirect([success_node])
    else:
        await router_node.redirect([failure_node])


async def main(text: str) -> None:
    success_node = Node(coroutine=process_success, uuid="success")
    failure_node = Node(coroutine=process_failure, uuid="failure")
    router = Node(coroutine=router_coroutine, uuid="router", kwargs=dict(data=text))
    router.on_after_run = (
        redirect_callback,
        dict(
            router_node=lambda: router,
            success_node=success_node,
            failure_node=failure_node,
        ),
    )
    await router.connect(success_node, forward=Node.AUTO)
    await router.connect(failure_node, forward=Node.AUTO)

    await TreeExecutor(roots=[router]).run()
    chosen = router.children[0]
    print(chosen.uuid, chosen.output, success_node.runs + failure_node.runs)


asyncio.run(main("  a long input  "))  # -> success Success: a long input 1
asyncio.run(main(" tiny "))  # -> failure Failure: tiny 1
```

How `redirect(targets)` works:

- It disconnects every child of the node, then connects each target.
- A target that was already a child keeps its forward settings (the forward name and `on_before_forward`), so the chosen branch still gets the router's output. A target that was not a child gets no forward settings; call `connect(target, forward=...)` yourself to forward into it.
- `on_after_run` runs after the node forwarded its output, so the forwarded value is already in the chosen child's kwargs when `redirect()` runs.

## Next Steps

- [Error Handling](error-handling.md) - Robust error management
- [API Reference](../api-reference/node.md) - Complete callback documentation
