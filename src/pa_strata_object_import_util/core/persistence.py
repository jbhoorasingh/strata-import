"""Persistence layer for staged address objects."""

from __future__ import annotations

import json
import base64
from datetime import datetime
from pathlib import Path
from typing import Iterable

from cryptography.fernet import Fernet

from .address_models import AddressEntry


DEFAULT_STAGED_FILE = "data/staged_addresses.json"
DEFAULT_CREDENTIALS_FILE = "data/connection_credentials.json"
DEFAULT_KEY_FILE = "data/.encryption_key"


def _get_or_create_encryption_key(key_path: str | Path = DEFAULT_KEY_FILE) -> bytes:
    """Get existing encryption key or create a new one.
    
    The key is generated using Fernet and stored in a file with restricted permissions.
    If the key file doesn't exist, a new key is generated and saved.
    """
    key_path = Path(key_path)
    
    # If key file exists, load it
    if key_path.exists():
        with key_path.open("rb") as f:
            return f.read()
    
    # Generate a new key using Fernet
    key = Fernet.generate_key()
    
    # Ensure parent directory exists
    key_path.parent.mkdir(parents=True, exist_ok=True)
    
    # Save the key (with restricted permissions)
    key_path.write_bytes(key)
    key_path.chmod(0o600)  # Read/write for owner only
    
    return key


def _get_fernet(key_path: str | Path = DEFAULT_KEY_FILE) -> Fernet:
    """Get a Fernet cipher instance for encryption/decryption."""
    key = _get_or_create_encryption_key(key_path)
    return Fernet(key)


def _encrypt_password(password: str, key_path: str | Path = DEFAULT_KEY_FILE) -> str:
    """Encrypt a password using Fernet."""
    fernet = _get_fernet(key_path)
    encrypted = fernet.encrypt(password.encode('utf-8'))
    return base64.b64encode(encrypted).decode('utf-8')


def _decrypt_password(encrypted_password: str, key_path: str | Path = DEFAULT_KEY_FILE) -> str:
    """Decrypt a password using Fernet."""
    try:
        fernet = _get_fernet(key_path)
        encrypted_bytes = base64.b64decode(encrypted_password.encode('utf-8'))
        decrypted = fernet.decrypt(encrypted_bytes)
        return decrypted.decode('utf-8')
    except Exception:
        # If decryption fails, might be plain text (backward compatibility)
        # Try to return as-is, but log a warning
        return encrypted_password


def save_staged_entries(
    entries: Iterable[AddressEntry],
    path: str | Path = DEFAULT_STAGED_FILE,
) -> Path:
    """Save staged entries to a JSON file."""
    path = Path(path)
    # Ensure parent directory exists
    path.parent.mkdir(parents=True, exist_ok=True)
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


def save_connection_credentials(
    hostname: str,
    username: str,
    password: str,
    path: str | Path = DEFAULT_CREDENTIALS_FILE,
) -> Path:
    """Save connection credentials to a JSON file.
    
    The password is encrypted using Fernet symmetric encryption before storage.
    """
    path = Path(path)
    # Ensure parent directory exists
    path.parent.mkdir(parents=True, exist_ok=True)
    
    # Encrypt the password
    encrypted_password = _encrypt_password(password)
    
    data = {
        "hostname": hostname,
        "username": username,
        "password": encrypted_password,
        "encrypted": True,  # Flag to indicate encryption
        "saved_at": datetime.now().isoformat(),
    }
    with path.open("w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2)
    # Restrict file permissions
    path.chmod(0o600)  # Read/write for owner only
    return path


def load_connection_credentials(
    path: str | Path = DEFAULT_CREDENTIALS_FILE,
) -> dict[str, str] | None:
    """Load connection credentials from a JSON file.
    
    The password is automatically decrypted if it was stored encrypted.
    Supports backward compatibility with plain text passwords.
    
    Returns:
        Dictionary with 'hostname', 'username', 'password' keys, or None if file doesn't exist
    """
    path = Path(path)
    if not path.exists():
        return None
    with path.open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    
    password = data.get("password", "")
    
    # Check if password is encrypted (new format) or plain text (old format)
    is_encrypted = data.get("encrypted", False)
    if is_encrypted:
        # Decrypt the password
        password = _decrypt_password(password)
    # If not encrypted, use as-is (backward compatibility)
    
    return {
        "hostname": data.get("hostname", ""),
        "username": data.get("username", ""),
        "password": password,
    }
