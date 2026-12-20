"""Uji coba ulang merge, pemberitahuan Telegram, dan masa berlaku token."""

from datetime import UTC, datetime, timedelta

import pytest

from tests.fakes import (
    HEAD,
    PATH,
    POSTED,
    TG_CHAT,
    TG_TOKEN,
    TOKEN,
    FakeGitHub,
    check,
    comment,
    env_for,
    make_pr,
    ocabot_reply,
    own_command,
)
from weblate_automerge.cli import main
from weblate_automerge.github import ApiError

OLD = "d" * 40
FAIL_TEXTS = [
    "Hi, your merge command was aborted due to failed check(s)",
    "The merge process could not start, because a pull request is already merging.",
    "The merge process could not be finalized, because of a race.",
]
TG_ENV = {"AUTOMERGE_TELEGRAM_TOKEN": TG_TOKEN, "AUTOMERGE_TELEGRAM_CHAT_ID": TG_CHAT}


def run(gh, **env):
    """Jalankan main dengan GitHub palsu dan Telegram aktif."""
    return main(env_for(**{**TG_ENV, **env}), gh, sleep=lambda seconds: None)


def expiry_in(days: float) -> str:
    """Nilai header masa berlaku token yang jatuh tempo sekian hari lagi."""
    moment = datetime.now(UTC) + timedelta(days=days)
    return moment.strftime("%Y-%m-%d %H:%M:%S UTC")


@pytest.mark.parametrize("text", FAIL_TEXTS)
def test_failed_first_merge_writes_exactly_one_second_command(text):
    """Balasan gagal ocabot setelah perintah pertama menghasilkan satu perintah kedua."""
    gh = FakeGitHub()
    gh.comments = [own_command(), ocabot_reply(text)]
    assert run(gh) == 0
    assert gh.commands == [POSTED]
    assert gh.telegram == []


def test_second_failure_writes_no_command_and_notifies_once():
    """Merge gagal lagi: nol perintah baru, satu pesan Telegram, satu komentar."""
    gh = FakeGitHub()
    gh.comments = [
        own_command(),
        ocabot_reply(FAIL_TEXTS[0]),
        own_command(),
        ocabot_reply(FAIL_TEXTS[1]),
    ]
    assert run(gh) == 0
    assert gh.commands == []
    assert len(gh.telegram) == 1
    assert len(gh.notifications) == 1
    assert "notif=merge-gagal" in gh.notifications[0]


def test_new_commit_after_failed_merge_is_assessed_from_scratch():
    """Perintah dan kegagalan untuk kepala lama tidak menahan kepala baru."""
    gh = FakeGitHub()
    gh.comments = [own_command(OLD), ocabot_reply(FAIL_TEXTS[0]), own_command(OLD)]
    gh.comments.append(ocabot_reply(FAIL_TEXTS[1]))
    assert run(gh) == 0
    assert gh.commands == [POSTED]
    assert gh.telegram == []


def test_old_head_command_without_failure_holds(capsys):
    """Perintah kepala lama yang belum dibalas gagal menahan, tanpa pesan."""
    gh = FakeGitHub()
    gh.comments = [own_command(OLD)]
    assert run(gh) == 0
    assert gh.commands == [] and gh.telegram == []
    assert "syarat 6" in capsys.readouterr().out


def test_command_still_processing_holds_without_message():
    """Perintah kepala ini tanpa balasan gagal berarti sedang diproses."""
    gh = FakeGitHub()
    gh.comments = [own_command()]
    assert run(gh) == 0
    assert gh.commands == [] and gh.telegram == [] and gh.notifications == []


def test_failure_text_from_other_account_is_ignored():
    """Teks gagal dari akun selain ocabot tidak dihitung sebagai balasan."""
    gh = FakeGitHub()
    gh.comments = [own_command(), ocabot_reply(FAIL_TEXTS[0], login="orang-iseng")]
    assert run(gh) == 0
    assert gh.commands == [] and gh.telegram == []


def test_human_command_without_marker_holds_without_message():
    """Perintah manusia tanpa penanda tetap menahan dan tidak diberitahukan."""
    gh = FakeGitHub()
    gh.comments = [comment("/ocabot merge major", "manusia", "MEMBER"), ocabot_reply(FAIL_TEXTS[0])]
    assert run(gh) == 0
    assert gh.commands == [] and gh.telegram == [] and gh.notifications == []


def test_permission_denied_notifies_without_retry():
    """Penolakan izin langsung diberitahukan, tanpa coba ulang."""
    gh = FakeGitHub()
    gh.comments = [own_command(), ocabot_reply("Sorry, you are not allowed to merge.")]
    assert run(gh) == 0
    assert gh.commands == []
    assert len(gh.telegram) == 1
    assert "notif=izin-ditolak" in gh.notifications[0]


