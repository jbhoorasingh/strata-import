"""Panorama API client for fetching device groups and objects."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from panos import panorama


def connect(hostname: str, username: str, password: str) -> panorama.Panorama:
    """Connect to Panorama and return the Panorama object.
    
    This function validates credentials by attempting to retrieve the API key.
    Raises an exception if authentication fails.
    """
    pano = panorama.Panorama(hostname=hostname, api_username=username, api_password=password)
    # Validate credentials by attempting to get the API key
    # This will raise an exception if credentials are invalid
    try:
        _ = pano.api_key  # This triggers authentication
    except Exception as e:
        # Re-raise with a clearer message
        error_str = str(e)
        if "403" in error_str or "Invalid Credential" in error_str:
            raise ConnectionError("Authentication failed: Invalid username or password") from e
        raise
    return pano


def get_device_groups(pano: panorama.Panorama) -> list[str]:
    """Get list of all device group names."""
    device_groups = panorama.DeviceGroup.refreshall(pano)
    return [dg.name for dg in device_groups]


def get_shared_objects(pano: panorama.Panorama) -> dict[str, list[dict[str, Any]]]:
    """Get all shared objects from Panorama (not in device groups).
    
    Returns a dictionary with object types as keys and lists of objects as values.
    """
    objects_data: dict[str, list[dict[str, Any]]] = {
        "address_objects": [],
        "address_groups": [],
        "service_objects": [],
        "service_groups": [],
        "application_objects": [],
        "application_groups": [],
        "security_profiles": [],
        "tags": [],
        "other_objects": [],
    }
    
    try:
        # Fetch address objects
        from panos.objects import AddressObject
        address_objects = AddressObject.refreshall(pano)
        print(f"DEBUG: Found {len(address_objects)} shared address objects")
        objects_data["address_objects"] = []
        for obj in address_objects:
            try:
                obj_dict = {
                    "name": getattr(obj, 'name', ''),
                    "value": getattr(obj, 'value', ''),
                    "type": getattr(obj, 'type', ''),
                    "description": getattr(obj, 'description', '') or "",
                    "tags": getattr(obj, 'tags', []) or [],
                }
                # Try to get value from different possible attributes
                if not obj_dict["value"]:
                    obj_dict["value"] = getattr(obj, 'ip_netmask', '') or getattr(obj, 'ip_range', '') or getattr(obj, 'fqdn', '') or ''
                objects_data["address_objects"].append(obj_dict)
                print(f"  - {obj_dict['name']}: {obj_dict['value']} (type: {obj_dict['type']})")
            except Exception as e:
                print(f"  ERROR processing address object: {e}")
                import traceback
                traceback.print_exc()
    except Exception as e:
        objects_data["address_objects"] = []
        print(f"ERROR fetching shared address objects: {e}")
        import traceback
        traceback.print_exc()
    
    try:
        # Fetch address groups
        from panos.objects import AddressGroup
        address_groups = AddressGroup.refreshall(pano)
        print(f"DEBUG: Found {len(address_groups)} shared address groups")
        objects_data["address_groups"] = [
            {
                "name": obj.name,
                "static_value": obj.static_value or [],
                "dynamic_value": obj.dynamic_value or [],
                "description": obj.description or "",
                "tags": obj.tags or [],
            }
            for obj in address_groups
        ]
    except Exception as e:
        objects_data["address_groups"] = []
        print(f"ERROR fetching shared address groups: {e}")
        import traceback
        traceback.print_exc()
    
    try:
        # Fetch tags from shared context
        from panos.objects import Tag
        tags = Tag.refreshall(pano)
        objects_data["tags"] = [
            {
                "name": tag.name,
                "color": tag.color or "",
                "comments": tag.comments or "",
            }
            for tag in tags
        ]
    except Exception as e:
        objects_data["tags"] = []
        print(f"Error fetching shared tags: {e}")
    
    try:
        # Fetch service objects
        from panos.objects import ServiceObject
        service_objects = ServiceObject.refreshall(pano)
        objects_data["service_objects"] = [
            {
                "name": obj.name,
                "protocol": obj.protocol or "",
                "source_port": obj.source_port or "",
                "destination_port": obj.destination_port or "",
                "description": obj.description or "",
                "tags": obj.tags or [],
            }
            for obj in service_objects
        ]
    except Exception as e:
        objects_data["service_objects"] = []
        print(f"Error fetching shared service objects: {e}")
    
    try:
        # Fetch service groups
        from panos.objects import ServiceGroup
        service_groups = ServiceGroup.refreshall(pano)
        objects_data["service_groups"] = [
            {
                "name": obj.name,
                "value": obj.value or [],
                "description": obj.description or "",
                "tags": obj.tags or [],
            }
            for obj in service_groups
        ]
    except Exception:
        objects_data["service_groups"] = []
    
    try:
        # Fetch application objects
        from panos.objects import ApplicationObject
        application_objects = ApplicationObject.refreshall(pano)
        objects_data["application_objects"] = [
            {
                "name": obj.name,
                "default_port": obj.default_port or "",
                "description": obj.description or "",
                "tags": obj.tags or [],
            }
            for obj in application_objects
        ]
    except Exception:
        objects_data["application_objects"] = []
    
    try:
        # Fetch application groups
        from panos.objects import ApplicationGroup
        application_groups = ApplicationGroup.refreshall(pano)
        objects_data["application_groups"] = [
            {
                "name": obj.name,
                "value": obj.value or [],
                "description": obj.description or "",
                "tags": obj.tags or [],
            }
            for obj in application_groups
        ]
    except Exception:
        objects_data["application_groups"] = []
    
    try:
        # Fetch security profiles (antivirus, anti-spyware, vulnerability, etc.)
        from panos.policies import AntivirusProfile, AntiSpywareProfile, VulnerabilityProfile
        security_profiles = []
        
        try:
            av_profiles = AntivirusProfile.refreshall(pano)
            security_profiles.extend([{"type": "antivirus", "name": p.name} for p in av_profiles])
        except Exception:
            pass
        
        try:
            asp_profiles = AntiSpywareProfile.refreshall(pano)
            security_profiles.extend([{"type": "anti-spyware", "name": p.name} for p in asp_profiles])
        except Exception:
            pass
        
        try:
            vuln_profiles = VulnerabilityProfile.refreshall(pano)
            security_profiles.extend([{"type": "vulnerability", "name": p.name} for p in vuln_profiles])
        except Exception:
            pass
        
        objects_data["security_profiles"] = security_profiles
    except Exception:
        objects_data["security_profiles"] = []
    
    return objects_data




def get_objects_in_device_group(
    pano: panorama.Panorama, device_group: str
) -> dict[str, list[dict[str, Any]]]:
    """Get all objects from a device group.
    
    Returns a dictionary with object types as keys and lists of objects as values.
    """
    # Set the device group context - need to find the actual device group object
    device_groups = panorama.DeviceGroup.refreshall(pano)
    dg = None
    for dg_obj in device_groups:
        if dg_obj.name == device_group:
            dg = dg_obj
            break
    
    if dg is None:
        print(f"WARNING: Device group '{device_group}' not found")
        return {
            "address_objects": [],
            "address_groups": [],
            "service_objects": [],
            "service_groups": [],
            "application_objects": [],
            "application_groups": [],
            "security_profiles": [],
            "tags": [],
            "other_objects": [],
        }
    
    # Ensure device group is in the Panorama hierarchy
    if dg.parent is None:
        pano.add(dg)
    
    print(f"DEBUG: Fetching objects from device group '{device_group}' (parent: {dg.parent})")
    
    objects_data: dict[str, list[dict[str, Any]]] = {
        "address_objects": [],
        "address_groups": [],
        "service_objects": [],
        "service_groups": [],
        "application_objects": [],
        "application_groups": [],
        "security_profiles": [],
        "tags": [],
        "other_objects": [],
    }
    
    try:
        # Fetch address objects
        from panos.objects import AddressObject
        address_objects = AddressObject.refreshall(dg)
        print(f"DEBUG: Found {len(address_objects)} address objects in device group {device_group}")
        objects_data["address_objects"] = []
        for obj in address_objects:
            try:
                obj_dict = {
                    "name": getattr(obj, 'name', ''),
                    "value": getattr(obj, 'value', ''),
                    "type": getattr(obj, 'type', ''),
                    "description": getattr(obj, 'description', '') or "",
                    "tags": getattr(obj, 'tags', []) or [],
                }
                # Try to get value from different possible attributes
                if not obj_dict["value"]:
                    obj_dict["value"] = getattr(obj, 'ip_netmask', '') or getattr(obj, 'ip_range', '') or getattr(obj, 'fqdn', '') or ''
                objects_data["address_objects"].append(obj_dict)
                print(f"  - {obj_dict['name']}: {obj_dict['value']} (type: {obj_dict['type']})")
            except Exception as e:
                print(f"  ERROR processing address object: {e}")
                import traceback
                traceback.print_exc()
    except Exception as e:
        objects_data["address_objects"] = []
        print(f"ERROR fetching address objects from {device_group}: {e}")
        import traceback
        traceback.print_exc()
    
    try:
        # Fetch tags from device group
        from panos.objects import Tag
        tags = Tag.refreshall(dg)
        objects_data["tags"] = [
            {
                "name": tag.name,
                "color": tag.color or "",
                "comments": tag.comments or "",
            }
            for tag in tags
        ]
    except Exception as e:
        objects_data["tags"] = []
        print(f"Error fetching tags from {device_group}: {e}")
    
    try:
        # Fetch address groups
        from panos.objects import AddressGroup
        address_groups = AddressGroup.refreshall(dg)
        print(f"DEBUG: Found {len(address_groups)} address groups in device group {device_group}")
        objects_data["address_groups"] = [
            {
                "name": obj.name,
                "static_value": obj.static_value or [],
                "dynamic_value": obj.dynamic_value or [],
                "description": obj.description or "",
                "tags": obj.tags or [],
            }
            for obj in address_groups
        ]
    except Exception as e:
        objects_data["address_groups"] = []
        print(f"ERROR fetching address groups from {device_group}: {e}")
        import traceback
        traceback.print_exc()
    
    try:
        # Fetch service objects
        from panos.objects import ServiceObject
        service_objects = ServiceObject.refreshall(dg)
        objects_data["service_objects"] = [
            {
                "name": obj.name,
                "protocol": obj.protocol or "",
                "source_port": obj.source_port or "",
                "destination_port": obj.destination_port or "",
                "description": obj.description or "",
                "tags": obj.tags or [],
            }
            for obj in service_objects
        ]
    except Exception as e:
        objects_data["service_objects"] = []
    
    try:
        # Fetch service groups
        from panos.objects import ServiceGroup
        service_groups = ServiceGroup.refreshall(dg)
        objects_data["service_groups"] = [
            {
                "name": obj.name,
                "value": obj.value or [],
                "description": obj.description or "",
                "tags": obj.tags or [],
            }
            for obj in service_groups
        ]
    except Exception as e:
        objects_data["service_groups"] = []
    
    try:
        # Fetch application objects
        from panos.objects import ApplicationObject
        application_objects = ApplicationObject.refreshall(dg)
        objects_data["application_objects"] = [
            {
                "name": obj.name,
                "default_port": obj.default_port or "",
                "description": obj.description or "",
                "tags": obj.tags or [],
            }
            for obj in application_objects
        ]
    except Exception as e:
        objects_data["application_objects"] = []
    
    try:
        # Fetch application groups
        from panos.objects import ApplicationGroup
        application_groups = ApplicationGroup.refreshall(dg)
        objects_data["application_groups"] = [
            {
                "name": obj.name,
                "value": obj.value or [],
                "description": obj.description or "",
                "tags": obj.tags or [],
            }
            for obj in application_groups
        ]
    except Exception as e:
        objects_data["application_groups"] = []
    
    try:
        # Fetch security profiles (antivirus, anti-spyware, vulnerability, etc.)
        from panos.policies import AntivirusProfile, AntiSpywareProfile, VulnerabilityProfile
        security_profiles = []
        
        try:
            av_profiles = AntivirusProfile.refreshall(dg)
            security_profiles.extend([{"type": "antivirus", "name": p.name} for p in av_profiles])
        except Exception:
            pass
        
        try:
            asp_profiles = AntiSpywareProfile.refreshall(dg)
            security_profiles.extend([{"type": "anti-spyware", "name": p.name} for p in asp_profiles])
        except Exception:
            pass
        
        try:
            vuln_profiles = VulnerabilityProfile.refreshall(dg)
            security_profiles.extend([{"type": "vulnerability", "name": p.name} for p in vuln_profiles])
        except Exception:
            pass
        
        objects_data["security_profiles"] = security_profiles
    except Exception:
        objects_data["security_profiles"] = []
    
    return objects_data


def fetch_all_data(hostname: str, username: str, password: str) -> dict[str, Any]:
    """Main entry point: Connect to Panorama and fetch all device groups and their objects.
    
    Returns a dictionary with the following structure:
    {
        "hostname": "...",
        "fetched_at": "ISO timestamp",
        "shared_objects": {
            "address_objects": [...],
            "address_groups": [...],
            ...
        },
        "tags": [...],
        "device_groups": [
            {
                "name": "device-group-name",
                "objects": {
                    "address_objects": [...],
                    "address_groups": [...],
                    ...
                }
            }
        ]
    }
    """
    pano = connect(hostname, username, password)
    
    # Fetch shared objects (at Panorama level, not in device groups)
    # This includes tags in shared context
    shared_objects = get_shared_objects(pano)
    
    # Fetch device groups and their objects
    device_group_names = get_device_groups(pano)
    
    result = {
        "hostname": hostname,
        "fetched_at": datetime.now().isoformat(),
        "shared_objects": shared_objects,
        "device_groups": [],
    }
    
    for dg_name in device_group_names:
        try:
            objects = get_objects_in_device_group(pano, dg_name)
            result["device_groups"].append({
                "name": dg_name,
                "objects": objects,
            })
        except Exception as e:
            # If we can't fetch objects for a device group, still include it with empty objects
            result["device_groups"].append({
                "name": dg_name,
                "objects": {},
                "error": str(e),
            })
    
    return result
