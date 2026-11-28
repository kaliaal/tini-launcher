# Troubleshooting

Every launch writes a log to `$TINI_HOME/logs/<game>-<time>.log`
(Compatibility → Open logs folder). Start there.

For more Wine output, set `"winedebug": "+loaddll,err+all"` in the settings
file, or run from the terminal:

```sh
cd backend
WINEDEBUG=+loaddll python3 -m tini launch my-game /path/game.exe --wait
```

## "Electron failed to install correctly"

`npm start` says this when `gui/node_modules/electron` has no binary. It
happens when npm blocks install scripts, and with Electron 36 on Node 26,
whose installer exits without error after unpacking only the licence files.
Fix it with:

```sh
cd gui && npm run fix-electron
```

That runs `scripts/install-electron.sh`, which downloads the Electron release
zip for your Mac's CPU (arm64 or x64) from GitHub, checks it against the
release's SHA-256 list, unpacks it into `node_modules/electron/dist` and
writes `path.txt`. `scripts/setup-macos.sh` runs it automatically.

## "Wine was not found"

Install it (`brew install --cask wine-stable`) or set the Wine path on the
Settings page. On macOS, an app started from Finder has a short `PATH`;
the GUI adds `/opt/homebrew/bin` and `/usr/local/bin`, but a Wine in another
location needs the explicit path.

## The game window is black, or "Failed to create Vulkan instance"

DXVK can't get a working Vulkan device.

1. Check the Compatibility page: is MoltenVK found? If not,
   `brew install molten-vk`.
2. Try the same exe with `generic-wined3d`, which uses Wine's OpenGL
   renderer instead of DXVK. If that works, add `"dxvk": false` to the game's
   preset.
3. DXVK 2.x needs Vulkan features MoltenVK may not expose on older macOS.
   A Wine build that bundles its own DXVK/MoltenVK may do better.

## "Bad EXE format" or "is 64-bit but preset uses a 32-bit prefix"

The exe and the preset disagree on architecture. Use a 64-bit preset
(`generic-dx11`) or set `"arch": "win64"` in the preset.

## The game is tiny or blurry

Raise DPI on the Settings page (144 is 150%, 192 is 200%), or turn on Retina
mode. Retina mode renders at full resolution, which looks sharp but costs
GPU time.

## "Too many open files" or random hangs with esync

Build the native helper (`make -C native`). It raises the open-file limit
before starting Wine. Without it, add `"WINEESYNC": "0"` to the game's `env`.

## Start over with a prefix

```sh
cd backend
python3 -m tini prefix list
python3 -m tini prefix delete shared-win64     # recreated on next launch
```

## Remove DXVK from a prefix

```sh
python3 -m tini dxvk uninstall --prefix shared-win64
```

## Check what Windows sees inside the prefix

```sh
make -C native win
WINEPREFIX="$HOME/Library/Application Support/tini-launcher/prefixes/shared-win64" \
  wine64 native/build/system_info.exe
```

`windows_version` should match the preset, and `d3d11_is_wine_builtin`
should be `false` when DXVK is active.