def test_retry_still_passes_all_other_conditions():
    """Coba ulang tidak melewati syarat lain: CI merah menahan dan diberitahukan."""
    gh = FakeGitHub()
    gh.comments = [own_command(), ocabot_reply(FAIL_TEXTS[0])]
    gh.checks = [check("tests", conclusion="failure")]
    assert run(gh) == 0
    assert gh.commands == []
    assert len(gh.telegram) == 1


def test_red_ci_sends_one_message_with_link_and_reason():
    """CI merah: satu pesan teks polos berisi repo, tautan PR, dan sebab; komentar tanpa /ocabot."""
    gh = FakeGitHub()
    gh.checks = [check("tests", conclusion="failure")]
    gh.comments = [comment("CANARY-ISI-KOMENTAR", "orang")]
    assert run(gh) == 0
    assert len(gh.telegram) == 1
    sent = gh.telegram[0]
    assert sent["chat_id"] == TG_CHAT
    assert "org/mod" in sent["text"] and "/pull/7" in sent["text"] and "CI merah" in sent["text"]
    assert "CANARY" not in sent["text"] and "parse_mode" not in sent
    assert len(gh.notifications) == 1
    assert "/ocabot" not in gh.notifications[0]
    assert f"head={HEAD}" in gh.notifications[0]


def test_same_reason_same_head_is_not_notified_twice():
    """Sebab yang sama pada kepala yang sama tidak diberitahukan dua kali."""
    gh = FakeGitHub()
    gh.checks = [check("tests", conclusion="failure")]
    assert run(gh) == 0
    gh.comments.append(comment(gh.notifications[0]))
    assert run(gh) == 0
    assert len(gh.telegram) == 1 and len(gh.notifications) == 1


def test_same_reason_on_new_head_is_notified_again():
    """Kepala PR baru dengan sebab sama boleh diberitahukan lagi."""
    gh = FakeGitHub()
    gh.checks = [check("tests", conclusion="failure")]
    gh.comments = [comment(f"x\n<!-- weblate-automerge notif=ci-merah head={OLD} -->")]
    assert run(gh) == 0
    assert len(gh.telegram) == 1


def test_files_outside_allowlist_notify():
    """Berkas di luar allow-list diberitahukan."""
    gh = FakeGitHub()
    gh.files = [
        {"filename": PATH, "status": "modified"},
        {"filename": "a/__manifest__.py", "status": "modified"},
    ]
    assert run(gh) == 0
    assert len(gh.telegram) == 1
    assert "notif=berkas-luar" in gh.notifications[0]


@pytest.mark.parametrize(
    "mutate",
    [
        lambda gh: setattr(gh, "checks", [check("tests", status="in_progress", conclusion=None)]),
        lambda gh: setattr(gh, "checks", []),
        lambda gh: setattr(gh, "files", []),
        lambda gh: setattr(gh, "pr", make_pr(draft=True)),
        lambda gh: setattr(gh, "pr", make_pr(user={"login": "orang"})),
        lambda gh: setattr(gh, "comments", [own_command()]),
        lambda gh: setattr(gh, "contents", {(PATH, HEAD): 'msgid "a"\nmsgstr ""\n'}),
    ],
    ids=[
        "ci-berjalan",
        "tanpa-check",
        "nol-berkas",
        "draft",
        "penulis-lain",
        "diproses",
        "tanpa-terjemahan",
    ],
)
def test_normal_holds_send_nothing(mutate):
    """Penahanan normal tidak mengirim pesan dan tidak menulis komentar pemberitahuan."""
    gh = FakeGitHub()
    mutate(gh)
    assert run(gh) == 0
    assert gh.telegram == [] and gh.notifications == []


def test_no_new_translation_sends_nothing():
    """Tanpa terjemahan baru: tanpa pesan."""
    gh = FakeGitHub()
    gh.contents[(PATH, "c" * 40)] = gh.contents[(PATH, HEAD)]
    assert run(gh) == 0
    assert gh.telegram == [] and gh.commands == []


def test_token_expiring_in_29_days_warns_with_command():
    """Sisa 29 hari: peringatan Telegram bersamaan dengan penulisan perintah."""
    gh = FakeGitHub()
    gh.expiry = expiry_in(29)
    assert run(gh) == 0
    assert gh.commands == [POSTED]
    assert len(gh.telegram) == 1
    assert "kedaluwarsa" in gh.telegram[0]["text"]


def test_token_expiring_in_31_days_does_not_warn():
    """Sisa 31 hari: tanpa peringatan."""
    gh = FakeGitHub()
    gh.expiry = expiry_in(31)
    assert run(gh) == 0
    assert gh.commands == [POSTED] and gh.telegram == []


