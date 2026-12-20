"""Syarat merge otomatis: logika murni, terpisah dari pemanggilan API."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Protocol

from weblate_automerge.translations import has_new_content

PO_PATH = re.compile(r"^[^/]+/i18n/[^/]+\.po$")
BASE_BRANCH = re.compile(r"^\d+\.0$")
ALLOWED_FILE_STATUS = {"added", "modified"}
GOOD_CONCLUSIONS = {"success", "skipped", "neutral"}
BAD_STATUS_STATES = {"failure", "error"}
OCABOT_MARKER = "/ocabot merge"
COMMAND_MARKER = re.compile(r"<!--\s*weblate-automerge head=([0-9a-f]{40})\s*-->")
RETRYABLE_REPLIES = (
    "your merge command was aborted due to failed check(s)",
    "the merge process could not start",
    "the merge process could not be finalized",
)
PERMISSION_REPLY = "you are not allowed to merge"
ACTIONS_APP = "github-actions"
TRUSTED_ASSOCIATIONS = {"OWNER", "MEMBER", "COLLABORATOR"}


class Source(Protocol):
    """Sumber data PR; implementasi nyata memanggil API GitHub."""

    def files(self) -> list[dict[str, Any]]:
        """Berkas PR (``filename``, ``status``) dari semua halaman."""

    def check_runs(self) -> list[dict[str, Any]]:
        """Check-run pada kepala PR dari semua halaman."""

    def statuses(self) -> list[dict[str, Any]]:
        """Commit status terbaru per konteks pada kepala PR."""

    def comments(self) -> list[dict[str, Any]]:
        """Komentar PR berurutan waktu, dibaca segar dari API pada setiap panggilan.

        Setiap kamus memuat ``body``, ``user.login``, dan ``author_association``.
        """

    def po_text(self, path: str, base: bool) -> str | None:
        """Isi ``.po`` di merge base (``base=True``) atau kepala; ``None`` bila tak ada."""


@dataclass(frozen=True)
class Decision:
    """Hasil penilaian PR.

    Attributes:
        merge: ``True`` bila semua syarat terpenuhi.
        reasons: Alasan penahanan; kosong bila ``merge``.
        notify: Kode sebab yang perlu diberitahukan ke manusia (``ci-merah``,
            ``berkas-luar``, ``merge-gagal``, ``izin-ditolak``); ``None`` untuk
            penahanan yang normal.
    """

    merge: bool
    reasons: list[str] = field(default_factory=list)
    notify: str | None = None


def _hold(reason: str, notify: str | None = None) -> Decision:
    """Bangun keputusan ditahan dengan satu alasan dan kode pemberitahuan opsional."""
    return Decision(False, [reason], notify)


def command_comment(perintah: str, head_sha: str) -> str:
    """Susun isi komentar perintah merge beserta penanda tersembunyinya.

    Args:
        perintah: Perintah merge, mis. ``/ocabot merge patch``.
        head_sha: SHA kepala PR yang dinilai.

    Returns:
        Perintah di baris pertama dan komentar HTML penanda di baris terpisah.
    """
    return f"{perintah}\n<!-- weblate-automerge head={head_sha} -->"


def check_pull_request(pr: dict[str, Any], penulis: str) -> Decision:
    """Nilai syarat 1 sampai 3 dari metadata PR.

    Args:
        pr: Objek PR dari API (``draft``, ``user``, ``head``, ``base``).
        penulis: Login akun bot yang diizinkan.

    Returns:
        ``Decision`` lolos atau ditahan dengan alasan syarat pertama yang gagal.
    """
    if pr.get("draft"):
        return _hold("syarat 1: PR masih draft")
    if (pr.get("user") or {}).get("login") != penulis:
        return _hold(f"syarat 2: penulis PR bukan {penulis}")
    head_repo = ((pr.get("head") or {}).get("repo") or {}).get("full_name")
    base_repo = ((pr.get("base") or {}).get("repo") or {}).get("full_name")
    if not head_repo or head_repo != base_repo:
        return _hold("syarat 2: PR berasal dari fork")
    base_ref = (pr.get("base") or {}).get("ref") or ""
    head_ref = (pr.get("head") or {}).get("ref") or ""
    if not BASE_BRANCH.fullmatch(base_ref):
        return _hold(f"syarat 3: branch dasar {base_ref!r} bukan NN.0")
    if head_ref != f"weblate-{base_ref}":
        return _hold(f"syarat 3: branch kepala {head_ref!r} bukan weblate-{base_ref}")
    return Decision(True)


def check_files(files: list[dict[str, Any]]) -> Decision:
    """Nilai syarat 4: hanya ``.po`` modul yang ditambah atau diubah.

    Args:
        files: Daftar berkas PR (``filename``, ``status``).

    Returns:
        ``Decision`` lolos atau ditahan.
    """
    if not files:
        return _hold("syarat 4: PR tidak memuat berkas")
    for item in files:
        name = item.get("filename", "")
        if item.get("status") not in ALLOWED_FILE_STATUS:
            return _hold(f"syarat 4: berkas {name} berstatus {item.get('status')}", "berkas-luar")
        if not PO_PATH.fullmatch(name):
            return _hold(f"syarat 4: berkas {name} bukan modul/i18n/*.po", "berkas-luar")
    return Decision(True)


def check_ci(check_runs: list[dict[str, Any]], statuses: list[dict[str, Any]]) -> Decision:
    """Nilai syarat 5: seluruh check milik github-actions hijau.

    Args:
        check_runs: Check-run pada kepala PR.
        statuses: Commit status terbaru per konteks.

    Returns:
        ``Decision`` lolos atau ditahan. Check aplikasi lain yang gagal dan
        commit status gagal menahan; yang tertunda diabaikan.
    """
    actions = [c for c in check_runs if (c.get("app") or {}).get("slug") == ACTIONS_APP]
    if not actions:
        return _hold("syarat 5: belum ada check-run github-actions")
    for run in actions:
        if run.get("status") != "completed":
            return _hold(f"syarat 5: check {run.get('name')} belum selesai")
        if run.get("conclusion") not in GOOD_CONCLUSIONS:
            return _hold(f"syarat 5: check {run.get('name')} {run.get('conclusion')}", "ci-merah")
    for run in check_runs:
        if run in actions or run.get("status") != "completed":
            continue
        if run.get("conclusion") not in GOOD_CONCLUSIONS:
            return _hold(f"syarat 5: check {run.get('name')} {run.get('conclusion')}", "ci-merah")
    for status in statuses:
        if status.get("state") in BAD_STATUS_STATES:
            return _hold(
                f"syarat 5: status {status.get('context')} {status.get('state')}", "ci-merah"
            )
    return Decision(True)


def _mentions(body: str, login: str) -> bool:
    """Cek apakah teks menyebut ``@login`` sebagai nama utuh, tanpa beda huruf besar-kecil.

    Args:
        body: Isi komentar.
        login: Login yang dicari.

    Returns:
        ``True`` bila ``@login`` muncul dan tidak diikuti atau didahului karakter nama
        (``@login-x`` tidak cocok).
    """
    pattern = rf"(?<![A-Za-z0-9_-])@{re.escape(login)}(?![A-Za-z0-9_-])"
    return re.search(pattern, body, re.IGNORECASE) is not None


def _classify_comment(comment: dict[str, Any], ocabot: str, penulis: str) -> tuple[str, str]:
    """Golongkan satu komentar PR untuk syarat 6, mengabaikan penulis yang tak berhak.

    Args:
        comment: Kamus komentar (``body``, ``user.login``, ``author_association``).
        ocabot: Login akun yang dipakai ocabot menulis balasan.
        penulis: Login akun bot yang diizinkan menulis perintah bertanda.

    Returns:
        Pasangan ``(jenis, rincian)``. Jenis: ``retry`` atau ``izin`` (balasan gagal
        ocabot yang menyebut ``@penulis``), ``own`` (perintah bertanda dari ``penulis``;
        rincian = SHA kepala), ``human`` (perintah tanpa penanda dari ``penulis`` atau
        dari OWNER/MEMBER/COLLABORATOR), atau ``other`` (termasuk semua komentar orang
        luar atau yang ``user``/``author_association``-nya kosong). Isi komentar hanya
        dibaca sebagai data.
    """
    body = comment.get("body") or ""
    login = ((comment.get("user") or {}).get("login") or "").casefold()
    association = (comment.get("author_association") or "").upper()
    lowered = body.lower()
    if login and login == ocabot.casefold() and _mentions(body, penulis):
        if PERMISSION_REPLY in lowered:
            return "izin", ""
        if any(text in lowered for text in RETRYABLE_REPLIES):
            return "retry", ""
    if OCABOT_MARKER not in body or not login:
        return "other", ""
    if login == penulis.casefold():
        match = COMMAND_MARKER.search(body)
        return ("own", match.group(1)) if match else ("human", "")
    if association in TRUSTED_ASSOCIATIONS:
        return "human", ""
    return "other", ""


def check_comments(
    comments: list[dict[str, Any]], head_sha: str, ocabot: str, penulis: str
) -> Decision:
    """Nilai syarat 6: perintah merge belum ada, atau satu kali coba ulang masih boleh.

    Args:
        comments: Komentar PR berurutan waktu (``body``, ``user.login``,
            ``author_association``).
        head_sha: SHA kepala PR yang dinilai.
        ocabot: Login akun yang dipakai ocabot menulis balasan.
        penulis: Login akun bot yang diizinkan; komentar orang luar diabaikan.

    Returns:
        ``Decision`` lolos bila belum ada perintah untuk kepala ini, atau baru satu
        perintah yang sudah dibalas gagal oleh ocabot (coba ulang). Ditahan bila ada
        perintah manusia tepercaya, perintah yang belum dibalas, atau dua perintah sudah
        gagal (``merge-gagal``); penolakan izin ditahan dengan ``izin-ditolak``.
    """
    events = [_classify_comment(comment, ocabot, penulis) for comment in comments]
    if any(kind == "human" for kind, _ in events):
        return _hold("syarat 6: PR sudah punya komentar /ocabot merge dari manusia")
    failures = [
        (index, kind) for index, (kind, _) in enumerate(events) if kind in ("retry", "izin")
    ]
    commands = [(index, sha) for index, (kind, sha) in enumerate(events) if kind == "own"]
    for index, sha in commands:
        if sha != head_sha and not any(f_index > index for f_index, _ in failures):
            return _hold("syarat 6: perintah merge untuk kepala PR lama masih diproses")
    current = [index for index, sha in commands if sha == head_sha]
    if not current:
        return Decision(True)
    after = [kind for index, kind in failures if index > current[-1]]
    if not after:
        return _hold("syarat 6: perintah merge sedang diproses ocabot")
    if "izin" in after:
        return _hold("syarat 6: ocabot menolak izin merge", "izin-ditolak")
    if len(current) >= 2:
        return _hold("syarat 6: merge gagal lagi setelah coba ulang", "merge-gagal")
    return Decision(True)


def check_translations(source: Source, files: list[dict[str, Any]]) -> Decision:
    """Nilai syarat 7: ada berkas, teks sumber, atau terjemahan baru.

    Args:
        source: Sumber isi ``.po``.
        files: Daftar berkas PR yang sudah lolos syarat 4.

    Returns:
        ``Decision`` lolos atau ditahan.

    Raises:
        PoParseError: Bila ada ``.po`` yang tidak dapat diurai.
    """
    for item in files:
        path = item["filename"]
        head_text = source.po_text(path, base=False)
        if head_text is None:
            continue
        if has_new_content(source.po_text(path, base=True), head_text):
            return Decision(True)
    return _hold("syarat 7: tidak ada teks baru maupun terjemahan yang berubah")


def evaluate(
    pr: dict[str, Any], source: Source, penulis: str, ocabot: str = "andhit-r"
) -> Decision:
    """Nilai seluruh syarat 1 sampai 7 berurutan; yang pertama gagal menahan.

    Args:
        pr: Objek PR dari API.
        source: Sumber data berkas, check, komentar, dan isi ``.po``.
        penulis: Login akun bot yang diizinkan.
        ocabot: Login akun yang dipakai ocabot menulis balasan.

    Returns:
        ``Decision`` akhir.

    Raises:
        PoParseError: Bila ada ``.po`` yang tidak dapat diurai.
    """
    decision = check_pull_request(pr, penulis)
    if not decision.merge:
        return decision
    files = source.files()
    decision = check_files(files)
    if not decision.merge:
        return decision
    decision = check_ci(source.check_runs(), source.statuses())
    if not decision.merge:
        return decision
    decision = check_comments(source.comments(), pr["head"]["sha"], ocabot, penulis)
    if not decision.merge:
        return decision
    return check_translations(source, files)
