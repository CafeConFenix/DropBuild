<p align="center">
  <img src="assets/banner.png" alt="DropBuild - Drop a project. Get an .exe or .apk." width="100%">
</p>

<p align="center">
  <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-blue.svg"></a>
  <img alt="Python 3.9+" src="https://img.shields.io/badge/python-3.9%2B-3776ab.svg">
  <img alt="Platform: Windows first" src="https://img.shields.io/badge/platform-Windows%20first-0078d4.svg">
  <img alt="Zero config" src="https://img.shields.io/badge/config-zero-7c5cff.svg">
</p>

**DropBuild** turns a source folder or `.zip` into a ready-to-run **`.exe`** or **`.apk`** - just drag, drop, done.
No pushing to GitHub to wait for CI, no hunting for the right compiler: if a toolchain is missing, DropBuild
downloads and installs it for you, then builds your project.

> It can even build itself: drop this repository onto DropBuild.

## Features

- **Drag & drop** one or many `.zip` files or folders - they are built in a queue.
- **Auto-detects** the project type and **auto-installs** whatever is missing (Python, Node.js, .NET SDK, Rust,
  Go, CMake, Visual Studio C++ Build Tools, JDK, Android SDK, Flutter, Maven, Zig, Deno, Bun, Inno Setup).
- **Android done right**: builds the APK, creates your personal signing key once, then aligns and signs it
  (`zipalign` + `apksigner`).
- **Setup.exe in one click** (Inno Setup) with desktop shortcut and uninstaller.
- **Build cache**: the second build of a project only copies what changed and reuses `target/`,
  `node_modules`, Gradle caches... so it is dramatically faster.
- **Self-healing builds**: recognises common failures (missing Android licenses, missing C++ tools, npm peer
  conflicts, missing Rust targets, wrong JDK/.NET version...), fixes them and retries automatically.
- **Options**: Windows / Android / Linux / macOS target, release or debug, 32 or 64 bit, show or hide the
  console window, custom output name and icon.
- **Watch mode**: rebuild automatically when you save a file in the project folder.
- **History**: browse previous builds, open the output folder, rebuild with one click.

<p align="center"><img src="docs/screenshot.png" alt="DropBuild screenshot" width="720"></p>

## Install

**Option A - download the executable** (once you have published a release): grab `DropBuild.exe` from
[Releases](../../releases) and run it. Nothing else to install.

**Option B - one-click installer from source (Windows)**: download or clone this repo and double-click
[`install.bat`](install.bat). It installs Python if needed, builds `DropBuild.exe`, and creates Desktop, Start
menu and *Send to* shortcuts. Remove it any time with `uninstall.bat`.

**Option C - run from source**
```bash
pip install -r requirements.txt
python main.py
```
(`tkinterdnd2` is optional: without it you lose drag & drop but the *Choose ZIP / folder* buttons still work.)

## Usage

1. Open DropBuild.
2. Drop a `.zip` or a project folder on the window (or right-click it in Explorer -> **Send to -> DropBuild**).
3. Pick options if you want (defaults are sensible).
4. Wait. The first build of a stack may download several GB of tooling; later builds are fast.
5. Your `.exe` / `.apk` appears in **`Desktop\DropBuild Output\<project>`** and the folder opens.

## Supported projects

