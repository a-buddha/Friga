""" Static TLS-pinning / networking-stack detection for an APK.

Before you spend a session guessing which unpinning script an app needs, this
reads the APK straight off disk - no device, no frida - and fingerprints the
networking and pinning frameworks that decide *which* bypass will actually work.
OkHttp's CertificatePinner, TrustKit, Conscrypt's TrustManagerImpl, Appmattus
certificate transparency, Cronet, Flutter (which ignores the system proxy
entirely) and React Native each want a different approach, and getting it wrong
is the usual reason "the universal script" silently does nothing.

Everything here is pure (zip entry listing + byte scanning of the dex string
pool + native lib names), so it is cheap to run and trivial to unit-test. Dex
files store their strings as UTF-8 in a pool, so a class/package name compiled
into the app still appears verbatim as bytes - which is what the signature scan
keys off, without needing to parse the dex format.
"""

from __future__ import annotations

import zipfile
from dataclasses import dataclass, field
from pathlib import Path

# Bundled-script @name values, so a finding can point at a concrete script in
# the library. Kept as plain strings (not imports) to keep this module free of
# any Qt / script-store dependency.
_SCRIPT_MULTIPLE = "SSL Pinning Bypass (Multiple Methods)"
_SCRIPT_UNIVERSAL = "Universal Root & SSL Pinning Bypass (All-in-One)"


@dataclass(frozen=True)
class _Signature:
    key: str
    label: str
    # Byte patterns searched for in the dex string pool. Any one hit = detected.
    patterns: tuple[bytes, ...]
    recommended_script: str | None
    note: str


# Ordered roughly most-specific first, so the summary reads sensibly.
_DEX_SIGNATURES: tuple[_Signature, ...] = (
    _Signature(
        "flutter", "Flutter (BoringSSL)",
        (b"io/flutter/embedding", b"flutter/runtime"),
        None,
        "Flutter pins in native BoringSSL and ignores the Android proxy/CA "
        "store - a Java unpin will not help. Route its traffic with a native "
        "hook (reFlutter / libflutter.so patch) and force the proxy at the "
        "socket level.",
    ),
    _Signature(
        "cronet", "Cronet / Chromium net",
        (b"org/chromium/net", b"J/N.java"),
        _SCRIPT_UNIVERSAL,
        "Cronet does its own verification in native code; the all-in-one script "
        "covers the common Cronet path, but confirm traffic actually diverts.",
    ),
    _Signature(
        "appmattus_ct", "Appmattus certificate transparency",
        (b"com/appmattus/certificatetransparency",),
        _SCRIPT_UNIVERSAL,
        "Certificate transparency enforcement on top of pinning - the all-in-one "
        "script includes an Appmattus CT bypass.",
    ),
    _Signature(
        "trustkit", "TrustKit",
        (b"com/datatheorem/android/trustkit",),
        _SCRIPT_MULTIPLE,
        "TrustKit configuration-based pinning - covered by the multiple-methods "
        "script.",
    ),
    _Signature(
        "okhttp", "OkHttp CertificatePinner",
        (b"okhttp3/CertificatePinner", b"com/squareup/okhttp/CertificatePinner"),
        _SCRIPT_MULTIPLE,
        "Standard OkHttp pinning - the multiple-methods script handles it.",
    ),
    _Signature(
        "conscrypt", "Conscrypt TrustManagerImpl",
        (b"conscrypt/TrustManagerImpl", b"org/conscrypt/TrustManagerImpl"),
        _SCRIPT_MULTIPLE,
        "Platform TrustManager path - covered by the multiple-methods script.",
    ),
    _Signature(
        "reactnative", "React Native (OkHttp underneath)",
        (b"com/facebook/react", b"libreactnativejni"),
        _SCRIPT_MULTIPLE,
        "React Native networks over OkHttp, so the OkHttp bypass usually applies; "
        "pinning added via react-native-ssl-pinning may need extra hooks.",
    ),
)

