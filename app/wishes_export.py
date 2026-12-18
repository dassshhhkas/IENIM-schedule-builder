"""Сборка Excel анкеты пожеланий в оформлении шаблона + совместимость с парсером."""

from __future__ import annotations

from copy import copy
from io import BytesIO
from pathlib import Path
from typing import Any

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from teachers_fio import teachers_fio_rows
from app.wishes_catalog import (
    DAYS,
    EQUIPMENT,
    PAIRS,
    PAIRS_WITH_SEVEN,
    ROOM_TYPE_LABELS,
    ROOT,
    SLOT_ALLOWED,
    SLOT_BLOCKED,
    SLOT_DISCOURAGED,
    SLOT_DISPLAY,
    SLOT_EMPTY,
    SLOT_WANTED,
    normalize_room_type,
    pairs_for_campus,
    split_groups,
    soften_unjustified_blocks,
)

TEMPLATE_PATH = ROOT / "docs" / "templates" / "teacher_wishes_template.xlsx"

# Старые заголовки table3 — для обратной совместимости тестов/парсера
IDENTITY_HEADERS = [
    "ФИО",
    "Какую дисциплину вы ведете?",
    "Тип дисциплины",
    "Укажите группы, у которых вы ведете эту дисциплину",
    "Аудитория",
]

EQUIPMENT_HEADERS = [
    f"Что должно быть в аудитории / {item['label']}" for item in EQUIPMENT
]

META_HEADERS = [
    "Филиал аудитории",
    "Вид аудитории",
    "Вместимость",
    "Другие комментарии",
]

ANKETA_EQUIPMENT_COLUMNS = {
    "board": "Доска любая",
    "chalkboard": "Доска меловая",
    "whiteboard": "Доска маркерная",
    "multimedia_board": "Мультимедиа-доска",
    "screen": "Экран",
    "blinds": "Жалюзи",
    "acoustic_system": "Акустика",
}

HEADER_FILL = PatternFill("solid", fgColor="1F4E78")
HEADER_FONT = Font(bold=True, color="FFFFFF", size=9)


# Как в шаблоне / table3: «в среду», «во вторник», «в пятницу»…
DAY_HEADER_FORMS = {
    "понедельник": "в понедельник",
    "вторник": "во вторник",
    "среда": "в среду",
    "четверг": "в четверг",
    "пятница": "в пятницу",
    "суббота": "в субботу",
}


def day_header_phrase(day: str) -> str:
    key = (day or "").strip().casefold()
    return DAY_HEADER_FORMS.get(key, f"в {day}")


def day_preposition(day: str) -> str:
    phrase = day_header_phrase(day)
    return phrase.split(" ", 1)[0]


def cannot_header(day: str, pair: int) -> str:
    return f"Не могу {day_header_phrase(day)} / {pair} пара"


def want_header(day: str, pair: int) -> str:
    return f"Хочу {day_header_phrase(day)} / {pair} пара"


def slot_headers(*, include_pair_7: bool = True) -> list[str]:
    pairs = list(PAIRS) + ([7] if include_pair_7 else [])
    headers: list[str] = []
    for day in DAYS:
        for pair in pairs:
            headers.append(cannot_header(day, pair))
    for day in DAYS:
        for pair in pairs:
            headers.append(want_header(day, pair))
    return headers


def build_headers(*, include_pair_7: bool = True) -> list[str]:
    return IDENTITY_HEADERS + EQUIPMENT_HEADERS + META_HEADERS + slot_headers(
        include_pair_7=include_pair_7
    )


def empty_grid(
    pair_count: int | None = None,
    *,
    pairs: list[int] | None = None,
) -> dict[str, dict[int, str]]:
    pair_numbers = list(pairs) if pairs is not None else [
        pair for pair in PAIRS_WITH_SEVEN
        if pair <= (pair_count if pair_count is not None else 6)
    ]
    return {day: {pair: SLOT_ALLOWED for pair in pair_numbers} for day in DAYS}


