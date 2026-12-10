"""Каталог преподавателей / дисциплин / групп для заполнения анкеты."""

from __future__ import annotations

import json
import re
from collections import defaultdict
from pathlib import Path
from typing import Any

import openpyxl

from parser.importer import Importer

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CATALOG_PATH = Path(__file__).resolve().parent / "data" / "teachers_catalog.json"
USER_CATALOG_PATH = ROOT / "runs" / "teachers_catalog.json"

DAYS = ["понедельник", "вторник", "среда", "четверг", "пятница", "суббота"]
LESSON_TYPES = ["лекция", "практика", "лабораторная"]
ROOM_TYPES = ["м", "к", "лаб", "без разницы"]
ROOM_TYPE_LABELS = {
    "м": "Мультимедийная аудитория",
    "к": "Компьютерная аудитория",
    "лаб": "Лабораторная аудитория",
    "без разницы": "Без разницы",
}
PAIRS = [1, 2, 3, 4, 5, 6]
PAIRS_WITH_SEVEN = [*PAIRS, 7]
PAIRS_KUYBYSHEVA = list(PAIRS)
PAIRS_TURGENEVA = list(PAIRS_WITH_SEVEN)
EQUIPMENT = [
    {"code": "board", "label": "Любая доска"},
    {"code": "whiteboard", "label": "Маркерная доска"},
    {"code": "chalkboard", "label": "Меловая доска"},
    {"code": "multimedia_board", "label": "Мультимедиа доска"},
    {"code": "blinds", "label": "Жалюзи"},
    {"code": "screen", "label": "Экран"},
    {"code": "acoustic_system", "label": "Акустическая система"},
]

SLOT_EMPTY = "можно"
SLOT_BLOCKED = "нельзя"
SLOT_DISCOURAGED = "нежелательно"
SLOT_WANTED = SLOT_DISCOURAGED  # backwards-compatible name for the soft preference
SLOT_ALLOWED = "можно"
SLOT_OPTIONS = [SLOT_BLOCKED, SLOT_DISCOURAGED, SLOT_ALLOWED]
CAMPUSES = {"Тургенева": 7, "Куйбышева": 6}
DEFAULT_CAMPUS = "Тургенева"
CAMPUS_PAIRS = {
    "Куйбышева": PAIRS_KUYBYSHEVA,
    "Тургенева": PAIRS_TURGENEVA,
}

# Отображение в интерфейсе: внутренние значения остаются прежними,
# чтобы не ломать парсер и выгрузку Excel.
SLOT_DISPLAY_BLOCKED = "🔴"
SLOT_DISPLAY_WANTED = "🟡"
SLOT_DISPLAY_EMPTY = "🟢"
SLOT_DISPLAY = {
    SLOT_ALLOWED: SLOT_DISPLAY_EMPTY,
    SLOT_BLOCKED: SLOT_DISPLAY_BLOCKED,
    SLOT_DISCOURAGED: SLOT_DISPLAY_WANTED,
}
SLOT_DISPLAY_OPTIONS = [SLOT_DISPLAY_EMPTY, SLOT_DISPLAY_WANTED, SLOT_DISPLAY_BLOCKED]


def normalize_room_type(value: object) -> str:
    text = str(value or "без разницы").strip().casefold()
    aliases = {
        "м": "м",
        "мультимедийная аудитория": "м",
        "мультимедийная": "м",
        "к": "к",
        "компьютерная аудитория": "к",
        "компьютерная": "к",
        "лаб": "лаб",
        "л": "лаб",
        "лабораторная аудитория": "лаб",
        "лабораторная": "лаб",
        "без разницы": "без разницы",
    }
    return aliases.get(text, str(value or "без разницы").strip())


def room_type_label(value: object) -> str:
    normalized = normalize_room_type(value)
    return ROOM_TYPE_LABELS.get(normalized, normalized)


def soften_unjustified_blocks(
    grid: dict[str, dict[int, str]], reason: object
) -> dict[str, dict[int, str]]:
    """Treat red time blocks without a written reason as soft yellow wishes."""
    copied = {day: dict(pairs) for day, pairs in (grid or {}).items()}
    if str(reason or "").strip():
        return copied
    for day_slots in copied.values():
        for pair, status in day_slots.items():
            if status == SLOT_BLOCKED:
                day_slots[pair] = SLOT_DISCOURAGED
    return copied


def normalize_campus(value: object) -> str:
    text = str(value or "").strip().casefold()
    for campus in CAMPUSES:
        if campus.casefold() == text:
            return campus
    return DEFAULT_CAMPUS


def pairs_for_campus(campus: object) -> list[int]:
    return list(CAMPUS_PAIRS[normalize_campus(campus)])


def empty_catalog() -> dict[str, Any]:
    return {
        "version": 1,
        "teachers": [],
        "disciplines": [],
        "groups": [],
        "rooms": [],
        "lesson_types": list(LESSON_TYPES),
        "room_types": list(ROOM_TYPES),
        "days": list(DAYS),
        "pairs": list(PAIRS),
        "campuses": list(CAMPUSES),
        "equipment": list(EQUIPMENT),
    }


