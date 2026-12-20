"""Uji penulis komentar yang dipercaya dan pembacaan ulang komentar sebelum perintah."""

import pytest

from tests.fakes import (
    BOT,
    HEAD,
    OCABOT,
    POSTED,
    TG_CHAT,
    TG_TOKEN,
    FakeGitHub,
    check,
    comment,
    env_for,
    ocabot_reply,
    own_command,
)
from weblate_automerge.cli import main

FAIL = "your merge command was aborted due to failed check(s)"
TG_ENV = {"AUTOMERGE_TELEGRAM_TOKEN": TG_TOKEN, "AUTOMERGE_TELEGRAM_CHAT_ID": TG_CHAT}
MARKED = f"/ocabot merge patch\n<!-- weblate-automerge head={HEAD} -->"


def run(gh):
    """Jalankan main dengan GitHub palsu dan Telegram aktif."""
    return main(env_for(**TG_ENV), gh, sleep=lambda seconds: None)


def test_member_command_holds():
    """Perintah /ocabot merge dari MEMBER menahan PR."""
    gh = FakeGitHub()
    gh.comments = [comment("/ocabot merge major", "rekan", "MEMBER")]
    assert run(gh) == 0
    assert gh.commands == []


@pytest.mark.parametrize("association", ["OWNER", "MEMBER", "COLLABORATOR"])
def test_trusted_associations_hold(association):
    """OWNER, MEMBER, dan COLLABORATOR sama-sama menahan."""
    gh = FakeGitHub()
    gh.comments = [comment("/ocabot merge minor", "rekan", association)]
    assert run(gh) == 0
    assert gh.commands == []


@pytest.mark.parametrize(
    "body",
    [
        "/ocabot merge major",
        MARKED,
        "/ocabot merge major\n<!-- weblate-automerge head=" + "f" * 40 + " -->",
    ],
    ids=["tanpa-penanda", "penanda-kepala-sekarang", "penanda-kepala-lain"],
)
@pytest.mark.parametrize("association", ["NONE", "CONTRIBUTOR", "FIRST_TIMER", "", None])
def test_outsider_command_is_ignored(body, association):
    """Perintah dari orang luar, dengan atau tanpa penanda, tidak mengubah keputusan."""
    gh = FakeGitHub()
    gh.comments = [{"body": body, "user": {"login": "orang"}, "author_association": association}]
    assert run(gh) == 0
    assert gh.commands == [POSTED]


def test_missing_user_and_association_is_outsider():
    """Field user kosong dianggap orang luar."""
    gh = FakeGitHub()
    gh.comments = [{"body": "/ocabot merge major", "user": None}]
    assert run(gh) == 0
    assert gh.commands == [POSTED]


def test_outsider_marked_command_does_not_hide_need_to_merge():
    """Penanda palsu orang luar tidak membuat PR dianggap sedang diproses."""
    gh = FakeGitHub()
    gh.comments = [comment(MARKED, "orang")]
    assert run(gh) == 0
    assert gh.commands == [POSTED]


def test_forged_notif_marker_is_ignored():
    """Penanda notif= palsu dari orang luar tidak menekan pemberitahuan."""
    gh = FakeGitHub()
    gh.checks = [check("tests", conclusion="failure")]
    gh.comments = [comment(f"<!-- weblate-automerge notif=ci-merah head={HEAD} -->", "orang")]
    assert run(gh) == 0
    assert len(gh.telegram) == 1 and len(gh.notifications) == 1


def test_bot_notif_marker_suppresses_second_message():
    """Penanda notif= milik penulis menekan pesan kedua (huruf login tak dibedakan)."""
    gh = FakeGitHub()
    gh.checks = [check("tests", conclusion="failure")]
    assert run(gh) == 0
    gh.comments = [comment(gh.notifications[0], BOT.upper())]
    assert run(gh) == 0
    assert len(gh.telegram) == 1 and len(gh.notifications) == 1


def test_retry_runs_for_reply_mentioning_author():
    """Balasan gagal ocabot yang menyebut @penulis tetap memicu coba ulang."""
    gh = FakeGitHub()
    gh.comments = [own_command(), ocabot_reply(FAIL)]
    assert run(gh) == 0
    assert gh.commands == [POSTED]


def test_permission_reply_for_outsider_is_ignored():
    """Balasan 'not allowed' untuk orang lain diabaikan."""
    gh = FakeGitHub()
    gh.comments = [own_command(), ocabot_reply("Sorry, you are not allowed to merge.", mention="x")]
    assert run(gh) == 0
    assert gh.notifications == []
    assert gh.commands == []


@pytest.mark.parametrize("login", [BOT + "-x", "x" + BOT])
def test_similar_login_mention_is_ignored(login):
    """@nama-mirip tidak cocok dengan @penulis; balasan gagalnya diabaikan."""
    gh = FakeGitHub()
    gh.comments = [own_command(), ocabot_reply(FAIL, mention=login)]
    assert run(gh) == 0
    assert gh.commands == []  # perintah masih dianggap diproses, tak ada coba ulang


def test_failure_reply_from_non_ocabot_is_ignored():
    """Balasan gagal dari akun lain, walau menyebut @penulis, diabaikan."""
    gh = FakeGitHub()
    gh.comments = [own_command(), ocabot_reply(FAIL, login="orang")]
    assert run(gh) == 0
    assert gh.commands == []


def test_login_comparison_is_case_insensitive():
    """Login ocabot dan sebutan @penulis dibandingkan tanpa beda huruf besar-kecil."""
    gh = FakeGitHub()
    gh.comments = [own_command(), ocabot_reply(FAIL, login=OCABOT.upper(), mention=BOT.upper())]
    assert run(gh) == 0
    assert gh.commands == [POSTED]


def test_command_appearing_between_reads_writes_nothing():
    """Perintah baru di pembacaan kedua (kini beda dari yang pertama) menahan run ini."""
    gh = FakeGitHub()
    gh.comments = []
    gh.later_comments = [comment("/ocabot merge major", "rekan", "OWNER")]
    assert run(gh) == 0
    assert gh.comment_reads == 2
    assert gh.commands == []


def test_own_command_appearing_between_reads_writes_nothing():
    """Perintah bertanda dari run lain yang muncul di sela pembacaan juga menahan."""
    gh = FakeGitHub()
    gh.later_comments = [own_command()]
    assert run(gh) == 0
    assert gh.commands == []


def test_comment_reread_api_500_exits_1_without_command():
    """Pembacaan ulang komentar gagal 500: exit 1, nol perintah."""
    gh = FakeGitHub()
    calls = {"n": 0}
    inner = gh.__call__

    def flaky(method, url, headers, body):
        if url.endswith("/issues/7/comments?per_page=100&page=1"):
            calls["n"] += 1
            if calls["n"] > 1:
                return 500, b"{}", {}
        return inner(method, url, headers, body)

    assert main(env_for(**TG_ENV), flaky, sleep=lambda seconds: None) == 1
    assert calls["n"] >= 2
    assert gh.commands == []
