# Changelog

## 2.0.0 (2026-11-27): rebuild

Rebuilt after most of the project was lost. Recovered: the Electron GUI
(main, preload, renderer, settings, style), `system_info.c`, the Python
`system_info.py`, and the DXVK 2.6.2 DLLs.

### Added
* Python package `backend/tini` with a CLI (`python3 -m tini`) and JSON
  output for the GUI.
* Game library of 30 presets (24 titles + 6 generic recipes) with
  validation and a user override file.
* Prefix management: shared prefixes per architecture, per-game prefixes on
  request, state tracking so unchanged settings are never re-applied.
* DXVK install/uninstall/status with PE-header architecture checks and
  checksum-based idempotent copies.
* `native/tini_helper.c`: sysctl-based system info (incl. Rosetta detection)
  and a detached launcher that raises the fd limit for esync.
* `native/win/system_info.c` reworked: JSON output, real Windows version via
  `RtlGetVersion`, Wine detection, DXVK-vs-builtin check; no forced pause.
* GUI: searchable library with status badges, per-game detail panel,
  remembered exe paths, streamed launch log, Compatibility page, more
  settings (DXVK HUD, Wine and Python paths), working Exit.
* `scripts/setup-macos.sh`, pytest suite, docs.

### Changed
* GUI security: `contextIsolation` + `sandbox` on, `webSecurity` back on,
  Content-Security-Policy on every page.
* Backend is spawned with an argument array instead of a shell string, which
  fixes command injection through exe paths and breakage on paths with
  quotes.

### Removed
* Fortnite and Valorant presets and the registry rewriting of CPU and
  Windows identity values. Both games use anti-cheat that can't run under
  Wine, and disguising the system to get around it breaks their terms of
  service. They're now listed as unsupported, with the reason. See
  docs/ANTI_CHEAT.md.
