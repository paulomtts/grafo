# Pause and Resume

A Grafo run can stop between nodes, be saved as plain JSON, and continue later, even in a new process. This page shows how to pause, save, restore and resume a run, how to read its history, and how to write nodes that are safe to run again.

## What Pausing Means

A **pause** stops the tree between nodes. Grafo never interrupts a node: the nodes that are running finish, and no new node starts. Then `run()` returns.

Grafo does not wait for anything. It does not wait for a person, a timer or a callback, and it does not store runs. Your application, the **host**, does that work. The host saves the run where it wants (a file, a database row), decides when the run can go on, and then resumes it.

The run moves through these `RunStatus` values (see [status](../api-reference/executor.md#status)):

| From | Call or event | To |
|---|---|---|
| `created` | `run()` or `yielding()` starts | `running` |
| `running` | `ex.pause()`, or a node raises `Pause` | `pausing` |
| `pausing` | the running nodes finish | `paused` |
| `running` | every node finished | `completed` |
| `running` or `pausing` | a node or a hook raised an error | `failed` |
| `created`, `running` or `pausing` | `stop_tree()` | `cancelled` |
| `paused` or `failed` | `resume()` | `running` |

`completed`, `failed` and `cancelled` end a run. Only `paused` and `failed` runs can be resumed.

## Register Tasks and Hooks

A saved run cannot hold Python functions. Grafo saves each node coroutine (a **task**) and each hook by a name instead. You give the name with a decorator:

- `@grafo.task("name")` registers a coroutine under `"name"`.
- `@grafo.task` and `@grafo.task()` use the function's own name.
- `@grafo.hook("name")`, `@grafo.hook` and `@grafo.hook()` do the same for hooks.

```python
import grafo


@grafo.task("fetch_order")
async def fetch_order(order_id: int) -> dict:
    return {"id": order_id, "total": 40}


@grafo.task  # registered as "charge_card"
async def charge_card(order: dict) -> str:
    return f"charged {order['total']}"


@grafo.hook()  # registered as "log_done"
async def log_done(label: str) -> None:
    print(f"done: {label}")


grafo.task("fetch_order")(fetch_order)  # the same function again: nothing happens

try:
    grafo.task("fetch_order")(charge_card)  # the name belongs to another function
except ValueError as error:
    print(error)  # -> 'fetch_order' is already registered in the task registry

print(grafo.TaskRegistry.get("charge_card") is charge_card)  # -> True
print(grafo.HookRegistry.get("log_done") is log_done)  # -> True
```

The rules:

- Every coroutine and every hook in a tree that you save must be registered.
- Registering the same function under the same name again does nothing. A name that another function already has, or a second name for one function, raises `ValueError`.
- A lambda in a node's `kwargs` or a hook's kwargs is not saved as a function. Grafo calls it once when it saves the run and saves the value it returns. A returned `Node` is saved as a reference to that node.
- In a new process, import the modules that hold your tasks and hooks before you restore a run, so their decorators run. A saved name that is not registered makes `restore()` raise `UnregisteredTaskError`.

Give every node you save an explicit `uuid=`. `restore()` finds nodes by uuid, and the default uuid is random, so a tree you build again in a new process would not match the saved one.

## Pause a Run

There are two ways to pause a run.

### `ex.pause()`

`ex.pause()` is synchronous: it sets a flag and returns at once. It does something only while the run is `running`; a second call does nothing. Anyone who holds the executor can call it: the host, another task, or a hook.

The safest place is a hook, because it runs at a known point. This tree pauses after its first node:

```python
import asyncio

import grafo
from grafo import Node, RunStatus, TreeExecutor

RUNS: dict[str, TreeExecutor] = {}


@grafo.task("pause_demo_step")
async def pause_demo_step(name: str) -> str:
    return name


@grafo.hook("pause_demo_after_run")
async def pause_demo_after_run(run_id: str) -> None:
    RUNS[run_id].pause()


async def main() -> None:
    first = Node(
        pause_demo_step,
        kwargs={"name": "first"},
        uuid="first",
        on_after_run=(pause_demo_after_run, {"run_id": "pause-demo"}),
    )
    second = Node(pause_demo_step, kwargs={"name": "second"}, uuid="second")
    await first.connect(second)
    ex = TreeExecutor(uuid="pause-demo", roots=[first])
    RUNS[ex.name] = ex

    results = await ex.run()
    print(ex.status is RunStatus.PAUSED)  # -> True
    print([node.uuid for node in results])  # -> ['first']
    print(ex.errors)  # -> []

    results = await ex.resume()
    print(ex.status.value)  # -> completed
    print([node.uuid for node in results])  # -> ['second']


asyncio.run(main())
```

The hook gets the run id, not the executor, because hook kwargs are saved with the run and an executor cannot be saved.

The host can also pause from outside the tree. Pause only after you know the tree has reached the point you want: a fast tree can finish before a call that only waits a fixed time. Here the node sets an `asyncio.Event` when it starts:

```python
import asyncio

import grafo
from grafo import Node, RunStatus, TreeExecutor


@grafo.task("host_pause_slow")
async def host_pause_slow(started: asyncio.Event) -> str:
    started.set()
    await asyncio.sleep(0.1)
    return "slow"


@grafo.task("host_pause_next")
async def host_pause_next() -> str:
    return "next"


async def main() -> None:
    started = asyncio.Event()
    slow = Node(host_pause_slow, kwargs={"started": started}, uuid="slow")
    await slow.connect(Node(host_pause_next, uuid="next"))
    ex = TreeExecutor(roots=[slow])

    running = asyncio.create_task(ex.run())
    await started.wait()
    ex.pause()  # no await: returns at once
    results = await running  # returns when "slow" has finished
    print(ex.status is RunStatus.PAUSED)  # -> True
    print([node.uuid for node in results])  # -> ['slow']


asyncio.run(main())
```

### `raise Pause()`

A node can pause the run itself with `raise grafo.Pause()`, from its coroutine or from one of its hooks. `Pause` is not an error. It means "I cannot go on yet":

- The node is **not done**. It has no output, its children are not queued, and it goes back to `ready`.
- On resume, the node runs again **from its start**. Anything it did before it raised `Pause` happens again.
- The `pause_requested` event has `data == {"by": <node uuid>}`. For `ex.pause()` it is `{"by": "host"}`.

```python
import asyncio

import grafo
from grafo import Node, Pause, RunStatus, TreeExecutor

CHECKS: list[str] = []


@grafo.task("approval_gate")
async def approval_gate(approval: dict) -> str:
    CHECKS.append("checked")  # a side effect before the pause: it runs twice
    if not approval["ok"]:
        raise Pause()
    return "approved"


@grafo.task("approval_ship")
async def approval_ship() -> str:
    return "shipped"


async def main() -> None:
    approval = {"ok": False}
    gate = Node(approval_gate, kwargs={"approval": approval}, uuid="gate")
    await gate.connect(Node(approval_ship, uuid="ship"))
    ex = TreeExecutor(roots=[gate])

    results = await ex.run()
    print(ex.status is RunStatus.PAUSED)  # -> True
    print(results)  # -> []
    print(ex.events[-2].type, ex.events[-2].data)  # -> pause_requested {'by': 'gate'}
    print(ex.errors)  # -> []

    approval["ok"] = True
    results = await ex.resume()
    print([node.uuid for node in results])  # -> ['gate', 'ship']
    print(CHECKS)  # -> ['checked', 'checked']


asyncio.run(main())
```

If a node should **finish first** and then pause the run, do not raise `Pause` in it. Call `ex.pause()` from its `on_after_run` hook, as in the first sample above.

More rules:

- `run()` returns only the results made before the pause.
- A pause is not an error: `ex.errors` stays empty.
- A yielding node that raises `Pause` ends its stream there. The chunks it already yielded stay in the results.

## Resume a Run

`await ex.resume()` continues a `paused` or `failed` run on the same executor. It returns only the results made during that call.

`resume()` works out which nodes to run from the tree and the event log:

- nodes that failed;
- nodes that started and did not finish (for example a node that raised `Pause`);
- roots that never ran;
- nodes whose parents all finished after the node last started.

Nodes that finished are not run again.

```python
import asyncio

import grafo
from grafo import Node, RunStatus, RunStatusError, TreeExecutor

ATTEMPTS = {"count": 0}


@grafo.task("resume_demo_flaky")
async def resume_demo_flaky() -> str:
    ATTEMPTS["count"] += 1
    if ATTEMPTS["count"] == 1:
        raise ConnectionError("service down")
    return "ok"


async def main() -> None:
    ex = TreeExecutor(roots=[Node(resume_demo_flaky, uuid="flaky")])

    await ex.run()
    print(ex.status is RunStatus.FAILED)  # -> True

    results = await ex.resume()
    print(ex.status.value)  # -> completed
    print([node.output for node in results])  # -> ['ok']
    print(len(ex.errors))  # -> 1

    try:
        await ex.resume()
    except RunStatusError as error:
        print(error.status.value)  # -> completed


asyncio.run(main())
```

- Errors from before the resume stay in `ex.errors`. Only a new error makes the resumed run `failed`.
- `resume()` in any other status raises `RunStatusError`; its `.status` is the status at the time of the call. The one exception is a crash save (see below).

## Save and Restore a Run

`ex.snapshot()` returns the whole run as a `RunState`. You can call it at any time: before `run()`, from a hook while nodes run, or after the run ends. It appends no event. A node that is still running is saved as `ready`, because it will run again from its start.

`state.to_dict()` gives plain JSON data for `json.dumps()`. `RunState.from_dict()` reads it back. `TreeExecutor.restore(state)` builds a new executor with the same nodes, edges (also the edges that hooks added or removed), hooks, errors, events and status. Then `resume()` continues the run.

```python
import asyncio
import json

import grafo
from grafo import Node, Pause, RunState, RunStatus, TreeExecutor

FLAGS = {"approved": False}


@grafo.task("restore_demo_gate")
async def restore_demo_gate() -> str:
    if not FLAGS["approved"]:
        raise Pause()
    return "approved"


@grafo.task("restore_demo_ship")
async def restore_demo_ship(decision: str) -> str:
    return f"shipped ({decision})"


async def first_process() -> str:
    gate = Node(restore_demo_gate, uuid="gate")
    ship = Node(restore_demo_ship, uuid="ship")
    await gate.connect(ship, forward="decision")
    ex = TreeExecutor(uuid="order-7", roots=[gate])
    await ex.run()
    print(ex.status.value)  # -> paused
    return json.dumps(ex.snapshot().to_dict())  # save this text anywhere


async def second_process(saved: str) -> None:
    # In a real application this runs later, in a new process that imports
    # the module with the @grafo.task functions first.
    state = RunState.from_dict(json.loads(saved))
    ex = TreeExecutor.restore(state)
    print(ex.status is RunStatus.PAUSED)  # -> True

    FLAGS["approved"] = True
    results = await ex.resume()
    print(ex.status.value)  # -> completed
    print(results[-1].output)  # -> shipped (approved)


async def main() -> None:
    saved = await first_process()
    await second_process(saved)


asyncio.run(main())
```

`restore()` also takes `codec=`, `clock=` and `on_checkpoint=`; they are described below.

### Errors when you save or restore

| Error | When |
|---|---|
| `UnserializableNodeError` | `snapshot()` meets a coroutine or hook that is not registered. `.node` and `.slot` say where. |
| `UnserializableValueError` | `snapshot()` meets a value that has no JSON form and there is no codec. The message names the node and the key. |
| `UnsupportedSchemaError` | `RunState.from_dict()` gets a `schema` other than `grafo.run/1`. |
| `UnregisteredTaskError` | `restore()` (or `TaskRegistry.get()`) meets a task or hook name that is not registered. |

```python
import asyncio
from datetime import datetime, timezone

import grafo
from grafo import (
    Node,
    RunState,
    TreeExecutor,
    UnregisteredTaskError,
    UnserializableNodeError,
    UnserializableValueError,
    UnsupportedSchemaError,
)


async def not_registered() -> None:
    pass


@grafo.task("save_errors_task")
async def save_errors_task(when: object) -> None:
    pass


async def main() -> None:
    ex = TreeExecutor(roots=[Node(not_registered, uuid="plain")])
    try:
        ex.snapshot()
    except UnserializableNodeError as error:
        print(error.node, error.slot)  # -> plain coroutine

    when = datetime(2026, 1, 1, tzinfo=timezone.utc)
    ex = TreeExecutor(
        roots=[Node(save_errors_task, kwargs={"when": when}, uuid="dated")]
    )
    try:
        ex.snapshot()
    except UnserializableValueError as error:
        print(error)
        # -> Cannot save node 'dated', kwargs: Cannot encode value at $['when']: type 'datetime' is not JSON; a codec is needed to save it.

    ex = TreeExecutor(
        roots=[Node(save_errors_task, kwargs={"when": "today"}, uuid="ok")]
    )
    data = ex.snapshot().to_dict()

    try:
        RunState.from_dict({**data, "schema": "grafo.run/2"})
    except UnsupportedSchemaError as error:
        print(error.schema)  # -> grafo.run/2

    data["nodes"]["ok"]["task"] = "renamed_task"
    try:
        TreeExecutor.restore(RunState.from_dict(data))
    except UnregisteredTaskError as error:
        print(error)
        # -> Cannot restore node 'ok', coroutine: 'renamed_task' is not registered in the task registry


asyncio.run(main())
```

### Restored errors

An error object cannot be saved. After `restore()`, each error in `ex.errors` is a `RestoredError`. Its `error_type` is the name of the original exception class, `traceback` is the saved traceback text, and `str(error)` is the original message. `RestoredError` is never raised.

```python
import asyncio

import grafo
from grafo import Node, RestoredError, TreeExecutor


@grafo.task("restored_error_task")
async def restored_error_task() -> None:
    raise ValueError("bad input")


async def main() -> None:
    ex = TreeExecutor(roots=[Node(restored_error_task, uuid="broken")])
    await ex.run()

    restored = TreeExecutor.restore(ex.snapshot())
    error = restored.errors[0]
    print(isinstance(error, RestoredError))  # -> True
    print(error.error_type, str(error))  # -> ValueError bad input


asyncio.run(main())
```

### Recover from a crash

If the process dies while the run is `running`, nothing calls `pause()`. To recover, restore the last state you saved during the run. Such a **crash save** has status `running`. `resume()` accepts it **once**: the nodes that were running when it was saved run again from their start, and the nodes that had finished do not.

```python
import asyncio

import grafo
from grafo import Node, RunState, TreeExecutor

SAVES: list[RunState] = []


@grafo.task("crash_demo_step")
async def crash_demo_step(name: str) -> str:
    return name


async def save(state: RunState) -> None:
    SAVES.append(state)


async def main() -> None:
    extract = Node(crash_demo_step, kwargs={"name": "extract"}, uuid="extract")
    load = Node(crash_demo_step, kwargs={"name": "load"}, uuid="load")
    await extract.connect(load)
    await TreeExecutor(roots=[extract], on_checkpoint=save).run()

    crash_save = SAVES[0]  # saved after "extract" finished; then the process "died"
    print(crash_save.status.value)  # -> running

    ex = TreeExecutor.restore(crash_save)
    results = await ex.resume()
    print([node.uuid for node in results])  # -> ['load']
    print(ex.status.value)  # -> completed


asyncio.run(main())
```

## Save Automatically with `on_checkpoint`

A **checkpoint** is a saved copy of the run. Pass `on_checkpoint=` to save one at each step without writing the calls yourself:

```python
import asyncio
import json

import grafo
from grafo import Node, RunState, TreeExecutor

STORE: dict[str, str] = {}
STATUSES: list[str] = []


@grafo.task("checkpoint_demo_step")
async def checkpoint_demo_step(name: str) -> str:
    return name


async def save(state: RunState) -> None:
    STORE[state.run_id] = json.dumps(state.to_dict())  # keep the latest save
    STATUSES.append(state.status.value)


async def main() -> None:
    a = Node(checkpoint_demo_step, kwargs={"name": "a"}, uuid="a")
    b = Node(checkpoint_demo_step, kwargs={"name": "b"}, uuid="b")
    await a.connect(b)
    ex = TreeExecutor(uuid="nightly", roots=[a], on_checkpoint=save)
    await ex.run()
    print(STATUSES)  # -> ['running', 'running', 'completed']
    print(json.loads(STORE["nightly"])["status"])  # -> completed


asyncio.run(main())
```

The rules:

- `on_checkpoint` is an `async` function that takes a `RunState`. Grafo awaits it after every `node_finished` and `node_failed` event, and once when the run ends (`paused`, `completed`, `failed` or `cancelled`).
- Two calls never overlap. A slow save slows the tree.
- If the function raises, the error goes into `ex.errors` (with no node) and the run fails, as for a node error.
- When `on_checkpoint` is set, `run()`, `yielding()` and `resume()` call `validate()` first. A tree that cannot be saved fails with `ValidationError` before any node starts.
- The checkpoint is taken **without a codec**. A tree whose values need a codec cannot use `on_checkpoint`. Call `ex.snapshot(codec)` yourself instead, for example from a hook or after `run()` returns.
- Pass `on_checkpoint=` to `restore()` too, so a restored run keeps saving.

```python
import asyncio
from datetime import datetime, timezone

import grafo
from grafo import Node, RunState, RunStatus, TreeExecutor, ValidationError


@grafo.task("checkpoint_errors_task")
async def checkpoint_errors_task(when: object) -> str:
    return "done"


async def save_nowhere(state: RunState) -> None:
    raise OSError("disk full")


async def save_ok(state: RunState) -> None:
    pass


async def main() -> None:
    when = datetime(2026, 1, 1, tzinfo=timezone.utc)  # not JSON, and no codec
    node = Node(checkpoint_errors_task, kwargs={"when": when}, uuid="dated")
    ex = TreeExecutor(roots=[node], on_checkpoint=save_ok)
    try:
        await ex.run()
    except ValidationError as error:
        print(len(error.problems), error.problems[0].node)  # -> 1 dated
    print(ex.status.value)  # -> created

    node = Node(checkpoint_errors_task, kwargs={"when": "today"}, uuid="plain")
    ex = TreeExecutor(roots=[node], on_checkpoint=save_nowhere)
    await ex.run()
    print(ex.status is RunStatus.FAILED)  # -> True
    print(repr(ex.errors[0]))  # -> OSError('disk full')


asyncio.run(main())
```

