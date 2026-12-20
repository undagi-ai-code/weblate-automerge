"""Uji end-to-end penilai merge lewat GitHub palsu."""

from pathlib import Path

import pytest

from tests.fakes import (
    BASE_SHA,
    HEAD,
    MERGE_BASE,
    PATH,
    PO_HEADER,
    POSTED,
    TOKEN,
    FakeGitHub,
    check,
    comment,
    env_for,
    make_pr,
)
from weblate_automerge.cli import main

FIXTURES = Path(__file__).parent / "fixtures" / "pr13"


def run(gh, **env):
    """Jalankan main dengan GitHub palsu; kembalikan exit code."""
    return main(env_for(**env), gh, sleep=lambda seconds: None)


def test_all_conditions_met_comments_once(capsys):
    """Semua syarat lolos menghasilkan tepat satu komentar perintah."""
    gh = FakeGitHub()
    assert run(gh) == 0
    assert gh.commands == [POSTED]


def test_custom_command_is_posted_verbatim():
    """Nilai perintah dikirim persis."""
    gh = FakeGitHub()
    assert run(gh, AUTOMERGE_PERINTAH="/ocabot merge minor") == 0
    assert gh.commands == ["/ocabot merge minor\n<!-- weblate-automerge head=" + HEAD + " -->"]


def test_new_translation_mixed_with_empty_strings_merges():
    """Terjemahan baru bercampur string kosong tetap lolos."""
    gh = FakeGitHub()
    gh.contents[(PATH, HEAD)] = PO_HEADER + 'msgid "Hello"\nmsgstr "Halo"\n\nmsgid "Z"\nmsgstr ""\n'
    assert run(gh) == 0
    assert gh.commands == [POSTED]


def test_new_po_file_with_translations_merges():
    """Berkas .po baru yang terisi lolos."""
    gh = FakeGitHub()
    gh.files = [{"filename": PATH, "status": "added"}]
    del gh.contents[(PATH, MERGE_BASE)]
    assert run(gh) == 0
    assert gh.commands == [POSTED]


def test_new_empty_po_file_merges():
    """Berkas .po baru yang seluruh msgstr-nya kosong lolos."""
    gh = FakeGitHub()
    gh.files = [{"filename": PATH, "status": "added"}]
    del gh.contents[(PATH, MERGE_BASE)]
    gh.contents[(PATH, HEAD)] = PO_HEADER + 'msgid "Hello"\nmsgstr ""\n'
    assert run(gh) == 0
    assert gh.commands == [POSTED]


def test_new_empty_entry_in_old_file_merges():
    """Teks sumber baru yang kosong pada .po lama lolos."""
    gh = FakeGitHub()
    base = gh.contents[(PATH, MERGE_BASE)]
    gh.contents[(PATH, HEAD)] = base + '\nmsgid "Baru"\nmsgstr ""\n'
    assert run(gh) == 0
    assert gh.commands == [POSTED]


def test_pending_codecov_is_ignored():
    """Check aplikasi lain yang tertunda diabaikan."""
    gh = FakeGitHub()
    gh.checks.append(check("codecov/project", status="in_progress", conclusion=None, app="codecov"))
    gh.statuses = [{"context": "ci/x", "state": "pending"}]
    assert run(gh) == 0
    assert gh.commands == [POSTED]


def test_pagination_reads_all_pages():
    """Daftar berkas dibaca semua halaman; berkas tak sah di halaman 2 menahan."""
    gh = FakeGitHub()
    gh.files = [{"filename": PATH, "status": "modified"}] * 100 + [
        {"filename": "mod_a/i18n/x.pot", "status": "modified"}
    ]
    assert run(gh) == 0
    assert gh.commands == []


def test_pr13_data_yields_merge_decision(capsys):
    """Data PR 13: satu modul bertambah tiga terjemahan, modul lain hanya format ulang."""
    leave = "ssi_school_student_leave/i18n/id.po"
    ou = "ssi_school_student_leave_operating_unit/i18n/id.po"
    gh = FakeGitHub()
    gh.files = [{"filename": leave, "status": "modified"}, {"filename": ou, "status": "modified"}]
    gh.contents = {
        (leave, MERGE_BASE): (FIXTURES / "leave.base.po").read_text(),
        (leave, HEAD): (FIXTURES / "leave.head.po").read_text(),
        (ou, MERGE_BASE): (FIXTURES / "ou.base.po").read_text(),
        (ou, HEAD): (FIXTURES / "ou.head.po").read_text(),
    }
    assert run(gh) == 0
    assert gh.commands == [POSTED]


