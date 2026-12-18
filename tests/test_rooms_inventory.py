"""Smoke: универсальный справочник аудиторий rooms.xlsx."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from parser.importer import Importer

ROOT = Path(__file__).resolve().parents[1]
ROOMS = ROOT / "parser" / "tables" / "rooms.xlsx"


def test_rooms_xlsx_parses_inventory_and_default_slots():
    assert ROOMS.exists(), "сначала: python scripts/build_rooms_inventory.py"
    importer = Importer(rooms_file=ROOMS)
    frame = pd.read_excel(ROOMS, sheet_name="Аудитории", header=[0, 2])
    rooms = importer._parse_rooms(frame)
    slots = importer._parse_time_slots(frame)

    assert len(rooms) >= 140
    campuses = {room["campus"] for room in rooms}
    assert "Куйбышева 48" in campuses
    assert "Тургенева 4" in campuses
    assert any(room["id"].startswith("К-") for room in rooms)
    assert any(room["id"].startswith("Т-") for room in rooms)

    # 6 дней × 6 пар без колонок занятости в rooms.xlsx
    assert len(slots) == 36
    assert slots[0]["time"] == Importer.default_slot_times[0]
    assert importer._parse_room_occupancy(frame, rooms) == []
