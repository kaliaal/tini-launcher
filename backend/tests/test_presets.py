import json

import pytest

from tini import presets


def test_library_loads_and_validates():
    lib = presets.load_library()
    assert "generic-dx11" in lib
    assert len(lib) >= 25
    for p in lib.values():
        assert p.windows_version in presets.WINDOWS_VERSIONS


def test_no_kernel_anticheat_titles_in_library():
    lib = presets.load_library()
    assert not set(lib) & set(presets.load_unsupported())


def test_unsupported_title_is_refused_with_reason():
    with pytest.raises(presets.PresetError, match="anti-cheat|Vanguard|kernel"):
        presets.get("valorant")


def test_user_file_cannot_reenable_unsupported(env):
    env.tini_home.mkdir(parents=True)
    (env.tini_home / "games.json").write_text(json.dumps(
        {"games": [{"id": "fortnite", "name": "Fortnite"}]}))
    assert "fortnite" not in presets.load_library()


def test_user_file_overrides_builtin(env):
    env.tini_home.mkdir(parents=True)
    (env.tini_home / "games.json").write_text(json.dumps(
        {"games": [{"id": "hades", "dpi": 144},
                   {"id": "my-game", "name": "My Game", "windows_version": "win7"}]}))
    lib = presets.load_library()
    assert lib["hades"].dpi == 144 and lib["hades"].name == "Hades"
    assert lib["my-game"].windows_version == "win7"


def test_shared_vs_own_prefix():
    lib = presets.load_library()
    assert lib["hades"].prefix_name == "shared-win64"
    assert lib["fallout-nv"].prefix_name == "shared-win32"
    assert lib["dark-souls-3"].prefix_name == "dark-souls-3"


def test_dxvk_overrides_merge_with_preset_overrides():
    p = presets.validate({"id": "x", "name": "X", "dll_overrides": {"d3d9": "b", "xinput1_3": "n"}})
    o = p.effective_overrides()
    assert o["d3d11"] == "n,b" and o["d3d9"] == "b" and o["xinput1_3"] == "n"
    assert presets.validate({"id": "y", "name": "Y", "dxvk": False}).effective_overrides() == {}


@pytest.mark.parametrize("bad", [
    {"id": "Bad Id", "name": "x"},
    {"id": "x", "name": "x", "windows_version": "win95"},
    {"id": "x", "name": "x", "env": {"WINEPREFIX": "/tmp"}},
    {"id": "x", "name": "x", "env": {"bad name": "1"}},
    {"id": "x", "name": "x", "dll_overrides": {"d3d9": "nope"}},
    {"id": "x", "name": "x", "dpi": 10},
    {"id": "x", "name": "x", "PROCESSOR_IDENTIFIER": "Intel"},
    {"id": "x", "name": "x", "env": {"PROCESSOR_IDENTIFIER": "Intel"}},
])
def test_invalid_presets_rejected(bad):
    with pytest.raises(presets.PresetError):
        presets.validate(bad)
