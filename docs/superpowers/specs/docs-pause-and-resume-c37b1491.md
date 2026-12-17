# Spec: Pause and Resume user guide

- **Card:** c37b1491 — "docs: pause-and-resume user guide"
- **Parent card:** 18729acf (milestone e0ae835d, "Durable runs: pause, resume
  and serializable runs")
- **Builds on (done on this branch):** every feature card of the milestone —
  a3d85321 (`@task` / `@hook` registries), 0ca09f7d (value encoding and
  `Codec`), 6435e02b (`RunState`, `summary()`), 7134fe25 (event log),
  25837feb (clock), d05b2713 (`snapshot()`), aac08319 (`restore()`),
  75f62d6f (`resume()` and derived readiness), 154e564e (`pause()`),
  e62ad122 (`raise Pause`), f2807659 (`on_checkpoint`), 2b0cecf5
  (`validate()`).
- **Date:** 2026-12-16
- **Kind:** documentation only. One new Markdown page and one `mkdocs.yml`
  nav line. No change to `grafo/`, tests, `pyproject.toml` or other docs.

## Sources and inherited constraints

There is no parent spec file in the repository. The parent design is the
owner's design page "Grafo durable runs" (Draft 12, 2026-12-16,
`https://claude.ai/artifact/JSsHDZZ8FP4Jr6CfanEY86`). Design page line numbers
refer to the saved HTML copy of Draft 12 with 544 lines (`wc -l`), the same
copy the sibling specs cite (for example
`feat-raise-pause-from-a-e62ad122.md` lines 17-23). Code line numbers refer to
this branch at commit 41bd573.

| # | Constraint | Source |
|---|---|---|
| C1 | The page is `docs/user-guide/pause-and-resume.md`, written after the build. It covers D18 and D19: atomic nodes, nodes that are safe to run twice, the timeout rule, errors outside node code, and checking `ex.status`. | Files table, Docs row (line 451); not-drawn list "User guide pages" deferred until after the build (line 267) |
| C2 | The guide tells developers to give each node one unit of work that either completes fully or can safely run again; to handle expected errors inside the node; and to expect a failed or interrupted node to run again on resume, using the event log to see each attempt and its error. | **D19** (lines 229-233) |
| C3 | The guide shows how to check `ex.status` after `run()`, because a failure does not raise. | **D19** (line 235); `grafo/executor.py` worker `except Exception` branch (~965-980) |
| C4 | One node failure stops the whole tree: no new node starts in any branch, running nodes finish (not cancelled), there is no branch isolation and no `fail_fast` flag. Several nodes can fail in one run; `resume()` runs all of them again. | **D18** (lines 223, 227) |
| C5 | A node cannot catch its own timeout, because the timeout wraps the coroutine from outside. A node that must survive slowness passes `timeout=None` and applies its own timeout inside. | **D18** (line 225); `grafo/components.py:363-368` (`_run_coroutine_with_timeout`) |
| C6 | Errors outside the node's code also stop the tree: hooks (`on_before_run`, `on_after_run`, `on_before_forward`), forwarding errors and type checks (`MismatchChunkType`). | **D18** (line 226) |
| C7 | Coroutines and hooks are saved by name: `@grafo.task("name")`, `@grafo.hook("name")`. A name no longer registered makes `restore()` raise `UnregisteredTaskError`. | **D2** (line 208); **D9** (line 215) |
| C8 | Two ways to pause: `ex.pause()` from anyone holding the executor, or `raise Pause()` in a node. A node that raises `Pause` is not done and runs again on resume; a node that should finish first and then pause uses a hook that calls `ex.pause()`. | **D10** (line 216); **D13** (line 219); card B (lines 384-395) |
| C9 | Grafo pauses only between nodes; waiting for a person, a timer or a callback is the host's job. Grafo ships no storage backend: the host saves the `RunState`. | **D1** (line 207); **D4** (line 210); not-drawn list (lines 264-265) |
| C10 | Values are JSON plus an optional codec; a value that cannot be saved raises an error naming the node and the key. | **D8** (line 214) |
| C11 | The clock is a callable returning an aware datetime, default `datetime.now(timezone.utc)`; times are stored in UTC; a naive datetime is an error. Display in another zone is the caller's job. | **D16** (line 221) |
| C12 | Run stats come only from the append-only event log; `state.summary()` derives pauses, running and paused time, and per-node runs and times. The executor adds no stats API. | **D15** (line 244); saved run document notes (line 414) |
| C13 | `validate()` checks, before any node runs, that every coroutine and hook is registered, every kwarg can be encoded, and every forward target is valid; it raises one error listing every problem. `run()` calls it first when `on_checkpoint` is set. There is no dry-run mode. | **D21** (lines 237-243) |
| C14 | A run can be saved at any time; a crash mid-run is recovered by restoring the last saved state; nodes that were running then run again from their start. A failed run can be resumed; finished nodes do not run again. | Host flow, Crash row (line 432); **D6** (line 212); **D7** (line 213) |
| C15 | Python >= 3.10 is supported. | `pyproject.toml:22` |

