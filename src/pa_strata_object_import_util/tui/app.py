"""Textual TUI for staging Palo Alto Strata address objects."""

from __future__ import annotations

from pathlib import Path
from datetime import datetime
from itertools import count

from textual.app import App, ComposeResult
from textual.containers import Container, Horizontal, ScrollableContainer, Vertical
from textual.screen import ModalScreen
from textual.widgets import (
    Button,
    DataTable,
    DirectoryTree,
    Footer,
    Header,
    Input,
    ProgressBar,
    Static,
    Tabs,
    TextArea,
    Tree,
)
from textual_autocomplete import PathAutoComplete

from ..core.address_models import AddressEntry, AddressType
from ..core.ingest import ingest_csv, ingest_paste
from ..core.persistence import (
    save_staged_entries,
    load_staged_entries,
    DEFAULT_STAGED_FILE,
    DEFAULT_CREDENTIALS_FILE,
    save_connection_credentials,
    load_connection_credentials,
)
from ..core.validators import apply_address_group_type_rules, validate_entry
from ..core.panorama_client import fetch_all_data
from ..core.reconcile import reconcile_addresses, ReconciliationResult
from ..core.push import push_to_panorama, PushResult
from ..core.panorama_client import connect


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


class MessageScreen(ModalScreen[bool | None]):
    """Simple message modal."""

    def __init__(self, message: str, show_confirm: bool = False, show_retry: bool = False) -> None:
        super().__init__()
        self.message = message
        self.show_confirm = show_confirm
        self.show_retry = show_retry

    def compose(self) -> ComposeResult:
        buttons = []
        if self.show_confirm:
            buttons.append(Button("Yes", id="confirm_message", variant="primary"))
            buttons.append(Button("No", id="cancel_message"))
        elif self.show_retry:
            buttons.append(Button("Retry", id="retry_message", variant="primary"))
            buttons.append(Button("Close", id="close_message"))
        else:
            buttons.append(Button("Close", id="close_message", variant="primary"))
        
        yield Container(
            Static(self.message),
            Horizontal(*buttons),
        )

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "close_message":
            self.dismiss(None)
        elif event.button.id == "confirm_message":
            self.dismiss(True)
        elif event.button.id == "cancel_message":
            self.dismiss(False)
        elif event.button.id == "retry_message":
            self.dismiss(True)  # Return True to indicate retry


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


class ConnectionScreen(ModalScreen[dict[str, str] | None]):
    """Modal for connecting to Panorama with credentials."""

    def compose(self) -> ComposeResult:
        yield Container(
            Static("Connect to Panorama", id="connection_title"),
            Input(placeholder="Hostname or IP", id="hostname_input"),
            Input(placeholder="Username", id="username_input"),
            Input(placeholder="Password", id="password_input", password=True),
            Static("", id="connection_status"),
            Horizontal(
                Button("Connect", id="connect_button", variant="primary"),
                Button("Cancel", id="cancel_connection"),
            ),
        )

    def on_mount(self) -> None:
        """Focus the first input when screen mounts."""
        self.query_one("#hostname_input", Input).focus()

    def _attempt_connection(self) -> None:
        """Attempt to connect with current credentials."""
        hostname = self.query_one("#hostname_input", Input).value.strip()
        username = self.query_one("#username_input", Input).value.strip()
        password = self.query_one("#password_input", Input).value
        
        if not hostname or not username or not password:
            status = self.query_one("#connection_status", Static)
            status.update("Please fill in all fields")
            return
        
        # Return credentials to caller (they'll handle the actual connection)
        self.dismiss({
            "hostname": hostname,
            "username": username,
            "password": password,
        })

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "cancel_connection":
            self.dismiss(None)
            return
        if event.button.id == "connect_button":
            self._attempt_connection()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        """Handle Enter key on input fields."""
        if event.input.id == "hostname_input":
            self.query_one("#username_input", Input).focus()
        elif event.input.id == "username_input":
            self.query_one("#password_input", Input).focus()
        elif event.input.id == "password_input":
            self._attempt_connection()


class LoadingScreen(ModalScreen[None]):
    """Modal screen showing progress during Panorama connection."""

    CSS = """
    #loading_logs {
        height: 10;
        border: solid $panel;
        background: $surface-darken-1;
        padding: 1;
        overflow-y: auto;
    }
    """

    def __init__(self, message: str = "Loading...") -> None:
        super().__init__()
        self.message = message
        self.log_messages: list[str] = []

    def compose(self) -> ComposeResult:
        yield Container(
            Static(self.message, id="loading_message"),
            ProgressBar(id="loading_progress", show_percentage=True, total=100),
            Static("", id="loading_logs"),
        )

    def update_progress(self, progress: float, message: str) -> None:
        """Update progress bar and message."""
        self.query_one("#loading_progress", ProgressBar).progress = progress
        self.query_one("#loading_message", Static).update(message)

    def add_log(self, message: str) -> None:
        """Add a log message to the debug area."""
        self.log_messages.append(message)
        # Keep only last 20 messages
        if len(self.log_messages) > 20:
            self.log_messages.pop(0)
        # Update the log display
        log_text = "\n".join(self.log_messages)
        self.query_one("#loading_logs", Static).update(log_text)


class JsonViewScreen(ModalScreen[None]):
    """Modal for displaying JSON data (automatically saved)."""

    def __init__(self, json_data: dict, hostname: str, saved_path: Path | None = None) -> None:
        super().__init__()
        self.json_data = json_data
        self.hostname = hostname
        self.saved_path = saved_path

    def compose(self) -> ComposeResult:
        import json
        json_text = json.dumps(self.json_data, indent=2)
        save_status = f"Saved to: {self.saved_path}" if self.saved_path else "Saving..."
        yield Container(
            Static(f"Panorama Data: {self.hostname}", id="json_title"),
            Static(save_status, id="save_status"),
            TextArea(json_text, id="json_display", language="json", read_only=True),
            Horizontal(
                Button("Close", id="close_json", variant="primary"),
            ),
        )

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "close_json":
            self.dismiss(None)


