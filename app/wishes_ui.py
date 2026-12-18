"""Страницы Streamlit: заполнение пожеланий и редактирование каталога."""

from __future__ import annotations

from typing import Any

import pandas as pd
import streamlit as st

from teachers_fio import display_teacher_name

from app.wishes_catalog import (
    CAMPUSES,
    DAYS,
    DEFAULT_CAMPUS,
    DEFAULT_CATALOG_PATH,
    EQUIPMENT,
    LESSON_TYPES,
    PAIRS,
    ROOM_TYPES,
    ROOM_CAMPUS_OPTIONS,
    ROOM_CAMPUS_LABELS,
    ROOT,
    SLOT_BLOCKED,
    SLOT_DISPLAY_OPTIONS,
    SLOT_EMPTY,
    SLOT_ALLOWED,
    SLOT_DISCOURAGED,
    SLOT_WANTED,
    USER_CATALOG_PATH,
    assignment_label,
    build_catalog_from_excels,
    delete_teacher,
    ensure_discipline,
    ensure_groups,
    load_catalog,
    normalize_campus,
    normalize_lesson_type,
    normalize_room_type,
    normalize_room_campus,
    room_type_label,
    soften_unjustified_blocks,
    pairs_for_campus,
    save_catalog,
    split_groups,
    teacher_entry,
    teacher_names,
    upsert_teacher,
)
from app.wishes_export import (
    editor_rows_from_grid,
    empty_grid,
    export_wishes_xlsx,
    grid_from_editor_rows,
)
from app.wishes_store import (
    CURRENT_XLSX_PATH,
    delete_drafts_for_teacher,
    delete_entry,
    entries_summary,
    find_draft,
    find_entry,
    get_current_xlsx_bytes,
    load_drafts,
    load_entries,
    save_drafts,
    save_entries,
    upsert_draft_section,
    upsert_entry,
)


def _display_teacher_names(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{**row, "ФИО": display_teacher_name(row.get("ФИО"))} for row in rows]


def _assignment_coverage_status(covered, drafts, teacher, assignment):
    key = (assignment["discipline"].casefold(), assignment["lesson_type"].casefold())
    if key in covered:
        return covered[key]
    draft = find_draft(drafts, teacher=teacher, discipline=assignment["discipline"], lesson_type=assignment["lesson_type"])
    if draft and draft.get("room_saved") and draft.get("time_saved"):
        return "Аудитория и время сохранены в черновик"
    if draft and draft.get("room_saved"):
        return "Аудитория сохранена"
    if draft and draft.get("time_saved"):
        return "Время сохранено"
    return "Не заполнена"


def _init_state() -> None:
    needs_disk_load = any(
        key not in st.session_state
        for key in ("wishes_catalog", "wish_entries", "wish_drafts")
    )
    if needs_disk_load:
        with st.spinner("Загружаем сохранённые анкеты и каталог…", show_time=True):
            if "wishes_catalog" not in st.session_state:
                st.session_state["wishes_catalog"] = load_catalog()
            if "wish_entries" not in st.session_state:
                st.session_state["wish_entries"] = load_entries()
            if "wish_drafts" not in st.session_state:
                st.session_state["wish_drafts"] = load_drafts()
    if "wish_grid" not in st.session_state:
        st.session_state["wish_grid"] = empty_grid(7)
    if "wish_form_key" not in st.session_state:
        st.session_state["wish_form_key"] = 0
    if "wish_grid_revision" not in st.session_state:
        st.session_state["wish_grid_revision"] = 0
    if "wish_defaults" not in st.session_state:
        st.session_state["wish_defaults"] = {}
    if "wish_context" not in st.session_state:
        st.session_state["wish_context"] = ""
    if "wish_is_edit" not in st.session_state:
        st.session_state["wish_is_edit"] = False


def _catalog() -> dict[str, Any]:
    return st.session_state["wishes_catalog"]


def _set_catalog(catalog: dict[str, Any]) -> None:
    st.session_state["wishes_catalog"] = catalog


def _save_catalog_with_indicator(catalog: dict[str, Any], path=None):
    with st.spinner("Сохраняем каталог…", show_time=True):
        return save_catalog(catalog, path)


def _entries() -> list[dict[str, Any]]:
    return st.session_state["wish_entries"]


def _set_entries(entries: list[dict[str, Any]]) -> None:
    st.session_state["wish_entries"] = entries
    with st.spinner("Сохраняем анкету и обновляем Excel…", show_time=True):
        save_entries(entries)


def _set_drafts(drafts: list[dict[str, Any]]) -> None:
    st.session_state["wish_drafts"] = drafts
    with st.spinner("Сохраняем черновик…", show_time=True):
        save_drafts(drafts)


def _set_notice(key: str, message: str, kind: str = "success") -> None:
    st.session_state[key] = {"message": message, "kind": kind}


def _render_notice(key: str) -> None:
    notice = st.session_state.pop(key, None)
    if not notice:
        return
    render = {
        "success": st.success,
        "info": st.info,
        "warning": st.warning,
        "error": st.error,
    }.get(notice.get("kind"), st.success)
    render(notice.get("message", ""))


def _groups_for_assignment(
    assignment: dict[str, Any],
    *,
    selected_count: int,
    selected_groups: list[str],
    saved: dict[str, Any] | None = None,
) -> list[str]:
    if selected_count == 1:
        return list(dict.fromkeys(selected_groups))
    return list(dict.fromkeys([
        *(assignment.get("groups") or []),
        *((saved or {}).get("groups") or []),
        *selected_groups,
    ]))


def _slot_cell_style(value: object) -> str:
    color = {
        "🔴": "#f4a6a6",
        "🟡": "#ffe08a",
        "🟢": "#a9ddb6",
    }.get(str(value), "#ffffff")
    return f"background-color: {color}; color: #202124;"


def _equipment_labels_from_codes(codes: list[str]) -> list[str]:
    by_code = {item["code"]: item["label"] for item in EQUIPMENT}
    by_label = {item["label"]: item["label"] for item in EQUIPMENT}
    result = []
    for code in codes or []:
        if code in by_code:
            result.append(by_code[code])
        elif code in by_label:
            result.append(by_label[code])
    return result


def _assignment_key(discipline: str, lesson_type: str) -> tuple[str, str]:
    return (
        str(discipline or "").strip().casefold(),
        str(lesson_type or "").strip().casefold(),
    )


def _visible_grid(
    grid: dict[str, dict[int, str]],
    pairs: list[int],
) -> dict[str, dict[int, str]]:
    return {
        day: {
            pair: (grid.get(day) or {}).get(pair, SLOT_EMPTY)
            for pair in pairs
        }
        for day in DAYS
    }


def _blocked_count(grid: dict[str, dict[int, str]], pairs: list[int]) -> int:
    return sum(
        1
        for day in DAYS
        for pair in pairs
        if (grid.get(day) or {}).get(pair) == SLOT_BLOCKED
    )


