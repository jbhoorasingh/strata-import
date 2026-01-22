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
    if importlib.util.find_spec("textual") is None:
        print(_missing_dependency_message("textual"), file=sys.stderr)
        raise SystemExit(1)
    if importlib.util.find_spec("textual_autocomplete") is None:
        print(_missing_dependency_message("textual-autocomplete"), file=sys.stderr)
        raise SystemExit(1)

    from .app import run

    run()


if __name__ == "__main__":
    main()
