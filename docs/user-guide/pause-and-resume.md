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

A saved run cannot hold Python functions. Grafo saves each node coroutine (a **task**) and each hook by a name instead. You give the name with a decorator, or you let Grafo use the function's module and name (see [Automatic names with `auto_register`](#automatic-names-with-auto_register)):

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

- Every coroutine and every hook in a tree that you save must be registered (by you, or by `auto_register`).
- Registering the same function under the same name again does nothing. A name that another function already has, or a second name for one function, raises `ValueError`.
- A new definition of the same module-level function (same module and same qualified name, as after `importlib.reload()` or when you run a notebook cell again) replaces the old one under its name.
- A bound method works too: `grafo.task("billing.charge")(service.charge)`, then `Node(service.charge)`. Grafo finds it again on each attribute access.
- A lambda in kwargs is not saved as a function. See [Lambdas in a saved run](#lambdas-in-a-saved-run).
- In a new process, import the modules that hold your tasks and hooks before you restore a run, so their decorators run (with automatic names, also pass the modules as `auto_register_from`). A saved name that is not registered makes `restore()` raise `UnregisteredTaskError`.

Give every node you save an explicit `uuid=`. `restore()` finds nodes by uuid, and the default uuid is random, so a tree you build again in a new process would not match the saved one.

### Automatic names with `auto_register`

Decorators are optional when you build the executor with `auto_register=True` (keyword-only, default `False`). Then a save (`snapshot()`, `validate()` or an `on_checkpoint` save) that meets a coroutine or hook that is not registered registers it under its **automatic name**, `module.qualname`:

- `async def fetch_orders` in the module `myapp.jobs` is saved as `"myapp.jobs.fetch_orders"`.
- A function in a class body, used through the class (`Node(Service.run)`, or a `@staticmethod`), is saved as `"myapp.jobs.Service.run"`.
- Tasks go to `TaskRegistry` and hooks to `HookRegistry`, as with the decorators. Nodes that a hook adds while the tree runs are registered at the next checkpoint.

The rules:

- **An explicit name wins.** A function that is already registered, under any name, keeps that name. No second entry is added. If you give a function an explicit name after a save registered it automatically (`@grafo.task("name")` or `register()` later in the same process), the explicit name replaces the automatic entry instead of raising.
- **The function must be found at its name.** Grafo looks up `module.qualname` in the already-imported module (it reads `sys.modules` and the module and class namespaces, and never imports anything) and gives the name only if the function stored there is the function itself. So a `functools.wraps` wrapper (it copies the name of the function it wraps), a function made by a factory, and all but the last function defined in a loop are refused, as are functions whose module is not imported.
- **Some functions have no automatic name.** A lambda, a function defined inside another function (`<locals>` in its qualified name), a function defined in `__main__` (the script you run with `python script.py`), a bound method of an object (the name cannot say which object; this includes classmethods), a `functools.partial`, a callable object, and the wrapped or generated functions above cannot be named. The save raises `UnserializableNodeError`, `validate()` lists each one, and a checkpoint fails the run. Register these by name with `@grafo.task("name")`, `@grafo.hook("name")` or `TaskRegistry.register("name", fn)`.
- **A name clash raises.** If another function is already registered under the automatic name, the save raises `UnserializableNodeError` and names both functions. After `importlib.reload()`, the new definition is the function now found at the name, so it replaces the old entry.
- **The registries are process-wide.** Automatic entries go into the same `TaskRegistry` and `HookRegistry` as decorated ones. After any executor with `auto_register=True` has saved a function, every executor in that process, also one with `auto_register=False`, can save it. Saves from several threads are safe.
- **Off by default.** With `auto_register=False`, nothing is registered for you and every message is the same as in Grafo 0.5.0.

!!! warning "Automatic names follow your module layout"
    A saved run stores the automatic name. If you rename the function, move it to another module, or rename the module, a run saved before the change cannot be restored: the old name no longer matches any function. For production runs that must live across deployments, give each task and hook an explicit, stable name with `@grafo.task("name")` or `@grafo.hook("name")`. Then you can move and rename the code freely. A function that already has an explicit name is never saved under its automatic name.

#### Restore in a new process

A new process has registered nothing yet, and `restore()` never imports a module or resolves a dotted name from the saved file: that would let a saved file choose which code runs. Instead, you import the modules that define your tasks and hooks, and pass the module objects to `restore()` as `auto_register_from`:

```text
TreeExecutor.restore(state, auto_register_from=[jobs])
```

For each saved name that the registries do not have, `restore()` looks at the async functions (`async def`, also async generators) defined in those modules, at module level and in class bodies, and uses the one whose automatic name matches. Plain `def` functions, imported names and aliases are never matched, and other objects in the module (proxies, mocks) are skipped without being touched. The registries always win, and `restore()` adds nothing to them.

!!! warning "The modules you pass are an allow-list"
    A saved file is data that someone could change. With `auto_register_from`, a changed file can point any task or hook of the run at **any async function defined in the modules you pass**, including those in class bodies. It can choose among those functions but nothing else, and it never makes Grafo import a module. So pass modules that hold only tasks and hooks, not modules with other async functions (database helpers, admin actions). For full control, use explicit names: then only the functions you registered can be named. `auto_register_from` takes module objects only: a string or a single module raises `TypeError`. It also turns `auto_register` on for the restored executor, so its next save registers those functions. `restore(state, auto_register=True)` turns the flag on without the module lookup.

This also lets you add an explicit name later: a run saved under `"shop.jobs.quote"` restores with `auto_register_from=[jobs]` even after you decorate `quote` with `@grafo.task("quote")`, and its next save uses `"quote"`.

Here is a complete program in three files. `shop/jobs.py` holds the tasks, with no decorator. `start.py` runs the tree with `auto_register=True` and an `on_checkpoint` hook that writes a JSON file; a node pauses the run. `resume.py` is a new process: it imports `shop.jobs`, restores the run with `auto_register_from=[jobs]` and resumes it.

<!-- These three files are run as two real processes by tests/test_auto_register.py.
     They use the `py` fence, so tests/test_guide_snippets.py (which runs `python`
     blocks as __main__) skips them: a task defined in __main__ has no automatic name. -->

```py title="shop/jobs.py"
"""Order tasks with no decorator. Grafo names them shop.jobs.<qualname>."""

from grafo import Pause

APPROVED: set[str] = set()  # stands for an approval system


async def quote(order_id: str) -> int:
    return 120


async def approve(order_id: str, total: int) -> int:
    if order_id not in APPROVED:
        raise Pause()  # wait for a person; runs again on resume
    return total


class Invoices:
    @staticmethod
    async def send(order_id: str, total: int) -> str:
        return f"invoice {order_id}: {total}"
```

```py title="start.py"
import asyncio
import json
from pathlib import Path

from grafo import Node, RunState, TreeExecutor
from shop import jobs


async def save(state: RunState) -> None:
    Path("run.json").write_text(json.dumps(state.to_dict()))


async def main() -> None:
    quote = Node(jobs.quote, uuid="quote", kwargs={"order_id": "A-1"})
    approve = Node(jobs.approve, uuid="approve", kwargs={"order_id": "A-1"})
    send = Node(jobs.Invoices.send, uuid="send", kwargs={"order_id": "A-1"})
    await quote.connect(approve, forward="total")
    await approve.connect(send, forward="total")
    ex = TreeExecutor(
        uuid="order-A-1", roots=[quote], on_checkpoint=save, auto_register=True
    )
    await ex.run()
    print(ex.status.value)  # -> paused
    saved = json.loads(Path("run.json").read_text())
    print(saved["nodes"]["quote"]["task"])  # -> shop.jobs.quote
    print(saved["nodes"]["send"]["task"])  # -> shop.jobs.Invoices.send


asyncio.run(main())
```

```py title="resume.py"
import asyncio
import json
from pathlib import Path

from grafo import RunState, TreeExecutor
from shop import jobs  # you import it; restore() never imports anything


async def save(state: RunState) -> None:
    Path("run.json").write_text(json.dumps(state.to_dict()))


async def main() -> None:
    jobs.APPROVED.add("A-1")  # a person approved the order
    state = RunState.from_dict(json.loads(Path("run.json").read_text()))
    ex = TreeExecutor.restore(state, on_checkpoint=save, auto_register_from=[jobs])
    results = await ex.resume()
    print(ex.status.value)  # -> completed
    print(results[-1].output)  # -> invoice A-1: 120


asyncio.run(main())
```

Run `python start.py`, then `python resume.py`, from the folder that holds `shop/`.

#### What cannot be named

This sample runs as a script, so its functions live in `__main__` and have no automatic name. It shows the errors, and the fix: an explicit name.

```python
import asyncio

import grafo
from grafo import Node, TreeExecutor, UnserializableNodeError, ValidationError


async def greet() -> str:
    return "hello"


def make_task():
    async def inner() -> str:
        return "inner"

    return inner


async def main() -> None:
    ex = TreeExecutor(roots=[Node(greet, uuid="a")], auto_register=True)
    try:
        ex.snapshot()
    except UnserializableNodeError as error:
        print(error)
        # -> Cannot save node 'a', coroutine: greet cannot get an automatic name: it is defined in __main__, which is a different module in another process. Register it by name with @grafo.task('name') or grafo.TaskRegistry.register('name', fn).

    grafo.task("greet")(greet)  # an explicit name always works
    print(ex.snapshot().nodes["a"].task)  # -> greet

    node = Node(make_task(), uuid="b", on_after_run=(lambda: None, None))
    ex = TreeExecutor(roots=[node], auto_register=True)
    try:
        ex.validate()
    except ValidationError as error:
        for problem in error.problems:
            print(problem.node, problem.slot)
        # -> b coroutine
        # -> b on_after_run


asyncio.run(main())
```

### Lambdas in a saved run

A lambda (or any plain `def` function) in a node's `kwargs`, a hook's kwargs or an `on_before_forward` kwargs is not saved as a function. Grafo calls it once at each save, and records each node whose `output` (or `aggregated_output`) it reads.

During that call, the output of a node that is not final is not the real value. A node's output is not final when the node is not `done`, or when it lies on a cycle (a cycle can run it again). Reading it gives a stand-in object. The lambda may return the stand-in, but any other use of it raises inside the lambda: a truth test (`a.output and ...`, `if a.output`), an attribute, an item, a comparison, `str()`, arithmetic. The stand-in exists only during the save; your nodes and the saved data never see it. Then:

- **The exact output of one node.** The lambda read one node of the tree and returned its output untouched, as in `lambda: a.output`. Grafo saves a reference, `{"$output_of": "a"}`. After a restore it is again a function that reads `a.output` when the node runs. This works at any time, also before `a` finishes. Grafo cannot see an `is` test, so `lambda: None if a.output is None else a.output` also counts as this form.
- **Every node it read has a final output, or it read none.** Grafo saves the value the lambda returns. A returned `Node` is saved as a reference, for example `router_node=lambda: router`.
- **It read an output that is not final.** Its value is not known yet, so Grafo saves a marker, `{"$lambda": {"reads": ["a"]}}`, with the uuids of those nodes. This is also the case when the lambda raised or used the stand-in, for example `a.output.upper()`, or a guard such as `a.output and a.output["x"]`. The save does not fail, and `validate()` does not report it. See below for what `restore()` does with it.
- **It raised without reading an output that is not final.** The save fails with `UnserializableValueError`, and `validate()` lists it.
- **It returned another function.** The save fails with `UnserializableValueError`. When the node runs, Grafo calls the lambda once and passes the returned function itself as the value, so there is no value to save.

Some more rules:

- **Nodes outside the tree.** A save stores the nodes reached from the roots (through children) and the nodes that values refer to. A lambda that reads a node outside the tree never adds it to the save: if that node is `done`, Grafo saves the value; if not, it saves a marker.
- **Cycles.** A node on a cycle runs again, so a value computed from an output now would be wrong later. For a node on a cycle, a lambda that reads any node is saved as a marker unless it is the exact form. In a cycle, only `lambda: other.output` or `connect(..., forward=...)` can be restored.
- **What `restore()` does with a marker.** When the restored run can go on (its status is `created`, `running`, `paused` or `failed`), `restore()` raises `PendingLambdaError` for a marker in a node that can run again (it is not `done`, or it is on a cycle), and for a marker in the `on_connect` or `on_disconnect` kwargs of any node, because those hooks run whenever a node is connected or disconnected. The lambda itself was not saved, so it cannot be rebuilt. A marker elsewhere in a `done` node is allowed; it is kept as a placeholder that is never called and is saved again as the same marker. A `completed`, `cancelled` or `pausing` run restores with its markers, so you can read its state and `summary()`.
- **Before a node runs.** `run()`, `yielding()` and `resume()` raise `PendingLambdaError`, before anything changes, if a node they would run still holds a placeholder. If a hook later queues such a node, that node fails with `PendingLambdaError` instead of getting the placeholder as an argument.

Grafo tracks only reads of `output` and `aggregated_output`. If a lambda reads anything else (`a.runs`, another attribute, a global variable, a database), Grafo saves the value it returns at save time, and a restored run uses that saved value. Keeping such values correct is your job.

So, in a run that you want to restore at any point, pass one node's output to another with `connect(..., forward=...)` or with the exact form `lambda: a.output`. A lambda that computes from an output, such as `lambda: a.output.upper()`, can be restored from a save taken after `a` finished, unless a cycle can run `a` or the lambda's node again. Grafo calls these lambdas at every save, and `on_checkpoint` saves after every node, so keep them free of side effects.

```python
import asyncio
import json

import grafo
from grafo import Node, PendingLambdaError, RunState, TreeExecutor

SAVES: list[RunState] = []


@grafo.task("lambda_demo_greet")
async def lambda_demo_greet() -> str:
    return "hello!"


@grafo.task("lambda_demo_echo")
async def lambda_demo_echo(value: str) -> str:
    return value


async def save(state: RunState) -> None:
    SAVES.append(RunState.from_dict(json.loads(json.dumps(state.to_dict()))))


async def main() -> None:
    a = Node(lambda_demo_greet, uuid="a")
    b = Node(lambda_demo_echo, uuid="b", kwargs={"value": lambda: a.output.upper()})
    c = Node(lambda_demo_echo, uuid="c", kwargs={"value": lambda: a.output})
    await a.connect(b)
    await a.connect(c)
    ex = TreeExecutor(roots=[a], on_checkpoint=save)

    before = ex.snapshot()  # `a` has not run yet
    print(before.nodes["b"].kwargs)  # -> {'value': {'$lambda': {'reads': ['a']}}}
    print(before.nodes["c"].kwargs)  # -> {'value': {'$output_of': 'a'}}
    try:
        TreeExecutor.restore(before)
    except PendingLambdaError as error:
        print(error.node, error.slot, error.reads)  # -> b kwargs ['a']

    await ex.run()
    after_a = SAVES[0]  # the checkpoint taken right after `a` finished
    print(after_a.nodes["b"].kwargs)  # -> {'value': 'HELLO!'}

    restored = TreeExecutor.restore(after_a)
    await restored.resume()
    print([node.output for node in restored.roots[0].children])
    # -> ['HELLO!', 'hello!']


asyncio.run(main())
```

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
    print([node.uuid for node in results])  # -> ['first', 'second']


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

`ex.pause()` does nothing while the status is `created`. `asyncio.create_task(ex.run())` only schedules the run; it starts at the next `await`. So call `pause()` only after the run has started (status `running`), as the sample does by waiting for the event first.

### `raise Pause()`

A node can pause the run itself with `raise grafo.Pause()`, from its coroutine or from one of its hooks. `Pause` is not an error. It means "I cannot go on yet":

- The node is **not done**. It has no output, its children are not queued, and it goes back to `ready`.
- On resume, the node runs again **from its start**. Anything it did before it raised `Pause` happens again.
- The `pause_requested` event has `data == {"by": <node uuid>}`. For `ex.pause()` it is `{"by": "host"}`.
- `Pause` is a `BaseException`, like `asyncio.CancelledError`, not an `Exception`. An `except Exception:` block in your node does not catch it, so the pause still reaches grafo.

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

- `run()` returns the results made before the pause. `resume()` returns them again, followed by the new ones.
- A pause is not an error: `ex.errors` stays empty.
- A yielding node that raises `Pause` ends its stream there. The chunks it already yielded stay in the results.

### Nested trees

A node's coroutine can run its own `TreeExecutor`. The two trees are independent: the outer tree does not pause, save or resume the inner one, and the inner one does not pause the outer one. If the inner run ends `paused`, the outer node must check `inner.status` and raise `Pause` itself. On resume, the outer node runs again from its start, so it builds and runs the inner tree again:

```python
import asyncio

import grafo
from grafo import Node, Pause, RunStatus, TreeExecutor

READY = {"approved": False}


@grafo.task("nested_inner_step")
async def nested_inner_step() -> str:
    if not READY["approved"]:
        raise Pause()
    return "inner done"


@grafo.task("nested_outer_step")
async def nested_outer_step() -> str:
    inner = TreeExecutor(roots=[Node(nested_inner_step, uuid="inner-step")])
    await inner.run()
    if inner.status is RunStatus.PAUSED:
        raise Pause()  # pass the pause on to the outer tree
    return "outer done"


async def main() -> None:
    outer = TreeExecutor(roots=[Node(nested_outer_step, uuid="outer-step")])
    await outer.run()
    print(outer.status.value)  # -> paused

    READY["approved"] = True
    results = await outer.resume()
    print(outer.status.value, results[0].output)  # -> completed outer done


asyncio.run(main())
```

## Resume a Run

`await ex.resume()` continues a `paused` or `failed` run on the same executor. It returns the results of the whole run: the results from before the pause or failure, then the results made during that call. See [Results of the whole run](#results-of-the-whole-run).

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
| `UnserializableNodeError` | `snapshot()` meets a coroutine or hook that is not registered. With `auto_register`: one that cannot get an automatic name, or whose automatic name another function holds. `.node` and `.slot` say where. |
| `UnserializableValueError` | `snapshot()` meets a value that has no JSON form and there is no codec. The message names the node and the key. |
| `UnsupportedSchemaError` | `RunState.from_dict()` gets a `schema` other than `grafo.run/1`. |
| `UnregisteredTaskError` | `restore()` (or `TaskRegistry.get()`) meets a task or hook name that is not registered. |
| `PendingLambdaError` | `restore()` meets a `{"$lambda": ...}` marker in a node that can run again (or in `on_connect` / `on_disconnect` kwargs), in a run that can go on; or `run()`, `yielding()` or `resume()` would run a node that holds one. See [Lambdas in a saved run](#lambdas-in-a-saved-run). |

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

If the process dies while the run is `running`, nothing calls `pause()`. To recover, restore the last state you saved during the run. Such a **crash save** has status `running`. `resume()` accepts it **once**: the nodes that were running when it was saved run again from their start, and the nodes that had finished do not. The results it returns include the restored ones (here `extract`), see [Results of the whole run](#results-of-the-whole-run).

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
    print([node.uuid for node in results])  # -> ['extract', 'load']
    print(ex.status.value)  # -> completed


asyncio.run(main())
```

## Results of the Whole Run

The executor keeps **one list of results for the whole run** and never empties it. A normal node adds itself to the list each time it finishes. A yielding node adds one `Chunk` for each item it yields, also when it later fails or raises `Pause`. A node that fails or raises `Pause` adds nothing more.

- `run()` and `resume()` return a copy of the whole list. `resume()` returns the results from before the pause or failure, then the new ones.
- `yielding()` yields from the same list and does not take items out. A new `yielding()` call starts from the first result.
- `ex.results` returns a copy of the whole list at any time. Changing the copy does not change the executor's list. The `Node` and `Chunk` objects in it are not copied.
- After `TreeExecutor.restore()`, the list is rebuilt from the saved event log, so `ex.results` and the next `resume()` include the results from before the save.

Because the list is never emptied, a long cycle or many resumes make it grow without limit. Each `ex.results`, `run()` and `resume()` call copies the whole list, so its cost grows with the list.

```python
import asyncio

import grafo
from grafo import Node, Pause, TreeExecutor

APPROVED = {"ok": False}


@grafo.task("whole_run_step")
async def whole_run_step(name: str) -> str:
    return name


@grafo.task("whole_run_gate")
async def whole_run_gate() -> str:
    if not APPROVED["ok"]:
        raise Pause()
    return "gate"


async def main() -> None:
    first = Node(whole_run_step, kwargs={"name": "first"}, uuid="first")
    gate = Node(whole_run_gate, uuid="gate")
    await first.connect(gate)
    ex = TreeExecutor(roots=[first])

    results = await ex.run()
    print([node.uuid for node in results])  # -> ['first']

    restored = TreeExecutor.restore(ex.snapshot())
    print([node.uuid for node in restored.results])  # -> ['first']

    APPROVED["ok"] = True
    results = await restored.resume()
    print([node.uuid for node in results])  # -> ['first', 'gate']
    print([node.uuid for node in restored.results])  # -> ['first', 'gate']


asyncio.run(main())
```

### What `restore()` can rebuild

A saved run keeps only the **last** run of each node: its last output, and for a yielding node, the items of its last run. `restore()` walks the event log in order and adds:

- for a normal node, the restored `Node` at each `node_finished` event;
- for a yielding node, one `Chunk` per item of its last run, at the event that ended that run (`node_finished`, `node_failed`, or the `pause_requested` event of its `Pause`).

So the rebuilt list matches the live list, except here:

- A normal node that ran more than once (for example in a cycle) appears once per `node_finished` event, as the same `Node` showing its latest output. A live list does the same: it holds the same `Node` object once per run.
- A yielding node that ran more than once: only the chunks of its last run come back. The chunks of its earlier runs (for example a run that failed after some items) are lost.
- A node that finished and then left the tree (for example a hook disconnected it, so no root reaches it) is not saved by `snapshot()`. Its results are missing from the rebuilt list, although its `node_finished` events stay in the log.
- The chunks of a yielding node go in one block at the event that ended its run, so their order next to other nodes' results made at the same time can differ from the live list. When no event ended that run (a crash save, or a `Pause` raised while the run was already pausing), they go at the end of the list.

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
- Each call gets a full snapshot of the whole tree and the whole event log, so its cost grows with the size of the tree. For 1000 nodes, the saves take about 5 seconds in total. For a big tree, save less often in your function: for example only when `state.status` is `paused`, `failed` or `completed`, or on every Nth call.
- If the function raises, the error goes into `ex.errors` (with no node), a `checkpoint_failed` event is added to the log, and the run fails, as for a node error. The same happens when the snapshot itself cannot be taken. See [Hooks and Checkpoints](#hooks-and-checkpoints).
- When `on_checkpoint` is set, `run()`, `yielding()` and `resume()` call `validate()` first. A tree that cannot be saved fails with `ValidationError` before any node starts.
- The checkpoint uses the executor's codec: `TreeExecutor(..., codec=...)`. Without one, a tree whose values are not JSON fails `validate()`. See [The codec](#the-codec).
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

## Hooks and Checkpoints

Hooks are saved by their registered name, with their kwargs, like tasks. Three things matter when hooks change the tree of a run that you save.

**A node saved while it runs runs again, with its hooks.** A checkpoint or snapshot taken while a node runs saves that node as `ready`. After a restore, `resume()` runs it again from its start, so its `on_before_run` hook runs again, and its `on_after_run` hook too if the save was taken inside it. Write hooks that are safe to run twice:

- `connect()` of a node that is already a child does nothing: no second edge, and `on_connect` does not run again. Without `forward=`, the edge keeps its forward settings. With `forward=`, they are checked and replaced.
- `disconnect()` of a node that is not a child does nothing (it logs a warning).
- `redirect(targets)` disconnects every child and connects the targets. A target that was already a child keeps its forward settings, so the same call twice gives the same tree. See [Event Callbacks](event-callbacks.md#modifying-tree-structure-dynamically).
- Work outside the tree, such as sending a message, happens twice. Guard it yourself.

**The redirect pattern restores at every step.** In the router example of [Event Callbacks](event-callbacks.md#modifying-tree-structure-dynamically), register the tasks and the hook, and give each node a `uuid`. Then a save taken before the router ran, while it ran, after its hook redirected, or after the chosen branch ran can each be restored and resumed: the chosen branch runs once, with the router's output, and the other branch never runs. A save keeps the edges as they are at that time, so a save taken after the redirect has only the edge to the chosen branch. The branch that was dropped is still saved, because the hook's kwargs refer to it.

**Nodes that a hook creates must be registered too.** `validate()` checks the tree before the run, so it cannot see a node that a hook creates later. If the coroutine (or a hook) of that node is not registered, the next checkpoint cannot be saved. Then Grafo:

- records the `UnserializableNodeError` in `ex.errors`, with no node, and logs `Checkpoint failed: ...`;
- adds a `checkpoint_failed` event with `data={"type": ..., "message": ...}`;
- stops the tree like a node error, so the run ends `failed`.

The same happens when your `on_checkpoint` function raises: the event's `type` is then the class name of its exception, for example `OSError`. Grafo tries the save at the end of the run too, so a save that still fails then adds a second `checkpoint_failed` event.

```python
import asyncio

import grafo
from grafo import Node, RunState, TreeExecutor


@grafo.task("hook_demo_root")
async def hook_demo_root() -> str:
    return "root"


async def hook_demo_extra() -> str:  # not registered
    return "extra"


@grafo.hook("hook_demo_grow")
async def hook_demo_grow(parent: Node) -> None:
    await parent.connect(Node(hook_demo_extra, uuid="extra"))


async def save(state: RunState) -> None:
    pass


async def main() -> None:
    root = Node(hook_demo_root, uuid="root")
    root.on_after_run = (hook_demo_grow, {"parent": root})
    ex = TreeExecutor(roots=[root], on_checkpoint=save)
    await ex.run()  # validate() passes: the node "extra" does not exist yet

    print(ex.status.value)  # -> failed
    print([event.type for event in ex.events])
    # -> ['run_started', 'node_started', 'node_finished', 'checkpoint_failed', 'failed', 'checkpoint_failed']
    failed = next(event for event in ex.events if event.type == "checkpoint_failed")
    print(failed.data["type"])  # -> UnserializableNodeError
    print(failed.data["message"])
    # -> Cannot save node 'extra', coroutine: hook_demo_extra is not registered in the task registry; register it with @grafo.task.


asyncio.run(main())
```

## The Saved JSON

This is `ex.snapshot().to_dict()` for a two-node run that paused at its second node, `approve`, which raised `Pause`. The `runtime` values differ on each run.

```json
{
  "schema": "grafo.run/1",
  "run_id": "order-A-1",
  "description": "Order A-1",
  "status": "paused",
  "saved_at": "2026-12-16T09:00:07Z",
  "roots": [
    "quote"
  ],
  "nodes": {
    "quote": {
      "task": "quote",
      "status": "done",
      "runs": 1,
      "level": 0,
      "timeout": 60.0,
      "kwargs": {
        "order_id": "A-1"
      },
      "output": 120,
      "runtime": 0.0012,
      "hooks": {}
    },
    "approve": {
      "task": "approve",
      "status": "ready",
      "runs": 1,
      "level": 1,
      "timeout": 60.0,
      "kwargs": {
        "order_id": "A-1",
        "total": 120
      },
      "output": null,
      "runtime": 0.0001,
      "hooks": {
        "on_before_run": {
          "hook": "notify",
          "kwargs": {
            "channel": "sales"
          }
        }
      }
    }
  },
  "edges": [
    {
      "from": "quote",
      "to": "approve",
      "forward": "total",
      "on_before_forward": null
    }
  ],
  "errors": [],
  "events": [
    {
      "seq": 1,
      "at": "2026-12-16T09:00:01Z",
      "type": "run_started",
      "node": null,
      "data": null
    },
    {
      "seq": 2,
      "at": "2026-12-16T09:00:02Z",
      "type": "node_started",
      "node": "quote",
      "data": null
    },
    {
      "seq": 3,
      "at": "2026-12-16T09:00:03Z",
      "type": "node_finished",
      "node": "quote",
      "data": {
        "runtime": 0.0012
      }
    },
    {
      "seq": 4,
      "at": "2026-12-16T09:00:04Z",
      "type": "node_started",
      "node": "approve",
      "data": null
    },
    {
      "seq": 5,
      "at": "2026-12-16T09:00:05Z",
      "type": "pause_requested",
      "node": null,
      "data": {
        "by": "approve"
      }
    },
    {
      "seq": 6,
      "at": "2026-12-16T09:00:06Z",
      "type": "paused",
      "node": null,
      "data": null
    }
  ]
}
```

- `schema` is always `"grafo.run/1"`.
- `nodes` maps each uuid to its task name, status, run count, level, timeout, kwargs, output, runtime and hooks.
- `edges` lists each parent → child link, with the `forward` parameter and the `on_before_forward` hook.
- `{"$node": "<uuid>"}` stands for a reference to a `Node`. `{"$codec": ...}` holds a value that the codec encoded.
- `{"$output_of": "<uuid>"}` stands for `lambda: node.output`, and `{"$lambda": {"reads": [...]}}` for a lambda that read outputs that were not final. See [Lambdas in a saved run](#lambdas-in-a-saved-run).
- A dict whose only key is `$node`, `$codec`, `$output_of` or `$lambda` is reserved: a save refuses such a dict in your own data. Grafo 0.4.0 did not reserve `$output_of` and `$lambda`, so a 0.4.0 save that holds such a dict in your data now restores it as a reference or a marker (or fails to decode it), although the schema is still `grafo.run/1`.
- All times are UTC ISO 8601 strings that end in `Z`.

## The Event Log and `summary()`

`ex.events` (and `state.events`) is the run's **event log**: an append-only list. Each event has `seq` (1, 2, 3, ...), `at` (a UTC time), `type`, `node` (a uuid, or `None` for run events) and `data`. See [events](../api-reference/executor.md#events) for the full rules.

| `type` | `data` |
|---|---|
| `run_started` | `None` |
| `node_started` | `None` |
| `node_finished` | `{"runtime": float}` |
| `node_failed` | `{"type": str, "message": str}` |
| `checkpoint_failed` | `{"type": str, "message": str}` (see [Hooks and Checkpoints](#hooks-and-checkpoints)) |
| `pause_requested` | `{"by": "host"}` or `{"by": <node uuid>}` |
| `paused` | `None` |
| `resumed` | `None` |
| `completed`, `failed`, `cancelled` | `None` |

The log is saved with the run, survives `restore()`, and grows across resumes. Each attempt of a node has its own `node_started` event, followed by `node_finished` or `node_failed`.

`state.summary(now=None)` computes run statistics from the event log only. Grafo has no other stats API. A pause or a run that is still open counts up to `now` (the current UTC time by default); a naive `now` raises `ValueError`.

```python
import asyncio
from datetime import datetime, timedelta, timezone

import grafo
from grafo import Node, Pause, TreeExecutor


class TickClock:
    """A test clock: each reading is one minute after the last."""

    def __init__(self) -> None:
        self.now = datetime(2026, 12, 16, 9, 0, tzinfo=timezone.utc)

    def __call__(self) -> datetime:
        self.now += timedelta(minutes=1)
        return self.now


GATE = {"open": False}


@grafo.task("summary_demo_gate")
async def summary_demo_gate() -> str:
    if not GATE["open"]:
        raise Pause()
    return "open"


async def main() -> None:
    ex = TreeExecutor(roots=[Node(summary_demo_gate, uuid="gate")], clock=TickClock())
    await ex.run()
    GATE["open"] = True
    await ex.resume()

    print([event.type for event in ex.events])
    # -> ['run_started', 'node_started', 'pause_requested', 'paused', 'resumed', 'node_started', 'node_finished', 'completed']

    summary = ex.snapshot().summary()
    print(summary["status"], summary["started_at"])  # -> completed 2026-12-16T09:01:00Z
    print(summary["pauses"])
    # -> [{'paused_at': '2026-12-16T09:04:00Z', 'resumed_at': '2026-12-16T09:05:00Z', 'by': 'gate'}]
    print(summary["running_seconds"], summary["paused_seconds"])  # -> 360.0 60.0
    print(summary["nodes"]["gate"]["runs"])  # -> 2
    print(summary["counts"])
    # -> {'pending': 0, 'ready': 0, 'running': 0, 'done': 1, 'failed': 0}


asyncio.run(main())
```

`summary()` returns:

- `status` and `started_at`;
- `pauses`: one entry per pause, with `paused_at`, `resumed_at` (`None` while still paused) and `by`;
- `running_seconds` and `paused_seconds`;
- `nodes`: per node, `runs`, `runtime` (the sum of its finished runs), `last_started_at` and `last_finished_at`;
- `counts`: how many nodes are in each node status.

## Check a Tree with `validate()`

`ex.validate(codec=None)` checks the tree before any node runs. It raises one `ValidationError` whose `.problems` lists every problem it found:

- a coroutine or hook that is not registered;
- a kwarg (or a hook kwarg) that cannot be encoded, including a lambda that raises or returns a function. A lambda that reads an output that is not final is not a problem: it is saved as a marker (see [Lambdas in a saved run](#lambdas-in-a-saved-run));
- a forward target that would fail: the child already has a kwarg of that name, or its coroutine has no such parameter.

```python
import asyncio

import grafo
from grafo import Node, TreeExecutor, ValidationError


async def validate_demo_unregistered() -> int:
    return 1


@grafo.task("validate_demo_sink")
async def validate_demo_sink(value: int, extra: object = None) -> int:
    return value


async def main() -> None:
    root = Node(validate_demo_unregistered, uuid="root")
    sink = Node(validate_demo_sink, kwargs={"extra": {1, 2}}, uuid="sink")
    await root.connect(sink, forward="value")
    sink.kwargs["value"] = 5  # now the forward would override this kwarg

    try:
        TreeExecutor(roots=[root]).validate()
    except ValidationError as error:
        print([(type(p).__name__, p.node, p.slot) for p in error.problems])
        # -> [('UnserializableNodeError', 'root', 'coroutine'), ('ForwardingOverrideError', 'root', "forward['sink']"), ('UnserializableValueError', 'sink', 'kwargs')]


asyncio.run(main())
```

`validate()` checks the tree as it is now. It cannot see:

- outputs that the nodes have not produced yet;
- nodes that hooks create or connect later (an unregistered one fails the next checkpoint; see [Hooks and Checkpoints](#hooks-and-checkpoints));
- `Node.AUTO` forwarding that only resolves at run time.

Those still fail the run when they happen. Grafo has no dry-run mode: to test a flow, run it with fake coroutines.

## The Clock and the Codec

### The clock

`TreeExecutor(clock=...)` takes a function with no arguments that returns an aware `datetime`. The default is `datetime.now(timezone.utc)`. Grafo stores every time in UTC; to show times in another zone, convert them yourself. `restore()` takes the same `clock=`.

A clock that returns a naive `datetime` raises `ValueError`, and one that returns something else raises `TypeError`, when the executor reads it. Use a fixed clock to make times stable in tests:

```python
import asyncio
from datetime import datetime, timezone

import grafo
from grafo import Node, TreeExecutor

FIXED = datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc)


@grafo.task("clock_demo_task")
async def clock_demo_task() -> str:
    return "ok"


async def main() -> None:
    ex = TreeExecutor(roots=[Node(clock_demo_task, uuid="task")], clock=lambda: FIXED)
    await ex.run()
    print(ex.events[0].at.isoformat())  # -> 2026-12-16T12:00:00+00:00

    naive = TreeExecutor(
        roots=[Node(clock_demo_task, uuid="task")],
        clock=lambda: datetime(2026, 12, 16, 12, 0),
    )
    try:
        await naive.run()
    except ValueError as error:
        print(type(error).__name__)  # -> ValueError


asyncio.run(main())
```

### The codec

Grafo saves JSON values as they are: `None`, `bool`, `int`, `str`, finite `float`, lists, tuples (saved as lists) and dicts with `str` keys. Any other value needs a **codec**: an object with `encode(value)`, which returns JSON data, and `decode(data)`, which returns the value. `grafo.Codec` is the protocol it follows. Pass the codec to `snapshot(codec)`, `validate(codec)` and `restore(state, codec=...)`. Grafo saves the encoded value as `{"$codec": ...}`.

```python
import asyncio
import json
from decimal import Decimal

import grafo
from grafo import Codec, Node, RunState, TreeExecutor


class DecimalCodec:
    def encode(self, value: object) -> object:
        if isinstance(value, Decimal):
            return str(value)
        raise TypeError(f"cannot encode {type(value).__name__}")

    def decode(self, data: object) -> object:
        return Decimal(data)


@grafo.task("codec_demo_total")
async def codec_demo_total(price: Decimal, quantity: int) -> Decimal:
    return price * quantity


async def main() -> None:
    codec: Codec = DecimalCodec()
    node = Node(
        codec_demo_total,
        kwargs={"price": Decimal("19.99"), "quantity": 3},
        uuid="total",
    )
    ex = TreeExecutor(roots=[node])
    ex.validate(codec)  # no problem with the codec
    await ex.run()

    data = ex.snapshot(codec).to_dict()
    print(data["nodes"]["total"]["kwargs"])
    # -> {'price': {'$codec': '19.99'}, 'quantity': 3}
    print(data["nodes"]["total"]["output"])  # -> {'$codec': '59.97'}

    state = RunState.from_dict(json.loads(json.dumps(data)))
    restored = TreeExecutor.restore(state, codec=codec)
    print(repr(restored.roots[0].output))  # -> Decimal('59.97')


asyncio.run(main())
```

You can also give the codec to the executor: `TreeExecutor(..., codec=codec)`. Then `snapshot()` and `validate()` use it when you pass no codec, and so do the saves of `on_checkpoint` and the `validate()` that `run()`, `yielding()` and `resume()` call first. `restore(state, codec=...)` gives the codec to the new executor in the same way. A tree with values that are not JSON needs this to use `on_checkpoint`:

```python
import asyncio
import json
from decimal import Decimal

import grafo
from grafo import Node, RunState, TreeExecutor


class PriceCodec:
    def encode(self, value: object) -> object:
        if isinstance(value, Decimal):
            return str(value)
        raise TypeError(f"cannot encode {type(value).__name__}")

    def decode(self, data: object) -> object:
        return Decimal(data)


@grafo.task("codec_checkpoint_total")
async def codec_checkpoint_total(price: Decimal, quantity: int) -> Decimal:
    return price * quantity


STORE: dict[str, str] = {}


async def save(state: RunState) -> None:
    STORE[state.run_id] = json.dumps(state.to_dict())


async def main() -> None:
    node = Node(
        codec_checkpoint_total,
        kwargs={"price": Decimal("19.99"), "quantity": 3},
        uuid="total",
    )
    ex = TreeExecutor(
        uuid="prices", roots=[node], on_checkpoint=save, codec=PriceCodec()
    )
    await ex.run()
    print(ex.status.value)  # -> completed

    data = json.loads(STORE["prices"])
    print(data["nodes"]["total"]["output"])  # -> {'$codec': '59.97'}

    restored = TreeExecutor.restore(
        RunState.from_dict(data), codec=PriceCodec(), on_checkpoint=save
    )
    print(repr(restored.roots[0].output))  # -> Decimal('59.97')


asyncio.run(main())
```

## Failures and Atomic Nodes

### A failure does not raise

`run()`, `yielding()` and `resume()` return normally when a node fails. Always check `ex.status` after they return, and read `ex.errors` for the errors (see [Error Handling](error-handling.md)).

### One failure stops the whole tree

When one node fails:

- No new node starts, in **any** branch. Branches that do not depend on the failed node stop too.
- Nodes that are already running finish. They are not cancelled, and their outputs are kept.
- Several nodes can fail in one run.
- There is no per-branch isolation and no `fail_fast` flag.
- A failure wins over a pause that was requested earlier: the run ends `failed`.

`resume()` after a failure runs every failed node again, then goes on with the rest of the tree.

```python
import asyncio

import grafo
from grafo import Node, RunStatus, TreeExecutor

ATTEMPTS = {"count": 0}


@grafo.task("failure_demo_flaky")
async def failure_demo_flaky() -> str:
    ATTEMPTS["count"] += 1
    await asyncio.sleep(0.01)
    if ATTEMPTS["count"] == 1:
        raise ConnectionError("service down")
    return "ok"


@grafo.task("failure_demo_slow")
async def failure_demo_slow() -> str:
    await asyncio.sleep(0.05)
    return "slow"


@grafo.task("failure_demo_after_slow")
async def failure_demo_after_slow() -> str:
    return "after slow"


async def main() -> None:
    flaky = Node(failure_demo_flaky, uuid="flaky")
    slow = Node(failure_demo_slow, uuid="slow")
    after_slow = Node(failure_demo_after_slow, uuid="after_slow")
    await slow.connect(after_slow)
    ex = TreeExecutor(roots=[flaky, slow])

    await ex.run()  # does not raise
    if ex.status is RunStatus.FAILED:
        print([repr(error) for error in ex.errors])
        # -> ["ConnectionError('service down')"]
    print(slow.status.value, after_slow.status.value)  # -> done pending

    await ex.resume()
    print(ex.status.value)  # -> completed
    attempts = [event.type for event in ex.events if event.node == "flaky"]
    print(attempts)
    # -> ['node_started', 'node_failed', 'node_started', 'node_finished']


asyncio.run(main())
```

### Errors outside node code also stop the tree

These stop the tree and fail the run in the same way as an error inside a node:

- an error in an `on_before_run`, `on_after_run` or `on_before_forward` hook;
- a forwarding error (`ForwardingOverrideError`, `ForwardingParameterError`);
- a type check that fails (`MismatchChunkType`);
- an `on_checkpoint` function that raises;
- a clock that fails during the run.

### A node cannot catch its own timeout

Each node has a `timeout` (60 seconds by default). The timeout wraps the coroutine from the outside and cancels it. A `try`/`except` inside the node never sees the timeout, so the node fails and the tree stops:

```python
import asyncio

import grafo
from grafo import Node, TreeExecutor


@grafo.task("timeout_demo_too_late")
async def timeout_demo_too_late() -> str:
    try:
        await asyncio.sleep(1)
        return "done"
    except Exception:  # never runs: the timeout cancels the node from outside
        return "fallback"


async def main() -> None:
    node = Node(timeout_demo_too_late, uuid="too_late", timeout=0.05)
    ex = TreeExecutor(roots=[node])
    await ex.run()
    print(ex.status.value)  # -> failed
    print(type(ex.errors[0]).__name__)  # -> TimeoutError


asyncio.run(main())
```

A node that must survive a slow call passes `timeout=None` and applies its own timeout inside. Grafo then logs a warning that no timeout is applied; that is expected. Use `asyncio.wait_for(...)` inside the coroutine and catch `asyncio.TimeoutError`. This works on every supported Python version (3.10 and later). On Python 3.11 and later you can also use `async with asyncio.timeout(...)`. Do not catch the built-in `TimeoutError` on Python 3.10: there, `asyncio.TimeoutError` is a different class, so `except TimeoutError` misses it.

```python
import asyncio

import grafo
from grafo import Node, TreeExecutor


async def slow_price_service(sku: str) -> float:
    await asyncio.sleep(1)
    return 9.99


@grafo.task("timeout_demo_price")
async def timeout_demo_price(sku: str) -> float:
    try:
        return await asyncio.wait_for(slow_price_service(sku), timeout=0.05)
    except asyncio.TimeoutError:
        return 0.0  # an expected problem: use a fallback value


async def main() -> None:
    node = Node(timeout_demo_price, kwargs={"sku": "A-1"}, uuid="price", timeout=None)
    ex = TreeExecutor(roots=[node])
    await ex.run()
    print(ex.status.value, node.output)  # -> completed 0.0


asyncio.run(main())
```

### Design atomic nodes

Any node can run more than once: after a failure, after a crash, or after it raised `Pause`. Write each node so that this is safe:

1. **One unit of work per node.** An **atomic node** does one unit of work that either completes fully or can safely run again. A node that can safely run again is **idempotent**: running it twice has the same effect as running it once. For example, write a row by its key (an upsert) instead of appending a new row.
2. **Handle expected errors inside the node.** Retry, or return a fallback value, so an expected problem does not stop the tree. Let only unexpected errors escape.
3. **Expect a failed or interrupted node to run again on resume, from its start.** Use the event log to see each attempt and its error.

```python
import asyncio

import grafo
from grafo import Node, TreeExecutor

ROWS: dict[str, dict] = {}  # stands for a database table
CALLS = {"count": 0}


@grafo.task("atomic_demo_save")
async def atomic_demo_save(order_id: str, total: int) -> str:
    ROWS[order_id] = {"total": total}  # an upsert: safe to run twice
    CALLS["count"] += 1
    if CALLS["count"] == 1:
        raise RuntimeError("lost the connection after the write")
    return order_id


async def main() -> None:
    node = Node(atomic_demo_save, kwargs={"order_id": "A-1", "total": 40}, uuid="save")
    ex = TreeExecutor(roots=[node])
    await ex.run()
    print(ex.status.value)  # -> failed
    await ex.resume()
    print(ex.status.value, len(ROWS))  # -> completed 1

    failed = [event.data for event in ex.events if event.type == "node_failed"]
    print(failed)
    # -> [{'type': 'RuntimeError', 'message': 'lost the connection after the write'}]


asyncio.run(main())
```

## Checkpoint to a File and Restore in a New Process

This is a complete program, [`examples/checkpoint_restore.py`](https://github.com/paulomtts/grafo/blob/main/examples/checkpoint_restore.py). The test suite runs it as two separate processes (`tests/test_examples.py`), so the code and the output below are checked on every change.

- **First process (`start`).** It builds a small tree, runs it with an `on_checkpoint` hook that writes every snapshot to a JSON file, and pauses the tree after the first node finishes, as if the host were shutting down.
- **Second process (`resume`).** It has nothing in memory. It loads the JSON file, restores the executor, and resumes the run to the end. It keeps saving to the same file.

<!-- fmt: off -->
```python
--8<-- "examples/checkpoint_restore.py"
```
<!-- fmt: on -->

Run it:

```console
$ python examples/checkpoint_restore.py start run.json
first process: run is paused, saved to run.json
  count   pending  output=None
  load    done     output=[40, 25, 10]
  report  pending  output=None
  total   pending  output=None

$ python examples/checkpoint_restore.py resume run.json
second process: restored a paused run
second process: run is completed
  count   done     output=3
  load    done     output=[40, 25, 10]
  report  done     output='3 orders, total 75'
  total   done     output=75
  node counts: {'pending': 0, 'ready': 0, 'running': 0, 'done': 4, 'failed': 0}
```

`total` and `count` show `pending` in the first process because they were never queued. `resume()` works out which nodes can run from the saved graph and event log, so it starts them both. The saved file keeps one event log across both processes: it holds one `paused` and one `resumed` event.

Grafo also logs a warning, "Node total has no expected type", for each restored node. The next table explains why.

### What survives a restore

| Part of the run | After `restore()` |
|---|---|
| Nodes, edges and forward targets | Kept, including edges that hooks added or removed while the tree ran. |
| Node status, run count, level, timeout and runtime | Kept. A node that was `running` comes back as `ready`. |
| Node results (`output`, `aggregated_output`) and kwargs, including forwarded inputs | Kept, as JSON or through your codec. |
| A `Node` inside kwargs or hook kwargs | Kept as a reference, and turned back into the restored node. |
| A lambda (or plain function) in kwargs, hook kwargs or `on_before_forward` kwargs | Not kept as a function. It is called at every save. `lambda: a.output` (the exact output of one node of the tree) is kept as a reference and reads the output again after a restore. A lambda whose reads are all final outputs keeps its value. A lambda that read an output that was not final (the node had not finished, or is on a cycle) is kept as a marker, which `restore()` refuses in a node that can run again; in a cycle only the exact form survives. Reads of anything other than `output` and `aggregated_output` are not tracked. See [Lambdas in a saved run](#lambdas-in-a-saved-run). |
| Values with no JSON form (datetimes, your own classes) | Kept only with a codec. Without one, `snapshot()` raises `UnserializableValueError`. |
| Hooks (`on_connect`, `on_disconnect`, `on_before_run`, `on_after_run`, `on_before_forward`) | Kept by registered name (explicit or automatic), with their kwargs. Unregistered hooks cannot be saved. |
| Run status, run id, description, event log and `summary()` | Kept. The log keeps growing after `resume()`. |
| Errors | Kept as `RestoredError` (original class name, message, traceback). The exception object itself is gone. |
| Coroutines that were running (the asyncio tasks) | Not kept. Python cannot save a coroutine halfway, so the node runs again from its start. A yielding node also starts over. |
| The queue, workers and locks | Not kept. `resume()` builds new ones and finds the ready nodes from the graph and the log. |
| `on_checkpoint`, `clock`, `codec` and `auto_register` | Not kept. Pass them to `restore()` again (`auto_register_from` turns `auto_register` on); the restored executor then uses them. |
| The node type parameter (`Node[int]`) | Not kept. Restored nodes do no type validation, and Grafo logs a warning for each. |

### Failure messages

| Error | Example message |
|---|---|
| `UnserializableNodeError` from `snapshot()` | `Cannot save node 'plain', coroutine: plain is not registered in the task registry; register it with @grafo.task.` |
| `UnserializableNodeError` from `snapshot()` with `auto_register`, for a function with no automatic name | `Cannot save node 'a', coroutine: greet cannot get an automatic name: it is defined in __main__, which is a different module in another process. Register it by name with @grafo.task('name') or grafo.TaskRegistry.register('name', fn).` |
| `UnserializableNodeError` from `snapshot()` with `auto_register`, for a name clash | `Cannot save node 'a', coroutine: cannot register fetch_orders under its automatic name 'shop.jobs.fetch_orders': the task registry already holds another function, other_fetch, under that name. Register it by name with @grafo.task('name') or grafo.TaskRegistry.register('name', fn).` |
| `UnserializableValueError` from `snapshot()` | `Cannot save node 'dated', kwargs: Cannot encode value at $['when']: type 'datetime' is not JSON; a codec is needed to save it.` |
| `UnserializableValueError` from `snapshot()`, for a lambda that raised without reading an unfinished node | `Cannot save node 'b', kwargs: Cannot encode value at $['value']: the lambda raised ZeroDivisionError: division by zero` |
| `PendingLambdaError` from `restore()`, for a lambda saved before the output it read was final | `Cannot restore node 'b', kwargs: the lambda at $['value'] read node(s) 'a' while the value could still change (they had not finished, or a cycle runs them or this node again), so it cannot be rebuilt from this save. Forward the value with connect(..., forward=...), use the exact form lambda: other.output, or restore a save taken after 'a' finished.` |
| `PendingLambdaError` from `run()`, `yielding()` or `resume()` on a restored run that still holds a placeholder | `Cannot run node 'b', kwargs: the lambda at $['value'] read node(s) 'a' while the value could still change (...)` |
| A `checkpoint_failed` event (nothing is raised; the run ends `failed`) | `data={"type": "UnserializableNodeError", "message": "Cannot save node 'extra', coroutine: hook_demo_extra is not registered in the task registry; register it with @grafo.task."}` |
| `ValidationError` from `validate()`, or from `run()`, `yielding()` and `resume()` when `on_checkpoint` is set | `Run 'orders-report' is not valid: 2 problem(s) found.` followed by one line per problem. No node runs. |
| `UnsupportedSchemaError` from `RunState.from_dict()` | `Unsupported run schema 'grafo.run/2'; expected 'grafo.run/1'.` |
| `UnregisteredTaskError` from `restore()` | `Cannot restore node 'ok', coroutine: 'gone' is not registered in the task registry` (with `auto_register_from`, followed by `and no function in the given modules has that automatic name`) |
| `RunStatusError` from `resume()` | `Cannot resume run 'orders-report': its status is 'completed'; only 'failed' and 'paused' runs can be resumed.` |
| `RunStatusError` from `run()` or `yielding()` on a paused, pausing or running run | `Cannot call run() on run 'orders-report': its status is 'paused'; call resume() to go on from where it stopped.` |

## A Full Example

This sample puts the pieces together in one script, with the two "processes" as two functions. The first runs the tree and saves each checkpoint as JSON, and a node pauses the run to wait for approval. The second restores the run from the saved JSON into a new executor, resumes it, and reads the result and the run statistics.

```python
import asyncio
import json
from datetime import datetime, timedelta, timezone

import grafo
from grafo import Node, Pause, RunState, RunStatus, TreeExecutor

STORE: dict[str, str] = {}  # stands for a file or a database
APPROVALS: set[str] = set()  # stands for an approval system


class TickClock:
    """A test clock: each reading is one second after the last."""

    def __init__(self) -> None:
        self.now = datetime(2026, 12, 16, 9, 0, tzinfo=timezone.utc)

    def __call__(self) -> datetime:
        self.now += timedelta(seconds=1)
        return self.now


@grafo.task("full_demo_quote")
async def full_demo_quote(order_id: str) -> int:
    return 120


@grafo.task("full_demo_approve")
async def full_demo_approve(order_id: str, total: int) -> int:
    if order_id not in APPROVALS:
        raise Pause()  # wait for a person; runs again on resume
    return total


@grafo.task("full_demo_invoice")
async def full_demo_invoice(order_id: str, total: int) -> str:
    return f"invoice {order_id}: {total}"


async def save(state: RunState) -> None:
    STORE[state.run_id] = json.dumps(state.to_dict())


async def build_tree(order_id: str) -> Node:
    quote = Node(full_demo_quote, kwargs={"order_id": order_id}, uuid="quote")
    approve = Node(full_demo_approve, kwargs={"order_id": order_id}, uuid="approve")
    invoice = Node(full_demo_invoice, kwargs={"order_id": order_id}, uuid="invoice")
    await quote.connect(approve, forward="total")
    await approve.connect(invoice, forward="total")
    return quote


async def first_process() -> None:
    root = await build_tree("A-1")
    ex = TreeExecutor(
        uuid="order-A-1", roots=[root], clock=TickClock(), on_checkpoint=save
    )
    await ex.run()
    print(ex.status.value)  # -> paused


async def second_process() -> None:
    APPROVALS.add("A-1")  # a person approved the order
    state = RunState.from_dict(json.loads(STORE["order-A-1"]))
    ex = TreeExecutor.restore(state, clock=TickClock(), on_checkpoint=save)
    results = await ex.resume()

    if ex.status is not RunStatus.COMPLETED:
        print("run did not complete:", ex.status.value, ex.errors)
        return
    print(results[-1].output)  # -> invoice A-1: 120

    summary = RunState.from_dict(json.loads(STORE["order-A-1"])).summary()
    print(summary["nodes"]["approve"]["runs"])  # -> 2
    print(len(summary["pauses"]), summary["pauses"][0]["by"])  # -> 1 approve
    print(summary["counts"]["done"])  # -> 3


async def main() -> None:
    await first_process()
    await second_process()


asyncio.run(main())
```

## See Also

- [TreeExecutor reference](../api-reference/executor.md): [pause](../api-reference/executor.md#pause), [status](../api-reference/executor.md#status) and [events](../api-reference/executor.md#events)
- [Error Handling](error-handling.md)
