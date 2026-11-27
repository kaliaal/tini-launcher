# Architecture

This page covers the launcher on the Mac. The optional AWS service that
collects launch results and serves community presets is in
[cloud/ARCHITECTURE.md](cloud/ARCHITECTURE.md).

tini launcher has three layers. Each one can be used on its own.

1. **GUI** (`gui/`, Electron). Shows the library, remembers each game's
   `.exe`, and streams launch progress.
2. **Backend** (`backend/tini/`, Python standard library only). Owns all
   Wine knowledge: presets, prefixes, DXVK, environment, launching. Also a
   CLI.
3. **Native** (`native/`, C). A host-side helper for system info and
   process launching, and a Windows-side probe that runs inside a prefix.

## What happens when you press Launch

1. The renderer calls `window.tini.launchGame(id, exePath)` (preload bridge,
   context isolated, sandboxed).
2. `main.js` checks the game id against `^[a-z0-9-]+$` and the path ends in
   `.exe`, then spawns `python3 -m tini --json --settings <file> launch <id> <exe>`
   with an argument array. There is no shell, so paths with spaces, quotes
   or `$` are safe.
3. `presets.get(id)` loads `games.json`, merges the user's
   `$TINI_HOME/games.json`, validates the entry and refuses titles listed in
   `unsupported.json`.
4. `launcher.check_exe` reads the exe's PE header (`pe.py`). A 64-bit exe
   with a 32-bit preset is rejected with a clear message instead of Wine's
   "Bad EXE format".
5. `prefix.configure` brings the prefix in line with the preset:
   * `wineboot -u` if the prefix doesn't exist yet,
   * `winecfg -v <version>` for the Windows version,
   * `HKCU\Control Panel\Desktop\LogPixels` for DPI,
   * `HKCU\Software\Wine\Mac Driver\RetinaMode`,
   * `HKCU\Software\Wine\DllOverrides` for overrides (only the diff),
   * `dxvk.install` copies DLLs whose SHA-256 differs.
   The applied settings are stored in `<prefix>/.tini-state.json`; anything
   unchanged is skipped next time, so a repeat launch runs no Wine setup
   commands at all.
6. `launcher.build_env` assembles `WINEPREFIX`, `WINEARCH`,
   `WINEDLLOVERRIDES`, esync/msync flags, DXVK's HUD, log and state-cache
   paths, and the preset's own variables.
7. The game is started through `tini-helper launch`, which double-forks,
   `setsid()`s, raises `RLIMIT_NOFILE`, redirects output to
   `$TINI_HOME/logs/<game>-<time>.log`, and returns the pid. Without the
   helper, Python's `Popen(start_new_session=True)` does the same minus the
   fd limit.
8. Each backend step prints a JSON line; the GUI shows them in the log box.

## Prefixes

| Prefix | Used by |
|---|---|
| `shared-win64` | every 64-bit preset without `own_prefix` |
| `shared-win32` | every 32-bit preset without `own_prefix` |
| `<game id>` | presets with `"own_prefix": true` (games that install runtimes or need conflicting settings) |

Prefixes live in `$TINI_HOME/prefixes`. `TINI_HOME` defaults to
`~/Library/Application Support/tini-launcher` on macOS.

Sharing a prefix is the main reason setup is fast after the first game:
`wineboot` on a fresh prefix is the slowest step by far, and a shared prefix
pays it once.

## DXVK

`dxvk/x64` holds the 64-bit DLLs, `dxvk/x32` the 32-bit ones, as in the
official release tarball. In a 64-bit prefix, 64-bit DLLs go to
`windows/system32` and 32-bit ones to `windows/syswow64` (Windows' naming is
backwards; this is correct). `dxvk.verify_bundle()` reads each DLL's PE
header so a mixed-up bundle fails loudly before anything is copied.

On macOS, DXVK needs Vulkan, which MoltenVK provides over Metal. DXVK 2.x
asks for Vulkan features that stock MoltenVK only partly supports, so some
games will need `generic-wined3d` (Wine's OpenGL path) or a Wine build that
ships its own DXVK/MoltenVK. The Compatibility page shows whether MoltenVK
was found.

## Native pieces

`native/tini_helper.c` (host, macOS or Linux):

* `tini-helper info` reads `machdep.cpu.brand_string`, `hw.memsize`,
  `kern.osproductversion`, `hw.optional.arm64` and `sysctl.proc_translated`
  (Rosetta) directly through `sysctlbyname`, and prints JSON.
* `tini-helper launch` forks, `setsid()`s, forks again so the game is
  re-parented to launchd, raises the open-file limit (Wine's esync opens one
  descriptor per sync object, and macOS defaults to 256), redirects output,
  and passes `exec` errors back through a close-on-exec pipe so a bad path
  is reported instead of silently vanishing.

`native/win/system_info.c` (built with mingw, runs inside Wine): reports the
architecture, the Windows version from `RtlGetVersion` (not the
compatibility-shimmed `GetVersionEx`), whether `ntdll` exports
`wine_get_version`, and whether the loaded `d3d11.dll` is Wine's builtin
(Wine marks its builtins with "Wine builtin DLL" at offset 0x40) or DXVK.
It's the quickest way to confirm a preset took effect:

```sh
make -C native win
WINEPREFIX="$HOME/Library/Application Support/tini-launcher/prefixes/shared-win64" \
  wine64 native/build/system_info.exe
```

## Settings file

The GUI stores settings in Electron's `userData` folder as `settings.json`
and passes its path to the backend with `--settings`:

```json
{
  "dpi": 96,
  "retina": false,
  "dxvk_hud": "0",
  "wine_path": "",
  "python_path": "",
  "exe_paths": { "skyrim-se": "/Users/me/Games/Skyrim/SkyrimSE.exe" }
}
```
