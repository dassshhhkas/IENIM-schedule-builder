"""Страницы Streamlit: заполнение пожеланий и редактирование каталога."""

from __future__ import annotations

from typing import Any

import pandas as pd
import streamlit as st

from app.wishes_catalog import (
    CAMPUSES,
    DAYS,
    DEFAULT_CAMPUS,
    DEFAULT_CATALOG_PATH,
    EQUIPMENT,
    LESSON_TYPES,
    PAIRS,
    ROOM_TYPES,
    ROOT,
    SLOT_BLOCKED,
    SLOT_DISPLAY_OPTIONS,
    SLOT_EMPTY,
    USER_CATALOG_PATH,
    assignment_label,
    build_catalog_from_excels,
    delete_teacher,
    ensure_discipline,
    ensure_groups,
    load_catalog,
    normalize_campus,
    normalize_lesson_type,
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
    delete_entry,
    entries_summary,
    find_entry,
    get_current_xlsx_bytes,
    load_entries,
    save_entries,
    upsert_entry,
)


def _init_state() -> None:
    if "wishes_catalog" not in st.session_state:
        st.session_state["wishes_catalog"] = load_catalog()
    if "wish_entries" not in st.session_state:
        st.session_state["wish_entries"] = load_entries()
    if "wish_grid" not in st.session_state:
        st.session_state["wish_grid"] = empty_grid()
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


def _entries() -> list[dict[str, Any]]:
    return st.session_state["wish_entries"]


def _set_entries(entries: list[dict[str, Any]]) -> None:
    st.session_state["wish_entries"] = entries
    save_entries(entries)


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


def _target_entry_draft(
    *,
    teacher: str,
    target: dict[str, Any],
    existing: dict[str, Any] | None,
    grid: dict[str, dict[int, str]],
    campus: str,
    blocked_reason: str,
) -> dict[str, Any]:
    """Черновик для другой дисциплины: меняем только время, корпус и причину."""
    existing = existing or {}
    return {
        "teacher": teacher,
        "discipline": target.get("discipline") or existing.get("discipline") or "",
        "lesson_type": target.get("lesson_type") or existing.get("lesson_type") or "",
        "groups": list(existing.get("groups") or target.get("groups") or []),
        "fixed_room": existing.get("fixed_room") or None,
        "room_type": existing.get("room_type") or "без разницы",
        "capacity": existing.get("capacity"),
        "equipment": list(existing.get("equipment") or []),
        "campus": campus,
        "grid": grid,
        "blocked_reason": blocked_reason,
        "notes": existing.get("notes") or "",
    }


def _load_context_into_form(
    *,
    teacher: str,
    discipline: str,
    lesson_type: str,
    default_groups: list[str],
) -> None:
    context = f"{teacher}|{discipline}|{lesson_type}"
    if st.session_state.get("wish_context") == context:
        return
    saved = find_entry(
        _entries(),
        teacher=teacher,
        discipline=discipline,
        lesson_type=lesson_type,
    )
    if saved:
        st.session_state["wish_grid"] = {
            day: dict(pairs) for day, pairs in (saved.get("grid") or empty_grid()).items()
        }
        st.session_state["wish_defaults"] = {
            "groups": list(saved.get("groups") or default_groups),
            "fixed_room": saved.get("fixed_room") or "",
            "room_type": saved.get("room_type") or "без разницы",
            "capacity": int(saved.get("capacity") or 0),
            "equipment": _equipment_labels_from_codes(list(saved.get("equipment") or [])),
            "campus": normalize_campus(saved.get("campus")),
            "blocked_reason": saved.get("blocked_reason") or "",
            "notes": saved.get("notes") or "",
        }
        st.session_state["wish_is_edit"] = True
    else:
        st.session_state["wish_grid"] = empty_grid()
        st.session_state["wish_defaults"] = {
            "groups": list(default_groups),
            "fixed_room": "",
            "room_type": "без разницы",
            "capacity": 0,
            "equipment": [],
            "campus": DEFAULT_CAMPUS,
            "blocked_reason": "",
            "notes": "",
        }
        st.session_state["wish_is_edit"] = False
    st.session_state["wish_context"] = context
    st.session_state["wish_form_key"] = int(st.session_state.get("wish_form_key") or 0) + 1
    st.rerun()


