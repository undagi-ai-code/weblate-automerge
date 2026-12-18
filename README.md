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
6. PR belum punya komentar yang memuat `/ocabot merge`, dari siapa pun. Tidak ada percobaan ulang.
7. Ada terjemahan baru atau berubah: minimal satu entri aktif, bukan `fuzzy`, yang `msgstr`-nya terisi
   dan berbeda dari merge base. Header, lipatan baris, komentar, entri usang, `fuzzy`, dan terjemahan
   yang dikosongkan tidak dihitung; string kosong lain tidak menahan PR.

Tepat sebelum berkomentar, PR dibaca ulang; bila kepalanya bukan lagi `head_sha` atau PR tidak
terbuka lagi, PR ditahan.

## Pemasangan

Simpan berkas ini di repo modul sebagai `.github/workflows/weblate-automerge.yml`, lalu buat secret
`WEBLATE_AUTOMERGE_TOKEN` (token akun bot yang boleh berkomentar di PR). Secret diteruskan eksplisit
karena `secrets: inherit` tidak berlaku lintas organisasi.

```yaml
name: weblate automerge

on:
  workflow_run:
    workflows: [tests, pre-commit, docstring gate]
    types: [completed]
    branches: ['weblate-*']

permissions:
  contents: read

jobs:
  automerge:
    uses: undagi-ai-code/weblate-automerge/.github/workflows/automerge.yml@master
    with:
      head_sha: ${{ github.event.workflow_run.head_sha }}
    secrets:
      token: ${{ secrets.WEBLATE_AUTOMERGE_TOKEN }}
```

Nama pada `workflows:` harus sama dengan nama workflow CI repo modul.

## Input dan secret

| Nama | Wajib | Bawaan | Arti |
|---|---|---|---|
| `head_sha` | ya | - | SHA kepala PR, dari `github.event.workflow_run.head_sha` |
| `penulis` | tidak | `undagi-punch-bot` | Login akun bot pembuat PR |
| `perintah` | tidak | `/ocabot merge patch` | Isi komentar |
| `dry_run` | tidak | `false` | `true` hanya melaporkan, tanpa komentar |
| secret `token` | ya | - | Token yang menulis komentar |

## Arti keluaran

| Keluaran | Exit code | Arti |
|---|---|---|
| `PR #N: komentar ... ditulis` | 0 | Semua syarat lolos, komentar ditulis |
| `Dry run PR #N: ...` | 0 | Semua syarat lolos, tidak berkomentar |
| `Ditahan ...: syarat K: ...` | 0 | Syarat nomor K tidak terpenuhi; bukan galat |
| `Galat: ...` | 1 | API gagal, `.po` tak terurai, atau konfigurasi salah; tanpa komentar |

## Keamanan

- Isi PR hanya dibaca lewat API sebagai data; tidak ada checkout atau eksekusi kode dari branch PR.
- Input diteruskan lewat variabel environment; token tidak masuk argumen atau log.
- `polib` dipin versi dan hash di `requirements.txt`. Selain itu hanya pustaka standar.

## Pengembangan

```bash
make test   # ruff + actionlint, lalu pytest, semuanya di Docker (sama dengan CI)
```
