"""Streamlit UI: просмотр сетки, предупреждения и ручная доводка расписания."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import streamlit as st

from app.report_present import build_presentation
from app.schedule_board import (
    DAYS,
    DEFAULT_SLOT_INDEXES,
    change_room,
    clone_result,
    conflict_map,
    conflict_reasons,
    filter_options,
    filter_schedule,
    filters_active,
    find_lesson,
    free_rooms,
    grid_cells,
    lesson_card_label,
    load_source_data,
    move_lesson,
    persist_edited_result,
    place_unplaced,
    replace_schedule,
    resolve_time_slots,
    teacher_ids_of,
)


def _run_id(outcome: dict[str, Any]) -> str:
    meta = outcome.get("meta") or {}
    return str(meta.get("run_id") or outcome.get("run_dir") or outcome.get("result_path") or "")


def _ensure_board_state(outcome: dict[str, Any]) -> None:
    run_id = _run_id(outcome)
    if st.session_state.get("board_run_id") != run_id:
        result = clone_result(outcome.get("result") or {})
        st.session_state["board_run_id"] = run_id
        st.session_state["board_result"] = result
        st.session_state["board_baseline"] = clone_result(result)
        st.session_state["board_selected_id"] = None
        st.session_state["board_highlight_ids"] = []
        st.session_state["board_mode"] = "idle"
        st.session_state["board_pending_unplaced"] = None
        st.session_state["board_target_day"] = None
        st.session_state["board_target_slot"] = None
        st.session_state.pop("board_filter_group", None)
        st.session_state.pop("board_filter_teacher", None)
        st.session_state.pop("board_filter_room", None)
        st.session_state.pop("board_filter_day", None)


def _sync_outcome(outcome: dict[str, Any], result: dict[str, Any]) -> None:
    st.session_state["board_result"] = result
    outcome["result"] = result
    st.session_state["last_run"] = outcome


def _source_and_slots(outcome: dict[str, Any], result: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    data_path = outcome.get("data_path") or (outcome.get("meta") or {}).get("paths", {}).get("data_json")
    source = load_source_data(data_path)
    slots = resolve_time_slots(source, result.get("schedule") or [])
    return source, slots


def _select_lesson(instance_id: str) -> None:
    st.session_state["board_selected_id"] = instance_id
    st.session_state["board_highlight_ids"] = [instance_id]
    st.session_state["board_mode"] = "move"
    st.session_state["board_pending_unplaced"] = None
    st.session_state["board_target_day"] = None
    st.session_state["board_target_slot"] = None


def _set_target_cell(day: str, slot_index: int) -> None:
    st.session_state["board_target_day"] = day
    st.session_state["board_target_slot"] = slot_index


def render_schedule_board(outcome: dict[str, Any]) -> None:
    _ensure_board_state(outcome)
    result = st.session_state["board_result"]
    schedule = list(result.get("schedule") or [])
    source, time_slots = _source_and_slots(outcome, result)
    rooms = list(source.get("rooms") or [])
    options = filter_options(schedule)

    st.divider()
    st.subheader("Дособрать на сайте")
    st.caption(
        "Выберите фильтр, кликните занятие, затем ячейку дня/пары для переноса. "
        "Конфликты преподавателя, группы и аудитории подсвечиваются. "
        "Солвер при правках не перезапускается."
    )

    f1, f2, f3, f4 = st.columns(4)
    group_id = f1.selectbox(
        "Группа",
        options=[""] + options["groups"],
        format_func=lambda value: value or "—",
        key="board_filter_group",
    )
    teacher_id = f2.selectbox(
        "Преподаватель",
        options=[""] + options["teachers"],
        format_func=lambda value: value or "—",
        key="board_filter_teacher",
    )
    room_id = f3.selectbox(
        "Аудитория",
        options=[""] + options["rooms"],
        format_func=lambda value: value or "—",
        key="board_filter_room",
    )
    day_filter = f4.selectbox(
        "День",
        options=[""] + options["days"],
        format_func=lambda value: value or "—",
        key="board_filter_day",
    )

    active = filters_active(
        group_id=group_id or None,
        teacher_id=teacher_id or None,
        room_id=room_id or None,
        day=day_filter or None,
    )
    if not active:
        st.info("Выберите хотя бы один фильтр — иначе сетка из тысяч карточек нечитаема.")
        filtered: list[dict[str, Any]] = []
    else:
        filtered = filter_schedule(
            schedule,
            group_id=group_id or None,
            teacher_id=teacher_id or None,
            room_id=room_id or None,
            day=day_filter or None,
        )
        st.caption(f"Показано занятий: {len(filtered)} из {len(schedule)}")

    selected_id = st.session_state.get("board_selected_id")
    highlight_ids = set(st.session_state.get("board_highlight_ids") or [])
    mode = st.session_state.get("board_mode") or "idle"
    target_day = st.session_state.get("board_target_day")
    target_slot = st.session_state.get("board_target_slot")

    selected = find_lesson(schedule, selected_id) if selected_id else None
    conflict_targets = list(filtered)
    if selected and all(str(row.get("instance_id")) != selected_id for row in conflict_targets):
        conflict_targets.append(selected)
    conflicts = conflict_map(schedule, only=conflict_targets) if conflict_targets else {}

    if selected:
        reasons = conflicts.get(str(selected.get("instance_id") or ""), [])
        if not reasons:
            reasons = conflict_reasons(schedule, selected)
        box = st.container(border=True)
        box.markdown(
            f"**Выбрано:** {selected.get('course_name') or selected.get('instance_id')} · "
            f"{selected.get('day')} · пара {selected.get('slot_index')} · "
            f"ауд. {selected.get('room_id') or '—'}"
        )
        if reasons:
            box.error("Конфликт: " + "; ".join(reasons))
        else:
            box.caption("Конфликтов по преподавателю / группе / аудитории нет.")

        day = str(selected.get("day") or "")
        slot_index = int(selected.get("slot_index") or 0)
        free = free_rooms(
            rooms,
            schedule,
            day=day,
            slot_index=slot_index,
            exclude_instance_id=str(selected.get("instance_id") or ""),
            weeks=list(selected.get("weeks") or []),
            min_capacity=int(selected.get("students_needed") or 0) or None,
        )
        current_room = str(selected.get("room_id") or "")
        room_choices = [current_room] + [item for item in free if item != current_room] if current_room else free
        if not room_choices and current_room:
            room_choices = [current_room]
        r1, r2, r3 = box.columns([2, 1, 1])
        new_room = r1.selectbox(
            "Аудитория в текущем слоте",
            options=room_choices or [""],
            index=0,
            key=f"board_room_{selected.get('instance_id')}",
        )
        if r2.button("Сменить аудиторию", use_container_width=True, disabled=not new_room or new_room == current_room):
            new_schedule = change_room(schedule, str(selected.get("instance_id")), new_room)
            _sync_outcome(outcome, replace_schedule(result, new_schedule))
            st.rerun()
        if r3.button("Снять выбор", use_container_width=True):
            st.session_state["board_selected_id"] = None
            st.session_state["board_mode"] = "idle"
            st.session_state["board_highlight_ids"] = []
            st.rerun()
        if mode == "move":
            box.info("Кликните «Сюда» в нужной ячейке сетки, чтобы перенести занятие.")
    elif mode == "place":
        st.info("Выбрано непоставленное занятие — кликните «Сюда» в ячейке, затем укажите аудиторию.")

    if active:
        slot_times = {
            int(slot.get("slot_index") or 0): str(slot.get("time") or "")
            for slot in time_slots
            if slot.get("slot_index")
        }
        cells = grid_cells(filtered)
        days_to_show = [day_filter] if day_filter else DAYS
        header = st.columns([0.7] + [1] * len(days_to_show))
        header[0].markdown("**Пара**")
        for idx, day in enumerate(days_to_show):
            header[idx + 1].markdown(f"**{day}**")

        for slot_index in DEFAULT_SLOT_INDEXES:
            if day_filter and not any(cells.get((day_filter, slot_index))):
                # still show empty slots for placement
                pass
            time_label = slot_times.get(slot_index) or ""
            row = st.columns([0.7] + [1] * len(days_to_show))
            row[0].markdown(f"**{slot_index}**<br/><span style='font-size:0.8em'>{time_label}</span>", unsafe_allow_html=True)
            for col_i, day in enumerate(days_to_show):
                cell = row[col_i + 1].container(border=True)
                lessons = cells.get((day, slot_index)) or []
                is_target = target_day == day and target_slot == slot_index
                if mode in {"move", "place"}:
                    label = "✓ Сюда" if is_target else "Сюда"
                    if cell.button(label, key=f"board_target_{day}_{slot_index}", use_container_width=True):
                        _set_target_cell(day, slot_index)
                        if mode == "move" and selected_id:
                            new_schedule = move_lesson(
                                schedule,
                                selected_id,
                                day=day,
                                slot_index=slot_index,
                                time_slots=time_slots,
                            )
                            _sync_outcome(outcome, replace_schedule(result, new_schedule))
                            st.session_state["board_mode"] = "idle"
                            st.session_state["board_target_day"] = day
                            st.session_state["board_target_slot"] = slot_index
                            st.rerun()
                        st.rerun()
                if not lessons:
                    cell.caption("—")
                    continue
                for lesson in lessons:
                    instance_id = str(lesson.get("instance_id") or "")
                    reasons = conflicts.get(instance_id) or []
                    selected_mark = "● " if instance_id == selected_id else ""
                    highlight = instance_id in highlight_ids
                    title = lesson_card_label(lesson).replace("\n", " · ")
                    if reasons:
                        cell.error(f"{selected_mark}{title}\n⚠ {'; '.join(reasons)}")
                    elif highlight:
                        cell.warning(f"{selected_mark}{title}")
                    else:
                        cell.write(f"{selected_mark}{title}")
                    if cell.button("Выбрать", key=f"board_pick_{instance_id}_{slot_index}", use_container_width=True):
                        _select_lesson(instance_id)
                        st.rerun()

    # Place unplaced after choosing a target cell
    pending = st.session_state.get("board_pending_unplaced")
    if mode == "place" and pending and target_day and target_slot:
        needed = int(pending.get("students_needed") or 0) or None
        free = free_rooms(
            rooms,
            schedule,
            day=str(target_day),
            slot_index=int(target_slot),
            min_capacity=needed,
        )
        place_box = st.container(border=True)
        place_box.markdown(
            f"**Поставить** «{pending.get('name') or pending.get('course_id')}» "
            f"в {target_day}, пару {target_slot}"
        )
        chosen_room = place_box.selectbox(
            "Свободная аудитория",
            options=free or [""],
            key="board_place_room",
        )
        if place_box.button("Поставить в сетку", type="primary", disabled=not chosen_room):
            try:
                new_result = place_unplaced(
                    result,
                    pending,
                    day=str(target_day),
                    slot_index=int(target_slot),
                    room_id=chosen_room,
                    source_data=source,
                    time_slots=time_slots,
                )
            except ValueError as exc:
                st.error(str(exc))
            else:
                _sync_outcome(outcome, new_result)
                st.session_state["board_mode"] = "idle"
                st.session_state["board_pending_unplaced"] = None
                st.session_state["board_selected_id"] = None
                st.rerun()

    presentation = build_presentation(result)
    unplaced_raw = list((result.get("warning_groups") or {}).get("unplaced") or result.get("unplaced") or [])
    with st.expander(f"Непоставленные ({len(unplaced_raw)})", expanded=False):
        if not unplaced_raw:
            st.caption("Все занятия из текущего результата стоят в сетке.")
        else:
            for idx, item in enumerate(unplaced_raw[:80]):
                title = item.get("name") or item.get("course_id") or "Занятие"
                groups = ", ".join(str(g) for g in (item.get("group_ids") or [])[:4])
                cols = st.columns([4, 1])
                cols[0].write(f"{title} · {groups}")
                if cols[1].button("Поставить", key=f"board_unplaced_{idx}", use_container_width=True):
                    st.session_state["board_pending_unplaced"] = item
                    st.session_state["board_mode"] = "place"
                    st.session_state["board_selected_id"] = None
                    st.session_state["board_target_day"] = None
                    st.session_state["board_target_slot"] = None
                    st.rerun()
            if len(unplaced_raw) > 80:
                st.caption(f"Показаны первые 80 из {len(unplaced_raw)}.")

    with st.expander("Предупреждения на сетке", expanded=False):
        remark_rows = presentation.get("remark_rows") or []
        if not remark_rows:
            st.caption("Мягких замечаний нет.")
        else:
            for idx, row in enumerate(remark_rows[:100]):
                entity_ids = list(row.get("entity_ids") or [])
                cols = st.columns([5, 1])
                cols[0].write(f"{row.get('category_title')}: {row.get('lesson')} — {row.get('text')}")
                if entity_ids and cols[1].button("Найти", key=f"board_warn_{idx}", use_container_width=True):
                    st.session_state["board_highlight_ids"] = entity_ids
                    st.session_state["board_selected_id"] = entity_ids[0]
                    lesson = find_lesson(schedule, entity_ids[0])
                    if lesson:
                        st.session_state["board_filter_day"] = str(lesson.get("day") or "")
                        teachers = [t for t in teacher_ids_of(lesson) if not t.startswith("UNKNOWN:")]
                        if teachers:
                            st.session_state["board_filter_teacher"] = teachers[0]
                        elif lesson.get("group_ids"):
                            st.session_state["board_filter_group"] = str(lesson["group_ids"][0])
                    st.rerun()
            if len(remark_rows) > 100:
                st.caption(f"Показаны первые 100 из {len(remark_rows)}.")

    a1, a2, a3 = st.columns(3)
    dirty = st.session_state.get("board_result") != st.session_state.get("board_baseline")
    if a1.button("Сохранить правки в прогон", type="primary", use_container_width=True, disabled=not dirty):
        paths = persist_edited_result(
            result=result,
            result_path=outcome["result_path"],
            schedule_path=outcome["schedule_path"],
            source_data=source,
            data_path=outcome.get("data_path"),
        )
        _sync_outcome(outcome, result)
        st.session_state["board_baseline"] = clone_result(result)
        meta = dict(outcome.get("meta") or {})
        meta["lessons"] = len(result.get("schedule") or [])
        groups = result.get("warning_groups") or {}
        meta["unplaced"] = len(groups.get("unplaced") or result.get("unplaced") or [])
        meta["warnings"] = len(result.get("warnings") or [])
        outcome["meta"] = meta
        st.session_state["last_run"] = outcome
        st.session_state["schedule_notice"] = (
            f"Правки сохранены: {paths['schedule_xlsx'].name} и {paths['result_json'].name}"
        )
        st.rerun()

    if a2.button("Сбросить к результату солвера", use_container_width=True, disabled=not dirty):
        baseline = clone_result(st.session_state["board_baseline"])
        _sync_outcome(outcome, baseline)
        st.session_state["board_selected_id"] = None
        st.session_state["board_mode"] = "idle"
        st.session_state["board_highlight_ids"] = []
        st.rerun()

    if dirty:
        a3.warning("Есть несохранённые правки")
    else:
        a3.caption("Правки совпадают с сохранённым результатом")

    schedule_path = Path(outcome["schedule_path"])
    result_path = Path(outcome["result_path"])
    if schedule_path.exists() or result_path.exists():
        st.caption("После сохранения кнопки «Скачать результат» выше отдают обновлённые файлы.")
