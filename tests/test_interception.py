"""Proxy value building/parsing. Imports PyQt6 (QtCore) -> skipped if absent."""
from __future__ import annotations

import pytest

pytest.importorskip("PyQt6.QtCore")

from core import interception  # noqa: E402


@pytest.mark.parametrize("host,port,expected", [
    ("127.0.0.1", 8080, "127.0.0.1:8080"),
    ("10.0.2.2", "8888", "10.0.2.2:8888"),
    ("  192.168.1.5 ", 9090, "192.168.1.5:9090"),
])
def test_proxy_value_ok(host, port, expected):
    assert interception.proxy_value(host, port) == expected


@pytest.mark.parametrize("host,port", [("", 8080), ("h", 0), ("h", 70000), ("h", -1)])
def test_proxy_value_rejects_bad_input(host, port):
    with pytest.raises(ValueError):
        interception.proxy_value(host, port)


@pytest.mark.parametrize("raw", [":0", "null", "", "  ", "0", None])
def test_parse_proxy_unset(raw):
    assert interception.parse_proxy(raw) is None


def test_parse_proxy_set():
    assert interception.parse_proxy(" 127.0.0.1:8080\n") == "127.0.0.1:8080"