def _load_context_into_form(
    *,
    teacher: str,
    discipline: str,
    lesson_type: str,
    default_groups: list[str],
    context_override: str | None = None,
) -> None:
    context = context_override or f"{teacher}|{discipline}|{lesson_type}"
    if st.session_state.get("wish_context") == context:
        return
    saved = find_entry(
        _entries(),
        teacher=teacher,
        discipline=discipline,
        lesson_type=lesson_type,
    )
    draft = find_draft(
        st.session_state.get("wish_drafts") or [],
        teacher=teacher,
        discipline=discipline,
        lesson_type=lesson_type,
    )
    if saved:
        branch = normalize_campus(
            draft.get("branch") or draft.get("campus")
            if draft and draft.get("time_saved")
            else saved.get("branch") or saved.get("campus") or DEFAULT_CAMPUS
        )
        grid = (
            draft.get("grid")
            if draft and draft.get("time_saved")
            else saved.get("grid")
        )
        room_defaults = (
            draft.get("room")
            if draft and draft.get("room_saved")
            else saved
        )
        st.session_state["wish_grid"] = {
            day: dict(pairs)
            for day, pairs in (grid or empty_grid(CAMPUSES[branch])).items()
        }
        room_defaults = room_defaults or saved
        st.session_state["wish_defaults"] = {
            "groups": list(saved.get("groups") or default_groups),
            "fixed_room": room_defaults.get("fixed_room") or "",
            "room_campus": room_defaults.get("room_campus") or "Без разницы",
            "room_type": room_defaults.get("room_type") or "без разницы",
            "capacity": int(room_defaults.get("capacity") or 0),
            "equipment": _equipment_labels_from_codes(list(room_defaults.get("equipment") or [])),
            "notes": (draft.get("notes") if draft else None) or saved.get("notes") or "",
            "branch": branch,
            "campus": branch,
            "cannot_reason": (
                draft.get("cannot_reason")
                if draft and draft.get("time_saved")
                else saved.get("cannot_reason") or saved.get("blocked_reason") or ""
            ),
            "blocked_reason": (
                draft.get("cannot_reason") or draft.get("blocked_reason") or ""
                if draft and draft.get("time_saved")
                else saved.get("cannot_reason") or saved.get("blocked_reason") or ""
            ),
        }
        st.session_state["wish_is_edit"] = True
        st.session_state["wish_grid_branch"] = branch
    elif draft:
        room_defaults = draft.get("room") or {}
        branch = normalize_campus(draft.get("branch") or draft.get("campus") or DEFAULT_CAMPUS)
        st.session_state["wish_grid"] = {
            day: dict(pairs)
            for day, pairs in (
                draft.get("grid") or empty_grid(CAMPUSES[branch])
            ).items()
        }
        st.session_state["wish_defaults"] = {
            "groups": list(draft.get("groups") or default_groups),
            "fixed_room": room_defaults.get("fixed_room") or "",
            "room_campus": room_defaults.get("room_campus") or "Без разницы",
            "room_type": room_defaults.get("room_type") or "без разницы",
            "capacity": int(room_defaults.get("capacity") or 0),
            "equipment": _equipment_labels_from_codes(list(room_defaults.get("equipment") or [])),
            "notes": draft.get("notes") or "",
            "branch": branch,
            "campus": branch,
            "cannot_reason": draft.get("cannot_reason") or draft.get("blocked_reason") or "",
            "blocked_reason": draft.get("cannot_reason") or draft.get("blocked_reason") or "",
        }
        st.session_state["wish_is_edit"] = False
        st.session_state["wish_grid_branch"] = branch
    else:
        branch = DEFAULT_CAMPUS
        st.session_state["wish_grid"] = empty_grid(CAMPUSES[branch])
        st.session_state["wish_defaults"] = {
            "groups": list(default_groups),
            "fixed_room": "",
            "room_campus": "Без разницы",
            "room_type": "без разницы",
            "capacity": 0,
            "equipment": [],
            "campus": branch,
            "blocked_reason": "",
            "notes": "",
            "branch": branch,
            "campus": branch,
            "cannot_reason": "",
            "blocked_reason": "",
        }
        st.session_state["wish_is_edit"] = False
        st.session_state["wish_grid_branch"] = branch
    st.session_state["wish_context"] = context
    st.session_state["wish_form_key"] = int(st.session_state.get("wish_form_key") or 0) + 1
    st.rerun()


def _choose_preference_targets(
    assignments: list[dict[str, Any]],
    *,
    section: str,
    preference_title: str,
) -> set[tuple[str, str]]:
    keys = [(item["discipline"], item["lesson_type"]) for item in assignments]
    if len(keys) <= 1:
        return set(keys)
    labels = {
        (item["discipline"], item["lesson_type"]): assignment_label(item)
        for item in assignments
    }
    scope_key = f"{section}_{abs(hash(tuple(keys)))}"
    mode = st.radio(
        f"Для каких дисциплин заполнить {preference_title}",
        options=["Для всех", "Для одной", "Выбрать несколько"],
        horizontal=True,
        key=f"{scope_key}_scope_mode",
    )
    if mode == "Для всех":
        return set(keys)
    if mode == "Для одной":
        chosen = st.selectbox(
            "Дисциплина",
            options=keys,
            format_func=lambda key: labels[key],
            key=f"{scope_key}_scope_one",
        )
        return {chosen}
    chosen = st.multiselect(
        "Дисциплины",
        options=keys,
        default=keys,
        format_func=lambda key: labels[key],
        key=f"{scope_key}_scope_many",
    )
    return set(chosen)


