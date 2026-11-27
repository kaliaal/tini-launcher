# Adding a game

Add an entry to `backend/data/games.json`, or, to keep it out of the repo,
to `$TINI_HOME/games.json` (same format; entries there override built-in
ones field by field).

```json
{
  "games": [
    {
      "id": "my-game",
      "name": "My Game",
      "store": "GOG",
      "windows_version": "win10",
      "arch": "win64",
      "graphics_api": "d3d11",
      "dxvk": true,
      "dll_overrides": { "xaudio2_7": "n,b" },
      "env": { "DXVK_ASYNC": "1" },
      "dpi": 144,
      "own_prefix": false,
      "args": ["-windowed"],
      "status": "untested",
      "notes": "Shown in the GUI's detail panel."
    }
  ]
}
```

Only `id` and `name` are required. Defaults: Windows 10, 64-bit, DXVK on,
shared prefix.

## Fields

| Field | Values | Notes |
|---|---|---|
| `id` | lowercase letters, digits, `-` | Used on the command line and as the prefix name with `own_prefix` |
| `windows_version` | `winxp` `win7` `win8` `win81` `win10` `win11` | Applied with `winecfg -v`, exactly as if set by hand in winecfg |
| `arch` | `win64` `win32` | `win32` for 32-bit-only games that misbehave under WoW64 |
| `graphics_api` | `d3d8` `d3d9` `d3d10` `d3d11` `opengl` `vulkan` | Informational, shown in the GUI |
| `dxvk` | `true` `false` | Turn off for OpenGL/Vulkan games or when DXVK fails |
| `dll_overrides` | `{dll: "n" / "b" / "n,b" / "b,n" / ""}` | `n` native, `b` builtin, empty disables the DLL |
| `env` | `{NAME: value}` | `WINEPREFIX` and `WINEARCH` are managed for you and rejected here |
| `dpi` | 72 to 480 | Overrides the Settings page value for this game |
| `own_prefix` | `true` `false` | Use when a game installs runtimes or needs settings that would break others |
| `args` | list of strings | Passed to the exe |
| `status` | `platinum` `gold` `silver` `bronze` `untested` | Fill in after testing on real hardware |

Unknown keys are rejected, which catches typos.

## Testing a new preset

```sh
cd backend
python3 -m tini show my-game
python3 -m tini launch my-game /path/to/game.exe --dry-run   # prints env and command
python3 -m tini launch my-game /path/to/game.exe --wait      # runs and waits
python3 -m pytest -q                                          # library still validates
```

Then set `status` based on how it ran:

* **platinum**: works out of the box
* **gold**: works after the preset's tweaks
* **silver**: playable with minor issues (note them)
* **bronze**: starts but has serious issues
* **untested**: nobody has tried it yet

## Titles that won't work

If a game uses kernel-level anti-cheat, add it to
`backend/data/unsupported.json` instead, with a short reason. See
[ANTI_CHEAT.md](ANTI_CHEAT.md).
