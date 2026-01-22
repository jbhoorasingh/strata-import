"""Textual TUI for staging Palo Alto Strata address objects."""

from __future__ import annotations

from pathlib import Path
from datetime import datetime
from itertools import count

from textual.app import App, ComposeResult
from textual.containers import Container, Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import (
    Button,
    DataTable,
    DirectoryTree,
    Footer,
    Header,
    Input,
    Static,
    TextArea,
    Tree,
)
from textual_autocomplete import PathAutoComplete

from ..core.address_models import AddressEntry, AddressType
from ..core.ingest import ingest_csv, ingest_paste
from ..core.persistence import save_staged_entries, load_staged_entries, DEFAULT_STAGED_FILE
from ..core.validators import apply_address_group_type_rules, validate_entry


class PasteScreen(ModalScreen[str | None]):
    """Modal for pasting values or CSV rows."""

    def compose(self) -> ComposeResult:
        yield Container(
            TextArea(id="paste_area"),
            Horizontal(
                Button("Stage", id="stage_paste", variant="primary"),
                Button("Cancel", id="cancel_paste"),
            ),
        )

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "cancel_paste":
            self.dismiss(None)
            return
        if event.button.id == "stage_paste":
            text_area = self.query_one("#paste_area", TextArea)
            self.dismiss(text_area.text)


class MessageScreen(ModalScreen[None]):
    """Simple message modal."""

    def __init__(self, message: str) -> None:
        super().__init__()
        self.message = message

    def compose(self) -> ComposeResult:
        yield Container(
            Static(self.message),
            Horizontal(
                Button("Close", id="close_message", variant="primary"),
            ),
        )

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "close_message":
            self.dismiss(None)


class FilePickerScreen(ModalScreen[str | None]):
    """Modal file picker for CSV selection."""

    def __init__(self, root: Path) -> None:
        super().__init__()
        self.root = root

    def compose(self) -> ComposeResult:
        yield Container(
            DirectoryTree(self.root, id="file_picker_tree"),
            Horizontal(
                Button("Cancel", id="cancel_picker"),
            ),
        )

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "cancel_picker":
            self.dismiss(None)

    def on_directory_tree_file_selected(
        self, event: DirectoryTree.FileSelected
    ) -> None:
        self.dismiss(str(event.path))


class EditEntryScreen(ModalScreen[AddressEntry | None]):
    """Modal for editing a staged entry."""

    def __init__(self, entry: AddressEntry) -> None:
        super().__init__()
        self.entry = entry

    def compose(self) -> ComposeResult:
        yield Container(
            Input(value=self.entry.value, id="edit_value", placeholder="value"),
            Input(value=self.entry.name or "", id="edit_name", placeholder="name"),
            Input(
                value=self.entry.address_group or "",
                id="edit_groups",
                placeholder="address_group (| separated)",
            ),
            Input(
                value=self.entry.tags or "",
                id="edit_tags",
                placeholder="tags (| separated)",
            ),
            Input(
                value=self.entry.device_group or "",
                id="edit_device_group",
                placeholder="device_group",
            ),
            Horizontal(
                Button("Save", id="save_entry", variant="primary"),
                Button("Cancel", id="cancel_entry"),
            ),
        )

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "cancel_entry":
            self.dismiss(None)
            return
        if event.button.id == "save_entry":
            self.entry.value = self.query_one("#edit_value", Input).value
            self.entry.name = self.query_one("#edit_name", Input).value or None
            self.entry.address_group = (
                self.query_one("#edit_groups", Input).value or None
            )
            self.entry.tags = self.query_one("#edit_tags", Input).value or None
            self.entry.device_group = (
                self.query_one("#edit_device_group", Input).value or None
            )
            self.dismiss(self.entry)


