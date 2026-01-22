"""Reconciliation logic for comparing staged addresses with Panorama data."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .address_models import AddressEntry


@dataclass
class ReconciliationResult:
    """Results of reconciliation analysis."""
    addresses_to_create: list[AddressEntry] = field(default_factory=list)
    addresses_existing_by_name: list[dict[str, Any]] = field(default_factory=list)
    addresses_duplicate_value: list[dict[str, Any]] = field(default_factory=list)
    address_groups_to_create: list[str] = field(default_factory=list)
    address_groups_to_update: list[dict[str, Any]] = field(default_factory=list)
    tags_to_create: list[str] = field(default_factory=list)
    validation_failures: list[AddressEntry] = field(default_factory=list)


def get_address_objects_from_panorama(
    panorama_data: dict[str, Any], device_group: str | None
) -> list[dict[str, Any]]:
    """Get all address objects from Panorama for a specific device group or shared.
    
    Args:
        panorama_data: The full Panorama data dictionary
        device_group: Device group name, or None for shared objects
        
    Returns:
        List of address object dictionaries
    """
    if device_group is None or device_group == "Shared":
        return panorama_data.get("shared_objects", {}).get("address_objects", [])
    
    # Find the device group
    for dg in panorama_data.get("device_groups", []):
        if dg.get("name") == device_group:
            return dg.get("objects", {}).get("address_objects", [])
    
    return []


def get_address_groups_from_panorama(
    panorama_data: dict[str, Any], device_group: str | None
) -> list[dict[str, Any]]:
    """Get all address groups from Panorama for a specific device group or shared.
    
    Args:
        panorama_data: The full Panorama data dictionary
        device_group: Device group name, or None for shared objects
        
    Returns:
        List of address group dictionaries
    """
    if device_group is None or device_group == "Shared":
        return panorama_data.get("shared_objects", {}).get("address_groups", [])
    
    # Find the device group
    for dg in panorama_data.get("device_groups", []):
        if dg.get("name") == device_group:
            return dg.get("objects", {}).get("address_groups", [])
    
    return []


def get_tags_from_panorama(
    panorama_data: dict[str, Any], device_group: str | None
) -> list[dict[str, Any]]:
    """Get all tags from Panorama for a specific device group or shared.
    
    Args:
        panorama_data: The full Panorama data dictionary
        device_group: Device group name, or None for shared objects
        
    Returns:
        List of tag dictionaries
    """
    if device_group is None or device_group == "Shared":
        return panorama_data.get("shared_objects", {}).get("tags", [])
    
    # Find the device group
    for dg in panorama_data.get("device_groups", []):
        if dg.get("name") == device_group:
            return dg.get("objects", {}).get("tags", [])
    
    return []


def find_existing_by_name(
    staged_entry: AddressEntry, panorama_data: dict[str, Any]
) -> dict[str, Any] | None:
    """Find if an address object with the same name already exists.
    
    Args:
        staged_entry: The staged address entry
        panorama_data: The full Panorama data dictionary
        
    Returns:
        Existing address object dict if found, None otherwise
    """
    if not staged_entry.name:
        return None
    
    device_group = staged_entry.device_group or "Shared"
    address_objects = get_address_objects_from_panorama(panorama_data, device_group)
    
    for obj in address_objects:
        if obj.get("name") == staged_entry.name:
            return obj
    
    return None


def find_existing_by_value(
    staged_entry: AddressEntry, panorama_data: dict[str, Any]
) -> list[dict[str, Any]]:
    """Find all address objects with the same value (regardless of name).
    
    Args:
        staged_entry: The staged address entry
        panorama_data: The full Panorama data dictionary
        
    Returns:
        List of existing address object dicts with the same value
    """
    if not staged_entry.value:
        return []
    
    device_group = staged_entry.device_group or "Shared"
    address_objects = get_address_objects_from_panorama(panorama_data, device_group)
    
    matches = []
    for obj in address_objects:
        if obj.get("value") == staged_entry.value:
            matches.append(obj)
    
    return matches


def find_missing_address_groups(
    staged_entries: list[AddressEntry], panorama_data: dict[str, Any]
) -> list[str]:
    """Find address groups that need to be created.
    
    Args:
        staged_entries: List of staged address entries
        panorama_data: The full Panorama data dictionary
        
    Returns:
        List of address group names that don't exist
    """
    # Collect all address groups referenced in staged entries
    # Exclude wildcard addresses - they cannot be in groups
    referenced_groups: set[str] = set()
    for entry in staged_entries:
        # Skip wildcard addresses - they cannot be in groups
        if entry.detected_type and entry.detected_type.value == "ip_wildcard":
            continue
        referenced_groups.update(entry.address_groups)
    
    # Get all existing address groups from Panorama (check both shared and all device groups)
    existing_groups: set[str] = set()
    
    # Check shared
    shared_groups = panorama_data.get("shared_objects", {}).get("address_groups", [])
    existing_groups.update(ag.get("name") for ag in shared_groups if ag.get("name"))
    
    # Check all device groups
    for dg in panorama_data.get("device_groups", []):
        dg_groups = dg.get("objects", {}).get("address_groups", [])
        existing_groups.update(ag.get("name") for ag in dg_groups if ag.get("name"))
    
    # Find missing groups
    missing = referenced_groups - existing_groups
    return sorted(missing)


def find_address_groups_to_update(
    staged_entries: list[AddressEntry], panorama_data: dict[str, Any]
) -> list[dict[str, Any]]:
    """Find address groups that exist but need new members added.
    
    Args:
        staged_entries: List of staged address entries
        panorama_data: The full Panorama data dictionary
        
    Returns:
        List of dicts with group name, device_group, and missing members
    """
    updates = []
    
    # Group staged entries by device group and address group
    # Exclude wildcard addresses - they cannot be in groups
    by_dg_and_group: dict[tuple[str, str], list[AddressEntry]] = {}
    for entry in staged_entries:
        # Skip wildcard addresses - they cannot be in groups
        if entry.detected_type and entry.detected_type.value == "ip_wildcard":
            continue
        dg = entry.device_group or "Shared"
        for ag_name in entry.address_groups:
            key = (dg, ag_name)
            if key not in by_dg_and_group:
                by_dg_and_group[key] = []
            by_dg_and_group[key].append(entry)
    
    # Check each address group
    for (dg, ag_name), entries in by_dg_and_group.items():
        # Get existing address group
        existing_groups = get_address_groups_from_panorama(panorama_data, dg if dg != "Shared" else None)
        existing_group = None
        for ag in existing_groups:
            if ag.get("name") == ag_name:
                existing_group = ag
                break
        
        if existing_group:
            # Group exists, check if staged addresses are already members
            # Exclude wildcard addresses - they cannot be in groups
            existing_members = set(existing_group.get("static_value", []))
            staged_names = {e.name for e in entries if e.name and e.detected_type and e.detected_type.value != "ip_wildcard"}
            missing_members = staged_names - existing_members
            
            if missing_members:
                updates.append({
                    "name": ag_name,
                    "device_group": dg,
                    "existing_members": list(existing_members),
                    "missing_members": list(missing_members),
                })
    
    return updates


def find_missing_tags(
    staged_entries: list[AddressEntry], panorama_data: dict[str, Any]
) -> list[str]:
    """Find tags that need to be created.
    
    Args:
        staged_entries: List of staged address entries
        panorama_data: The full Panorama data dictionary
        
    Returns:
        List of tag names that don't exist
    """
    # Collect all tags referenced in staged entries
    referenced_tags: set[str] = set()
    for entry in staged_entries:
        referenced_tags.update(entry.tag_list)
    
    # Get all existing tags from Panorama (check both shared and all device groups)
    existing_tags: set[str] = set()
    
    # Check shared
    shared_tags = panorama_data.get("shared_objects", {}).get("tags", [])
    existing_tags.update(tag.get("name") for tag in shared_tags if tag.get("name"))
    
    # Check all device groups
    for dg in panorama_data.get("device_groups", []):
        dg_tags = dg.get("objects", {}).get("tags", [])
        existing_tags.update(tag.get("name") for tag in dg_tags if tag.get("name"))
    
    # Find missing tags
    missing = referenced_tags - existing_tags
    return sorted(missing)


def reconcile_addresses(
    staged_entries: list[AddressEntry], panorama_data: dict[str, Any]
) -> ReconciliationResult:
    """Main reconciliation function.
    
    Args:
        staged_entries: List of staged address entries to reconcile
        panorama_data: The full Panorama data dictionary
        
    Returns:
        ReconciliationResult with all analysis results
    """
    result = ReconciliationResult()
    
    # First, separate validation failures (entries with errors or invalid data)
    valid_entries = []
    for entry in staged_entries:
        # Check for validation errors
        if entry.errors:
            result.validation_failures.append(entry)
        elif not entry.name or not entry.value:
            # Invalid name or value
            result.validation_failures.append(entry)
        else:
            valid_entries.append(entry)
    
    # Reconcile only valid entries
    for entry in valid_entries:
        # Check for existing by name
        existing_by_name = find_existing_by_name(entry, panorama_data)
        if existing_by_name:
            result.addresses_existing_by_name.append({
                "staged_entry": entry,
                "existing_object": existing_by_name,
                "device_group": entry.device_group or "Shared",
            })
            continue  # Skip if exists by name
        
        # Check for existing by value
        existing_by_value = find_existing_by_value(entry, panorama_data)
        if existing_by_value:
            result.addresses_duplicate_value.append({
                "staged_entry": entry,
                "existing_objects": existing_by_value,
                "device_group": entry.device_group or "Shared",
            })
            continue  # Skip if exists by value
        
        # No match found, needs to be created
        result.addresses_to_create.append(entry)
    
    # Find missing address groups (from valid entries only)
    result.address_groups_to_create = find_missing_address_groups(valid_entries, panorama_data)
    
    # Find address groups that need updates (from valid entries only)
    result.address_groups_to_update = find_address_groups_to_update(valid_entries, panorama_data)
    
    # Find missing tags (from valid entries only)
    result.tags_to_create = find_missing_tags(valid_entries, panorama_data)
    
    return result