def render_wishes_page() -> None:
    _init_state()
    st.title("Пожелания преподавателей")
    st.caption(
        "Выберите себя и одну или несколько дисциплин. Пожелания по аудитории и "
        "времени можно применить ко всем выбранным занятиям, одному или нескольким. "
        "Сохранённые ответы можно открыть и изменить."
    )

    catalog = _catalog()
    names = teacher_names(catalog)
    if not names:
        st.warning(
            "Каталог преподавателей пуст. Откройте вкладку «Каталог» и загрузите нагрузку "
            "или добавьте преподавателей вручную."
        )
        return

    # Внешний выбор преподавателя — чтобы подтянуть его сохранённые строки
    teacher = st.selectbox(
        "Преподаватель",
        options=names,
        key="wish_teacher_select",
        format_func=display_teacher_name,
    )
    entry = teacher_entry(catalog, teacher) or {"name": teacher, "assignments": []}
    assignments = entry.get("assignments") or []

    teacher_saved = [
        item for item in _entries() if item.get("teacher") == teacher
    ]
    if assignments:
        covered = {}
        for saved_item in teacher_saved:
            key = (
                saved_item["discipline"].casefold(),
                saved_item["lesson_type"].casefold(),
            )
            has_blocked = any(
                value == SLOT_BLOCKED
                for day_slots in saved_item.get("grid", {}).values()
                for value in day_slots.values()
            )
            covered[key] = (
                "Причина запрета не указана"
                if has_blocked and not saved_item.get("cannot_reason")
                else "Заполнена"
            )
        coverage_rows = [
            {
                "Дисциплина": item["discipline"],
                "Тип": item["lesson_type"],
                "Группы": ", ".join(item.get("groups") or []),
                "Статус": _assignment_coverage_status(
                    covered,
                    st.session_state.get("wish_drafts") or [],
                    teacher,
                    item,
                ),
            }
            for item in assignments
        ]
        complete_count = sum(row["Статус"] == "Заполнена" for row in coverage_rows)
        st.caption(
            f"Заполнено пожеланий: **{complete_count} из {len(coverage_rows)}** "
            "дисциплин и типов занятий."
        )
        with st.expander("Проверить все дисциплины преподавателя", expanded=False):
            st.dataframe(coverage_rows, hide_index=True, use_container_width=True)
    if teacher_saved:
        st.success(
            f"У этого преподавателя уже сохранено анкет: **{len(teacher_saved)}**. "
            "Выберите ту же дисциплину — откроется для правки."
        )
        with st.expander("Сохранённые строки этого преподавателя", expanded=False):
            st.dataframe(
                _display_teacher_names(entries_summary(teacher_saved)),
                hide_index=True,
                use_container_width=True,
            )

    form_key = st.session_state["wish_form_key"]
    assignment_options = [(item["discipline"], item["lesson_type"]) for item in assignments]
    assignment_labels = {
        (item["discipline"], item["lesson_type"]): assignment_label(item)
        for item in assignments
    }
    assignment_by_key = {
        (item["discipline"], item["lesson_type"]): item for item in assignments
    }

    if st.session_state.get("wish_teacher_prev") != teacher:
        st.session_state["wish_teacher_prev"] = teacher
        st.session_state["wish_assignment_mode"] = "Из списка"
        st.session_state["wish_assignment_select"] = assignment_options[:1]
        st.session_state["wish_context"] = ""

    pending = st.session_state.pop("wish_edit_request", None)
    if pending and pending.get("teacher") == teacher:
        match_key = next(
            (
                (item["discipline"], item["lesson_type"])
                for item in assignments
                if item["discipline"] == pending.get("discipline")
                and item["lesson_type"] == pending.get("lesson_type")
            ),
            None,
        )
        if match_key:
            st.session_state["wish_assignment_mode"] = "Из списка"
            st.session_state["wish_assignment_select"] = [match_key]
        else:
            st.session_state["wish_assignment_mode"] = "Вручную"
            st.session_state["wish_manual_disc"] = pending.get("discipline") or ""
            st.session_state["wish_manual_type"] = pending.get("lesson_type") or "лекция"

    mode = st.radio(
        "Дисциплины",
        options=["Из списка", "Вручную"],
        horizontal=True,
        key="wish_assignment_mode",
    )
    if mode == "Из списка":
        current = st.session_state.get("wish_assignment_select")
        if isinstance(current, str):
            legacy_key = next(
                (key for key, label in assignment_labels.items() if label == current),
                None,
            )
            current = [legacy_key] if legacy_key else []
        else:
            current = [
                next((key for key, label in assignment_labels.items() if label == value), value)
                for value in (current or [])
            ]
        if not current and assignment_options:
            current = assignment_options[:1]
        st.session_state["wish_assignment_select"] = [
            item for item in (current or []) if item in assignment_by_key
        ]
        selected_keys = st.multiselect(
            "Выберите одну или несколько дисциплин и типов занятий",
            options=assignment_options,
            key="wish_assignment_select",
            format_func=lambda key: assignment_labels[key],
            help="Для выбранных занятий можно применить общие пожелания по аудитории и времени.",
        )
        selected_assignments = [
            assignment_by_key[key]
            for key in selected_keys
            if key in assignment_by_key
        ]
        if not selected_assignments:
            st.warning("Выберите хотя бы одну дисциплину или переключитесь на ручной ввод.")
            return
        if len(selected_assignments) > 1:
            st.info(
                f"Выбрано занятий: **{len(selected_assignments)}**. "
                "Группы сохранятся отдельно для каждого занятия."
            )
    else:
        disc_options = catalog.get("disciplines") or []
        manual_disc = st.session_state.get("wish_manual_disc") or ""
        discipline = st.selectbox(
            "Дисциплина",
            options=disc_options,
            index=(
                disc_options.index(manual_disc)
                if manual_disc in disc_options
                else 0
            )
            if disc_options
            else 0,
            key="wish_disc_select",
        )
        custom_disc = st.text_input(
            "Или новая дисциплина",
            value=manual_disc if manual_disc not in disc_options else "",
            key="wish_disc_new",
            placeholder="если нет в списке",
        )
        if custom_disc.strip():
            discipline = custom_disc.strip()
        manual_type = st.session_state.get("wish_manual_type") or "лекция"
        lesson_type = st.selectbox(
            "Тип занятия",
            options=LESSON_TYPES,
            index=LESSON_TYPES.index(manual_type)
            if manual_type in LESSON_TYPES
            else 0,
            key="wish_type_select",
        )
        selected_assignments = [{
            "discipline": discipline,
            "lesson_type": lesson_type,
            "groups": list((pending or {}).get("groups") or []),
        }]

    primary = selected_assignments[0]
    discipline = primary["discipline"]
    lesson_type = primary["lesson_type"]
    default_groups = list(primary.get("groups") or [])
    selection_context = teacher + "|" + "|".join(
        f"{item['discipline']}::{item['lesson_type']}" for item in selected_assignments
    )
    if discipline and lesson_type:
        _load_context_into_form(
            teacher=teacher,
            discipline=discipline,
            lesson_type=lesson_type,
            default_groups=default_groups,
            context_override=selection_context,
        )

    defaults = st.session_state.get("wish_defaults") or {}
    if st.session_state.get("wish_is_edit") and len(selected_assignments) == 1:
        st.warning("Режим правки: ниже уже сохранённые ответы. Измените и нажмите «Сохранить».")

    group_options = catalog.get("groups") or []
    if len(selected_assignments) == 1:
        preset_groups = [
            group
            for group in (defaults.get("groups") or default_groups)
            if group in group_options
        ]
        groups = st.multiselect(
            "Группы",
            options=group_options,
            default=preset_groups,
            key=f"wish_groups_{form_key}",
        )
    else:
        groups = []
        st.caption("Для каждой дисциплины будут сохранены её группы из каталога нагрузки.")
        for item in selected_assignments:
            st.write(
                f"**{assignment_label(item)}** — "
                f"{', '.join(item.get('groups') or []) or 'группы не указаны'}"
            )
    extra_groups = st.text_input(
        "Дополнительные группы (через запятую)",
        value="",
        key=f"wish_groups_extra_{form_key}",
    )
    groups = list(dict.fromkeys([*groups, *split_groups(extra_groups)]))

    with st.expander(
        "Аудитория и оснащение",
        expanded=len(selected_assignments) > 1,
    ):
        if len(selected_assignments) > 1:
            st.caption(
                "Указанные ниже значения применятся к выбранным дисциплинам "
                "согласно области применения."
            )
        room_campus_default = normalize_room_campus(defaults.get("room_campus"))
        room_campus = st.selectbox(
            "Филиал аудитории",
            options=ROOM_CAMPUS_OPTIONS,
            index=ROOM_CAMPUS_OPTIONS.index(room_campus_default),
            format_func=lambda value: ROOM_CAMPUS_LABELS[value],
            key=f"wish_room_campus_{form_key}",
            help="Для «Без разницы» будут доступны аудитории обоих филиалов.",
        )
        room_targets = _choose_preference_targets(
            selected_assignments,
            section="room",
            preference_title="пожелания по аудитории",
        )
        all_rooms = catalog.get("rooms") or []
        normalized_rooms = [
            room if isinstance(room, dict)
            else {"id": str(room), "room_number": str(room), "campus": None}
            for room in all_rooms
        ]
        visible_rooms = [
            room for room in normalized_rooms
            if room_campus == "Без разницы"
            or normalize_room_campus(room.get("campus")) == room_campus
        ]
        room_labels = {}
        room_by_id = {}
        room_options = [""]
        for room in visible_rooms:
            room_id = str(room.get("id") or room.get("room_number") or "")
            number = str(room.get("room_number") or room_id)
            campus = normalize_room_campus(room.get("campus"))
            label = number
            if room_campus == "Без разницы" and campus != "Без разницы":
                label = f"{number} ({ROOM_CAMPUS_LABELS[campus]})"
            room_labels[room_id] = label
            room_by_id[room_id] = room
            room_options.append(room_id)
        fixed_default = defaults.get("fixed_room") or ""
        if fixed_default not in room_options:
            matches = [
                room_id for room_id in room_options[1:]
                if room_labels.get(room_id) == str(fixed_default)
                or room_by_id[room_id].get("room_number") == str(fixed_default)
            ]
            fixed_default = matches[0] if len(matches) == 1 else ""
        fixed_key = f"wish_room_{form_key}"
        if st.session_state.get(fixed_key) not in room_options:
            st.session_state.pop(fixed_key, None)
        fixed_index = room_options.index(fixed_default) if fixed_default in room_options else 0
        fixed_room = st.selectbox(
            "Закреплённая аудитория",
            options=room_options,
            index=fixed_index,
            key=fixed_key,
            format_func=lambda value: room_labels.get(value, value) if value else "Без закреплённой аудитории",
            help="Только если без конкретной аудитории никак",
        )
        room_type_default = normalize_room_type(
            defaults.get("room_type") or "без разницы"
        )
        room_type = st.selectbox(
            "Вид аудитории",
            options=ROOM_TYPES,
            index=ROOM_TYPES.index(room_type_default)
            if room_type_default in ROOM_TYPES
            else ROOM_TYPES.index("без разницы"),
            key=f"wish_room_type_{form_key}",
            format_func=room_type_label,
        )
        capacity = st.number_input(
            "Мин. вместимость",
            min_value=0,
            max_value=500,
            value=int(defaults.get("capacity") or 0),
            step=5,
            key=f"wish_capacity_{form_key}",
            help="0 — без требования",
        )
        equipment_labels = [item["label"] for item in EQUIPMENT]
        equipment = st.multiselect(
            "Что нужно в аудитории",
            options=equipment_labels,
            default=[
                label
                for label in (defaults.get("equipment") or [])
                if label in equipment_labels
            ],
            key=f"wish_equipment_{form_key}",
        )
        if st.button(
            "Сохранить аудиторию для выбранных занятий",
            key=f"save_room_draft_{form_key}",
        ):
            if not room_targets:
                st.error("Выберите хотя бы одно занятие для сохранения аудитории.")
            else:
                room_values = {
                    "fixed_room": fixed_room or None,
                    "room_campus": room_campus,
                    "room_type": room_type,
                    "capacity": int(capacity) if capacity else None,
                    "equipment": [
                        item["code"] for item in EQUIPMENT if item["label"] in equipment
                    ],
                }
                updated_drafts = list(st.session_state.get("wish_drafts") or [])
                missing_groups = []
                for assignment in selected_assignments:
                    key = (assignment["discipline"], assignment["lesson_type"])
                    if key not in room_targets:
                        continue
                    saved = find_entry(
                        _entries(), teacher=teacher,
                        discipline=assignment["discipline"],
                        lesson_type=assignment["lesson_type"],
                    )
                    item_groups = _groups_for_assignment(
                        assignment,
                        selected_count=len(selected_assignments),
                        selected_groups=groups,
                        saved=saved,
                    )
                    if not item_groups:
                        missing_groups.append(assignment_label(assignment))
                        continue
                    updated_drafts = upsert_draft_section(
                        updated_drafts,
                        teacher=teacher,
                        discipline=assignment["discipline"],
                        lesson_type=assignment["lesson_type"],
                        groups=item_groups,
                        section="room",
                        values=room_values,
                    )
                if missing_groups:
                    st.error("Не указаны группы: " + "; ".join(missing_groups))
                else:
                    _set_drafts(updated_drafts)
                    st.session_state["wish_room_save_notice"] = (
                        f"Пожелания по аудитории сохранены для {len(room_targets)} занятий в черновик."
                    )

    room_save_notice = st.session_state.pop("wish_room_save_notice", None)
    if room_save_notice:
        st.success(room_save_notice)

    st.subheader("Пожелания по времени")
    branch_options = list(CAMPUSES)
    branch_default = defaults.get("branch") or "Тургенева"
    branch = st.selectbox(
        "Филиал",
        options=branch_options,
        index=branch_options.index(branch_default) if branch_default in branch_options else 0,
        key=f"wish_branch_{form_key}",
        help="На Тургенева 7 пар; на Куйбышева 6 пар.",
    )
    pair_count = CAMPUSES[branch]
    previous_branch = st.session_state.get("wish_grid_branch") or branch
    if previous_branch != branch:
        old_grid = st.session_state.get("wish_grid") or {}
        resized_grid = empty_grid(pair_count)
        for day in DAYS:
            for pair in resized_grid[day]:
                resized_grid[day][pair] = old_grid.get(day, {}).get(pair, SLOT_ALLOWED)
        st.session_state["wish_grid"] = resized_grid
        st.session_state["wish_grid_branch"] = branch

    st.markdown(
        "🔴 **нельзя**　 🟡 **нежелательно**　 🟢 **можно**"
    )
    st.caption(
        "Цвет клетки соответствует выбранной градации. Запреты составитель "
        "проверяет вручную по указанной причине. Красная пара без причины при "
        "сохранении станет жёлтой."
    )

    time_targets = _choose_preference_targets(
        selected_assignments,
        section="time",
        preference_title="пожелания по времени",
    )
    if len(selected_assignments) > 1:
        st.caption(
            "Сетка ниже применится к выбранным дисциплинам; для остальных "
            "сохранённые пожелания по времени останутся без изменений."
        )

    if st.button("Очистить сетку", key=f"grid_clear_{form_key}"):
        st.session_state["wish_grid"] = empty_grid(pair_count)
        st.rerun()

    status_to_color = {
        SLOT_BLOCKED: "🔴",
        SLOT_DISCOURAGED: "🟡",
        SLOT_ALLOWED: "🟢",
    }
    color_to_status = {color: status for status, color in status_to_color.items()}
    grid_revision = int(st.session_state.get("wish_grid_revision") or 0)
    grid_rows = editor_rows_from_grid(st.session_state["wish_grid"], pair_count=pair_count)
    for row in grid_rows:
        for pair in range(1, pair_count + 1):
            row[str(pair)] = status_to_color.get(row[str(pair)], row[str(pair)])
    grid_df = pd.DataFrame(grid_rows)
    styled_grid = grid_df.style.map(
        _slot_cell_style,
        subset=[str(pair) for pair in range(1, pair_count + 1)],
    )
    edited = st.data_editor(
        styled_grid,
        key=f"wish_grid_editor_{form_key}_{grid_revision}",
        hide_index=True,
        use_container_width=True,
        disabled=["День"],
        column_config={
            "День": st.column_config.TextColumn("День", width="medium"),
            **{
                str(pair): st.column_config.SelectboxColumn(
                    f"{pair}",
                    options=["🔴", "🟡", "🟢"],
                    required=True,
                    width="small",
                )
                for pair in range(1, pair_count + 1)
            },
        },
    )
    edited_rows = edited.to_dict("records")
    for row in edited_rows:
        for pair in range(1, pair_count + 1):
            row[str(pair)] = color_to_status.get(row[str(pair)], SLOT_ALLOWED)
    st.session_state["wish_grid"] = grid_from_editor_rows(edited_rows, pair_count=pair_count)

    has_cannot_slots = any(
        value == SLOT_BLOCKED
        for day_slots in st.session_state["wish_grid"].values()
        for value in day_slots.values()
    )
    cannot_reason_key = f"wish_cannot_reason_{form_key}"
    if has_cannot_slots:
        cannot_reason = st.text_area(
            "Почему эти пары нельзя? Причину проверит составитель вручную",
            value=str(defaults.get("cannot_reason") or ""),
            key=cannot_reason_key,
            placeholder="Кратко укажите причину запрета",
        )
    else:
        cannot_reason = str(
            st.session_state.get(cannot_reason_key)
            or defaults.get("cannot_reason")
            or ""
        )

    notes = st.text_area(
        "Заметка для составителя (программа не читает)",
        value=str(defaults.get("notes") or "") if len(selected_assignments) == 1 else "",
        key=f"wish_notes_{form_key}",
        placeholder="Например: в остальное время — на усмотрение",
    )

    current_grid = {
        day: dict(pairs)
        for day, pairs in st.session_state["wish_grid"].items()
    }
    current_grid_for_save = soften_unjustified_blocks(current_grid, cannot_reason)
    if st.button(
        "Сохранить время для выбранных занятий",
        key=f"save_time_draft_{form_key}",
    ):
        if not time_targets:
            st.error("Выберите хотя бы одно занятие для сохранения времени.")
        else:
            grid_to_save = soften_unjustified_blocks(current_grid, cannot_reason)
            downgraded_count = sum(
                1
                for day_slots in current_grid.values()
                for status in day_slots.values()
                if status == SLOT_BLOCKED
            ) if grid_to_save != current_grid else 0
            updated_drafts = list(st.session_state.get("wish_drafts") or [])
            missing_groups = []
            for assignment in selected_assignments:
                key = (assignment["discipline"], assignment["lesson_type"])
                if key not in time_targets:
                    continue
                saved = find_entry(
                    _entries(), teacher=teacher,
                    discipline=assignment["discipline"],
                    lesson_type=assignment["lesson_type"],
                )
                item_groups = _groups_for_assignment(
                    assignment,
                    selected_count=len(selected_assignments),
                    selected_groups=groups,
                    saved=saved,
                )
                if not item_groups:
                    missing_groups.append(assignment_label(assignment))
                    continue
                updated_drafts = upsert_draft_section(
                    updated_drafts,
                    teacher=teacher,
                    discipline=assignment["discipline"],
                    lesson_type=assignment["lesson_type"],
                    groups=item_groups,
                    section="time",
                    values={
                        "grid": grid_to_save,
                        "notes": notes.strip(),
                        "branch": branch,
                        "cannot_reason": cannot_reason.strip(),
                    },
                )
            if missing_groups:
                st.error("Не указаны группы: " + "; ".join(missing_groups))
            else:
                _set_drafts(updated_drafts)
                if downgraded_count:
                    st.session_state["wish_grid"] = grid_to_save
                    st.session_state["wish_grid_revision"] = grid_revision + 1
                st.session_state["wish_time_save_notice"] = (
                    f"Пожелания по времени сохранены для {len(time_targets)} занятий в черновик."
                    + (
                        f" {downgraded_count} красных пар без причины переведены в жёлтые."
                        if downgraded_count
                        else ""
                    )
                )
                if downgraded_count:
                    st.rerun()

    time_save_notice = st.session_state.pop("wish_time_save_notice", None)
    if time_save_notice:
        st.success(time_save_notice)

    save_label = "Сохранить всю анкету преподавателя"
    c_save, c_del = st.columns([2, 1])
    if c_save.button(
        save_label,
        type="primary",
        use_container_width=True,
        key=f"save_all_wishes_{form_key}",
    ):
        if not teacher or not selected_assignments:
            st.error("Нужны преподаватель и хотя бы одна дисциплина.")
        else:
            existing = teacher_entry(catalog, teacher)
            assignments_list = list((existing or {}).get("assignments") or [])
            drafts = st.session_state.get("wish_drafts") or []
            for assignment in selected_assignments:
                key = (assignment["discipline"], assignment["lesson_type"])
                if not any(
                    (item["discipline"], item["lesson_type"]) == key
                    for item in assignments_list
                ):
                    assignments_list.append(assignment)
            for draft in drafts:
                if draft.get("teacher") != teacher:
                    continue
                key = (draft["discipline"], draft["lesson_type"])
                if not any(
                    (item["discipline"], item["lesson_type"]) == key
                    for item in assignments_list
                ):
                    assignments_list.append({
                        "discipline": draft["discipline"],
                        "lesson_type": draft["lesson_type"],
                        "groups": list(draft.get("groups") or []),
                    })
            saved_entries = _entries()
            missing_sections: list[dict[str, str]] = []
            missing_groups: list[str] = []
            def same_grid(left, right, count):
                for day in DAYS:
                    for pair in range(1, count + 1):
                        left_value = (left or {}).get(day, {}).get(
                            pair, (left or {}).get(day, {}).get(str(pair), SLOT_ALLOWED)
                        )
                        right_value = (right or {}).get(day, {}).get(
                            pair, (right or {}).get(day, {}).get(str(pair), SLOT_ALLOWED)
                        )
                        if left_value != right_value:
                            return False
                return True

            # Не даём финальной кнопке подтвердить старый черновик, если
            # текущая сетка на экране уже изменена, но ещё не сохранена.
            for assignment in selected_assignments:
                key = (assignment["discipline"], assignment["lesson_type"])
                if key not in time_targets:
                    continue
                saved = find_entry(
                    saved_entries,
                    teacher=teacher,
                    discipline=assignment["discipline"],
                    lesson_type=assignment["lesson_type"],
                )
                draft = find_draft(
                    drafts,
                    teacher=teacher,
                    discipline=assignment["discipline"],
                    lesson_type=assignment["lesson_type"],
                )
                source = draft if draft and draft.get("time_saved") else saved
                source_grid = (source or {}).get("grid")
                source_branch = normalize_campus(
                    (source or {}).get("branch") or (source or {}).get("campus") or DEFAULT_CAMPUS
                )
                source_reason = (
                    (source or {}).get("cannot_reason")
                    or (source or {}).get("blocked_reason")
                    or ""
                )
                if (
                    not source
                    or source_branch != branch
                    or not same_grid(source_grid, current_grid_for_save, pair_count)
                    or source_reason.strip() != cannot_reason.strip()
                ):
                    missing_sections.append({
                        "Дисциплина": assignment["discipline"],
                        "Тип": assignment["lesson_type"],
                        "Не сохранено": "актуальная сетка времени",
                    })

            for assignment in assignments_list:
                saved = find_entry(
                    saved_entries,
                    teacher=teacher,
                    discipline=assignment["discipline"],
                    lesson_type=assignment["lesson_type"],
                )
                draft = find_draft(
                    drafts,
                    teacher=teacher,
                    discipline=assignment["discipline"],
                    lesson_type=assignment["lesson_type"],
                )
                saved_room = bool(saved) or bool(draft and draft.get("room_saved"))
                saved_time = bool(saved) or bool(draft and draft.get("time_saved"))
                time_grid = (
                    (draft or {}).get("grid")
                    if draft and draft.get("time_saved")
                    else (saved or {}).get("grid")
                ) or empty_grid()
                cannot_reason = (
                    (draft or {}).get("cannot_reason")
                    if draft and draft.get("time_saved")
                    else (saved or {}).get("cannot_reason") or (saved or {}).get("blocked_reason")
                ) or ""
                missing = []
                if not saved_room:
                    missing.append("аудитория")
                if not saved_time:
                    missing.append("время")
                if missing:
                    missing_sections.append({
                        "Дисциплина": assignment["discipline"],
                        "Тип": assignment["lesson_type"],
                        "Не сохранено": ", ".join(missing),
                    })
                item_groups = (
                    (draft or {}).get("groups")
                    or (saved or {}).get("groups")
                    or assignment.get("groups")
                    or []
                )
                if not item_groups:
                    missing_groups.append(assignment_label(assignment))

            if missing_sections or missing_groups:
                if missing_sections:
                    st.error(
                        "Сначала сохраните аудиторию и время для всех дисциплин "
                        "кнопками в соответствующих разделах."
                    )
                    st.dataframe(missing_sections, hide_index=True, use_container_width=True)
                if missing_groups:
                    st.error("Не указаны группы: " + "; ".join(missing_groups))
            else:
                updated = list(saved_entries)
                for assignment in assignments_list:
                    saved = find_entry(
                        updated,
                        teacher=teacher,
                        discipline=assignment["discipline"],
                        lesson_type=assignment["lesson_type"],
                    ) or {}
                    draft = find_draft(
                        drafts,
                        teacher=teacher,
                        discipline=assignment["discipline"],
                        lesson_type=assignment["lesson_type"],
                    ) or {}
                    room_values = (
                        draft.get("room")
                        if draft.get("room_saved")
                        else saved
                    )
                    time_grid = (
                        draft.get("grid")
                        if draft.get("time_saved")
                        else saved.get("grid")
                    )
                    time_source = draft if draft.get("time_saved") else saved
                    item_groups = (
                        draft.get("groups")
                        or saved.get("groups")
                        or assignment.get("groups")
                        or []
                    )
                    updated = upsert_entry(updated, {
                        "teacher": teacher,
                        "discipline": assignment["discipline"],
                        "lesson_type": assignment["lesson_type"],
                        "groups": item_groups,
                        "fixed_room": room_values.get("fixed_room"),
                        "room_campus": room_values.get("room_campus") or "Без разницы",
                        "room_type": room_values.get("room_type") or "без разницы",
                        "capacity": room_values.get("capacity"),
                        "equipment": list(room_values.get("equipment") or []),
                        "grid": time_grid or empty_grid(),
                        "branch": time_source.get("branch") or time_source.get("campus") or DEFAULT_CAMPUS,
                        "cannot_reason": time_source.get("cannot_reason") or time_source.get("blocked_reason") or "",
                        "notes": draft.get("notes") or saved.get("notes") or "",
                    })
                    catalog = ensure_discipline(catalog, assignment["discipline"])
                    catalog = ensure_groups(catalog, item_groups)

                _set_entries(updated)
                catalog = upsert_teacher(catalog, name=teacher, assignments=assignments_list)
                _set_catalog(catalog)
                _save_catalog_with_indicator(catalog)
                _set_drafts(delete_drafts_for_teacher(drafts, teacher))
                st.session_state["wish_is_edit"] = len(selected_assignments) == 1
                st.session_state["wish_final_save_notice"] = (
                    f"Полная анкета сохранена для {len(assignments_list)} дисциплин и типов занятий."
                )

    final_save_notice = st.session_state.pop("wish_final_save_notice", None)
    if final_save_notice:
        st.success(final_save_notice)

    if len(selected_assignments) == 1 and st.session_state.get("wish_is_edit") and c_del.button(
        "Удалить эту анкету",
        use_container_width=True,
    ):
        updated = delete_entry(
            _entries(),
            teacher=teacher,
            discipline=discipline,
            lesson_type=lesson_type,
        )
        _set_entries(updated)
        st.session_state["wish_context"] = ""
        st.session_state["wish_is_edit"] = False
        st.session_state["wish_grid"] = empty_grid(pairs=pairs)
        st.session_state["wish_defaults"] = {}
        st.session_state["wish_form_key"] = form_key + 1
        _set_notice("wish_admin_notice", "Анкета удалена.", "warning")
        st.rerun()


