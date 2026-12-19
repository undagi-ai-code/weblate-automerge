"""Server GitHub palsu untuk uji tanpa jaringan."""

from __future__ import annotations

import copy
import json
import re
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

REPO = "org/mod"
HEAD = "a" * 40
BASE_SHA = "b" * 40
MERGE_BASE = "c" * 40
BOT = "undagi-punch-bot"
TOKEN = "ghp_SECRETTOKEN123"
COMMAND = "/ocabot merge patch"
POSTED = f"{COMMAND}\n<!-- weblate-automerge head={HEAD} -->"
OCABOT = "andhit-r"
TG_TOKEN = "123456:TELEGRAM-SECRET"
TG_CHAT = "-100777"
TELEGRAM_URL = "https://api.telegram.org/"

PO_HEADER = 'msgid ""\nmsgstr ""\n"Content-Type: text/plain; charset=UTF-8\\n"\n\n'
PO_BASE = PO_HEADER + 'msgid "Hello"\nmsgstr ""\n'
PO_HEAD = PO_HEADER + 'msgid "Hello"\nmsgstr "Halo"\n'
PATH = "mod_a/i18n/id.po"


def make_pr(**over: Any) -> dict[str, Any]:
    """Bangun objek PR yang lolos syarat 1 sampai 3."""
    pr: dict[str, Any] = {
        "number": 7,
        "state": "open",
        "draft": False,
        "user": {"login": BOT},
        "head": {"sha": HEAD, "ref": "weblate-14.0", "repo": {"full_name": REPO}},
        "base": {"sha": BASE_SHA, "ref": "14.0", "repo": {"full_name": REPO}},
    }
    pr.update(over)
    return pr


def comment(body: str, login: str = BOT, association: str = "NONE") -> dict[str, Any]:
    """Bangun satu komentar PR dengan penulis dan ``author_association``-nya."""
    return {"body": body, "user": {"login": login}, "author_association": association}


def own_command(head: str = HEAD) -> dict[str, Any]:
    """Komentar perintah buatan alat ini untuk kepala tertentu."""
    return comment(f"{COMMAND}\n<!-- weblate-automerge head={head} -->")


def ocabot_reply(text: str, login: str = OCABOT, mention: str = BOT) -> dict[str, Any]:
    """Balasan ocabot dengan teks tertentu, diawali sebutan ``@mention``."""
    return comment(f"@{mention} {text}", login, "MEMBER")


def check(
    name: str,
    status: str = "completed",
    conclusion: str | None = "success",
    app: str = "github-actions",
) -> dict[str, Any]:
    """Bangun satu check-run."""
    return {"name": name, "status": status, "conclusion": conclusion, "app": {"slug": app}}


