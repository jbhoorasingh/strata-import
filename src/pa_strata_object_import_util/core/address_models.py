"""Data models for staged address objects."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class AddressType(str, Enum):
    IP_NETMASK = "ip_netmask"
    IP_RANGE = "ip_range"
    IP_WILDCARD = "ip_wildcard"
    FQDN = "fqdn"
    UNKNOWN = "unknown"


def split_pipe_values(raw: str | None) -> list[str]:
    if not raw:
        return []
    return [part.strip() for part in raw.split("|") if part.strip()]


def default_device_group(device_group: str | None) -> str:
    return device_group.strip() if device_group and device_group.strip() else "Shared"


def default_name(value: str, address_type: AddressType) -> str | None:
    value = value.strip()
    if not value:
        return None
    if address_type == AddressType.IP_NETMASK:
        if value.endswith("/32"):
            return f"H-{value[:-3]}"
        if value.endswith("/64"):
            return f"H-{value[:-3]}"
        return f"N-{value.replace('/', '_')}"
    if address_type == AddressType.IP_RANGE:
        return f"R-{value.replace('-', '_')}"
    if address_type == AddressType.FQDN:
        return value
    return None


@dataclass
class AddressEntry:
    value: str
    name: str | None = None
    address_group: str | None = None
    tags: str | None = None
    device_group: str | None = None
    batch_id: str | None = None
    detected_type: AddressType = AddressType.UNKNOWN
    errors: list[str] = field(default_factory=list)
    row_index: int | None = None

    def with_defaults(self) -> "AddressEntry":
        if not self.name:
            self.name = default_name(self.value, self.detected_type)
        self.device_group = default_device_group(self.device_group)
        return self

    @property
    def address_groups(self) -> list[str]:
        return split_pipe_values(self.address_group)

    @property
    def tag_list(self) -> list[str]:
        return split_pipe_values(self.tags)

    def to_dict(self) -> dict:
        """Serialize entry to dictionary for JSON export."""
        return {
            "value": self.value,
            "name": self.name,
            "address_groups": self.address_groups,  # List
            "tags": self.tag_list,  # List
            "device_group": self.device_group,
            "batch_id": self.batch_id,
            "detected_type": self.detected_type.value,
            "errors": self.errors,
            "row_index": self.row_index,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "AddressEntry":
        """Deserialize entry from dictionary."""
        # Handle both list and pipe-separated string formats
        address_groups = data.get("address_groups", data.get("address_group"))
        if isinstance(address_groups, list):
            address_groups = " | ".join(address_groups) if address_groups else None
        tags = data.get("tags")
        if isinstance(tags, list):
            tags = " | ".join(tags) if tags else None
        return cls(
            value=data.get("value", ""),
            name=data.get("name"),
            address_group=address_groups,
            tags=tags,
            device_group=data.get("device_group"),
            batch_id=data.get("batch_id"),
            detected_type=AddressType(data.get("detected_type", "unknown")),
            errors=data.get("errors", []),
            row_index=data.get("row_index"),
        )
