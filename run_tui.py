"""Run the TUI without requiring package installation."""

from __future__ import annotations

import sys
from pathlib import Path


def main() -> None:
    repo_root = Path(__file__).resolve().parent
    src_path = repo_root / "src"
    if src_path.is_dir():
        sys.path.insert(0, str(src_path))

    try:
        from pa_strata_object_import_util.tui.__main__ import main as tui_main
    except ModuleNotFoundError as exc:
        print(
            "Unable to import the app. Make sure you're running this from the repo "
            "root and that the 'src' directory exists.",
            file=sys.stderr,
        )
        raise SystemExit(1) from exc

    tui_main()


if __name__ == "__main__":
    main()
