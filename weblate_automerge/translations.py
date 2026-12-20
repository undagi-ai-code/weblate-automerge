"""Perbandingan katalog ``.po`` untuk mendeteksi berkas, teks, atau terjemahan baru."""

from __future__ import annotations

import polib


class PoParseError(Exception):
    """Berkas ``.po`` tidak dapat diurai."""


EntryKey = tuple[str | None, str, str]
EntryValue = tuple[str, ...]


def _parse(text: str) -> polib.POFile:
    """Urai teks ``.po`` menjadi katalog.

    Args:
        text: Isi berkas ``.po``; string kosong dianggap katalog kosong.

    Returns:
        Katalog hasil urai.

    Raises:
        PoParseError: Bila isi tidak valid sebagai berkas ``.po``.
    """
    if not text.strip():
        return polib.POFile()
    try:
        return polib.pofile(text + "\n", encoding="utf-8")
    except Exception as exc:  # polib melempar OSError/ValueError beragam
        raise PoParseError(f"berkas .po tidak dapat diurai: {exc}") from exc


def _value(entry: polib.POEntry) -> EntryValue:
    """Kembalikan nilai terjemahan sebuah entri sebagai tuple.

    Args:
        entry: Entri katalog.

    Returns:
        Tuple satu elemen ``msgstr`` untuk entri tunggal, atau seluruh
        ``msgstr[n]`` berurutan indeks untuk entri jamak.
    """
    if entry.msgid_plural:
        return tuple(entry.msgstr_plural[i] for i in sorted(entry.msgstr_plural))
    return (entry.msgstr,)


def _active_entries(catalog: polib.POFile) -> dict[EntryKey, polib.POEntry]:
    """Petakan entri aktif (bukan usang) menurut kunci identitasnya.

    Args:
        catalog: Katalog sumber.

    Returns:
        Kamus ``(msgctxt, msgid, msgid_plural)`` ke entri.
    """
    return {(e.msgctxt, e.msgid, e.msgid_plural): e for e in catalog if not e.obsolete}


def has_new_content(base_text: str | None, head_text: str) -> bool:
    """Tentukan apakah kepala memuat berkas, teks, atau terjemahan baru dari merge base.

    Lolos bila salah satu terpenuhi:

    1. berkas belum ada di merge base (``base_text`` adalah ``None``), terisi atau tidak;
    2. ada entri aktif (bukan ``#~``, bukan header) yang kunci
       ``(msgctxt, msgid, msgid_plural)``-nya belum ada di merge base, termasuk yang
       ``msgstr``-nya kosong atau ``fuzzy``;
    3. ada entri aktif, bukan ``fuzzy``, ``msgstr`` terisi (minimal satu bentuk jamak
       tidak kosong), yang nilainya berbeda dari entri berkunci sama di merge base.

    Tidak dihitung: perubahan header, lipatan baris, komentar atau lokasi, entri menjadi
    usang atau terhapus, terjemahan yang dikosongkan, dan entri lama yang hanya menjadi
    ``fuzzy``.

    Args:
        base_text: Isi ``.po`` di merge base; ``None`` bila berkas belum ada.
        head_text: Isi ``.po`` di kepala PR.

    Returns:
        ``True`` bila ada minimal satu hal yang memenuhi daftar di atas.

    Raises:
        PoParseError: Bila salah satu teks tidak dapat diurai (juga untuk berkas baru).
    """
    base = _active_entries(_parse(base_text or ""))
    head = _active_entries(_parse(head_text))
    if base_text is None:
        return True
    for key, entry in head.items():
        if not entry.msgid:
            continue
        base_entry = base.get(key)
        if base_entry is None:
            return True
        if entry.fuzzy:
            continue
        head_value = _value(entry)
        if any(head_value) and _value(base_entry) != head_value:
            return True
    return False
