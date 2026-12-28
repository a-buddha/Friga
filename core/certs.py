""" Certificate helpers for trusting an intercepting proxy's CA on-device.

Pure (no Qt, no ADB) so it is easy to test: turns a Burp/mitmproxy/Caido CA
export (PEM or DER) into the PEM + ``<hash>.0`` filename Android's trust store
expects, and builds the on-device install scripts.

Android names system CA files by OpenSSL's *old* subject hash
(``X509_NAME_hash_old`` = first four bytes, little-endian, of the MD5 of the DER
subject). We reproduce that with ``cryptography`` rather than shelling out to
openssl, which Windows boxes often lack - verified against
``openssl x509 -subject_hash_old`` in the tests.

Two install regimes, chosen from the device API level at runtime:
  * API <= 33 - the classic writable ``/system/etc/security/cacerts`` store.
  * API >= 34 (Android 14+) - the store moved into the Conscrypt APEX, which is
    read-only, so we prepare a dir holding the existing roots + our cert and
    bind-mount it over the store in PID 1 and every zygote namespace (so both
    running and newly-spawned apps see it). Both scripts end by reading the cert
    back and printing FRIGA_CERT_OK / FRIGA_CERT_FAIL, so success is verified on
    device rather than assumed.
"""

from __future__ import annotations

import hashlib

try:
    from cryptography import x509
    from cryptography.hazmat.primitives import serialization
    _HAVE_CRYPTO = True
except ImportError:  # the app still runs; only CA install needs this
    x509 = None  # type: ignore[assignment]
    serialization = None  # type: ignore[assignment]
    _HAVE_CRYPTO = False

REMOTE_TMP = "/data/local/tmp"
LEGACY_STORE = "/system/etc/security/cacerts"
APEX_STORE = "/apex/com.android.conscrypt/cacerts"
LEGACY_MAX_API = 33

_OK = "FRIGA_CERT_OK"
_FAIL = "FRIGA_CERT_FAIL"


class CertError(ValueError):
    """Raised when the supplied bytes are not a usable X.509 certificate."""


def crypto_available() -> bool:
    """True when the optional 'cryptography' package is importable."""
    return _HAVE_CRYPTO


def load_certificate(data: bytes):
    if not _HAVE_CRYPTO:
        raise CertError(
            "The 'cryptography' package is required for CA install. "
            "Install it with: pip install cryptography"
        )
    for loader in (x509.load_pem_x509_certificate, x509.load_der_x509_certificate):
        try:
            return loader(data)
        except ValueError:
            continue
    raise CertError("Not a valid PEM or DER X.509 certificate.")


def cert_to_pem(data: bytes) -> bytes:
    """Normalise PEM-or-DER input to PEM bytes."""
    return load_certificate(data).public_bytes(serialization.Encoding.PEM)


def subject_hash_old(data: bytes) -> str:
    """OpenSSL subject_hash_old of the cert - the stem Android uses for the file."""
    der_subject = load_certificate(data).subject.public_bytes()
    digest = hashlib.md5(der_subject, usedforsecurity=False).digest()
    return f"{int.from_bytes(digest[:4], 'little'):08x}"


def cert_filename(data: bytes) -> str:
    return f"{subject_hash_old(data)}.0"


def _verify_tail(fname: str) -> str:
    """Shell tail that confirms the cert is actually readable in a trust store."""
    return (
        f"if cat {LEGACY_STORE}/{fname} >/dev/null 2>&1 || "
        f"cat {APEX_STORE}/{fname} >/dev/null 2>&1; "
        f"then echo {_OK}; else echo {_FAIL}; fi"
    )