def test_missing_expiry_header_is_skipped():
    """Header masa berlaku tak ada: dilewati."""
    gh = FakeGitHub()
    assert run(gh) == 0
    assert gh.commands == [POSTED] and gh.telegram == []


def test_warning_only_when_command_is_written():
    """Peringatan token tidak dikirim bila PR ditahan."""
    gh = FakeGitHub()
    gh.expiry = expiry_in(5)
    gh.pr = make_pr(draft=True)
    assert run(gh) == 0
    assert gh.telegram == []


def test_telegram_500_keeps_comment_and_exit_code(capsys):
    """Telegram 500: komentar tetap ditulis, exit 0, token Telegram tidak muncul."""
    gh = FakeGitHub()
    gh.telegram_status = 500
    gh.checks = [check("tests", conclusion="failure")]
    assert run(gh) == 0
    assert len(gh.notifications) == 1
    out = capsys.readouterr()
    assert TG_TOKEN not in out.out + out.err
    assert "Telegram gagal" in out.out


def test_telegram_connection_error_is_redacted(capsys):
    """Galat koneksi yang memuat URL bertoken disensor di semua keluaran."""

    class Broken(FakeGitHub):
        def __call__(self, method, url, headers, body):
            if "telegram" in url:
                raise ApiError(f"{method} {url}: koneksi gagal (URLError)")
            return super().__call__(method, url, headers, body)

    gh = Broken()
    gh.checks = [check("tests", conclusion="failure")]
    assert run(gh) == 0
    out = capsys.readouterr()
    assert TG_TOKEN not in out.out + out.err
    assert len(gh.notifications) == 1


def test_missing_telegram_secrets_warn_and_still_comment(capsys):
    """Secret Telegram kosong: peringatan di log, komentar tetap ditulis, exit 0."""
    gh = FakeGitHub()
    gh.checks = [check("tests", conclusion="failure")]
    assert main(env_for(), gh) == 0
    assert gh.telegram == []
    assert len(gh.notifications) == 1
    assert "Telegram tidak dikonfigurasi" in capsys.readouterr().out


def test_script_error_notifies_when_pr_known(capsys):
    """Galat API setelah PR diketahui: exit 1, satu pesan galat tanpa membocorkan token."""
    gh = FakeGitHub()
    gh.fail = {"/files": 500}
    assert run(gh) == 1
    assert len(gh.telegram) == 1
    assert "notif=galat" in gh.notifications[0]
    out = capsys.readouterr()
    assert TOKEN not in out.out + out.err and TG_TOKEN not in out.out + out.err


def test_script_error_before_pr_known_sends_one_message_without_comment():
    """Galat sebelum PR diketahui: satu pesan Telegram, tanpa komentar PR."""
    gh = FakeGitHub()
    gh.fail = {"/pulls": 500}
    assert run(gh) == 1
    assert len(gh.telegram) == 1
    assert gh.posted == []


def test_pr_number_mode_comments_and_reads_head_from_pr():
    """Mode pr_number: PR dibaca langsung dan perintah bertanda kepala PR itu."""
    gh = FakeGitHub()
    assert run(gh, AUTOMERGE_HEAD_SHA="", AUTOMERGE_PR_NUMBER="7") == 0
    assert gh.commands == [POSTED]


def test_pr_number_mode_closed_pr_holds():
    """Mode pr_number: PR yang tidak terbuka ditahan."""
    gh = FakeGitHub()
    gh.pr = make_pr(state="closed")
    assert run(gh, AUTOMERGE_HEAD_SHA="", AUTOMERGE_PR_NUMBER="7") == 0
    assert gh.commands == []


@pytest.mark.parametrize(
    "env",
    [
        {"AUTOMERGE_HEAD_SHA": "", "AUTOMERGE_PR_NUMBER": ""},
        {"AUTOMERGE_PR_NUMBER": "7"},
        {"AUTOMERGE_HEAD_SHA": "", "AUTOMERGE_PR_NUMBER": "abc"},
    ],
    ids=["keduanya-kosong", "keduanya-terisi", "nomor-salah"],
)
def test_head_sha_and_pr_number_exactly_one(env, capsys):
    """Kedua kosong, kedua terisi, atau nomor salah: exit 1 tanpa memanggil API."""
    gh = FakeGitHub()
    assert run(gh, **env) == 1
    assert gh.requests == []
    assert "Galat" in capsys.readouterr().err


def test_old_caller_environment_still_works():
    """Environment pemanggil lama (tanpa input baru) tetap menulis perintah."""
    gh = FakeGitHub()
    assert main(env_for(), gh) == 0
    assert gh.commands == [POSTED]
