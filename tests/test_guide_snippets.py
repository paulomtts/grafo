"""Every Python sample in the pause-and-resume guide runs, and prints what it says.

Each fenced ```python block in docs/user-guide/pause-and-resume.md is run in a
fresh interpreter (registries are process-wide, so samples must not share
one). A sample states its output with `# -> text` comments, either at the end
of a print line or on the next line; those texts must appear in the printed
output, in order. Blocks that include a file with `--8<--` are skipped: the
included file has its own test.
"""

import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
GUIDE = ROOT / "docs" / "user-guide" / "pause-and-resume.md"

_BLOCK = re.compile(r"^```python\n(.*?)^```", re.DOTALL | re.MULTILINE)


def _blocks() -> list[tuple[int, str]]:
    text = GUIDE.read_text()
    found = []
    for match in _BLOCK.finditer(text):
        code = match.group(1)
        if "--8<--" in code:
            continue
        line = text.count("\n", 0, match.start()) + 1
        found.append((line, code))
    return found


def _expected(code: str) -> list[str]:
    return [
        m.group(1).strip() for m in re.finditer(r"#\s*->\s*(.+)$", code, re.MULTILINE)
    ]


BLOCKS = _blocks()


def test_the_guide_has_samples():
    assert len(BLOCKS) >= 10


@pytest.mark.parametrize("line,code", BLOCKS, ids=[f"line{line}" for line, _ in BLOCKS])
def test_guide_sample_runs_and_prints_what_it_says(
    line: int, code: str, tmp_path: Path
):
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
    assert result.returncode == 0, (
        f"sample at guide line {line} failed:\n{result.stderr}"
    )

    printed = [each.strip() for each in result.stdout.splitlines()]
    position = 0
    for expected in _expected(code):
        while position < len(printed) and printed[position] != expected:
            position += 1
        assert position < len(printed), (
            f"sample at guide line {line}: expected output {expected!r} not printed "
            f"(in order). Printed:\n{result.stdout}"
        )
        position += 1
