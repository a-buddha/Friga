"""Script metadata-header parsing and the on-disk store. Qt-free."""
from __future__ import annotations

import pytest

from core import script_store
from core.script_store import ScriptStore, ScriptStoreError

_HEADER = """\
/**
 * @name SSL Pinning Bypass (Multiple Methods)
 * @category Network
 * @platform android
 * @description Disables TLS pinning.
 * @author akabe1
 */
console.log("hi");
"""


def test_parse_header_extracts_tags():
    tags = script_store.parse_header(_HEADER)
    assert tags["name"] == "SSL Pinning Bypass (Multiple Methods)"
    assert tags["category"] == "Network"
    assert tags["platform"] == "android"
    assert tags["author"] == "akabe1"


def test_parse_header_no_block_returns_empty():
    assert script_store.parse_header("console.log(1);") == {}


def test_category_key_orders_known_before_unknown():
    network = script_store._category_key("Network")
    other = script_store._category_key("Zzz Custom")
    assert network < other


def test_store_roundtrip(tmp_path):
    store = ScriptStore(tmp_path)
    store.save("my hook", "console.log(1);")
    assert store.exists("my hook")
    assert "console.log(1);" in store.load("my hook")
    assert "my hook" in store.list_scripts()
    store.delete("my hook")
    assert not store.exists("my hook")


def test_store_rejects_unsafe_names(tmp_path):
    store = ScriptStore(tmp_path)
    with pytest.raises(ScriptStoreError):
        store.save("../../etc/passwd", "x")


def test_store_load_missing_raises(tmp_path):
    store = ScriptStore(tmp_path)
    with pytest.raises(ScriptStoreError):
        store.load("nope")
