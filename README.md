# weblate-automerge

Reusable workflow GitHub Actions yang memberi komentar `/ocabot merge patch` pada PR terjemahan
Weblate di repo modul Odoo, tanpa menunggu manusia. PR lain tidak pernah disentuh.

Weblate membuka PR dari `weblate-NN.0` ke `NN.0` sebagai akun bot. Workflow ini menilai PR itu
setelah CI selesai dan hanya berkomentar bila **semua** syarat di bawah terpenuhi. Yang menggabungkan
dan menaikkan versi modul tetap ocabot.

## Syarat merge

Satu syarat gagal berarti PR ditahan (bukan galat). Alasannya ditulis ke log dan
`GITHUB_STEP_SUMMARY`.

1. Tepat satu PR terbuka berkepala `head_sha`, bukan draft.
2. Penulis PR = `penulis`, dan repo kepala = repo dasar (bukan fork).
3. Branch dasar cocok `^\d+\.0$` dan branch kepala = `weblate-<branch dasar>`.
4. Semua berkas berstatus `added`/`modified` dan cocok `<modul>/i18n/<bahasa>.po`. Nol berkas ditahan.
5. Check-run `github-actions`: minimal satu, semuanya selesai dengan `success`, `skipped`, atau
   `neutral`. Check aplikasi lain dan commit status yang gagal menahan; yang tertunda diabaikan.
6. Belum ada perintah merge yang menahan PR (lihat "Coba ulang merge" di bawah). Hanya komentar
   dari yang berhak dihitung (lihat "Siapa yang dihitung").
7. Ada berkas, teks, atau terjemahan baru. Lolos bila minimal satu `.po` di PR memenuhi salah satu:
   berkasnya belum ada di merge base (terisi atau tidak); ada entri aktif dengan kunci
   `(msgctxt, msgid, msgid_plural)` yang belum ada di merge base, termasuk yang `msgstr`-nya kosong atau
   `fuzzy`; atau ada terjemahan terisi, bukan `fuzzy`, yang nilainya berbeda dari merge base. Tetap
   ditahan: perubahan header, lipatan baris, komentar atau lokasi, entri menjadi usang atau terhapus,
   terjemahan yang dikosongkan, dan entri lama yang hanya menjadi `fuzzy`. Terjemahan kosong boleh masuk
   karena diisi belakangan lewat Weblate.

Tepat sebelum berkomentar, PR dan seluruh komentarnya dibaca ulang dari API (tanpa cache) dan syarat 6
dinilai lagi; bila kepalanya bukan lagi `head_sha`, PR tidak terbuka lagi, atau muncul perintah di sela
itu, PR ditahan tanpa perintah. Bila pembacaan ulang gagal, run berakhir dengan exit 1 tanpa perintah.
Sisa jendela antara pembacaan ulang itu dan penulisan komentar (sekejap) tetap ada, jadi dua run
bersamaan untuk PR yang sama masih bisa, sangat jarang, menulis perintah dua kali.

## Pemasangan

Simpan berkas ini di repo modul sebagai `.github/workflows/weblate-automerge.yml`, lalu buat secret
`WEBLATE_AUTOMERGE_TOKEN` (token akun bot yang boleh berkomentar di PR). Secret diteruskan eksplisit
karena `secrets: inherit` tidak berlaku lintas organisasi. Pemberitahuan Telegram memakai secret
organisasi `TELEGRAM_CODE_BOT_TOKEN` dan `TELEGRAM_CHAT_ID`; keduanya opsional. Berkas pemanggil lama
(hanya `workflow_run` dan `token`) tetap berfungsi, tanpa coba ulang dan tanpa pemberitahuan.

Pemicu `issue_comment` membuat balasan ocabot langsung dinilai ulang. Karena repo modul publik dan
siapa pun bisa berkomentar, penyaringan dilakukan di `if:` job (PR terbuka buatan `undagi-punch-bot`,
komentar oleh akun ocabot) sebelum secret dipakai.

