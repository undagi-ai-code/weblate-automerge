"""Orkestrasi: baca konfigurasi dari environment, nilai PR, berkomentar, dan memberi tahu."""

from __future__ import annotations

import os
import re
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from weblate_automerge.github import ApiError, GitHubClient, PullSource, Transport, urllib_transport
from weblate_automerge.notify import (
    TOKEN_WARN_DAYS,
    already_notified,
    input_message,
    notification_comment,
    pr_message,
    redact,
    send_telegram,
    token_days_left,
)
from weblate_automerge.policy import check_comments, command_comment, evaluate
from weblate_automerge.translations import PoParseError

SHA_PATTERN = re.compile(r"^[0-9a-f]{40}$")
REPO_PATTERN = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
NUMBER_PATTERN = re.compile(r"^[1-9][0-9]{0,9}$")
DEFAULT_API_URL = "https://api.github.com"
DEFAULT_SERVER_URL = "https://github.com"
DEFAULT_OCABOT = "andhit-r"


class ConfigError(Exception):
    """Konfigurasi environment tidak valid."""


@dataclass(frozen=True)
class Config:
    """Konfigurasi satu eksekusi.

    Attributes:
        repo: ``owner/repo`` tempat PR berada.
        head_sha: SHA kepala PR yang dinilai; kosong bila PR ditunjuk lewat nomor.
        pr_number: Nomor PR; ``None`` bila PR dicari lewat ``head_sha``.
        token: Token untuk API dan berkomentar.
        penulis: Login akun bot yang diizinkan.
        perintah: Isi komentar merge.
        dry_run: Bila ``True`` hanya melaporkan.
        api_url: URL dasar API GitHub.
        server_url: URL dasar situs GitHub, untuk tautan PR di pesan.
        ocabot: Login akun yang dipakai ocabot menulis balasan.
        telegram_token: Token bot Telegram; kosong berarti pemberitahuan Telegram mati.
        telegram_chat_id: Id obrolan Telegram tujuan.
    """

    repo: str
    head_sha: str
    pr_number: int | None
    token: str
    penulis: str
    perintah: str
    dry_run: bool
    api_url: str
    server_url: str = DEFAULT_SERVER_URL
    ocabot: str = DEFAULT_OCABOT
    telegram_token: str = ""
    telegram_chat_id: str = ""

    @property
    def secrets(self) -> tuple[str, str]:
        """Rahasia yang wajib disensor di semua keluaran."""
        return (self.token, self.telegram_token)


def load_config(env: Mapping[str, str]) -> Config:
    """Baca dan validasi konfigurasi dari environment.

    Args:
        env: Variabel environment (``AUTOMERGE_*``, ``GITHUB_REPOSITORY``,
            ``GITHUB_API_URL``, ``GITHUB_SERVER_URL``).

    Returns:
        Konfigurasi tervalidasi.

    Raises:
        ConfigError: Bila ada nilai wajib hilang, bentuknya salah, atau ``head_sha``
            dan ``pr_number`` sama-sama kosong atau sama-sama terisi.
    """
    repo = env.get("GITHUB_REPOSITORY", "")
    if not REPO_PATTERN.fullmatch(repo):
        raise ConfigError("GITHUB_REPOSITORY tidak valid")
    head_sha = env.get("AUTOMERGE_HEAD_SHA", "").strip().lower()
    number_text = env.get("AUTOMERGE_PR_NUMBER", "").strip()
    if bool(head_sha) == bool(number_text):
        raise ConfigError("tepat satu dari head_sha atau pr_number wajib diisi")
    if head_sha and not SHA_PATTERN.fullmatch(head_sha):
        raise ConfigError("head_sha harus SHA commit 40 digit heksadesimal")
    if number_text and not NUMBER_PATTERN.fullmatch(number_text):
        raise ConfigError("pr_number harus bilangan bulat positif")
    token = env.get("AUTOMERGE_TOKEN", "")
    if not token:
        raise ConfigError("token wajib diisi")
    penulis = env.get("AUTOMERGE_PENULIS", "").strip()
    perintah = env.get("AUTOMERGE_PERINTAH", "").strip()
    if not penulis or not perintah:
        raise ConfigError("penulis dan perintah tidak boleh kosong")
    return Config(
        repo=repo,
        head_sha=head_sha,
        pr_number=int(number_text) if number_text else None,
        token=token,
        penulis=penulis,
        perintah=perintah,
        dry_run=env.get("AUTOMERGE_DRY_RUN", "false").strip().lower() == "true",
        api_url=env.get("GITHUB_API_URL") or DEFAULT_API_URL,
        server_url=(env.get("GITHUB_SERVER_URL") or DEFAULT_SERVER_URL).rstrip("/"),
        ocabot=env.get("AUTOMERGE_OCABOT", "").strip() or DEFAULT_OCABOT,
        telegram_token=env.get("AUTOMERGE_TELEGRAM_TOKEN", "").strip(),
        telegram_chat_id=env.get("AUTOMERGE_TELEGRAM_CHAT_ID", "").strip(),
    )


