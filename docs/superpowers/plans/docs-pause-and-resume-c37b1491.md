# Pause and Resume User Guide Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add the user guide page `docs/user-guide/pause-and-resume.md` (and its `mkdocs.yml` nav line) that teaches a developer who knows `run()` to register tasks and hooks, pause, save, restore, resume, read stats, validate a tree, and design nodes that survive running again, with every code sample running as written against this branch.

**Architecture:** Documentation only. The page is written in two tasks: Task 1 adds the first half (what pausing means, registration, pausing, resuming, save/restore, `on_checkpoint`) and the nav line; Task 2 appends the second half (saved JSON, event log and `summary()`, `validate()`, clock and codec, failures and atomic nodes, a full example, see also). The "tests" are throwaway scripts in the session scratchpad (never committed) that extract and run every ` ```python ` block, compare printed output with the `# -> ` comments, check the JSON keys against a real `to_dict()`, and check every relative link. The page content below was already run through these scripts on Python 3.13 and 3.10 at commit 41bd573: 20 blocks, 0 failures.

**Tech Stack:** Markdown (MkDocs Material, not installed locally), Python >= 3.10, uv, the `grafo` package on this branch (public imports only).

**Spec:** `docs/superpowers/specs/docs-pause-and-resume-c37b1491.md` (copied in full below, before the tasks).

## Global Constraints

- Documentation only: the whole branch diff is exactly `docs/user-guide/pause-and-resume.md` (new) and one line in `mkdocs.yml` (plus the spec and this plan, committed by the workflow). No edit to `grafo/`, `tests/`, `pyproject.toml`, `docs/api-reference/*.md`, other user-guide pages, `readme.md` or the changelog (spec "Deliverables", "Out of scope").
- Nav line, exactly, directly after `    - Error Handling: user-guide/error-handling.md` (line 77): `    - Pause and Resume: user-guide/pause-and-resume.md` (spec "Deliverables" 2).
- No front matter; first line `# Pause and Resume` (F1).
- Code in ` ```python ` blocks, saved JSON in a ` ```json ` block, printed output as `# -> ` comments (F2).
- Plain, short sentences, active voice; define each term at first use (F3).
- Links are relative and resolve: `../api-reference/executor.md` with anchors `#pause`, `#status`, `#events`, and `error-handling.md` (F4).
- Samples import only names in `grafo.__all__`; `Codec` as `from grafo import Codec`; never `grafo._internal` (F5).
- Every `Node(...)` in a sample passes an explicit `uuid=`; the page says why (F6).
- Task and hook names are unique across the whole page (F7).
- Python >= 3.10 (C15): every sample runs on 3.10 and on the dev interpreter.
- Never write scratch files inside the repository; the check scripts and extracted samples live in the session scratchpad only.
- Do not install `mkdocs`; link checks are done by script/hand (V4).

## Review Focus

1. **A host `ex.pause()` that races a fast tree** and ends `completed` instead of `paused`. Expected: every pause sample pauses deterministically. Pinned in Task 1 (the host sample waits on an `asyncio.Event` the node sets; the pause-by-hook and `raise Pause` samples have no timing) and in Task 2 Step 5 (the timing-based samples run 15 times with identical output).
2. **A task or hook name registered twice on the page** (raises `ValueError` when samples are run together). Expected: every name is unique. Pinned by `check_samples.py`, which fails on a duplicate `@grafo.task`/`@grafo.hook` name across all blocks (Task 1 Step 1, run in Task 1 Step 5 and Task 2 Step 4).
3. **The timeout advice does not run on Python 3.10** (`asyncio.timeout` missing; `except TimeoutError` misses `asyncio.TimeoutError`). Expected: the sample uses `asyncio.wait_for` with `except asyncio.TimeoutError` and runs on 3.10. Pinned in Task 2 Step 4 (whole page run under `--python 3.10`).
4. **An `on_checkpoint` sample whose values need a codec** fails with `ValidationError` before any node runs. Expected: every `on_checkpoint` sample uses JSON values only, and the one sample that hits `ValidationError` does so on purpose and catches it. Pinned by `check_samples.py` exit status and output comparison (Task 1 Step 5, Task 2 Step 4).
5. **A restore sample without explicit `uuid=`** (restore mismatches nodes). Expected: every `Node(...)` call has `uuid=`. Pinned by the AST check in `check_samples.py` (Task 1 Step 1).