## Goal

A developer who has used Grafo's `run()` but never the durable-run API reads
one page and can: register tasks and hooks, pause a run two ways, save it as
JSON, restore it in a new process, resume it, read its stats, check a tree
before it runs, and design nodes that survive being run again. Every code
sample on the page runs as written against the code on this branch.

## Deliverables

1. **New file** `docs/user-guide/pause-and-resume.md`.
2. **One nav line** in `mkdocs.yml`, in the `User Guide:` list directly after
   `- Error Handling: user-guide/error-handling.md` (currently line 77):

   ```yaml
       - Pause and Resume: user-guide/pause-and-resume.md
   ```

Nothing else changes. In particular: no edit to `grafo/`, `tests/`,
`pyproject.toml`, `docs/api-reference/*.md` or other user-guide pages.

## Page format (observable)

Follow the existing user-guide pages (`docs/user-guide/error-handling.md`,
`event-callbacks.md`):

- F1. No front matter. First line `# Pause and Resume`, then a one- or
  two-sentence intro, then `##` sections (`###` allowed below them).
- F2. Code in fenced ` ```python ` blocks; saved JSON in ` ```json ` blocks;
  printed output, when shown, in a plain fenced block or as a `# ->` comment.
- F3. Plain, short sentences in the active voice. Define each term at first
  use (for example "checkpoint", "atomic node").
- F4. Link to the reference rather than repeat it: the `pause()`, `status` and
  `events` sections of `../api-reference/executor.md` (anchors `#pause`,
  `#status`, `#events`) and `error-handling.md`. Links must be relative and
  resolve to existing files and headings.
- F5. Every sample uses the public `grafo` imports only (names in
  `grafo/__init__.py` `__all__`), never `grafo._internal` or other private
  modules. `Codec` is imported as `from grafo import Codec`.
- F6. Every `Node(...)` in a sample that is snapshotted, checkpointed or
  restored passes an explicit `uuid=`, and the page says why: `restore()`
  matches nodes by uuid and the default uuid is random.
- F7. Task and hook names in samples are unique across the whole page (one
  sample must not re-register a name with a different function, which raises
  `ValueError`).

## Required content (observable)

The page has these sections, in this order. Headings may be worded
differently; the content in each is required.

### R1. What pausing means

- A pause stops the tree **between** nodes. No node is interrupted. Running
  nodes finish; no new node starts. (C8, C9)
- Grafo does not wait for people, timers or callbacks, and does not store
  runs. The host saves the run and decides when to resume. (C9)
- The run lifecycle as `RunStatus` values: `created`, `running`, `pausing`,
  `paused`, `completed`, `failed`, `cancelled`, and which call moves between
  them (`run()`, `pause()`/`raise Pause`, `resume()`, `stop_tree()`). A small
  text diagram or a table is enough.

### R2. Register tasks and hooks

- `@grafo.task("name")`, `@grafo.task()` / bare `@grafo.task` (name from the
  function), and the same for `@grafo.hook`. (C7)
- Every coroutine and every hook in a tree that will be saved must be
  registered; lambdas used as hook kwargs are called once at save time and
  their returned `Node` is saved as a reference.
- Registering the same function under the same name again is a no-op; a taken
  name or a second name for the same function raises `ValueError`.
- In a new process, the same modules must be imported (so the decorators run)
  before `restore()`; a missing name raises `UnregisteredTaskError`. (C7)

### R3. Pause a run

- `ex.pause()`: synchronous, idempotent, acts only while `RUNNING`; callable
  from the host (for example from another task) or from a hook that holds the
  executor. After `run()` returns, `ex.status is RunStatus.PAUSED`. (C8)
- `raise Pause()` inside a node coroutine (or a hook): the node is **not
  done**, has no output, goes back to ready, and runs again **from its start**
  on resume. Any side effect it did before raising happens again. Its children
  are not queued. The `pause_requested` event's `data["by"]` is the node uuid
  (`"host"` for `ex.pause()`). (C8)
