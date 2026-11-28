# tini launcher

Run Windows games on macOS through Wine and DXVK, from one small app.

tini launcher picks a compatibility recipe for each game (Windows version,
DLL overrides, DXVK, DPI, environment), builds and maintains the Wine
prefix for it, installs DXVK, and launches the game detached with its own
log file. An Electron GUI sits on top of a Python backend and a small C
helper.

![Library](docs/screenshots/library.png)

## Quick start (macOS)

```sh
./scripts/setup-macos.sh     # Wine, MoltenVK, Rosetta, native helper, node modules
cd gui && npm start
```

Pick a game, choose its `.exe`, press **Launch Game**. The first launch
creates a prefix (about a minute); later launches skip everything that is
already set up.

The library has 105 presets (99 games plus 6 generic recipes). A preset is
only a starting recipe: Windows version, DLL overrides, DXVK on or off,
environment. Every preset is marked **untested** until someone reports a
real launch, and any other Windows game can be launched with a generic
preset. Games with kernel-level anti-cheat (Valorant, Fortnite, Apex,
GTA Online, ...) are listed as unsupported and refused.

From the terminal, without the GUI:

```sh
cd backend
python3 -m tini list
python3 -m tini launch skyrim-se ~/Games/Skyrim/SkyrimSE.exe
python3 -m tini launch generic-dx11 ~/Games/Whatever/game.exe --dry-run
```

## How it fits together

```
 Electron GUI (gui/)                     Python backend (backend/tini)
 ───────────────────                     ─────────────────────────────
 index.html   library + launch   ──IPC──▶ main.js ──spawn──▶ python3 -m tini --json …
 compat.html  system + prefixes            (no shell; argv only)      │
 settings.html DPI, Retina, HUD                                        ├─ presets.py   game recipes
                                                                       ├─ prefix.py    create/configure prefix
                                                                       ├─ dxvk.py      install DXVK DLLs
                                                                       ├─ pe.py        read PE headers
                                                                       └─ launcher.py  env + launch
                                                                                │
                              native/tini-helper (C) ◀─────────────────────────┘
                              detach, raise fd limit, log, report pid
                                        │
                                        ▼
                      wine64 game.exe ── D3D ─▶ DXVK ─▶ Vulkan ─▶ MoltenVK ─▶ Metal
```

More detail in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Community compatibility (AWS, opt-in)