class FakeGitHub:
    """Transport palsu yang meniru rute REST GitHub yang dipakai penilai."""

    def __init__(self) -> None:
        """Isi keadaan awal yang lolos semua syarat."""
        self.pr = make_pr()
        self.pulls_for_sha: list[dict[str, Any]] | None = None
        self.later_pr: dict[str, Any] | None = None
        self.files = [{"filename": PATH, "status": "modified"}]
        self.checks = [check("tests"), check("pre-commit"), check("codecov/patch", app="codecov")]
        self.statuses: list[dict[str, Any]] = []
        self.comments: list[dict[str, Any]] = []
        self.later_comments: list[dict[str, Any]] | None = None
        self.comment_reads = 0
        self.contents: dict[tuple[str, str], str] = {
            (PATH, MERGE_BASE): PO_BASE,
            (PATH, HEAD): PO_HEAD,
        }
        self.fail: dict[str, int] = {}
        self.requests: list[tuple[str, str, dict[str, str], bytes | None]] = []
        self.posted: list[str] = []
        self.telegram: list[dict[str, Any]] = []
        self.telegram_status = 200
        self.expiry: str | None = None
        self._pr_reads = 0

    @property
    def commands(self) -> list[str]:
        """Komentar perintah merge yang ditulis."""
        return [body for body in self.posted if body.startswith("/ocabot merge")]

    @property
    def notifications(self) -> list[str]:
        """Komentar pemberitahuan yang ditulis."""
        return [body for body in self.posted if body.startswith("Merge otomatis")]

    def __call__(
        self, method: str, url: str, headers: dict[str, str], body: bytes | None
    ) -> tuple[int, bytes, dict[str, str]]:
        """Jawab satu permintaan HTTP; header masa berlaku token ikut bila diset."""
        status, data = self._answer(method, url, headers, body)
        extra = {"github-authentication-token-expiration": self.expiry} if self.expiry else {}
        return status, data, extra

    def _answer(
        self, method: str, url: str, headers: dict[str, str], body: bytes | None
    ) -> tuple[int, bytes]:
        """Hitung status dan isi jawaban satu permintaan."""
        self.requests.append((method, url, headers, body))
        if url.startswith(TELEGRAM_URL):
            self.telegram.append(json.loads(body or b"{}"))
            return self.telegram_status, b'{"ok": false}'
        parsed = urlparse(url)
        path = unquote(parsed.path)
        for fragment, status in self.fail.items():
            if fragment in path:
                return status, b'{"message": "boom"}'
        query = parse_qs(parsed.query)
        if method == "POST":
            self.posted.append(json.loads(body or b"{}")["body"])
            return 201, b"{}"
        root = f"/repos/{REPO}"
        if re.fullmatch(rf"{root}/commits/{HEAD}/pulls", path):
            data = self.pulls_for_sha if self.pulls_for_sha is not None else [self.pr]
            return 200, self._page(data, query)
        if path == f"{root}/pulls/7":
            self._pr_reads += 1
            pr = self.later_pr if (self.later_pr and self._pr_reads > 1) else self.pr
            return 200, json.dumps(pr).encode()
        if path == f"{root}/pulls/7/files":
            return 200, self._page(self.files, query)
        if path == f"{root}/commits/{HEAD}/check-runs":
            return 200, json.dumps({"check_runs": self._slice(self.checks, query)}).encode()
        if path == f"{root}/commits/{HEAD}/status":
            return 200, json.dumps({"statuses": self._slice(self.statuses, query)}).encode()
        if path == f"{root}/issues/7/comments":
            if method == "GET" and query["page"][0] == "1":
                self.comment_reads += 1
            later = self.later_comments is not None and self.comment_reads > 1
            return 200, self._page(self.later_comments if later else self.comments, query)
        if path == f"{root}/compare/{BASE_SHA}...{HEAD}":
            return 200, json.dumps({"merge_base_commit": {"sha": MERGE_BASE}}).encode()
        if path.startswith(f"{root}/contents/"):
            key = (path[len(f"{root}/contents/") :], query["ref"][0])
            if key in self.contents:
                return 200, self.contents[key].encode()
            return 404, b'{"message": "Not Found"}'
        return 404, b"{}"

    @staticmethod
    def _slice(items: list[Any], query: dict[str, list[str]]) -> list[Any]:
        """Potong daftar sesuai ``per_page`` dan ``page``."""
        per_page = int(query["per_page"][0])
        page = int(query["page"][0])
        return copy.deepcopy(items[(page - 1) * per_page : page * per_page])

    def _page(self, items: list[Any], query: dict[str, list[str]]) -> bytes:
        """Serialkan satu halaman daftar."""
        return json.dumps(self._slice(items, query)).encode()


def env_for(**over: str) -> dict[str, str]:
    """Bangun environment standar eksekusi."""
    env = {
        "GITHUB_REPOSITORY": REPO,
        "AUTOMERGE_HEAD_SHA": HEAD,
        "AUTOMERGE_TOKEN": TOKEN,
        "AUTOMERGE_PENULIS": BOT,
        "AUTOMERGE_PERINTAH": COMMAND,
        "AUTOMERGE_DRY_RUN": "false",
    }
    env.update(over)
    return env