- To finish a node and then pause, call `ex.pause()` from its `on_after_run`
  hook instead of raising `Pause`. (C8)
- A `Pause` raised from a yielding node ends its stream; chunks already sent
  stay sent.
- A pause is not an error: `ex.errors` stays empty.
- `run()` returns only the results made before the pause.

### R4. Resume a run

- `await ex.resume()` on the same executor continues a `PAUSED` or `FAILED`
  run. It returns only the results made in that call.
- Which nodes run on resume: failed nodes, nodes that started but did not
  finish, roots that never ran, and nodes whose parents finished after they
  last started. Nodes that finished are not run again.
- Calling `resume()` in any other status raises `RunStatusError` (its
  `.status` names the status). The one exception is an executor that
  `restore()` built from a state saved while `running` (see R5): it can be
  resumed once.
- Errors from before the resume stay in `ex.errors`; only a new error makes
  the resumed run `FAILED`.

### R5. Save and restore across processes

- `ex.snapshot()` returns a `RunState` at any time; it appends no event; a
  running node is saved as ready. `state.to_dict()` gives plain JSON for
  `json.dumps`; `RunState.from_dict(...)` reads it back. (C14)
- `TreeExecutor.restore(state, codec=..., clock=..., on_checkpoint=...)`
  builds a new executor with the same nodes, edges (including edges hooks
  added or removed), hooks, errors, events and status; then `resume()`
  continues. Nodes are matched by uuid (F6).
- Snapshot errors: `UnserializableNodeError` (unregistered coroutine or hook)
  and `UnserializableValueError` (a value with no JSON form and no codec; its
  message names the node and key). Restore errors: `UnregisteredTaskError`,
  `UnsupportedSchemaError` (schema other than `grafo.run/1`). (C10)
- A crash save — a checkpoint taken while the run was `running` — can be
  restored and resumed **once**; the nodes that were running run again from
  their start. (C14)
- A restored error is a `RestoredError` with `error_type` and `traceback`
  (the original exception object is not kept).

### R6. Save automatically with `on_checkpoint`

- `TreeExecutor(on_checkpoint=save)` where `save` is an `async` function that
  takes a `RunState`. It is awaited after every `node_finished` and
  `node_failed` event and once when the run ends (paused, completed, failed,
  cancelled); calls never overlap; a slow save slows the tree.
- An exception from the hook is recorded in `ex.errors` (with no node) and
  fails the run like a node error.
- When `on_checkpoint` is set, `run()`, `yielding()` and `resume()` call
  `validate()` first, so an unsaveable tree fails with `ValidationError`
  before any node starts. (C13)
- The checkpoint snapshot is taken **without a codec**. A tree whose values
  need a codec cannot use `on_checkpoint`; call `ex.snapshot(codec)` yourself
  instead (for example from a hook or after `run()` returns).
  (Sibling spec `feat-on-checkpoint-hook-f2807659.md` lines 64-66.)
- `restore(..., on_checkpoint=save)` keeps saving after a restore.

### R7. The saved JSON

- One annotated (or prose-explained) `json` example of `state.to_dict()` with
  the top-level keys `schema`, `run_id`, `description`, `status`, `saved_at`,
  `roots`, `nodes`, `edges`, `errors`, `events`, and the per-node keys `task`,
  `status`, `runs`, `level`, `timeout`, `kwargs`, `output`, `runtime`,
  `hooks`.
- `{"$node": "<uuid>"}` stands for a `Node` reference; `{"$codec": ...}` for a
  value the codec encoded.
- All times are UTC ISO strings. (C11)
- The example may be shortened, but every key it shows must match what the
  code writes; the page must say it is shortened if it is.

### R8. The event log and `summary()`

- `ex.events` / `state.events`: an append-only list of events with `seq`,
  `at`, `type`, `node`, `data`. List the types: `run_started`,
  `node_started`, `node_finished` (`data.runtime`), `node_failed`
  (`data.type`, `data.message`), `pause_requested` (`data.by`), `paused`,
  `resumed`, `completed`, `failed`, `cancelled`. The log survives
  `restore()` and grows across resumes. (C12)
- Each attempt of a node is visible as its own `node_started` /
  `node_finished` or `node_failed` pair. (C2)