def _report(message: str, env: Mapping[str, str], secrets: tuple[str, ...] = ()) -> None:
    """Tulis pesan ke log dan ``GITHUB_STEP_SUMMARY``.

    Args:
        message: Teks laporan.
        env: Environment, dipakai untuk menemukan berkas ringkasan.
        secrets: Rahasia yang disensor bila kebetulan muncul di pesan.
    """
    message = redact(message, *secrets)
    print(message)
    summary = env.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as handle:
            handle.write(message + "\n")


def _warn(message: str, env: Mapping[str, str], secrets: tuple[str, ...]) -> None:
    """Tulis peringatan ke log (anotasi Actions) dan ringkasan, tanpa mengubah exit code.

    Args:
        message: Teks peringatan.
        env: Environment untuk berkas ringkasan.
        secrets: Rahasia yang disensor.
    """
    _report(f"::warning::{message}", env, secrets)


def _send_telegram(config: Config, transport: Transport, env: Mapping[str, str], text: str) -> None:
    """Kirim pesan Telegram bila dikonfigurasi; kegagalan hanya menjadi peringatan.

    Args:
        config: Konfigurasi eksekusi.
        transport: Pengirim HTTP.
        env: Environment untuk laporan.
        text: Isi pesan.
    """
    if not (config.telegram_token and config.telegram_chat_id):
        _warn("Telegram tidak dikonfigurasi; pesan tidak dikirim", env, config.secrets)
        return
    try:
        send_telegram(transport, config.telegram_token, config.telegram_chat_id, text)
    except ApiError as exc:
        _warn(f"Telegram gagal: {exc}", env, config.secrets)


def _notify(
    client: GitHubClient,
    source: PullSource,
    config: Config,
    transport: Transport,
    env: Mapping[str, str],
    pr: dict[str, Any],
    code: str,
) -> None:
    """Beri tahu manusia satu kali per sebab per kepala PR: Telegram dulu, lalu komentar.

    Args:
        client: Klien API.
        source: Sumber data PR (untuk membaca komentar penanda).
        config: Konfigurasi eksekusi.
        transport: Pengirim HTTP.
        env: Environment untuk laporan.
        pr: Objek PR.
        code: Kode sebab (kunci ``notify.SEBAB``).

    Raises:
        ApiError: Hanya bila komentar PR tidak dapat dibaca untuk memeriksa penanda.
    """
    number = pr["number"]
    head = pr["head"]["sha"]
    if already_notified(source.comments(), code, head, config.penulis):
        _report(f"PR #{number}: sebab {code} sudah diberitahukan untuk kepala ini", env)
        return
    if config.dry_run:
        _report(f"Dry run PR #{number}: akan memberi tahu sebab {code}", env)
        return
    url = pr.get("html_url") or f"{config.server_url}/{config.repo}/pull/{number}"
    _send_telegram(config, transport, env, pr_message(config.repo, number, url, code))
    try:
        client.post_comment(config.repo, number, notification_comment(code, head))
    except ApiError as exc:
        _warn(f"Komentar pemberitahuan gagal: {exc}", env, config.secrets)


