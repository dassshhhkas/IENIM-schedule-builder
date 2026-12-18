"""Справочник: Фамилия И.О. ↔ полное ФИО из Excel и urfu.ru."""

from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict
from functools import lru_cache
from pathlib import Path
from typing import Any

import openpyxl

from parser.importer import Importer

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_FIO_PATH = Path(__file__).resolve().parent / "data" / "teachers_fio.json"
URFU_API = "https://urfu.ru/api/personal-pages/ru"
URFU_LETTERS = list("абвгдеёжзийклмнопрстуфхцчшщэюя")

# Фамилия/имя с дефисом: Вегнер-Козлова, Мария-Анна
_NAME_PART = r"[А-ЯЁ][а-яё]*(?:-[А-ЯЁ][а-яё]*)*"
FULL_NAME_PATTERN = re.compile(
    rf"^({_NAME_PART})\s+({_NAME_PART})(?:\s+({_NAME_PART}))?$"
)


def full_name_to_initials(full: str) -> str | None:
    text = re.sub(r"\s+", " ", (full or "").strip())
    match = FULL_NAME_PATTERN.match(text)
    if not match:
        # длинные иностранные ФИО: берём первые три слова, если похожи на ФИО
        parts = text.split()
        if len(parts) > 3:
            match = FULL_NAME_PATTERN.match(" ".join(parts[:3]))
        if not match:
            return None
        text = " ".join(parts[:3])
    surname, name, patronymic = match.group(1), match.group(2), match.group(3)
    if patronymic:
        return f"{surname} {name[0]}.{patronymic[0]}."
    return f"{surname} {name[0]}."


def _remember(bucket: dict[str, list[tuple[str, str]]], full: str, source: str) -> None:
    full = re.sub(r"\s+", " ", (full or "").strip())
    if not full or "." in full:
        return
    initials = full_name_to_initials(full)
    if not initials:
        return
    # для длинных ФИО сохраняем канон из трёх слов
    parts = full.split()
    if len(parts) > 3 and FULL_NAME_PATTERN.match(" ".join(parts[:3])):
        full = " ".join(parts[:3])
    canonical = Importer._normalize_teacher_name(initials)
    bucket[canonical].append((full, source))


def _ingest_cell(bucket: dict[str, list[tuple[str, str]]], raw: object, source: str) -> None:
    if raw is None:
        return
    text = str(raw).strip()
    if not text or text.casefold() == "nan":
        return
    if "." not in text and FULL_NAME_PATTERN.match(re.sub(r"\s+", " ", text)):
        _remember(bucket, text, source)
    specs, _ = Importer._parse_teacher_cell(raw)
    for spec in specs:
        name = spec.get("name") or ""
        if "." not in name and FULL_NAME_PATTERN.match(re.sub(r"\s+", " ", name)):
            _remember(bucket, name, source)


def format_multi_match(fulls: list[str], *, source: str | None = None) -> str:
    names = "; ".join(sorted({re.sub(r"\s+", " ", item.strip()) for item in fulls if item}))
    prefix = "несколько совпадений"
    if source:
        prefix = f"{prefix} ({source})"
    return f"{prefix}: {names}"


def format_source_conflict(variants: dict[str, str]) -> str:
    parts = [
        f"{source} — {name}"
        for source, name in sorted(variants.items())
        if name and not is_fio_note(name)
    ]
    return "спорно, разные источники: " + "; ".join(parts)


def is_fio_note(value: str) -> bool:
    text = (value or "").strip().casefold()
    return text.startswith("несколько совпадений") or text.startswith("спорно")


def is_resolved_full_name(value: str) -> bool:
    text = re.sub(r"\s+", " ", (value or "").strip())
    if not text or is_fio_note(text) or "." in text:
        return False
    if not FULL_NAME_PATTERN.match(text):
        return False
    parts = text.split()
    # отсечь «Алексеева А С» — однобуквенные «имена» без точек
    if any(len(part.replace("-", "")) <= 1 for part in parts[1:]):
        return False
    return len(parts) >= 2


def _bucket_to_map(
    bucket: dict[str, list[tuple[str, str]]],
    *,
    source_label: str,
) -> dict[str, str]:
    mapping: dict[str, str] = {}
    for initials, items in bucket.items():
        fulls = sorted({full for full, _source in items})
        if len(fulls) == 1:
            mapping[initials] = fulls[0]
        elif len(fulls) > 1:
            mapping[initials] = format_multi_match(fulls, source=source_label)
    return mapping


