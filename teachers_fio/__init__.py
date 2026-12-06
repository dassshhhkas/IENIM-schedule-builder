"""Справочник ФИО преподавателей (таблицы + urfu.ru)."""

from teachers_fio.mapping import (
    DEFAULT_FIO_PATH,
    collect_full_names_from_tables,
    collect_full_names_from_urfu,
    display_teacher_name,
    format_multi_match,
    format_source_conflict,
    full_name_to_initials,
    is_fio_note,
    is_resolved_full_name,
    load_fio_map,
    merge_fio_maps,
    rebuild_fio_map,
    save_fio_map,
    teachers_fio_rows,
)

__all__ = [
    "DEFAULT_FIO_PATH",
    "collect_full_names_from_tables",
    "collect_full_names_from_urfu",
    "display_teacher_name",
    "format_multi_match",
    "format_source_conflict",
    "full_name_to_initials",
    "is_fio_note",
    "is_resolved_full_name",
    "load_fio_map",
    "merge_fio_maps",
    "rebuild_fio_map",
    "save_fio_map",
    "teachers_fio_rows",
]
