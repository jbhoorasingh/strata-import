"""Validation utilities for staged address objects."""

from __future__ import annotations

import ipaddress
import re
from typing import Iterable

from .address_models import AddressEntry, AddressType, default_name, default_device_group

NAME_PATTERN = re.compile(r"^[A-Za-z0-9 _.-]+$")
GROUP_PATTERN = re.compile(r"^[A-Za-z0-9 _-]+$")
TAG_PATTERN = re.compile(r"^[A-Za-z0-9_-]+$")
FQDN_LABEL_PATTERN = re.compile(r"^[A-Za-z0-9-]+$")


def detect_address_type(value: str) -> AddressType:
    value = value.strip()
    if not value:
        return AddressType.UNKNOWN
    if "-" in value:
        if _is_ip_range(value):
            return AddressType.IP_RANGE
    if "/" in value and _is_ip_wildcard(value):
        return AddressType.IP_WILDCARD
    if _is_ip_netmask(value):
        return AddressType.IP_NETMASK
    if _is_fqdn(value):
        return AddressType.FQDN
    return AddressType.UNKNOWN


def validate_entry(entry: AddressEntry) -> AddressEntry:
    entry.value = entry.value.strip() if entry.value else ""
    if not entry.value:
        entry.errors.append("Value is required.")
        return entry

    entry.detected_type = detect_address_type(entry.value)
    if entry.detected_type == AddressType.UNKNOWN:
        entry.errors.append("Value is not a supported address format.")
    else:
        entry.errors.extend(_validate_value(entry.value, entry.detected_type))

    if not entry.name:
        entry.name = default_name(entry.value, entry.detected_type)
    entry.device_group = default_device_group(entry.device_group)

    entry.errors.extend(_validate_name(entry.name))
    entry.errors.extend(_validate_address_groups(entry.address_groups))
    entry.errors.extend(_validate_tags(entry.tag_list))
    
    # Wildcard addresses cannot be part of address groups
    if entry.detected_type == AddressType.IP_WILDCARD and entry.address_groups:
        entry.errors.append("Wildcard addresses cannot be part of address groups.")
    
    return entry


def apply_address_group_type_rules(entries: Iterable[AddressEntry]) -> None:
    group_types: dict[str, set[AddressType]] = {}
    for entry in entries:
        if entry.detected_type == AddressType.UNKNOWN:
            continue
        for group in entry.address_groups:
            group_types.setdefault(group, set()).add(entry.detected_type)

    for entry in entries:
        for group in entry.address_groups:
            if len(group_types.get(group, set())) > 1:
                entry.errors.append(
                    f"Address group '{group}' mixes multiple address types."
                )


def apply_duplicate_rules(entries: Iterable[AddressEntry]) -> None:
    name_seen: dict[str, AddressEntry] = {}
    value_seen: dict[str, AddressEntry] = {}

    for entry in entries:
        if not entry.value:
            continue
        value_key = entry.value.strip()
        if value_key in value_seen:
            entry.errors.append("Duplicate value staged in another entry.")
            if entry.name and value_seen[value_key].name != entry.name:
                entry.errors.append(
                    "Duplicate value with a different name already staged."
                )
        else:
            value_seen[value_key] = entry

        if not entry.name:
            continue
        name_key = entry.name.strip()
        if name_key in name_seen:
            entry.errors.append("Duplicate name staged in another entry.")
        else:
            name_seen[name_key] = entry


def _validate_value(value: str, address_type: AddressType) -> list[str]:
    if address_type == AddressType.IP_NETMASK:
        try:
            ipaddress.ip_interface(value)
        except ValueError:
            return ["IP netmask value is invalid."]
        return []
    if address_type == AddressType.IP_RANGE:
        return _validate_ip_range(value)
    if address_type == AddressType.IP_WILDCARD:
        return _validate_ip_wildcard(value)
    if address_type == AddressType.FQDN:
        return _validate_fqdn(value)
    return ["Value type is unknown."]


def _is_ip_netmask(value: str) -> bool:
    try:
        ipaddress.ip_interface(value)
        return True
    except ValueError:
        return False


def _is_ip_range(value: str) -> bool:
    try:
        start, end = value.split("-", 1)
    except ValueError:
        return False
    try:
        start_ip = ipaddress.ip_address(start.strip())
        end_ip = ipaddress.ip_address(end.strip())
    except ValueError:
        return False
    return start_ip.version == end_ip.version


def _is_ip_wildcard(value: str) -> bool:
    try:
        ip_part, mask_part = value.split("/", 1)
    except ValueError:
        return False
    if "." not in mask_part:
        return False
    try:
        ipaddress.IPv4Address(ip_part.strip())
        mask_octets = [int(o) for o in mask_part.strip().split(".")]
    except ValueError:
        return False
    if len(mask_octets) != 4 or any(o < 0 or o > 255 for o in mask_octets):
        return False
    return mask_octets[0] < 128


def _is_fqdn(value: str) -> bool:
    parts = value.strip().split(".")
    if len(parts) < 2:
        return False
    for part in parts:
        if not part or len(part) > 63:
            return False
        if not FQDN_LABEL_PATTERN.match(part):
            return False
        if part.startswith("-") or part.endswith("-"):
            return False
    return True


def _validate_name(name: str | None) -> list[str]:
    if not name:
        return ["Name is required."]
    if len(name) > 63:
        return ["Name must be 63 characters or fewer."]
    if not NAME_PATTERN.match(name):
        return ["Name contains invalid characters."]
    return []


def _validate_address_groups(groups: list[str]) -> list[str]:
    errors: list[str] = []
    for group in groups:
        if len(group) > 63:
            errors.append("Address group must be 63 characters or fewer.")
        if not GROUP_PATTERN.match(group):
            errors.append("Address group contains invalid characters.")
    return errors


def _validate_tags(tags: list[str]) -> list[str]:
    errors: list[str] = []
    for tag in tags:
        if len(tag) > 127:
            errors.append("Tag must be 127 characters or fewer.")
        if not TAG_PATTERN.match(tag):
            errors.append("Tag contains invalid characters.")
    return errors


def _validate_ip_range(value: str) -> list[str]:
    try:
        start_raw, end_raw = value.split("-", 1)
        start = ipaddress.ip_address(start_raw.strip())
        end = ipaddress.ip_address(end_raw.strip())
    except ValueError:
        return ["IP range is invalid."]
    if start.version != end.version:
        return ["IP range must use the same address family."]
    if int(start) > int(end):
        return ["IP range start must be <= end."]
    return []


def _validate_ip_wildcard(value: str) -> list[str]:
    try:
        ip_part, mask_part = value.split("/", 1)
        ipaddress.IPv4Address(ip_part.strip())
    except ValueError:
        return ["IP wildcard address is invalid."]
    mask_octets = mask_part.strip().split(".")
    if len(mask_octets) != 4:
        return ["IP wildcard mask must be dotted quad."]
    try:
        mask_values = [int(o) for o in mask_octets]
    except ValueError:
        return ["IP wildcard mask contains invalid octets."]
    if any(o < 0 or o > 255 for o in mask_values):
        return ["IP wildcard mask octets must be 0-255."]
    if mask_values[0] >= 128:
        return ["IP wildcard mask must begin with a zero bit."]
    return []


def _validate_fqdn(value: str) -> list[str]:
    if not _is_fqdn(value):
        return ["FQDN is invalid."]
    return []