def test_pr13_format_only_module_alone_is_held(capsys):
    """Modul PR 13 yang hanya berubah header ditahan karena syarat 7."""
    ou = "ssi_school_student_leave_operating_unit/i18n/id.po"
    gh = FakeGitHub()
    gh.files = [{"filename": ou, "status": "modified"}]
    gh.contents = {
        (ou, MERGE_BASE): (FIXTURES / "ou.base.po").read_text(),
        (ou, HEAD): (FIXTURES / "ou.head.po").read_text(),
    }
    assert run(gh) == 0
    assert gh.commands == []
    assert "syarat 7" in capsys.readouterr().out


def held_cases():
    """Daftar (nama, fungsi pengubah, nomor syarat) untuk kasus ditahan."""

    def po(base, head):
        def mutate(gh):
            gh.contents[(PATH, MERGE_BASE)] = PO_HEADER + base
            gh.contents[(PATH, HEAD)] = PO_HEADER + head

        return mutate

    def pr(**over):
        return lambda gh: setattr(gh, "pr", make_pr(**over))

    def files(*items):
        return lambda gh: setattr(gh, "files", [{"filename": n, "status": s} for n, s in items])

    def checks(*items):
        return lambda gh: setattr(gh, "checks", list(items))

    cases = [
        ("draft", pr(draft=True), 1),
        ("tanpa PR terbuka", lambda gh: setattr(gh, "pulls_for_sha", []), 1),
        ("PR tertutup", lambda gh: setattr(gh, "pulls_for_sha", [make_pr(state="closed")]), 1),
        ("dua PR", lambda gh: setattr(gh, "pulls_for_sha", [make_pr(), make_pr(number=8)]), 1),
        ("penulis lain", pr(user={"login": "orang"}), 2),
        (
            "fork",
            pr(head={"sha": HEAD, "ref": "weblate-14.0", "repo": {"full_name": "fork/mod"}}),
            2,
        ),
        (
            "fork terhapus",
            pr(head={"sha": HEAD, "ref": "weblate-14.0", "repo": None}),
            2,
        ),
        (
            "dasar 15.0 kepala weblate-14.0",
            pr(base={"sha": BASE_SHA, "ref": "15.0", "repo": {"full_name": "org/mod"}}),
            3,
        ),
        (
            "dasar master",
            pr(
                base={"sha": BASE_SHA, "ref": "master", "repo": {"full_name": "org/mod"}},
                head={"sha": HEAD, "ref": "weblate-master", "repo": {"full_name": "org/mod"}},
            ),
            3,
        ),
        (
            "kepala bukan weblate",
            pr(head={"sha": HEAD, "ref": "feature", "repo": {"full_name": "org/mod"}}),
            3,
        ),
        ("berkas pot", files((PATH, "modified"), ("mod_a/i18n/mod_a.pot", "modified")), 4),
        ("manifest", files((PATH, "modified"), ("mod_a/__manifest__.py", "modified")), 4),
        ("berkas terhapus", files((PATH, "modified"), ("mod_b/i18n/id.po", "removed")), 4),
        ("berkas dinamai ulang", files((PATH, "renamed")), 4),
        ("po di kedalaman lain", files(("a/b/i18n/id.po", "modified")), 4),
        ("nol berkas", files(), 4),
        ("check merah", checks(check("tests", conclusion="failure")), 5),
        ("check berjalan", checks(check("tests", status="in_progress", conclusion=None)), 5),
        ("check dibatalkan", checks(check("tests", conclusion="cancelled")), 5),
        ("nol check actions", checks(check("codecov/patch", app="codecov")), 5),
        ("nol check sama sekali", checks(), 5),
        (
            "codecov gagal",
            checks(check("tests"), check("codecov/patch", conclusion="failure", app="codecov")),
            5,
        ),
        (
            "status gagal",
            lambda gh: setattr(gh, "statuses", [{"context": "x", "state": "failure"}]),
            5,
        ),
        (
            "status error",
            lambda gh: setattr(gh, "statuses", [{"context": "x", "state": "error"}]),
            5,
        ),
        (
            "komentar ocabot",
            lambda gh: setattr(
                gh, "comments", [comment("tolong /ocabot merge major", "rekan", "MEMBER")]
            ),
            6,
        ),
        (
            "hanya format ulang",
            po('msgid "Hello"\nmsgstr "Halo"\n', 'msgid "Hello"\nmsgstr ""\n"Halo"\n'),
            7,
        ),
        (
            "hanya fuzzy",
            po('msgid "Hello"\nmsgstr ""\n', '#, fuzzy\nmsgid "Hello"\nmsgstr "Halo"\n'),
            7,
        ),
        (
            "hanya pengosongan",
            po('msgid "Hello"\nmsgstr "Halo"\n', 'msgid "Hello"\nmsgstr ""\n'),
            7,
        ),
        (
            "hanya entri lama menjadi fuzzy",
            po('msgid "Hello"\nmsgstr "Halo"\n', '#, fuzzy\nmsgid "Hello"\nmsgstr "Halo2"\n'),
            7,
        ),
    ]
    return cases


