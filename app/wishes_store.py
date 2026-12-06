"""Постоянное хранилище заполненных анкет преподавателей."""

from __future__ import annotations

import json
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from app.wishes_catalog import (
    DAYS,
    DEFAULT_CAMPUS,
    ROOT,
    SLOT_BLOCKED,
    SLOT_EMPTY,
    SLOT_WANTED,
    normalize_campus,
    pairs_for_campus,
)
from app.wishes_export import empty_grid, export_wishes_xlsx

STORE_PATH = ROOT / "runs" / "teacher_wishes_store.json"
CURRENT_XLSX_PATH = ROOT / "runs" / "teacher_wishes_current.xlsx"


def entry_key(teacher: str, discipline: str, lesson_type: str) -> str:
    return "|".join(
        [
            (teacher or "").strip().casefold(),
            (discipline or "").strip().casefold(),
            (lesson_type or "").strip().casefold(),
        ]
    )


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _normalize_grid(
    raw: dict[str, Any] | None,
    *,
    pairs: list[int] | None = None,
) -> dict[str, dict[int, str]]:
    grid = empty_grid(pairs=pairs)
    if not raw:
        return grid
    for day in DAYS:
        source = raw.get(day) or {}
        for pair in grid[day]:
            value = source.get(str(pair), source.get(pair, SLOT_EMPTY))
            text = str(value or SLOT_EMPTY).strip().casefold()
            if text in {SLOT_BLOCKED, "нельзя", "✕", "x", "х"}:
                grid[day][pair] = SLOT_BLOCKED
            elif text in {SLOT_WANTED, "желательно", "хочу", "✓"}:
                grid[day][pair] = SLOT_WANTED
            else:
                grid[day][pair] = SLOT_EMPTY
    return grid


def normalize_entry(raw: dict[str, Any]) -> dict[str, Any]:
    teacher = str(raw.get("teacher") or "").strip()
    discipline = str(raw.get("discipline") or "").strip()
    lesson_type = str(raw.get("lesson_type") or "").strip()
    groups = raw.get("groups") or []
    if isinstance(groups, str):
        groups = [part.strip() for part in groups.split(",") if part.strip()]
    equipment = list(raw.get("equipment") or [])
    campus = normalize_campus(raw.get("campus"))
    return {
        "id": str(raw.get("id") or uuid4()),
        "teacher": teacher,
        "discipline": discipline,
        "lesson_type": lesson_type,
        "groups": list(groups),
        "fixed_room": raw.get("fixed_room") or None,
        "room_type": raw.get("room_type") or "без разницы",
        "capacity": raw.get("capacity"),
        "equipment": equipment,
        "campus": campus,
        "grid": _normalize_grid(raw.get("grid"), pairs=pairs_for_campus(campus)),
        "blocked_reason": str(raw.get("blocked_reason") or "").strip(),
        "notes": str(raw.get("notes") or "").strip(),
        "updated_at": str(raw.get("updated_at") or _now()),
    }


def load_entries(path: Path | None = None) -> list[dict[str, Any]]:
    target = path or STORE_PATH
    if not target.exists():
        return []
    data = json.loads(target.read_text(encoding="utf-8"))
    raw_entries = data.get("entries") if isinstance(data, dict) else data
    entries = [normalize_entry(item) for item in (raw_entries or [])]
    entries.sort(
        key=lambda item: (
            item["teacher"].casefold(),
            item["discipline"].casefold(),
            item["lesson_type"],
        )
    )
    return entries


def save_entries(entries: list[dict[str, Any]], path: Path | None = None) -> Path:
    target = path or STORE_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    clean = [normalize_entry(item) for item in entries]
    clean.sort(
        key=lambda item: (
            item["teacher"].casefold(),
            item["discipline"].casefold(),
            item["lesson_type"],
        )
    )
    payload = {"version": 1, "updated_at": _now(), "entries": clean}
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    refresh_current_xlsx(clean)
    return target


def find_entry(
    entries: list[dict[str, Any]],
    *,
    teacher: str,
    discipline: str,
    lesson_type: str,
) -> dict[str, Any] | None:
    key = entry_key(teacher, discipline, lesson_type)
    for item in entries:
        if entry_key(item["teacher"], item["discipline"], item["lesson_type"]) == key:
            return item
    return None


def upsert_entry(
    entries: list[dict[str, Any]],
    entry: dict[str, Any],
) -> list[dict[str, Any]]:
    clean = normalize_entry(entry)
    clean["updated_at"] = _now()
    key = entry_key(clean["teacher"], clean["discipline"], clean["lesson_type"])
    result: list[dict[str, Any]] = []
    replaced = False
    for item in entries:
        item_key = entry_key(item["teacher"], item["discipline"], item["lesson_type"])
        if item_key == key:
            clean["id"] = item.get("id") or clean["id"]
            result.append(clean)
            replaced = True
        else:
            result.append(normalize_entry(item))
    if not replaced:
        result.append(clean)
    return result


def delete_entry(
    entries: list[dict[str, Any]],
    *,
    teacher: str,
    discipline: str,
    lesson_type: str,
) -> list[dict[str, Any]]:
    key = entry_key(teacher, discipline, lesson_type)
    return [
        item
        for item in entries
        if entry_key(item["teacher"], item["discipline"], item["lesson_type"]) != key
    ]


def refresh_current_xlsx(
    entries: list[dict[str, Any]] | None = None,
    path: Path | None = None,
) -> Path:
    target = path or CURRENT_XLSX_PATH
    items = entries if entries is not None else load_entries()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(export_wishes_xlsx(items))
    return target


def get_current_xlsx_bytes() -> bytes | None:
    entries = load_entries()
    if not entries:
        if CURRENT_XLSX_PATH.exists():
            return CURRENT_XLSX_PATH.read_bytes()
        return None
    path = refresh_current_xlsx(entries)
    return path.read_bytes()


def entries_summary(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows = []
    for item in entries:
        rows.append(
            {
                "ФИО": item["teacher"],
                "Дисциплина": item["discipline"],
                "Тип": item["lesson_type"],
                "Группы": ", ".join(item.get("groups") or []),
                "Корпус": item.get("campus") or DEFAULT_CAMPUS,
                "Аудитория": item.get("fixed_room") or "",
                "Нельзя": sum(
                    1
                    for day in (item.get("grid") or {}).values()
                    for value in day.values()
                    if value == SLOT_BLOCKED
                ),
                "Желательно": sum(
                    1
                    for day in (item.get("grid") or {}).values()
                    for value in day.values()
                    if value == SLOT_WANTED
                ),
                "Обновлено": item.get("updated_at") or "",
                "Заметка": item.get("notes") or "",
                "Причина запретов": item.get("blocked_reason") or "",
            }
        )
    return rows


def clone_entry(entry: dict[str, Any]) -> dict[str, Any]:
    return deepcopy(normalize_entry(entry))