def render_wishes_page() -> None:
    _init_state()
    st.title("Пожелания преподавателей")
    st.caption(
        "Выберите себя и дисциплину. Если пожелания уже сохраняли — форма откроется "
        "с прошлыми ответами, их можно поправить и сохранить снова."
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
    teacher = st.selectbox("Преподаватель", options=names, key="wish_teacher_select")
    entry = teacher_entry(catalog, teacher) or {"name": teacher, "assignments": []}
    assignments = entry.get("assignments") or []

    teacher_saved = [
        item for item in _entries() if item.get("teacher") == teacher
    ]
    if teacher_saved:
        st.success(
            f"У этого преподавателя уже сохранено анкет: **{len(teacher_saved)}**. "
            "Выберите ту же дисциплину — откроется для правки."
        )
        with st.expander("Сохранённые строки этого преподавателя", expanded=False):
            st.dataframe(
                entries_summary(teacher_saved),
                hide_index=True,
                use_container_width=True,
            )

    form_key = st.session_state["wish_form_key"]
    assignment_options = [
        assignment_label(item) for item in assignments
    ] + ["Другое / ввести вручную"]

    if st.session_state.get("wish_teacher_prev") != teacher:
        st.session_state["wish_teacher_prev"] = teacher
        current_assignment = st.session_state.get("wish_assignment_select")
        if current_assignment not in assignment_options:
            st.session_state["wish_assignment_select"] = assignment_options[0]
        st.session_state["wish_context"] = ""

    # если пришли с вкладки «Все анкеты» — выставить стабильные ключи выбора
    pending = st.session_state.pop("wish_edit_request", None)
    if pending and pending.get("teacher") == teacher:
        match_label = None
        for item in assignments:
            if (
                item["discipline"] == pending.get("discipline")
                and item["lesson_type"] == pending.get("lesson_type")
            ):
                match_label = assignment_label(item)
                break
        st.session_state["wish_assignment_select"] = (
            match_label or "Другое / ввести вручную"
        )
        if match_label is None:
            st.session_state["wish_manual_disc"] = pending.get("discipline") or ""
            st.session_state["wish_manual_type"] = pending.get("lesson_type") or "лекция"

    selected_assignment = st.selectbox(
        "Дисциплина и тип занятия",
        options=assignment_options,
        key="wish_assignment_select",
        help="Список собран из нагрузки и прошлой анкеты. Можно выбрать «Другое».",
    )

    if selected_assignment != "Другое / ввести вручную" and assignments:
        index = assignment_options.index(selected_assignment)
        chosen = assignments[index]
        discipline = chosen["discipline"]
        lesson_type = chosen["lesson_type"]
        default_groups = list(chosen.get("groups") or [])
        st.info(f"Выбрано: **{discipline}** · {lesson_type}")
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
        default_groups = list((pending or {}).get("groups") or [])

    if discipline and lesson_type:
        _load_context_into_form(
            teacher=teacher,
            discipline=discipline,
            lesson_type=lesson_type,
            default_groups=default_groups,
        )

    defaults = st.session_state.get("wish_defaults") or {}
    if st.session_state.get("wish_is_edit"):
        st.warning("Режим правки: ниже уже сохранённые ответы. Измените и нажмите «Сохранить».")

    group_options = catalog.get("groups") or []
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
    extra_groups = st.text_input(
        "Дополнительные группы (через запятую)",
        value="",
        key=f"wish_groups_extra_{form_key}",
    )
    groups = list(dict.fromkeys([*groups, *split_groups(extra_groups)]))

    with st.expander("Аудитория и оснащение", expanded=False):
        room_options = [""] + list(catalog.get("rooms") or [])
        fixed_default = defaults.get("fixed_room") or ""
        fixed_index = room_options.index(fixed_default) if fixed_default in room_options else 0
        fixed_room = st.selectbox(
            "Закреплённая аудитория",
            options=room_options,
            index=fixed_index,
            key=f"wish_room_{form_key}",
            help="Только если без конкретной аудитории никак",
        )
        room_type_default = defaults.get("room_type") or "без разницы"
        room_type = st.selectbox(
            "Вид аудитории",
            options=ROOM_TYPES,
            index=ROOM_TYPES.index(room_type_default)
            if room_type_default in ROOM_TYPES
            else ROOM_TYPES.index("без разницы"),
            key=f"wish_room_type_{form_key}",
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

    campus_default = normalize_campus(defaults.get("campus"))
    campus = st.selectbox(
        "Корпус",
        options=CAMPUSES,
        index=CAMPUSES.index(campus_default),
        key=f"wish_campus_{form_key}",
        help="Для Куйбышева доступно 6 пар, для Тургенева — 7.",
    )
    pairs = pairs_for_campus(campus)

    st.subheader("Когда нельзя / когда желательно")
    st.caption(
        "**✕** — не могу вести пару · **✓** — предпочтительное время · "
        "**—** — могу, но без предпочтения"
    )

    if st.button("Очистить сетку", key=f"grid_clear_{form_key}"):
        st.session_state["wish_grid"] = empty_grid(pairs=pairs)
        st.session_state["wish_grid_revision"] = (
            int(st.session_state.get("wish_grid_revision") or 0) + 1
        )
        st.rerun()

    grid_revision = int(st.session_state.get("wish_grid_revision") or 0)
    grid_df = pd.DataFrame(
        editor_rows_from_grid(st.session_state["wish_grid"], pairs=pairs)
    )
    edited = st.data_editor(
        grid_df,
        key=f"wish_grid_editor_{form_key}_{campus}_{grid_revision}",
        hide_index=True,
        use_container_width=True,
        disabled=["День"],
        column_config={
            "День": st.column_config.TextColumn("День", width="medium"),
            **{
                str(pair): st.column_config.SelectboxColumn(
                    f"{pair}",
                    options=SLOT_DISPLAY_OPTIONS,
                    required=True,
                    width="small",
                )
                for pair in pairs
            },
        },
    )
    visible_grid = grid_from_editor_rows(
        edited.to_dict("records"),
        pairs=pairs,
    )
    current_grid = {
        day: dict(st.session_state["wish_grid"].get(day) or {})
        for day in DAYS
    }
    for day in DAYS:
        for pair in pairs:
            current_grid.setdefault(day, {})[pair] = visible_grid[day][pair]
    st.session_state["wish_grid"] = current_grid
    form_grid = _visible_grid(current_grid, pairs)
    blocked_count = _blocked_count(form_grid, pairs)

    blocked_reason = ""
    if blocked_count:
        blocked_reason = st.text_area(
            "Причина, по которой вы не можете вести пары в отмеченное время (обязательно)",
            value=str(defaults.get("blocked_reason") or ""),
            key=f"wish_blocked_reason_{form_key}",
            placeholder="Например: в это время работаю в другом корпусе / по состоянию здоровья",
        )

    notes = st.text_area(
        "Заметка для составителя (программа не читает)",
        value=str(defaults.get("notes") or ""),
        key=f"wish_notes_{form_key}",
        placeholder="Например: в остальное время — на усмотрение",
    )

    current_key = _assignment_key(discipline, lesson_type)
    other_assignments = [
        item
        for item in assignments
        if _assignment_key(item.get("discipline"), item.get("lesson_type")) != current_key
    ]
    apply_to_all = st.checkbox(
        "Применить это время ко всем дисциплинам преподавателя",
        key=f"wish_apply_all_{form_key}",
        disabled=not other_assignments,
        help="Сетка времени, корпус и причина запретов будут скопированы на другие дисциплины.",
    )
    selected_targets: list[dict[str, Any]] = []
    if other_assignments:
        if apply_to_all:
            selected_targets = list(other_assignments)
            st.caption(
                "Время будет применено ко всем дисциплинам преподавателя: "
                + ", ".join(
                    f"{item.get('discipline')} · {item.get('lesson_type')}"
                    for item in other_assignments
                )
            )
        else:
            target_labels = [assignment_label(item) for item in other_assignments]
            chosen_labels = st.multiselect(
                "Дополнительно применить к дисциплинам",
                options=target_labels,
                key=f"wish_apply_targets_{form_key}",
                help="Оставьте пустым, чтобы сохранить только текущую дисциплину.",
            )
            selected_targets = [
                item
                for label, item in zip(target_labels, other_assignments)
                if label in chosen_labels
            ]
    else:
        st.caption("У преподавателя нет других дисциплин для применения этой таблицы.")

    conflicts: list[dict[str, Any]] = []
    seen_target_keys: set[tuple[str, str]] = set()
    for item in selected_targets:
        target_key = _assignment_key(item.get("discipline"), item.get("lesson_type"))
        if target_key in seen_target_keys:
            continue
        seen_target_keys.add(target_key)
        saved = find_entry(
            _entries(),
            teacher=teacher,
            discipline=str(item.get("discipline") or ""),
            lesson_type=str(item.get("lesson_type") or ""),
        )
        if saved is not None:
            conflicts.append(saved)

    overwrite_confirmed = True
    if conflicts:
        conflict_lines = "\n".join(
            f"- {item['discipline']} · {item['lesson_type']}"
            for item in conflicts
        )
        st.warning(
            "Применение перезапишет время, корпус и причину запретов "
            "в уже сохранённых анкетах:\n"
            f"{conflict_lines}\n\n"
            "Остальные поля (группы, аудитория, оснащение и заметки) сохранятся."
        )
        overwrite_confirmed = st.checkbox(
            "Подтверждаю перезапись сохранённых анкет",
            key=f"wish_overwrite_confirm_{form_key}",
        )

    save_label = "Сохранить изменения" if st.session_state.get("wish_is_edit") else "Сохранить анкету"
    c_save, c_del = st.columns([2, 1])
    if c_save.button(save_label, type="primary", use_container_width=True):
        if not teacher or not discipline or not lesson_type:
            st.error("Нужны преподаватель, дисциплина и тип занятия.")
        elif not groups:
            st.error("Укажите хотя бы одну группу.")
        elif blocked_count and not blocked_reason.strip():
            st.error(
                "Вы отметили время как «не могу» (✕). Укажите причину, "
                "по которой не можете вести пары в это время."
            )
        elif conflicts and not overwrite_confirmed:
            st.error("Подтвердите перезапись уже сохранённых анкет.")
        else:
            equipment_codes = [
                item["code"]
                for item in EQUIPMENT
                if item["label"] in equipment
            ]
            clean_reason = blocked_reason.strip() if blocked_count else ""
            draft = {
                "teacher": teacher,
                "discipline": discipline,
                "lesson_type": lesson_type,
                "groups": groups,
                "fixed_room": fixed_room or None,
                "room_type": room_type,
                "capacity": int(capacity) if capacity else None,
                "equipment": equipment_codes,
                "campus": campus,
                "grid": form_grid,
                "blocked_reason": clean_reason,
                "notes": notes.strip(),
            }
            updated = upsert_entry(_entries(), draft)
            saved_drafts = [draft]
            for target in selected_targets:
                target_key = _assignment_key(
                    target.get("discipline"),
                    target.get("lesson_type"),
                )
                if target_key == current_key:
                    continue
                existing_entry = find_entry(
                    updated,
                    teacher=teacher,
                    discipline=str(target.get("discipline") or ""),
                    lesson_type=str(target.get("lesson_type") or ""),
                )
                target_draft = _target_entry_draft(
                    teacher=teacher,
                    target=target,
                    existing=existing_entry,
                    grid=form_grid,
                    campus=campus,
                    blocked_reason=clean_reason,
                )
                if not target_draft["discipline"] or not target_draft["lesson_type"]:
                    continue
                updated = upsert_entry(updated, target_draft)
                saved_drafts.append(target_draft)
            _set_entries(updated)

            catalog = _catalog()
            existing_teacher = teacher_entry(catalog, teacher)
            assignments_list = list(
                (existing_teacher or {}).get("assignments") or []
            )
            for item in saved_drafts:
                catalog = ensure_discipline(catalog, item["discipline"])
                catalog = ensure_groups(catalog, item["groups"])
                key = (item["discipline"], item["lesson_type"])
                found = False
                for assignment in assignments_list:
                    if (assignment["discipline"], assignment["lesson_type"]) == key:
                        assignment["groups"] = sorted(
                            set(assignment.get("groups") or [])
                            | set(item["groups"]),
                            key=str.casefold,
                        )
                        found = True
                        break
                if not found:
                    assignments_list.append(
                        {
                            "discipline": item["discipline"],
                            "lesson_type": item["lesson_type"],
                            "groups": list(item["groups"]),
                        }
                    )
            catalog = upsert_teacher(catalog, name=teacher, assignments=assignments_list)
            _set_catalog(catalog)
            save_catalog(catalog)
            st.session_state["wish_is_edit"] = True
            st.session_state["wish_defaults"] = {
                "groups": groups,
                "fixed_room": fixed_room or "",
                "room_type": room_type,
                "capacity": int(capacity) if capacity else 0,
                "equipment": list(equipment),
                "campus": campus,
                "blocked_reason": clean_reason,
                "notes": notes.strip(),
            }
            st.success(
                f"Сохранено анкет: {len(saved_drafts)}. Анкеты доступны на вкладке "
                "«Все анкеты» и кнопкой «Подтянуть актуальную анкету» при сборке расписания."
            )
            st.rerun()

    if st.session_state.get("wish_is_edit") and c_del.button(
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
        st.warning("Анкета удалена.")
        st.rerun()


def render_all_wishes_page() -> None:
    _init_state()
    st.title("Все анкеты преподавателей")
    st.caption("Просмотр сохранённых пожеланий и выгрузка Excel для программы.")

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
    )
    filtered = (
        [item for item in entries if item["teacher"] in selected_teachers]
        if selected_teachers
        else entries
    )
    if selected_teachers:
        st.caption(f"Показано: {len(filtered)} из {len(entries)}")

    st.dataframe(
        entries_summary(filtered),
        hide_index=True,
        use_container_width=True,
    )

    xlsx_bytes = export_wishes_xlsx(filtered) if selected_teachers else get_current_xlsx_bytes()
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
        f"{item['teacher']} · {item['discipline']} · {item['lesson_type']}"
        for item in filtered
    ]
    if not labels:
        return
    chosen_label = st.selectbox("Открыть анкету", options=labels)
    chosen = filtered[labels.index(chosen_label)]
    st.write(
        f"**Группы:** {', '.join(chosen.get('groups') or []) or '—'}  \n"
        f"**Корпус:** {chosen.get('campus') or DEFAULT_CAMPUS}  \n"
        f"**Аудитория:** {chosen.get('fixed_room') or 'не закреплена'}  \n"
        f"**Вид:** {chosen.get('room_type') or 'без разницы'}  \n"
        f"**Обновлено:** {chosen.get('updated_at') or '—'}"
    )
    if chosen.get("blocked_reason"):
        st.warning(f"Причина запретов: {chosen['blocked_reason']}")
    if chosen.get("notes"):
        st.info(f"Заметка: {chosen['notes']}")
    chosen_pairs = pairs_for_campus(chosen.get("campus"))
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
            "campus": chosen.get("campus") or DEFAULT_CAMPUS,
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
        st.warning("Удалено.")
        st.rerun()


def render_catalog_page() -> None:
    _init_state()
    st.title("Каталог преподавателей и предметов")
    st.caption(
        "Список для выпадающих полей анкеты. Можно обновить из Excel нагрузки "
        "или править вручную."
    )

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
            "Аудитории (table2.xlsx), опционально",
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
                    rooms_path = tmp / "table2.xlsx"
                    rooms_path.write_bytes(rooms_file.getvalue())
                built = build_catalog_from_excels(
                    courses_path=courses_path,
                    desires_path=desires_path,
                    rooms_path=rooms_path,
                )
                if merge:
                    built = _merge_catalogs(catalog, built)
                _set_catalog(built)
                save_catalog(built)
                st.success(
                    f"Каталог обновлён: {len(built['teachers'])} преподавателей."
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
            selected_name = st.selectbox("Преподаватель", options=names, key="edit_teacher")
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
            path = save_catalog(catalog)
            st.success(f"Сохранено ({path})")
            st.rerun()

        if mode == "Изменить существующего" and c2.button(
            "Удалить преподавателя",
            use_container_width=True,
        ):
            catalog = delete_teacher(catalog, selected_name)
            _set_catalog(catalog)
            save_catalog(catalog)
            st.warning(f"Удалён: {selected_name}")
            st.rerun()

        if c3.button("Сбросить к встроенному каталогу", use_container_width=True):
            if DEFAULT_CATALOG_PATH.exists():
                built = load_catalog(DEFAULT_CATALOG_PATH)
                _set_catalog(built)
                if USER_CATALOG_PATH.exists():
                    USER_CATALOG_PATH.unlink()
                st.success("Восстановлен каталог из данных проекта.")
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
            save_catalog(catalog)
            st.rerun()
        new_group = st.text_input("Добавить группу в общий список")
        if st.button("Добавить группу") and new_group.strip():
            catalog = ensure_groups(catalog, split_groups(new_group))
            _set_catalog(catalog)
            save_catalog(catalog)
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
        "rooms": sorted(
            set(base.get("rooms") or []) | set(incoming.get("rooms") or []),
            key=lambda value: (len(value), value),
        ),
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
