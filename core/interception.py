""" Pointing the device's traffic at an intercepting proxy, and trusting its CA.

The daily loop on almost every engagement is: send the app's HTTPS through Burp
/ mitmproxy / Caido, trust the proxy CA at the system level, then unpin. This
manager owns the first two parts over ADB so they are one click each instead of
fighting the device's Settings and trust store every time.

Design matches the rest of core/: blocking ADB work runs on QThread workers and
reports back over signals; the value/parse/cert/script logic lives in pure,
testable helpers (here and in core/certs.py).

Operator notes:
  * Emulator host loopback is 10.0.2.2 (Genymotion 10.0.3.2); a physical device
    needs the host's LAN IP with the proxy bound to 0.0.0.0.
  * CA install needs a rootable image - on Android Studio that's a *Google APIs*
    AVD (not a *Google Play* one, where `adb root` is blocked), or any image
    started with `-writable-system`. The API <= 33 path is the well-trodden one;
    the Android 14+ APEX path is best-effort and worth confirming on your image.
"""

from __future__ import annotations

import os
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from PyQt6.QtCore import QObject, QThread, pyqtSignal

from . import certs
from .adb_manager import run_adb
from .server_deployer import _root_prefix

# adb reports an unset global proxy as one of these.
_UNSET_TOKENS = {"", ":0", "null", "0"}


def proxy_value(host: str, port: int | str) -> str:
    """Build the ``host:port`` string Android stores for the global proxy."""
    host = host.strip()
    if not host:
        raise ValueError("Proxy host cannot be empty.")
    port = int(port)
    if not (1 <= port <= 65535):
        raise ValueError(f"Proxy port out of range: {port}")
    return f"{host}:{port}"


def parse_proxy(raw: str | None) -> str | None:
    """Turn the raw `settings get` output into a proxy string, or None if unset."""
    if raw is None:
        return None
    value = raw.strip()
    if value.lower() in _UNSET_TOKENS:
        return None
    return value


@dataclass
class ProxyState:
    serial: str
    value: str | None  # None == no proxy set