## Notes for the implementer

- `SCRATCH` below means your session scratchpad directory (the absolute path your harness gives you). Run every command from the repository root (the worktree). Set it once per shell, for example `SCRATCH=/path/to/your/scratchpad`.
- Write the page text **exactly** as given, byte for byte, including the blank line at the end of each part. The `# -> ` comments are checked against real output; changing a sample means re-running the checks and updating the comments.
- The grafo logger writes warnings (for example "Node x has no expected type", "no timeout will be applied") and error tracebacks to **stderr**. That is expected; the checks read stdout only.
- Samples that make a node fail on purpose print an error traceback on stderr. That is expected too.
- The engineer never runs `mkdocs` (not installed).
- `ruff format` (0.17) in this repository also formats the ` ```python ` blocks inside Markdown files, so `uv run ruff format --check .` reads the new page. The page text below is already ruff-formatted (long expected outputs sit on their own `# -> ` line after the `print(...)` for that reason). Do not reflow sample code by hand. The spec's V5 remark that ruff does not read Markdown is out of date; the gate still applies.

---

## The spec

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

---

## File structure

| File | Change | Responsibility |
|---|---|---|
| `docs/user-guide/pause-and-resume.md` | Create (Task 1), append (Task 2) | The user guide page. |
| `mkdocs.yml:77` | Modify (Task 1): one line after it | Nav entry under `User Guide:`. |
| `$SCRATCH/check_samples.py` | Scratch, never committed (Task 1) | Runs every ` ```python ` block, compares stdout with `# -> ` comments, checks `uuid=` and unique names. |
| `$SCRATCH/check_json_keys.py` | Scratch, never committed (Task 2) | Compares the ` ```json ` example's keys with a real `to_dict()` (V3). |
| `$SCRATCH/check_links.py` | Scratch, never committed (Task 2) | Checks every relative link and anchor on the page (V4). |

---

### Task 1: The first half of the page, the nav line, and the sample checker

Covers spec F1-F7, R1-R6, and the error-path rows `ValueError` (registry), `UnregisteredTaskError`, `UnserializableNodeError`, `UnserializableValueError`, `UnsupportedSchemaError`, `ValidationError`, `RunStatusError`, `RestoredError`.

**Files:**
- Create: `docs/user-guide/pause-and-resume.md`
- Modify: `mkdocs.yml:77` (add one line after it)
- Test (scratch, not committed): `$SCRATCH/check_samples.py`

**Interfaces:**
- Consumes: the public `grafo` API at commit 41bd573 (`grafo.task`, `grafo.hook`, `TaskRegistry`, `HookRegistry`, `Node`, `TreeExecutor` with `run`/`pause`/`resume`/`snapshot`/`validate`/`restore`, `RunState`, `RunStatus`, `Pause`, the errors in `grafo.errors` exported from `grafo`).
- Produces: `docs/user-guide/pause-and-resume.md` ending with the `## Save Automatically with \`on_checkpoint\`` section and one trailing blank line, so Task 2 can append `## The Saved JSON`; the script `$SCRATCH/check_samples.py PAGE OUT_DIR [PYTHON_VERSION]` (exit 0 = every block passed) that Task 2 reuses.

- [ ] **Step 1: Write the sample checker (the failing test)**

Create `$SCRATCH/check_samples.py` with exactly this content:

```python
"""Run every ```python block of a Markdown page and compare its output.

Usage: python check_samples.py PAGE OUT_DIR [PYTHON_VERSION]