def collect_full_names_from_tables(
    *,
    courses_path: Path | None = None,
    rooms_path: Path | None = None,
    desires_path: Path | None = None,
) -> dict[str, str]:
    """Собрать { 'Фамилия И.О.': полное ФИО или пометку о неоднозначности } из Excel."""
    bucket: dict[str, list[tuple[str, str]]] = defaultdict(list)
    courses = courses_path or (ROOT / "parser" / "tables" / "table.xlsx")
    rooms = rooms_path or (ROOT / "parser" / "tables" / "rooms.xlsx")
    if rooms_path is None and not rooms.exists():
        rooms = ROOT / "parser" / "tables" / "table2.xlsx"
    desires = desires_path or (ROOT / "parser" / "tables" / "table3.xlsx")

    if courses.exists():
        workbook = openpyxl.load_workbook(courses, read_only=True, data_only=True)
        for sheet_name in workbook.sheetnames:
            worksheet = workbook[sheet_name]
            rows = worksheet.iter_rows(values_only=True)
            try:
                header = next(rows)
            except StopIteration:
                continue
            headers = [str(cell).strip() if cell else "" for cell in header]
            indexes = [index for index, name in enumerate(headers) if "ФИО" in name]
            if not indexes:
                continue
            for row in rows:
                for index in indexes:
                    if index < len(row):
                        _ingest_cell(bucket, row[index], f"table.xlsx:{sheet_name}")
        workbook.close()

    if rooms.exists():
        workbook = openpyxl.load_workbook(rooms, read_only=True, data_only=True)
        if "Аудитории" in workbook.sheetnames:
            worksheet = workbook["Аудитории"]
            for row in worksheet.iter_rows(values_only=True):
                for cell in row:
                    if isinstance(cell, str):
                        _ingest_cell(bucket, cell, f"{rooms.name}:Аудитории")
        workbook.close()

    if desires.exists():
        workbook = openpyxl.load_workbook(desires, read_only=True, data_only=True)
        worksheet = workbook.active
        for row in worksheet.iter_rows(values_only=True):
            if row:
                _ingest_cell(bucket, row[0], "table3.xlsx")
        workbook.close()

    return _bucket_to_map(bucket, source_label="таблицы")


def collect_full_names_from_urfu(
    *,
    letters: list[str] | None = None,
    pause_sec: float = 0.12,
    timeout_sec: float = 60.0,
) -> dict[str, str]:
    """Скачать персональные страницы УрФУ: одно ФИО или пометка «несколько совпадений»."""
    bucket: dict[str, list[tuple[str, str]]] = defaultdict(list)
    headers = {
        "Accept": "application/json",
        "User-Agent": "IENIM-schedule-builder/1.0 (+local teacher FIO sync)",
    }
    for letter in letters or URFU_LETTERS:
        query = urllib.parse.urlencode({"letter": letter})
        url = f"{URFU_API}?{query}"
        request = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=timeout_sec) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raise RuntimeError(f"UrFU API {url} → HTTP {exc.code}") from exc
        if not isinstance(payload, list):
            raise RuntimeError(f"UrFU API {url} вернул неожиданный ответ")
        for person in payload:
            full = str(person.get("fullname") or "").strip()
            if full:
                _remember(bucket, full, f"urfu.ru:{letter}")
        time.sleep(pause_sec)
    return _bucket_to_map(bucket, source_label="urfu.ru")


def _full_name_quality(full: str) -> tuple[int, int, int, int]:
    """Чем выше кортеж, тем лучше значение ячейки."""
    text = re.sub(r"\s+", " ", (full or "").strip())
    if is_fio_note(text):
        return (0, 0, 0, len(text))
    parts = text.split()
    looks_full = 1 if FULL_NAME_PATTERN.match(text) and len(parts) >= 3 else 0
    has_initials_leak = 0 if re.search(r"\b[А-ЯЁ]\b", text) or "." in text else 1
    return (1, looks_full, has_initials_leak, len(text))


def merge_fio_maps(
    tables: dict[str, str] | None = None,
    urfu: dict[str, str] | None = None,
) -> dict[str, str]:
    """Слить таблицы и urfu.ru; конфликты и множественные совпадения — текстом в ячейке."""
    tables = tables or {}
    urfu = urfu or {}
    keys = set(tables) | set(urfu)
    merged: dict[str, str] = {}
    for key in keys:
        table_value = (tables.get(key) or "").strip()
        urfu_value = (urfu.get(key) or "").strip()
        table_ok = is_resolved_full_name(table_value)
        urfu_ok = is_resolved_full_name(urfu_value)

        if table_ok and urfu_ok:
            if table_value.casefold() == urfu_value.casefold():
                merged[key] = table_value
            else:
                merged[key] = format_source_conflict(
                    {"таблицы": table_value, "urfu.ru": urfu_value}
                )
            continue

        if table_ok and is_fio_note(urfu_value):
            # однозначное из таблиц + список на сайте
            merged[key] = (
                f"{table_value} "
                f"(на urfu.ru также: {urfu_value.split(':', 1)[-1].strip()})"
            )
            continue

        if urfu_ok and is_fio_note(table_value):
            merged[key] = (
                f"{urfu_value} "
                f"(в таблицах также: {table_value.split(':', 1)[-1].strip()})"
            )
            continue

        if table_ok:
            merged[key] = table_value
            continue
        if urfu_ok:
            merged[key] = urfu_value
            continue

        # обе пометки / одна пометка
        if is_fio_note(table_value) and is_fio_note(urfu_value):
            if table_value == urfu_value:
                merged[key] = table_value
            else:
                merged[key] = f"{table_value} | {urfu_value}"
            continue
        if is_fio_note(urfu_value):
            merged[key] = urfu_value
            continue
        if is_fio_note(table_value):
            merged[key] = table_value
            continue

        # низкокачественные «хвосты» вроде «Алексеева А С»
        candidates = [value for value in (table_value, urfu_value) if value]
        if not candidates:
            continue
        best = max(candidates, key=_full_name_quality)
        if _full_name_quality(best)[0] == 1:
            merged[key] = best
        elif len(candidates) > 1 and candidates[0] != candidates[1]:
            merged[key] = format_source_conflict(
                {"таблицы": table_value, "urfu.ru": urfu_value}
            )
        else:
            merged[key] = best
    return merged