def normalize_slot_status(value: object) -> str:
    text = str(value or "").strip().casefold()
    if text in {SLOT_BLOCKED, "✕", "x", "х", "🔴"}:
        return SLOT_BLOCKED
    if text in {SLOT_DISCOURAGED, "желательно", "хочу", "✓", "🟡"}:
        return SLOT_DISCOURAGED
    return SLOT_ALLOWED


def apply_preset(
    grid: dict[str, dict[int, str]],
    *,
    forbidden_days: list[str] | None = None,
    preferred_days: list[str] | None = None,
    min_pair: int | None = None,
    max_pair: int | None = None,
    day_part: str | None = None,
) -> dict[str, dict[int, str]]:
    """Быстрые правила → отметки в сетке (для текущего парсера)."""
    result = {day: dict(pairs) for day, pairs in grid.items()}
    for day in forbidden_days or []:
        if day in result:
            for pair in PAIRS:
                result[day][pair] = SLOT_BLOCKED
    if min_pair is not None:
        for day, pairs in result.items():
            for pair in PAIRS:
                if pair < min_pair and pairs[pair] != SLOT_BLOCKED:
                    pairs[pair] = SLOT_BLOCKED
    if max_pair is not None:
        for day, pairs in result.items():
            for pair in PAIRS:
                if pair > max_pair and pairs[pair] != SLOT_BLOCKED:
                    pairs[pair] = SLOT_BLOCKED
    part = (day_part or "").strip().casefold()
    if part == "утро":
        preferred_pairs = {1, 2, 3}
    elif part == "день":
        preferred_pairs = {3, 4}
    elif part == "вечер":
        preferred_pairs = {5, 6}
    else:
        preferred_pairs = set()
    target_days = preferred_days or list(DAYS)
    for day in target_days:
        if day not in result:
            continue
        for pair in preferred_pairs:
            if result[day][pair] == SLOT_ALLOWED:
                result[day][pair] = SLOT_WANTED
    return result


def grid_from_editor_rows(
    rows: list[dict[str, Any]],
    pair_count: int | None = None,
    *,
    pairs: list[int] | None = None,
) -> dict[str, dict[int, str]]:
    if pairs is None and pair_count is None:
        pair_count = max(
            (int(key) for row in rows for key in row if str(key).isdigit()),
            default=6,
        )
    pair_numbers = list(pairs) if pairs is not None else [
        pair for pair in PAIRS_WITH_SEVEN if pair <= pair_count
    ]
    grid = empty_grid(pairs=pair_numbers)
    for row in rows:
        day = str(row.get("День") or "").strip().casefold()
        if day not in grid:
            continue
        for pair in grid[day]:
            grid[day][pair] = normalize_slot_status(row.get(str(pair)))
    return grid


def editor_rows_from_grid(
    grid: dict[str, dict[int, str]],
    pair_count: int | None = None,
    *,
    pairs: list[int] | None = None,
) -> list[dict[str, Any]]:
    if pairs is None and pair_count is None:
        pair_count = max(
            (int(pair) for pairs in grid.values() for pair in pairs),
            default=6,
        )
    pair_numbers = list(pairs) if pairs is not None else [
        pair for pair in PAIRS_WITH_SEVEN if pair <= pair_count
    ]
    rows = []
    for day in DAYS:
        row: dict[str, Any] = {"День": day}
        day_pairs = grid.get(day, {})
        for pair in pair_numbers:
            value = day_pairs.get(pair, day_pairs.get(str(pair), SLOT_ALLOWED))
            row[str(pair)] = SLOT_DISPLAY.get(
                normalize_slot_status(value), SLOT_DISPLAY[SLOT_ALLOWED]
            )
        rows.append(row)
    return rows


def _groups_text(entry: dict[str, Any]) -> str:
    groups = entry.get("groups") or []
    if isinstance(groups, str):
        groups = split_groups(groups)
    return ", ".join(groups)


def _equipment_set(entry: dict[str, Any]) -> set[str]:
    return {str(item) for item in (entry.get("equipment") or [])}


def _entry_pairs(entry: dict[str, Any]) -> list[int]:
    return pairs_for_campus(entry.get("branch") or entry.get("campus"))


