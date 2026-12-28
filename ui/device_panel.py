""" Device list panel
Shows the Android devices ADB can see including their serial, model, version, status, with a
button to rescan. Highlights the selected serial so the rest of the app knows which
device is the active one """

from __future__ import annotations

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.adb_manager import AdbManager, Device, DeviceStatus
from ui import theme


def _status_colour(status: DeviceStatus) -> str:
    # Resolved at call time so it follows the active theme.
    return {
        DeviceStatus.CONNECTED: theme.SUCCESS,
        DeviceStatus.UNAUTHORIZED: theme.WARNING,
        DeviceStatus.OFFLINE: theme.ERROR,
        DeviceStatus.UNKNOWN: theme.FG_MUTED,
    }.get(status, theme.FG)


_HEADERS = ["Serial", "Model", "Android", "Status"]

# distinct from any serial or None, so the very first selection always emits
_UNSET = object()


class DevicePanel(QWidget):
    # The selected serial, or None when nothing is selected.
    device_selected = pyqtSignal(object)

    def __init__(self, adb_manager: AdbManager, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._adb = adb_manager
        self._devices: list[Device] = []
        # serial an opened project asked for; re-applied each scan until it shows up
        self._pending_serial: str | None = None
        # last value handed downstream, so a populate that reuses a row index for a
        # different device still re-syncs (Qt suppresses the selection signal there)
        self._last_emitted: object = _UNSET

        self._table = QTableWidget(0, len(_HEADERS))
        self._table.setHorizontalHeaderLabels(_HEADERS)
        self._table.verticalHeader().setVisible(False)
        self._table.setAlternatingRowColors(True)
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        header = self._table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)

        self._summary = QLabel("No devices found.")
        self._summary.setStyleSheet(f"color: {theme.FG_MUTED};")

        self._refresh_button = QPushButton("Rescan Devices")
        self._refresh_button.clicked.connect(self._adb.refresh)

        top_row = QHBoxLayout()
        top_row.addWidget(self._summary)
        top_row.addStretch()
        top_row.addWidget(self._refresh_button)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.addLayout(top_row)
        layout.addWidget(self._table)

        self._table.itemSelectionChanged.connect(self._on_selection_changed)
        self._adb.devices_updated.connect(self._populate)
        theme.bus.changed.connect(self._on_theme_changed)

    def _on_theme_changed(self, _name: str) -> None:
        self._summary.setStyleSheet(f"color: {theme.FG_MUTED};")
        for row, device in enumerate(self._devices):
            item = self._table.item(row, 3)
            if item is not None:
                item.setForeground(QColor(_status_colour(device.status)))

    @property
    def selected_serial(self) -> str | None:
        row = self._table.currentRow()
        if 0 <= row < len(self._devices):
            return self._devices[row].serial
        return None

    def select_serial(self, serial: str | None) -> None:
        # ask for a device to be the active one; select now if present, else
        # remember it and apply when it next turns up in a scan
        self._pending_serial = serial
        if serial is None:
            return
        for row, device in enumerate(self._devices):
            if device.serial == serial:
                self._table.selectRow(row)
                return

    def _populate(self, devices: list[Device]) -> None:
        previous = self._pending_serial if self._pending_serial is not None else self.selected_serial
        self._devices = devices
        self._table.setRowCount(len(devices))
        for row, device in enumerate(devices):
            self._set_cell(row, 0, device.serial)
            self._set_cell(row, 1, device.model)
            self._set_cell(row, 2, device.android_version)

            status_item = QTableWidgetItem(device.status.label)
            status_item.setForeground(QColor(_status_colour(device.status)))
            self._table.setItem(row, 3, status_item)

        usable = sum(1 for d in devices if d.is_usable)
        if not devices:
            self._summary.setText("No devices found.")
        else:
            self._summary.setText(f"{len(devices)} device(s) - {usable} ready to use.")

        self._restore_or_autoselect(previous)

    def _restore_or_autoselect(self, previous: str | None) -> None:
        # a serial that's still listed but no longer connected (e.g. a closed
        # emulator ADB hasn't forgotten yet) must not keep winning here, or the
        # panel stays stuck on a dead device forever even after a new one shows up
        target_row = -1
        if previous is not None:
            target_row = next(
                (i for i, d in enumerate(self._devices) if d.serial == previous and d.is_usable),
                -1,
            )
        # requested device showed up - stop forcing it
        if target_row >= 0 and previous == self._pending_serial:
            self._pending_serial = None
        if target_row < 0:
            target_row = next(
                (i for i, d in enumerate(self._devices) if d.is_usable), -1
            )
        # Drive the selection with signals blocked, then emit explicitly: when a
        # new device reuses the previously-selected row index, selectRow() is a
        # no-op and Qt never fires itemSelectionChanged, which used to leave the
        # app pointing at the closed device and the row looking unclickable.
        self._table.blockSignals(True)
        if target_row >= 0:
            self._table.selectRow(target_row)
        else:
            self._table.clearSelection()
            self._table.setCurrentCell(-1, -1)
        self._table.blockSignals(False)

        serial = self._devices[target_row].serial if target_row >= 0 else None
        self._emit_selection(serial)

    def _emit_selection(self, serial: str | None) -> None:
        if serial != self._last_emitted:
            self._last_emitted = serial
            self.device_selected.emit(serial)

    def _on_selection_changed(self) -> None:
        self._emit_selection(self.selected_serial)

    def _set_cell(self, row: int, col: int, text: str) -> None:
        self._table.setItem(row, col, QTableWidgetItem(text))
