"""The examples in examples/ are real programs: run them as the docs say.

The checkpoint example runs as two separate processes, so the restore really
happens in a fresh interpreter that only has the saved JSON file. The output
printed here is also quoted in docs/user-guide/pause-and-resume.md; the test
checks that the guide still shows it, so the guide cannot drift from the code.
"""

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXAMPLE = ROOT / "examples" / "checkpoint_restore.py"
GUIDE = ROOT / "docs" / "user-guide" / "pause-and-resume.md"

EXPECTED_START = """\
first process: run is paused, saved to run.json
  count   pending  output=None
  load    done     output=[40, 25, 10]
  report  pending  output=None
  total   pending  output=None
"""

EXPECTED_RESUME = """\
second process: restored a paused run
second process: run is completed
  count   done     output=3
  load    done     output=[40, 25, 10]
  report  done     output='3 orders, total 75'
  total   done     output=75
  node counts: {'pending': 0, 'ready': 0, 'running': 0, 'done': 4, 'failed': 0}
"""


def run_example(*args: str, cwd: Path) -> str:
    result = subprocess.run(
        [sys.executable, str(EXAMPLE), *args],
        check=False,
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout


def test_checkpoint_restore_example_runs_in_two_processes(tmp_path: Path):
    saved = tmp_path / "run.json"

    assert run_example("start", "run.json", cwd=tmp_path) == EXPECTED_START
    first = json.loads(saved.read_text())
    assert first["schema"] == "grafo.run/1"
    assert first["status"] == "paused"
    assert first["nodes"]["load"]["output"] == [40, 25, 10]

    assert run_example("resume", "run.json", cwd=tmp_path) == EXPECTED_RESUME
    final = json.loads(saved.read_text())
    assert final["status"] == "completed"
    assert final["nodes"]["report"]["output"] == "3 orders, total 75"
    # The log kept growing across both processes: one pause, one resume.
    types = [event["type"] for event in final["events"]]
    assert types.count("paused") == 1
    assert types.count("resumed") == 1


def test_example_usage_error(tmp_path: Path):
    result = subprocess.run(
        [sys.executable, str(EXAMPLE)],
        check=False,
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )
    assert result.returncode != 0
    assert "usage:" in result.stderr


def test_guide_quotes_the_example_and_its_output():
    guide = GUIDE.read_text()
    assert '--8<-- "examples/checkpoint_restore.py"' in guide
    assert EXPECTED_START in guide
    assert EXPECTED_RESUME in guide
