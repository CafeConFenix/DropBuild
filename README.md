<p align="center">
  <img src="assets/banner.png" alt="DropBuild - Build desktop apps from project folders or ZIP files" width="100%">
</p>

<p align="center">
  <a href="https://github.com/CafeConFenix/DropBuild/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/CafeConFenix/DropBuild/actions/workflows/ci.yml/badge.svg"></a>
  <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-blue.svg"></a>
  <img alt="Python 3.9+" src="https://img.shields.io/badge/python-3.9%2B-3776ab.svg">
  <img alt="Windows first" src="https://img.shields.io/badge/platform-Windows%20first-0078d4.svg">
  <a href="https://github.com/CafeConFenix/DropBuild/releases/latest"><img alt="Latest release" src="https://img.shields.io/github/v/release/CafeConFenix/DropBuild?label=latest%20release"></a>
  <img alt="Downloads" src="https://img.shields.io/github/downloads/CafeConFenix/DropBuild/total?label=downloads">
  <img alt="Stars" src="https://img.shields.io/github/stars/CafeConFenix/DropBuild?style=flat&label=stars">
</p>

# DropBuild

DropBuild is an experimental, Windows-first desktop build assistant. Drop a source folder or ZIP file into the app and it attempts to identify the project, prepare the required toolchain and build an executable or Android package.

It is **not a universal compiler** and it cannot guarantee that every project, framework, dependency or target combination will build. The result depends on the project's own configuration, the host operating system, available SDKs and upstream toolchains.

## Current status

