"""Uji coba ulang GET: jatah jeda per run, POST tanpa ulang, dan pemberitahuan galat."""

from __future__ import annotations

import pytest

from tests.fakes import (
    HEAD,
    REPO,
    TG_CHAT,
    TG_TOKEN,
    TOKEN,
    FakeGitHub,
    env_for,
    make_pr,
)
from weblate_automerge.cli import main
from weblate_automerge.github import ApiError

TG_ENV = {"AUTOMERGE_TELEGRAM_TOKEN": TG_TOKEN, "AUTOMERGE_TELEGRAM_CHAT_ID": TG_CHAT}
PR_MODE = {"AUTOMERGE_HEAD_SHA": "", "AUTOMERGE_PR_NUMBER": "7"}
PR_PATH = f"/repos/{REPO}/pulls/7"
COMMENTS_PATH = f"/repos/{REPO}/issues/7/comments"


class Scripted(FakeGitHub):
    """GitHub palsu yang memberi jawaban terskrip lebih dulu untuk path GET tertentu.

    ``script`` memetakan path persis ke antrean; elemen ``int`` menjadi status kosong,
    elemen ``Exception`` dilempar sebagai galat koneksi.
    """

    def __init__(self) -> None:
        """Siapkan antrean skrip kosong dan catatan percobaan GET."""
        super().__init__()
        self.script: dict[str, list] = {}
        self.attempts: list[str] = []

    def __call__(self, method, url, headers, body):
        """Ambil langkah skrip untuk GET bila ada; selain itu jawab seperti biasa."""
        path = url.split("?")[0].removeprefix("https://api.github.com")
        if method == "GET":
            self.attempts.append(path)
            queue = self.script.get(path)
            if queue:
                step = queue.pop(0)
                if isinstance(step, Exception):
                    raise step
                return step, b'{"message": "boom"}', {}
        return super().__call__(method, url, headers, body)


def go(gh, **env):
    """Jalankan main dengan jeda terekam; kembalikan exit code dan daftar jeda."""
    sleeps: list[float] = []
    code = main(env_for(**{**TG_ENV, **env}), gh, sleep=sleeps.append)
    return code, sleeps


def test_503_twice_then_200_merges_once_with_10_and_30_second_pauses():
    """503 dua kali lalu 200 menghasilkan keputusan yang sama seperti 200 langsung."""
    gh = Scripted()
    gh.script = {PR_PATH: [503, 503]}
    code, sleeps = go(gh, **PR_MODE)
    assert code == 0
    assert sleeps == [10, 30]
    assert len(gh.commands) == 1


def test_connection_error_once_then_200_succeeds():
    """Galat koneksi sekali lalu 200 berhasil."""
    gh = Scripted()
    gh.script = {PR_PATH: [ApiError("GET: koneksi gagal (OSError)")]}
    code, sleeps = go(gh, **PR_MODE)
    assert (code, sleeps) == (0, [10])
    assert len(gh.commands) == 1


def test_429_once_then_200_succeeds():
    """Status 429 sekali lalu 200 berhasil."""
    gh = Scripted()
    gh.script = {PR_PATH: [429]}
    code, sleeps = go(gh, **PR_MODE)
    assert (code, sleeps) == (0, [10])
    assert len(gh.commands) == 1


def test_pause_during_final_reread_with_changed_head_holds():
    """503 pada pembacaan ulang komentar, kepala PR berubah selama jeda: tanpa perintah merge."""

    class HeadMovesOnPause(Scripted):
        moved = False

        def __call__(self, method, url, headers, body):
            """Saat komentar dibaca ulang: balas 503 sekali dan geser kepala PR."""
            path = url.split("?")[0].removeprefix("https://api.github.com")
            if method == "GET" and path == COMMENTS_PATH and self._pr_reads >= 2 and not self.moved:
                self.moved = True
                self.pr = make_pr(head={"sha": "e" * 40, "ref": "w", "repo": {"full_name": REPO}})
                self.script[COMMENTS_PATH] = [503]
            return super().__call__(method, url, headers, body)

    gh = HeadMovesOnPause()
    code, sleeps = go(gh)
    assert code == 0
    assert sleeps == [10]
    assert gh.commands == []


def test_persistent_503_uses_all_five_pauses_shared_across_requests():
    """Jatah jeda dipakai bersama semua GET: total lima jeda, paling lama 460 detik."""
    gh = Scripted()
    gh.script = {PR_PATH: [503, 503]}
    gh.fail = {"/files": 503}
    code, sleeps = go(gh, **PR_MODE)
    assert code == 1
    assert sleeps == [10, 30, 60, 120, 240]
    assert sum(sleeps) <= 460
    assert gh.commands == []


