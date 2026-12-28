"""Certificate hashing + install-script building. Qt-free (needs cryptography)."""
from __future__ import annotations

import datetime
import shutil
import subprocess

import pytest

pytest.importorskip("cryptography")

from cryptography import x509  # noqa: E402
from cryptography.hazmat.primitives import hashes, serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import rsa  # noqa: E402
from cryptography.x509.oid import NameOID  # noqa: E402

from core import certs  # noqa: E402


@pytest.fixture(scope="module")
def ca():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = x509.Name([
        x509.NameAttribute(NameOID.COUNTRY_NAME, "PT"),
        x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Friga"),
        x509.NameAttribute(NameOID.COMMON_NAME, "Friga Test CA"),
    ])
    now = datetime.datetime(2026, 1, 1)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject).issuer_name(subject)
        .public_key(key.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(now).not_valid_after(now + datetime.timedelta(days=3650))
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )
    pem = cert.public_bytes(serialization.Encoding.PEM)
    der = cert.public_bytes(serialization.Encoding.DER)
    return pem, der


def test_hash_is_8_hex(ca):
    pem, _ = ca
    h = certs.subject_hash_old(pem)
    assert len(h) == 8
    int(h, 16)  # valid hex


def test_pem_and_der_same_hash(ca):
    pem, der = ca
    assert certs.subject_hash_old(pem) == certs.subject_hash_old(der)


def test_filename(ca):
    pem, _ = ca
    assert certs.cert_filename(pem) == f"{certs.subject_hash_old(pem)}.0"


def test_der_normalised_to_pem(ca):
    _, der = ca
    assert certs.cert_to_pem(der).startswith(b"-----BEGIN CERTIFICATE-----")


def test_bad_cert_raises():
    with pytest.raises(certs.CertError):
        certs.subject_hash_old(b"definitely not a certificate")


def test_legacy_script(ca):
    pem, _ = ca
    fname = certs.cert_filename(pem)
    script, experimental = certs.install_script_for_api(30, fname)
    assert not experimental
    assert certs.LEGACY_STORE in script
    assert fname in script
    assert "tmpfs" in script          # works without -writable-system
    assert "FRIGA_CERT_OK" in script


def test_apex_script(ca):
    pem, _ = ca
    fname = certs.cert_filename(pem)
    script, experimental = certs.install_script_for_api(34, fname)
    assert experimental
    assert certs.APEX_STORE in script
    assert fname in script


@pytest.mark.skipif(not shutil.which("openssl"), reason="openssl not on PATH")
def test_matches_openssl_subject_hash_old(ca, tmp_path):
    pem, _ = ca
    p = tmp_path / "ca.pem"
    p.write_bytes(pem)
    out = subprocess.run(
        ["openssl", "x509", "-in", str(p), "-subject_hash_old", "-noout"],
        capture_output=True, text=True, check=True,
    ).stdout.strip()
    assert certs.subject_hash_old(pem) == out