class AddressImportApp(App):
    """Textual TUI for staging address objects."""

    BINDINGS = [("e", "edit_row", "Edit selected")]
    CSS = """
    Screen {
        layout: horizontal;
    }
    #sidebar {
        width: 24;
        min-width: 24;
        max-width: 30;
        border-right: solid $panel;
        background: $surface;
    }
    #top_controls {
        height: auto;
        padding: 1 1;
        border-bottom: solid $panel;
        background: $surface;
    }
    #path_row, #action_row {
        height: auto;
        padding: 0 0 1 0;
        width: 1fr;
    }
    #csv_path {
        width: 1fr;
    }
    #main_panel {
        width: 1fr;
        background: $surface-darken-1;
    }
    #batch_summary {
        height: auto;
        min-height: 2;
        padding: 1 1;
        color: $success;
        background: $surface;
        border-bottom: solid $panel;
    }
    #entries_table {
        height: 1fr;
    }
    """

    def __init__(self) -> None:
        super().__init__()
        self.entries: list[AddressEntry] = []
        self._batch_counter = count(1)
        self._view_only = False
        self._row_key_map: dict[str, AddressEntry] = {}
        self._row_keys: list[str] = []
        self._last_load_label: str | None = None

    def compose(self) -> ComposeResult:
        yield Header()
        csv_input = Input(placeholder="CSV path", id="csv_path")
        yield Container(Tree("Menu", id="sidebar_menu"), id="sidebar")
        yield Vertical(
            Container(
                Horizontal(
                    csv_input,
                    Button("Browse", id="browse_csv"),
                    Button("Load CSV", id="load_csv", variant="primary"),
                    id="path_row",
                ),
                Horizontal(
                    Button("Paste", id="open_paste"),
                    Button("Remove Batch", id="remove_batch"),
                    id="action_row",
                ),
                id="top_controls",
            ),
            PathAutoComplete(target=csv_input, path="."),
            Static("", id="batch_summary"),
            DataTable(id="entries_table"),
            id="main_panel",
        )
        yield Footer()

    def on_mount(self) -> None:
        self._build_menu()
        self._apply_view_mode()
        table = self.query_one("#entries_table", DataTable)
        table.cursor_type = "row"
        table.add_columns(
            "Batch",
            "Row",
            "Status",
            "Value",
            "Type",
            "Name",
            "Address Groups",
            "Tags",
            "Device Group",
            "Errors",
        )
        self._load_existing_staged()
        self._refresh_load_summary()

    def _build_menu(self) -> None:
        tree = self.query_one("#sidebar_menu", Tree)
        tree.show_root = False

        import_node = tree.root.add("Import")
        addresses_node = import_node.add("Addresses")
        addresses_node.add_leaf("CSV")
        addresses_node.add_leaf("Paste")
        addresses_node.add_leaf("View Objects")

        push_node = tree.root.add("Push")
        push_node.add_leaf("Panorama")
        push_node.add_leaf("Stata Cloud Manager (soon)")
        push_node.add_leaf("Firewall (soon)")

        tree.root.add_leaf("Credits")

        tree.root.expand()
        import_node.expand()
        addresses_node.expand()
        push_node.expand()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "browse_csv":
            self.push_screen(
                FilePickerScreen(Path.cwd()), self._handle_file_pick
            )
        if event.button.id == "load_csv":
            path = self.query_one("#csv_path", Input).value.strip()
            if not path:
                return
            self._load_csv(path)
        if event.button.id == "open_paste":
            self.push_screen(PasteScreen(), self._handle_paste_result)
        if event.button.id == "remove_batch":
            self._remove_selected_batch()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id == "csv_path":
            path = event.value.strip()
            if not path:
                return
            self._load_csv(path)

    def on_tree_node_selected(self, event: Tree.NodeSelected) -> None:
        label = event.node.label.plain if event.node else ""
        if label == "CSV":
            self._set_view_mode(False)
            self.query_one("#csv_path", Input).focus()
            return
        if label == "Paste":
            self._set_view_mode(False)
            self.push_screen(PasteScreen(), self._handle_paste_result)
            return
        if label == "View Objects":
            self._set_view_mode(True)
            self._refresh_table()
            return
        if label == "Credits":
            self.push_screen(
                MessageScreen(
                    "Palo Alto Strata Object Import Utility\n"
                    "Built with Textual."
                )
            )

    def action_edit_row(self) -> None:
        table = self.query_one("#entries_table", DataTable)
        if table.cursor_row is None:
            return
        row_key = self._get_selected_row_key(table.cursor_row)
        if row_key is None:
            return
        entry = self._entry_by_key(row_key)
        if entry is None:
            return
        self.push_screen(EditEntryScreen(entry), self._handle_edit_result)

    def _entry_by_key(self, row_key: str | None) -> AddressEntry | None:
        if row_key is None:
            return None
        return self._row_key_map.get(row_key)

    def _load_csv(self, path: str) -> None:
        if not Path(path).exists():
            self.push_screen(
                MessageScreen(f"CSV path not found: {path}")
            )
            return
        self._set_view_mode(False)
        self._last_load_label = Path(path).name
        batch_id = self._next_batch_id(Path(path).name)
        new_entries = ingest_csv(path, batch_id=batch_id)
        self.entries.extend(new_entries)
        self._refresh_table()
        self._refresh_load_summary()
        self._save_staged()
        # Show confirmation
        count = len(new_entries)
        errors = sum(1 for e in new_entries if e.errors)
        self.notify(
            f"Loaded {count} objects from {Path(path).name}" +
            (f" ({errors} with errors)" if errors else ""),
            title="CSV Loaded",
            timeout=3,
        )

    def _handle_paste_result(self, text: str | None) -> None:
        if not text:
            return
        self._set_view_mode(False)
        self._last_load_label = "Paste"
        batch_id = self._next_batch_id("paste")
        new_entries = ingest_paste(text, batch_id=batch_id)
        self.entries.extend(new_entries)
        self._refresh_table()
        self._refresh_load_summary()
        self._save_staged()
        # Show confirmation
        count = len(new_entries)
        errors = sum(1 for e in new_entries if e.errors)
        self.notify(
            f"Loaded {count} objects from paste" +
            (f" ({errors} with errors)" if errors else ""),
            title="Paste Loaded",
            timeout=3,
        )

    def _handle_edit_result(self, entry: AddressEntry | None) -> None:
        if entry is None:
            return
        self._revalidate_entries()
        self._refresh_table()
        self._save_staged()

    def _revalidate_entries(self) -> None:
        for entry in self.entries:
            entry.errors.clear()
            entry.detected_type = AddressType.UNKNOWN
            validate_entry(entry).with_defaults()
        apply_address_group_type_rules(self.entries)

    def _refresh_table(self) -> None:
        table = self.query_one("#entries_table", DataTable)
        table.clear()
        self._row_key_map = {}
        self._row_keys = []
        for entry in self.entries:
            row_key = f"{entry.batch_id or 'batch'}:{entry.row_index or ''}:{id(entry)}"
            self._row_key_map[row_key] = entry
            self._row_keys.append(row_key)
            table.add_row(
                entry.batch_id or "",
                str(entry.row_index or ""),
                "ERROR" if entry.errors else "OK",
                entry.value,
                entry.detected_type.value,
                entry.name or "",
                " | ".join(entry.address_groups),
                " | ".join(entry.tag_list),
                entry.device_group or "",
                "; ".join(entry.errors),
                key=row_key,
            )
        self._refresh_load_summary()

    def _refresh_batch_summary(self) -> None:
        summary = self.query_one("#batch_summary", Static)
        batches = sorted({entry.batch_id for entry in self.entries if entry.batch_id})
        if not batches:
            summary.update("")
            return
        summary.update("Batches: " + ", ".join(batches))

    def _refresh_load_summary(self) -> None:
        summary = self.query_one("#batch_summary", Static)
        if not self.entries:
            summary.update("No staged objects yet. Load a CSV or Paste values to begin.")
            return
        total = len(self.entries)
        errors = sum(1 for entry in self.entries if entry.errors)
        type_counts: dict[str, int] = {}
        for entry in self.entries:
            type_counts[entry.detected_type.value] = (
                type_counts.get(entry.detected_type.value, 0) + 1
            )
        types_text = ", ".join(
            f"{key}: {count}" for key, count in sorted(type_counts.items())
        )
        label = self._last_load_label or "Staged"
        error_text = f"Errors: {errors}" if errors else "No errors"
        summary.update(
            f"Loaded: {label} | Total: {total} objects | {error_text} | {types_text}"
        )

    def _next_batch_id(self, label: str) -> str:
        counter = next(self._batch_counter)
        timestamp = datetime.now().strftime("%H%M%S")
        safe_label = label.replace(" ", "_")
        return f"{counter}-{safe_label}-{timestamp}"

    def _save_staged(self) -> None:
        """Save all staged entries to JSON file."""
        try:
            path = save_staged_entries(self.entries)
            self.log(f"Saved staged data to {path}")
        except Exception as e:
            self.notify(f"Failed to save: {e}", title="Save Error", severity="error")

    def _load_existing_staged(self) -> None:
        """Load previously staged entries if they exist."""
        try:
            existing = load_staged_entries()
            if existing:
                self.entries = existing
                self._last_load_label = "Previous session"
                self._refresh_table()
                self._refresh_load_summary()
                self.notify(
                    f"Restored {len(existing)} objects from previous session",
                    title="Session Restored",
                    timeout=3,
                )
        except Exception as e:
            self.log(f"Could not load existing staged data: {e}")

    def _remove_selected_batch(self) -> None:
        table = self.query_one("#entries_table", DataTable)
        if table.cursor_row is None:
            self.notify("Select a row first", title="No Selection", severity="warning")
            return
        row_key = self._get_selected_row_key(table.cursor_row)
        if row_key is None:
            return
        entry = self._entry_by_key(row_key)
        if entry is None or not entry.batch_id:
            return
        batch_id = entry.batch_id
        removed_count = sum(1 for e in self.entries if e.batch_id == batch_id)
        self.entries = [e for e in self.entries if e.batch_id != batch_id]
        self._refresh_table()
        self._save_staged()
        self.notify(
            f"Removed {removed_count} objects from batch",
            title="Batch Removed",
            timeout=3,
        )

    def _get_selected_row_key(self, cursor_row: int | None) -> str | None:
        if cursor_row is None:
            return None
        if cursor_row < 0 or cursor_row >= len(self._row_keys):
            return None
        return self._row_keys[cursor_row]

    def _set_view_mode(self, view_only: bool) -> None:
        if self._view_only == view_only:
            return
        self._view_only = view_only
        self._apply_view_mode()

    def _apply_view_mode(self) -> None:
        top_controls = self.query_one("#top_controls", Container)
        if self._view_only:
            top_controls.display = False
        else:
            top_controls.display = True

    def _handle_file_pick(self, path: str | None) -> None:
        if not path:
            return
        self.query_one("#csv_path", Input).value = path
        self.query_one("#csv_path", Input).focus()


def run() -> None:
    AddressImportApp().run()


if __name__ == "__main__":
    run()
