"""Syarat merge otomatis: logika murni, terpisah dari pemanggilan API."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Protocol

from weblate_automerge.translations import has_new_translation

PO_PATH = re.compile(r"^[^/]+/i18n/[^/]+\.po$")
BASE_BRANCH = re.compile(r"^\d+\.0$")
ALLOWED_FILE_STATUS = {"added", "modified"}
GOOD_CONCLUSIONS = {"success", "skipped", "neutral"}
BAD_STATUS_STATES = {"failure", "error"}
OCABOT_MARKER = "/ocabot merge"
ACTIONS_APP = "github-actions"


class Source(Protocol):
    """Sumber data PR; implementasi nyata memanggil API GitHub."""

    def files(self) -> list[dict[str, Any]]:
        """Berkas PR (``filename``, ``status``) dari semua halaman."""

    def check_runs(self) -> list[dict[str, Any]]:
        """Check-run pada kepala PR dari semua halaman."""

    def statuses(self) -> list[dict[str, Any]]:
        """Commit status terbaru per konteks pada kepala PR."""

    def comments(self) -> list[str]:
        """Isi seluruh komentar PR."""

    def po_text(self, path: str, base: bool) -> str | None:
        """Isi ``.po`` di merge base (``base=True``) atau kepala; ``None`` bila tak ada."""


@dataclass(frozen=True)
class Decision:
    """Hasil penilaian PR.

    Attributes:
        merge: ``True`` bila semua syarat terpenuhi.
        reasons: Alasan penahanan; kosong bila ``merge``.
    """

    merge: bool
    reasons: list[str] = field(default_factory=list)


def _hold(reason: str) -> Decision:
    """Bangun keputusan ditahan dengan satu alasan."""
    return Decision(False, [reason])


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
            return _hold(f"syarat 4: berkas {name} berstatus {item.get('status')}")
        if not PO_PATH.fullmatch(name):
            return _hold(f"syarat 4: berkas {name} bukan modul/i18n/*.po")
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
            return _hold(f"syarat 5: check {run.get('name')} {run.get('conclusion')}")
    for run in check_runs:
        if run in actions or run.get("status") != "completed":
            continue
        if run.get("conclusion") not in GOOD_CONCLUSIONS:
            return _hold(f"syarat 5: check {run.get('name')} {run.get('conclusion')}")
    for status in statuses:
        if status.get("state") in BAD_STATUS_STATES:
            return _hold(f"syarat 5: status {status.get('context')} {status.get('state')}")
    return Decision(True)


def check_comments(comments: list[str]) -> Decision:
    """Nilai syarat 6: belum ada perintah ocabot merge dari siapa pun.

    Args:
        comments: Isi seluruh komentar PR.

    Returns:
        ``Decision`` lolos atau ditahan.
    """
    if any(OCABOT_MARKER in body for body in comments):
        return _hold("syarat 6: PR sudah punya komentar /ocabot merge")
    return Decision(True)


def check_translations(source: Source, files: list[dict[str, Any]]) -> Decision:
    """Nilai syarat 7: ada terjemahan baru atau berubah.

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
        if has_new_translation(source.po_text(path, base=True), head_text):
            return Decision(True)
    return _hold("syarat 7: tidak ada terjemahan baru atau berubah")


def evaluate(pr: dict[str, Any], source: Source, penulis: str) -> Decision:
    """Nilai seluruh syarat 1 sampai 7 berurutan; yang pertama gagal menahan.

    Args:
        pr: Objek PR dari API.
        source: Sumber data berkas, check, komentar, dan isi ``.po``.
        penulis: Login akun bot yang diizinkan.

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
    decision = check_comments(source.comments())
    if not decision.merge:
        return decision
    return check_translations(source, files)
