# Changelog

## [Unreleased]

### Diperbaiki

- Komentar orang luar diabaikan: perintah bertanda dan penanda `notif=` hanya dari `penulis`, perintah manusia hanya dari OWNER/MEMBER/COLLABORATOR, balasan gagal ocabot hanya bila menyebut `@penulis`.
- Komentar dibaca ulang dari API dan syarat 6 dinilai ulang tepat sebelum perintah merge ditulis.

### Ditambahkan

- Coba ulang merge satu kali bila ocabot membatalkan, dengan penanda tersembunyi pada komentar perintah.
- Pemberitahuan Telegram (sekali per sebab per kepala PR) dan peringatan masa berlaku token bot.
- Pemicu `issue_comment`, input `pr_number` dan `ocabot`, secret opsional `telegram_token` dan `telegram_chat_id`.

- Reusable workflow `automerge.yml` dan composite action untuk memberi komentar merge pada PR terjemahan Weblate yang memenuhi tujuh syarat.
- Penilai Python dengan uji tanpa jaringan, lint `ruff` dan `actionlint` lewat `make test`.
