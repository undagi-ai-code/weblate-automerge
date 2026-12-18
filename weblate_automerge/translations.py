"""Perbandingan katalog ``.po`` untuk mendeteksi terjemahan baru atau berubah."""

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


def has_new_translation(base_text: str | None, head_text: str) -> bool:
    """Tentukan apakah kepala memuat terjemahan baru atau berubah dari merge base.

    Sebuah entri dihitung bila aktif (bukan ``#~``), tidak ``fuzzy``, ``msgstr``
    di kepala terisi (minimal satu bentuk jamak tidak kosong), dan nilainya
    berbeda dari entri berkunci sama di merge base (atau entri itu tidak ada
    di sana). Header, lipatan baris, komentar, entri usang, entri ``fuzzy``, dan
    terjemahan yang dikosongkan tidak dihitung.

    Args:
        base_text: Isi ``.po`` di merge base; ``None`` bila berkas belum ada.
        head_text: Isi ``.po`` di kepala PR.

    Returns:
        ``True`` bila ada minimal satu entri yang memenuhi syarat di atas.

    Raises:
        PoParseError: Bila salah satu teks tidak dapat diurai.
    """
    base = _active_entries(_parse(base_text or ""))
    for key, entry in _active_entries(_parse(head_text)).items():
        if not entry.msgid or entry.fuzzy:
            continue
        head_value = _value(entry)
        if not any(head_value):
            continue
        base_entry = base.get(key)
        if base_entry is None or _value(base_entry) != head_value:
            return True
    return False