def _entry_uses_pair_7(entry: dict[str, Any]) -> bool:
    if 7 in _entry_pairs(entry):
        return True
    grid = entry.get("grid") or {}
    for pairs in grid.values():
        if not isinstance(pairs, dict):
            continue
        for pair in (7, "7"):
            if pair in pairs and pairs[pair] != SLOT_EMPTY:
                return True
    return False


def _comments_text(entry: dict[str, Any]) -> str:
    parts = []
    notes = str(entry.get("notes") or "").strip()
    reason = str(entry.get("cannot_reason") or entry.get("blocked_reason") or "").strip()
    if notes:
        parts.append(notes)
    if reason:
        parts.append(f"Причина запретов: {reason}")
    return "\n".join(parts)


def wish_entry_to_row(entry: dict[str, Any], headers: list[str]) -> list[Any]:
    """Строка в старом формате table3 (для совместимости)."""
    values = {header: None for header in headers}
    values["ФИО"] = entry.get("teacher")
    values["Какую дисциплину вы ведете?"] = entry.get("discipline")
    values["Тип дисциплины"] = entry.get("lesson_type")
    values["Укажите группы, у которых вы ведете эту дисциплину"] = _groups_text(entry)
    values["Аудитория"] = entry.get("fixed_room") or None
    values["Филиал аудитории"] = entry.get("room_campus") or None
    room_type = entry.get("room_type")
    if room_type and room_type != "без разницы":
        normalized_room_type = normalize_room_type(room_type)
        values["Вид аудитории"] = ROOM_TYPE_LABELS.get(
            normalized_room_type, normalized_room_type
        )
    capacity = entry.get("capacity")
    values["Вместимость"] = capacity if capacity not in (None, "") else None
    # Заметки — только лист «Заметки», в машиночитаемые колонки не пишем.
    values["Другие комментарии"] = _comments_text(entry) or None

    equipment = _equipment_set(entry)
    for item in EQUIPMENT:
        header = f"Что должно быть в аудитории / {item['label']}"
        if item["code"] in equipment or item["label"] in equipment:
            values[header] = "да"

    pairs = _entry_pairs(entry)
    grid = entry.get("grid") or empty_grid(pairs=pairs)
    grid = soften_unjustified_blocks(
        grid, entry.get("cannot_reason") or entry.get("blocked_reason")
    )
    for day in DAYS:
        for pair in pairs:
            status = normalize_slot_status(grid.get(day, {}).get(pair, SLOT_ALLOWED))
            if status == SLOT_BLOCKED:
                values[cannot_header(day, pair)] = f"{pair} пара"
            elif status == SLOT_DISCOURAGED:
                values[want_header(day, pair)] = f"{pair} пара"
    return [values.get(header) for header in headers]


def _clear_data_rows(sheet: Worksheet) -> None:
    if sheet.max_row and sheet.max_row > 1:
        sheet.delete_rows(2, sheet.max_row - 1)


def _style_header_row(sheet: Worksheet) -> None:
    for cell in sheet[1]:
        if cell.value is None:
            continue
        cell.fill = copy(HEADER_FILL)
        cell.font = copy(HEADER_FONT)
        cell.alignment = Alignment(wrap_text=True, vertical="center")


def _ensure_wide_pair_columns(sheet: Worksheet, *, include_pair_7: bool) -> None:
    """Дописать в шаблон недостающие колонки 7-й пары (для Тургенева)."""
    if not include_pair_7:
        return
    headers = [cell.value for cell in sheet[1]]
    missing = [header for header in slot_headers(include_pair_7=True) if header not in headers]
    if not missing:
        return
    start = sheet.max_column + 1
    for offset, header in enumerate(missing):
        sheet.cell(row=1, column=start + offset, value=header)
    _style_header_row(sheet)


def _append_styled_row(sheet: Worksheet, values: list[Any]) -> None:
    # Cells added by openpyxl already use the workbook's normal data font.
    # Avoid assigning a Font object to every cell: the wide grid can contain
    # more than 100,000 cells, and repeated style copying makes saves crawl.
    sheet.append(values)