def legacy_install_script(fname: str) -> str:
    """Install into the /system store (API <= 33), as root. Tries a direct write
    if /system is (or can be made) writable; otherwise overlays a tmpfs copy of
    the store that includes our cert - which works on a rooted emulator even when
    it was not started with -writable-system. The tmpfs copy does not survive a
    reboot, which is fine for a testing session."""
    store = LEGACY_STORE
    src = f"{REMOTE_TMP}/{fname}"
    work = f"{REMOTE_TMP}/friga-cacerts"
    return (
        "set +e; "
        f"rm -rf {work}; mkdir -p {work}; "
        f"cp {store}/* {work}/ 2>/dev/null; "
        f"cp {src} {work}/{fname}; "
        f"chmod 644 {work}/*; "
        # 1) direct write if /system is writable
        f"(mount -o rw,remount / 2>/dev/null; mount -o rw,remount /system 2>/dev/null; "
        f"cp {work}/{fname} {store}/{fname} 2>/dev/null); "
        # 2) fall back to a tmpfs overlay seeded with the existing roots + our cert
        f"if ! cat {store}/{fname} >/dev/null 2>&1; then "
        f"mount -t tmpfs tmpfs {store} && cp {work}/* {store}/; fi; "
        f"chmod 644 {store}/* 2>/dev/null; "
        f"(chown 0:0 {store}/* 2>/dev/null || true); "
        f"(chcon u:object_r:system_security_cacerts_file:s0 {store}/* 2>/dev/null || true); "
        + _verify_tail(fname)
    )


def apex_install_script(fname: str) -> str:
    """Android 14+: the Conscrypt APEX store is read-only, so prepare a dir
    holding the EXISTING roots + our cert and bind it over the store in PID 1 and
    every zygote namespace (and overlay the legacy dir some components still
    consult). Guarded: if we can't capture the existing roots we abort WITHOUT
    mounting - overlaying a near-empty store would replace the whole trust store
    with one cert and break all TLS on the device. The verify tail confirms both
    our cert and a healthy root count are present."""
    src = f"{REMOTE_TMP}/{fname}"
    work = f"{REMOTE_TMP}/friga-cacerts"
    apex = APEX_STORE
    legacy = LEGACY_STORE
    return (
        "set +e; "
        f"rm -rf {work}; mkdir -p {work}; "
        f"cp {apex}/* {work}/ 2>/dev/null; "
        f"cp {legacy}/* {work}/ 2>/dev/null; "
        f"SEED=$(ls {work} 2>/dev/null | wc -l); "
        f"cp {src} {work}/{fname}; chmod 644 {work}/* 2>/dev/null; "
        # SAFETY: never overlay if the existing roots weren't captured.
        'if [ "$SEED" -lt 10 ]; then echo FRIGA_CERT_FAIL_SEED; echo "seed=$SEED"; exit 0; fi; '
        f"(chown 0:0 {work}/* 2>/dev/null || true); "
        f"(chcon u:object_r:system_security_cacerts_file:s0 {work}/* 2>/dev/null || true); "
        # overlay the legacy dir (fallback path)
        f"mount -t tmpfs tmpfs {legacy} 2>/dev/null && "
        f"{{ cp {work}/* {legacy}/ 2>/dev/null; chmod 644 {legacy}/* 2>/dev/null; "
        f"chcon u:object_r:system_security_cacerts_file:s0 {legacy}/* 2>/dev/null; }}; "
        # bind the prepared dir over the APEX store in PID 1 + each zygote ns
        f"for pid in 1 $(pidof zygote 2>/dev/null) $(pidof zygote64 2>/dev/null); do "
        f"nsenter --mount=/proc/$pid/ns/mnt -- mount --bind {work} {apex} 2>/dev/null || "
        f"nsenter -t $pid -m -- mount --bind {work} {apex} 2>/dev/null; "
        "done; "
        f"mount --bind {work} {apex} 2>/dev/null; "
        # verify: our cert readable AND the store still holds the existing roots
        f"COUNT=$(ls {apex} 2>/dev/null | wc -l); "
        f"if {{ cat {legacy}/{fname} >/dev/null 2>&1 || cat {apex}/{fname} >/dev/null 2>&1; }} "
        f'&& [ "$COUNT" -ge 10 ]; then echo FRIGA_CERT_OK; '
        f'else echo FRIGA_CERT_FAIL; echo "apexcount=$COUNT"; fi'
    )


def install_script_for_api(api: int, fname: str) -> tuple[str, bool]:
    """Return (script, experimental) for the device's API level."""
    if api <= LEGACY_MAX_API:
        return legacy_install_script(fname), False
    return apex_install_script(fname), True
