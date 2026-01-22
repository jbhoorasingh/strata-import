"""CSV and paste ingestion for address objects."""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Iterable

from .address_models import AddressEntry
from .validators import (
    apply_address_group_type_rules,
    apply_duplicate_rules,
    validate_entry,
)

CSV_COLUMNS = ["value", "name", "address_group", "tags", "device_group"]


def ingest_csv(path: str | Path, batch_id: str | None = None) -> list[AddressEntry]:
    entries: list[AddressEntry] = []
    with Path(path).open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        for index, row in enumerate(reader, start=1):
            entries.append(_entry_from_mapping(row, index, batch_id))
    return stage_entries(entries)


def ingest_paste(text: str, batch_id: str | None = None) -> list[AddressEntry]:
    lines = [line for line in text.splitlines() if line.strip()]
    if not lines:
        return []

    parsed_rows = list(csv.reader(lines))
    header = [col.strip().lower() for col in parsed_rows[0]]
    if _looks_like_header(header):
        reader = csv.DictReader(lines)
        entries = [
            _entry_from_mapping(row, index, batch_id)
            for index, row in enumerate(reader, start=1)
        ]
        return stage_entries(entries)

    if any(len(row) > 1 for row in parsed_rows):
        entries = [
            _entry_from_row(row, index, batch_id)
            for index, row in enumerate(parsed_rows, start=1)
        ]
        return stage_entries(entries)

    entries = [
        AddressEntry(value=line.strip(), row_index=index, batch_id=batch_id)
        for index, line in enumerate(lines, start=1)
    ]
    return stage_entries(entries)


def stage_entries(entries: Iterable[AddressEntry]) -> list[AddressEntry]:
    staged = [validate_entry(entry).with_defaults() for entry in entries]
    apply_address_group_type_rules(staged)
    apply_duplicate_rules(staged)
    return staged


def _looks_like_header(header: list[str]) -> bool:
    return any(col in CSV_COLUMNS for col in header)


def _entry_from_mapping(
    row: dict[str, str], index: int, batch_id: str | None
) -> AddressEntry:
    return AddressEntry(
        value=(row.get("value") or "").strip(),
        name=(row.get("name") or "").strip() or None,
        address_group=(row.get("address_group") or "").strip() or None,
        tags=(row.get("tags") or "").strip() or None,
        device_group=(row.get("device_group") or "").strip() or None,
        row_index=index,
        batch_id=batch_id,
    )


def _entry_from_row(
    row: list[str], index: int, batch_id: str | None
) -> AddressEntry:
    padded = list(row) + [""] * (len(CSV_COLUMNS) - len(row))
    mapping = dict(zip(CSV_COLUMNS, padded[: len(CSV_COLUMNS)], strict=False))
    return _entry_from_mapping(mapping, index, batch_id)
