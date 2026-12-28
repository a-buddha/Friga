""" Intercept panel - point the device at a proxy and triage its pinning.

Two things a tester does on nearly every app, pulled onto one page:

  * Proxy control - set / clear the device's global HTTP proxy so its traffic
    runs through Burp / mitmproxy / Caido, and clear it again afterwards.
  * Pinning triage - scan the target APK (no device needed) to see which TLS /
    networking framework it uses, so you reach for the right unpinning script
    instead of guessing. Flutter in particular is called out, since it ignores
    the system proxy entirely.

The scan runs on a worker thread because a large multidex APK takes a moment to
read; the proxy calls go through InterceptionManager, which threads its own ADB.
"""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import QObject, QThread, pyqtSignal
from PyQt6.QtWidgets import (
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from core import certs, pinning
from core.interception import InterceptionManager, ProxyState
from ui import theme

_DEFAULT_PORT = "8080"
_HOST_HINT = "Proxy host - 127.0.0.1, emulator: 10.0.2.2, device: host LAN IP"


class _ScanWorker(QThread):
    done = pyqtSignal(object)   # pinning.PinningReport

    def __init__(self, apk: str, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._apk = apk

    def run(self) -> None:
        self.done.emit(pinning.analyze_apk(self._apk))


class InterceptPanel(QWidget):
    def __init__(self, manager: InterceptionManager, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._manager = manager
        self._serial: str | None = None
        self._scan_worker: _ScanWorker | None = None

        # --- proxy group ---
        self._host = QLineEdit()
        self._host.setPlaceholderText(_HOST_HINT)
        self._port = QLineEdit(_DEFAULT_PORT)
        self._port.setFixedWidth(80)

        addr_row = QHBoxLayout()
        addr_row.addWidget(QLabel("Host"))
        addr_row.addWidget(self._host, 1)
        addr_row.addWidget(QLabel("Port"))
        addr_row.addWidget(self._port)

        self._set_btn = QPushButton("Set proxy")
        self._set_btn.clicked.connect(self._on_set)
        self._clear_btn = QPushButton("Clear proxy")
        self._clear_btn.clicked.connect(self._on_clear)
        btn_row = QHBoxLayout()
        btn_row.addWidget(self._set_btn)
        btn_row.addWidget(self._clear_btn)
        btn_row.addStretch()

        self._proxy_status = QLabel("No device selected")
        self._proxy_status.setStyleSheet(f"color: {theme.FG_MUTED};")

        proxy_box = QGroupBox("Device proxy")
        proxy_layout = QVBoxLayout(proxy_box)
        proxy_layout.addLayout(addr_row)
        proxy_layout.addLayout(btn_row)
        proxy_layout.addWidget(self._proxy_status)

        # --- CA certificate group ---
        self._cert_btn = QPushButton("Install CA cert…")
        self._cert_btn.setToolTip(
            "Trust a proxy CA (Burp/mitmproxy/Caido export, PEM or DER) in the "
            "system store. Needs a rootable image (Google APIs AVD)."
        )
        self._cert_btn.clicked.connect(self._on_install_cert)
        cert_btn_row = QHBoxLayout()
        cert_btn_row.addWidget(self._cert_btn)
        cert_btn_row.addStretch()

        self._crypto_ok = certs.crypto_available()
        self._cert_status = QLabel()
        self._cert_status.setStyleSheet(f"color: {theme.FG_MUTED};")
        self._cert_status.setWordWrap(True)

        cert_box = QGroupBox("Proxy CA certificate")
        cert_layout = QVBoxLayout(cert_box)
        cert_layout.addLayout(cert_btn_row)
        cert_layout.addWidget(self._cert_status)

        # --- pinning group ---
        self._scan_btn = QPushButton("Scan APK…")
        self._scan_btn.clicked.connect(self._on_scan)
        scan_row = QHBoxLayout()
        scan_row.addWidget(self._scan_btn)
        scan_row.addStretch()

        self._report = QTextEdit()
        self._report.setReadOnly(True)
        self._report.setPlaceholderText(
            "Scan the target APK to fingerprint its TLS/pinning stack and get a "
            "suggested unpinning script."
        )

        pin_box = QGroupBox("Pinning / networking stack")
        pin_layout = QVBoxLayout(pin_box)
        pin_layout.addLayout(scan_row)
        pin_layout.addWidget(self._report, 1)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.addWidget(proxy_box)
        layout.addWidget(cert_box)
        layout.addWidget(pin_box, 1)

        self._manager.proxy_changed.connect(self._on_proxy_changed)
        self._manager.busy_changed.connect(lambda _b: self._update_enabled())
        self._manager.proxy_failed.connect(self._on_proxy_error)
        self._manager.cert_installed.connect(self._on_cert_installed)

        self._update_enabled()
        self._update_cert_hint()

    # --- device wiring ---
    def set_device(self, serial: str | None) -> None:
        self._serial = serial
        if serial:
            self._proxy_status.setText("Checking current proxy…")
            self._proxy_status.setStyleSheet(f"color: {theme.FG_MUTED};")
            self._manager.refresh_status(serial)
        else:
            self._proxy_status.setText("No device selected")
            self._proxy_status.setStyleSheet(f"color: {theme.FG_MUTED};")
        self._update_enabled()
        self._update_cert_hint()

    # --- proxy actions ---
    def _on_set(self) -> None:
        if not self._serial:
            return
        self._manager.set_proxy(self._serial, self._host.text(), self._port.text().strip())

    def _on_clear(self) -> None:
        if self._serial:
            self._manager.clear_proxy(self._serial)

    def _on_proxy_changed(self, state: ProxyState) -> None:
        if state.serial != self._serial:
            return
        if state.value:
            self._proxy_status.setText(f"Proxy set: {state.value}")
            self._proxy_status.setStyleSheet(f"color: {theme.SUCCESS}; font-weight: 600;")
        else:
            self._proxy_status.setText("No proxy set")
            self._proxy_status.setStyleSheet(f"color: {theme.FG_MUTED};")

    def _on_proxy_error(self, _message: str) -> None:
        self._proxy_status.setText("Proxy update failed - see console")
        self._proxy_status.setStyleSheet(f"color: {theme.ERROR};")

    # --- CA certificate ---
    def _on_install_cert(self) -> None:
        if not self._serial:
            return
        path, _ = QFileDialog.getOpenFileName(
            self, "Select proxy CA certificate", "",
            "Certificates (*.pem *.crt *.cer *.der);;All files (*)",
        )
        if not path:
            return
        self._cert_status.setText(f"Installing {Path(path).name}…")
        self._cert_status.setStyleSheet(f"color: {theme.FG_MUTED};")
        self._manager.install_ca_cert(self._serial, path)

    def _on_cert_installed(self, ok: bool, message: str) -> None:
        self._cert_status.setText(message)
        colour = theme.SUCCESS if ok else theme.ERROR
        weight = "600" if ok else "normal"
        self._cert_status.setStyleSheet(f"color: {colour}; font-weight: {weight};")

    # --- pinning scan ---
    def _on_scan(self) -> None:
        if self._scan_worker is not None and self._scan_worker.isRunning():
            return
        path, _ = QFileDialog.getOpenFileName(self, "Select APK", "", "APK files (*.apk)")
        if not path:
            return
        self._report.setPlainText(f"Scanning {Path(path).name}…")
        self._scan_btn.setEnabled(False)
        worker = _ScanWorker(path)
        worker.done.connect(self._on_scanned)
        worker.finished.connect(self._clear_scan_worker)
        self._scan_worker = worker
        worker.start()

    def _on_scanned(self, report: pinning.PinningReport) -> None:
        text = report.summary()
        if report.abis:
            text += "\n\nABIs in APK: " + ", ".join(report.abis)
        if report.native_libs:
            text += "\nNative libs: " + ", ".join(sorted(report.native_libs))
        self._report.setPlainText(text)

    def _clear_scan_worker(self) -> None:
        self._scan_worker = None
        self._scan_btn.setEnabled(True)

    def _update_cert_hint(self) -> None:
        """Spell out why Install CA cert is enabled or disabled, so it's never a
        silent grey button."""
        if not self._crypto_ok:
            self._cert_status.setText(
                "CA install is disabled: the 'cryptography' package isn't importable "
                "by the Python running Friga. Install it into THIS environment "
                "(.venv\\Scripts\\python.exe -m pip install cryptography) and "
                "restart Friga."
            )
            self._cert_status.setStyleSheet(f"color: {theme.WARNING};")
        elif not self._serial:
            self._cert_status.setText("Select a device on the Devices tab to enable CA install.")
            self._cert_status.setStyleSheet(f"color: {theme.FG_MUTED};")
        else:
            self._cert_status.setText("Ready - click Install CA cert and pick your proxy CA (PEM/DER).")
            self._cert_status.setStyleSheet(f"color: {theme.FG_MUTED};")

    # --- state ---
    def _update_enabled(self) -> None:
        have_device = bool(self._serial)
        busy = self._manager.is_busy
        self._set_btn.setEnabled(have_device and not busy)
        self._clear_btn.setEnabled(have_device and not busy)
        self._cert_btn.setEnabled(have_device and not busy and self._crypto_ok)
