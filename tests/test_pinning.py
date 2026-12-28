"""Static pinning/framework detector. Qt-free; builds tiny fake APKs."""
from __future__ import annotations

import zipfile

from core.pinning import analyze_apk, scan_blob


def _make_apk(path, dex_blobs=None, lib_names=()):
    with zipfile.ZipFile(path, "w") as zf:
        for i, blob in enumerate(dex_blobs or []):
            zf.writestr("classes.dex" if i == 0 else f"classes{i+1}.dex", blob)
        for name in lib_names:
            zf.writestr(name, b"\x7fELF")


def test_scan_blob_detects_okhttp():
    assert "okhttp" in scan_blob(b"....Lokhttp3/CertificatePinner;....")


def test_scan_blob_empty():
    assert scan_blob(b"nothing here") == set()


def test_okhttp_apk(tmp_path):
    apk = tmp_path / "app.apk"
    _make_apk(apk, dex_blobs=[b"xxx okhttp3/CertificatePinner yyy"],
              lib_names=["lib/arm64-v8a/libfoo.so"])
    report = analyze_apk(apk)
    keys = {f.key for f in report.frameworks}
    assert "okhttp" in keys
    assert report.abis == ["arm64-v8a"]
    assert report.recommended_scripts  # non-empty
    assert report.detected


def test_flutter_native_and_dex(tmp_path):
    apk = tmp_path / "flutter.apk"
    _make_apk(apk, dex_blobs=[b"io/flutter/embedding/engine"],
              lib_names=["lib/arm64-v8a/libflutter.so"])
    report = analyze_apk(apk)
    keys = {f.key for f in report.frameworks}
    assert "flutter" in keys
    assert any("Flutter" in n for n in report.native_notes)


def test_multidex_scanned(tmp_path):
    apk = tmp_path / "multi.apk"
    _make_apk(apk, dex_blobs=[b"nothing", b"com/datatheorem/android/trustkit here"])
    keys = {f.key for f in analyze_apk(apk).frameworks}
    assert "trustkit" in keys


def test_no_pinning_found(tmp_path):
    apk = tmp_path / "plain.apk"
    _make_apk(apk, dex_blobs=[b"just some bytes"])
    report = analyze_apk(apk)
    assert not report.detected
    assert "No known" in report.summary()


def test_missing_file():
    report = analyze_apk("/does/not/exist.apk")
    assert report.error
    assert "not found" in report.summary().lower()


def test_bad_zip(tmp_path):
    bad = tmp_path / "bad.apk"
    bad.write_bytes(b"not a zip")
    assert analyze_apk(bad).error
