"""Pemberitahuan ke manusia: pesan Telegram, penanda komentar PR, dan masa berlaku token."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime

from weblate_automerge.github import ApiError, Transport

TELEGRAM_API = "https://api.telegram.org"
TOKEN_WARN_DAYS = 30
SEBAB = {
    "ci-merah": "CI merah pada PR terjemahan",
    "merge-gagal": "merge gagal setelah satu kali coba ulang",
    "izin-ditolak": "bot merge menolak izin merge",
    "berkas-luar": "PR memuat berkas di luar daftar yang diizinkan",
    "galat": "skrip merge otomatis galat",
}


def redact(text: str, *secrets: str) -> str:
    """Ganti setiap rahasia yang muncul di teks dengan ``***``.

    Args:
        text: Teks yang akan dikeluarkan.
        *secrets: Nilai rahasia; yang kosong dilewati.

    Returns:
        Teks tanpa nilai rahasia.
    """
    for secret in secrets:
        if secret:
            text = text.replace(secret, "***")
    return text


def notification_comment(code: str, head_sha: str) -> str:
    """Susun komentar PR pencatat pemberitahuan, dengan penanda tersembunyi.

    Args:
        code: Kode sebab (kunci ``SEBAB``).
        head_sha: SHA kepala PR.

    Returns:
        Isi komentar; tidak pernah memuat perintah merge.
    """
    return (
        f"Merge otomatis terjemahan butuh tindakan manusia: {SEBAB[code]}.\n\n"
        f"<!-- weblate-automerge notif={code} head={head_sha} -->"
    )


def already_notified(comments: list[dict], code: str, head_sha: str, penulis: str) -> bool:
    """Cek apakah sebab ini sudah diberitahukan untuk kepala PR yang sama.

    Args:
        comments: Komentar PR (kamus dengan ``body`` dan ``user.login``).
        code: Kode sebab.
        head_sha: SHA kepala PR.
        penulis: Login akun bot; penanda dari penulis lain diabaikan.

    Returns:
        ``True`` bila ada komentar milik ``penulis`` berpenanda ``notif=<code> head=<sha>``.
    """
    pattern = re.compile(
        rf"<!--\s*weblate-automerge notif={re.escape(code)} head={re.escape(head_sha)}\s*-->"
    )
    return any(
        ((comment.get("user") or {}).get("login") or "").casefold() == penulis.casefold()
        and pattern.search(comment.get("body") or "")
        for comment in comments
    )


def pr_message(repo: str, number: int, url: str, code: str) -> str:
    """Susun pesan Telegram teks polos untuk satu PR.

    Args:
        repo: ``owner/repo``.
        number: Nomor PR.
        url: Tautan PR.
        code: Kode sebab.

    Returns:
        Teks berisi repo, nomor dan tautan PR, serta sebab tetap (tanpa isi komentar).
    """
    return f"weblate-automerge\nRepo: {repo}\nPR #{number}: {url}\nSebab: {SEBAB[code]}"


def input_message(repo: str, reference: str, code: str) -> str:
    """Susun pesan Telegram teks polos untuk galat yang belum punya tautan PR.

    Args:
        repo: ``owner/repo``.
        reference: Masukan yang menunjuk PR, mis. ``PR #7`` atau ``SHA <sha>``.
        code: Kode sebab.

    Returns:
        Teks berisi repo, masukan, dan sebab tetap.
    """
    return f"weblate-automerge\nRepo: {repo}\nMasukan: {reference}\nSebab: {SEBAB[code]}"


def token_days_left(value: str | None, now: datetime | None = None) -> float | None:
    """Hitung sisa hari masa berlaku token dari header GitHub.

    Args:
        value: Nilai header, mis. ``2027-12-19 03:49:18 UTC``; ``None`` bila tak ada.
        now: Waktu sekarang (UTC) untuk uji; bawaan jam sistem.

    Returns:
        Sisa hari (boleh pecahan), atau ``None`` bila header kosong atau tak terbaca.
    """
    if not value:
        return None
    try:
        expires = datetime.strptime(value.strip(), "%Y-%m-%d %H:%M:%S %Z").replace(tzinfo=UTC)
    except ValueError:
        return None
    return (expires - (now or datetime.now(UTC))).total_seconds() / 86400


def send_telegram(transport: Transport, token: str, chat_id: str, text: str) -> None:
    """Kirim satu pesan teks polos lewat Bot API Telegram.

    Args:
        transport: Pengirim HTTP; sengaja bukan klien GitHub agar token GitHub
            tidak ikut terkirim.
        token: Token bot Telegram; tidak pernah muncul di pesan galat.
        chat_id: Id obrolan tujuan.
        text: Isi pesan.

    Raises:
        ApiError: Bila koneksi gagal atau Telegram menjawab bukan 200; pesannya
            sudah disensor.
    """
    body = json.dumps({"chat_id": chat_id, "text": text, "disable_web_page_preview": True})
    headers = {"Content-Type": "application/json", "User-Agent": "weblate-automerge"}
    try:
        result = transport("POST", f"{TELEGRAM_API}/bot{token}/sendMessage", headers, body.encode())
    except ApiError as exc:
        raise ApiError(redact(str(exc), token)) from None
    if result[0] != 200:
        raise ApiError(f"POST telegram sendMessage: status {result[0]}")
