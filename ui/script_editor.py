""" Script editor panel
Wraps whichever editor backend is available (Monaco, or QScintilla as a fallback)
with a script library and a Run button that injects the editor's contents into the
active frida session.

The library is a tree: "Built-in" holds the read-only starter scripts that ship
with Friga (grouped by category, descriptions on hover), "My scripts" holds the
user's own. Built-ins load like any other script, but Save writes a copy into My
scripts rather than touching the shipped file, and they can't be deleted.

The editor itself may live in another process, so reading it is asynchronous: Run
goes through read_text() rather than trusting the mirrored copy, which can be a
keystroke behind.
"""

from __future__ import annotations

import re

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import (
    QCheckBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.frida_manager import FridaManager
from core.script_store import (
    BuiltinScript,
    ScriptStore,
    ScriptStoreError,
    list_builtin_scripts,
    load_builtin,
)
from ui import theme
from ui.editor import create_editor

# Each script row stores ("builtin", BuiltinScript) or ("user", name); group rows
# (Built-in, a category, My scripts) store nothing.
_ENTRY = Qt.ItemDataRole.UserRole

_TEMPLATE = """\
// Frida script - runs inside the target process.
// Emit output to the console with console.log(...) or send(...).
console.log("[*] Script loaded");

// Example (Android): hook a method and log calls.
// Java.perform(function () {
//   const Activity = Java.use("android.app.Activity");
//   Activity.onResume.implementation = function () {
//     console.log("[*] onResume called");
//     this.onResume();
//   };
// });
"""


class ScriptEditorPanel(QWidget):
    log = pyqtSignal(str, str)

    def __init__(
        self,
        frida_manager: FridaManager,
        store: ScriptStore | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._frida = frida_manager
        self._store = store or ScriptStore()
        self._current_name: str | None = None      # a script in My scripts
        self._current_builtin: str | None = None   # a loaded built-in (read-only)
        self._dirty = False

        self._editor, fallback_reason = create_editor(_TEMPLATE)
        self._fallback_reason = fallback_reason
        self._editor.textChanged.connect(self._on_text_changed)
        self._editor.runRequested.connect(self._on_run)
        self._editor.saveRequested.connect(self._on_save)

        self._filter = QLineEdit()
        self._filter.setPlaceholderText("Search scripts…")
        self._filter.textChanged.connect(self._apply_filter)

        self._library = QTreeWidget()
        self._library.setHeaderHidden(True)
        self._library.setIndentation(14)
        self._library.itemDoubleClicked.connect(self._on_load_selected)
        self._library.itemSelectionChanged.connect(self._update_enabled)

        lib_side = QWidget()
        lib_layout = QVBoxLayout(lib_side)
        lib_layout.setContentsMargins(0, 0, 0, 0)
        lib_layout.addWidget(QLabel("Script Library"))
        lib_layout.addWidget(self._filter)
        lib_layout.addWidget(self._library)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.addWidget(lib_side)
        splitter.addWidget(self._editor)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([250, 730])

        self._save_btn = self._make_button("Save", self._on_save)
        self._new_btn = self._make_button("New", self._on_new)
        self._delete_btn = self._make_button("Delete", self._on_delete)
        self._unload_btn = self._make_button("Unload", self._frida.unload_script)
        self._run_btn = self._make_button("▶ Run Script", self._on_run)
        self._run_btn.setToolTip("Run the script in the attached process (F5)")
        self._save_btn.setToolTip("Save to the script library (Ctrl+S)")

        # Frida 17 dropped the global Java bridge; prepend the bundled one so
        # Java.perform works. Off = pure-native scripts / unshifted line numbers.
        self._inject_java = QCheckBox("Inject Java bridge")
        self._inject_java.setChecked(True)
        self._inject_java.setToolTip(
            "Prepend the bundled Java bridge so Java.perform / Java.use are defined."
        )

        self._status = QLabel()
        self._status.setStyleSheet(f"color: {theme.FG_MUTED};")

        toolbar = QHBoxLayout()
        toolbar.addWidget(self._new_btn)
        toolbar.addWidget(self._save_btn)
        toolbar.addWidget(self._delete_btn)
        toolbar.addWidget(self._status, 1)
        toolbar.addStretch()
        toolbar.addWidget(self._inject_java)
        toolbar.addWidget(self._unload_btn)
        toolbar.addWidget(self._run_btn)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.addLayout(toolbar)
        layout.addWidget(splitter)

        self._frida.session_started.connect(lambda _i: self._update_enabled())
        self._frida.session_stopped.connect(lambda _r: self._update_enabled())
        self._frida.script_state_changed.connect(lambda _s: self._update_enabled())
        self._frida.script_error.connect(self._on_script_error)

        self._refresh_library()
        self._update_status()
        self._update_enabled()

        if fallback_reason:
            self.log.emit(fallback_reason, "warning")

    # --- library ---
    def _refresh_library(self) -> None:
        self._library.clear()

        builtin_root = self._group_item("Built-in")
        categories: dict[str, QTreeWidgetItem] = {}
        for script in list_builtin_scripts():
            parent = categories.get(script.category)
            if parent is None:
                parent = self._group_item(script.category, builtin_root)
                categories[script.category] = parent
            item = QTreeWidgetItem(parent, [script.name])
            item.setData(0, _ENTRY, ("builtin", script))
            item.setToolTip(0, self._tooltip(script))

        mine = self._group_item("My scripts")
        for name in self._store.list_scripts():
            item = QTreeWidgetItem(mine, [name])
            item.setData(0, _ENTRY, ("user", name))

        self._library.expandAll()
        self._apply_filter(self._filter.text())

    def _group_item(self, text: str, parent: QTreeWidgetItem | None = None) -> QTreeWidgetItem:
        item = QTreeWidgetItem([text])
        font = QFont(item.font(0))
        font.setBold(True)
        item.setFont(0, font)
        item.setFlags(Qt.ItemFlag.ItemIsEnabled)  # a heading, not a loadable script
        if parent is None:
            self._library.addTopLevelItem(item)
        else:
            parent.addChild(item)
        return item

    @staticmethod
    def _tooltip(script: BuiltinScript) -> str:
        lines = [script.description] if script.description else []
        if script.author:
            lines.append(f"Author: {script.author}")
        if script.source:
            lines.append(f"Source: {script.source}")
        return "\n".join(lines)

    def _apply_filter(self, text: str) -> None:
        term = text.strip().lower()
        for i in range(self._library.topLevelItemCount()):
            self._filter_item(self._library.topLevelItem(i), term)

    def _filter_item(self, item: QTreeWidgetItem, term: str) -> bool:
        entry = item.data(0, _ENTRY)
        if entry is None:
            # A heading stays visible if anything under it matches (or no filter).
            any_child = False
            for i in range(item.childCount()):
                any_child = self._filter_item(item.child(i), term) or any_child
            item.setHidden(bool(term) and not any_child)
            return any_child
        kind, ref = entry
        if kind == "builtin":
            haystack = f"{ref.name} {ref.category} {ref.description}".lower()
        else:
            haystack = ref.lower()
        match = not term or term in haystack
        item.setHidden(not match)
        return match

    def _selected_entry(self) -> tuple | None:
        item = self._library.currentItem()
        return item.data(0, _ENTRY) if item is not None else None

    def _selected_name(self) -> str | None:
        """The selected script in My scripts (built-ins aren't saved/deleted by name)."""
        entry = self._selected_entry()
        return entry[1] if entry and entry[0] == "user" else None

    def _confirm_discard(self, action: str) -> bool:
        """Ask before throwing away unsaved edits. True = go ahead."""
        if not self._dirty:
            return True
        return QMessageBox.question(
            self,
            "Unsaved changes",
            f"The current script has unsaved changes.\n\n{action}",
        ) == QMessageBox.StandardButton.Yes

    def _on_load_selected(self, *_args) -> None:
        entry = self._selected_entry()
        if entry is None:
            return
        kind, ref = entry
        label = ref.name if kind == "builtin" else ref
        if not self._confirm_discard(f"Load '{label}' and discard them?"):
            return
        try:
            text = load_builtin(ref) if kind == "builtin" else self._store.load(ref)
        except ScriptStoreError as exc:
            QMessageBox.warning(self, "Load failed", str(exc))
            return
        self._editor.set_text(text)
        if kind == "builtin":
            # Read-only: Save will ask for a name and write a copy to My scripts.
            self._current_name = None
            self._current_builtin = ref.name
        else:
            self._current_name = ref
            self._current_builtin = None
        self._dirty = False
        self._update_status()

    def _on_save(self) -> None:
        suggested = (
            self._current_name
            or self._safe_name(self._current_builtin or "")
            or self._selected_name()
            or ""
        )
        name, ok = QInputDialog.getText(
            self, "Save Script", "Script name:", text=suggested
        )
        if not ok or not name.strip():
            return
        if (
            name != self._current_name
            and self._store.exists(name)
            and QMessageBox.question(
                self, "Overwrite?", f"A script named '{name}' already exists. Overwrite it?"
            )
            != QMessageBox.StandardButton.Yes
        ):
            return
        try:
            self._store.save(name, self._editor.text())
        except ScriptStoreError as exc:
            QMessageBox.warning(self, "Save failed", str(exc))
            return
        self._current_name = name
        self._current_builtin = None
        self._dirty = False
        self._refresh_library()
        self._select_in_library(name)
        self._update_status()
        self.log.emit(f"Saved script '{name}'.", "success")

    @staticmethod
    def _safe_name(name: str) -> str:
        # Built-in display names can hold characters the store rejects ("&", "()").
        return re.sub(r"[^\w .\-]", "", name).strip()

    def _on_new(self) -> None:
        if not self._confirm_discard("Start a new script and discard them?"):
            return
        self._editor.reset_text(_TEMPLATE)
        self._library.clearSelection()
        self._current_name = None
        self._current_builtin = None
        self._dirty = False
        self._update_status()

    def _on_delete(self) -> None:
        name = self._selected_name()
        if not name:
            return
        if (
            QMessageBox.question(
                self, "Delete Script", f"Delete the saved script '{name}'? This cannot be undone."
            )
            != QMessageBox.StandardButton.Yes
        ):
            return
        try:
            self._store.delete(name)
        except ScriptStoreError as exc:
            QMessageBox.warning(self, "Delete failed", str(exc))
            return
        if self._current_name == name:
            self._current_name = None
            self._update_status()
        self._refresh_library()

    def _select_in_library(self, name: str) -> None:
        matches = self._library.findItems(
            name, Qt.MatchFlag.MatchExactly | Qt.MatchFlag.MatchRecursive
        )
        for item in matches:
            if item.data(0, _ENTRY) == ("user", name):
                self._library.setCurrentItem(item)
                return

    def editor(self) -> QWidget:
        """The active editor backend (Monaco or the QScintilla fallback)."""
        return self._editor

    # --- used by MainWindow for .frigaproj save/load ---
    def script_text(self) -> str:
        return self._editor.text()

    def set_script_text(self, text: str) -> None:
        self._editor.set_text(text)
        self._current_name = None
        self._current_builtin = None
        self._dirty = False
        self._update_status()

    # --- running ---
    def inject_java_enabled(self) -> bool:
        return self._inject_java.isChecked()

    def read_source(self, callback) -> None:
        """Fetch the live editor contents (async) - used to spawn with a script."""
        self._editor.clear_error_markers()
        self._editor.read_text(callback)

    def _on_run(self) -> None:
        inject = self._inject_java.isChecked()
        self._editor.clear_error_markers()

        def run(text: str) -> None:
            self._frida.run_script(text, inject_java=inject)

        # Read through the editor rather than the mirror: Run can be triggered
        # (F5, or a click) inside the change-push debounce window.
        self._editor.read_text(run)

    def _on_script_error(self, line: int, column: int, message: str, offset: int) -> None:
        # Put a squiggle on the offending line. The editor subtracts the offset so
        # the marker lands on the user's line, not one shifted by the Java bridge.
        self._editor.set_error_markers(
            [{"line": line, "column": column, "message": message}],
            line_offset=offset,
        )

    # --- state ---
    def _on_text_changed(self) -> None:
        if not self._dirty:
            self._dirty = True
            self._update_status()
        self._update_enabled()

    def _update_status(self) -> None:
        if self._current_name:
            name = self._current_name
        elif self._current_builtin:
            name = f"{self._current_builtin} (built-in, Save makes a copy)"
        else:
            name = "Untitled"
        self._status.setText(f"{name}{' •' if self._dirty else ''}")

    def _update_enabled(self) -> None:
        has_text = bool(self._editor.text().strip())
        self._save_btn.setEnabled(has_text)
        self._delete_btn.setEnabled(self._selected_name() is not None)
        self._run_btn.setEnabled(self._frida.has_session and has_text and not self._frida.busy)
        self._unload_btn.setEnabled(self._frida.has_script)

    def _make_button(self, text: str, slot) -> QPushButton:
        btn = QPushButton(text)
        btn.clicked.connect(slot)
        return btn
