"""Тесты каталога и экспорта анкеты пожеланий."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path

import openpyxl
import pandas as pd

from app.wishes_catalog import (
    build_catalog_from_excels,
    load_catalog,
    normalize_catalog,
    pairs_for_campus,
    upsert_teacher,
)
from app.wishes_export import (
    TEMPLATE_PATH,
    apply_preset,
    cannot_header,
    editor_rows_from_grid,
    empty_grid,
    export_wishes_xlsx,
    grid_from_editor_rows,
    want_header,
)


def test_default_catalog_has_teachers():
    catalog = load_catalog()
    assert len(catalog["teachers"]) >= 100
    assert "лекция" in catalog["lesson_types"]
    sample = catalog["teachers"][0]
    assert sample["name"]
    assert sample["assignments"]


def test_upsert_and_normalize_teacher():
    catalog = normalize_catalog({"teachers": []})
    catalog = upsert_teacher(
        catalog,
        name="Тестов Т.Т.",
        assignments=[
            {
                "discipline": "Тестовая химия",
                "lesson_type": "лекция",
                "groups": ["МЕН-100001"],
            }
        ],
    )
    assert catalog["teachers"][0]["name"] == "Тестов Т.Т."
    assert "Тестовая химия" in catalog["disciplines"]
    assert "МЕН-100001" in catalog["groups"]


def test_apply_preset_blocks_days_and_pairs():
    grid = empty_grid()
    grid = apply_preset(
        grid,
        forbidden_days=["суббота"],
        min_pair=2,
        max_pair=4,
        preferred_days=["понедельник"],
        day_part="утро",
    )
    assert grid["суббота"][1] == "нельзя"
    assert grid["понедельник"][1] == "нельзя"  # раньше min_pair
    assert grid["понедельник"][2] == "нежелательно"
    assert grid["понедельник"][5] == "нельзя"


def test_campus_pair_counts_and_symbols():
    assert pairs_for_campus("Куйбышева") == [1, 2, 3, 4, 5, 6]
    assert pairs_for_campus("Тургенева") == [1, 2, 3, 4, 5, 6, 7]

    pairs = pairs_for_campus("Тургенева")
    grid = empty_grid(pairs=pairs)
    grid["понедельник"][7] = "нельзя"
    grid["вторник"][1] = "нежелательно"

    rows = editor_rows_from_grid(grid, pairs=pairs)
    assert rows[0]["7"] == "🔴"
    assert rows[1]["1"] == "🟡"
    assert rows[0]["1"] == "🟢"

    restored = grid_from_editor_rows(rows, pairs=pairs)
    assert restored["понедельник"][7] == "нельзя"
    assert restored["вторник"][1] == "нежелательно"


def test_store_entry_keeps_campus_and_blocked_reason():
    from app.wishes_store import normalize_entry

    grid = empty_grid(pairs=pairs_for_campus("Тургенева"))
    grid["среда"][7] = "нельзя"
    entry = normalize_entry(
        {
            "teacher": "Тестов Т.Т.",
            "discipline": "Тест",
            "lesson_type": "лекция",
            "groups": ["МЕН-1"],
            "campus": "Тургенева",
            "grid": grid,
            "blocked_reason": "работаю в другом корпусе",
        }
    )
    assert entry["campus"] == "Тургенева"
    assert entry["blocked_reason"] == "работаю в другом корпусе"
    assert entry["grid"]["среда"][7] == "нельзя"


def test_export_turgeneva_has_seventh_pair():
    pairs = pairs_for_campus("Тургенева")
    grid = empty_grid(pairs=pairs)
    grid["понедельник"][7] = "нельзя"
    payload = export_wishes_xlsx(
        [
            {
                "teacher": "Тестов Т.Т.",
                "discipline": "Тест",
                "lesson_type": "лекция",
                "groups": ["МЕН-1"],
                "campus": "Тургенева",
                "grid": grid,
                "blocked_reason": "работаю в другом корпусе",
            }
        ]
    )
    workbook = openpyxl.load_workbook(BytesIO(payload))
    headers = [cell.value for cell in workbook["Сетка_широкая"][1]]
    assert cannot_header("понедельник", 7) in headers
    assert want_header("понедельник", 7) in headers
    assert "Причина запретов" in (workbook["Заметки"]["D2"].value or "")


def test_export_matches_template_layout():
    grid = empty_grid()
    grid["понедельник"][5] = "нельзя"
    grid["среда"][6] = "нельзя"
    grid["вторник"][2] = "желательно"
    payload = export_wishes_xlsx(
        [
            {
                "teacher": "Гусева А.Ф.",
                "discipline": "Общая химия",
                "lesson_type": "лекция",
                "groups": ["МЕН-160409", "МЕН-162401"],
                "fixed_room": "304",
                "room_type": "м",
                "capacity": 40,
                "equipment": ["board", "screen"],
                "grid": grid,
                "notes": "на усмотрение",
            }
        ]
    )
    workbook = openpyxl.load_workbook(BytesIO(payload))
    assert workbook.sheetnames[:5] == [
        "Инструкция",
        "Преподаватели",
        "Анкета",
        "Сетка",
        "Сетка_широкая",
    ]
    assert workbook.active.title == "Преподаватели"
    assert "Заметки" in workbook.sheetnames
    assert "Справка_поля" in workbook.sheetnames

    anketa = workbook["Анкета"]
    assert anketa["A1"].value == "ФИО"
    assert anketa["B1"].value == "Дисциплина"
    assert anketa["A1"].font.bold is True
    assert str(anketa["A1"].fill.fgColor.rgb).endswith("1F4E78")
    assert anketa["A2"].value == "Гусева А.Ф."
    assert anketa["B2"].value == "Общая химия"
    assert anketa["E2"].value == "304"

    wide = workbook["Сетка_широкая"]
    headers = [cell.value for cell in wide[1]]
    assert "Дисциплина" in headers
    assert cannot_header("понедельник", 5) in headers
    assert want_header("вторник", 2) in headers
    wide_row = {headers[index]: wide.cell(2, index + 1).value for index in range(len(headers))}
    assert wide_row[cannot_header("понедельник", 5)] == "5 пара"
    assert wide_row[want_header("вторник", 2)] == "2 пара"

    grid_sheet = workbook["Сетка"]
    statuses = [grid_sheet.cell(row, 7).value for row in range(2, grid_sheet.max_row + 1)]
    assert statuses.count("нельзя") == 2
    assert statuses.count("нежелательно") == 1

    notes = workbook["Заметки"]
    assert notes["D2"].value == "на усмотрение"

    teachers = workbook["Преподаватели"]
    assert teachers["A1"].value == "Фамилия и инициалы"
    assert teachers["B1"].value == "Полное ФИО"
    initials = [teachers.cell(row, 1).value for row in range(2, teachers.max_row + 1)]
    assert "Гусева А.Ф." in initials
    assert TEMPLATE_PATH.exists()


def test_exported_template_readable_by_importer(tmp_path):
    from parser.importer import Importer

    grid = empty_grid()
    grid["понедельник"][5] = "нельзя"
    grid["среда"][6] = "нельзя"
    payload = export_wishes_xlsx(
        [
            {
                "teacher": "Гусева А.Ф.",
                "discipline": "Общая химия",
                "lesson_type": "лекция",
                "groups": ["МЕН-160409"],
                "fixed_room": "304",
                "room_type": "м",
                "capacity": 40,
                "equipment": ["screen"],
                "grid": grid,
                "notes": "тест",
            }
        ]
    )
    desires_path = tmp_path / "wishes.xlsx"
    desires_path.write_bytes(payload)

    root = Path(__file__).resolve().parents[1]
    importer = Importer(
        courses_file=root / "parser" / "tables" / "table.xlsx",
        rooms_file=root / "parser" / "tables" / "rooms.xlsx",
        desires_file=desires_path,
        save_path=tmp_path / "out.json",
        config=root / "parser" / "config.json",
    )
    data = importer.parse_from_excel()
    hit = [
        item
        for item in data["teachers_impossible_slots"]
        if item["teacher_id"] == "Гусева А.Ф." and item.get("timeslots_ids")
    ]
    assert hit
    assert len(hit[0]["timeslots_ids"]) >= 2
    wanted = [
        item
        for item in data["teachers_wanted_slots"]
        if item["teacher_id"] == "Гусева А.Ф."
    ]
    assert wanted
    assert wanted[0].get("fixed_room")
    assert "screen" in (wanted[0].get("room_requirements") or [])


def test_build_catalog_from_project_tables():
    root = Path(__file__).resolve().parents[1]
    courses = root / "parser" / "tables" / "table.xlsx"
    desires = root / "parser" / "tables" / "table3.xlsx"
    rooms = root / "parser" / "tables" / "rooms.xlsx"
    if not rooms.exists():
        rooms = root / "parser" / "tables" / "table2.xlsx"
    if not courses.exists():
        return
    catalog = build_catalog_from_excels(
        courses_path=courses,
        desires_path=desires if desires.exists() else None,
        rooms_path=rooms if rooms.exists() else None,
    )
    assert len(catalog["teachers"]) > 50
    assert len(catalog["disciplines"]) > 50
    assert catalog["rooms"]


def test_free_text_time_wishes_parsed_by_parser(tmp_path):
    from parser.importer import Importer

    root = Path(__file__).resolve().parents[1]
    importer = Importer(
        courses_file=root / "parser" / "tables" / "table.xlsx",
        rooms_file=root / "parser" / "tables" / "rooms.xlsx",
        desires_file=root / "parser" / "tables" / "table3.xlsx",
        save_path=tmp_path / "out.json",
        config=root / "parser" / "config.json",
    )
    data = importer.parse_from_excel()

    # Ветка rooms-parser разбирает свободный текст «Пожелания по времени пар».
    courses_with_rules = [
        course for course in data["courses"] if course.get("time_wish_rules")
    ]
    assert courses_with_rules, "ожидались разобранные time_wish_rules"
    required_rule_keys = {
        "scope",
        "teacher_id",
        "soft",
        "forbidden_days",
        "forbidden_slot_ids",
        "source",
    }
    for course in courses_with_rules:
        assert course.get("time_wish_raw")
        for rule in course["time_wish_rules"]:
            assert required_rule_keys <= set(rule)

    # Текст без распознанного правила сохраняется отдельно и не роняет импорт.
    unmanaged = [
        course for course in data["courses"] if course.get("time_wish_unmanaged")
    ]
    assert all(isinstance(course["time_wish_unmanaged"], list) for course in unmanaged)
    from mvp_1 import collect_unmanaged_wish_warnings

    assert collect_unmanaged_wish_warnings(
        data.get("course_instances") or [], data["courses"]
    ) == []


def test_wishes_store_upsert_and_export(tmp_path):
    from app import wishes_store
    from app.wishes_store import (
        find_entry,
        get_current_xlsx_bytes,
        load_entries,
        save_entries,
        upsert_entry,
    )

    store = tmp_path / "store.json"
    xlsx = tmp_path / "current.xlsx"
    grid = empty_grid()
    grid["понедельник"][1] = "нельзя"

    entries = upsert_entry(
        [],
        {
            "teacher": "Тестов Т.Т.",
            "discipline": "Тест",
            "lesson_type": "лекция",
            "groups": ["МЕН-1"],
            "grid": grid,
            "notes": "раз",
        },
    )
    grid["понедельник"][1] = "желательно"
    entries = upsert_entry(
        entries,
        {
            "teacher": "Тестов Т.Т.",
            "discipline": "Тест",
            "lesson_type": "лекция",
            "groups": ["МЕН-1", "МЕН-2"],
            "grid": grid,
            "notes": "два",
        },
    )
    assert len(entries) == 1
    assert entries[0]["notes"] == "два"
    assert entries[0]["grid"]["понедельник"][1] == "нежелательно"

    old_store, old_xlsx = wishes_store.STORE_PATH, wishes_store.CURRENT_XLSX_PATH
    wishes_store.STORE_PATH = store
    wishes_store.CURRENT_XLSX_PATH = xlsx
    try:
        save_entries(entries)
        loaded = load_entries()
        assert find_entry(
            loaded, teacher="Тестов Т.Т.", discipline="Тест", lesson_type="лекция"
        )
        payload = get_current_xlsx_bytes()
        assert payload and xlsx.exists()
        workbook = openpyxl.load_workbook(BytesIO(payload))
        assert workbook.sheetnames[0] == "Инструкция"
        assert workbook["Анкета"]["A2"].value == "Тестов Т.Т."
    finally:
        wishes_store.STORE_PATH = old_store
        wishes_store.CURRENT_XLSX_PATH = old_xlsx