- `state.summary(now=None)` returns `status`, `started_at`, `pauses`
  (each with `paused_at`, `resumed_at`, `by`), `running_seconds`,
  `paused_seconds`, per-node `runs` / `runtime` / `last_started_at` /
  `last_finished_at`, and node counts by status. A naive `now` raises
  `ValueError`. (C12)

### R9. Check a tree with `validate()`

- `ex.validate(codec=None)` raises one `ValidationError` whose `.problems`
  lists every problem (unregistered coroutine or hook, unencodable kwarg,
  invalid forward target) before any node runs. (C13)
- What it cannot see: outputs not yet produced, nodes connected later by
  hooks, and `Node.AUTO` forwarding that only resolves at run time. Grafo has
  no dry-run mode; test flows with fake coroutines. (C13)

### R10. The clock and the codec

- `TreeExecutor(clock=...)`: a no-argument callable returning an aware
  `datetime`; default `datetime.now(timezone.utc)`; stored in UTC; a naive
  datetime raises `ValueError`, a non-datetime raises `TypeError` (when the
  executor reads the clock). Use case: freeze time in tests. The same
  `clock=` is accepted by `restore()`. (C11)
- A codec is any object with `encode(value) -> JSON-safe data` and
  `decode(data) -> value` (the `grafo.Codec` protocol). Pass it to
  `snapshot(codec)`, `validate(codec)` and `restore(state, codec=...)`. One
  sample uses a small codec (for example for `datetime` or `Decimal`) and
  round-trips it. (C10)

### R11. Failures and atomic nodes

This section is the core of D18/D19 and must state each point plainly.

- **A failure does not raise.** `run()`, `yielding()` and `resume()` return
  normally when a node fails. Always check `ex.status is RunStatus.FAILED`
  (and read `ex.errors`) after they return. One sample shows this. (C3)
- **One failure stops the whole tree.** No new node starts in any branch,
  including branches that do not depend on the failed node. Running nodes
  finish and are not cancelled; their outputs are kept. Several nodes can
  fail in one run. There is no per-branch isolation and no `fail_fast`
  flag. A failure wins over a pause that was requested earlier: the run ends
  `FAILED`. (C4)
- **Errors outside node code also stop the tree:** errors in
  `on_before_run`, `on_after_run` and `on_before_forward` hooks, forwarding
  errors (`ForwardingOverrideError`, `ForwardingParameterError`), type checks
  (`MismatchChunkType`), a failing `on_checkpoint`, and a bad clock. (C6)
- **A node cannot catch its own timeout.** The `timeout` (default 60 s)
  cancels the coroutine from outside, so a `try`/`except` inside the node
  never sees it, and the timeout fails the node and stops the tree. To handle
  slowness inside the node, pass `timeout=None` (Grafo logs a warning that no
  timeout is applied; this is expected) and use `async with
  asyncio.timeout(...)` inside the coroutine. On Python 3.10, which has no
  `asyncio.timeout`, use `asyncio.wait_for(...)` inside the coroutine
  instead. Catch `asyncio.TimeoutError` in both cases: on 3.10 it is not the
  built-in `TimeoutError` (they are the same class only from 3.11), so
  `except TimeoutError` would miss the 3.10 error. The sample uses
  `asyncio.wait_for(...)` with `except asyncio.TimeoutError`, which runs on
  every supported version (3.10 and later); it may mention `asyncio.timeout`
  in prose. (C5, C15)
- **Design atomic nodes** (C2):
  1. Each node does one unit of work that either completes fully or can
     safely run again (idempotent: running it twice has the same effect as
     once — for example, upsert by key rather than append).
  2. Handle expected errors inside the node (retry, fallback value) so they do
     not stop the tree; let only unexpected errors escape.
  3. Expect a failed or interrupted node — a failure, a crash, or a node that
     raised `Pause` — to run again on resume, from its start. Use the event
     log to see each attempt and its error.
- `resume()` after `FAILED` runs every failed node again, then continues.

### R12. A full example

One end-to-end sample that a reader can copy: registered tasks with explicit
uuids, an `on_checkpoint` that writes JSON (to a dict or a temp file, not a
fixed path), a pause, a restore into a **new** `TreeExecutor` from the saved
JSON, `resume()`, and a final `status` check and `summary()`. It may be
combined with earlier sections' samples if the page stays readable.

### R13. See also

Links to `../api-reference/executor.md` (pause, status, events) and
`error-handling.md`.

## Error paths the page must name

Each of these appears on the page with what triggers it:

