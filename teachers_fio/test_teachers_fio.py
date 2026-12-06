"""Тесты справочника полных ФИО преподавателей."""

from __future__ import annotations

from teachers_fio import (
    format_multi_match,
    full_name_to_initials,
    merge_fio_maps,
    teachers_fio_rows,
)


def test_full_name_to_initials():
    assert full_name_to_initials("Акопян Ольга Владимировна") == "Акопян О.В."
    assert full_name_to_initials("Иванов Иван") == "Иванов И."
    assert full_name_to_initials("Вегнер-Козлова Екатерина Олеговна") == "Вегнер-Козлова Е.О."
    assert full_name_to_initials("Гусева А.Ф.") is None


def test_teachers_fio_rows_merge_map():
    rows = teachers_fio_rows(
        teacher_names=["Акопян О.В.", "Неизвестный Н.Н."],
        fio_map={"Акопян О.В.": "Акопян Ольга Владимировна"},
    )
    by_name = {row["initials"]: row["full_name"] for row in rows}
    assert by_name["Акопян О.В."] == "Акопян Ольга Владимировна"
    assert by_name["Неизвестный Н.Н."] == ""
    assert len(rows) == 2


def test_merge_prefers_real_full_name():
    merged = merge_fio_maps(
        {"Алексеева А.С.": "Алексеева А С"},
        {"Алексеева А.С.": "Алексеева Анна Симховна"},
    )
    assert merged["Алексеева А.С."] == "Алексеева Анна Симховна"


def test_merge_keeps_multi_match_note():
    note = format_multi_match(
        ["Аксенова Татьяна Валерьевна", "Аксенова Татьяна Владимировна"],
        source="urfu.ru",
    )
    merged = merge_fio_maps({}, {"Аксенова Т.В.": note})
    assert merged["Аксенова Т.В."].startswith("несколько совпадений")
    assert "Аксенова Татьяна Валерьевна" in merged["Аксенова Т.В."]
    assert "Аксенова Татьяна Владимировна" in merged["Аксенова Т.В."]


def test_merge_source_conflict_note():
    merged = merge_fio_maps(
        {"Иванов И.И.": "Иванов Иван Иванович"},
        {"Иванов И.И.": "Иванов Игорь Игоревич"},
    )
    assert merged["Иванов И.И."].startswith("спорно")
    assert "Иванов Иван Иванович" in merged["Иванов И.И."]
    assert "Иванов Игорь Игоревич" in merged["Иванов И.И."]
