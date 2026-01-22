"""Push objects to Panorama."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from panos import panorama
from panos.objects import AddressGroup, AddressObject, Tag

from .address_models import AddressEntry
from .reconcile import ReconciliationResult


@dataclass
class PushResult:
    """Results of push operation."""
    tags_created: int = 0
    tags_failed: list[dict[str, Any]] = field(default_factory=list)
    addresses_created: int = 0
    addresses_failed: list[dict[str, Any]] = field(default_factory=list)
    groups_created: int = 0
    groups_updated: int = 0
    groups_failed: list[dict[str, Any]] = field(default_factory=list)


def _get_device_group_context(
    pano: panorama.Panorama, device_group: str | None
) -> panorama.Panorama | panorama.DeviceGroup:
    """Get the appropriate context for object creation.
    
    Returns:
        Panorama instance for Shared, or DeviceGroup instance for specific device group
    """
    if device_group is None or device_group == "Shared":
        return pano
    
    # Find the device group
    device_groups = panorama.DeviceGroup.refreshall(pano)
    for dg in device_groups:
        if dg.name == device_group:
            # Ensure it's in the hierarchy
            if dg.parent is None:
                pano.add(dg)
            return dg
    
    # If not found, return Panorama (shared) as fallback
    return pano


def push_tags(
    pano: panorama.Panorama,
    tags_to_create: list[str],
    device_group: str | None,
    log_callback: Callable[[str], None] | None = None,
) -> tuple[int, list[dict[str, Any]]]:
    """Push tags to Panorama.
    
    Args:
        pano: Panorama instance
        tags_to_create: List of tag names to create
        device_group: Device group name or None for Shared
        log_callback: Optional callback for log messages
        
    Returns:
        Tuple of (created_count, failed_list)
    """
    if not tags_to_create:
        return 0, []
    
    context = _get_device_group_context(pano, device_group)
    created = 0
    failed = []
    
    for tag_name in tags_to_create:
        try:
            # Check if tag already exists
            existing_tags = Tag.refreshall(context)
            if any(tag.name == tag_name for tag in existing_tags):
                if log_callback:
                    log_callback(f"Tag '{tag_name}' already exists, skipping")
                continue
            
            # Create new tag
            tag = Tag(name=tag_name)
            context.add(tag)
            tag.create()
            created += 1
            if log_callback:
                log_callback(f"✓ Created tag: {tag_name}")
        except Exception as e:
            failed.append({"tag": tag_name, "error": str(e)})
            if log_callback:
                log_callback(f"✗ Failed to create tag '{tag_name}': {e}")
    
    return created, failed


def push_address_objects(
    pano: panorama.Panorama,
    addresses: list[AddressEntry],
    device_group: str | None,
    log_callback: Callable[[str], None] | None = None,
) -> tuple[int, list[dict[str, Any]]]:
    """Push address objects to Panorama.
    
    Args:
        pano: Panorama instance
        addresses: List of AddressEntry objects to create
        device_group: Device group name or None for Shared
        log_callback: Optional callback for log messages
        
    Returns:
        Tuple of (created_count, failed_list)
    """
    if not addresses:
        return 0, []
    
    context = _get_device_group_context(pano, device_group)
    created = 0
    failed = []
    
    for entry in addresses:
        try:
            # Check if address already exists by name
            existing_addresses = AddressObject.refreshall(context)
            if any(addr.name == entry.name for addr in existing_addresses):
                if log_callback:
                    log_callback(f"Address '{entry.name}' already exists, skipping")
                continue
            
            # Determine address type
            # pan-os-python requires both the type attribute (with hyphens) and the type-specific value attribute
            if entry.detected_type:
                detected_type_value = entry.detected_type.value
            else:
                # Try to auto-detect from value format
                value = entry.value.strip()
                if "-" in value and ":" not in value and "/" not in value:
                    detected_type_value = "ip_range"
                elif "/" in value and "." in value.split("/")[0] and len(value.split("/")) == 2 and "." in value.split("/")[1]:
                    detected_type_value = "ip_wildcard"
                elif "." in value or ":" in value:
                    detected_type_value = "ip_netmask"
                else:
                    detected_type_value = "fqdn"
            
            # Map our enum format (underscores) to pan-os-python format (hyphens)
            type_map = {
                "ip_netmask": "ip-netmask",
                "ip_range": "ip-range",
                "ip_wildcard": "ip-wildcard",
                "fqdn": "fqdn",
            }
            panos_type = type_map.get(detected_type_value, "ip-netmask")
            
            # Create address object with name first
            addr_obj = AddressObject(name=entry.name)
            
            # Set the type attribute first (pan-os-python requires this)
            addr_obj.type = panos_type
            
            # Set both the type-specific attribute AND the value
            # pan-os-python seems to need both for proper validation
            if detected_type_value == "ip_netmask":
                addr_obj.ip_netmask = entry.value
                addr_obj.value = entry.value
            elif detected_type_value == "ip_range":
                addr_obj.ip_range = entry.value
                addr_obj.value = entry.value
            elif detected_type_value == "ip_wildcard":
                addr_obj.ip_wildcard = entry.value
                addr_obj.value = entry.value
            elif detected_type_value == "fqdn":
                addr_obj.fqdn = entry.value
                addr_obj.value = entry.value
            else:
                # Fallback to ip_netmask
                addr_obj.type = "ip-netmask"
                addr_obj.ip_netmask = entry.value
                addr_obj.value = entry.value
            
            # Set description if needed
            if hasattr(addr_obj, 'description'):
                addr_obj.description = ""
            
            # Debug logging
            if log_callback:
                log_callback(f"Creating address: {entry.name}, type={panos_type}, value={entry.value}")
                log_callback(f"  Object type attr: {getattr(addr_obj, 'type', 'NOT SET')}")
                if detected_type_value == "ip_netmask":
                    log_callback(f"  ip_netmask attr: {getattr(addr_obj, 'ip_netmask', 'NOT SET')}")
                elif detected_type_value == "ip_range":
                    log_callback(f"  ip_range attr: {getattr(addr_obj, 'ip_range', 'NOT SET')}")
                elif detected_type_value == "ip_wildcard":
                    log_callback(f"  ip_wildcard attr: {getattr(addr_obj, 'ip_wildcard', 'NOT SET')}")
                elif detected_type_value == "fqdn":
                    log_callback(f"  fqdn attr: {getattr(addr_obj, 'fqdn', 'NOT SET')}")
            
            context.add(addr_obj)
            addr_obj.create()
            
            # Add tags after creation - pan-os-python may need tags set after create()
            if entry.tag_list:
                addr_obj.tags = entry.tag_list
                addr_obj.apply()  # Apply changes to save tags
                if log_callback:
                    log_callback(f"  Applied tags: {entry.tag_list}")
            
            created += 1
            if log_callback:
                log_callback(f"✓ Created address: {entry.name} ({entry.value})")
        except Exception as e:
            import traceback
            error_details = traceback.format_exc()
            failed.append({"address": entry.name, "value": entry.value, "error": str(e)})
            if log_callback:
                log_callback(f"✗ Failed to create address '{entry.name}': {e}")
                log_callback(f"  Full error: {error_details}")
    
    return created, failed


def push_address_groups(
    pano: panorama.Panorama,
    groups_to_create: list[str],
    groups_to_update: list[dict[str, Any]],
    addresses: list[AddressEntry],
    device_group: str | None,
    log_callback: Callable[[str], None] | None = None,
) -> tuple[int, int, list[dict[str, Any]]]:
    """Push address groups to Panorama.
    
    Args:
        pano: Panorama instance
        groups_to_create: List of group names to create
        groups_to_update: List of dicts with group update info
        addresses: List of AddressEntry objects (to get members for groups)
        device_group: Device group name or None for Shared
        log_callback: Optional callback for log messages
        
    Returns:
        Tuple of (created_count, updated_count, failed_list)
    """
    context = _get_device_group_context(pano, device_group)
    created = 0
    updated = 0
    failed = []
    
    # Refresh addresses to ensure we have the latest list after creation
    # This is important because addresses are created in a separate function call
    if log_callback:
        log_callback(f"Refreshing address objects in context to verify they exist...")
    existing_addresses = AddressObject.refreshall(context)
    existing_address_names = {addr.name for addr in existing_addresses if addr.name}
    if log_callback:
        log_callback(f"Found {len(existing_address_names)} existing addresses: {sorted(existing_address_names)[:10]}...")
    
    # Build a map of group names to their members
    # Only include addresses that actually exist in the context
    # Also exclude wildcard addresses (they cannot be in groups)
    group_members: dict[str, set[str]] = {}
    for entry in addresses:
        # Skip wildcard addresses - they cannot be in address groups
        if entry.detected_type and entry.detected_type.value == "ip_wildcard":
            if log_callback:
                log_callback(f"Warning: Skipping wildcard address '{entry.name}' from groups (wildcards cannot be in groups)")
            continue
            
        for group_name in entry.address_groups:
            if group_name not in group_members:
                group_members[group_name] = set()
            if entry.name and entry.name in existing_address_names:
                group_members[group_name].add(entry.name)
            elif entry.name and log_callback:
                log_callback(f"Warning: Address '{entry.name}' not found in context, skipping for group '{group_name}'")
    
    # Create new groups
    for group_name in groups_to_create:
        try:
            # Check if group already exists
            existing_groups = AddressGroup.refreshall(context)
            existing_group = None
            for grp in existing_groups:
                if grp.name == group_name:
                    existing_group = grp
                    break
            
            if existing_group:
                # Group exists, update it instead
                members = list(group_members.get(group_name, set()))
                current_members = set(existing_group.static_value or [])
                new_members = current_members | set(members)
                if new_members != current_members:
                    existing_group.static_value = list(new_members)
                    existing_group.apply()
                    updated += 1
                    if log_callback:
                        log_callback(f"✓ Updated group: {group_name} (added {len(new_members) - len(current_members)} members)")
                else:
                    if log_callback:
                        log_callback(f"Group '{group_name}' already has all members")
            else:
                # Create new group
                members = list(group_members.get(group_name, set()))
                group = AddressGroup(
                    name=group_name,
                    static_value=members,
                )
                context.add(group)
                group.create()
                created += 1
                if log_callback:
                    log_callback(f"✓ Created group: {group_name} ({len(members)} members)")
        except Exception as e:
            failed.append({"group": group_name, "error": str(e)})
            if log_callback:
                log_callback(f"✗ Failed to create/update group '{group_name}': {e}")
    
    # Update existing groups
    # Refresh addresses again to ensure we have the latest list
    existing_addresses = AddressObject.refreshall(context)
    existing_address_names = {addr.name for addr in existing_addresses if addr.name}
    
    for update_info in groups_to_update:
        try:
            group_name = update_info["name"]
            missing_members = set(update_info["missing_members"])
            
            # Filter out addresses that don't exist
            valid_missing_members = {m for m in missing_members if m in existing_address_names}
            if missing_members - valid_missing_members and log_callback:
                invalid = missing_members - valid_missing_members
                log_callback(f"Warning: Some addresses for group '{group_name}' don't exist: {invalid}")
            
            # Find existing group
            existing_groups = AddressGroup.refreshall(context)
            existing_group = None
            for grp in existing_groups:
                if grp.name == group_name:
                    existing_group = grp
                    break
            
            if existing_group:
                current_members = set(existing_group.static_value or [])
                new_members = current_members | valid_missing_members
                if new_members != current_members:
                    existing_group.static_value = list(new_members)
                    existing_group.apply()
                    updated += 1
                    if log_callback:
                        log_callback(f"✓ Updated group: {group_name} (added {len(new_members) - len(current_members)} members)")
                else:
                    if log_callback:
                        log_callback(f"Group '{group_name}' already has all members")
            else:
                # Group doesn't exist, create it
                group = AddressGroup(
                    name=group_name,
                    static_value=list(missing_members),
                )
                context.add(group)
                group.create()
                created += 1
                if log_callback:
                    log_callback(f"✓ Created group: {group_name} ({len(missing_members)} members)")
        except Exception as e:
            failed.append({"group": update_info.get("name", "unknown"), "error": str(e)})
            if log_callback:
                log_callback(f"✗ Failed to update group '{update_info.get('name', 'unknown')}': {e}")
    
    return created, updated, failed


def push_to_panorama(
    pano: panorama.Panorama,
    result: ReconciliationResult,
    log_callback: Callable[[str], None] | None = None,
) -> PushResult:
    """Main push function that orchestrates pushing objects to Panorama.
    
    Push order: tags → addresses → address groups
    
    Args:
        pano: Panorama instance
        result: ReconciliationResult with objects to push
        log_callback: Optional callback for log messages
        
    Returns:
        PushResult with success/failure counts
    """
    push_result = PushResult()
    
    if log_callback:
        log_callback("Starting push to Panorama...")
    
    # Group addresses by device group for processing
    addresses_by_dg: dict[str | None, list[AddressEntry]] = {}
    for addr in result.addresses_to_create:
        dg = addr.device_group or "Shared"
        if dg not in addresses_by_dg:
            addresses_by_dg[dg] = []
        addresses_by_dg[dg].append(addr)
    
    # Collect all tags (tags are typically created in Shared context)
    all_tags: set[str] = set()
    for addr in result.addresses_to_create:
        all_tags.update(addr.tag_list)
    all_tags.update(result.tags_to_create)
    
    # Group address groups by device group
    groups_create_by_dg: dict[str | None, list[str]] = {}
    for group_name in result.address_groups_to_create:
        # Default to Shared for groups
        if None not in groups_create_by_dg:
            groups_create_by_dg[None] = []
        groups_create_by_dg[None].append(group_name)
    
    groups_update_by_dg: dict[str | None, list[dict[str, Any]]] = {}
    for update_info in result.address_groups_to_update:
        dg = update_info.get("device_group", "Shared")
        if dg == "Shared":
            dg = None
        if dg not in groups_update_by_dg:
            groups_update_by_dg[dg] = []
        groups_update_by_dg[dg].append(update_info)
    
    # Step 1: Push all tags first (in Shared context)
    if all_tags:
        if log_callback:
            log_callback(f"\nStep 1: Creating {len(all_tags)} tags in Shared context...")
        created, failed = push_tags(pano, list(all_tags), None, log_callback)
        push_result.tags_created += created
        push_result.tags_failed.extend(failed)
    
    # Step 2 & 3: Process each device group for addresses and groups
    for device_group, addresses in addresses_by_dg.items():
        if log_callback:
            dg_name = device_group or "Shared"
            log_callback(f"\nProcessing device group: {dg_name}")
        
        # Step 2: Push address objects
        if addresses:
            if log_callback:
                log_callback(f"Creating {len(addresses)} address objects...")
            created, failed = push_address_objects(pano, addresses, device_group, log_callback)
            push_result.addresses_created += created
            push_result.addresses_failed.extend(failed)
        
        # Step 3: Push address groups
        groups_create = groups_create_by_dg.get(device_group, []) + groups_create_by_dg.get(None, [])
        groups_update = groups_update_by_dg.get(device_group, []) + groups_update_by_dg.get(None, [])
        if groups_create or groups_update:
            if log_callback:
                log_callback(f"Creating/updating {len(groups_create) + len(groups_update)} address groups...")
            created, updated, failed = push_address_groups(
                pano, groups_create, groups_update, addresses, device_group, log_callback
            )
            push_result.groups_created += created
            push_result.groups_updated += updated
            push_result.groups_failed.extend(failed)
    
    if log_callback:
        log_callback("\n✓ Push completed!")
        log_callback(f"Summary: {push_result.tags_created} tags, {push_result.addresses_created} addresses, "
                    f"{push_result.groups_created} groups created, {push_result.groups_updated} groups updated")
    
    return push_result
