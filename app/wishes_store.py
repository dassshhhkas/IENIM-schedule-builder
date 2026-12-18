"""Постоянное хранилище заполненных анкет преподавателей."""

from __future__ import annotations

import json
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from app.wishes_catalog import (
    DEFAULT_CAMPUS,
    DAYS,
    ROOT,
    SLOT_ALLOWED,
    SLOT_BLOCKED,
    SLOT_DISCOURAGED,
    normalize_campus,
    normalize_room_type,
    normalize_room_campus,
    pairs_for_campus,
    soften_unjustified_blocks,
)
from app.wishes_export import empty_grid, export_wishes_xlsx

STORE_PATH = ROOT / "runs" / "teacher_wishes_store.json"
CURRENT_XLSX_PATH = ROOT / "runs" / "teacher_wishes_current.xlsx"
DRAFT_STORE_PATH = ROOT / "runs" / "teacher_wishes_drafts.json"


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
    branch: str = DEFAULT_CAMPUS,
    *,
    pairs: list[int] | None = None,
) -> dict[str, dict[int, str]]:
    pair_numbers = list(pairs) if pairs is not None else pairs_for_campus(branch)
    grid = empty_grid(pairs=pair_numbers)
    if not raw:
        return grid
    for day in DAYS:
        source = raw.get(day) or {}
        for pair in grid[day]:
            value = source.get(str(pair), source.get(pair, SLOT_ALLOWED))
            text = str(value or "—").strip().casefold()
            if text in {SLOT_BLOCKED, "нельзя", "✕", "x", "х", "🔴"}:
                grid[day][pair] = SLOT_BLOCKED
            elif text in {SLOT_DISCOURAGED, "желательно", "хочу", "✓", "🟡"}:
                grid[day][pair] = SLOT_DISCOURAGED
            else:
                grid[day][pair] = SLOT_ALLOWED
    return grid


def normalize_entry(raw: dict[str, Any]) -> dict[str, Any]:
    teacher = str(raw.get("teacher") or "").strip()
    discipline = str(raw.get("discipline") or "").strip()
    lesson_type = str(raw.get("lesson_type") or "").strip()
    groups = raw.get("groups") or []
    if isinstance(groups, str):
        groups = [part.strip() for part in groups.split(",") if part.strip()]
    equipment = list(raw.get("equipment") or [])
    branch = normalize_campus(raw.get("branch") or raw.get("campus") or DEFAULT_CAMPUS)
    cannot_reason = str(
        raw.get("cannot_reason") or raw.get("blocked_reason") or ""
    ).strip()
    grid = _normalize_grid(raw.get("grid"), branch)
    grid = soften_unjustified_blocks(grid, cannot_reason)
    return {
        "id": str(raw.get("id") or uuid4()),
        "teacher": teacher,
        "discipline": discipline,
        "lesson_type": lesson_type,
        "groups": list(groups),
        "fixed_room": raw.get("fixed_room") or None,
        "room_campus": normalize_room_campus(
            raw.get("room_campus") or raw.get("campus_room")
        ),
        "room_type": normalize_room_type(raw.get("room_type")),
        "capacity": raw.get("capacity"),
        "equipment": equipment,
        "grid": grid,
        "branch": branch,
        "campus": branch,
        "cannot_reason": cannot_reason,
        "blocked_reason": cannot_reason,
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


def load_drafts(path: Path | None = None) -> list[dict[str, Any]]:
    target = path or DRAFT_STORE_PATH
    if not target.exists():
        return []
    data = json.loads(target.read_text(encoding="utf-8"))
    entries = data.get("entries") if isinstance(data, dict) else data
    normalized = []
    for raw in entries or []:
        item = dict(raw)
        if item.get("time_saved"):
            branch = normalize_campus(item.get("branch") or item.get("campus") or DEFAULT_CAMPUS)
            reason = str(item.get("cannot_reason") or item.get("blocked_reason") or "").strip()
            item["grid"] = soften_unjustified_blocks(
                _normalize_grid(item.get("grid"), branch), reason
            )
            item["cannot_reason"] = reason
            item["blocked_reason"] = reason
        normalized.append(item)
    return normalized


def save_drafts(entries: list[dict[str, Any]], path: Path | None = None) -> Path:
    target = path or DRAFT_STORE_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps({"version": 1, "entries": entries}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return target


def find_draft(
    drafts: list[dict[str, Any]], *, teacher: str, discipline: str, lesson_type: str
) -> dict[str, Any] | None:
    key = entry_key(teacher, discipline, lesson_type)
    for item in drafts:
        if entry_key(item["teacher"], item["discipline"], item["lesson_type"]) == key:
            return item
    return None


def upsert_draft_section(
    drafts: list[dict[str, Any]],
    *,
    teacher: str,
    discipline: str,
    lesson_type: str,
    groups: list[str],
    section: str,
    values: dict[str, Any],
) -> list[dict[str, Any]]:
    key = entry_key(teacher, discipline, lesson_type)
    result = [dict(item) for item in drafts]
    current = next(
        (
            item for item in result
            if entry_key(item["teacher"], item["discipline"], item["lesson_type"]) == key
        ),
        None,
    )
    if current is None:
        current = {
            "teacher": teacher,
            "discipline": discipline,
            "lesson_type": lesson_type,
            "groups": list(groups),
        }
        result.append(current)
    elif groups:
        current["groups"] = list(dict.fromkeys([*(current.get("groups") or []), *groups]))
    if section == "room":
        current["room"] = dict(values)
        current["room_saved"] = True
    elif section == "time":
        branch = normalize_campus(
            values.get("branch") or values.get("campus") or current.get("branch") or current.get("campus")
        )
        reason = str(
            values.get("cannot_reason") or values.get("blocked_reason") or ""
        ).strip()
        current["grid"] = soften_unjustified_blocks(
            values.get("grid") or empty_grid(), reason
        )
        current["branch"] = branch
        current["campus"] = branch
        current["cannot_reason"] = reason
        current["blocked_reason"] = reason
        current["notes"] = values.get("notes") or current.get("notes") or ""
        current["time_saved"] = True
    else:
        raise ValueError(f"Unknown draft section: {section}")
    return result


def delete_drafts_for_teacher(drafts: list[dict[str, Any]], teacher: str) -> list[dict[str, Any]]:
    folded = (teacher or "").strip().casefold()
    return [item for item in drafts if item.get("teacher", "").strip().casefold() != folded]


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
                "Аудитория": item.get("fixed_room") or "",
                "Филиал": item.get("branch") or item.get("campus") or DEFAULT_CAMPUS,
                "Нельзя": sum(
                    1
                    for day in (item.get("grid") or {}).values()
                    for value in day.values()
                    if value == SLOT_BLOCKED
                ),
                "Нежелательно": sum(
                    1
                    for day in (item.get("grid") or {}).values()
                    for value in day.values()
                    if value == SLOT_DISCOURAGED
                ),
                "Причина запрета": item.get("cannot_reason") or item.get("blocked_reason") or "",
                "Обновлено": item.get("updated_at") or "",
                "Заметка": item.get("notes") or "",
            }
        )
    return rows


def clone_entry(entry: dict[str, Any]) -> dict[str, Any]:
    return deepcopy(normalize_entry(entry))