| Error | Trigger |
|---|---|
| `ValueError` | registering a taken name, or one function under a second name; naive datetime from the clock or as `summary(now=...)` |
| `TypeError` | the clock returns a non-datetime |
| `UnregisteredTaskError` | `restore()` (or `TaskRegistry.get`) meets a name that is not registered |
| `UnserializableNodeError` | `snapshot()` meets an unregistered coroutine or hook |
| `UnserializableValueError` | `snapshot()` meets a value with no JSON form and no codec; names the node and key |
| `UnsupportedSchemaError` | `RunState.from_dict()` gets a schema other than `grafo.run/1` |
| `ValidationError` | `validate()`, or `run()`/`yielding()`/`resume()` with `on_checkpoint` set, finds problems; `.problems` lists all |
| `RunStatusError` | `resume()` called in a status other than `PAUSED` or `FAILED` (or a once-only restored crash save) |
| `RestoredError` | not raised; the type of errors in `ex.errors` after `restore()` |

## Verification ("tests")

The card states that no tests are added for docs. This is correct: the page
is prose, and the behavior it describes is already pinned by the feature
tests (`tests/test_pause.py`, `test_resume.py`, `test_checkpoint.py`,
`test_restore.py`, `test_snapshot.py`, `test_validate.py`,
`test_pause_from_node.py`, `test_run_state.py`, `test_clock.py`,
`test_event_log.py`). Adding doc-sample tests to the suite is out of scope.
Instead, the plan carries these checks, run by the implementer and not
committed:

| # | Check | Tier | Why this tier |
|---|---|---|---|
| V1 | Extract **every** ` ```python ` block from the page into a scratch file each (in the session scratchpad, never in the repo), and run each with `timeout 120 uv run python <file>` (top-level `await` wrapped by `asyncio.run(main())` in the sample itself). Each exits 0. Samples that show an error must catch it and print it, or the page must mark the block as not standalone and the check runs it with its stated setup. | Manual, scratch (not committed) | The card requires every sample to run against the built code, and the card says no tests are added to the suite. A throwaway extraction script is the cheapest proof that the page matches the code on this branch. |
| V2 | For every sample that prints output or shows a `# ->` result, the printed output matches what the page shows (for times, the page may use a frozen clock to make output stable). | Manual, scratch | Same as V1: catches samples that run but claim the wrong result (for example a wrong status or event list). |
| V3 | The JSON example's keys match `state.to_dict()` from a real run: compare the key sets of the top level and of one node. | Manual, scratch | Guards R7 against drift; a one-off comparison is enough for a doc page. |
| V4 | `mkdocs` is not installed in the dev environment (checked 2026-12-16), so check by hand that every relative link on the page names an existing file and heading, and say so in the commit or handoff. | Build (docs) | Catches a broken nav line or link. A docs build is not in the project's verification suite and its tool is not installed, so a hand check is the available tier. |
| V5 | `uv run pytest -q tests/`, `uv run ruff check .`, `uv run ruff format --check .` all pass (unchanged). | Full suite / lint | The project's gates; a docs change must not break them. Ruff does not read Markdown, so this only proves nothing else changed. |

## Out of scope

- Any change to `grafo/` code, including the timeout warning wording, a
  `codec` parameter on `TreeExecutor`, or new exports.
- New tests in `tests/`, including a doc-sample test harness.
- Edits to `docs/api-reference/executor.md` (adding `snapshot`, `restore`,
  `resume`, `validate` reference sections) or any other existing page,
  including a "See Also" back-link. Reference docs for the new methods belong
  to their own cards.
- `README.md`, changelog, version bump, release.
- Storage backends, scheduling, or waiting for external events (C9).

## Review focus for the planner

Inputs and conditions this page could get wrong that the checks above must
catch:

1. A sample that pauses with `ex.pause()` from a separate task races with a
   fast tree and finishes `COMPLETED` instead of `PAUSED`. Samples must pause
   deterministically (from a hook, from `raise Pause`, or by awaiting an
   `asyncio.Event` the node sets).
2. A sample re-registers a task name used earlier on the page with a
   different function and raises `ValueError` when blocks are run together.
3. A sample uses `asyncio.timeout` without the Python 3.10 note, or the 3.10
   alternative is shown in a way that does not actually run.
4. A sample with `on_checkpoint` uses a value that needs a codec and fails
   with `ValidationError` before any node runs.
5. A restore sample omits explicit `uuid=` or does not re-create the
   registrations, and restore fails or silently mismatches.
