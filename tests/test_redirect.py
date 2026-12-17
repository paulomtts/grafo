"""`Node.redirect()`: every old child is disconnected, and a target that was
already a child keeps its forward settings."""

import re
import subprocess
import sys
from pathlib import Path

import pytest

from grafo import Node, TreeExecutor

ROOT = Path(__file__).resolve().parent.parent
GUIDE = ROOT / "docs" / "user-guide" / "event-callbacks.md"


async def _route() -> str:
    return "routed"


async def _take(data: str = "") -> str:
    return f"took {data!r}"


async def _double(forward_data: str, suffix: str) -> str:
    return forward_data * 2 + suffix


@pytest.mark.asyncio
async def test_redirect_disconnects_every_old_child():
    router = Node(_route, uuid="router", timeout=5)
    success = Node(_take, uuid="success", timeout=5)
    failure = Node(_take, uuid="failure", timeout=5)
    await router.connect(success)
    await router.connect(failure)

    await router.redirect([success])

    assert router.children == [success]
    assert failure._parent_events == []
    assert success._parent_events == [router._event]


@pytest.mark.asyncio
async def test_redirect_from_a_hook_runs_only_the_chosen_child():
    router = Node(_route, uuid="router", timeout=5)
    success = Node(_take, uuid="success", timeout=5)
    failure = Node(_take, uuid="failure", timeout=5)

    async def choose(router_node: Node, target: Node) -> None:
        await router_node.redirect([target])

    router.on_after_run = (choose, {"router_node": router, "target": success})
    await router.connect(success)
    await router.connect(failure)

    await TreeExecutor(roots=[router]).run()

    assert success.runs == 1
    assert failure.runs == 0
    assert router.children == [success]


@pytest.mark.asyncio
async def test_redirect_keeps_the_forward_settings_of_a_target_that_was_a_child():
    router = Node(_route, uuid="router", timeout=5)
    success = Node(_take, uuid="success", timeout=5)
    failure = Node(_take, uuid="failure", timeout=5)
    hook = (_double, {"suffix": "!"})
    await router.connect(success, forward=Node.AUTO, on_before_forward=hook)
    await router.connect(failure, forward="data")

    await router.redirect([success])

    assert router._forward_map == {"success": ("data", hook)}


@pytest.mark.asyncio
async def test_redirect_gives_a_new_target_no_forward_settings():
    router = Node(_route, uuid="router", timeout=5)
    old = Node(_take, uuid="old", timeout=5)
    new = Node(_take, uuid="new", timeout=5)
    await router.connect(old, forward="data")

    await router.redirect([new])

    assert router.children == [new]
    assert router._forward_map == {}


@pytest.mark.asyncio
async def test_redirect_after_the_forward_reruns_with_a_fresh_forward():
    """A router that runs again (a cycle, a resume) forwards again into the
    chosen branch, because the edge kept its forward name."""
    router = Node(_route, uuid="router", timeout=5)
    success = Node(_take, uuid="success", timeout=5)
    failure = Node(_take, uuid="failure", timeout=5)
    await router.connect(success, forward=Node.AUTO)
    await router.connect(failure, forward=Node.AUTO)

    await router.redirect([success])
    await router.run()

    assert success.kwargs == {"data": "routed"}


def _redirect_sample() -> str:
    text = GUIDE.read_text()
    blocks = re.findall(r"^```python\n(.*?)^```", text, re.DOTALL | re.MULTILINE)
    found = [code for code in blocks if "redirect_callback" in code]
    assert len(found) == 1
    return found[0]


def test_event_callbacks_redirect_sample_runs_and_prints_what_it_says(
    tmp_path: Path,
):
    code = _redirect_sample()
    script = tmp_path / "sample.py"
    script.write_text(code)
    result = subprocess.run(
        [sys.executable, str(script)],
        check=False,
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    expected = [
        m.group(1).strip() for m in re.finditer(r"#\s*->\s*(.+)$", code, re.MULTILINE)
    ]
    printed = [line.strip() for line in result.stdout.splitlines()]
    assert expected, "the sample states no output"
    assert printed == expected
