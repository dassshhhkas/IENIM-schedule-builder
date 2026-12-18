"""Модель доски расписания: перенос, конфликты, экспорт правок."""

from __future__ import annotations

import json

from app.schedule_board import (
    change_room,
    conflict_map,
    filter_schedule,
    filters_active,
    free_rooms,
    move_lesson,
    persist_edited_result,
    place_unplaced,
    replace_schedule,
)


def _lesson(**kwargs):
    base = {
        "instance_id": "a1",
        "course_name": "Алгебра",
        "teacher_ids": ["Иванов И.И."],
        "group_ids": ["G1"],
        "day": "Понедельник",
        "slot_index": 1,
        "slot_index_start": 1,
        "slot_index_end": 1,
        "duration_slots": 1,
        "timeslots_ids": [1],
        "time": "09:00-10:35",
        "room_id": "101",
        "weeks": list(range(1, 17)),
    }
    base.update(kwargs)
    return base


def test_filters_require_at_least_one():
    assert not filters_active()
    assert filters_active(group_id="G1")
    schedule = [
        _lesson(instance_id="a1", group_ids=["G1"]),
        _lesson(instance_id="a2", group_ids=["G2"], day="Вторник", slot_index=2, room_id="102"),
    ]
    assert len(filter_schedule(schedule, group_id="G1")) == 1


def test_move_lesson_updates_slot_and_times():
    time_slots = [
        {"id": 1, "day": "Понедельник", "slot_index": 1, "time": "09:00-10:35"},
        {"id": 8, "day": "Вторник", "slot_index": 2, "time": "10:50-12:25"},
    ]
    schedule = [_lesson()]
    moved = move_lesson(
        schedule,
        "a1",
        day="Вторник",
        slot_index=2,
        time_slots=time_slots,
    )
    assert moved[0]["day"] == "Вторник"
    assert moved[0]["slot_index"] == 2
    assert moved[0]["timeslots_ids"] == [8]
    assert moved[0]["time"] == "10:50-12:25"


def test_conflict_detects_teacher_group_room():
    schedule = [
        _lesson(instance_id="a1"),
        _lesson(instance_id="a2", course_name="Геометрия", room_id="102"),
    ]
    conflicts = conflict_map(schedule)
    assert "a1" in conflicts and "a2" in conflicts
    blob = " ".join(conflicts["a1"])
    assert "преподаватель" in blob
    assert "группа" in blob

    schedule[1]["teacher_ids"] = ["Петров П.П."]
    schedule[1]["group_ids"] = ["G9"]
    schedule[1]["room_id"] = "101"
    conflicts = conflict_map(schedule)
    assert any("аудитория" in reason for reason in conflicts["a1"])


def test_free_rooms_excludes_occupied():
    rooms = [{"id": "101", "capacity": 30}, {"id": "102", "capacity": 30}]
    schedule = [_lesson()]
    free = free_rooms(rooms, schedule, day="Понедельник", slot_index=1)
    assert free == ["102"]


def test_change_room_and_place_unplaced(tmp_path):
    result = {
        "status": "SUCCESS",
        "schedule": [_lesson()],
        "unplaced": [
            {
                "code": "UNPLACEABLE_INSTANCE_DROPPED",
                "name": "Русский язык",
                "course_id": "c4",
                "entity_ids": ["c4_c4_i1_L0"],
                "group_ids": ["G2"],
                "students_needed": 20,
                "requirements": [],
            }
        ],
        "warnings": [],
        "warning_groups": {
            "unplaced": [
                {
                    "code": "UNPLACEABLE_INSTANCE_DROPPED",
                    "name": "Русский язык",
                    "course_id": "c4",
                    "entity_ids": ["c4_c4_i1_L0"],
                    "group_ids": ["G2"],
                    "students_needed": 20,
                    "requirements": [],
                }
            ],
            "soft": [],
            "other": [],
        },
        "meta": {},
    }
    schedule = change_room(result["schedule"], "a1", "202")
    assert schedule[0]["room_id"] == "202"

    time_slots = [
        {"id": 3, "day": "Среда", "slot_index": 3, "time": "13:10-14:45"},
    ]
    source = {
        "time_slots": time_slots,
        "rooms": [{"id": "202", "capacity": 40}, {"id": "303", "capacity": 40}],
        "groups": [{"id": "G1", "size": 20}, {"id": "G2", "size": 20}],
        "courses": [],
        "config": {"semester_weeks": 16},
    }
    placed = place_unplaced(
        replace_schedule(result, schedule),
        result["unplaced"][0],
        day="Среда",
        slot_index=3,
        room_id="303",
        source_data=source,
        time_slots=time_slots,
    )
    assert len(placed["schedule"]) == 2
    assert placed["schedule"][-1]["instance_id"] == "c4_c4_i1_L0"
    assert placed["schedule"][-1]["day"] == "Среда"
    assert placed["unplaced"] == []

    result_path = tmp_path / "result.json"
    schedule_path = tmp_path / "schedule.xlsx"
    paths = persist_edited_result(
        result=placed,
        result_path=result_path,
        schedule_path=schedule_path,
        source_data=source,
    )
    assert paths["result_json"].exists()
    assert paths["schedule_xlsx"].exists()
    saved = json.loads(result_path.read_text(encoding="utf-8"))
    assert any(row["instance_id"] == "c4_c4_i1_L0" for row in saved["schedule"])
