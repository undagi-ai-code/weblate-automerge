"""Uji statis berkas workflow dan action: keamanan dan kesesuaian README."""

import re
from pathlib import Path

ROOT = Path(__file__).parent.parent
FILES = [
    ROOT / "action.yml",
    ROOT / ".github" / "workflows" / "automerge.yml",
    ROOT / "examples" / "weblate-automerge.yml",
]


def test_no_checkout_of_pr_branch():
    """Tidak ada langkah yang melakukan checkout, juga di berkas pemanggil."""
    for path in FILES:
        text = path.read_text()
        assert "actions/checkout" not in text, path
        assert not re.search(r"^\s*ref:", text, re.M), path


def test_inputs_not_interpolated_into_run():
    """Ekspresi ${{ }} tidak muncul di dalam blok run."""
    for path in FILES:
        in_run = False
        indent = 0
        for line in path.read_text().splitlines():
            stripped = line.lstrip()
            if re.match(r"run:\s*[|>]", stripped):
                in_run, indent = True, len(line) - len(stripped)
                continue
            if in_run and stripped and len(line) - len(stripped) <= indent:
                in_run = False
            if in_run:
                assert "${{" not in line, (path, line)


def test_readme_contains_example_caller_verbatim():
    """README memuat berkas pemanggil persis sama dengan examples/."""
    example = (ROOT / "examples" / "weblate-automerge.yml").read_text().strip()
    assert example in (ROOT / "README.md").read_text()


def test_caller_passes_secret_explicitly():
    """Pemanggil meneruskan secret eksplisit, bukan secrets: inherit."""
    text = (ROOT / "examples" / "weblate-automerge.yml").read_text()
    assert "secrets: inherit" not in text
    assert "token: ${{ secrets.WEBLATE_AUTOMERGE_TOKEN }}" in text
    assert "branches: ['weblate-*']" in text