def _forbidden_days_from_grid(
    grid: dict[str, dict[int, str]],
    pairs: list[int] | None = None,
) -> set[str]:
    blocked = set()
    pair_numbers = list(pairs) if pairs is not None else (
        sorted({int(pair) for pairs in grid.values() for pair in pairs}) or PAIRS
    )
    for day in DAYS:
        if all(grid.get(day, {}).get(pair) == SLOT_BLOCKED for pair in pair_numbers):
            blocked.add(day)
    return blocked


def _preferred_days_from_grid(
    grid: dict[str, dict[int, str]],
    pairs: list[int] | None = None,
) -> set[str]:
    preferred = set()
    pair_numbers = list(pairs or PAIRS)
    for day in DAYS:
        if any(
            grid.get(day, {}).get(pair) == SLOT_DISCOURAGED
            for pair in pair_numbers
        ):
            preferred.add(day)
    return preferred


def _fill_anketa(sheet: Worksheet, entries: list[dict[str, Any]]) -> None:
    headers = [cell.value for cell in sheet[1]]
    _clear_data_rows(sheet)
    for entry in entries:
        pairs = _entry_pairs(entry)
        grid = entry.get("grid") or empty_grid(pairs=pairs)
        reason = entry.get("cannot_reason") or entry.get("blocked_reason")
        grid = soften_unjustified_blocks(grid, reason)
        forbidden = _forbidden_days_from_grid(grid, pairs)
        preferred = _preferred_days_from_grid(grid, pairs)
        equipment = _equipment_set(entry)
        values_map: dict[str, Any] = {
            "ФИО": entry.get("teacher"),
            "Дисциплина": entry.get("discipline"),
            "Тип занятия": entry.get("lesson_type"),
            "Группы": _groups_text(entry),
            "Закреплённая аудитория": entry.get("fixed_room") or None,
            "Филиал аудитории": entry.get("room_campus") or None,
            "Вид аудитории": (
                ROOM_TYPE_LABELS.get(
                    normalize_room_type(entry.get("room_type")),
                    normalize_room_type(entry.get("room_type")),
                )
                if entry.get("room_type") and entry.get("room_type") != "без разницы"
                else None
            ),
            "Мин. вместимость": entry.get("capacity") or None,
            "Другие комментарии": _comments_text(entry) or None,
        }
        for code, column in ANKETA_EQUIPMENT_COLUMNS.items():
            label = next((item["label"] for item in EQUIPMENT if item["code"] == code), "")
            if code in equipment or label in equipment:
                values_map[column] = "да"
        for day in DAYS:
            values_map[f"Запрет: {day}"] = "да" if day in forbidden else None
            values_map[f"Предпочтение: {day}"] = "да" if day in preferred else None
        _append_styled_row(sheet, [values_map.get(header) for header in headers])
    if sheet.max_row >= 1:
        sheet.auto_filter.ref = f"A1:{get_column_letter(sheet.max_column)}{sheet.max_row}"
    sheet.freeze_panes = "A2"


def _fill_grid_long(sheet: Worksheet, entries: list[dict[str, Any]]) -> None:
    sheet["H1"] = "Филиал"
    _style_header_row(sheet)
    _clear_data_rows(sheet)
    for entry in entries:
        groups_text = _groups_text(entry)
        pairs = _entry_pairs(entry)
        grid = entry.get("grid") or empty_grid(pairs=pairs)
        grid = soften_unjustified_blocks(
            grid, entry.get("cannot_reason") or entry.get("blocked_reason")
        )
        for day in DAYS:
            for pair in pairs:
                status = normalize_slot_status(grid.get(day, {}).get(pair, SLOT_ALLOWED))
                # В длинную сетку пишем только ограничения и мягкие пожелания.
                # Отсутствие строки означает «можно»; это сокращает Excel и ускоряет сохранение.
                if status in {SLOT_BLOCKED, SLOT_DISCOURAGED}:
                    _append_styled_row(
                        sheet,
                        [
                            entry.get("teacher"),
                            entry.get("discipline"),
                            entry.get("lesson_type"),
                            groups_text,
                            day,
                            pair,
                            status,
                            entry.get("branch") or entry.get("campus") or "Тургенева",
                        ],
                    )
    if sheet.max_row >= 1:
        sheet.auto_filter.ref = f"A1:{get_column_letter(sheet.max_column)}{max(sheet.max_row, 1)}"
    sheet.freeze_panes = "A2"