def split_groups(raw: object) -> list[str]:
    if raw is None:
        return []
    text = str(raw).replace("\xa0", " ").replace(";", ",")
    parts = re.split(r"[\n,]+", text)
    out: list[str] = []
    for part in parts:
        group = part.strip()
        if group and group.casefold() != "nan":
            out.append(group)
    return out


def normalize_lesson_type(raw: object) -> str | None:
    if raw is None:
        return None
    text = str(raw).strip().casefold()
    if not text or text == "nan":
        return None
    if "лаб" in text:
        return "лабораторная"
    if "практ" in text:
        return "практика"
    if "лек" in text:
        return "лекция"
    return str(raw).strip().lower()


def _unique_sorted(values: set[str] | list[str]) -> list[str]:
    return sorted({v for v in values if v}, key=str.casefold)


def _merge_assignment(
    store: dict[str, dict[tuple[str, str], set[str]]],
    teacher: str,
    discipline: str,
    lesson_type: str,
    groups: list[str],
) -> None:
    key = (discipline, lesson_type)
    bucket = store[teacher][key]
    for group in groups:
        bucket.add(group)


def build_catalog_from_excels(
    *,
    courses_path: Path | None = None,
    desires_path: Path | None = None,
    rooms_path: Path | None = None,
) -> dict[str, Any]:
    """Собрать каталог из нагрузки / анкеты / справочника аудиторий."""
    assign: dict[str, dict[tuple[str, str], set[str]]] = defaultdict(lambda: defaultdict(set))
    all_disc: set[str] = set()
    all_groups: set[str] = set()
    all_rooms: set[str] = set()

    if courses_path and courses_path.exists():
        wb = openpyxl.load_workbook(courses_path, data_only=True, read_only=True)
        for sheet_name in wb.sheetnames:
            ws = wb[sheet_name]
            rows = ws.iter_rows(values_only=True)
            try:
                header = next(rows)
            except StopIteration:
                continue
            headers = [str(h).strip() if h is not None else "" for h in header]

            def find(*names: str) -> int | None:
                for name in names:
                    for index, header_name in enumerate(headers):
                        if header_name == name or (name and name in header_name):
                            return index
                return None

            di = find("Дисциплины")
            gi = find("Номер группы")
            lec = find("ФИО лектора")
            prac = find("ФИО преподавателя на практики")
            if di is None:
                continue
            for row in rows:
                disc_raw = row[di] if di is not None else None
                if not disc_raw:
                    continue
                disc = str(disc_raw).strip()
                if not disc:
                    continue
                all_disc.add(disc)
                groups = split_groups(row[gi] if gi is not None else None)
                all_groups.update(groups)
                for idx, lesson_type in ((lec, "лекция"), (prac, "практика")):
                    if idx is None:
                        continue
                    raw = row[idx]
                    if not raw:
                        continue
                    specs, _ = Importer._parse_teacher_cell(raw)
                    for spec in specs:
                        _merge_assignment(assign, spec["name"], disc, lesson_type, groups)
        wb.close()

    if desires_path and desires_path.exists():
        wb = openpyxl.load_workbook(desires_path, data_only=True, read_only=True)
        ws = wb.active
        rows = ws.iter_rows(values_only=True)
        try:
            header = next(rows)
        except StopIteration:
            header = ()
        headers = [str(cell).strip() if cell else "" for cell in header]

        def col(*names: str) -> int | None:
            for name in names:
                if name in headers:
                    return headers.index(name)
            for name in names:
                for index, header_name in enumerate(headers):
                    if name.casefold() in header_name.casefold():
                        return index
            return None

        fio_i = col("ФИО")
        disc_i = col("Какую дисциплину вы ведете?", "Дисциплина")
        type_i = col("Тип дисциплины", "Тип занятия")
        grp_i = col(
            "Укажите группы, у которых вы ведете эту дисциплину",
            "Группы",
        )
        if fio_i is not None:
            for row in rows:
                if not row or not row[fio_i]:
                    continue
                specs, _ = Importer._parse_teacher_cell(row[fio_i])
                disc = str(row[disc_i] or "").strip() if disc_i is not None else ""
                lesson_type = (
                    normalize_lesson_type(row[type_i]) if type_i is not None else None
                )
                groups = split_groups(row[grp_i] if grp_i is not None else None)
                if disc:
                    all_disc.add(disc)
                all_groups.update(groups)
                if not disc or not lesson_type:
                    continue
                for spec in specs:
                    _merge_assignment(assign, spec["name"], disc, lesson_type, groups)
        wb.close()

    if rooms_path and rooms_path.exists():
        wb = openpyxl.load_workbook(rooms_path, data_only=True, read_only=True)
        if "Аудитории" in wb.sheetnames:
            ws = wb["Аудитории"]
            rows = ws.iter_rows(values_only=True)
            try:
                header = next(rows)
            except StopIteration:
                header = ()
            for row in rows:
                if not row or row[0] is None:
                    continue
                value = str(row[0]).strip()
                if value and value.casefold() != "nan":
                    all_rooms.add(value)
        wb.close()

    teachers: list[dict[str, Any]] = []
    for name in sorted(assign, key=str.casefold):
        items = []
        for (disc, lesson_type), groups in sorted(
            assign[name].items(),
            key=lambda item: (item[0][0].casefold(), item[0][1]),
        ):
            items.append(
                {
                    "discipline": disc,
                    "lesson_type": lesson_type,
                    "groups": sorted(groups, key=str.casefold),
                }
            )
        teachers.append({"name": name, "assignments": items})

    catalog = empty_catalog()
    catalog["teachers"] = teachers
    catalog["disciplines"] = _unique_sorted(all_disc)
    catalog["groups"] = _unique_sorted(all_groups)
    catalog["rooms"] = sorted(all_rooms, key=lambda value: (len(value), value))
    return catalog