class PushProgressScreen(ModalScreen[None]):
    """Modal screen showing progress during push operation."""

    CSS = """
    #push_logs_container {
        height: 20;
        border: solid $panel;
        background: $surface-darken-1;
        padding: 1;
    }
    #push_logs {
        height: 1fr;
        overflow-y: auto;
    }
    """

    def __init__(self, title: str = "Pushing to Panorama...") -> None:
        super().__init__()
        self.title_text = title
        self.log_messages: list[str] = []
        self.max_log_lines = 1000  # Keep more lines, allow scrolling

    def compose(self) -> ComposeResult:
        yield Container(
            Static(self.title_text, id="push_title"),
            ProgressBar(id="push_progress", show_eta=False),
            Static("", id="push_status"),
            ScrollableContainer(
                Static("", id="push_logs"),
                id="push_logs_container",
            ),
            Horizontal(
                Button("Cancel", id="cancel_push"),
            ),
        )

    def update_progress(self, progress: int, status: str) -> None:
        """Update progress bar and status text."""
        self.query_one("#push_progress", ProgressBar).progress = progress
        self.query_one("#push_status", Static).update(status)

    def add_log(self, message: str) -> None:
        """Add a log message."""
        self.log_messages.append(message)
        # Keep only last N messages to prevent memory issues
        if len(self.log_messages) > self.max_log_lines:
            self.log_messages.pop(0)
        # Update the log display
        log_text = "\n".join(self.log_messages)
        log_widget = self.query_one("#push_logs", Static)
        log_widget.update(log_text)
        # Auto-scroll to bottom by scrolling the container
        try:
            container = self.query_one("#push_logs_container", ScrollableContainer)
            # Scroll to bottom
            container.scroll_end(animate=False)
        except Exception:
            pass  # Ignore if scrolling fails

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "cancel_push":
            # TODO: Implement cancellation
            self.dismiss(None)


class PushResultsScreen(ModalScreen[None]):
    """Modal screen showing push operation results."""

    def __init__(self, result: PushResult) -> None:
        super().__init__()
        self.result = result

    def compose(self) -> ComposeResult:
        # Build summary
        summary_parts = []
        if self.result.tags_created > 0:
            summary_parts.append(f"[green]{self.result.tags_created}[/green] tags created")
        if self.result.addresses_created > 0:
            summary_parts.append(f"[green]{self.result.addresses_created}[/green] addresses created")
        if self.result.groups_created > 0:
            summary_parts.append(f"[green]{self.result.groups_created}[/green] groups created")
        if self.result.groups_updated > 0:
            summary_parts.append(f"[cyan]{self.result.groups_updated}[/cyan] groups updated")
        
        if not summary_parts:
            summary = "[yellow]No objects were pushed[/yellow]"
        else:
            summary = " | ".join(summary_parts)
        
        # Build error sections
        error_sections = []
        
        if self.result.tags_failed:
            tag_error_items = [
                Static(f"[bold red]Tags Failed ({len(self.result.tags_failed)})[/bold red]", classes="error_title")
            ]
            tag_error_items.extend([
                Static(f"  • {item.get('tag', 'unknown')}: {item.get('error', 'unknown error')}", classes="error_item")
                for item in self.result.tags_failed[:10]
            ])
            if len(self.result.tags_failed) > 10:
                tag_error_items.append(Static(f"  ... and {len(self.result.tags_failed) - 10} more", classes="error_item"))
            error_sections.append(Container(*tag_error_items, classes="error_section"))
        
        if self.result.addresses_failed:
            addr_error_items = [
                Static(f"[bold red]Addresses Failed ({len(self.result.addresses_failed)})[/bold red]", classes="error_title")
            ]
            addr_error_items.extend([
                Static(f"  • {item.get('address', 'unknown')}: {item.get('error', 'unknown error')}", classes="error_item")
                for item in self.result.addresses_failed[:10]
            ])
            if len(self.result.addresses_failed) > 10:
                addr_error_items.append(Static(f"  ... and {len(self.result.addresses_failed) - 10} more", classes="error_item"))
            error_sections.append(Container(*addr_error_items, classes="error_section"))
        
        if self.result.groups_failed:
            group_error_items = [
                Static(f"[bold red]Groups Failed ({len(self.result.groups_failed)})[/bold red]", classes="error_title")
            ]
            group_error_items.extend([
                Static(f"  • {item.get('group', 'unknown')}: {item.get('error', 'unknown error')}", classes="error_item")
                for item in self.result.groups_failed[:10]
            ])
            if len(self.result.groups_failed) > 10:
                group_error_items.append(Static(f"  ... and {len(self.result.groups_failed) - 10} more", classes="error_item"))
            error_sections.append(Container(*group_error_items, classes="error_section"))
        
        yield Container(
            Static("Push Results", id="push_results_title"),
            Static(summary, id="push_summary"),
            ScrollableContainer(*error_sections, id="push_errors") if error_sections else Static("No errors", id="push_errors"),
            Horizontal(
                Button("Close", id="close_push_results", variant="primary"),
            ),
        )

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "close_push_results":
            self.dismiss(None)


