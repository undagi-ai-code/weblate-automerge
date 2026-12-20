"""Klien API GitHub berbasis pustaka standar dan sumber data PR."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from typing import Any

PER_PAGE = 100
TIMEOUT_SECONDS = 30
RETRY_DELAYS = (10, 30, 60, 120, 240)
RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})

Transport = Callable[
    [str, str, dict[str, str], bytes | None], tuple[int, bytes] | tuple[int, bytes, dict[str, str]]
]
EXPIRY_HEADER = "github-authentication-token-expiration"


class ApiError(Exception):
    """Panggilan API GitHub gagal; pesan tidak pernah memuat token."""


def urllib_transport(
    method: str, url: str, headers: dict[str, str], body: bytes | None
) -> tuple[int, bytes, dict[str, str]]:
    """Kirim satu permintaan HTTP lewat ``urllib``.

    Args:
        method: Metode HTTP.
        url: URL lengkap.
        headers: Header permintaan.
        body: Isi permintaan atau ``None``.

    Returns:
        Tiga serangkai: kode status, isi respons, dan header respons dengan
        nama huruf kecil. Status galat HTTP dikembalikan, bukan dilempar.

    Raises:
        ApiError: Bila koneksi gagal.
    """
    request = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            return response.status, response.read(), _lower_headers(response.headers.items())
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read(), _lower_headers(exc.headers.items())
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise ApiError(f"{method} {url}: koneksi gagal ({type(exc).__name__})") from exc


def _lower_headers(items: Any) -> dict[str, str]:
    """Ubah pasangan header menjadi kamus bernama huruf kecil.

    Args:
        items: Iterabel pasangan ``(nama, nilai)``.

    Returns:
        Kamus header dengan nama huruf kecil.
    """
    return {str(name).lower(): str(value) for name, value in items}


class GitHubClient:
    """Klien REST GitHub minimal dengan paginasi.

    Attributes:
        api_url: URL dasar API tanpa garis miring akhir.
        token_expiration: Nilai header masa berlaku token dari respons terakhir yang
            memuatnya; ``None`` bila belum pernah terlihat.
        pauses: Jumlah jeda percobaan ulang yang sudah dijalani klien ini; pembanding
            sebelum dan sesudah sebuah pembacaan menunjukkan apakah ada jeda di sela itu.
    """

    def __init__(
        self,
        token: str,
        api_url: str,
        transport: Transport = urllib_transport,
        sleep: Callable[[float], None] | None = None,
        log: Callable[[str], None] | None = None,
    ):
        """Siapkan klien.

        Args:
            token: Token akses; hanya dikirim sebagai header, tidak pernah dicatat.
            api_url: URL dasar API, mis. ``https://api.github.com``.
            transport: Fungsi pengirim HTTP; diganti pada test.
            sleep: Fungsi tidur untuk jeda percobaan ulang; bawaan ``time.sleep``.
            log: Penerima satu baris log per percobaan ulang; bawaan ``print``.
        """
        self.api_url = api_url.rstrip("/")
        self._token = token
        self._transport = transport
        self._sleep = sleep if sleep is not None else time.sleep
        self._log = log if log is not None else print
        self._delays = list(RETRY_DELAYS)
        self.pauses = 0
        self.token_expiration: str | None = None

    def request(
        self,
        method: str,
        path: str,
        payload: dict[str, Any] | None = None,
        accept: str = "application/vnd.github+json",
    ) -> tuple[int, bytes]:
        """Kirim permintaan ke path API.

        Args:
            method: Metode HTTP.
            path: Path diawali ``/`` (boleh memuat query).
            payload: Badan JSON atau ``None``.
            accept: Nilai header ``Accept``.

        Returns:
            Pasangan kode status dan isi respons. Header masa berlaku token,
            bila ada, disimpan di ``token_expiration``.

        Raises:
            ApiError: Bila koneksi gagal dan permintaan bukan ``GET`` atau jatah jeda habis.

        Note:
            Hanya ``GET`` dicoba ulang (status 429, 500, 502, 503, 504, atau galat
            koneksi) dengan jeda 10, 30, 60, 120, 240 detik. Jatah itu dipakai bersama
            oleh semua ``GET`` selama klien hidup (total paling lama 460 detik); habis
            berarti status terakhir dikembalikan atau galat koneksi dilempar. ``POST``
            tidak pernah diulang karena respons 5xx bisa datang setelah komentar tersimpan.
        """
        headers = {
            "Authorization": f"Bearer {self._token}",
            "Accept": accept,
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "weblate-automerge",
        }
        body = None
        if payload is not None:
            body = json.dumps(payload).encode()
            headers["Content-Type"] = "application/json"
        url = self.api_url + path
        while True:
            try:
                result = self._transport(method, url, headers, body)
            except ApiError:
                if method != "GET" or not self._delays:
                    raise
                self._pause(method, path, "koneksi gagal")
                continue
            if len(result) == 3:
                expiry = result[2].get(EXPIRY_HEADER)
                if expiry:
                    self.token_expiration = expiry
            if method == "GET" and result[0] in RETRY_STATUSES and self._delays:
                self._pause(method, path, f"status {result[0]}")
                continue
            return result[0], result[1]

    def _pause(self, method: str, path: str, reason: str) -> None:
        """Ambil jeda berikutnya dari jatah run, catat satu baris log, lalu tidur.

        Args:
            method: Metode HTTP permintaan yang akan diulang.
            path: Path permintaan; query dibuang dari log.
            reason: Sebab singkat (status atau galat koneksi).
        """
        delay = self._delays.pop(0)
        self.pauses += 1
        self._log(f"Coba ulang {method} {path.split('?')[0]}: {reason}; jeda {delay} detik")
        self._sleep(delay)

    def get_json(self, path: str) -> Any:
        """Ambil JSON dari path; status selain 2xx menjadi galat.

        Args:
            path: Path API.

        Returns:
            Hasil urai JSON.

        Raises:
            ApiError: Bila status bukan 2xx atau isi bukan JSON.
        """
        status, data = self.request("GET", path)
        if not 200 <= status < 300:
            raise ApiError(f"GET {path.split('?')[0]}: status {status}")
        try:
            return json.loads(data)
        except ValueError as exc:
            raise ApiError(f"GET {path.split('?')[0]}: respons bukan JSON") from exc

    def paginate(self, path: str, key: str | None = None) -> list[Any]:
        """Kumpulkan seluruh halaman sebuah koleksi.

        Args:
            path: Path API tanpa parameter paginasi.
            key: Nama kunci daftar bila respons berupa objek (mis. ``check_runs``).

        Returns:
            Seluruh elemen dari semua halaman.
        """
        joiner = "&" if "?" in path else "?"
        items: list[Any] = []
        page = 1
        while True:
            data = self.get_json(f"{path}{joiner}per_page={PER_PAGE}&page={page}")
            chunk = data[key] if key else data
            items.extend(chunk)
            if len(chunk) < PER_PAGE:
                return items
            page += 1

    def post_comment(self, repo: str, number: int, body: str) -> None:
        """Tulis satu komentar di PR.

        Args:
            repo: ``owner/repo``.
            number: Nomor PR.
            body: Isi komentar.

        Raises:
            ApiError: Bila GitHub menolak.
        """
        path = f"/repos/{repo}/issues/{number}/comments"
        status, _ = self.request("POST", path, {"body": body})
        if status != 201:
            raise ApiError(f"POST {path}: status {status}")


class PullSource:
    """Sumber data satu PR; hanya merge base yang di-cache, komentar selalu dibaca segar."""

    def __init__(self, client: GitHubClient, repo: str, pr: dict[str, Any]):
        """Siapkan sumber.

        Args:
            client: Klien API.
            repo: ``owner/repo`` repo dasar.
            pr: Objek PR dari API.
        """
        self._client = client
        self._repo = repo
        self._pr = pr
        self._head_sha = pr["head"]["sha"]
        self._merge_base: str | None = None

    def files(self) -> list[dict[str, Any]]:
        """Berkas PR dari semua halaman."""
        return self._client.paginate(f"/repos/{self._repo}/pulls/{self._pr['number']}/files")

    def check_runs(self) -> list[dict[str, Any]]:
        """Check-run pada kepala PR dari semua halaman."""
        return self._client.paginate(
            f"/repos/{self._repo}/commits/{self._head_sha}/check-runs", key="check_runs"
        )

    def statuses(self) -> list[dict[str, Any]]:
        """Commit status terbaru per konteks pada kepala PR."""
        path = f"/repos/{self._repo}/commits/{self._head_sha}/status"
        return self._client.paginate(path, key="statuses")

    def comments(self) -> list[dict[str, Any]]:
        """Seluruh komentar PR berurutan waktu, dibaca ulang dari API setiap dipanggil.

        Returns:
            Kamus berisi ``body``, ``user.login``, dan ``author_association`` (kosong
            bila tak ada).
        """
        items = self._client.paginate(f"/repos/{self._repo}/issues/{self._pr['number']}/comments")
        return [
            {
                "body": item.get("body") or "",
                "user": {"login": (item.get("user") or {}).get("login")},
                "author_association": item.get("author_association") or "",
            }
            for item in items
        ]

    def merge_base(self) -> str:
        """SHA merge base antara dasar dan kepala PR.

        Returns:
            SHA merge base.
        """
        if self._merge_base is None:
            base_sha = self._pr["base"]["sha"]
            data = self._client.get_json(
                f"/repos/{self._repo}/compare/{base_sha}...{self._head_sha}"
            )
            self._merge_base = data["merge_base_commit"]["sha"]
        return self._merge_base

    def po_text(self, path: str, base: bool) -> str | None:
        """Isi ``.po`` di merge base atau kepala.

        Args:
            path: Path berkas di repo.
            base: ``True`` untuk merge base, ``False`` untuk kepala.

        Returns:
            Teks berkas; ``None`` bila berkas tidak ada di merge base.

        Raises:
            ApiError: Bila berkas kepala tidak ada atau API menolak.
        """
        ref = self.merge_base() if base else self._head_sha
        url = f"/repos/{self._repo}/contents/{urllib.parse.quote(path)}?ref={ref}"
        status, data = self._client.request("GET", url, accept="application/vnd.github.raw+json")
        if status == 404 and base:
            return None
        if status != 200:
            raise ApiError(f"GET contents {path}: status {status}")
        try:
            return data.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ApiError(f"berkas {path} bukan UTF-8") from exc