def load_catalog(path: Path | None = None) -> dict[str, Any]:
    candidates = []
    if path is not None:
        candidates.append(path)
    candidates.extend([USER_CATALOG_PATH, DEFAULT_CATALOG_PATH])
    for candidate in candidates:
        if candidate.exists():
            data = json.loads(candidate.read_text(encoding="utf-8"))
            return normalize_catalog(data)
    return empty_catalog()


def normalize_catalog(data: dict[str, Any] | None) -> dict[str, Any]:
    base = empty_catalog()
    if not data:
        return base
    teachers_in = data.get("teachers") or []
    teachers: list[dict[str, Any]] = []
    disciplines: set[str] = set(data.get("disciplines") or [])
    groups: set[str] = set(data.get("groups") or [])
    for entry in teachers_in:
        if isinstance(entry, str):
            teachers.append({"name": entry, "assignments": []})
            continue
        name = str(entry.get("name") or "").strip()
        if not name:
            continue
        assignments = []
        raw_assignments = entry.get("assignments")
        if raw_assignments is None and entry.get("disciplines"):
            # старый плоский формат
            for disc in entry.get("disciplines") or []:
                assignments.append(
                    {
                        "discipline": str(disc),
                        "lesson_type": "лекция",
                        "groups": list(entry.get("groups") or []),
                    }
                )
        for item in raw_assignments or []:
            disc = str(item.get("discipline") or "").strip()
            lesson_type = normalize_lesson_type(item.get("lesson_type")) or "лекция"
            item_groups = split_groups(",".join(item.get("groups") or []))
            if not disc:
                continue
            disciplines.add(disc)
            groups.update(item_groups)
            assignments.append(
                {
                    "discipline": disc,
                    "lesson_type": lesson_type,
                    "groups": item_groups,
                }
            )
        teachers.append({"name": name, "assignments": assignments})
    teachers.sort(key=lambda item: item["name"].casefold())
    base["teachers"] = teachers
    base["disciplines"] = _unique_sorted(disciplines)
    base["groups"] = _unique_sorted(groups)
    base["rooms"] = list(data.get("rooms") or [])
    if data.get("equipment"):
        base["equipment"] = data["equipment"]
    return base


def save_catalog(catalog: dict[str, Any], path: Path | None = None) -> Path:
    target = path or USER_CATALOG_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    clean = normalize_catalog(catalog)
    target.write_text(json.dumps(clean, ensure_ascii=False, indent=2), encoding="utf-8")
    return target


def teacher_names(catalog: dict[str, Any]) -> list[str]:
    return [item["name"] for item in catalog.get("teachers") or []]


def teacher_entry(catalog: dict[str, Any], name: str) -> dict[str, Any] | None:
    for item in catalog.get("teachers") or []:
        if item["name"] == name:
            return item
    return None


def assignment_label(item: dict[str, Any]) -> str:
    groups = ", ".join(item.get("groups") or [])
    base = f"{item.get('discipline')} · {item.get('lesson_type')}"
    return f"{base} ({groups})" if groups else base


def upsert_teacher(
    catalog: dict[str, Any],
    *,
    name: str,
    assignments: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    name = Importer._normalize_teacher_name(name)
    catalog = normalize_catalog(catalog)
    existing = teacher_entry(catalog, name)
    if existing is None:
        catalog["teachers"].append({"name": name, "assignments": assignments or []})
    else:
        if assignments is not None:
            existing["assignments"] = assignments
    return normalize_catalog(catalog)


def delete_teacher(catalog: dict[str, Any], name: str) -> dict[str, Any]:
    catalog = normalize_catalog(catalog)
    catalog["teachers"] = [
        item for item in catalog["teachers"] if item["name"] != name
    ]
    return normalize_catalog(catalog)


def ensure_discipline(catalog: dict[str, Any], discipline: str) -> dict[str, Any]:
    catalog = normalize_catalog(catalog)
    discipline = discipline.strip()
    if discipline and discipline not in catalog["disciplines"]:
        catalog["disciplines"] = _unique_sorted([*catalog["disciplines"], discipline])
    return catalog


def ensure_groups(catalog: dict[str, Any], groups: list[str]) -> dict[str, Any]:
    catalog = normalize_catalog(catalog)
    catalog["groups"] = _unique_sorted([*catalog["groups"], *groups])
    return catalog
