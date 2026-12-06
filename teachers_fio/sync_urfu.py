#!/usr/bin/env python3
"""Подтянуть полные ФИО с urfu.ru и обновить лист «Преподаватели»."""

from __future__ import annotations

from pathlib import Path

from teachers_fio import rebuild_fio_map
from app.wishes_store import CURRENT_XLSX_PATH, load_entries, refresh_current_xlsx


def main() -> None:
    mapping = rebuild_fio_map(include_urfu=True)
    entries = load_entries()
    path = refresh_current_xlsx(entries)
    mirror = Path("outputs/teacher_wishes_all.xlsx")
    if CURRENT_XLSX_PATH.exists():
        mirror.write_bytes(CURRENT_XLSX_PATH.read_bytes())
    filled = sum(1 for value in mapping.values() if value)
    print(f"fio map: {filled} записей")
    print(f"xlsx: {path}")
    if mirror.exists():
        print(f"mirror: {mirror}")


if __name__ == "__main__":
    main()
