"""Страницы Streamlit: заполнение пожеланий и редактирование каталога."""

from __future__ import annotations

from typing import Any

import pandas as pd
import streamlit as st

from app.wishes_catalog import (
    DAYS,
    DEFAULT_CATALOG_PATH,
    EQUIPMENT,
    LESSON_TYPES,
    PAIRS,
    ROOM_TYPES,
    ROOT,
    SLOT_BLOCKED,
    SLOT_EMPTY,
    SLOT_OPTIONS,
    SLOT_WANTED,
    USER_CATALOG_PATH,
    assignment_label,
    build_catalog_from_excels,
    delete_teacher,
    ensure_discipline,
    ensure_groups,
    load_catalog,
    normalize_lesson_type,
    save_catalog,
    split_groups,
    teacher_entry,
    teacher_names,
    upsert_teacher,
)
from app.wishes_export import (
    apply_preset,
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

    st.subheader("Когда нельзя / когда желательно")
    st.caption(
        f"**{SLOT_BLOCKED}** — жёсткий запрет · **{SLOT_WANTED}** — мягкое предпочтение · "
        f"**{SLOT_EMPTY}** — без ограничения"
    )

    with st.expander("Быстрые правила", expanded=False):
        c1, c2 = st.columns(2)
        with c1:
            forbid_days = st.multiselect(
                "Весь день нельзя",
                options=DAYS,
                key=f"preset_forbid_{form_key}",
            )
            prefer_days = st.multiselect(
                "Предпочтительные дни",
                options=DAYS,
                key=f"preset_prefer_{form_key}",
            )
        with c2:
            min_pair = st.selectbox(
                "Не раньше пары",
                options=["—", *PAIRS],
                key=f"preset_min_{form_key}",
            )
            max_pair = st.selectbox(
                "Не позже пары",
                options=["—", *PAIRS],
                key=f"preset_max_{form_key}",
            )
            day_part = st.selectbox(
                "Часть дня (желательно)",
                options=["—", "утро", "день", "вечер"],
                key=f"preset_part_{form_key}",
            )
        if st.button("Применить быстрые правила к сетке", key=f"preset_apply_{form_key}"):
            st.session_state["wish_grid"] = apply_preset(
                st.session_state["wish_grid"],
                forbidden_days=forbid_days,
                preferred_days=prefer_days,
                min_pair=None if min_pair == "—" else int(min_pair),
                max_pair=None if max_pair == "—" else int(max_pair),
                day_part=None if day_part == "—" else day_part,
            )
            st.rerun()

    b1, b2, b3 = st.columns(3)
    if b1.button("Очистить сетку", key=f"grid_clear_{form_key}"):
        st.session_state["wish_grid"] = empty_grid()
        st.rerun()
    if b2.button("Все дни: нельзя вечер (5–6)", key=f"grid_evening_{form_key}"):
        grid = st.session_state["wish_grid"]
        for day in DAYS:
            grid[day][5] = SLOT_BLOCKED
            grid[day][6] = SLOT_BLOCKED
        st.session_state["wish_grid"] = grid
        st.rerun()
    if b3.button("Суббота целиком нельзя", key=f"grid_sat_{form_key}"):
        grid = st.session_state["wish_grid"]
        for pair in PAIRS:
            grid["суббота"][pair] = SLOT_BLOCKED
        st.session_state["wish_grid"] = grid
        st.rerun()

    grid_df = pd.DataFrame(editor_rows_from_grid(st.session_state["wish_grid"]))
    edited = st.data_editor(
        grid_df,
        key=f"wish_grid_editor_{form_key}",
        hide_index=True,
        use_container_width=True,
        disabled=["День"],
        column_config={
            "День": st.column_config.TextColumn("День", width="medium"),
            **{
                str(pair): st.column_config.SelectboxColumn(
                    f"{pair}",
                    options=SLOT_OPTIONS,
                    required=True,
                    width="small",
                )
                for pair in PAIRS
            },
        },
    )
    st.session_state["wish_grid"] = grid_from_editor_rows(edited.to_dict("records"))

    notes = st.text_area(
        "Заметка для диспетчера (программа не читает)",
        value=str(defaults.get("notes") or ""),
        key=f"wish_notes_{form_key}",
        placeholder="Например: в остальное время — на усмотрение",
    )

    save_label = "Сохранить изменения" if st.session_state.get("wish_is_edit") else "Сохранить анкету"
    c_save, c_del = st.columns([2, 1])
    if c_save.button(save_label, type="primary", use_container_width=True):
        if not teacher or not discipline or not lesson_type:
            st.error("Нужны преподаватель, дисциплина и тип занятия.")
        elif not groups:
            st.error("Укажите хотя бы одну группу.")
        else:
            equipment_codes = [
                item["code"]
                for item in EQUIPMENT
                if item["label"] in equipment
            ]
            draft = {
                "teacher": teacher,
                "discipline": discipline,
                "lesson_type": lesson_type,
                "groups": groups,
                "fixed_room": fixed_room or None,
                "room_type": room_type,
                "capacity": int(capacity) if capacity else None,
                "equipment": equipment_codes,
                "grid": {
                    day: dict(pairs)
                    for day, pairs in st.session_state["wish_grid"].items()
                },
                "notes": notes.strip(),
            }
            updated = upsert_entry(_entries(), draft)
            _set_entries(updated)

            catalog = ensure_discipline(catalog, discipline)
            catalog = ensure_groups(catalog, groups)
            existing = teacher_entry(catalog, teacher)
            assignments_list = list((existing or {}).get("assignments") or [])
            key = (discipline, lesson_type)
            found = False
            for item in assignments_list:
                if (item["discipline"], item["lesson_type"]) == key:
                    item["groups"] = sorted(
                        set(item.get("groups") or []) | set(groups),
                        key=str.casefold,
                    )
                    found = True
                    break
            if not found:
                assignments_list.append(
                    {
                        "discipline": discipline,
                        "lesson_type": lesson_type,
                        "groups": groups,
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
                "notes": notes.strip(),
            }
            st.success(
                "Сохранено. Анкета доступна на вкладке «Все анкеты» и кнопкой "
                "«Подтянуть актуальную анкету» при сборке расписания."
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
        st.session_state["wish_grid"] = empty_grid()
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
        f"**Аудитория:** {chosen.get('fixed_room') or 'не закреплена'}  \n"
        f"**Вид:** {chosen.get('room_type') or 'без разницы'}  \n"
        f"**Обновлено:** {chosen.get('updated_at') or '—'}"
    )
    if chosen.get("notes"):
        st.info(f"Заметка: {chosen['notes']}")
    st.dataframe(
        editor_rows_from_grid(chosen.get("grid") or empty_grid()),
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