def _warn_token_expiry(
    client: GitHubClient, config: Config, transport: Transport, env: Mapping[str, str]
) -> None:
    """Kirim peringatan Telegram bila token GitHub kedaluwarsa kurang dari 30 hari.

    Args:
        client: Klien API; membawa header masa berlaku dari respons terakhir.
        config: Konfigurasi eksekusi.
        transport: Pengirim HTTP.
        env: Environment untuk laporan.
    """
    days = token_days_left(client.token_expiration)
    if days is None or days >= TOKEN_WARN_DAYS:
        return
    text = (
        f"weblate-automerge\nRepo: {config.repo}\n"
        f"Token bot GitHub kedaluwarsa dalam {max(int(days), 0)} hari "
        f"({client.token_expiration}). Perbarui WEBLATE_AUTOMERGE_TOKEN."
    )
    _send_telegram(config, transport, env, text)


def _resolve_pr(client: GitHubClient, config: Config, env: Mapping[str, str]) -> dict | None:
    """Temukan PR yang dinilai, lewat nomor atau lewat ``head_sha``.

    Args:
        client: Klien API.
        config: Konfigurasi eksekusi.
        env: Environment untuk laporan.

    Returns:
        Objek PR terbuka, atau ``None`` bila syarat 1 tidak terpenuhi (sudah dilaporkan).
    """
    prefix = f"/repos/{config.repo}"
    if config.pr_number is not None:
        pr = client.get_json(f"{prefix}/pulls/{config.pr_number}")
        if pr.get("state") != "open":
            _report(f"Ditahan: syarat 1: PR #{config.pr_number} tidak terbuka", env, config.secrets)
            return None
        return pr
    candidates = [
        pr
        for pr in client.paginate(f"{prefix}/commits/{config.head_sha}/pulls")
        if pr.get("state") == "open" and pr["head"]["sha"] == config.head_sha
    ]
    if len(candidates) != 1:
        _report(
            f"Ditahan: syarat 1: ditemukan {len(candidates)} PR terbuka untuk {config.head_sha}",
            env,
            config.secrets,
        )
        return None
    return client.get_json(f"{prefix}/pulls/{candidates[0]['number']}")


def _notify_unreadable(
    config: Config,
    transport: Transport,
    env: Mapping[str, str],
    reference: str,
) -> None:
    """Kirim satu pesan Telegram ``galat`` tanpa komentar PR dan tanpa penanda.

    Dipakai saat penanda pemberitahuan tidak dapat dibaca (PR belum dikenali atau
    komentar PR tidak terbaca), jadi tak ada pencegah pesan ganda selain satu kali per run.

    Args:
        config: Konfigurasi eksekusi.
        transport: Pengirim HTTP.
        env: Environment untuk laporan.
        reference: Masukan penunjuk PR, mis. ``PR #7`` atau ``SHA <sha>``.
    """
    if config.dry_run:
        _report("Dry run: akan memberi tahu sebab galat lewat Telegram", env)
        return
    _send_telegram(config, transport, env, input_message(config.repo, reference, "galat"))


def run(
    config: Config,
    transport: Transport,
    env: Mapping[str, str],
    sleep: Callable[[float], None] | None = None,
) -> int:
    """Jalankan penilaian; bila lolos tulis komentar merge, bila perlu beri tahu manusia.

    Args:
        config: Konfigurasi eksekusi.
        transport: Pengirim HTTP.
        env: Environment untuk laporan ringkasan.
        sleep: Fungsi tidur untuk jeda percobaan ulang ``GET``; bawaan ``time.sleep``.

    Returns:
        ``0`` bila PR dikomentari, dilaporkan (dry run), atau ditahan; galat
        dilempar ke pemanggil setelah pemberitahuan ``galat``.

    Raises:
        ApiError: Bila API GitHub gagal. Sebelum PR dikenali, satu pesan Telegram
            dikirim (tanpa komentar PR); sesudahnya lewat ``_notify``, dan bila komentar
            PR tak terbaca tetap satu pesan Telegram tanpa komentar.
        PoParseError: Bila ada ``.po`` yang tidak dapat diurai.
    """
    client = GitHubClient(
        config.token,
        config.api_url,
        transport,
        sleep=sleep,
        log=lambda message: _report(message, env, config.secrets),
    )
    try:
        pr = _resolve_pr(client, config, env)
    except ApiError:
        reference = f"PR #{config.pr_number}" if config.pr_number else f"SHA {config.head_sha}"
        _notify_unreadable(config, transport, env, reference)
        raise
    if pr is None:
        return 0
    source = PullSource(client, config.repo, pr)
    try:
        return _assess(client, source, config, transport, env, pr)
    except (ApiError, PoParseError):
        try:
            _notify(client, source, config, transport, env, pr, "galat")
        except ApiError as exc:
            _warn(f"Pemberitahuan galat gagal: {exc}", env, config.secrets)
            _notify_unreadable(config, transport, env, f"PR #{pr['number']}")
        raise