Each block is written to OUT_DIR/sample_NN.py and run from the current
directory (the repository root) with `uv run python`, or with
`uv run --python X.Y --isolated --with-editable . python` when
PYTHON_VERSION is given. A block passes when it exits 0 within 120 s and its
stdout lines equal, in order, the text after each `# -> ` comment in it.
Before running, it also checks that every `Node(...)` call passes `uuid=` and
that no `@grafo.task` / `@grafo.hook` name is registered twice on the page.
Exits 1 when the page has no ```python block.
"""

import ast
import re
import subprocess
import sys
from pathlib import Path

page, out_dir = Path(sys.argv[1]), Path(sys.argv[2])
version = sys.argv[3] if len(sys.argv) > 3 else None
out_dir.mkdir(parents=True, exist_ok=True)
blocks = re.findall(r"```python\n(.*?)```", page.read_text(), re.DOTALL)
if version:
    command = ["uv", "run", "--python", version, "--isolated", "--with-editable", "."]
else:
    command = ["uv", "run"]
failed = 0
registered: dict[str, str] = {}
for index, code in enumerate(blocks, start=1):
    for node in ast.walk(ast.parse(code)):
        # Every Node(...) passes uuid=, so restore() can match it.
        is_node_call = isinstance(node, ast.Call) and (
            getattr(node.func, "id", None) == "Node"
        )
        if is_node_call and not any(k.arg == "uuid" for k in node.keywords):
            print(
                f"FAIL sample_{index:02d}.py: Node(...) without uuid=, line {node.lineno}"
            )
            failed += 1
        # Every task and hook name is unique across the page.
        if isinstance(node, ast.AsyncFunctionDef):
            for deco in node.decorator_list:
                text = ast.unparse(deco)
                if not text.startswith(("grafo.task", "grafo.hook")):
                    continue
                kind = text.split("(")[0]
                args = deco.args if isinstance(deco, ast.Call) else []
                name = args[0].value if args else node.name
                key = f"{kind}:{name}"
                if key in registered:
                    print(
                        f"FAIL sample_{index:02d}.py: {key} already registered in {registered[key]}"
                    )
                    failed += 1
                registered[key] = f"sample_{index:02d}.py"
for index, code in enumerate(blocks, start=1):
    path = out_dir / f"sample_{index:02d}.py"
    path.write_text(code)
    expected = [m.group(1) for m in re.finditer(r"# -> (.*)$", code, re.MULTILINE)]
    try:
        proc = subprocess.run(
            [*command, "python", str(path)],
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
    except subprocess.TimeoutExpired:
        print(f"FAIL {path.name}: timed out")
        failed += 1
        continue
    actual = proc.stdout.splitlines()
    if proc.returncode != 0:
        print(f"FAIL {path.name}: exit {proc.returncode}\n{proc.stderr[-2000:]}")
        failed += 1
    elif actual != expected:
        print(f"FAIL {path.name}: output differs")
        print("  expected:", expected)
        print("  actual:  ", actual)
        failed += 1
    else:
        print(f"ok   {path.name} ({len(expected)} line(s) checked)")
print(f"{len(blocks)} block(s), {failed} failed")
sys.exit(1 if failed or not blocks else 0)
```

- [ ] **Step 2: Run it to make sure it fails**

Run: `uv run python $SCRATCH/check_samples.py docs/user-guide/pause-and-resume.md $SCRATCH/t1-red`
Expected: FAIL — `FileNotFoundError: [Errno 2] No such file or directory: 'docs/user-guide/pause-and-resume.md'` and a non-zero exit.

- [ ] **Step 3: Create the page's first half**