def rebuild_fio_map(
    *,
    include_urfu: bool = True,
    path: Path | None = None,
) -> dict[str, str]:
    tables = collect_full_names_from_tables()
    sources = ["parser/tables (table.xlsx, rooms.xlsx, table3.xlsx)"]
    urfu: dict[str, str] = {}
    if include_urfu:
        urfu = collect_full_names_from_urfu()
        sources.append("urfu.ru/api/personal-pages")
    mapping = merge_fio_maps(tables, urfu)
    save_fio_map(mapping, path=path, source=" + ".join(sources))
    return mapping

def save_fio_map(
    mapping: dict[str, str],
    path: Path | None = None,
    *,
    source: str | None = None,
) -> Path:
    target = path or DEFAULT_FIO_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "version": 1,
        "source": source
        or "parser/tables (table.xlsx, rooms.xlsx, table3.xlsx) + urfu.ru/api/personal-pages",
        "teachers": [
            {"initials": initials, "full_name": full}
            for initials, full in sorted(mapping.items(), key=lambda item: item[0].casefold())
        ],
    }
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return target


def load_fio_map(path: Path | None = None) -> dict[str, str]:
    target = path or DEFAULT_FIO_PATH
    if not target.exists():
        mapping = collect_full_names_from_tables()
        save_fio_map(mapping, target)
        return mapping
    data = json.loads(target.read_text(encoding="utf-8"))
    if isinstance(data, dict) and "teachers" in data:
        return {
            Importer._normalize_teacher_name(item["initials"]): str(item["full_name"]).strip()
            for item in data.get("teachers") or []
            if item.get("initials") and item.get("full_name")
        }
    if isinstance(data, dict):
        return {
            Importer._normalize_teacher_name(key): str(value).strip()
            for key, value in data.items()
            if key and value
        }
    return {}


@lru_cache(maxsize=1)
def _display_fio_map() -> dict[str, str]:
    return load_fio_map()


def display_teacher_name(value: object, fio_map: dict[str, str] | None = None) -> str:
    """Return an unambiguous full name for display, otherwise preserve the input."""
    raw = re.sub(r"\s+", " ", str(value or "").strip())
    if not raw:
        return ""
    mapping = fio_map if fio_map is not None else _display_fio_map()
    initials = Importer._normalize_teacher_name(raw)
    full = mapping.get(initials or "")
    if full and is_resolved_full_name(full):
        return full
    if is_resolved_full_name(raw):
        return raw
    return raw


def teachers_fio_rows(
    *,
    teacher_names: list[str] | None = None,
    fio_map: dict[str, str] | None = None,
    include_map_extras: bool = False,
) -> list[dict[str, Any]]:
    """Строки для листа «Преподаватели».

    Если передан teacher_names — только эти люди (карта ФИО лишь подставляет полные имена).
    include_map_extras=True добавляет остальных из справочника (весь УрФУ) — обычно не нужно.
    """
    mapping = fio_map if fio_map is not None else load_fio_map()
    names = list(teacher_names or [])
    if not names:
        names = sorted(mapping.keys(), key=str.casefold)
    elif include_map_extras:
        names = sorted(set(names) | set(mapping.keys()), key=str.casefold)
    else:
        names = sorted(set(names), key=str.casefold)

    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for raw_name in names:
        initials = Importer._normalize_teacher_name(raw_name)
        if not initials or initials in seen:
            continue
        seen.add(initials)
        full = mapping.get(initials)
        if not full and "." not in initials:
            maybe = full_name_to_initials(initials)
            if maybe and maybe in mapping:
                initials = maybe
                full = mapping[maybe]
            elif FULL_NAME_PATTERN.match(re.sub(r"\s+", " ", initials)):
                full = initials
                initials = full_name_to_initials(initials) or initials
        rows.append(
            {
                "initials": initials,
                "full_name": full or "",
            }
        )
    rows.sort(key=lambda item: item["initials"].casefold())
    return rows