def render_all_wishes_page() -> None:
    _init_state()
    st.title("Все анкеты преподавателей")
    st.caption("Просмотр сохранённых пожеланий и выгрузка Excel для программы.")
    _render_notice("wish_admin_notice")

    entries = _entries()
    st.subheader(f"Всего сохранённых анкет: {len(entries)}")
    if not entries:
        st.info("Сохранённых анкет пока нет. Их заполняют на вкладке «Заполнить пожелания».")
        return

    teachers = sorted({item["teacher"] for item in entries}, key=str.casefold)
    selected_teachers = st.multiselect(
        "Фильтр по преподавателям",
        options=teachers,
        default=[],
        format_func=display_teacher_name,
    )
    filtered = (
        [item for item in entries if item["teacher"] in selected_teachers]
        if selected_teachers
        else entries
    )
    if selected_teachers:
        st.caption(f"Показано: {len(filtered)} из {len(entries)}")

    st.dataframe(
        _display_teacher_names(entries_summary(filtered)),
        hide_index=True,
        use_container_width=True,
    )

    if selected_teachers:
        with st.spinner("Формируем Excel для выбранных анкет…", show_time=True):
            xlsx_bytes = export_wishes_xlsx(filtered)
    else:
        with st.spinner("Загружаем актуальный Excel…", show_time=True):
            xlsx_bytes = get_current_xlsx_bytes()
    if xlsx_bytes:
        st.download_button(
            "Скачать общий Excel для программы",
            data=xlsx_bytes,
            file_name="teacher_wishes.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            use_container_width=True,
        )
        st.caption(f"Актуальная копия также лежит в `{CURRENT_XLSX_PATH}`.")

    st.subheader("Подробности")
    labels = [
        f"{display_teacher_name(item['teacher'])} · {item['discipline']} · {item['lesson_type']}"
        for item in filtered
    ]
    if not labels:
        return
    chosen_label = st.selectbox("Открыть анкету", options=labels)
    chosen = filtered[labels.index(chosen_label)]
    st.write(
        f"**Группы:** {', '.join(chosen.get('groups') or []) or '—'}  \n"
        f"**Аудитория:** {chosen.get('fixed_room') or 'не закреплена'}  \n"
        f"**Вид:** {room_type_label(chosen.get('room_type'))}  \n"
        f"**Обновлено:** {chosen.get('updated_at') or '—'}"
    )
    st.write(f"**Филиал:** {chosen.get('branch') or 'Тургенева'}")
    if chosen.get("cannot_reason"):
        st.warning(f"Причина запрета для ручной проверки составителем: {chosen['cannot_reason']}")
    if chosen.get("notes"):
        st.info(f"Заметка: {chosen['notes']}")
    chosen_pairs = pairs_for_campus(chosen.get("branch") or chosen.get("campus"))
    st.dataframe(
        editor_rows_from_grid(
            chosen.get("grid") or empty_grid(pairs=chosen_pairs),
            pairs=chosen_pairs,
        ),
        hide_index=True,
        use_container_width=True,
    )

    e1, e2 = st.columns(2)
    if e1.button("Редактировать эту анкету", type="primary", use_container_width=True):
        st.session_state["nav_page"] = "Заполнить пожелания"
        st.session_state["wish_teacher_select"] = chosen["teacher"]
        st.session_state["wish_edit_request"] = {
            "teacher": chosen["teacher"],
            "discipline": chosen["discipline"],
            "lesson_type": chosen["lesson_type"],
            "groups": list(chosen.get("groups") or []),
            "campus": chosen.get("branch") or chosen.get("campus") or DEFAULT_CAMPUS,
        }
        st.session_state["wish_context"] = ""  # принудительно перезагрузить форму
        st.rerun()
    if e2.button("Удалить эту анкету", use_container_width=True):
        updated = delete_entry(
            entries,
            teacher=chosen["teacher"],
            discipline=chosen["discipline"],
            lesson_type=chosen["lesson_type"],
        )
        _set_entries(updated)
        _set_notice("wish_admin_notice", "Анкета удалена.", "warning")
        st.rerun()