- Early-stage project; expect rough edges and incomplete framework coverage.
- Windows is the primary platform. Automatic installation of many toolchains uses Windows Package Manager (winget).
- The automated test suite checks project detection and core build-engine behaviour. It does **not** prove that every supported toolchain or target can produce a working application. Version 2.0.1 also fixes the fresh Android SDK command-line tools ZIP extraction path; this is a code-level fix, not an end-to-end validation of every Android toolchain.
- The latest Windows release, [v2.0.1](https://github.com/CafeConFenix/DropBuild/releases/tag/v2.0.1), is available with a standalone `DropBuild.exe` and SHA-256 checksum.
- The interface and build log are currently in Spanish.

## Features

- Drag and drop project folders and ZIP archives; queue multiple projects.
- Detects a range of project manifests and selects a corresponding build routine.
- Can install selected toolchains on Windows when winget and the package are available.
- Reuses a per-project build workspace and cache.
- Optional folder watching, build history and one-click rebuilds.
- Optional Inno Setup installer generation on Windows.
- Optional APK alignment and signing for supported Android build outputs.

Some build routines attempt limited automatic recovery for known toolchain errors. These retries are best-effort and do not repair arbitrary source-code or dependency problems.

<p align="center"><img src="docs/screenshot.png" alt="DropBuild application screenshot" width="720"></p>

## Installation

### Download a release

Download the [latest `DropBuild.exe`](https://github.com/CafeConFenix/DropBuild/releases/latest/download/DropBuild.exe) from GitHub Releases and run it on Windows. The [latest release page](https://github.com/CafeConFenix/DropBuild/releases/latest) provides the matching SHA-256 checksum. This executable is not code-signed, so Windows SmartScreen or antivirus software may show a warning.

### Build from source (Windows)

1. Install Python 3.9 or newer.
2. Clone or download this repository.
3. Run `install.bat`.
4. The script installs the Python dependencies, builds the executable with PyInstaller and creates shortcuts.

The installer script may install Python through winget if it is missing. It requires an internet connection and a working Windows environment.

### Run from source

```powershell
python -m pip install -r requirements.txt
python main.py
```

The optional `tkinterdnd2` dependency enables drag and drop. Without it, use the file and folder selection controls.

## Usage

1. Start DropBuild.
2. Drop a project folder or `.zip` archive onto the window, or use the selection buttons.
3. Choose the target and build options. The automatic target is not guaranteed to be valid for every project type.
4. Review the build log if a toolchain needs installing or a build fails.
5. Find collected output under `Desktop\DropBuild Output\<project>` (or the user's home directory if no Desktop folder exists).

The first build may download large SDKs or compilers and can take considerable time. Review toolchain licences and download sources before accepting installations.

## Project types detected

Detection is based on project files, not a full compatibility analysis. The table describes the intended build path; it is not a guarantee that every project in that ecosystem is supported.

| Project | Detection | Intended output / build path |
|---|---|---|
| Python | Python source files | Windows executable via PyInstaller |
| Node.js | `package.json` | CLI executable when a suitable entry point is present; web projects may only produce their normal build output |
| Electron | Electron dependency in `package.json` | Host-platform package via electron-builder |
| React Native / Capacitor | `package.json` and Android Gradle project | APK build when the Android project is configured |
| Tauri | `src-tauri/Cargo.toml` | Host-platform Tauri bundle |
| C# / .NET | `.csproj` | Self-contained single-file publish for supported runtime identifiers |
| Rust | `Cargo.toml` | Native executable; cross-compilation depends on installed targets and linkers |
| Go | `go.mod` | Native executable; cross-compilation is subject to CGO and target constraints |
| C / C++ | `CMakeLists.txt` | Host-platform CMake build |
| Java | `pom.xml` | Maven package followed by jpackage app image |
| Zig | `build.zig` | Native executable for configured targets |
| Deno | `deno.json` / `deno.jsonc` | `deno compile` executable |
| Bun | `package.json` and Bun lockfile | `bun build --compile` executable |
| Android Gradle | Android Gradle build file | APK |
| Flutter | `pubspec.yaml` | Android APK or supported host desktop build |

### Platform limitations

- Windows is the best-supported host. Toolchain installation and some packaging routines are Windows-specific.
- macOS and Linux support varies by builder and by the tools already installed on the machine.
- Cross-compilation is toolchain-specific. A target shown in the UI does not mean every detected project can produce that target.
- Python, Electron, CMake, Java and Tauri builds generally require a compatible host environment.
- Android builds require a correctly configured Android Gradle, Flutter, React Native or Capacitor project and the corresponding Android SDK.

If a target is unsupported by a project's build routine, use the project's own build instructions instead.

## Options

| Option | Purpose |
|---|---|
| Target | Automatic, Windows, Android, Linux or macOS; availability depends on the project and host |
| Mode | Release or Debug |
| Architecture | 32-bit or 64-bit where the selected toolchain supports it |
| Console | Show or hide the console for supported Windows executables |
| Name / Icon | Optional output name and Windows icon |
| Create Setup.exe | Optional Inno Setup installer on Windows |
| Sign APK | Align and sign an APK with a local signing key |
| Use cache | Reuse the project's build workspace |
| Watch folder | Rebuild after detected source changes |

## APK signing and key backup

When APK signing is enabled, DropBuild creates a local keystore under:

```text
%LOCALAPPDATA%\DropBuild\apk-signing.jks
```

The signing password is currently stored in plaintext in the local DropBuild configuration. Treat both the keystore and configuration as secrets, keep a secure backup, and never commit or share them. Do not use a production signing key with this experimental feature. Losing the keystore means you may not be able to publish updates signed with the same key. Do not enable signing for projects or environments you do not trust.

## Data locations

| Path | Contents |
|---|---|
| `%LOCALAPPDATA%\DropBuild\tools` | Toolchains downloaded by DropBuild |
| `%LOCALAPPDATA%\DropBuild\work` | Per-project working directories and build cache |
| `%LOCALAPPDATA%\DropBuild\config.json` | Application settings and APK signing password |
| `%LOCALAPPDATA%\DropBuild\history.json` | Build history |
| `Desktop\DropBuild Output\` | Collected build outputs |

## Security

- **Only build projects you trust.** Build tools execute project-controlled scripts, such as npm lifecycle scripts, Gradle tasks, Cargo build scripts and CMake configuration.
- Toolchain installers download software from upstream vendors and package repositories over HTTPS. DropBuild does not independently verify a vendor checksum or signature for every downloaded archive; verify the source and review installer prompts before proceeding.
- ZIP files and projects can be large and may consume substantial disk space.
- The APK signing key and its password are sensitive local data. Back them up securely; do not upload them to issues or logs.
- PyInstaller executables can trigger antivirus false positives. Users should verify the source and release checksums before running downloads.

## Development

```powershell
git clone https://github.com/CafeConFenix/DropBuild.git
cd DropBuild
python -m pip install -r requirements.txt
python -m pip install pytest pyinstaller
python -m compileall -q main.py dropbuild
python -m pytest -q
python main.py
```

The automated tests do not require GUI interaction, compilers or network access. A successful test run is not equivalent to testing real builds for every language or target.

### Repository layout

```text
main.py                  Application entry point
dropbuild/gui.py         Tkinter interface, queue, history and watch mode
dropbuild/builders.py    Project detection and build routines
dropbuild/tools.py       Toolchain installation and APK signing helpers
dropbuild/common.py      Paths, configuration and process execution
tests/                   Automated engine tests
.github/workflows/        CI and Windows release workflows
```

### CI and releases

Every push to `main` and every pull request runs Python compilation checks and the automated test suite on Windows and Ubuntu, using Python 3.9 and 3.12.

To publish a release, push a version tag matching the version in `dropbuild/__init__.py` and `pyproject.toml`, or run the [Release workflow](https://github.com/CafeConFenix/DropBuild/actions/workflows/release.yml) manually with the matching tag. The workflow runs the tests, builds the Windows executable with PyInstaller, checks the output and attaches the executable and SHA-256 checksum to the GitHub Release. A release is available only after that workflow succeeds.

## Contributing

Issues and pull requests are welcome. Include the operating system, Python version, project type and relevant build log. Remove passwords, signing data, tokens and other secrets before sharing logs.

Please run `python -m compileall -q main.py dropbuild` and `python -m pytest -q` before submitting changes.

## License

[MIT](LICENSE). DropBuild is an independent project and is not affiliated with Microsoft, Google or the vendors of the tools it may download.