# Native libraries worth calling out by basename, independent of the dex scan.
_NATIVE_FLAGS: dict[str, str] = {
    "libflutter.so": "Flutter engine present (native BoringSSL pinning likely).",
    "libcronet": "Cronet native library present.",
    "libreactnativejni.so": "React Native present.",
    "libssl.so": "Statically/!dynamically linked OpenSSL/BoringSSL - possible "
                 "native pinning.",
    "libconscrypt_jni.so": "Conscrypt JNI present.",
}

_DEX_PREFIX = "classes"
_DEX_SUFFIX = ".dex"


@dataclass(frozen=True)
class Finding:
    key: str
    label: str
    note: str
    recommended_script: str | None


@dataclass
class PinningReport:
    frameworks: list[Finding] = field(default_factory=list)
    native_libs: list[str] = field(default_factory=list)
    native_notes: list[str] = field(default_factory=list)
    abis: list[str] = field(default_factory=list)
    error: str | None = None

    @property
    def recommended_scripts(self) -> list[str]:
        """Unique recommended scripts, order preserved, most-specific first."""
        seen: list[str] = []
        for f in self.frameworks:
            if f.recommended_script and f.recommended_script not in seen:
                seen.append(f.recommended_script)
        return seen

    @property
    def detected(self) -> bool:
        return bool(self.frameworks or self.native_notes)

    def summary(self) -> str:
        if self.error:
            return f"Could not analyse APK: {self.error}"
        if not self.detected:
            return (
                "No known pinning/networking framework fingerprints found. The app "
                "may not pin, may use a custom scheme, or may be heavily obfuscated - "
                "try the all-in-one script and watch the proxy."
            )
        lines = ["Detected:"]
        for f in self.frameworks:
            lines.append(f"  • {f.label} - {f.note}")
        for n in self.native_notes:
            lines.append(f"  • {n}")
        if self.recommended_scripts:
            lines.append("")
            lines.append("Suggested script(s): " + ", ".join(self.recommended_scripts))
        return "\n".join(lines)


def scan_blob(blob: bytes, signatures: tuple[_Signature, ...] = _DEX_SIGNATURES) -> set[str]:
    """Return the keys of every signature whose pattern appears in ``blob``."""
    hits: set[str] = set()
    for sig in signatures:
        if any(pat in blob for pat in sig.patterns):
            hits.add(sig.key)
    return hits


def _lib_abis_and_names(names: list[str]) -> tuple[list[str], list[str]]:
    abis: list[str] = []
    libs: list[str] = []
    for name in names:
        if name.startswith("lib/") and name.count("/") >= 2 and name.endswith(".so"):
            parts = name.split("/")
            abi, base = parts[1], parts[-1]
            if abi not in abis:
                abis.append(abi)
            if base not in libs:
                libs.append(base)
    return sorted(abis), libs


def analyze_apk(apk: str | Path) -> PinningReport:
    """Fingerprint an APK's pinning/networking stack. Never raises for a bad file -
    the reason lands in ``report.error`` instead, so a UI can show it inline."""
    report = PinningReport()
    path = Path(apk)
    if not path.is_file():
        report.error = f"File not found: {path}"
        return report
    try:
        with zipfile.ZipFile(path) as zf:
            names = zf.namelist()
            report.abis, report.native_libs = _lib_abis_and_names(names)

            # Native-library callouts (substring match: libcronet.so, libcronet.109…).
            for lib in report.native_libs:
                for needle, note in _NATIVE_FLAGS.items():
                    if lib.startswith(needle) or lib == needle:
                        if note not in report.native_notes:
                            report.native_notes.append(note)

            # Scan each dex for framework fingerprints.
            hits: set[str] = set()
            for name in names:
                base = name.rsplit("/", 1)[-1]
                if base.startswith(_DEX_PREFIX) and base.endswith(_DEX_SUFFIX):
                    try:
                        hits |= scan_blob(zf.read(name))
                    except (KeyError, zipfile.BadZipFile, OSError):
                        continue
    except (zipfile.BadZipFile, OSError) as exc:
        report.error = str(exc)
        return report

    for sig in _DEX_SIGNATURES:
        if sig.key in hits:
            report.frameworks.append(
                Finding(sig.key, sig.label, sig.note, sig.recommended_script)
            )
    return report
