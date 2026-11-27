import pytest

from tini import config, dxvk, pe
from tini.wine import Wine


def test_pe_arch_detection():
    assert pe.arch_of(config.DXVK_DIR / "x64" / "d3d11.dll") == "x86_64"
    assert pe.arch_of(config.DXVK_DIR / "x32" / "d3d11.dll") == "x86"
    assert pe.wine_arch_for_exe(config.DXVK_DIR / "x32" / "d3d9.dll") == "win32"


def test_pe_rejects_non_pe(tmp_path):
    f = tmp_path / "x.exe"
    f.write_bytes(b"not a pe file at all" * 10)
    with pytest.raises(pe.NotPEError):
        pe.read_machine(f)


def test_bundle_is_complete():
    assert dxvk.verify_bundle() == []
    assert dxvk.bundle_version() == "2.6.2"


def test_install_places_right_arch_and_is_idempotent(env):
    from tini import prefix
    wine = Wine(env.tini_home / "p", "win64")
    prefix.create(wine, log=lambda m: None)
    assert dxvk.install(wine, log=lambda m: None) is True
    win = wine.prefix / "drive_c" / "windows"
    assert pe.arch_of(win / "system32" / "d3d11.dll") == "x86_64"
    assert pe.arch_of(win / "syswow64" / "d3d11.dll") == "x86"
    assert dxvk.install(wine, log=lambda m: None) is False
    assert set(dxvk.status(wine.prefix).values()) == {"dxvk"}


def test_install_32bit_prefix(env):
    from tini import prefix
    wine = Wine(env.tini_home / "p32", "win32")
    prefix.create(wine, log=lambda m: None)
    dxvk.install(wine, log=lambda m: None)
    assert pe.arch_of(wine.prefix / "drive_c/windows/system32/d3d9.dll") == "x86"
    assert not (wine.prefix / "drive_c/windows/syswow64").exists()
