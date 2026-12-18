"""Модель сетки расписания: фильтры, конфликты, перенос, сохранение правок."""

from __future__ import annotations

import copy
import json
from collections import defaultdict
from pathlib import Path
from typing import Any

from exporter import export_result

DAYS = ["Понедельник", "Вторник", "Среда", "Четверг", "Пятница", "Суббота"]
DEFAULT_SLOT_INDEXES = list(range(1, 8))

FALLBACK_SLOT_TIMES = {
    1: "09:00-10:35",
    2: "10:50-12:25",
    3: "13:10-14:45",
    4: "15:00-16:35",
    5: "16:50-18:25",
    6: "18:40-20:15",
    7: "20:20-21:55",
}


def clone_result(result: dict[str, Any]) -> dict[str, Any]:
    return copy.deepcopy(result)


def schedule_of(result: dict[str, Any]) -> list[dict[str, Any]]:
    return list(result.get("schedule") or [])


def teacher_ids_of(lesson: dict[str, Any]) -> list[str]:
    teachers = lesson.get("teacher_ids")
    if teachers:
        return [str(item) for item in teachers if item]
    teacher = lesson.get("teacher_id")
    return [str(teacher)] if teacher else []


def slot_range(lesson: dict[str, Any]) -> tuple[int, int]:
    start = int(lesson.get("slot_index_start") or lesson.get("slot_index") or 0)
    end = int(lesson.get("slot_index_end") or 0)
    duration = max(1, int(lesson.get("duration_slots") or 1))
    if end < start:
        end = start + duration - 1
    return start, end


def slots_overlap(a: dict[str, Any], b: dict[str, Any]) -> bool:
    if str(a.get("day") or "") != str(b.get("day") or ""):
        return False
    a_start, a_end = slot_range(a)
    b_start, b_end = slot_range(b)
    if a_start <= 0 or b_start <= 0:
        return False
    return a_start <= b_end and b_start <= a_end


def week_sets_overlap(a: dict[str, Any], b: dict[str, Any]) -> bool:
    weeks_a = {int(week) for week in (a.get("weeks") or [])}
    weeks_b = {int(week) for week in (b.get("weeks") or [])}
    if not weeks_a or not weeks_b:
        return True
    return bool(weeks_a & weeks_b)


def _is_physical_room(room_id: Any) -> bool:
    text = str(room_id or "").strip()
    if not text:
        return False
    upper = text.upper()
    return not (upper.startswith("__ONLINE") or upper.startswith("__SPORT") or upper.startswith("__SLOT"))


def build_time_slot_index(time_slots: list[dict[str, Any]] | None) -> dict[tuple[str, int], dict[str, Any]]:
    index: dict[tuple[str, int], dict[str, Any]] = {}
    for slot in time_slots or []:
        day = str(slot.get("day") or "")
        try:
            slot_index = int(slot.get("slot_index") or 0)
        except (TypeError, ValueError):
            continue
        if day and slot_index > 0:
            index[(day, slot_index)] = slot
    return index


def infer_time_slots_from_schedule(schedule: list[dict[str, Any]]) -> list[dict[str, Any]]:
    unique: dict[tuple[str, int], dict[str, Any]] = {}
    for row in schedule:
        day = str(row.get("day") or "")
        start, end = slot_range(row)
        ids = list(row.get("timeslots_ids") or [])
        time_text = str(row.get("time") or "")
        for offset, slot_index in enumerate(range(start, end + 1)):
            if not day or slot_index <= 0:
                continue
            key = (day, slot_index)
            if key in unique:
                continue
            slot_id = ids[offset] if offset < len(ids) else None
            unique[key] = {
                "id": int(slot_id) if slot_id is not None else (DAYS.index(day) * 10 + slot_index if day in DAYS else slot_index),
                "day": day,
                "slot_index": slot_index,
                "time": FALLBACK_SLOT_TIMES.get(slot_index, time_text),
            }
    if not unique:
        for day_i, day in enumerate(DAYS):
            for slot_index, time_text in FALLBACK_SLOT_TIMES.items():
                unique[(day, slot_index)] = {
                    "id": day_i * 10 + slot_index,
                    "day": day,
                    "slot_index": slot_index,
                    "time": time_text,
                }
    return list(unique.values())