class _ProxyWorker(QThread):
    """Set, clear or read the global proxy on one device."""

    done = pyqtSignal(object)   # ProxyState
    failed = pyqtSignal(str)

    def __init__(self, serial: str, action: str, value: str | None = None,
                 parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._serial = serial
        self._action = action          # "set" | "clear" | "status"
        self._value = value

    def run(self) -> None:
        try:
            if self._action == "set":
                self._apply(self._value or ":0")
            elif self._action == "clear":
                # ":0" is Android's canonical "no proxy"; the delete tidies the row.
                self._apply(":0")
                run_adb(["shell", "settings", "delete", "global", "http_proxy"],
                        serial=self._serial)
            current = self._read()
            self.done.emit(ProxyState(self._serial, current))
        except FileNotFoundError as exc:
            self.failed.emit(str(exc))
        except subprocess.TimeoutExpired:
            self.failed.emit("ADB timed out setting the proxy.")
        except (subprocess.SubprocessError, OSError) as exc:
            self.failed.emit(f"Failed to update proxy: {exc}")

    def _apply(self, value: str) -> None:
        result = run_adb(
            ["shell", "settings", "put", "global", "http_proxy", value],
            serial=self._serial,
        )
        if result.returncode != 0:
            raise RuntimeError(result.stderr.strip() or "adb settings put failed.")

    def _read(self) -> str | None:
        result = run_adb(
            ["shell", "settings", "get", "global", "http_proxy"],
            serial=self._serial,
        )
        return parse_proxy(result.stdout if result.returncode == 0 else None)


class _CertWorker(QThread):
    """Push a proxy CA cert and install it into the system trust store."""

    progress = pyqtSignal(str, str)   # message, level
    done = pyqtSignal(str)            # success message
    failed = pyqtSignal(str)

    def __init__(self, serial: str, cert_path: str, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._serial = serial
        self._cert_path = cert_path

    def run(self) -> None:
        try:
            data = Path(self._cert_path).read_bytes()
            pem = certs.cert_to_pem(data)
            fname = certs.cert_filename(data)
        except (OSError, certs.CertError) as exc:
            self.failed.emit(f"Bad certificate: {exc}")
            return

        prefix = _root_prefix(self._serial)
        if prefix is None:
            self.failed.emit(
                "Could not get root on the device. CA install needs a rootable "
                "image - on Android Studio use a Google APIs AVD (not Google "
                "Play), or start the emulator with -writable-system."
            )
            return

        api = self._device_api()
        self.progress.emit(f"Device API level {api or 'unknown'} - cert {fname}", "info")

        if not self._push_pem(pem, fname):
            return

        if api and api <= certs.LEGACY_MAX_API:
            # Disable verity / remount /system rw (emulator; non-fatal if it warns).
            try:
                run_adb(["remount"], serial=self._serial, timeout=30)
            except (subprocess.SubprocessError, OSError):
                pass

        script, experimental = certs.install_script_for_api(api or 0, fname)
        if experimental:
            self.progress.emit(
                "Android 14+ APEX trust store - using the tmpfs-overlay method "
                "(experimental; confirm the app actually trusts the cert).",
                "warning",
            )
        try:
            result = self._root_run(prefix, script)
        except (subprocess.SubprocessError, OSError) as exc:
            self.failed.emit(f"Install command failed: {exc}")
            return

        out = (result.stdout or "") + (result.stderr or "")
        snippet = out.strip()[-400:]
        if "FRIGA_CERT_OK" in out:
            tail = (
                " If the target still rejects the cert, reboot the emulator."
                if api and api <= certs.LEGACY_MAX_API
                else " Then spawn the target so it starts inside the patched mount "
                     "namespace (already-running apps may need a restart)."
            )
            self.done.emit(f"CA certificate installed and verified ({fname}).{tail}")
        elif "FRIGA_CERT_FAIL_SEED" in out:
            self.failed.emit(
                "Aborted safely - could not read the existing system roots to "
                "preserve them, so nothing was changed and the device trust store "
                "is untouched. The APEX cacerts path may differ on this image; "
                "retry on a rooted Google APIs image."
                + (f"  [device: {snippet}]" if snippet else "")
            )
        elif "FRIGA_CERT_FAIL" in out:
            if api > certs.LEGACY_MAX_API:
                hint = (
                    "Android 14+ APEX bind-mount did not take in every namespace. "
                    "Reboot the emulator and retry, and confirm it's a rootable "
                    "(Google APIs) image."
                )
            else:
                hint = ("Check the emulator was started with -writable-system "
                        "(adb root && adb remount), then retry.")
            self.failed.emit(
                f"Cert pushed but not readable back from the trust store. {hint}"
                + (f"  [device: {snippet}]" if snippet else "")
            )
        else:
            self.failed.emit(
                snippet or "Install script did not confirm success. On an emulator, "
                "check it's a rootable image started with -writable-system."
            )

    def _device_api(self) -> int:
        try:
            r = run_adb(["shell", "getprop", "ro.build.version.sdk"], serial=self._serial)
            return int((r.stdout or "").strip())
        except (subprocess.SubprocessError, OSError, ValueError):
            return 0

    def _push_pem(self, pem: bytes, fname: str) -> bool:
        tmp = tempfile.NamedTemporaryFile(prefix="friga-ca-", suffix=".pem", delete=False)
        try:
            tmp.write(pem)
            tmp.close()
            self.progress.emit(f"Pushing cert to {certs.REMOTE_TMP}/{fname}…", "info")
            r = run_adb(
                ["push", tmp.name, f"{certs.REMOTE_TMP}/{fname}"],
                serial=self._serial, timeout=60,
            )
            if r.returncode != 0:
                self.failed.emit(r.stderr.strip() or "adb push of the cert failed.")
                return False
            return True
        except (subprocess.SubprocessError, OSError) as exc:
            self.failed.emit(f"Could not push the cert: {exc}")
            return False
        finally:
            try:
                os.unlink(tmp.name)
            except OSError:
                pass

    def _root_run(self, prefix: list[str], script: str) -> subprocess.CompletedProcess[str]:
        shell_args = (prefix + [script]) if prefix else [script]
        return run_adb(["shell", *shell_args], serial=self._serial, timeout=120)


class InterceptionManager(QObject):
    """Owns proxy + CA state for the selected device. One worker per kind."""

    log = pyqtSignal(str, str)
    error = pyqtSignal(str)
    proxy_changed = pyqtSignal(object)   # ProxyState
    proxy_failed = pyqtSignal(str)
    cert_installed = pyqtSignal(bool, str)
    busy_changed = pyqtSignal(bool)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._worker: _ProxyWorker | None = None
        self._cert_worker: _CertWorker | None = None

    @property
    def is_busy(self) -> bool:
        return any(
            w is not None and w.isRunning()
            for w in (self._worker, self._cert_worker)
        )

    # --- proxy ---
    def set_proxy(self, serial: str, host: str, port: int | str) -> None:
        try:
            value = proxy_value(host, port)
        except ValueError as exc:
            self.error.emit(str(exc))
            return
        self._start_proxy(serial, "set", value)
        self.log.emit(f"Setting proxy on {serial} → {value}…", "info")

    def clear_proxy(self, serial: str) -> None:
        self._start_proxy(serial, "clear")
        self.log.emit(f"Clearing proxy on {serial}…", "info")

    def refresh_status(self, serial: str) -> None:
        self._start_proxy(serial, "status")

    def _start_proxy(self, serial: str, action: str, value: str | None = None) -> None:
        if self.is_busy:
            return
        self.busy_changed.emit(True)
        worker = _ProxyWorker(serial, action, value)
        worker.done.connect(self._on_proxy_done)
        worker.failed.connect(self._on_failed)
        worker.finished.connect(self._clear_proxy_worker)
        self._worker = worker
        worker.start()

    def _on_proxy_done(self, state: ProxyState) -> None:
        if state.value:
            self.log.emit(f"Proxy on {state.serial}: {state.value}", "success")
        else:
            self.log.emit(f"Proxy on {state.serial}: none set", "info")
        self.proxy_changed.emit(state)

    # --- CA certificate ---
    def install_ca_cert(self, serial: str, cert_path: str) -> None:
        if self.is_busy:
            return
        self.busy_changed.emit(True)
        self.log.emit(f"Installing CA certificate on {serial}…", "info")
        worker = _CertWorker(serial, cert_path)
        worker.progress.connect(self.log)
        worker.done.connect(self._on_cert_done)
        worker.failed.connect(self._on_cert_failed)
        worker.finished.connect(self._clear_cert_worker)
        self._cert_worker = worker
        worker.start()

    def _on_cert_done(self, message: str) -> None:
        self.log.emit(message, "success")
        self.cert_installed.emit(True, message)

    def _on_cert_failed(self, message: str) -> None:
        self.error.emit(message)
        self.log.emit(message, "error")
        self.cert_installed.emit(False, message)

    # --- shared ---
    def _on_failed(self, message: str) -> None:
        # Proxy-worker failure only (cert failures go through _on_cert_failed).
        self.error.emit(message)
        self.log.emit(message, "error")
        self.proxy_failed.emit(message)

    def _clear_proxy_worker(self) -> None:
        self._worker = None
        self.busy_changed.emit(False)

    def _clear_cert_worker(self) -> None:
        self._cert_worker = None
        self.busy_changed.emit(False)