def render_catalog_page() -> None:
    _init_state()
    st.title("Каталог преподавателей и предметов")
    st.caption(
        "Список для выпадающих полей анкеты. Можно обновить из Excel нагрузки "
        "или править вручную."
    )
    _render_notice("catalog_notice")

    catalog = _catalog()
    st.write(
        f"Сейчас: **{len(catalog.get('teachers') or [])}** преподавателей, "
        f"**{len(catalog.get('disciplines') or [])}** дисциплин, "
        f"**{len(catalog.get('groups') or [])}** групп, "
        f"**{len(catalog.get('rooms') or [])}** аудиторий."
    )

    with st.expander("Обновить из Excel", expanded=False):
        courses_file = st.file_uploader(
            "Нагрузка (table.xlsx)",
            type=["xlsx"],
            key="catalog_courses",
        )
        desires_file = st.file_uploader(
            "Старая анкета (table3.xlsx), опционально",
            type=["xlsx"],
            key="catalog_desires",
        )
        rooms_file = st.file_uploader(
            "Справочник аудиторий (rooms.xlsx), опционально",
            type=["xlsx"],
            key="catalog_rooms",
        )
        merge = st.checkbox("Объединить с текущим каталогом", value=True)
        if st.button("Собрать каталог из файлов", type="primary"):
            if courses_file is None and desires_file is None:
                st.error("Загрузите хотя бы нагрузку или анкету.")
            else:
                tmp = ROOT / "runs" / "_catalog_import"
                tmp.mkdir(parents=True, exist_ok=True)
                courses_path = desires_path = rooms_path = None
                if courses_file is not None:
                    courses_path = tmp / "table.xlsx"
                    courses_path.write_bytes(courses_file.getvalue())
                if desires_file is not None:
                    desires_path = tmp / "table3.xlsx"
                    desires_path.write_bytes(desires_file.getvalue())
                if rooms_file is not None:
                    rooms_path = tmp / "rooms.xlsx"
                    rooms_path.write_bytes(rooms_file.getvalue())
                with st.spinner("Читаем Excel и собираем каталог…", show_time=True):
                    built = build_catalog_from_excels(
                        courses_path=courses_path,
                        desires_path=desires_path,
                        rooms_path=rooms_path,
                    )
                if merge:
                    built = _merge_catalogs(catalog, built)
                _set_catalog(built)
                with st.spinner("Сохраняем каталог…", show_time=True):
                    save_catalog(built)
                _set_notice(
                    "catalog_notice",
                    f"Каталог сохранён: {len(built['teachers'])} преподавателей.",
                )
                st.rerun()

    st.subheader("Редактировать преподавателя")
    names = teacher_names(catalog)
    mode = st.radio(
        "Действие",
        options=["Изменить существующего", "Добавить нового"],
        horizontal=True,
    )
    if mode == "Добавить нового":
        new_name = st.text_input("ФИО (Фамилия И.О.)", placeholder="Иванов И.И.")
        selected_name = new_name.strip()
        current_assignments: list[dict[str, Any]] = []
    else:
        if not names:
            st.info("Пока нет преподавателей — добавьте нового или загрузите Excel.")
            selected_name = ""
            current_assignments = []
        else:
            selected_name = st.selectbox(
                "Преподаватель",
                options=names,
                key="edit_teacher",
                format_func=display_teacher_name,
            )
            current_assignments = list(
                (teacher_entry(catalog, selected_name) or {}).get("assignments") or []
            )

    if selected_name:
        rows = [
            {
                "Дисциплина": item.get("discipline", ""),
                "Тип": item.get("lesson_type", "лекция"),
                "Группы": ", ".join(item.get("groups") or []),
            }
            for item in current_assignments
        ] or [{"Дисциплина": "", "Тип": "лекция", "Группы": ""}]

        edited = st.data_editor(
            pd.DataFrame(rows),
            num_rows="dynamic",
            hide_index=True,
            use_container_width=True,
            column_config={
                "Дисциплина": st.column_config.TextColumn("Дисциплина", required=False),
                "Тип": st.column_config.SelectboxColumn(
                    "Тип",
                    options=LESSON_TYPES,
                    required=True,
                ),
                "Группы": st.column_config.TextColumn(
                    "Группы",
                    help="Через запятую",
                ),
            },
            key="edit_assignments",
        )

        c1, c2, c3 = st.columns(3)
        if c1.button("Сохранить преподавателя", type="primary", use_container_width=True):
            assignments = []
            for row in edited.to_dict("records"):
                disc = str(row.get("Дисциплина") or "").strip()
                if not disc:
                    continue
                lesson_type = normalize_lesson_type(row.get("Тип")) or "лекция"
                groups = split_groups(row.get("Группы"))
                assignments.append(
                    {
                        "discipline": disc,
                        "lesson_type": lesson_type,
                        "groups": groups,
                    }
                )
            catalog = upsert_teacher(
                catalog, name=selected_name, assignments=assignments
            )
            for item in assignments:
                catalog = ensure_discipline(catalog, item["discipline"])
                catalog = ensure_groups(catalog, item["groups"])
            _set_catalog(catalog)
            path = _save_catalog_with_indicator(catalog)
            _set_notice("catalog_notice", f"Изменения каталога сохранены ({path}).")
            st.rerun()

        if mode == "Изменить существующего" and c2.button(
            "Удалить преподавателя",
            use_container_width=True,
        ):
            catalog = delete_teacher(catalog, selected_name)
            _set_catalog(catalog)
            _save_catalog_with_indicator(catalog)
            _set_notice("catalog_notice", f"Преподаватель удалён: {selected_name}.", "warning")
            st.rerun()

        if c3.button("Сбросить к встроенному каталогу", use_container_width=True):
            if DEFAULT_CATALOG_PATH.exists():
                with st.spinner("Загружаем встроенный каталог…", show_time=True):
                    built = load_catalog(DEFAULT_CATALOG_PATH)
                _set_catalog(built)
                if USER_CATALOG_PATH.exists():
                    USER_CATALOG_PATH.unlink()
                _set_notice("catalog_notice", "Каталог восстановлен из данных проекта.")
                st.rerun()
            else:
                st.error("Встроенный каталог не найден.")

    with st.expander("Все дисциплины / группы", expanded=False):
        st.multiselect(
            "Дисциплины в каталоге",
            options=catalog.get("disciplines") or [],
            default=catalog.get("disciplines") or [],
            disabled=True,
        )
        new_disc = st.text_input("Добавить дисциплину в общий список")
        if st.button("Добавить дисциплину") and new_disc.strip():
            catalog = ensure_discipline(catalog, new_disc.strip())
            _set_catalog(catalog)
            _save_catalog_with_indicator(catalog)
            _set_notice("catalog_notice", f"Дисциплина добавлена: {new_disc.strip()}.")
            st.rerun()
        new_group = st.text_input("Добавить группу в общий список")
        if st.button("Добавить группу") and new_group.strip():
            added_groups = split_groups(new_group)
            catalog = ensure_groups(catalog, added_groups)
            _set_catalog(catalog)
            _save_catalog_with_indicator(catalog)
            _set_notice(
                "catalog_notice",
                f"Группы добавлены: {', '.join(added_groups)}.",
            )
            st.rerun()