```yaml
name: weblate automerge

on:
  workflow_run:
    workflows: [tests, pre-commit, docstring gate]
    types: [completed]
    branches: ['weblate-*']
  issue_comment:
    types: [created]

permissions:
  contents: read

jobs:
  automerge:
    if: >-
      github.event_name == 'workflow_run' || (
      github.event.issue.pull_request != null
      && github.event.issue.state == 'open'
      && github.event.issue.user.login == 'undagi-punch-bot'
      && github.event.comment.user.login == 'andhit-r')
    uses: undagi-ai-code/weblate-automerge/.github/workflows/automerge.yml@master
    with:
      head_sha: ${{ github.event.workflow_run.head_sha }}
      pr_number: ${{ github.event.issue.number }}
    secrets:
      token: ${{ secrets.WEBLATE_AUTOMERGE_TOKEN }}
      telegram_token: ${{ secrets.TELEGRAM_CODE_BOT_TOKEN }}
      telegram_chat_id: ${{ secrets.TELEGRAM_CHAT_ID }}
```

Nama pada `workflows:` harus sama dengan nama workflow CI repo modul.

## Coba ulang merge

Perintah ditulis sebagai `/ocabot merge patch` di baris pertama, diikuti komentar HTML tersembunyi
`weblate-automerge head=<sha>` di baris terpisah. Penanda itu yang membedakan perintah alat ini dari
perintah manusia (yang tetap menahan PR).

- Balasan gagal ocabot dikenali dari penulis (`ocabot`) dan salah satu teks `your merge command was
  aborted`, `The merge process could not start`, atau `The merge process could not be finalized`.
- Untuk kepala PR yang sama: perintah tanpa balasan gagal = sedang diproses, ditahan. Satu perintah dan
  satu balasan gagal = perintah kedua ditulis (melewati seluruh syarat 1 sampai 7). Dua perintah gagal =
  berhenti dan diberitahukan.
- Perintah untuk kepala PR lama tidak menahan bila sudah ada balasan gagal setelahnya; commit baru
  membuat PR dinilai dari awal.
- `you are not allowed to merge` langsung diberitahukan tanpa coba ulang.

## Gangguan API GitHub

Permintaan `GET` ke API GitHub yang dibalas 429, 500, 502, 503, 504, atau gagal tersambung dicoba ulang
dengan jeda 10, 30, 60, 120, lalu 240 detik. Jeda itu jatah satu run yang dipakai bersama semua `GET`
(paling lama 460 detik), bukan per permintaan; jatah habis berarti run berakhir dengan exit 1 seperti
sebelumnya. Status lain (401, 403, 404, 422) langsung gagal. `POST` komentar tidak pernah diulang,
karena respons 5xx bisa datang setelah komentar tersimpan dan perintah merge akan tertulis dua kali.
Header `Retry-After` tidak dipakai, dan tidak ada input baru.

- Tiap percobaan ulang menulis satu baris log (metode, path tanpa query, sebab, jeda), tanpa token.
- Bila jeda terjadi saat kepala PR dan komentar dibaca ulang tepat sebelum perintah merge, kedua
  pembacaan diulang dari awal sampai satu putaran selesai tanpa jeda.
- `dry_run` memakai percobaan ulang yang sama.

## Siapa yang dihitung

Repo modul publik, jadi komentar orang luar diabaikan sepenuhnya (login dan `@nama` dibandingkan tanpa
membedakan huruf besar-kecil):

- Perintah bertanda `weblate-automerge head=<sha>` dan penanda `notif=` hanya sah bila penulisnya
  `penulis`.
- `/ocabot merge` lain menahan PR hanya bila `author_association` penulisnya `OWNER`, `MEMBER`, atau
  `COLLABORATOR`, atau penulisnya `penulis`. Dari penulis lain, termasuk yang membawa penanda: diabaikan.