def resolve_time_slots(
    source_data: dict[str, Any] | None,
    schedule: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    slots = list((source_data or {}).get("time_slots") or [])
    if slots:
        return slots
    return infer_time_slots_from_schedule(schedule or [])


def apply_slot_fields(
    lesson: dict[str, Any],
    *,
    day: str,
    slot_index: int,
    time_slots: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    updated = dict(lesson)
    duration = max(1, int(updated.get("duration_slots") or 1))
    index = build_time_slot_index(time_slots)
    ids: list[int] = []
    times: list[str] = []
    for offset in range(duration):
        key = (day, int(slot_index) + offset)
        slot = index.get(key)
        if slot:
            ids.append(int(slot["id"]))
            times.append(str(slot.get("time") or FALLBACK_SLOT_TIMES.get(key[1], "")))
        else:
            day_i = DAYS.index(day) if day in DAYS else 0
            ids.append(day_i * 10 + int(slot_index) + offset)
            times.append(FALLBACK_SLOT_TIMES.get(int(slot_index) + offset, ""))
    updated["day"] = day
    updated["slot_index"] = int(slot_index)
    updated["slot_index_start"] = int(slot_index)
    updated["slot_index_end"] = int(slot_index) + duration - 1
    updated["timeslots_ids"] = ids
    if len(times) == 1:
        updated["time"] = times[0]
    elif times:
        start_time = times[0].split("-")[0] if "-" in times[0] else times[0]
        end_time = times[-1].split("-")[-1] if "-" in times[-1] else times[-1]
        updated["time"] = f"{start_time}-{end_time}"
    else:
        updated["time"] = FALLBACK_SLOT_TIMES.get(int(slot_index), "")
    return updated


def filter_options(schedule: list[dict[str, Any]]) -> dict[str, list[str]]:
    groups: set[str] = set()
    teachers: set[str] = set()
    rooms: set[str] = set()
    days: set[str] = set()
    for lesson in schedule:
        for group_id in lesson.get("group_ids") or []:
            if group_id:
                groups.add(str(group_id))
        for teacher_id in teacher_ids_of(lesson):
            if not teacher_id.startswith("UNKNOWN:"):
                teachers.add(teacher_id)
            else:
                teachers.add(teacher_id)
        room = lesson.get("room_id")
        if room:
            rooms.add(str(room))
        day = lesson.get("day")
        if day:
            days.add(str(day))
    return {
        "groups": sorted(groups),
        "teachers": sorted(teachers),
        "rooms": sorted(rooms),
        "days": [day for day in DAYS if day in days] + sorted(days - set(DAYS)),
    }


def lesson_matches_filters(
    lesson: dict[str, Any],
    *,
    group_id: str | None = None,
    teacher_id: str | None = None,
    room_id: str | None = None,
    day: str | None = None,
) -> bool:
    if group_id and group_id not in {str(item) for item in (lesson.get("group_ids") or [])}:
        return False
    if teacher_id and teacher_id not in teacher_ids_of(lesson):
        return False
    if room_id and str(lesson.get("room_id") or "") != room_id:
        return False
    if day and str(lesson.get("day") or "") != day:
        return False
    return True


def filter_schedule(
    schedule: list[dict[str, Any]],
    *,
    group_id: str | None = None,
    teacher_id: str | None = None,
    room_id: str | None = None,
    day: str | None = None,
) -> list[dict[str, Any]]:
    return [
        lesson
        for lesson in schedule
        if lesson_matches_filters(
            lesson,
            group_id=group_id or None,
            teacher_id=teacher_id or None,
            room_id=room_id or None,
            day=day or None,
        )
    ]


def filters_active(
    *,
    group_id: str | None = None,
    teacher_id: str | None = None,
    room_id: str | None = None,
    day: str | None = None,
) -> bool:
    return bool(group_id or teacher_id or room_id or day)


def find_lesson(schedule: list[dict[str, Any]], instance_id: str) -> dict[str, Any] | None:
    for lesson in schedule:
        if str(lesson.get("instance_id") or "") == instance_id:
            return lesson
    return None


def _slot_index_map(
    schedule: list[dict[str, Any]],
) -> dict[tuple[str, int], list[dict[str, Any]]]:
    index: dict[tuple[str, int], list[dict[str, Any]]] = defaultdict(list)
    for lesson in schedule:
        day = str(lesson.get("day") or "")
        start, end = slot_range(lesson)
        if not day or start <= 0:
            continue
        for slot_index in range(start, end + 1):
            index[(day, slot_index)].append(lesson)
    return index


def conflict_reasons(
    schedule: list[dict[str, Any]],
    lesson: dict[str, Any],
    *,
    slot_index: dict[tuple[str, int], list[dict[str, Any]]] | None = None,
) -> list[str]:
    instance_id = str(lesson.get("instance_id") or "")
    reasons: list[str] = []
    teachers = set(teacher_ids_of(lesson))
    groups = {str(item) for item in (lesson.get("group_ids") or [])}
    room = str(lesson.get("room_id") or "")
    day = str(lesson.get("day") or "")
    start, end = slot_range(lesson)
    if slot_index is None:
        candidates = schedule
    else:
        seen_ids: set[str] = set()
        candidates = []
        for slot in range(start, end + 1):
            for other in slot_index.get((day, slot), []):
                other_id = str(other.get("instance_id") or "")
                if other_id and other_id not in seen_ids:
                    seen_ids.add(other_id)
                    candidates.append(other)
    for other in candidates:
        other_id = str(other.get("instance_id") or "")
        if other_id == instance_id:
            continue
        if not slots_overlap(lesson, other):
            continue
        if not week_sets_overlap(lesson, other):
            continue
        other_teachers = set(teacher_ids_of(other))
        shared_teachers = teachers & other_teachers
        if shared_teachers:
            reasons.append(f"преподаватель: {', '.join(sorted(shared_teachers))}")
        shared_groups = groups & {str(item) for item in (other.get("group_ids") or [])}
        if shared_groups:
            reasons.append(f"группа: {', '.join(sorted(shared_groups))}")
        other_room = str(other.get("room_id") or "")
        if room and other_room and room == other_room and _is_physical_room(room):
            reasons.append(f"аудитория: {room}")
    # unique preserve order
    seen: set[str] = set()
    unique: list[str] = []
    for reason in reasons:
        if reason not in seen:
            seen.add(reason)
            unique.append(reason)
    return unique


def conflict_map(
    schedule: list[dict[str, Any]],
    *,
    only: list[dict[str, Any]] | None = None,
) -> dict[str, list[str]]:
    """Map instance_id → conflict reasons. Optionally limit keys to `only` lessons."""
    index = _slot_index_map(schedule)
    targets = only if only is not None else schedule
    mapping: dict[str, list[str]] = {}
    for lesson in targets:
        instance_id = str(lesson.get("instance_id") or "")
        if not instance_id:
            continue
        reasons = conflict_reasons(schedule, lesson, slot_index=index)
        if reasons:
            mapping[instance_id] = reasons
    return mapping


def occupied_room_ids(
    schedule: list[dict[str, Any]],
    *,
    day: str,
    slot_index: int,
    exclude_instance_id: str | None = None,
    weeks: list[int] | None = None,
) -> set[str]:
    probe = {
        "day": day,
        "slot_index": slot_index,
        "slot_index_start": slot_index,
        "slot_index_end": slot_index,
        "duration_slots": 1,
        "weeks": weeks or [],
    }
    occupied: set[str] = set()
    for lesson in schedule:
        instance_id = str(lesson.get("instance_id") or "")
        if exclude_instance_id and instance_id == exclude_instance_id:
            continue
        if not slots_overlap(probe, lesson):
            continue
        if weeks and not week_sets_overlap(probe, lesson):
            continue
        room = str(lesson.get("room_id") or "")
        if _is_physical_room(room):
            occupied.add(room)
    return occupied


def free_rooms(
    rooms: list[dict[str, Any]],
    schedule: list[dict[str, Any]],
    *,
    day: str,
    slot_index: int,
    exclude_instance_id: str | None = None,
    weeks: list[int] | None = None,
    min_capacity: int | None = None,
) -> list[str]:
    occupied = occupied_room_ids(
        schedule,
        day=day,
        slot_index=slot_index,
        exclude_instance_id=exclude_instance_id,
        weeks=weeks,
    )
    free: list[str] = []
    for room in rooms:
        room_id = str(room.get("id") or "")
        if not room_id or room_id in occupied:
            continue
        if min_capacity is not None:
            try:
                capacity = int(room.get("capacity") or 0)
            except (TypeError, ValueError):
                capacity = 0
            if capacity and capacity < min_capacity:
                continue
        free.append(room_id)
    return sorted(free, key=lambda item: (len(item), item))


def move_lesson(
    schedule: list[dict[str, Any]],
    instance_id: str,
    *,
    day: str,
    slot_index: int,
    room_id: str | None = None,
    time_slots: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    updated: list[dict[str, Any]] = []
    found = False
    for lesson in schedule:
        if str(lesson.get("instance_id") or "") != instance_id:
            updated.append(lesson)
            continue
        moved = apply_slot_fields(lesson, day=day, slot_index=slot_index, time_slots=time_slots)
        if room_id is not None:
            moved["room_id"] = room_id
        updated.append(moved)
        found = True
    if not found:
        raise KeyError(f"instance_id not found: {instance_id}")
    return updated


def change_room(
    schedule: list[dict[str, Any]],
    instance_id: str,
    room_id: str,
) -> list[dict[str, Any]]:
    updated: list[dict[str, Any]] = []
    found = False
    for lesson in schedule:
        if str(lesson.get("instance_id") or "") != instance_id:
            updated.append(lesson)
            continue
        changed = dict(lesson)
        changed["room_id"] = room_id
        updated.append(changed)
        found = True
    if not found:
        raise KeyError(f"instance_id not found: {instance_id}")
    return updated


def grid_cells(
    schedule: list[dict[str, Any]],
    *,
    days: list[str] | None = None,
    slot_indexes: list[int] | None = None,
) -> dict[tuple[str, int], list[dict[str, Any]]]:
    days = days or DAYS
    slot_indexes = slot_indexes or DEFAULT_SLOT_INDEXES
    cells: dict[tuple[str, int], list[dict[str, Any]]] = {
        (day, slot): [] for day in days for slot in slot_indexes
    }
    for lesson in schedule:
        day = str(lesson.get("day") or "")
        start, end = slot_range(lesson)
        for slot_index in range(start, end + 1):
            key = (day, slot_index)
            if key in cells:
                cells[key].append(lesson)
    return cells


def lesson_card_label(lesson: dict[str, Any]) -> str:
    name = str(lesson.get("course_name") or lesson.get("name") or lesson.get("instance_id") or "Занятие")
    room = str(lesson.get("room_id") or "—")
    teachers = [tid for tid in teacher_ids_of(lesson) if not tid.startswith("UNKNOWN:")]
    teacher = ", ".join(teachers) if teachers else "без преподавателя"
    groups = [str(g) for g in (lesson.get("group_ids") or [])]
    if len(groups) > 2:
        groups_text = ", ".join(groups[:2]) + f" +{len(groups) - 2}"
    else:
        groups_text = ", ".join(groups) or "—"
    return f"{name}\n{teacher} · ауд. {room}\n{groups_text}"


def _weeks_from_pattern(pattern: Any, semester_weeks: int = 16) -> list[int]:
    if isinstance(pattern, dict):
        typ = str(pattern.get("type") or "all").casefold()
        if typ == "odd":
            return list(range(1, semester_weeks + 1, 2))
        if typ == "even":
            return list(range(2, semester_weeks + 1, 2))
        return list(range(1, semester_weeks + 1))
    text = str(pattern or "all").casefold()
    if text == "odd":
        return list(range(1, semester_weeks + 1, 2))
    if text == "even":
        return list(range(2, semester_weeks + 1, 2))
    return list(range(1, semester_weeks + 1))


def _instance_lookup(source_data: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    lookup: dict[str, dict[str, Any]] = {}
    for course in (source_data or {}).get("courses") or []:
        course_id = str(course.get("id") or "")
        for instance in course.get("instances") or []:
            instance_id = str(instance.get("id") or "")
            if not instance_id:
                continue
            # solver uses expanded ids like c4_c4_i1_L0
            lookup[instance_id] = {**instance, "course": course}
            lookup[f"{course_id}_{instance_id}_L0"] = {**instance, "course": course}
            lookup[f"{course_id}_{instance_id}"] = {**instance, "course": course}
    return lookup


def build_lesson_from_unplaced(
    item: dict[str, Any],
    *,
    day: str,
    slot_index: int,
    room_id: str,
    source_data: dict[str, Any] | None = None,
    time_slots: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    entity_ids = [str(eid) for eid in (item.get("entity_ids") or []) if eid]
    instance_id = entity_ids[0] if entity_ids else str(item.get("instance_id") or item.get("course_id") or "manual")
    lookup = _instance_lookup(source_data)
    source = lookup.get(instance_id) or {}
    course = source.get("course") or {}
    semester_weeks = int(((source_data or {}).get("config") or {}).get("semester_weeks") or 16)
    week_pattern = source.get("week_pattern") or course.get("week_pattern") or {"type": "all"}
    teachers = list(source.get("teacher_ids") or course.get("teacher_ids") or [])
    if not teachers and item.get("teacher_id"):
        teachers = [item.get("teacher_id")]
    if not teachers:
        teachers = [f"UNKNOWN:{item.get('course_id') or instance_id}"]
    lesson = {
        "course_id": item.get("course_id") or course.get("id") or source.get("course_id"),
        "course_name": item.get("name") or source.get("name") or course.get("discipline") or "Занятие",
        "teacher_id": teachers[0],
        "teacher_ids": teachers,
        "teacher_missing": str(teachers[0]).startswith("UNKNOWN:"),
        "teacher_is_placeholder": str(teachers[0]).startswith("UNKNOWN:"),
        "teaching_mode": source.get("teaching_mode") or "stream",
        "lesson_kind": source.get("lesson_kind") or source.get("lesson_type") or course.get("lesson_type"),
        "students_needed": item.get("students_needed") or source.get("students_needed") or course.get("students_needed"),
        "group_ids": list(item.get("group_ids") or source.get("group_ids") or course.get("group_ids") or []),
        "duration_slots": int(float(source.get("duration_slots") or course.get("duration_slots") or 1)),
        "room_id": room_id,
        "venue_type": source.get("venue_type") or course.get("venue_type") or "room",
        "needs_physical_room": source.get("needs_physical_room", course.get("needs_physical_room", True)),
        "requirements": list(item.get("requirements") or source.get("requirements") or []),
        "instance_id": instance_id,
        "week_pattern": week_pattern if isinstance(week_pattern, dict) else {"type": str(week_pattern)},
        "weeks": _weeks_from_pattern(week_pattern, semester_weeks),
        "subgroup_index": source.get("subgroup_index"),
        "subgroup_count": source.get("subgroup_count"),
    }
    return apply_slot_fields(lesson, day=day, slot_index=slot_index, time_slots=time_slots)


def place_unplaced(
    result: dict[str, Any],
    item: dict[str, Any],
    *,
    day: str,
    slot_index: int,
    room_id: str,
    source_data: dict[str, Any] | None = None,
    time_slots: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    updated = clone_result(result)
    lesson = build_lesson_from_unplaced(
        item,
        day=day,
        slot_index=slot_index,
        room_id=room_id,
        source_data=source_data,
        time_slots=time_slots,
    )
    schedule = list(updated.get("schedule") or [])
    existing_ids = {str(row.get("instance_id") or "") for row in schedule}
    if lesson["instance_id"] in existing_ids:
        raise ValueError(f"Занятие уже в сетке: {lesson['instance_id']}")
    schedule.append(lesson)
    updated["schedule"] = schedule

    entity_ids = {str(eid) for eid in (item.get("entity_ids") or []) if eid}
    entity_ids.add(str(lesson["instance_id"]))

    def _keep(warning: dict[str, Any]) -> bool:
        warning_entities = {str(eid) for eid in (warning.get("entity_ids") or []) if eid}
        if warning_entities & entity_ids:
            return False
        if str(warning.get("course_id") or "") == str(item.get("course_id") or "") and str(
            warning.get("code") or ""
        ) == "UNPLACEABLE_INSTANCE_DROPPED":
            # drop matching unplaced for same course+name when entity missing
            if not warning_entities and str(warning.get("name") or "") == str(item.get("name") or ""):
                return False
        return True

    updated["unplaced"] = [row for row in (updated.get("unplaced") or []) if _keep(row)]
    updated["warnings"] = [row for row in (updated.get("warnings") or []) if _keep(row)]
    groups = dict(updated.get("warning_groups") or {})
    if groups:
        groups["unplaced"] = [row for row in (groups.get("unplaced") or []) if _keep(row)]
        groups["soft"] = [row for row in (groups.get("soft") or []) if _keep(row)]
        groups["other"] = [row for row in (groups.get("other") or []) if _keep(row)]
        updated["warning_groups"] = groups

    meta = dict(updated.get("meta") or {})
    meta["lessons_count"] = len(schedule)
    meta["unplaced_instances"] = len(updated.get("unplaced") or [])
    updated["meta"] = meta
    return updated


def replace_schedule(result: dict[str, Any], schedule: list[dict[str, Any]]) -> dict[str, Any]:
    updated = clone_result(result)
    updated["schedule"] = list(schedule)
    meta = dict(updated.get("meta") or {})
    meta["lessons_count"] = len(schedule)
    updated["meta"] = meta
    return updated


def load_source_data(data_path: str | Path | None) -> dict[str, Any]:
    if not data_path:
        return {}
    path = Path(data_path)
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def persist_edited_result(
    *,
    result: dict[str, Any],
    result_path: str | Path,
    schedule_path: str | Path,
    source_data: dict[str, Any] | None = None,
    data_path: str | Path | None = None,
) -> dict[str, Path]:
    """Overwrite result.json and rebuild schedule.xlsx for the run."""
    result_file = Path(result_path)
    schedule_file = Path(schedule_path)
    result_file.parent.mkdir(parents=True, exist_ok=True)
    data = source_data if source_data is not None else load_source_data(data_path)
    result_file.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    export_result(result, schedule_file, data)

    meta_path = result_file.parent / "meta.json"
    if meta_path.exists():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            meta = {}
        groups = result.get("warning_groups") or {}
        meta["lessons"] = len(result.get("schedule") or [])
        meta["warnings"] = len(result.get("warnings") or [])
        meta["unplaced"] = len(groups.get("unplaced") or result.get("unplaced") or [])
        meta["soft_remarks"] = len(groups.get("soft") or [])
        meta["status"] = result.get("status")
        meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

    return {"result_json": result_file, "schedule_xlsx": schedule_file}


def entity_ids_from_warning(item: dict[str, Any]) -> list[str]:
    return [str(eid) for eid in (item.get("entity_ids") or []) if eid]


def index_warnings_by_entity(result: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    mapping: dict[str, list[dict[str, Any]]] = defaultdict(list)
    groups = result.get("warning_groups") or {}
    items = list(result.get("warnings") or [])
    items.extend(groups.get("soft") or [])
    items.extend(groups.get("other") or [])
    items.extend(groups.get("unplaced") or [])
    items.extend(result.get("unplaced") or [])
    seen: set[int] = set()
    for item in items:
        marker = id(item)
        if marker in seen:
            continue
        seen.add(marker)
        for entity_id in entity_ids_from_warning(item):
            mapping[entity_id].append(item)
    return dict(mapping)
