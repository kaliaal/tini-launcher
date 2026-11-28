import struct

from tini import presets, system_info


def _write(path, data):
    path.write_bytes(data)
    return str(path)


def test_macho_thin_and_universal(tmp_path):
    thin_x86 = _write(tmp_path / "x86", struct.pack("<II", 0xFEEDFACF, 0x01000007) + b"\0" * 24)
    thin_arm = _write(tmp_path / "arm", struct.pack("<II", 0xFEEDFACF, 0x0100000C) + b"\0" * 24)
    fat = struct.pack(">II", 0xCAFEBABE, 2)
    fat += struct.pack(">IIIII", 0x01000007, 3, 0, 0, 0)
    fat += struct.pack(">IIIII", 0x0100000C, 0, 0, 0, 0)
    universal = _write(tmp_path / "fat", fat)
    assert system_info.macho_arches(thin_x86) == ["x86_64"]
    assert system_info.macho_arches(thin_arm) == ["arm64"]
    assert system_info.macho_arches(universal) == ["x86_64", "arm64"]
    assert system_info.macho_arches(_write(tmp_path / "sh", b"#!/bin/sh\nexit 0\n")) == []
    assert system_info.macho_arches(str(tmp_path / "missing")) == []


def test_wine_binary_follows_shell_wrapper(tmp_path):
    real = tmp_path / "Wine Stable.app/Contents/Resources/wine/bin/wine"
    real.parent.mkdir(parents=True)
    real.write_bytes(struct.pack("<II", 0xFEEDFACF, 0x01000007) + b"\0" * 24)
    wrapper = tmp_path / "wine"
    wrapper.write_text(f'#!/bin/sh\nexec "{real}" "$@"\n')
    assert system_info.wine_binary(str(wrapper)) == str(real)


def _mac(version, rosetta=True, arch=("x86_64",)):
    return {"os": "Darwin", "is_arm": True, "os_version": version,
            "rosetta_installed": rosetta, "wine_arch": list(arch)}


def test_rosetta_warnings_by_macos_version():
    assert system_info.rosetta_warnings({"os": "Linux", "is_arm": False}) == []
    assert "will not open in macOS 28" in system_info.rosetta_warnings(_mac("27.1"))[0]
    later = system_info.rosetta_warnings(_mac("28.0"))
    assert len(later) == 1 and "subset" in later[0]
    # A native arm64 Wine doesn't need Rosetta for itself.
    assert system_info.rosetta_warnings(_mac("28.0", arch=("arm64",))) == []
    missing = system_info.rosetta_warnings(_mac("26.4", rosetta=False))
    assert "softwareupdate --install-rosetta" in missing[0]


def test_library_has_100_plus_untested_presets_and_no_blocked_titles():
    lib = presets.load_library()
    assert len(lib) >= 100
    assert {p.status for p in lib.values()} == {"untested"}
    for blocked in ("fortnite", "valorant", "apex-legends", "gta-online"):
        assert blocked not in lib
    assert "gta-v-legacy" in lib and "gta-iv" in lib