| Project | Detected by | Output | Installed automatically |
|---|---|---|---|
| Python | `*.py` | `.exe` (PyInstaller, one venv per project) | Python 3.12 |
| Node.js CLI | `package.json` with `bin`/`main` | `.exe` via [`pkg`](https://github.com/yao-pkg/pkg) | Node.js LTS |
| Electron | `electron` in `package.json` | portable `.exe` (electron-builder) | Node.js LTS |
| React Native / Capacitor | `package.json` + `android/` | `.apk` | Node.js, JDK 17, Android SDK |
| Tauri | `src-tauri/` | `.exe` + NSIS installer | Node.js, Rust, VS C++ Build Tools |
| C# / .NET | `*.csproj` | single-file `.exe` | .NET SDK (matching your target framework) |
| Rust | `Cargo.toml` | `.exe` / native binary | Rust, VS C++ Build Tools (+ Zig for cross builds) |
| Go | `go.mod` | `.exe` / native binary | Go |
| C / C++ | `CMakeLists.txt` | `.exe` | CMake, VS C++ Build Tools |
| Java | `pom.xml` | app image with `.exe` (jpackage) | JDK, Maven |
| Zig | `build.zig` | `.exe` / native binary | Zig |
| Deno | `deno.json` | `.exe` (`deno compile`) | Deno |
| Bun | `package.json` + Bun lockfile | `.exe` (`bun build --compile`) | Bun |
| Android (Gradle) | `build.gradle` with `android {}` | `.apk` | JDK 17, Android SDK |
| Flutter | `pubspec.yaml` | `.apk` or desktop app | Git, Flutter, Android SDK |

### Cross-compilation

| Language | Windows | Linux | macOS | Android |
|---|:--:|:--:|:--:|:--:|
| Go, .NET, Deno, Bun, Zig | yes | yes | yes | - |
| Rust | yes | via Zig | via Zig | - |
| Python, Electron, CMake, Flutter desktop, Java | host OS only | host OS only | host OS only | - |
| Gradle / Flutter / React Native / Capacitor | - | - | - | yes |

DropBuild tells you when a combination is not possible instead of failing halfway.

## Options

| Option | What it does |
|---|---|
| Target | Auto, Windows, Android, Linux, macOS |
| Mode | Release or Debug |
| Architecture | 64-bit or 32-bit |
| Console | Show or hide the console window of the produced `.exe` |
| Name / Icon | Custom output file name and `.ico` |
| Create Setup.exe | Wrap the result in an Inno Setup installer |
| Sign APK | Align + sign with your personal key |
| Use cache | Reuse previous build artifacts (recommended) |
| Watch folder | Rebuild when files in the project folder change |

## APK signing

The first time you sign, DropBuild generates a key at `%LOCALAPPDATA%\DropBuild\apk-signing.jks`
(password stored in `config.json` next to it). **Back this file up** - Android requires the same key to update
an app you already published, and it cannot be recovered if lost. Never commit it (`*.jks` is git-ignored).

If a *Release* build fails in your Gradle project, try *Mode = Debug* with *Sign APK* off.

## Where things live

| Path | Contents |
|---|---|
| `Desktop\DropBuild Output\` | Your finished builds |
| `%LOCALAPPDATA%\DropBuild\tools` | Toolchains DropBuild downloaded itself (Android SDK, Flutter, Maven...) |
| `%LOCALAPPDATA%\DropBuild\work` | Per-project build cache (the *Clear cache* button wipes it) |
| `%LOCALAPPDATA%\DropBuild\history.json`, `config.json` | History and settings |

## Security notes

- DropBuild runs **your project's own build scripts** (`npm install`, `build.rs`, Gradle, ...). Only build code
  you trust.
- Tools come from their official sources: `winget`, `dl.google.com`, `archive.apache.org` and GitHub releases.
- Some antivirus products flag PyInstaller executables as false positives.

## Development

```bash
git clone https://github.com/<you>/DropBuild && cd DropBuild
pip install -r requirements.txt pytest
python main.py          # run the app
python -m pytest        # engine tests (no GUI, compilers or network needed)
```

```
main.py              entry point (also what PyInstaller freezes)
dropbuild/
  gui.py             tkinter UI: drop zone, queue, history, watch mode
  builders.py        project detection, per-language builders, auto-fix rules, signing, Setup.exe
  tools.py           toolchain installers (winget, Android SDK, Flutter, Maven, Inno Setup...)
  common.py          paths, command runner, config
assets/              logo (SVG/PNG/ICO) and banner
tests/               pytest suite
```

Adding a language is three small steps: a detection rule in `detect()`, a `b_<name>(ctx)` function in
`builders.py`, and an entry in `BUILDERS` / `KIND_NAMES` (the test suite checks they stay in sync).

**Publishing a release:** push a tag such as `v2.0.0`; the *Release* workflow builds `DropBuild.exe` on
GitHub Actions and attaches it to the release.

## Status and limitations

- Windows is the primary platform: automatic toolchain installation relies on `winget`. Most of the engine
  also runs on Linux/macOS, but toolchains must be installed by you there.
- The engine logic is covered by automated tests. The automatic installers (Android SDK, Flutter, Tauri,
  Inno Setup, Visual Studio Build Tools...) depend on external downloads and are best-effort - if one breaks on
  your machine, please open an issue and paste the log (**Copy log** button).
- The interface and log messages are currently in Spanish. An English UI is on the roadmap.

## Roadmap

- [ ] English / Spanish interface switch
- [ ] Gradle (non-Android) and Kotlin/JVM projects
- [ ] `.aab` bundles for Google Play
- [ ] Optional Windows code signing for `.exe`
- [ ] Per-project saved settings (`dropbuild.json`)

## Contributing

Issues and pull requests are welcome. Please run `python -m pytest` before submitting.

## License

[MIT](LICENSE). DropBuild is not affiliated with Microsoft, Google, or any of the tool vendors it downloads
from.