class ReconcileScreen(ModalScreen[ReconciliationResult | None]):
    """Modal for displaying reconciliation results."""

    CSS = """
    #tab_contents {
        height: 1fr;
    }
    .reconcile_table {
        height: 1fr;
    }
    .summary_row {
        border-bottom: solid $panel;
        padding: 1;
    }
    .tab_content {
        height: 1fr;
        display: none;
    }
    .tab_content.active {
        display: block;
    }
    .tab_button {
        margin-right: 1;
    }
    .tab_button.active {
        background: $accent;
    }
    """

    def __init__(self, result: ReconciliationResult) -> None:
        super().__init__()
        self.result = result
        self._active_tab = None

    def compose(self) -> ComposeResult:
        # Summary at top - always show
        summary_text = (
            f"[bold]Summary:[/bold] "
            f"[green]{len(self.result.addresses_to_create)}[/green] to create | "
            f"[yellow]{len(self.result.addresses_existing_by_name)}[/yellow] exist by name | "
            f"[yellow]{len(self.result.addresses_duplicate_value)}[/yellow] duplicate values | "
            f"[red]{len(self.result.validation_failures)}[/red] validation failures | "
            f"[cyan]{len(self.result.address_groups_to_create)}[/cyan] groups to create | "
            f"[cyan]{len(self.result.address_groups_to_update)}[/cyan] groups to update | "
            f"[magenta]{len(self.result.tags_to_create)}[/magenta] tags to create"
        )
        
        # Build tab buttons
        tab_buttons = []
        tab_contents = []
        
        # Tab 1: Validation Failures (show first if any)
        if self.result.validation_failures:
            validation_table = DataTable(id="validation_table", classes="reconcile_table")
            validation_table.add_columns("Name", "Value", "Device Group", "Errors")
            for entry in self.result.validation_failures:
                validation_table.add_row(
                    entry.name or "N/A",
                    entry.value or "N/A",
                    entry.device_group or "Shared",
                    "; ".join(entry.errors) if entry.errors else "Invalid name or value",
                )
            tab_buttons.append(Button(f"Validation Failures ({len(self.result.validation_failures)})", id="tab_validation", classes="tab_button"))
            tab_contents.append(Container(validation_table, id="content_validation", classes="tab_content"))
            if self._active_tab is None:
                self._active_tab = "validation"
        
        # Tab 2: Addresses to Create
        if self.result.addresses_to_create:
            create_table = DataTable(id="create_table", classes="reconcile_table")
            create_table.add_columns("Name", "Value", "Device Group", "Address Groups", "Tags")
            for entry in self.result.addresses_to_create:
                create_table.add_row(
                    entry.name or "N/A",
                    entry.value,
                    entry.device_group or "Shared",
                    " | ".join(entry.address_groups) if entry.address_groups else "",
                    " | ".join(entry.tag_list) if entry.tag_list else "",
                )
            tab_buttons.append(Button(f"To Create ({len(self.result.addresses_to_create)})", id="tab_create", classes="tab_button"))
            tab_contents.append(Container(create_table, id="content_create", classes="tab_content"))
            if self._active_tab is None:
                self._active_tab = "create"
        
        # Tab 3: Existing by Name
        if self.result.addresses_existing_by_name:
            existing_table = DataTable(id="existing_table", classes="reconcile_table")
            existing_table.add_columns("Staged Name", "Staged Value", "Existing Value", "Device Group")
            for item in self.result.addresses_existing_by_name:
                entry = item["staged_entry"]
                existing = item["existing_object"]
                existing_table.add_row(
                    entry.name or "N/A",
                    entry.value,
                    existing.get("value", "N/A"),
                    item["device_group"],
                )
            tab_buttons.append(Button(f"Exist by Name ({len(self.result.addresses_existing_by_name)})", id="tab_existing", classes="tab_button"))
            tab_contents.append(Container(existing_table, id="content_existing", classes="tab_content"))
            if self._active_tab is None:
                self._active_tab = "existing"
        
        # Tab 4: Duplicate Values
        if self.result.addresses_duplicate_value:
            dup_table = DataTable(id="dup_table", classes="reconcile_table")
            dup_table.add_columns("Staged Name", "Value", "Existing Name", "Device Group")
            for item in self.result.addresses_duplicate_value:
                entry = item["staged_entry"]
                existing = item["existing_objects"][0]  # Show first match
                dup_table.add_row(
                    entry.name or "N/A",
                    entry.value,
                    existing.get("name", "N/A"),
                    item["device_group"],
                )
            tab_buttons.append(Button(f"Duplicate Values ({len(self.result.addresses_duplicate_value)})", id="tab_duplicate", classes="tab_button"))
            tab_contents.append(Container(dup_table, id="content_duplicate", classes="tab_content"))
            if self._active_tab is None:
                self._active_tab = "duplicate"
        
        # Tab 5: Address Groups
        groups_total = len(self.result.address_groups_to_create) + len(self.result.address_groups_to_update)
        if groups_total > 0:
            groups_table = DataTable(id="groups_table", classes="reconcile_table")
            groups_table.add_columns("Group Name", "Action", "Device Group", "Details")
            # Groups to create
            for group_name in self.result.address_groups_to_create:
                groups_table.add_row(
                    group_name,
                    "Create",
                    "Shared",  # Default, could be enhanced to track per device group
                    "",
                )
            # Groups to update
            for update in self.result.address_groups_to_update:
                missing_count = len(update["missing_members"])
                details = f"Add {missing_count} member(s): {', '.join(update['missing_members'][:3])}"
                if missing_count > 3:
                    details += f" ... and {missing_count - 3} more"
                groups_table.add_row(
                    update["name"],
                    "Update",
                    update["device_group"],
                    details,
                )
            tab_buttons.append(Button(f"Address Groups ({groups_total})", id="tab_groups", classes="tab_button"))
            tab_contents.append(Container(groups_table, id="content_groups", classes="tab_content"))
            if self._active_tab is None:
                self._active_tab = "groups"
        
        # Tab 6: Tags
        if self.result.tags_to_create:
            tags_table = DataTable(id="tags_table", classes="reconcile_table")
            tags_table.add_columns("Tag Name")
            for tag_name in self.result.tags_to_create:
                tags_table.add_row(tag_name)
            tab_buttons.append(Button(f"Tags ({len(self.result.tags_to_create)})", id="tab_tags", classes="tab_button"))
            tab_contents.append(Container(tags_table, id="content_tags", classes="tab_content"))
            if self._active_tab is None:
                self._active_tab = "tags"
        
        yield Container(
            Static("Reconciliation Results", id="reconcile_title"),
            Static(summary_text, id="reconcile_summary", classes="summary_row"),
            Horizontal(*tab_buttons, id="tab_bar"),
            Container(*tab_contents, id="tab_contents"),
            Horizontal(
                Button("Push to Panorama", id="push_reconcile", variant="primary"),
                Button("Close", id="close_reconcile"),
            ),
        )
    
    def on_mount(self) -> None:
        """Set initial active tab."""
        if self._active_tab:
            self._switch_tab(self._active_tab)
    
    def _switch_tab(self, tab_name: str) -> None:
        """Switch to a different tab."""
        # Hide all tabs
        for content in self.query(".tab_content"):
            content.set_class(False, "active")
            content.display = False
        for button in self.query(".tab_button"):
            button.set_class(False, "active")
        
        # Show selected tab
        try:
            content = self.query_one(f"#content_{tab_name}", Container)
            content.set_class(True, "active")
            content.display = True
            button = self.query_one(f"#tab_{tab_name}", Button)
            button.set_class(True, "active")
            self._active_tab = tab_name
        except Exception as e:
            self.log(f"Error switching to tab {tab_name}: {e}")
    
    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "close_reconcile":
            self.dismiss(None)
        elif event.button.id == "push_reconcile":
            # Return the result so the app can handle the push
            self.dismiss(self.result)
        elif event.button.id.startswith("tab_"):
            tab_name = event.button.id.replace("tab_", "")
            self._switch_tab(tab_name)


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
        self._last_credentials: dict[str, str] | None = None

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
        # Load saved credentials if available
        self._last_credentials = load_connection_credentials()

    def _build_menu(self) -> None:
        tree = self.query_one("#sidebar_menu", Tree)
        tree.show_root = False

        import_node = tree.root.add("Import")
        addresses_node = import_node.add("Addresses")
        addresses_node.add_leaf("CSV")
        addresses_node.add_leaf("Paste")
        addresses_node.add_leaf("View Objects")

        connect_node = tree.root.add("Connect")
        connect_node.add_leaf("Panorama")
        connect_node.add_leaf("Stata Cloud Manager (soon)")
        connect_node.add_leaf("Firewall (soon)")

        reconcile_node = tree.root.add("Reconcile")
        reconcile_node.add_leaf("With Panorama")

        push_node = tree.root.add("Push")
        push_node.add_leaf("To Panorama")

        tree.root.add_leaf("Clear Data")

        tree.root.expand()
        import_node.expand()
        addresses_node.expand()
        connect_node.expand()
        reconcile_node.expand()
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
        if label == "Panorama":
            self.push_screen(ConnectionScreen(), self._handle_connection_result)
            return
        if label == "With Panorama":
            self._handle_reconcile()
            return
        if label == "To Panorama":
            self._handle_push_menu()
            return
        if label == "Clear Data":
            self._handle_clear_data()
            return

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

    def _handle_connection_result(self, credentials: dict[str, str] | None) -> None:
        """Handle the result from ConnectionScreen."""
        if not credentials:
            return
        
        hostname = credentials["hostname"]
        username = credentials["username"]
        password = credentials["password"]
        
        # Save credentials for future use
        try:
            save_connection_credentials(hostname, username, password)
            self._last_credentials = credentials
        except Exception as e:
            self.log(f"Failed to save credentials: {e}")
            # Continue anyway, just won't be saved
        
        # Create a progress screen for the connection process
        self._connect_with_progress(hostname, username, password)
    
    def _connect_with_progress(self, hostname: str, username: str, password: str) -> None:
        """Connect to Panorama with progress updates."""
        # Show loading screen
        loading_screen = LoadingScreen("Connecting to Panorama...")
        self.push_screen(loading_screen)
        
        # Store references
        app = self
        
        def fetch_data() -> dict:
            """Fetch data in background worker."""
            # Wrap everything in try/except to ensure no unhandled exceptions
            try:
                # Update progress: Connecting (5%)
                app.call_from_thread(loading_screen.update_progress, 5, "Connecting to Panorama...")
                app.call_from_thread(loading_screen.add_log, f"Connecting to {hostname}...")
                
                # Import here to avoid issues
                from ..core.panorama_client import connect, get_device_groups, get_shared_objects, get_objects_in_device_group
                from datetime import datetime
                import sys
                from io import StringIO
                
                # Capture print statements
                old_stdout = sys.stdout
                log_capture = StringIO()
                sys.stdout = log_capture
                
                try:
                    # Connect
                    pano = connect(hostname, username, password)
                    app.call_from_thread(loading_screen.add_log, "✓ Connected successfully")
                    app.call_from_thread(loading_screen.update_progress, 10, "Connected, fetching device groups...")
                    
                    # Get device groups (10%)
                    device_group_names = get_device_groups(pano)
                    app.call_from_thread(loading_screen.add_log, f"Found {len(device_group_names)} device groups: {', '.join(device_group_names)}")
                    app.call_from_thread(loading_screen.update_progress, 20, f"Found {len(device_group_names)} device groups, fetching shared objects...")
                    
                    # Get shared objects (includes tags) (5%)
                    shared_objects = get_shared_objects(pano)
                    # Capture any debug output
                    output = log_capture.getvalue()
                    if output:
                        for line in output.strip().split('\n'):
                            if line.strip():
                                app.call_from_thread(loading_screen.add_log, line)
                        log_capture.seek(0)
                        log_capture.truncate(0)
                    
                    app.call_from_thread(loading_screen.add_log, f"Shared objects - Address: {len(shared_objects['address_objects'])}, Groups: {len(shared_objects['address_groups'])}, Tags: {len(shared_objects['tags'])}")
                    app.call_from_thread(loading_screen.update_progress, 25, f"Fetching objects from {len(device_group_names)} device groups...")
                    
                    # Build result structure
                    result = {
                        "hostname": hostname,
                        "fetched_at": datetime.now().isoformat(),
                        "shared_objects": shared_objects,
                        "device_groups": [],
                    }
                    
                    # Fetch objects from each device group
                    total_dgs = len(device_group_names)
                    for idx, dg_name in enumerate(device_group_names):
                        try:
                            progress = 30 + int((idx + 1) / total_dgs * 60)  # 30% to 90%
                            app.call_from_thread(
                                loading_screen.update_progress, 
                                progress, 
                                f"Fetching objects from device group: {dg_name} ({idx + 1}/{total_dgs})"
                            )
                            app.call_from_thread(loading_screen.add_log, f"Fetching from device group: {dg_name}...")
                            objects = get_objects_in_device_group(pano, dg_name)
                            
                            # Capture any debug output
                            output = log_capture.getvalue()
                            if output:
                                for line in output.strip().split('\n'):
                                    if line.strip():
                                        app.call_from_thread(loading_screen.add_log, line)
                                log_capture.seek(0)
                                log_capture.truncate(0)
                            
                            addr_count = len(objects.get('address_objects', []))
                            group_count = len(objects.get('address_groups', []))
                            tag_count = len(objects.get('tags', []))
                            app.call_from_thread(loading_screen.add_log, f"  {dg_name}: {addr_count} addresses, {group_count} groups, {tag_count} tags")
                            
                            result["device_groups"].append({
                                "name": dg_name,
                                "objects": objects,
                            })
                        except Exception as e:
                            app.call_from_thread(loading_screen.add_log, f"  ERROR in {dg_name}: {str(e)}")
                            result["device_groups"].append({
                                "name": dg_name,
                                "objects": {},
                                "error": str(e),
                            })
                    
                    app.call_from_thread(loading_screen.update_progress, 95, "Complete, saving...")
                    app.call_from_thread(loading_screen.add_log, "✓ Data fetch complete")
                    return result
                except Exception as e:
                    # Log the error with more detail
                    error_msg = str(e)
                    error_type = type(e).__name__
                    
                    # Provide user-friendly error messages for common errors
                    if "403" in error_msg or "Invalid Credential" in error_msg or "authentication" in error_msg.lower():
                        user_msg = "Authentication failed. Please check your username and password."
                    elif "timeout" in error_msg.lower() or "connection" in error_msg.lower():
                        user_msg = f"Connection error: {error_msg}"
                    else:
                        user_msg = f"Error: {error_msg}"
                    
                    app.call_from_thread(loading_screen.add_log, f"✗ {user_msg}")
                    app.call_from_thread(loading_screen.add_log, f"Error type: {error_type}")
                    
                    # Re-raise to be caught by worker error handler
                    raise
                finally:
                    sys.stdout = old_stdout
            except Exception as outer_e:
                # Catch any exception that wasn't caught in the inner try block
                # This ensures the worker always reports an error state
                error_msg = str(outer_e)
                error_type = type(outer_e).__name__
                
                try:
                    app.call_from_thread(loading_screen.add_log, f"✗ Error: {error_msg}")
                    app.call_from_thread(loading_screen.add_log, f"Error type: {error_type}")
                except Exception:
                    pass  # If we can't log, continue anyway
                
                # Re-raise to be caught by worker error handler
                raise
        
        # Store references for the check function
        self._panorama_loading_screen = loading_screen
        self._panorama_hostname = hostname
        self._panorama_checking = True
        
        def check_worker() -> None:
            """Check worker state periodically."""
            if not getattr(self, "_panorama_checking", False):
                return
                
            worker = getattr(self, "_panorama_worker", None)
            if not worker:
                return
            
            from textual.worker import WorkerState
            
            if worker.state == WorkerState.SUCCESS:
                # Stop checking
                self._panorama_checking = False
                
                # Dismiss loading screen
                loading_screen.dismiss(None)
                
                # Get result
                try:
                    data = worker.result
                    # Auto-save the file
                    saved_path = self._save_panorama_data(data, hostname)
                    # Display the JSON data
                    self.push_screen(JsonViewScreen(data, hostname, saved_path))
                except Exception as e:
                    error_msg = f"Failed to process data:\n{str(e)}"
                    self.push_screen(MessageScreen(error_msg))
                
                # Clean up
                if hasattr(self, "_panorama_worker"):
                    delattr(self, "_panorama_worker")
                if hasattr(self, "_panorama_loading_screen"):
                    delattr(self, "_panorama_loading_screen")
                if hasattr(self, "_panorama_hostname"):
                    delattr(self, "_panorama_hostname")
            
            elif worker.state == WorkerState.ERROR:
                # Stop checking
                self._panorama_checking = False
                
                # Dismiss loading screen
                try:
                    loading_screen.dismiss(None)
                except Exception:
                    pass  # Screen may already be dismissed
                
                # Get error and format user-friendly message
                try:
                    error = worker.error
                    error_str = str(error) if error else "Unknown error"
                    
                    # Provide user-friendly error messages
                    if "403" in error_str or "Invalid Credential" in error_str or "authentication" in error_str.lower():
                        error_msg = (
                            "Authentication Failed\n\n"
                            "The username or password is incorrect.\n"
                            "Please check your credentials and try again."
                        )
                    elif "timeout" in error_str.lower():
                        error_msg = (
                            "Connection Timeout\n\n"
                            "Could not connect to Panorama within the timeout period.\n"
                            "Please check:\n"
                            "• The hostname/IP address is correct\n"
                            "• The Panorama server is reachable\n"
                            "• Your network connection"
                        )
                    elif "connection" in error_str.lower() or "refused" in error_str.lower():
                        error_msg = (
                            "Connection Failed\n\n"
                            f"Could not connect to Panorama.\n\n"
                            f"Error: {error_str}\n\n"
                            "Please check:\n"
                            "• The hostname/IP address is correct\n"
                            "• The Panorama server is running\n"
                            "• Your network connection"
                        )
                    else:
                        error_msg = (
                            "Failed to Connect to Panorama\n\n"
                            f"Error: {error_str}"
                        )
                    
                    # Show error with retry option, and handle retry by showing connection screen again
                    self.push_screen(MessageScreen(error_msg, show_retry=True), self._handle_connection_error_result)
                except Exception as e:
                    # Fallback error message
                    error_msg = (
                        "Failed to connect to Panorama\n\n"
                        f"An error occurred: {str(e)}"
                    )
                    self.push_screen(MessageScreen(error_msg, show_retry=True), self._handle_connection_error_result)
                
                # Clean up
                try:
                    if hasattr(self, "_panorama_worker"):
                        delattr(self, "_panorama_worker")
                    if hasattr(self, "_panorama_loading_screen"):
                        delattr(self, "_panorama_loading_screen")
                    if hasattr(self, "_panorama_hostname"):
                        delattr(self, "_panorama_hostname")
                except Exception:
                    pass  # Ignore cleanup errors
        
        # Start background worker
        self._panorama_worker = self.run_worker(
            fetch_data,
            thread=True,
            exclusive=True,
            name="panorama_fetch",
        )
        
        # Monitor worker state every 100ms
        self.set_interval(0.1, check_worker)
    
    def _handle_connection_error_result(self, retry: bool | None) -> None:
        """Handle result from connection error message screen."""
        if retry:
            # User clicked "Retry" - show connection screen again
            self.push_screen(ConnectionScreen(), self._handle_connection_result)
    
    def _save_panorama_data(self, data: dict, hostname: str) -> Path:
        """Save Panorama data to file and return the path."""
        import json
        from datetime import datetime
        
        # Create data directory if it doesn't exist
        data_dir = Path("data")
        data_dir.mkdir(exist_ok=True)
        
        # Generate filename with timestamp
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        safe_hostname = hostname.replace(".", "_").replace(":", "_")
        filename = data_dir / f"panorama_{safe_hostname}_{timestamp}.json"
        
        try:
            with filename.open("w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
            return filename
        except Exception as e:
            self.notify(
                f"Failed to save: {e}",
                title="Save Error",
                severity="error",
            )
            raise
    
    def _load_latest_panorama_data(self) -> dict | None:
        """Load the most recent Panorama data file."""
        import json
        from pathlib import Path
        
        data_dir = Path("data")
        if not data_dir.exists():
            return None
        
        # Find all panorama JSON files
        panorama_files = list(data_dir.glob("panorama_*.json"))
        if not panorama_files:
            return None
        
        # Get the most recent file
        latest_file = max(panorama_files, key=lambda p: p.stat().st_mtime)
        
        try:
            with latest_file.open("r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            self.notify(
                f"Failed to load Panorama data: {e}",
                title="Load Error",
                severity="error",
            )
            return None
    
    def _handle_reconcile(self) -> None:
        """Handle reconcile menu selection."""
        # Load staged entries
        staged_entries = load_staged_entries()
        if not staged_entries:
            self.push_screen(
                MessageScreen("No staged entries found. Please import addresses first.")
            )
            return
        
        # Load latest Panorama data
        panorama_data = self._load_latest_panorama_data()
        if not panorama_data:
            self.push_screen(
                MessageScreen(
                    "No Panorama data found. Please connect to Panorama first to fetch data."
                )
            )
            return
        
        # Run reconciliation
        try:
            result = reconcile_addresses(staged_entries, panorama_data)
            # Debug: log the result counts
            self.log(f"Reconciliation: {len(result.addresses_to_create)} to create, "
                    f"{len(result.addresses_existing_by_name)} exist by name, "
                    f"{len(result.addresses_duplicate_value)} duplicate values")
            self.push_screen(ReconcileScreen(result), self._handle_reconcile_result)
        except Exception as e:
            import traceback
            error_msg = f"Failed to reconcile addresses:\n{str(e)}\n\n{traceback.format_exc()}"
            self.push_screen(MessageScreen(error_msg))
    
    def _handle_reconcile_result(self, result: ReconciliationResult | None) -> None:
        """Handle result from ReconcileScreen (push request)."""
        if result is None:
            return  # User closed the screen
        
        # User clicked "Push to Panorama"
        self._handle_push(result)
    
    def _handle_push(self, result: ReconciliationResult) -> None:
        """Handle push operation."""
        # Check if we have credentials
        credentials = self._last_credentials or load_connection_credentials()
        if not credentials:
            self.push_screen(
                MessageScreen(
                    "No connection credentials found. Please connect to Panorama first."
                )
            )
            return
        
        # Check if there's anything to push
        total_to_push = (
            len(result.tags_to_create) +
            len(result.addresses_to_create) +
            len(result.address_groups_to_create) +
            len(result.address_groups_to_update)
        )
        if total_to_push == 0:
            self.push_screen(
                MessageScreen("No objects to push. All objects already exist or have validation errors.")
            )
            return
        
        # Show confirmation
        confirm_msg = (
            f"Push to Panorama?\n\n"
            f"Tags to create: {len(result.tags_to_create)}\n"
            f"Addresses to create: {len(result.addresses_to_create)}\n"
            f"Groups to create: {len(result.address_groups_to_create)}\n"
            f"Groups to update: {len(result.address_groups_to_update)}\n\n"
            f"Host: {credentials['hostname']}"
        )
        self.push_screen(MessageScreen(confirm_msg, show_confirm=True), self._handle_push_confirmation)
        self._pending_push_result = result
        self._pending_push_credentials = credentials
    
    def _handle_push_confirmation(self, confirmed: bool | None) -> None:
        """Handle push confirmation."""
        if not hasattr(self, '_pending_push_result') or not hasattr(self, '_pending_push_credentials'):
            return
        
        result = self._pending_push_result
        credentials = self._pending_push_credentials
        
        # Clear pending
        delattr(self, '_pending_push_result')
        delattr(self, '_pending_push_credentials')
        
        if confirmed is None:
            return  # User closed without confirming
        
        # Start push operation
        self._push_with_progress(result, credentials)
    
    def _push_with_progress(self, result: ReconciliationResult, credentials: dict[str, str]) -> None:
        """Push to Panorama with progress updates."""
        # Show progress screen
        progress_screen = PushProgressScreen("Pushing to Panorama...")
        self.push_screen(progress_screen)
        
        # Store references
        app = self
        
        def push_operation() -> PushResult:
            """Push in background worker."""
            app.call_from_thread(progress_screen.update_progress, 5, "Connecting to Panorama...")
            app.call_from_thread(progress_screen.add_log, f"Connecting to {credentials['hostname']}...")
            
            try:
                # Connect
                from ..core.panorama_client import connect
                pano = connect(credentials['hostname'], credentials['username'], credentials['password'])
                app.call_from_thread(progress_screen.add_log, "✓ Connected successfully")
                app.call_from_thread(progress_screen.update_progress, 10, "Connected, starting push...")
                
                # Push with log callback
                def log_callback(msg: str) -> None:
                    app.call_from_thread(progress_screen.add_log, msg)
                
                # Calculate progress milestones
                total_steps = (
                    (1 if result.tags_to_create else 0) +
                    (1 if result.addresses_to_create else 0) +
                    (1 if result.address_groups_to_create or result.address_groups_to_update else 0)
                )
                step_size = 80 / max(total_steps, 1) if total_steps > 0 else 80
                current_progress = 10
                
                # Push tags
                if result.tags_to_create:
                    app.call_from_thread(progress_screen.update_progress, int(current_progress), "Creating tags...")
                    current_progress += step_size
                
                # Push addresses
                if result.addresses_to_create:
                    app.call_from_thread(progress_screen.update_progress, int(current_progress), "Creating address objects...")
                    current_progress += step_size
                
                # Push groups
                if result.address_groups_to_create or result.address_groups_to_update:
                    app.call_from_thread(progress_screen.update_progress, int(current_progress), "Creating/updating address groups...")
                    current_progress += step_size
                
                # Perform push
                push_result = push_to_panorama(pano, result, log_callback)
                
                app.call_from_thread(progress_screen.update_progress, 95, "Push completed!")
                return push_result
            except Exception as e:
                # Log the error with more detail
                error_msg = str(e)
                error_type = type(e).__name__
                
                # Provide user-friendly error messages for common errors
                if "403" in error_msg or "Invalid Credential" in error_msg or "authentication" in error_msg.lower():
                    user_msg = "Authentication failed. Please check your username and password."
                elif "timeout" in error_msg.lower() or "connection" in error_msg.lower():
                    user_msg = f"Connection error: {error_msg}"
                else:
                    user_msg = f"Error: {error_msg}"
                
                app.call_from_thread(progress_screen.add_log, f"✗ {user_msg}")
                app.call_from_thread(progress_screen.add_log, f"Error type: {error_type}")
                
                # Re-raise to be caught by worker error handler
                raise
        
        # Store references for the check function
        self._push_loading_screen = progress_screen
        self._push_checking = True
        
        # Start background worker
        self._push_worker = self.run_worker(
            push_operation,
            thread=True,
            exclusive=True,
            name="panorama_push",
        )
        
        def check_push_worker() -> None:
            """Check push worker state periodically."""
            if not getattr(self, "_push_checking", False):
                return
                
            worker = getattr(self, "_push_worker", None)
            if not worker:
                return
            
            from textual.worker import WorkerState
            
            if worker.state == WorkerState.SUCCESS:
                # Stop checking
                self._push_checking = False
                
                # Add completion message to logs
                progress_screen.add_log("\n✓ Push operation completed!")
                progress_screen.update_progress(100, "Completed!")
                
                # Wait a moment to let user see the final logs, then dismiss
                def show_results():
                    # Dismiss progress screen
                    progress_screen.dismiss(None)
                    # Get result and show results screen
                    try:
                        push_result = worker.result
                        self.push_screen(PushResultsScreen(push_result))
                    except Exception as e:
                        error_msg = f"Failed to process push results:\n{str(e)}"
                        self.push_screen(MessageScreen(error_msg))
                
                # Schedule dismissal after 2 seconds
                self.set_timer(2.0, show_results)
                
                # Clean up
                if hasattr(self, "_push_worker"):
                    delattr(self, "_push_worker")
                if hasattr(self, "_push_loading_screen"):
                    delattr(self, "_push_loading_screen")
            
            elif worker.state == WorkerState.ERROR:
                # Stop checking
                self._push_checking = False
                
                # Dismiss progress screen
                try:
                    progress_screen.dismiss(None)
                except Exception:
                    pass  # Screen may already be dismissed
                
                # Get error and format user-friendly message
                try:
                    error = worker.error
                    error_str = str(error) if error else "Unknown error"
                    
                    # Provide user-friendly error messages
                    if "403" in error_str or "Invalid Credential" in error_str or "authentication" in error_str.lower():
                        error_msg = (
                            "Authentication Failed\n\n"
                            "The username or password is incorrect.\n"
                            "Please check your credentials and try again."
                        )
                    elif "timeout" in error_str.lower():
                        error_msg = (
                            "Connection Timeout\n\n"
                            "Could not connect to Panorama within the timeout period.\n"
                            "Please check your network connection."
                        )
                    elif "connection" in error_str.lower() or "refused" in error_str.lower():
                        error_msg = (
                            "Connection Failed\n\n"
                            f"Could not connect to Panorama.\n\n"
                            f"Error: {error_str}"
                        )
                    else:
                        error_msg = (
                            "Failed to Push to Panorama\n\n"
                            f"Error: {error_str}"
                        )
                    
                    self.push_screen(MessageScreen(error_msg))
                except Exception as e:
                    # Fallback error message
                    error_msg = (
                        "Failed to push to Panorama\n\n"
                        f"An error occurred: {str(e)}"
                    )
                    self.push_screen(MessageScreen(error_msg))
                
                # Clean up
                try:
                    if hasattr(self, "_push_worker"):
                        delattr(self, "_push_worker")
                    if hasattr(self, "_push_loading_screen"):
                        delattr(self, "_push_loading_screen")
                except Exception:
                    pass  # Ignore cleanup errors
        
        # Monitor worker state
        self.set_interval(0.1, check_push_worker)
    
    def _handle_push_menu(self) -> None:
        """Handle push menu selection - runs reconcile first."""
        # Load staged entries
        staged_entries = load_staged_entries()
        if not staged_entries:
            self.push_screen(
                MessageScreen("No staged entries found. Please import addresses first.")
            )
            return
        
        # Load latest Panorama data
        panorama_data = self._load_latest_panorama_data()
        if not panorama_data:
            self.push_screen(
                MessageScreen(
                    "No Panorama data found. Please connect to Panorama first to fetch data."
                )
            )
            return
        
        # Run reconciliation
        try:
            result = reconcile_addresses(staged_entries, panorama_data)
            # Check if there's anything to push
            total_to_push = (
                len(result.tags_to_create) +
                len(result.addresses_to_create) +
                len(result.address_groups_to_create) +
                len(result.address_groups_to_update)
            )
            if total_to_push == 0:
                self.push_screen(
                    MessageScreen("No objects to push. All objects already exist or have validation errors.")
                )
                return
            
            # Show reconcile screen first, then allow push
            self.push_screen(ReconcileScreen(result), self._handle_reconcile_result)
        except Exception as e:
            import traceback
            error_msg = f"Failed to reconcile addresses:\n{str(e)}\n\n{traceback.format_exc()}"
            self.push_screen(MessageScreen(error_msg))
    
    def _handle_clear_data(self) -> None:
        """Handle clear data menu selection."""
        # Show confirmation dialog
        confirm_msg = (
            "Clear all data?\n\n"
            "This will remove:\n"
            "• All staged address entries\n"
            "• Connection credentials\n"
            "• Panorama data files\n\n"
            "This action cannot be undone."
        )
        self.push_screen(MessageScreen(confirm_msg, show_confirm=True), self._handle_clear_data_confirmation)
    
    def _handle_clear_data_confirmation(self, confirmed: bool | None) -> None:
        """Handle clear data confirmation."""
        if not confirmed:
            return
        
        cleared_items = []
        
        # Clear staged entries
        try:
            staged_path = Path(DEFAULT_STAGED_FILE)
            if staged_path.exists():
                staged_path.unlink()
                cleared_items.append("staged entries")
        except Exception as e:
            self.log(f"Failed to clear staged entries: {e}")
        
        # Clear connection credentials
        try:
            creds_path = Path(DEFAULT_CREDENTIALS_FILE)
            if creds_path.exists():
                creds_path.unlink()
                cleared_items.append("connection credentials")
        except Exception as e:
            self.log(f"Failed to clear credentials: {e}")
        
        # Clear Panorama data files
        try:
            data_dir = Path("data")
            if data_dir.exists():
                panorama_files = list(data_dir.glob("panorama_*.json"))
                for file in panorama_files:
                    file.unlink()
                if panorama_files:
                    cleared_items.append(f"{len(panorama_files)} Panorama data file(s)")
        except Exception as e:
            self.log(f"Failed to clear Panorama data: {e}")
        
        # Clear in-memory data
        self.entries = []
        self._last_credentials = None
        self._row_key_map = {}
        self._row_keys = []
        self._last_load_label = None
        
        # Refresh UI
        self._refresh_table()
        self._refresh_load_summary()
        
        # Show confirmation
        if cleared_items:
            items_text = ", ".join(cleared_items)
            self.notify(
                f"Cleared: {items_text}",
                title="Data Cleared",
                timeout=3,
            )
        else:
            self.notify(
                "No data to clear",
                title="Clear Data",
                timeout=3,
            )


def run() -> None:
    AddressImportApp().run()


if __name__ == "__main__":
    run()