def _fill_grid_wide(sheet: Worksheet, entries: list[dict[str, Any]]) -> None:
    headers = [
        "ФИО",
        "Дисциплина",
        "Тип занятия",
        "Группы",
        *slot_headers(include_pair_7=True),
    ]
    for column, header in enumerate(headers, start=1):
        sheet.cell(1, column, header)
    _style_header_row(sheet)
    _clear_data_rows(sheet)
    for entry in entries:
        values_map: dict[str, Any] = {
            "ФИО": entry.get("teacher"),
            "Дисциплина": entry.get("discipline"),
            "Тип занятия": entry.get("lesson_type"),
            "Группы": _groups_text(entry),
        }
        pairs = _entry_pairs(entry)
        grid = entry.get("grid") or empty_grid(pairs=pairs)
        grid = soften_unjustified_blocks(
            grid, entry.get("cannot_reason") or entry.get("blocked_reason")
        )
        for day in DAYS:
            for pair in pairs:
                status = normalize_slot_status(grid.get(day, {}).get(pair, SLOT_ALLOWED))
                if status == SLOT_BLOCKED:
                    values_map[cannot_header(day, pair)] = f"{pair} пара"
                elif status == SLOT_DISCOURAGED:
                    values_map[want_header(day, pair)] = f"{pair} пара"
        _append_styled_row(sheet, [values_map.get(header) for header in headers])
    sheet.freeze_panes = "E2"


def _fill_notes(sheet: Worksheet, entries: list[dict[str, Any]]) -> None:
    sheet["E1"] = "Причина запрета времени (проверить вручную)"
    sheet["F1"] = "Филиал"
    _style_header_row(sheet)
    _clear_data_rows(sheet)
    for entry in entries:
        note = _comments_text(entry)
        _append_styled_row(
            sheet,
            [
                entry.get("teacher"),
                entry.get("discipline"),
                entry.get("lesson_type"),
                note or None,
                (entry.get("cannot_reason") or entry.get("blocked_reason") or "").strip() or None,
                entry.get("branch") or entry.get("campus") or "Тургенева",
            ],
        )
    sheet.column_dimensions["E"].width = 45
    sheet.column_dimensions["F"].width = 18


def _ensure_teachers_sheet(workbook: Workbook) -> Worksheet:
    if "Преподаватели" in workbook.sheetnames:
        sheet = workbook["Преподаватели"]
    else:
        # после «Заметки», перед «Справка_поля» если есть
        if "Справка_поля" in workbook.sheetnames:
            index = workbook.sheetnames.index("Справка_поля")
            sheet = workbook.create_sheet("Преподаватели", index)
        else:
            sheet = workbook.create_sheet("Преподаватели")
        sheet.append(["Фамилия и инициалы", "Полное ФИО"])
        _style_header_row(sheet)
        sheet.column_dimensions["A"].width = 22
        sheet.column_dimensions["B"].width = 36
        sheet.freeze_panes = "A2"
    # на случай старого шаблона без заголовков
    if sheet["A1"].value is None:
        sheet["A1"] = "Фамилия и инициалы"
        sheet["B1"] = "Полное ФИО"
        _style_header_row(sheet)
    return sheet


def _fill_teachers(sheet: Worksheet, entries: list[dict[str, Any]]) -> None:
    names: list[str] = []
    for entry in entries:
        teacher = str(entry.get("teacher") or "").strip()
        if teacher:
            names.append(teacher)
    # дополнить каталогом нагрузки, чтобы были и те, у кого ещё нет анкеты
    try:
        from app.wishes_catalog import load_catalog

        for teacher in load_catalog().get("teachers") or []:
            name = str(teacher.get("name") or "").strip()
            if name:
                names.append(name)
    except Exception:
        pass
    rows = teachers_fio_rows(teacher_names=names)
    _clear_data_rows(sheet)
    for row in rows:
        _append_styled_row(sheet, [row["initials"], row["full_name"] or None])
    if sheet.max_row >= 1:
        sheet.auto_filter.ref = f"A1:B{max(sheet.max_row, 1)}"
    sheet.freeze_panes = "A2"