@pytest.mark.parametrize("status", [404, 403, 401, 422])
def test_client_errors_fail_without_pause(status):
    """Status 4xx selain 429 langsung gagal."""
    gh = Scripted()
    gh.script = {PR_PATH: [status]}
    code, sleeps = go(gh, **PR_MODE)
    assert code == 1
    assert sleeps == []


def test_post_comment_503_is_sent_once():
    """POST komentar yang dibalas 5xx dikirim tepat satu kali dan run berakhir exit 1."""

    class PostFails(FakeGitHub):
        posts = 0

        def __call__(self, method, url, headers, body):
            """Balas 503 pada POST perintah merge dan hitung kirimannya."""
            if method == "POST" and "/comments" in url and b"ocabot merge" in (body or b""):
                self.posts += 1
                return 503, b"{}", {}
            return super().__call__(method, url, headers, body)

    gh = PostFails()
    code, sleeps = go(gh)
    assert code == 1
    assert gh.posts == 1
    assert sleeps == []


def test_persistent_503_before_pr_known_sends_one_telegram_and_no_comment():
    """503 menetap saat mengenali PR: exit 1, satu pesan Telegram, nol komentar."""
    gh = Scripted()
    gh.fail = {"/pulls": 503}
    code, sleeps = go(gh)
    assert code == 1
    assert sleeps == [10, 30, 60, 120, 240]
    assert len(gh.telegram) == 1
    text = gh.telegram[0]["text"]
    assert REPO in text and HEAD in text and "galat" in text
    assert gh.posted == []


def test_pr_number_mode_message_names_pr_number():
    """Dalam mode nomor PR, pesan menyebut nomor PR."""
    gh = Scripted()
    gh.fail = {"/pulls": 503}
    code, _ = go(gh, **PR_MODE)
    assert code == 1
    assert len(gh.telegram) == 1
    assert "PR #7" in gh.telegram[0]["text"]


def test_dry_run_before_pr_known_sends_no_telegram():
    """Dry run memakai coba ulang yang sama tetapi tidak mengirim Telegram."""
    gh = Scripted()
    gh.fail = {"/pulls": 503}
    code, sleeps = go(gh, AUTOMERGE_DRY_RUN="true")
    assert code == 1
    assert sleeps == [10, 30, 60, 120, 240]
    assert gh.telegram == []


def test_config_error_sends_nothing():
    """Galat konfigurasi tidak mengirim apa pun."""
    gh = Scripted()
    code, _ = go(gh, AUTOMERGE_PERINTAH="")
    assert code == 1
    assert gh.telegram == [] and gh.posted == []


def test_pr_known_then_all_gets_503_sends_one_telegram_without_comment():
    """PR dikenali lalu semua GET 503 menetap: satu pesan Telegram, tanpa komentar PR."""
    gh = Scripted()
    gh.fail = {"/files": 503, "/issues/7/comments": 503}
    code, _ = go(gh)
    assert code == 1
    assert len(gh.telegram) == 1
    assert "PR #7" in gh.telegram[0]["text"]
    assert gh.posted == []


def test_pr_known_all_gets_503_with_dry_run_sends_nothing():
    """Dry run di jalur yang sama tidak mengirim Telegram."""
    gh = Scripted()
    gh.fail = {"/files": 503, "/issues/7/comments": 503}
    code, _ = go(gh, AUTOMERGE_DRY_RUN="true")
    assert code == 1
    assert gh.telegram == [] and gh.posted == []


def test_retry_log_lines_have_no_query_and_no_tokens(capsys):
    """Tiap jeda menulis satu baris log tanpa query dan tanpa token."""
    gh = Scripted()
    gh.script = {f"/repos/{REPO}/pulls/7/files": [503, 503]}
    code, _ = go(gh, **PR_MODE)
    assert code == 0
    out = capsys.readouterr()
    lines = [line for line in out.out.splitlines() if line.startswith("Coba ulang")]
    assert lines == [
        f"Coba ulang GET /repos/{REPO}/pulls/7/files: status 503; jeda 10 detik",
        f"Coba ulang GET /repos/{REPO}/pulls/7/files: status 503; jeda 30 detik",
    ]
    assert TOKEN not in out.out + out.err and TG_TOKEN not in out.out + out.err
