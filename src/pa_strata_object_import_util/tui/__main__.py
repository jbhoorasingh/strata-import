"""Module entrypoint for the TUI."""

from __future__ import annotations

import importlib.util
import sys


def _missing_dependency_message(module_name: str) -> str:
    return (
        f"Missing dependency: {module_name}. "
        "Activate your venv and run: pip install -r requirements.txt"
    )


def main() -> None:
    # Check for all required dependencies
    required_modules = [
        ("textual", "textual"),
        ("textual_autocomplete", "textual-autocomplete"),
        ("panos", "pan-os-python"),
        ("cryptography", "cryptography"),
    ]
    
    missing = []
    for module_name, package_name in required_modules:
        if importlib.util.find_spec(module_name) is None:
            missing.append(package_name)
    
    if missing:
        missing_list = ", ".join(missing)
        print(
            f"Missing dependencies: {missing_list}. "
            "Activate your venv and run: pip install -r requirements.txt",
            file=sys.stderr,
        )
        raise SystemExit(1)

    from .app import run

    run()


if __name__ == "__main__":
    main()
