# Changelog

## [Unreleased]

### Diubah

- Syarat 7 kini juga meloloskan berkas `.po` baru dan entri baru walau `msgstr`-nya kosong atau `fuzzy`; PR yang hanya mengubah format, komentar, atau membuat entri usang tetap ditahan.

### Diperbaiki

- Gangguan singkat API GitHub tidak lagi menggagalkan run: `GET` dicoba ulang pada 429, 500, 502, 503, 504, dan galat koneksi dengan jeda 10, 30, 60, 120, 240 detik (jatah satu run, paling lama 460 detik); `POST` tidak pernah diulang.
- Galat API sebelum PR dikenali, atau saat komentar PR tak terbaca, kini mengirim satu pesan Telegram (tanpa komentar PR) sebelum exit 1.
- Pembacaan ulang kepala PR dan komentar sebelum perintah merge diulang bila diselingi jeda percobaan ulang.
- Komentar orang luar diabaikan: perintah bertanda dan penanda `notif=` hanya dari `penulis`, perintah manusia hanya dari OWNER/MEMBER/COLLABORATOR, balasan gagal ocabot hanya bila menyebut `@penulis`.
- Komentar dibaca ulang dari API dan syarat 6 dinilai ulang tepat sebelum perintah merge ditulis.

### Ditambahkan

- Coba ulang merge satu kali bila ocabot membatalkan, dengan penanda tersembunyi pada komentar perintah.
- Pemberitahuan Telegram (sekali per sebab per kepala PR) dan peringatan masa berlaku token bot.
- Pemicu `issue_comment`, input `pr_number` dan `ocabot`, secret opsional `telegram_token` dan `telegram_chat_id`.

- Reusable workflow `automerge.yml` dan composite action untuk memberi komentar merge pada PR terjemahan Weblate yang memenuhi tujuh syarat.
- Penilai Python dengan uji tanpa jaringan, lint `ruff` dan `actionlint` lewat `make test`.
