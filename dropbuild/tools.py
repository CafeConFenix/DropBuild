"""Download and install missing compilers/toolchains automatically."""
import os, sys, re, glob, shutil, zipfile, secrets, urllib.request, urllib.parse, tempfile
from pathlib import Path
from .common import *


# ---------------------------------------------------------------- PATH / winget
def refresh_path():
    """Re-read the Windows PATH so freshly installed programs are visible."""
    if not IS_WIN:
        return
    import winreg
    parts = []
    for hive, sub in ((winreg.HKEY_LOCAL_MACHINE,
                       r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"),
                      (winreg.HKEY_CURRENT_USER, "Environment")):
        try:
            with winreg.OpenKey(hive, sub) as k:
                parts.append(os.path.expandvars(winreg.QueryValueEx(k, "Path")[0]))
        except OSError:
            pass
    os.environ["PATH"] = ";".join(parts + [os.environ.get("PATH", "")])


def add_path(p):
    p = str(p)
    cur = [x for x in os.environ.get("PATH", "").split(os.pathsep) if x and x != p]
    os.environ["PATH"] = os.pathsep.join([p] + cur)


def winget(pkg, log, override=None):
    if not IS_WIN:
        raise BuildError(f"Instala '{pkg}' manualmente (la autoinstalación solo funciona en Windows).")
    if not shutil.which("winget"):
        raise BuildError("Este Windows no tiene 'winget'. Instala 'App Installer' desde la "
                         "Microsoft Store y vuelve a intentarlo.")
    cmd = (f"winget install -e --id {pkg} --silent --disable-interactivity "
           f"--accept-package-agreements --accept-source-agreements")
    if override:
        cmd += f' --override "{override}"'
    run(cmd, None, log, check=False)       # winget da error si ya estaba instalado
    refresh_path()


def ensure_cmd(cmd, pkg, nice, log, status, override=None):
    if shutil.which(cmd):
        return
    status(f"Instalando {nice}...")
    log(f"\n⚙ Falta {nice}. Descargando e instalando automáticamente (puede tardar)...")
    winget(pkg, log, override)
    if not shutil.which(cmd):
        raise BuildError(f"No pude instalar {nice}. Instálalo a mano y reintenta.")
    log(f"✔ {nice} instalado")


def download(url, dest, log, max_bytes=2 * 1024**3, timeout=30):
    """Download an HTTPS asset with a timeout, size cap and atomic destination update."""
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme != "https" or not parsed.hostname:
        raise BuildError("Solo se permiten descargas HTTPS desde una URL válida.")
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    log(f"⬇ Descargando {url}")
    req = urllib.request.Request(url, headers={"User-Agent": "DropBuild/2"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            final = urllib.parse.urlsplit(response.geturl())
            if final.scheme != "https":
                raise BuildError("La descarga redirigió a una URL que no usa HTTPS.")
            total = int(response.headers.get("Content-Length", 0))
            if total > max_bytes:
                raise BuildError(f"La descarga supera el límite permitido ({max_bytes} bytes).")
            done = last = 0
            with open(part, "wb") as f:
                while True:
                    if STATE["cancel"]:
                        raise BuildError("Cancelado por el usuario")
                    block = response.read(1 << 20)
                    if not block:
                        break
                    done += len(block)
                    if done > max_bytes:
                        raise BuildError(f"La descarga supera el límite permitido ({max_bytes} bytes).")
                    f.write(block)
                    if total and done * 100 // total >= last + 10:
                        last = done * 100 // total
                        log(f"   {last}%")
        os.replace(part, dest)
    except Exception:
        part.unlink(missing_ok=True)
        raise


# ---------------------------------------------------------------- Python
def real_python(log, status, arch="x64"):
    """Find a real Python interpreter (sys.executable is useless inside a frozen .exe)."""
    if not FROZEN and arch == "x64":
        return f'"{sys.executable}"'
    cands = ("py -3-32",) if arch == "x86" else ("py -3", "python", "python3")

    def probe():
        for c in cands:
            rc, out = quiet(f'{c} -c "import sys;print(sys.executable)"')
            path = out.strip().splitlines()[-1] if out.strip() else ""
            if rc == 0 and path.lower().endswith(("python.exe", "python", "python3")) \
                    and "WindowsApps" not in path:
                return f'"{path}"'
        return None

    py = probe()
    if py:
        return py
    if arch == "x86":
        raise BuildError("Para compilar en 32 bits necesitas Python de 32 bits instalado (py -3-32).")
    status("Instalando Python...")
    log("\n⚙ Falta Python. Instalándolo automáticamente...")
    winget("Python.Python.3.12", log)
    py = probe()
    if not py:
        raise BuildError("No pude instalar Python automáticamente.")
    return py


# ---------------------------------------------------------------- C++ / Rust / others
def has_msvc():
    if not IS_WIN:
        return True
    vw = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / \
        "Microsoft Visual Studio/Installer/vswhere.exe"
    if not vw.exists():
        return False
    _, out = quiet(f'"{vw}" -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 '
                   f'-property installationPath')
    return bool(out.strip())


def ensure_msvc(log, status):
    if has_msvc():
        return
    status("Instalando herramientas de C++ (tarda bastante)...")
    log("\n⚙ Instalando Visual Studio Build Tools (C++). Son varios GB, ten paciencia...")
    winget("Microsoft.VisualStudio.2022.BuildTools", log,
           "--quiet --wait --norestart --add Microsoft.VisualStudio.Workload.VCTools --includeRecommended")
    if not has_msvc():
        raise BuildError("No se pudieron instalar las herramientas de C++.")


def ensure_rust(log, status):
    if not shutil.which("cargo"):
        status("Instalando Rust...")
        log("\n⚙ Falta Rust. Instalándolo...")
        winget("Rustlang.Rustup", log)
        add_path(Path.home() / ".cargo/bin")
        run("rustup default stable", None, log, check=False)
    if not shutil.which("cargo"):
        raise BuildError("No pude instalar Rust.")
    if IS_WIN:
        ensure_msvc(log, status)


def rustup_target(t, log):
    run(f"rustup target add {t}", None, log, check=False)


def ensure_zig(log, status):
    ensure_cmd("zig", "zig.zig", "Zig", log, status)


def ensure_dotnet(major, log, status):
    ensure_cmd("dotnet", f"Microsoft.DotNet.SDK.{major or 8}", ".NET SDK", log, status)
    if major:
        _, out = quiet("dotnet --list-sdks")
        if not re.search(rf"^{major}\.", out, re.M):
            status(f"Instalando .NET SDK {major}...")
            winget(f"Microsoft.DotNet.SDK.{major}", log)


def ensure_maven(log, status):
    if shutil.which("mvn"):
        return
    home = TOOLS / "maven"
    mvn = home / "bin" / ("mvn.cmd" if IS_WIN else "mvn")
    if not mvn.exists():
        status("Descargando Maven...")
        z = TOOLS / "maven.zip"
        download("https://archive.apache.org/dist/maven/maven-3/3.9.9/binaries/apache-maven-3.9.9-bin.zip", z, log)
        tmp = TOOLS / "_mvn"
        shutil.rmtree(tmp, ignore_errors=True)
        with zipfile.ZipFile(z) as zf:
            safe_extract_zip(z, tmp, max_uncompressed=4 * 1024**3)
        shutil.rmtree(home, ignore_errors=True)
        shutil.move(str(next(tmp.iterdir())), str(home))
        shutil.rmtree(tmp, ignore_errors=True)
        z.unlink(missing_ok=True)
        if not IS_WIN:
            os.chmod(mvn, 0o755)
    add_path(home / "bin")


# ---------------------------------------------------------------- Java / Android
def _java_major(java):
    rc, out = quiet(f'"{java}" -version')
    m = re.search(r'version "(\d+)(?:\.(\d+))?', out)
    if rc != 0 or not m:
        return 0
    return int(m.group(2)) if m.group(1) == "1" else int(m.group(1))


def find_jdk(version):
    cands = []
    if os.environ.get("JAVA_HOME"):
        cands.append(Path(os.environ["JAVA_HOME"]))
    if IS_WIN:
        for pf in {os.environ.get("ProgramFiles", r"C:\Program Files"),
                   os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")}:
            for vendor in ("Eclipse Adoptium", "Java", "Microsoft", "Zulu", "Amazon Corretto", "BellSoft"):
                cands += [Path(p) for p in sorted(glob.glob(str(Path(pf) / vendor / f"*{version}*")))]
    else:
        for pat in (f"/usr/lib/jvm/*{version}*", f"/Library/Java/JavaVirtualMachines/*{version}*/Contents/Home"):
            cands += [Path(p) for p in sorted(glob.glob(pat))]
    j = shutil.which("java")
    if j:
        cands.append(Path(j).resolve().parent.parent)
    for c in cands:
        exe = c / "bin" / ("java.exe" if IS_WIN else "java")
        if exe.exists() and _java_major(exe) == version:
            return c
    return None


def ensure_jdk(log, status, version=17):
    home = find_jdk(version)
    if not home:
        status(f"Instalando JDK {version}...")
        log(f"\n⚙ Falta Java (JDK {version}). Instalándolo...")
        winget(f"EclipseAdoptium.Temurin.{version}.JDK", log)
        home = find_jdk(version)
        if not home:
            raise BuildError(f"No pude instalar el JDK {version}.")
    os.environ["JAVA_HOME"] = str(home)
    add_path(home / "bin")
    return home


def _sdkmanager(sdk):
    sm = Path(sdk) / "cmdline-tools" / "latest" / "bin" / ("sdkmanager.bat" if IS_WIN else "sdkmanager")
    if sm.exists() and not IS_WIN:
        os.chmod(sm, 0o755)
    return sm


def sdk_licenses(sdk, log):
    run(f'"{_sdkmanager(sdk)}" --sdk_root="{sdk}" --licenses', None, log, check=False, input_text="y\n" * 100)


def sdk_install(sdk, pkgs, log):
    run(f'"{_sdkmanager(sdk)}" --sdk_root="{sdk}" ' + " ".join(f'"{p}"' for p in pkgs), None, log)


def android_sdk():
    p = os.environ.get("ANDROID_HOME") or os.environ.get("ANDROID_SDK_ROOT")
    return Path(p) if p else None


def ensure_android_sdk(log, status):
    ensure_jdk(log, status, 17)
    env_sdk = android_sdk()
    if env_sdk and (env_sdk / "licenses").exists() and (env_sdk / "platform-tools").exists():
        sdk = env_sdk
    else:
        sdk = TOOLS / "android-sdk"
        plat = "win" if IS_WIN else ("mac" if IS_MAC else "linux")
        latest = sdk / "cmdline-tools" / "latest"
        if not (latest / "bin").exists():
            status("Descargando Android SDK...")
            z = TOOLS / "cmdline-tools.zip"
            download(f"https://dl.google.com/android/repository/commandlinetools-{plat}-11076708_latest.zip", z, log)
            tmp = TOOLS / "_cmd"
            shutil.rmtree(tmp, ignore_errors=True)
            with zipfile.ZipFile(z) as zf:
                safe_extract_zip(zf, tmp, max_uncompressed=4 * 1024**3)
            latest.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(tmp / "cmdline-tools"), str(latest))
            shutil.rmtree(tmp, ignore_errors=True)
            z.unlink(missing_ok=True)
        if not (sdk / "licenses").exists():
            status("Aceptando licencias de Android...")
            sdk_licenses(sdk, log)
        if not (sdk / "platform-tools").exists():
            status("Instalando componentes de Android SDK...")
            sdk_install(sdk, ["platform-tools", "platforms;android-34", "build-tools;34.0.0"], log)
    os.environ["ANDROID_HOME"] = os.environ["ANDROID_SDK_ROOT"] = str(sdk)
    return sdk


def write_local_properties(project_dir, sdk):
    try:
        (Path(project_dir) / "local.properties").write_text(f"sdk.dir={Path(sdk).as_posix()}\n")
    except OSError:
        pass


def ensure_flutter(log, status):
    if shutil.which("flutter"):
        return
    fl = TOOLS / "flutter"
    if not (fl / "bin").exists():
        ensure_cmd("git", "Git.Git", "Git", log, status)
        status("Descargando Flutter (grande)...")
        run(f'git clone https://github.com/flutter/flutter.git -b stable --depth 1 "{fl}"', None, log)
    add_path(fl / "bin")


# ---------------------------------------------------------------- APK signing
def ensure_keystore(log):
    """Create (once) your personal APK signing key. Back it up!"""
    cfg = load_json(CFG, {})
    if KEYSTORE.exists() and cfg.get("ks_pass"):
        return KEYSTORE, cfg["ks_pass"]
    pw = secrets.token_urlsafe(12).replace("-", "x").replace("_", "y")
    keytool = Path(os.environ["JAVA_HOME"]) / "bin" / "keytool"
    log("🔑 Creando tu clave de firma de APK (solo la primera vez)...")
    run(f'"{keytool}" -genkeypair -keystore "{KEYSTORE}" -alias dropbuild -keyalg RSA '
        f'-keysize 2048 -validity 10000 -storepass:env DROPBUILD_KEYSTORE_PASS '
        f'-keypass:env DROPBUILD_KEYSTORE_PASS -dname "CN=DropBuild, O=Local, C=US"',
        None, log, env={"DROPBUILD_KEYSTORE_PASS": pw})
    cfg["ks_pass"] = pw
    save_json(CFG, cfg)
    log(f"   Clave guardada en {KEYSTORE}  (guarda una copia: sin ella no podrás actualizar tus apps)")
    return KEYSTORE, pw


def sign_apk(apk, log, status):
    sdk = ensure_android_sdk(log, status)
    bts = sorted((sdk / "build-tools").glob("*"),
                 key=lambda p: [int(x) if x.isdigit() else 0 for x in re.split(r"[.\-]", p.name)])
    if not bts:
        sdk_install(sdk, ["build-tools;34.0.0"], log)
        bts = [sdk / "build-tools" / "34.0.0"]
    bt = bts[-1]
    ks, pw = ensure_keystore(log)
    apk = Path(apk)
    aligned = apk.with_name(apk.stem + "-aligned.apk")
    final = apk.with_name(apk.name.replace("-unsigned", "").replace(".apk", "") + "-firmado.apk")
    zipalign = bt / ("zipalign.exe" if IS_WIN else "zipalign")
    apksigner = bt / ("apksigner.bat" if IS_WIN else "apksigner")
    run(f'"{zipalign}" -f -p 4 "{apk}" "{aligned}"', None, log)
    password_file = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", prefix="dropbuild-",
                                         suffix=".pass", dir=BASE, delete=False) as secret:
            secret.write(pw)
            password_file = Path(secret.name)
        try:
            os.chmod(password_file, 0o600)
        except OSError:
            pass
        run(f'"{apksigner}" sign --ks "{ks}" --ks-pass "file:{password_file}" '
            f'--key-pass "file:{password_file}" --out "{final}" "{aligned}"', None, log)
    finally:
        if password_file:
            password_file.unlink(missing_ok=True)
        aligned.unlink(missing_ok=True)

    return final


# ---------------------------------------------------------------- Setup.exe (Inno Setup) and icons
def find_iscc():
    for c in (shutil.which("ISCC"),
              Path(os.environ.get("LOCALAPPDATA", "")) / "Programs/Inno Setup 6/ISCC.exe",
              Path(os.environ.get("ProgramFiles(x86)", "")) / "Inno Setup 6/ISCC.exe",
              Path(os.environ.get("ProgramFiles", "")) / "Inno Setup 6/ISCC.exe"):
        if c and Path(c).exists():
            return str(c)
    return None


def ensure_inno(log, status):
    iscc = find_iscc()
    if iscc:
        return iscc
    status("Instalando Inno Setup...")
    log("\n⚙ Instalando Inno Setup (para crear el Setup.exe)...")
    winget("JRSoftware.InnoSetup", log)
    iscc = find_iscc()
    if not iscc:
        raise BuildError("No pude instalar Inno Setup.")
    return iscc


def ensure_rcedit(log):
    p = TOOLS / "rcedit-x64.exe"
    if not p.exists():
        download("https://github.com/electron/rcedit/releases/download/v2.0.0/rcedit-x64.exe", p, log)
    return p