@pytest.mark.parametrize(
    ("name", "mutate", "syarat"), held_cases(), ids=lambda v: v if isinstance(v, str) else ""
)
def test_single_condition_failure_holds(name, mutate, syarat, capsys):
    """Tiap syarat yang gagal sendirian menahan PR: nol komentar, exit 0, alasan tertulis."""
    gh = FakeGitHub()
    mutate(gh)
    assert run(gh) == 0
    assert gh.commands == []
    assert f"syarat {syarat}" in capsys.readouterr().out


def test_head_changed_before_comment_holds(capsys):
    """Kepala PR berubah sebelum berkomentar menahan."""
    gh = FakeGitHub()
    gh.later_pr = make_pr(
        head={"sha": "d" * 40, "ref": "weblate-14.0", "repo": {"full_name": "org/mod"}}
    )
    assert run(gh) == 0
    assert gh.commands == []
    assert "berubah" in capsys.readouterr().out


def test_dry_run_never_comments(capsys):
    """Dry run tidak menulis komentar walau semua syarat lolos."""
    gh = FakeGitHub()
    assert run(gh, AUTOMERGE_DRY_RUN="true") == 0
    assert gh.commands == []
    assert "Dry run" in capsys.readouterr().out


def test_summary_file_receives_reason(tmp_path):
    """Alasan penahanan juga ditulis ke GITHUB_STEP_SUMMARY."""
    summary = tmp_path / "summary.md"
    gh = FakeGitHub()
    gh.pr = make_pr(draft=True)
    assert run(gh, GITHUB_STEP_SUMMARY=str(summary)) == 0
    assert "syarat 1" in summary.read_text()


def test_api_500_exits_1_without_comment_or_token(capsys, tmp_path):
    """API 500 membuat exit 1, nol komentar, dan token tidak muncul."""
    gh = FakeGitHub()
    gh.fail = {"/files": 500}
    summary = tmp_path / "s.md"
    assert run(gh, GITHUB_STEP_SUMMARY=str(summary)) == 1
    out = capsys.readouterr()
    assert gh.commands == []
    assert TOKEN not in out.out + out.err
    assert not summary.exists() or TOKEN not in summary.read_text()


def test_comment_post_failure_exits_1(capsys):
    """Gagal menulis komentar menjadi exit 1 tanpa membocorkan token."""

    class Failing(FakeGitHub):
        def __call__(self, method, url, headers, body):
            if method == "POST":
                return 403, b"{}"
            return super().__call__(method, url, headers, body)

    assert run(Failing()) == 1
    out = capsys.readouterr()
    assert TOKEN not in out.out + out.err


def test_broken_po_exits_1_without_comment(capsys):
    """Berkas .po rusak membuat exit 1 dan nol komentar."""
    gh = FakeGitHub()
    gh.contents[(PATH, HEAD)] = "ini bukan berkas po\n"
    assert run(gh) == 1
    assert gh.commands == []
    assert TOKEN not in capsys.readouterr().err


def test_token_only_in_authorization_header():
    """Token hanya muncul di header Authorization, tidak di URL atau badan."""
    gh = FakeGitHub()
    run(gh)
    for _method, url, headers, body in gh.requests:
        assert TOKEN not in url
        assert TOKEN not in (body or b"").decode()
        assert headers["Authorization"] == f"Bearer {TOKEN}"


@pytest.mark.parametrize(
    "env",
    [
        {"AUTOMERGE_HEAD_SHA": "xyz"},
        {"AUTOMERGE_TOKEN": ""},
        {"GITHUB_REPOSITORY": "bad"},
        {"AUTOMERGE_PERINTAH": " "},
    ],
)
def test_invalid_config_exits_1(env, capsys):
    """Konfigurasi tidak valid menghasilkan exit 1."""
    gh = FakeGitHub()
    assert run(gh, **env) == 1
    assert gh.requests == []
    assert "Galat" in capsys.readouterr().err
