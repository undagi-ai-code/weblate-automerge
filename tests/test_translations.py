"""Uji deteksi berkas, teks, atau terjemahan baru."""

import pytest

from weblate_automerge.translations import PoParseError, has_new_content

H = 'msgid ""\nmsgstr ""\n"Language: id\\n"\n\n'


def test_new_translation_counts():
    """Entri yang msgstr-nya baru terisi dihitung."""
    assert has_new_content(H + 'msgid "A"\nmsgstr ""\n', H + 'msgid "A"\nmsgstr "a"\n')


def test_changed_translation_counts():
    """Terjemahan yang nilainya berubah dihitung."""
    assert has_new_content(H + 'msgid "A"\nmsgstr "a"\n', H + 'msgid "A"\nmsgstr "b"\n')


def test_new_entry_counts_and_missing_base_file():
    """Entri baru dan berkas yang belum ada di base dihitung."""
    assert has_new_content(None, H + 'msgid "A"\nmsgstr "a"\n')


def test_header_change_only_does_not_count():
    """Perubahan header saja tidak dihitung."""
    head = H.replace("Language: id", "Language: xx") + 'msgid "A"\nmsgstr "a"\n'
    assert not has_new_content(H + 'msgid "A"\nmsgstr "a"\n', head)


def test_line_wrap_does_not_count():
    """Lipatan baris yang berbeda tidak dihitung."""
    base = H + 'msgid "A"\nmsgstr "satu dua"\n'
    head = H + 'msgid "A"\nmsgstr ""\n"satu "\n"dua"\n'
    assert not has_new_content(base, head)


def test_comment_change_does_not_count():
    """Perubahan komentar atau lokasi tidak dihitung."""
    base = H + '#: a.py:1\nmsgid "A"\nmsgstr "a"\n'
    head = H + '#: b.py:9\n#. catatan\nmsgid "A"\nmsgstr "a"\n'
    assert not has_new_content(base, head)


def test_fuzzy_does_not_count():
    """Entri lama yang hanya menjadi fuzzy tidak dihitung."""
    head = H + '#, fuzzy\nmsgid "A"\nmsgstr "a"\n'
    assert not has_new_content(H + 'msgid "A"\nmsgstr ""\n', head)


def test_obsolete_does_not_count():
    """Entri usang tidak dihitung."""
    head = H + '#~ msgid "A"\n#~ msgstr "a"\n'
    assert not has_new_content(H, head)


def test_emptied_translation_does_not_count():
    """Terjemahan yang dikosongkan tidak dihitung."""
    assert not has_new_content(H + 'msgid "A"\nmsgstr "a"\n', H + 'msgid "A"\nmsgstr ""\n')


def test_new_empty_entry_counts():
    """Entri baru bermsgstr kosong pada berkas lama dihitung."""
    assert has_new_content(H, H + 'msgid "A"\nmsgstr ""\n')


def test_new_file_all_empty_counts():
    """Berkas baru dengan semua msgstr kosong dihitung."""
    assert has_new_content(None, H + 'msgid "A"\nmsgstr ""\n')


def test_new_file_header_only_counts():
    """Berkas baru walau hanya header dihitung."""
    assert has_new_content(None, H)


def test_new_fuzzy_entry_counts():
    """Entri baru berstatus fuzzy dihitung."""
    assert has_new_content(H, H + '#, fuzzy\nmsgid "A"\nmsgstr "a"\n')


def test_new_plural_empty_counts():
    """Entri jamak baru yang kosong dihitung."""
    assert has_new_content(H, H + 'msgid "A"\nmsgid_plural "As"\nmsgstr[0] ""\nmsgstr[1] ""\n')


def test_old_entry_becoming_fuzzy_does_not_count():
    """Entri lama yang hanya menjadi fuzzy tidak dihitung."""
    base = H + 'msgid "A"\nmsgstr "a"\n'
    assert not has_new_content(base, H + '#, fuzzy\nmsgid "A"\nmsgstr "b"\n')


def test_old_entry_obsolete_does_not_count():
    """Entri lama menjadi usang tidak dihitung."""
    base = H + 'msgid "A"\nmsgstr "a"\n'
    assert not has_new_content(base, H + '#~ msgid "A"\n#~ msgstr "a"\n')


def test_removed_entry_does_not_count():
    """Entri yang terhapus tidak dihitung."""
    assert not has_new_content(H + 'msgid "A"\nmsgstr "a"\n', H)


def test_unchanged_empty_entry_does_not_count():
    """Entri lama kosong yang tetap kosong tidak dihitung."""
    both = H + 'msgid "A"\nmsgstr ""\n'
    assert not has_new_content(both, both)


def test_broken_new_file_raises():
    """Berkas baru yang rusak melempar PoParseError."""
    with pytest.raises(PoParseError):
        has_new_content(None, "rusak\n")


def test_empty_strings_do_not_block_other_translation():
    """String kosong lain tidak menahan terjemahan yang berubah."""
    head = H + 'msgid "A"\nmsgstr ""\n\nmsgid "B"\nmsgstr "b"\n'
    assert has_new_content(H + 'msgid "A"\nmsgstr ""\n', head)


def test_context_is_part_of_key():
    """Msgctxt membedakan entri bermsgid sama."""
    base = H + 'msgctxt "x"\nmsgid "A"\nmsgstr "a"\n'
    head = H + 'msgctxt "y"\nmsgid "A"\nmsgstr "a"\n'
    assert has_new_content(base, head)


def test_plural_translation_counts():
    """Bentuk jamak yang baru terisi dihitung."""
    base = H + 'msgid "A"\nmsgid_plural "As"\nmsgstr[0] ""\n'
    head = H + 'msgid "A"\nmsgid_plural "As"\nmsgstr[0] "a"\n'
    assert has_new_content(base, head)


def test_broken_po_raises():
    """Berkas rusak melempar PoParseError."""
    with pytest.raises(PoParseError):
        has_new_content(None, "ini bukan berkas po\n")
