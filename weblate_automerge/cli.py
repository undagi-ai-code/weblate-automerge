"""Orkestrasi: baca konfigurasi dari environment, nilai PR, lalu berkomentar."""

from __future__ import annotations

import os
import re
import sys
from collections.abc import Mapping
from dataclasses import dataclass

from weblate_automerge.github import ApiError, GitHubClient, PullSource, Transport, urllib_transport
from weblate_automerge.policy import evaluate
from weblate_automerge.translations import PoParseError

SHA_PATTERN = re.compile(r"^[0-9a-f]{40}$")
REPO_PATTERN = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
DEFAULT_API_URL = "https://api.github.com"


class ConfigError(Exception):
    """Konfigurasi environment tidak valid."""


@dataclass(frozen=True)
class Config:
    """Konfigurasi satu eksekusi.

    Attributes:
        repo: ``owner/repo`` tempat PR berada.
        head_sha: SHA kepala PR yang dinilai.
        token: Token untuk API dan berkomentar.
        penulis: Login akun bot yang diizinkan.
        perintah: Isi komentar merge.
        dry_run: Bila ``True`` hanya melaporkan.
        api_url: URL dasar API GitHub.
    """

    repo: str
    head_sha: str
    token: str
    penulis: str
    perintah: str
    dry_run: bool
    api_url: str


def load_config(env: Mapping[str, str]) -> Config:
    """Baca dan validasi konfigurasi dari environment.

    Args:
        env: Variabel environment (``AUTOMERGE_*``, ``GITHUB_REPOSITORY``,
            ``GITHUB_API_URL``).

    Returns:
        Konfigurasi tervalidasi.

    Raises:
        ConfigError: Bila ada nilai wajib hilang atau bentuknya salah.
    """
    repo = env.get("GITHUB_REPOSITORY", "")
    if not REPO_PATTERN.fullmatch(repo):
        raise ConfigError("GITHUB_REPOSITORY tidak valid")
    head_sha = env.get("AUTOMERGE_HEAD_SHA", "").strip().lower()
    if not SHA_PATTERN.fullmatch(head_sha):
        raise ConfigError("head_sha harus SHA commit 40 digit heksadesimal")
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
        token=token,
        penulis=penulis,
        perintah=perintah,
        dry_run=env.get("AUTOMERGE_DRY_RUN", "false").strip().lower() == "true",
        api_url=env.get("GITHUB_API_URL") or DEFAULT_API_URL,
    )


def _report(message: str, env: Mapping[str, str], token: str = "") -> None:
    """Tulis pesan ke log dan ``GITHUB_STEP_SUMMARY``.

    Args:
        message: Teks laporan.
        env: Environment, dipakai untuk menemukan berkas ringkasan.
        token: Token yang disensor bila kebetulan muncul di pesan.
    """
    if token:
        message = message.replace(token, "***")
    print(message)
    summary = env.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as handle:
            handle.write(message + "\n")


def run(config: Config, transport: Transport, env: Mapping[str, str]) -> int:
    """Jalankan penilaian dan, bila lolos, tulis komentar merge.

    Args:
        config: Konfigurasi eksekusi.
        transport: Pengirim HTTP.
        env: Environment untuk laporan ringkasan.

    Returns:
        ``0`` bila PR dikomentari, dilaporkan (dry run), atau ditahan; galat
        dilempar ke pemanggil.

    Raises:
        ApiError: Bila API GitHub gagal.
        PoParseError: Bila ada ``.po`` yang tidak dapat diurai.
    """
    client = GitHubClient(config.token, config.api_url, transport)
    prefix = f"/repos/{config.repo}"
    candidates = [
        pr
        for pr in client.paginate(f"{prefix}/commits/{config.head_sha}/pulls")
        if pr.get("state") == "open" and pr["head"]["sha"] == config.head_sha
    ]
    if len(candidates) != 1:
        _report(
            f"Ditahan: syarat 1: ditemukan {len(candidates)} PR terbuka untuk {config.head_sha}",
            env,
            config.token,
        )
        return 0
    number = candidates[0]["number"]
    pr = client.get_json(f"{prefix}/pulls/{number}")
    decision = evaluate(pr, PullSource(client, config.repo, pr), config.penulis)
    if not decision.merge:
        _report(f"Ditahan PR #{number}: {'; '.join(decision.reasons)}", env, config.token)
        return 0
    latest = client.get_json(f"{prefix}/pulls/{number}")
    if latest["head"]["sha"] != config.head_sha or latest.get("state") != "open":
        _report(f"Ditahan PR #{number}: kepala PR berubah sebelum berkomentar", env, config.token)
        return 0
    if config.dry_run:
        _report(f"Dry run PR #{number}: semua syarat lolos, komentar tidak ditulis", env)
        return 0
    client.post_comment(config.repo, number, config.perintah)
    _report(f"PR #{number}: komentar {config.perintah!r} ditulis", env)
    return 0


def main(env: Mapping[str, str] | None = None, transport: Transport = urllib_transport) -> int:
    """Titik masuk CLI.

    Args:
        env: Environment; bawaan ``os.environ``.
        transport: Pengirim HTTP; diganti pada test.

    Returns:
        Exit code: ``0`` untuk komentar/dry run/ditahan, ``1`` untuk galat.
    """
    env = os.environ if env is None else env
    token = env.get("AUTOMERGE_TOKEN", "")
    try:
        return run(load_config(env), transport, env)
    except (ConfigError, ApiError, PoParseError) as exc:
        message = str(exc).replace(token, "***") if token else str(exc)
        print(f"Galat: {message}", file=sys.stderr)
        return 1
