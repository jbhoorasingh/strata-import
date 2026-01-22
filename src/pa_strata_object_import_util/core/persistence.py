"""Persistence layer for staged address objects."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Iterable

from .address_models import AddressEntry


DEFAULT_STAGED_FILE = "staged_addresses.json"


def save_staged_entries(
    entries: Iterable[AddressEntry],
    path: str | Path = DEFAULT_STAGED_FILE,
) -> Path:
    """Save staged entries to a JSON file."""
    path = Path(path)
    data = {
        "version": "1.0",
        "updated_at": datetime.now().isoformat(),
        "entries": [entry.to_dict() for entry in entries],
    }
    with path.open("w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2)
    return path


def load_staged_entries(path: str | Path = DEFAULT_STAGED_FILE) -> list[AddressEntry]:
    """Load staged entries from a JSON file."""
    path = Path(path)
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    entries_data = data.get("entries", [])
    return [AddressEntry.from_dict(entry) for entry in entries_data]


def get_staged_file_info(path: str | Path = DEFAULT_STAGED_FILE) -> dict | None:
    """Get metadata about the staged file."""
    path = Path(path)
    if not path.exists():
        return None
    with path.open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    return {
        "version": data.get("version"),
        "updated_at": data.get("updated_at"),
        "entry_count": len(data.get("entries", [])),
        "path": str(path.absolute()),
    }