"ProtonDB, but automated, for Apple Silicon." With the user's permission,
every launch reports whether it worked; an AWS service diagnoses crash
logs, keeps a score per game, per chip family and per set of settings,
and gives the next person the settings that worked best on their chip.
Both switches are off by default ([what's sent](docs/cloud/PRIVACY.md)).

```mermaid
flowchart LR
  L[tini launcher] -- "launch" --> W[watcher<br/>waits for exit]
  W --> O[(outbox<br/>on disk)]
  O -- "POST /v1/reports" --> G[API Gateway<br/>HTTP API]
  L -- "GET /v1/presets/{game}<br/>first launch" --> G
  G --> I[Lambda ingest<br/>validate, scrub, classify]
  G --> P[Lambda presets<br/>Wilson-score ranking]
  I -- transaction --> D[(DynamoDB<br/>per game, chip, config)]
  I --> S[(S3<br/>scrubbed reports, 90 days)]
  P -- query --> D
  I -.-> C[CloudWatch<br/>dashboard + alarms]
```

| | |
|---|---|
| Architecture and API | [docs/cloud/ARCHITECTURE.md](docs/cloud/ARCHITECTURE.md) |
| Deploy to your own account | [docs/cloud/DEPLOY.md](docs/cloud/DEPLOY.md) |
| Cost at 10 / 1k / 100k users | [docs/cloud/COST.md](docs/cloud/COST.md) |
| Design decisions (serverless, keys, privacy, retries, IAM) | [docs/adr/](docs/adr/README.md) |
| Privacy: what is and isn't sent | [docs/cloud/PRIVACY.md](docs/cloud/PRIVACY.md) |

Try the whole loop locally, no AWS account needed:

```sh
pip install -r cloud/requirements-dev.txt
python3 cloud/local_server.py     # real Lambda handlers, in-memory DynamoDB/S3
# Settings > Community API URL: http://127.0.0.1:8787, tick both boxes
```

Status: the stack synthesizes and every path is tested locally; it has
not been deployed or used by real players yet.

## Repository layout

| Path | What it is |
|---|---|
| `gui/` | Electron app: main process, preload bridge, Library / Compatibility / Settings pages |
| `backend/tini/` | Python package: presets, prefixes, DXVK, launching, CLI |
| `backend/data/games.json` | Game library (105 presets, including 6 generic ones) |
| `backend/data/unsupported.json` | Titles that can't run under Wine (kernel anti-cheat) |
| `backend/tests/` | pytest suite, runs against a fake `wine` so it needs no Wine install |
| `native/tini_helper.c` | Host-side C helper: system info via sysctl, detached launching |
| `native/win/system_info.c` | Windows-side probe that runs inside a prefix and reports what a game sees |
| `dxvk/` | DXVK 2.6.2 DLLs (`x64/`, `x32/`) |
| `cloud/lambda/` | Compatibility service Lambda code (ingest, presets, classifier, scoring) |
| `cloud/infra/` | AWS CDK app (Python): API Gateway, Lambda, DynamoDB, S3, CloudWatch |
| `cloud/tests/` | moto handler tests, CDK assertion tests, end-to-end loop |
| `scripts/setup-macos.sh` | One-shot setup |
| `docs/` | Architecture, adding games, troubleshooting, anti-cheat policy |

## Requirements

* macOS 13+ (Apple Silicon needs Rosetta 2, see below), or Linux for development
* Wine 8+ (`scripts/install-wine.sh`; Homebrew's `wine-stable` cask is disabled)
* MoltenVK (`brew install molten-vk`) for DXVK
* Python 3.9+ (standard library only)
* Node 18+ for the GUI
* A C compiler (Xcode command line tools) for `native/`

## Apple Silicon and Rosetta 2

Windows games are x86 code, and the Wine build tini installs (Gcenx's
macOS build, the one Homebrew's cask used) is x86_64 too. On Apple Silicon
both run through Rosetta 2. Apple keeps Rosetta 2 general-purpose through
macOS 27; from macOS 28 it keeps only a subset aimed at older games, and
Apple hasn't said whether Wine is covered. That's why macOS 27 warns that
Wine "will not open in macOS 28". The warning doesn't block anything today.
The Compatibility page shows whether Rosetta is installed, which CPU
architecture your Wine build is, and what the warning means for your macOS
version. Native ARM64 Wine that can still run x86 games (with its own x86
emulator) exists only in CrossOver Preview so far; tini will switch when an
open-source build is ready.

## Tests

```sh
cd backend && python3 -m pytest -q     # launcher: 56 tests, no Wine needed
python3 -m pytest -q cloud/tests        # service: 55 tests (pip install -r cloud/requirements-dev.txt)
cd gui && npm run check                 # syntax-check the GUI scripts
```

CI (`.github/workflows/ci.yml`) runs all of these plus `cdk synth`.

## Docs

* [Architecture](docs/ARCHITECTURE.md)
* [Adding a game](docs/ADDING_GAMES.md)
* [Troubleshooting](docs/TROUBLESHOOTING.md)
* [Anti-cheat and unsupported games](docs/ANTI_CHEAT.md)
* [Community compatibility service](docs/cloud/ARCHITECTURE.md)
* [Changelog](CHANGELOG.md)

## Licenses

tini launcher's own code is MIT (see `LICENSE`). DXVK is distributed under
the zlib/libpng license; see `dxvk/LICENSE`.