Create `docs/user-guide/pause-and-resume.md` with exactly this content (the outer four-backtick fence is not part of the file; the file ends with `asyncio.run(main())`, the closing ` ``` ` line, and one empty line):

````markdown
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

````

- [ ] **Step 4: Add the nav line**

In `mkdocs.yml`, directly after line 77 (`    - Error Handling: user-guide/error-handling.md`), add:

```yaml
    - Pause and Resume: user-guide/pause-and-resume.md
```

so the `User Guide:` list ends:

```yaml
    - Event Callbacks: user-guide/event-callbacks.md
    - Error Handling: user-guide/error-handling.md
    - Pause and Resume: user-guide/pause-and-resume.md
  - API Reference:
```

- [ ] **Step 5: Run the checker to verify it passes**

Run: `timeout 600 uv run python $SCRATCH/check_samples.py docs/user-guide/pause-and-resume.md $SCRATCH/t1`
Expected: PASS — 11 lines `ok   sample_01.py ...` to `ok   sample_11.py ...`, then `11 block(s), 0 failed`, exit 0.

If a block fails, compare the file with Step 3 (a wrong `# -> ` comment or a changed sample is the usual cause); fix the page, not the checker.

Check the formatting gate on the page: `uv run ruff format --check docs/user-guide/pause-and-resume.md`
Expected: `1 file already formatted`.

Also check the nav line: `grep -n "Pause and Resume" mkdocs.yml`
Expected: `78:    - Pause and Resume: user-guide/pause-and-resume.md`

- [ ] **Step 6: Commit**

```bash
git add docs/user-guide/pause-and-resume.md mkdocs.yml
git commit -m "docs: add pause-and-resume user guide (pausing, resuming, saving, checkpoints)"
```

---

### Task 2: The second half of the page, and the full checks

Covers spec R7-R13, the error-path rows `ValueError` (clock, `summary(now=...)`) and `TypeError`, and checks V1-V5.

**Files:**
- Modify: `docs/user-guide/pause-and-resume.md` (append after the last line)
- Test (scratch, not committed): `$SCRATCH/check_json_keys.py`, `$SCRATCH/check_links.py`, and `$SCRATCH/check_samples.py` from Task 1

**Interfaces:**
- Consumes: `docs/user-guide/pause-and-resume.md` from Task 1 (ends with the `on_checkpoint` section and one blank line); `$SCRATCH/check_samples.py PAGE OUT_DIR [PYTHON_VERSION]` from Task 1 Step 1 (if your scratchpad was cleared, write it again from Task 1 Step 1).
- Produces: the finished page; nothing later depends on it.

- [ ] **Step 1: Write the JSON-key and link checkers (the failing tests)**

Create `$SCRATCH/check_json_keys.py` with exactly this content:

```python
"""Compare the key sets of the page's ```json example with a real to_dict().

Usage (from the repository root): uv run python check_json_keys.py PAGE
"""

import asyncio
import json
import re
import sys
from pathlib import Path

import grafo
from grafo import Node, TreeExecutor

page = Path(sys.argv[1]).read_text()
shown = json.loads(re.search(r"```json\n(.*?)```", page, re.DOTALL).group(1))


@grafo.hook("keys_check_hook")
async def keys_check_hook() -> None:
    pass


@grafo.task("keys_check_task")
async def keys_check_task() -> int:
    return 1


async def main() -> None:
    node = Node(keys_check_task, uuid="n", on_before_run=(keys_check_hook, {}))
    ex = TreeExecutor(roots=[node])
    await ex.run()
    real = ex.snapshot().to_dict()
    checks = {
        "top level": (set(shown), set(real)),
        "node": (set(next(iter(shown["nodes"].values()))), set(real["nodes"]["n"])),
        "event": (set(shown["events"][0]), set(real["events"][0])),
        "hook": (
            set(shown["nodes"]["approve"]["hooks"]["on_before_run"]),
            set(real["nodes"]["n"]["hooks"]["on_before_run"]),
        ),
    }
    failed = False
    for name, (page_keys, code_keys) in checks.items():
        status = "ok  " if page_keys == code_keys else "FAIL"
        failed = failed or page_keys != code_keys
        print(f"{status} {name}: page {sorted(page_keys)} code {sorted(code_keys)}")
    shown_edge = set(shown["edges"][0])
    print("edge keys:", sorted(shown_edge))
    failed = failed or shown_edge != {"from", "to", "forward", "on_before_forward"}
    sys.exit(1 if failed else 0)


asyncio.run(main())
```

Create `$SCRATCH/check_links.py` with exactly this content:

```python
"""Check that every relative Markdown link on PAGE names an existing file and
heading. Usage (from the repository root): python check_links.py PAGE"""

import re
import sys
from pathlib import Path


def anchors(path: Path) -> set[str]:
    found = set()
    in_code = False
    for line in path.read_text().splitlines():
        if line.startswith("```"):
            in_code = not in_code
        if in_code:
            continue
        match = re.match(r"#+ (.*)", line)
        if match:
            text = match.group(1).strip().lower()
            text = re.sub(r"[^\w\- ]", "", text)
            found.add(re.sub(r" +", "-", text))
    return found


page = Path(sys.argv[1])
failed = 0
for target in re.findall(r"\]\(([^)]+)\)", page.read_text()):
    if target.startswith(("http://", "https://")):
        continue
    file_part, _, anchor = target.partition("#")
    path = (page.parent / file_part).resolve() if file_part else page
    ok = path.exists() and (not anchor or anchor in anchors(path))
    failed += not ok
    print(f"{'ok  ' if ok else 'FAIL'} {target}")
sys.exit(1 if failed else 0)
```

- [ ] **Step 2: Run them to make sure they fail**

Run: `uv run python $SCRATCH/check_json_keys.py docs/user-guide/pause-and-resume.md`
Expected: FAIL — `AttributeError: 'NoneType' object has no attribute 'group'` (the page has no ` ```json ` block yet), non-zero exit.

Run: `python3 $SCRATCH/check_links.py docs/user-guide/pause-and-resume.md`
Expected: exit 0 with exactly one line, `ok   ../api-reference/executor.md#status` — the first half has only this link; the `#events`, `error-handling.md` and See Also links do not exist yet. This shows the checker works before the new links are added (Step 4 expects eight lines).

- [ ] **Step 3: Append the page's second half**

Append exactly this content to the end of `docs/user-guide/pause-and-resume.md` (the file from Task 1 ends with an empty line, so `## The Saved JSON` follows one blank line after the closing ` ``` `; the outer four-backtick fence is not part of the file; the file ends with the last See Also line and a newline):

````markdown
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
- All times are UTC ISO 8601 strings that end in `Z`.

## The Event Log and `summary()`

`ex.events` (and `state.events`) is the run's **event log**: an append-only list. Each event has `seq` (1, 2, 3, ...), `at` (a UTC time), `type`, `node` (a uuid, or `None` for run events) and `data`. See [events](../api-reference/executor.md#events) for the full rules.

| `type` | `data` |
|---|---|
| `run_started` | `None` |
| `node_started` | `None` |
| `node_finished` | `{"runtime": float}` |
| `node_failed` | `{"type": str, "message": str}` |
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
- a kwarg (or a hook kwarg) that cannot be encoded;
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
- nodes that hooks connect later;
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

## A Full Example

This sample puts the pieces together. A first process runs the tree and saves each checkpoint as JSON. A node pauses the run to wait for approval. A second process restores the run from the saved JSON into a new executor, resumes it, and reads the result.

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
````

Check the join: `grep -n -B2 "^## The Saved JSON" docs/user-guide/pause-and-resume.md`
Expected: the two lines before it are ` ``` ` and an empty line.

- [ ] **Step 4: Run every check to verify they pass**

V1 + V2, dev Python:
Run: `timeout 600 uv run python $SCRATCH/check_samples.py docs/user-guide/pause-and-resume.md $SCRATCH/t2`
Expected: PASS — `ok` for `sample_01.py` to `sample_20.py`, then `20 block(s), 0 failed`.

V1 + V2, Python 3.10 (Review Focus 3):
Run: `timeout 900 uv run python $SCRATCH/check_samples.py docs/user-guide/pause-and-resume.md $SCRATCH/t2-py310 3.10`
Expected: PASS — `20 block(s), 0 failed`. (uv uses its managed CPython 3.10; it is installed on this machine. Confirm with `uv run --python 3.10 --isolated --with-editable . python -c "import sys; print(sys.version)"`, expected to start with `3.10`.)

V3:
Run: `uv run python $SCRATCH/check_json_keys.py docs/user-guide/pause-and-resume.md`
Expected: PASS — four `ok` lines (top level, node, event, hook) and `edge keys: ['forward', 'from', 'on_before_forward', 'to']`, exit 0.

V4:
Run: `python3 $SCRATCH/check_links.py docs/user-guide/pause-and-resume.md`
Expected: PASS — eight `ok` lines (`../api-reference/executor.md#status`, `../api-reference/executor.md#events`, `error-handling.md`, `../api-reference/executor.md`, `#pause`, `#status`, `#events`, `error-handling.md`), exit 0. Also open `docs/api-reference/executor.md` and confirm the headings `### pause`, `### status`, `### events` exist (lines 297, 111, 150 at 41bd573).

- [ ] **Step 5: Run the timing-based samples repeatedly (Review Focus 1)**

The host-pause sample and the failure sample use short sleeps. Run each 15 times and confirm the output never changes:

```bash
for f in $(grep -l "host_pause_slow\|failure_demo_slow\|timeout_demo_" $SCRATCH/t2/sample_*.py); do
  echo "$f"
  for i in $(seq 15); do timeout 120 uv run python "$f" 2>/dev/null | md5sum; done | sort | uniq -c
done
```

Expected: for each of the four files, one line with count `15` (a single distinct output).

- [ ] **Step 6: Run the project gates (V5) and check the diff**

Run: `timeout 600 uv run pytest -q tests/`
Expected: PASS, no failures (unchanged by this docs change).

Run: `uv run ruff check . && uv run ruff format --check .`
Expected: `All checks passed!` and `... files already formatted`.

Run: `git status --short` and `git diff --stat 41bd573 -- . ':!docs/superpowers'`
Expected: only `docs/user-guide/pause-and-resume.md` and `mkdocs.yml` changed (`mkdocs.yml | 1 +`). No file under `$SCRATCH` and no `sample_*.py` in the repository.

- [ ] **Step 7: Commit**

```bash
git add docs/user-guide/pause-and-resume.md
git commit -m "docs: finish pause-and-resume guide (saved JSON, events, validate, clock, codec, atomic nodes)

Every python block was run with a scratch extractor on Python 3.13 and
3.10 and its output matched the page; the JSON keys match to_dict();
relative links were checked by script because mkdocs is not installed."
```

---

## Self-review

- **Spec coverage.** F1-F7: Global Constraints and the checker (F6/F7 by AST). R1-R6: Task 1 page sections "What Pausing Means", "Register Tasks and Hooks", "Pause a Run", "Resume a Run", "Save and Restore a Run" (with save/restore errors, restored errors, crash recovery), "Save Automatically with `on_checkpoint`". R7-R13: Task 2 sections "The Saved JSON", "The Event Log and `summary()`", "Check a Tree with `validate()`", "The Clock and the Codec", "Failures and Atomic Nodes", "A Full Example", "See Also". Error-path table: every row is named on the page with its trigger (`ValueError` in registration, clock and `summary()`; `TypeError` in the clock section; the rest in the save/restore table, the `on_checkpoint` and `validate()` sections, "Resume a Run" and "Restored errors"). V1-V5: Task 2 Steps 4-6 (V1/V2 also Task 1 Step 5). Deliverable 2: Task 1 Step 4.
- **Placeholders.** None: every page line and every script is given in full.
- **Consistency.** The JSON example is `ex.snapshot().to_dict()` of the two-node `quote`/`approve` run with a ticking clock; only `runtime` values were rounded for display, which the page states. Task names and uuids are unique per sample and names unique across the page (checked).
- **Review Focus.** Each of the five lines has its check in a task step.
<!-- task-pipeline: validated -->
