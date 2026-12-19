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


def _section(text: str, start: str, end: str) -> str:
    """Ambil potongan teks dari penanda awal sampai penanda akhir."""
    return text.split(start, 1)[1].split(end, 1)[0]


def test_reusable_workflow_stays_compatible_with_old_callers():
    """Input dan secret baru opsional: pemanggil lama (head_sha + token) tetap sah."""
    text = (ROOT / ".github" / "workflows" / "automerge.yml").read_text()
    inputs = _section(text, "    inputs:\n", "    secrets:\n")
    secrets = _section(text, "    secrets:\n", "\npermissions:")
    assert "required: true" not in inputs
    assert secrets.count("required: true") == 1
    assert re.search(r"^      token:\n.*\n        required: true", secrets, re.M)
    for name in ("pr_number", "ocabot"):
        assert f"      {name}:" in inputs
    for name in ("telegram_token", "telegram_chat_id"):
        assert re.search(rf"^      {name}:\n.*\n        required: false", secrets, re.M)


def test_example_caller_listens_to_comments_and_filters_before_secrets():
    """Pemanggil memakai issue_comment dan menyaring di if: job, sebelum secret dipakai."""
    text = (ROOT / "examples" / "weblate-automerge.yml").read_text()
    assert "issue_comment:" in text
    job = text.split("jobs:", 1)[1]
    assert job.index("if:") < job.index("secrets:")
    assert "github.event.issue.user.login == 'undagi-punch-bot'" in job
    assert "github.event.comment.user.login == 'andhit-r'" in job
    assert "github.event.issue.pull_request != null" in job
    assert "github.event.issue.state == 'open'" in job


def test_example_caller_passes_telegram_secrets_explicitly():
    """Secret Telegram organisasi diteruskan eksplisit."""
    text = (ROOT / "examples" / "weblate-automerge.yml").read_text()
    assert "telegram_token: ${{ secrets.TELEGRAM_CODE_BOT_TOKEN }}" in text
    assert "telegram_chat_id: ${{ secrets.TELEGRAM_CHAT_ID }}" in text


def test_reusable_workflow_filters_comment_events_itself():
    """Workflow terpanggil juga menyaring peristiwa komentar di if: job."""
    text = (ROOT / "action.yml").read_text() + (
        ROOT / ".github" / "workflows" / "automerge.yml"
    ).read_text()
    job = text.split("jobs:", 1)[1]
    assert "github.event.comment.user.login == inputs.ocabot" in job
    assert job.index("if:") < job.index("steps:")
