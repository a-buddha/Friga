"""ABI → frida-arch mapping and bundled-tool resolution guards. Qt-free."""
from __future__ import annotations

import pytest

from core import resources


@pytest.mark.parametrize(
    "abi,expected",
    [
        ("arm64-v8a", "arm64"),
        ("armeabi-v7a", "arm"),
        ("armeabi", "arm"),
        ("x86_64", "x86_64"),
        ("x86", "x86"),
        ("  arm64-v8a  ", "arm64"),  # stripped
    ],
)
def test_frida_arch_for_known_abis(abi, expected):
    assert resources.frida_arch_for_abi(abi) == expected


def test_frida_arch_for_unknown_abi_is_none():
    assert resources.frida_arch_for_abi("mips64") is None


def test_frida_server_rejects_unknown_arch():
    with pytest.raises(ValueError):
        resources.resolve_frida_server("sparc")


def test_gadget_rejects_unknown_arch():
    with pytest.raises(ValueError):
        resources.resolve_gadget("sparc")


def test_every_mapped_arch_is_a_known_frida_arch():
    for arch in resources._ABI_TO_FRIDA_ARCH.values():
        assert arch in resources.FRIDA_ARCHES