def _assess(
    client: GitHubClient,
    source: PullSource,
    config: Config,
    transport: Transport,
    env: Mapping[str, str],
    pr: dict[str, Any],
) -> int:
    """Nilai PR yang sudah ditemukan lalu berkomentar atau menahan.

    Tepat sebelum menulis perintah, kepala PR dan komentar dibaca ulang dari API dan
    syarat 6 dinilai lagi; perintah yang muncul di sela itu menahan run ini. Bila
    pembacaan itu diselingi jeda percobaan ulang, kedua pembacaan diulang dari awal
    sampai satu putaran selesai tanpa jeda, supaya keputusan memakai data segar.

    Args:
        client: Klien API.
        source: Sumber data PR.
        config: Konfigurasi eksekusi.
        transport: Pengirim HTTP.
        env: Environment untuk laporan.
        pr: Objek PR.

    Returns:
        Selalu ``0``; galat dilempar.
    """
    number = pr["number"]
    head = pr["head"]["sha"]
    decision = evaluate(pr, source, config.penulis, config.ocabot)
    if not decision.merge:
        _report(f"Ditahan PR #{number}: {'; '.join(decision.reasons)}", env, config.secrets)
        if decision.notify:
            _notify(client, source, config, transport, env, pr, decision.notify)
        return 0
    while True:
        mark = client.pauses
        latest = client.get_json(f"/repos/{config.repo}/pulls/{number}")
        if latest["head"]["sha"] != head or latest.get("state") != "open":
            _report(
                f"Ditahan PR #{number}: kepala PR berubah sebelum berkomentar", env, config.secrets
            )
            return 0
        recheck = check_comments(source.comments(), head, config.ocabot, config.penulis)
        if not recheck.merge:
            _report(f"Ditahan PR #{number}: {'; '.join(recheck.reasons)}", env, config.secrets)
            if recheck.notify:
                _notify(client, source, config, transport, env, pr, recheck.notify)
            return 0
        if client.pauses == mark:
            break
    if config.dry_run:
        _report(f"Dry run PR #{number}: semua syarat lolos, komentar tidak ditulis", env)
        return 0
    client.post_comment(config.repo, number, command_comment(config.perintah, head))
    _report(f"PR #{number}: komentar {config.perintah!r} ditulis", env)
    _warn_token_expiry(client, config, transport, env)
    return 0


def main(
    env: Mapping[str, str] | None = None,
    transport: Transport = urllib_transport,
    sleep: Callable[[float], None] | None = None,
) -> int:
    """Titik masuk CLI.

    Args:
        env: Environment; bawaan ``os.environ``.
        transport: Pengirim HTTP; diganti pada test.
        sleep: Fungsi tidur untuk jeda percobaan ulang; diganti pada test.

    Returns:
        Exit code: ``0`` untuk komentar/dry run/ditahan, ``1`` untuk galat.
    """
    env = os.environ if env is None else env
    secrets = (env.get("AUTOMERGE_TOKEN", ""), env.get("AUTOMERGE_TELEGRAM_TOKEN", ""))
    try:
        return run(load_config(env), transport, env, sleep)
    except (ConfigError, ApiError, PoParseError) as exc:
        print(f"Galat: {redact(str(exc), *secrets)}", file=sys.stderr)
        return 1