def _merge_catalogs(base: dict[str, Any], incoming: dict[str, Any]) -> dict[str, Any]:
    merged = {
        "version": 1,
        "teachers": [],
        "disciplines": sorted(
            set(base.get("disciplines") or []) | set(incoming.get("disciplines") or []),
            key=str.casefold,
        ),
        "groups": sorted(
            set(base.get("groups") or []) | set(incoming.get("groups") or []),
            key=str.casefold,
        ),
        "rooms": list({
            str(room.get("id") if isinstance(room, dict) else room): room
            for source in (base, incoming)
            for room in (source.get("rooms") or [])
        }.values()),
        "lesson_types": list(LESSON_TYPES),
        "room_types": list(ROOM_TYPES),
        "days": list(DAYS),
        "pairs": list(PAIRS),
        "equipment": list(EQUIPMENT),
    }
    by_name: dict[str, dict[str, Any]] = {}
    for source in (base, incoming):
        for teacher in source.get("teachers") or []:
            name = teacher["name"]
            current = by_name.setdefault(name, {"name": name, "assignments": []})
            index = {
                (item["discipline"], item["lesson_type"]): item
                for item in current["assignments"]
            }
            for item in teacher.get("assignments") or []:
                key = (item["discipline"], item["lesson_type"])
                if key in index:
                    index[key]["groups"] = sorted(
                        set(index[key].get("groups") or [])
                        | set(item.get("groups") or []),
                        key=str.casefold,
                    )
                else:
                    index[key] = {
                        "discipline": item["discipline"],
                        "lesson_type": item["lesson_type"],
                        "groups": list(item.get("groups") or []),
                    }
            current["assignments"] = sorted(
                index.values(),
                key=lambda value: (
                    value["discipline"].casefold(),
                    value["lesson_type"],
                ),
            )
    merged["teachers"] = sorted(by_name.values(), key=lambda item: item["name"].casefold())
    return merged