- Balasan gagal ocabot dihitung hanya bila penulisnya `ocabot` dan isinya menyebut `@<penulis>` sebagai
  nama utuh (`@undagi-punch-bot-x` tidak cocok).
- Field `user` atau `author_association` yang kosong dianggap orang luar.

## Pemberitahuan

Satu pesan Telegram teks polos (repo, nomor dan tautan PR, sebab) lalu satu komentar PR, untuk: CI
merah, merge gagal setelah coba ulang, ocabot menolak izin, berkas di luar allow-list, dan galat skrip
bila PR sudah diketahui. Tidak diberitahukan karena normal: CI belum selesai, merge sedang diproses,
tidak ada teks baru maupun terjemahan yang berubah, draft, fork, penulis lain.

- Galat API sebelum PR dikenali (mis. 503 menetap saat mencari PR) mengirim satu pesan Telegram berisi
  repo, nomor PR atau SHA masukan, dan sebab `galat`, lalu exit 1. Tanpa komentar PR dan tanpa pencegah
  pesan ganda, karena penandanya tidak dapat dibaca; paling banyak satu pesan per run. Hal yang sama
  berlaku bila PR sudah dikenali tetapi komentar PR tidak terbaca. Galat konfigurasi dan `dry_run`
  tidak mengirim apa pun.
- Sekali per sebab per kepala PR. Penandanya komentar PR berisi `weblate-automerge notif=<kode> head=<sha>`.
- Telegram gagal atau secret kosong hanya menjadi peringatan di log; komentar tetap ditulis dan exit
  code tidak berubah.
- Isi komentar tidak pernah disalin ke Telegram; token GitHub dan Telegram disensor di semua keluaran.
- Bersamaan dengan penulisan perintah merge, header `github-authentication-token-expiration` dibaca;
  bila sisa masa berlaku token kurang dari 30 hari, peringatan Telegram dikirim. Header tak ada = dilewati.

## Input dan secret

| Nama | Wajib | Bawaan | Arti |
|---|---|---|---|
| `head_sha` | salah satu | kosong | SHA kepala PR, dari `github.event.workflow_run.head_sha` |
| `pr_number` | salah satu | kosong | Nomor PR, dari `github.event.issue.number`. Tepat satu dari `head_sha` atau `pr_number` |
| `ocabot` | tidak | `andhit-r` | Login akun yang dipakai ocabot menulis balasan |
| `penulis` | tidak | `undagi-punch-bot` | Login akun bot pembuat PR |
| `perintah` | tidak | `/ocabot merge patch` | Isi komentar |
| `dry_run` | tidak | `false` | `true` hanya melaporkan, tanpa komentar |
| secret `token` | ya | - | Token yang menulis komentar |
| secret `telegram_token` | tidak | - | Token bot Telegram; kosong menonaktifkan Telegram |
| secret `telegram_chat_id` | tidak | - | Id obrolan Telegram tujuan |

## Arti keluaran

| Keluaran | Exit code | Arti |
|---|---|---|
| `PR #N: komentar ... ditulis` | 0 | Semua syarat lolos, komentar ditulis |
| `Dry run PR #N: ...` | 0 | Semua syarat lolos, tidak berkomentar |
| `Ditahan ...: syarat K: ...` | 0 | Syarat nomor K tidak terpenuhi; bukan galat |
| `Galat: ...` | 1 | API gagal, `.po` tak terurai, atau konfigurasi salah; tanpa perintah merge (pemberitahuan galat dikirim bila PR sudah diketahui) |

## Keamanan

- Isi PR hanya dibaca lewat API sebagai data; tidak ada checkout atau eksekusi kode dari branch PR.
- Input diteruskan lewat variabel environment; token tidak masuk argumen atau log.
- `polib` dipin versi dan hash di `requirements.txt`. Selain itu hanya pustaka standar.

## Pengembangan

```bash
make test   # ruff + actionlint, lalu pytest, semuanya di Docker (sama dengan CI)
```