def _export_from_template(entries: list[dict[str, Any]], template: Path) -> bytes:
    workbook = load_workbook(template)
    _fill_anketa(workbook["Анкета"], entries)
    _fill_grid_long(workbook["Сетка"], entries)
    _ensure_wide_pair_columns(
        workbook["Сетка_широкая"],
        include_pair_7=any(_entry_uses_pair_7(entry) for entry in entries),
    )
    _fill_grid_wide(workbook["Сетка_широкая"], entries)
    _fill_notes(workbook["Заметки"], entries)
    teachers_sheet = _ensure_teachers_sheet(workbook)
    _fill_teachers(teachers_sheet, entries)
    workbook.move_sheet(teachers_sheet, offset=1 - workbook.index(teachers_sheet))
    workbook.active = workbook.index(teachers_sheet)
    # Инструкция и Справка_поля остаются как в шаблоне
    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def _export_fallback_workbook(entries: list[dict[str, Any]]) -> bytes:
    """Если шаблон недоступен — собрать те же листы вручную."""
    workbook = Workbook()
    instruction = workbook.active
    instruction.title = "Инструкция"
    instruction["A1"] = "Как заполнить анкету пожеланий преподавателя"
    instruction["A1"].font = Font(bold=True, size=16)
    instruction["A2"] = (
        "Файл для сборки расписания ИЕНИМ. Листы: Анкета, Сетка, Сетка_широкая, Заметки."
    )
    instruction.column_dimensions["A"].width = 118

    anketa = workbook.create_sheet("Анкета")
    anketa_headers = [
        "ФИО",
        "Дисциплина",
        "Тип занятия",
        "Группы",
        "Закреплённая аудитория",
        "Филиал аудитории",
        "Вид аудитории",
        "Мин. вместимость",
        *ANKETA_EQUIPMENT_COLUMNS.values(),
        *[f"Запрет: {day}" for day in DAYS],
        "Не раньше пары (1-6)",
        "Не позже пары (1-6)",
        "Часть дня",
        "Макс. пар в день",
        "Правила жёсткие?",
        *[f"Предпочтение: {day}" for day in DAYS],
    ]
    anketa.append(anketa_headers)
    _style_header_row(anketa)
    _fill_anketa(anketa, entries)

    grid = workbook.create_sheet("Сетка")
    grid.append(["ФИО", "Дисциплина", "Тип занятия", "Группы", "День", "Пара", "Статус"])
    _style_header_row(grid)
    _fill_grid_long(grid, entries)

    wide = workbook.create_sheet("Сетка_широкая")
    wide_headers = [
        "ФИО",
        "Дисциплина",
        "Тип занятия",
        "Группы",
        *slot_headers(include_pair_7=True),
    ]
    wide.append(wide_headers)
    _style_header_row(wide)
    _fill_grid_wide(wide, entries)

    notes = workbook.create_sheet("Заметки")
    notes.append(
        [
            "ФИО",
            "Дисциплина",
            "Тип занятия",
            "Текст для составителя (программа НЕ читает)",
            "Причина запрета времени (проверить вручную)",
            "Филиал",
        ]
    )
    _style_header_row(notes)
    _fill_notes(notes, entries)

    teachers = workbook.create_sheet("Преподаватели")
    teachers.append(["Фамилия и инициалы", "Полное ФИО"])
    _style_header_row(teachers)
    teachers.column_dimensions["A"].width = 22
    teachers.column_dimensions["B"].width = 36
    _fill_teachers(teachers, entries)
    workbook.move_sheet(teachers, offset=1 - workbook.index(teachers))
    workbook.active = workbook.index(teachers)

    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def export_wishes_xlsx(entries: list[dict[str, Any]]) -> bytes:
    """Excel в оформлении шаблона teacher_wishes_template.xlsx."""
    if TEMPLATE_PATH.exists():
        return _export_from_template(entries, TEMPLATE_PATH)
    return _export_fallback_workbook(entries)
