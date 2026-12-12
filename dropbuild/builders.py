"""Engine: detect the project, build it, sign APKs, create Setup.exe and auto-fix common errors."""
import os, sys, re, json, shutil, zipfile, tempfile, time, hashlib, struct
from pathlib import Path
from .common import *
from .tools import *

DEFAULT_OPTS = {"target": "auto", "mode": "release", "arch": "x64", "console": "auto",
                "name": "", "icon": "", "installer": False, "sign": True, "cache": True}

# Folders never copied from your project / build-cache folders preserved between builds
SYNC_IGNORE = {".git", "node_modules", "__pycache__", "venv", ".venv", "target", "build", "dist",
               ".gradle", ".idea", ".dart_tool", "obj", "zig-out", ".zig-cache", "publish_out"}
CACHE_DIRS = SYNC_IGNORE | {"jp_input", "jp_out"}
FIND_SKIP = {"node_modules", ".git", "venv", ".venv", "__pycache__", "CMakeFiles", "_deps",
             "intermediates", "deps", "examples", "incremental", ".fingerprint", "obj", "tmp"}


# ======================================================================= context
class Ctx:
    def __init__(self, src, opts, log, status):
        self.src = Path(src)
        self.opts = {**DEFAULT_OPTS, **(opts or {})}
        self.userlog, self.status = log, status
        self.buf, self.env, self.flags, self.applied = [], {}, {}, set()
        self.root = None
        self.kind = None
        self.name = self.opts["name"].strip() or (self.src.stem if self.src.is_file() else self.src.name)

    def log(self, m):
        self.buf.append(str(m))
        del self.buf[:-800]
        self.userlog(m)

    def text(self):
        return "\n".join(self.buf)

    def run(self, cmd, cwd=None, **kw):
        return run(cmd, cwd or self.root, self.log, env=self.env, **kw)

    def target(self):
        t = self.opts["target"]
        if t != "auto":
            return t
        return "apk" if self.kind in ("android",) else ("apk" if self.kind == "flutter" else HOST)

    def wants_apk(self):
        return self.opts["target"] in ("auto", "apk")

    def release(self):
        return self.opts["mode"] == "release"


# ======================================================================= project helpers
def find_files(root, pattern, maxdepth=None):
    out = []
    root = Path(root)
    for dp, dn, fn in os.walk(root):
        dn[:] = [d for d in dn if d not in FIND_SKIP]
        if maxdepth is not None and len(Path(dp).relative_to(root).parts) >= maxdepth:
            dn[:] = []
        for f in fn:
            if re.fullmatch(pattern, f, re.I):
                out.append(Path(dp) / f)
    return out


def read(p):
    try:
        return Path(p).read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return ""


def flatten(root):
    while True:
        items = [i for i in root.iterdir() if not i.name.startswith(".") and i.name != "__MACOSX"]
        if len(items) == 1 and items[0].is_dir():
            root = items[0]
        else:
            return root


def sync(src, dst):
    """Copy only what changed (so the build cache is reused)."""
    dst.mkdir(parents=True, exist_ok=True)
    keep = set()
    for dp, dn, fn in os.walk(src):
        dn[:] = [d for d in dn if d not in SYNC_IGNORE]
        rel = Path(dp).relative_to(src)
        (dst / rel).mkdir(parents=True, exist_ok=True)
        for f in fn:
            s, d = Path(dp) / f, dst / rel / f
            keep.add(d)
            try:
                st = s.stat()
                if not d.exists() or d.stat().st_size != st.st_size or int(d.stat().st_mtime) != int(st.st_mtime):
                    shutil.copy2(s, d)
            except OSError:
                pass
    for dp, dn, fn in os.walk(dst):
        dn[:] = [d for d in dn if d not in CACHE_DIRS]
        for f in fn:
            if Path(dp, f) not in keep:
                try:
                    Path(dp, f).unlink()
                except OSError:
                    pass


def prepare(ctx):
    src = ctx.src
    tmp = None
    if src.is_file() and src.suffix.lower() == ".zip":
        ctx.log(f"Descomprimiendo {src.name}...")
        tmp = Path(tempfile.mkdtemp(prefix="cu_"))
        with zipfile.ZipFile(src) as z:
            z.extractall(tmp)
        srcroot = tmp
    elif src.is_dir():
        srcroot = src
    else:
        raise BuildError("Arrastra un .zip o una carpeta.")
    srcroot = flatten(srcroot)
    key = hashlib.sha1(str(src.resolve()).encode()).hexdigest()[:10]
    work = WORK / f"{safe_name(src.stem if src.is_file() else src.name)}-{key}"
    if not ctx.opts["cache"]:
        shutil.rmtree(work, ignore_errors=True)
    elif work.exists():
        ctx.log("♻ Reutilizando caché de compilación anterior")
    sync(srcroot, work)
    if tmp:
        shutil.rmtree(tmp, ignore_errors=True)
    ctx.root = work


def detect(root):
    root = Path(root)
    if (root / "src-tauri").is_dir() and (root / "src-tauri" / "Cargo.toml").exists():
        return "tauri"
    if (root / "pubspec.yaml").exists():
        return "flutter"
    if (root / "deno.json").exists() or (root / "deno.jsonc").exists():
        return "deno"
    if (root / "package.json").exists():
        if (root / "bunfig.toml").exists() or (root / "bun.lockb").exists() or (root / "bun.lock").exists():
            return "bun"
        return "node"
    if (root / "build.zig").exists():
        return "zig"
    gradle = "".join(read(p) for p in find_files(root, r"build\.gradle(\.kts)?"))
    if gradle and re.search(r"com\.android|android\s*\{", gradle):
        return "android"
    if (root / "pom.xml").exists():
        return "java"
    if find_files(root, r".*\.(csproj|sln)"):
        return "dotnet"
    if (root / "Cargo.toml").exists():
        return "rust"
    if (root / "go.mod").exists():
        return "go"
    if (root / "CMakeLists.txt").exists():
        return "cmake"
    if find_files(root, r".*\.py"):
        return "python"
    return None


KIND_NAMES = {"python": "Python", "node": "Node.js / Electron", "dotnet": "C# / .NET", "rust": "Rust",
              "go": "Go", "cmake": "C / C++ (CMake)", "android": "Android (Gradle)", "flutter": "Flutter",
              "tauri": "Tauri", "deno": "Deno", "bun": "Bun", "zig": "Zig", "java": "Java (Maven)"}


def need_host(ctx, what):
    t = ctx.target()
    if t in ("win", "linux", "mac") and t != HOST:
        raise BuildError(f"{what} solo puede generar programas para el sistema donde se ejecuta "
                         f"({HOST}). Para {t} necesitas compilar en ese sistema.")


# ======================================================================= builders
def b_python(ctx):
    root, o = ctx.root, ctx.opts
    need_host(ctx, "PyInstaller")
    if ctx.target() == "apk":
        raise BuildError("Un proyecto Python no se convierte en APK con este programa "
                         "(haría falta Buildozer/Kivy sobre Linux).")
    py = real_python(ctx.log, ctx.status, o["arch"])
    venv = root / ".venv"
    vpy = venv / ("Scripts/python.exe" if IS_WIN else "bin/python")
    if not vpy.exists():
        ctx.status("Creando entorno Python...")
        ctx.run(f'{py} -m venv "{venv}"', check=False)
    if vpy.exists():
        py = f'"{vpy}"'
    ctx.flags["pybin"] = py
    pys = [p for p in find_files(root, r".*\.py")
           if not p.name.lower().startswith(("test", "setup")) and "tests" not in p.parts]
    entry = next((p for n in ("main.py", "app.py", "__main__.py", "run.py", "gui.py")
                  for p in pys if p.name == n), None)
    entry = entry or next((p for p in pys if "__main__" in read(p)), pys[0] if pys else None)
    if not entry:
        raise BuildError("No encuentro el .py principal.")
    ctx.log(f"Archivo principal: {entry.name}")
    ctx.status("Instalando dependencias de Python...")
    if (root / "requirements.txt").exists():
        ctx.run(f"{py} -m pip install -r requirements.txt", check=False)
    elif (root / "pyproject.toml").exists() or (root / "setup.py").exists():
        ctx.run(f"{py} -m pip install .", check=False)
    ctx.run(f"{py} -m pip install --upgrade pyinstaller")
    code = read(entry).lower()
    gui = any(k in code for k in ("tkinter", "pyqt", "pyside", "kivy", "pygame", "customtkinter", "wx", "flet"))
    flags = "--onefile --noconfirm --clean"
    flags += {"show": " --console", "hide": " --noconsole"}.get(o["console"], " --noconsole" if gui else "")
    ico = o["icon"] or next((str(p) for p in find_files(root, r".*\.ico")), "")
    if ico:
        flags += f' --icon "{ico}"'
    alltxt = code + read(root / "requirements.txt").lower()
    for pkg in ("customtkinter", "tkinterdnd2"):
        if pkg in alltxt:
            flags += f" --collect-all {pkg}"
    ctx.status("Compilando a .exe...")
    ctx.run(f'{py} -m PyInstaller {flags} "{entry}"')
    return {"search": [root / "dist"], "maxdepth": 1}


def gradle_build(ctx, adir, task):
    sdk = ensure_android_sdk(ctx.log, ctx.status)
    write_local_properties(adir, sdk)
    if IS_WIN and (adir / "gradlew.bat").exists():
        gw = "gradlew.bat"
    elif (adir / "gradlew").exists():
        gw = "./gradlew"
        os.chmod(adir / "gradlew", 0o755)
    else:
        ensure_cmd("gradle", "Gradle.Gradle", "Gradle", ctx.log, ctx.status)
        gw = "gradle"
    ctx.status("Compilando APK (la primera vez descarga mucho)...")
    ctx.run(f"{gw} {task} --console=plain", adir)


def android_task(ctx):
    rel = (ctx.release() or ctx.opts["sign"]) and not ctx.flags.get("force_debug")
    return "assembleRelease" if rel else "assembleDebug"


def b_android(ctx):
    need_apk(ctx)
    gradle_build(ctx, ctx.root, android_task(ctx))
    return {"search": [ctx.root]}


def need_apk(ctx):
    if ctx.target() != "apk":
        raise BuildError("Este proyecto es de Android: elige destino 'Android (.apk)' o 'Automático'.")


def b_flutter(ctx):
    root = ctx.root
    ensure_flutter(ctx.log, ctx.status)
    mode = "release" if ctx.release() and not ctx.flags.get("force_debug") else "debug"
    if ctx.wants_apk():
        sdk = ensure_android_sdk(ctx.log, ctx.status)
        ctx.run(f'flutter config --android-sdk "{sdk}"', check=False)
        ctx.run("flutter pub get")
        ctx.status("Compilando APK con Flutter...")
        ctx.run(f"flutter build apk --{mode}")
        return {"search": [root / "build/app/outputs/flutter-apk"], "maxdepth": 1}
    need_host(ctx, "Flutter")
    t = ctx.target()
    if t == "win":
        ensure_msvc(ctx.log, ctx.status)
    ctx.run("flutter pub get")
    sub = {"win": "windows", "linux": "linux", "mac": "macos"}[t]
    ctx.status(f"Compilando Flutter para {sub}...")
    ctx.run(f"flutter build {sub} --{mode}")
    bundle = {"win": root / "build/windows/x64/runner" / mode.capitalize(),
              "linux": root / f"build/linux/x64/{mode}/bundle",
              "mac": root / f"build/macos/Build/Products/{mode.capitalize()}"}[t]
    return {"bundle": bundle}


def b_node(ctx):
    root, o = ctx.root, ctx.opts
    ensure_cmd("npm", "OpenJS.NodeJS.LTS", "Node.js", ctx.log, ctx.status)
    pkg = read(root / "package.json")
    ctx.status("Instalando dependencias (npm)...")
    ctx.run("npm install" + (" --legacy-peer-deps" if ctx.flags.get("npm_legacy") else ""))
    adir = root / "android"
    has_gw = (adir / "gradlew").exists() or (adir / "gradlew.bat").exists()
    if ("react-native" in pkg or "capacitor" in pkg) and has_gw and ctx.wants_apk():
        if "capacitor" in pkg:
            ctx.run("npm run build", check=False)
            ctx.run("npx cap sync android", check=False)
        gradle_build(ctx, adir, android_task(ctx))
        return {"search": [adir / "app/build/outputs"]}
    if "electron" in pkg:
        need_host(ctx, "Electron")
        if "electron-builder" not in pkg:
            ctx.run("npm install --save-dev electron-builder")
        flag = "--ia32" if o["arch"] == "x86" else "--x64"
        os_flag = {"win": "--win portable", "linux": "--linux AppImage", "mac": "--mac dmg"}[ctx.target()]
        ctx.status("Empaquetando Electron...")
        ctx.run(f"npx electron-builder {os_flag} {flag}")
        return {"search": [root / "dist"], "maxdepth": 1}
    web = re.search(r'"(react|vue|vite|next|nuxt|@angular/core|svelte|webpack|parcel)"', pkg)
    if re.search(r'"build"\s*:', pkg):
        ctx.status("Ejecutando build...")
        ctx.run("npm run build")
    if web or not re.search(r'"(bin|main)"\s*:', pkg):
        ctx.log("\nℹ Este proyecto Node es una web o librería: no genera .exe/.apk por sí mismo.")
        return {"search": [root / "dist"], "maxdepth": 1}
    tgt = {"win": "win", "linux": "linux", "mac": "macos"}.get(ctx.target(), "win")
    ctx.status("Empaquetando a ejecutable (pkg)...")
    ctx.run(f'npx --yes @yao-pkg/pkg . --targets node20-{tgt}-x64 --output "dist/{safe_name(ctx.name)}"')
    return {"search": [root / "dist"], "maxdepth": 1}


def csproj_choice(root):
    cands = find_files(root, r".*\.csproj")
    exe = [p for p in cands if re.search(r"<OutputType>\s*(Win)?Exe", read(p), re.I)
           and "test" not in p.name.lower()]
    return (exe or [p for p in cands if "test" not in p.name.lower()] or cands or [None])[0]


def b_dotnet(ctx):
    root, o = ctx.root, ctx.opts
    proj = csproj_choice(root)
    if not proj:
        raise BuildError("No encuentro ningún .csproj (solo hay .sln sin proyectos).")
    m = re.search(r"<TargetFramework[s]?>[^<]*?net(\d+)\.\d", read(proj))
    ensure_dotnet(int(m.group(1)) if m and int(m.group(1)) >= 5 else None, ctx.log, ctx.status)
    t = ctx.target()
    rid = {"win": "win-x86" if o["arch"] == "x86" else "win-x64", "linux": "linux-x64", "mac": "osx-x64"}[t]
    cfg = "Release" if ctx.release() else "Debug"
    ctx.status("Compilando .NET...")
    ctx.run(f'dotnet publish "{proj}" -c {cfg} -r {rid} --self-contained true '
            f'-p:PublishSingleFile=true -o publish_out')
    return {"search": [root / "publish_out"], "maxdepth": 1}


def b_rust(ctx):
    root, o = ctx.root, ctx.opts
    ensure_rust(ctx.log, ctx.status)
    t = ctx.target()
    cfg = "--release" if ctx.release() else ""
    sub = "release" if ctx.release() else "debug"
    if t == "win" and IS_WIN:
        if o["arch"] == "x86":
            rustup_target("i686-pc-windows-msvc", ctx.log)
            ctx.status("Compilando Rust (32 bits)...")
            ctx.run(f"cargo build {cfg} --target i686-pc-windows-msvc")
            return {"search": [root / "target/i686-pc-windows-msvc" / sub], "maxdepth": 1}
        ctx.status("Compilando Rust...")
        ctx.run(f"cargo build {cfg}")
        return {"search": [root / "target" / sub], "maxdepth": 1}
    if t == HOST:
        ctx.status("Compilando Rust...")
        ctx.run(f"cargo build {cfg}")
        return {"search": [root / "target" / sub], "maxdepth": 1}
    triple = {"linux": "x86_64-unknown-linux-gnu", "mac": "x86_64-apple-darwin", "win": "x86_64-pc-windows-gnu"}[t]
    ensure_zig(ctx.log, ctx.status)
    if not shutil.which("cargo-zigbuild"):
        ctx.status("Instalando cargo-zigbuild (tarda unos minutos)...")
        ctx.run("cargo install cargo-zigbuild")
    rustup_target(triple, ctx.log)
    ctx.status(f"Compilando Rust para {t} con Zig...")
    ctx.run(f"cargo zigbuild {cfg} --target {triple}")
    return {"search": [root / "target" / triple / sub], "maxdepth": 1}


def b_go(ctx):
    root, o = ctx.root, ctx.opts
    ensure_cmd("go", "GoLang.Go", "Go", ctx.log, ctx.status)
    t = ctx.target()
    goos = {"win": "windows", "linux": "linux", "mac": "darwin"}[t]
    ctx.env.update(GOOS=goos, GOARCH="386" if o["arch"] == "x86" and t != "mac" else "amd64",
                   CGO_ENABLED="0", GOTOOLCHAIN="auto")
    pkg = "."
    if not any("package main" in read(p) for p in find_files(root, r".*\.go", 1)):
        cmds = [p.parent for p in find_files(root / "cmd", r"main\.go")] if (root / "cmd").exists() else []
        if cmds:
            pkg = "./" + cmds[0].relative_to(root).as_posix()
    ld = ["-s", "-w"] if ctx.release() else []
    if goos == "windows" and o["console"] == "hide":
        ld.append("-H=windowsgui")
    out = "programa" + (".exe" if goos == "windows" else "")
    ctx.status("Compilando Go...")
    ctx.run(f'go build {"-ldflags " + chr(34) + " ".join(ld) + chr(34) if ld else ""} -o {out} {pkg}')
    return {"search": [root], "maxdepth": 1}


def b_cmake(ctx):
    root, o = ctx.root, ctx.opts
    need_host(ctx, "CMake")
    ensure_cmd("cmake", "Kitware.CMake", "CMake", ctx.log, ctx.status)
    ensure_msvc(ctx.log, ctx.status)
    cfg = "Release" if ctx.release() else "Debug"
    arch = " -A Win32" if (IS_WIN and o["arch"] == "x86") else ""
    ctx.status("Compilando C/C++...")
    ctx.run(f"cmake -B build -DCMAKE_BUILD_TYPE={cfg}{arch}")
    ctx.run(f"cmake --build build --config {cfg}")
    return {"search": [root / "build"], "maxdepth": 3}


def b_tauri(ctx):
    root = ctx.root
    need_host(ctx, "Tauri")
    ensure_cmd("npm", "OpenJS.NodeJS.LTS", "Node.js", ctx.log, ctx.status)
    ensure_rust(ctx.log, ctx.status)
    if (root / "package.json").exists():
        ctx.status("Instalando dependencias (npm)...")
        ctx.run("npm install" + (" --legacy-peer-deps" if ctx.flags.get("npm_legacy") else ""))
        if "@tauri-apps/cli" not in read(root / "package.json"):
            ctx.run("npm install --save-dev @tauri-apps/cli")
    ctx.status("Compilando Tauri (tarda)...")
    ctx.run("npx tauri build" + ("" if ctx.release() else " --debug"))
    sub = "release" if ctx.release() else "debug"
    return {"search": [root / "src-tauri/target" / sub, root / "src-tauri/target" / sub / "bundle/nsis",
                       root / "target" / sub], "maxdepth": 1}


def first_existing(root, names):
    for n in names:
        p = root / n
        if p.exists():
            return p
    return None


def b_deno(ctx):
    root = ctx.root
    ensure_cmd("deno", "DenoLand.Deno", "Deno", ctx.log, ctx.status)
    entry = first_existing(root, ["main.ts", "mod.ts", "main.js", "src/main.ts", "index.ts", "src/index.ts"])
    if not entry:
        raise BuildError("No encuentro el archivo principal de Deno (main.ts / mod.ts).")
    tgt = {"win": "x86_64-pc-windows-msvc", "linux": "x86_64-unknown-linux-gnu", "mac": "x86_64-apple-darwin"}[ctx.target()]
    out = safe_name(ctx.name) + (".exe" if ctx.target() == "win" else "")
    ctx.status("Compilando con Deno...")
    ctx.run(f'deno compile -A --target {tgt} --output "{out}" "{entry}"')
    return {"search": [root], "maxdepth": 1}


def b_bun(ctx):
    root = ctx.root
    ensure_cmd("bun", "Oven-sh.Bun", "Bun", ctx.log, ctx.status)
    ctx.run("bun install", check=False)
    entry = first_existing(root, ["src/index.ts", "index.ts", "src/index.js", "index.js", "src/main.ts", "main.ts"])
    if not entry:
        raise BuildError("No encuentro el archivo principal de Bun (index.ts).")
    tgt = {"win": "bun-windows-x64", "linux": "bun-linux-x64", "mac": "bun-darwin-x64"}[ctx.target()]
    ctx.status("Compilando con Bun...")
    ctx.run(f'bun build --compile --target={tgt} --outfile "{safe_name(ctx.name)}" "{entry}"')
    return {"search": [root], "maxdepth": 1}


def b_zig(ctx):
    root = ctx.root
    ensure_zig(ctx.log, ctx.status)
    tgt = {"win": "x86-windows" if ctx.opts["arch"] == "x86" else "x86_64-windows",
           "linux": "x86_64-linux", "mac": "x86_64-macos"}[ctx.target()]
    opt = "ReleaseSafe" if ctx.release() else "Debug"
    ctx.status("Compilando Zig...")
    ctx.run(f"zig build -Doptimize={opt} -Dtarget={tgt}")
    return {"search": [root / "zig-out/bin"], "maxdepth": 1}


def b_java(ctx):
    root = ctx.root
    need_host(ctx, "jpackage")
    pom = read(root / "pom.xml")
    m = re.search(r"<(?:maven\.compiler\.(?:release|source|target)|java\.version)>\s*(?:1\.)?(\d+)", pom)
    ver = 21 if m and int(m.group(1)) > 17 else 17
    ensure_jdk(ctx.log, ctx.status, ver)
    ensure_maven(ctx.log, ctx.status)
    ctx.status("Compilando con Maven...")
    ctx.run("mvn -B -DskipTests package dependency:copy-dependencies -DoutputDirectory=target/lib")
    jars = [p for p in (root / "target").glob("*.jar")
            if not re.search(r"(sources|javadoc|^original-)", p.name)]
    if not jars:
        raise BuildError("Maven no generó ningún .jar.")
    main = max(jars, key=lambda p: p.stat().st_size)
    stage = root / "jp_input"
    shutil.rmtree(stage, ignore_errors=True)
    stage.mkdir()
    for j in list((root / "target/lib").glob("*.jar")) + [main]:
        shutil.copy2(j, stage / j.name)
    with zipfile.ZipFile(main) as z:
        mf = z.read("META-INF/MANIFEST.MF").decode("utf-8", "ignore") if "META-INF/MANIFEST.MF" in z.namelist() else ""
    mc = re.search(r"^Main-Class:\s*(\S+)", mf, re.M) or re.search(r"<mainClass>\s*([^<\s]+)", pom)
    if not mc:
        raise BuildError("No encuentro la clase principal (Main-Class) del proyecto Java.")
    name = safe_name(ctx.name)
    out = root / "jp_out"
    shutil.rmtree(out, ignore_errors=True)
    jp = Path(os.environ["JAVA_HOME"]) / "bin" / "jpackage"
    con = " --win-console" if (IS_WIN and ctx.opts["console"] == "show") else ""
    ctx.status("Creando ejecutable con jpackage...")
    ctx.run(f'"{jp}" --type app-image --input jp_input --main-jar "{main.name}" --main-class {mc.group(1)} '
            f'--name "{name}" --dest jp_out{con}')
    return {"bundle": out / name}


BUILDERS = {"python": b_python, "node": b_node, "dotnet": b_dotnet, "rust": b_rust, "go": b_go,
            "cmake": b_cmake, "android": b_android, "flutter": b_flutter, "tauri": b_tauri,
            "deno": b_deno, "bun": b_bun, "zig": b_zig, "java": b_java}


# ======================================================================= automatic diagnosis
def _sdk(ctx):
    return ensure_android_sdk(ctx.log, ctx.status)


def fx_msvc(m, ctx):
    ensure_msvc(ctx.log, ctx.status)
    return True


def fx_npm(m, ctx):
    ctx.flags["npm_legacy"] = True
    return True


def fx_openssl(m, ctx):
    ctx.env["NODE_OPTIONS"] = "--openssl-legacy-provider"
    return True


def fx_licenses(m, ctx):
    sdk = _sdk(ctx)
    sdk_licenses(sdk, ctx.log)
    if shutil.which("flutter"):
        ctx.run("flutter doctor --android-licenses", check=False, input_text="y\n" * 50)
    return True


def fx_buildtools(m, ctx):
    sdk_install(_sdk(ctx), [f"build-tools;{m.group(1)}"], ctx.log)
    return True


def fx_platform(m, ctx):
    api = next(g for g in m.groups() if g)
    sdk_install(_sdk(ctx), [f"platforms;android-{api}"], ctx.log)
    return True


def fx_rust_target(m, ctx):
    rustup_target(m.group(1), ctx.log)
    return True


def fx_rustc_old(m, ctx):
    ctx.run("rustup update stable", check=False)
    return True


def fx_dotnet(m, ctx):
    winget(f"Microsoft.DotNet.SDK.{m.group(1)}", ctx.log)
    return True


def fx_lint(m, ctx):
    ctx.flags["force_debug"] = True
    ctx.log("ℹ El build 'release' falla por lint: se usará 'debug'.")
    return True


def fx_gradle_java(m, ctx):
    v = int(m.group(1)) - 44
    ensure_jdk(ctx.log, ctx.status, 11 if v <= 17 else 17)
    return True


def fx_pymodule(m, ctx):
    py = ctx.flags.get("pybin")
    if not py:
        return False
    mod = m.group(1).split(".")[0]
    if mod in ("PIL",):
        mod = "pillow"
    ctx.run(f"{py} -m pip install {mod}", check=False)
    return True


RULES = [
    (r"linker `link\.exe` not found|LINK : fatal error|MSB8036|Visual Studio.*(not found|required)", None,
     "Faltan las herramientas de C++ de Visual Studio.", fx_msvc),
    (r"ERESOLVE|Could not resolve dependency", None, "Conflicto de dependencias de npm.", fx_npm),
    (r"ERR_OSSL_EVP_UNSUPPORTED|digital envelope routines", None,
     "Proyecto Node antiguo incompatible con OpenSSL 3.", fx_openssl),
    (r"licences? .*not been accepted|Android license status unknown|not accepted the license",
     None, "Faltan por aceptar licencias de Android.", fx_licenses),
    (r"Failed to find Build Tools revision ([\d.]+)", None, "Falta una versión de Build Tools.", fx_buildtools),
    (r"Failed to find target with hash string 'android-(\d+)'|platforms;android-(\d+)", None,
     "Falta una plataforma Android.", fx_platform),
    (r"the `([\w\-.]+)` target may not be installed", None, "Falta el target de Rust.", fx_rust_target),
    (r"requires rustc [\d.]+ or newer", None, "Rust es demasiado antiguo.", fx_rustc_old),
    (r"does not support targeting \.NET (\d+)", None, "Falta una versión más nueva del SDK de .NET.", fx_dotnet),
    (r"Lint found fatal errors while assembling a release target|lintVitalRelease", None,
     "El lint de release falla.", fx_lint),
    (r"Unsupported class file major version (\d+)", None,
     "La versión de Java no es compatible con este Gradle.", fx_gradle_java),
    (r"No module named '([\w.]+)'", "python", "Falta un módulo de Python.", fx_pymodule),
    (r"ENOSPC|No space left on device", None, "No queda espacio en disco.", None),
    (r"Could not resolve host|Temporary failure in name resolution|getaddrinfo|ETIMEDOUT", None,
     "Parece que no hay conexión a Internet (o está bloqueada).", None),
]


def diagnose(ctx, err):
    """Try to fix a failure. Returns (fixed, explanation)."""
    text = ctx.text() + "\n" + str(err)
    hints = []
    for i, (rx, kind, desc, fixer) in enumerate(RULES):
        if kind and kind != ctx.kind:
            continue
        m = re.search(rx, text)
        if not m:
            continue
        key = (i, m.group(0)[:60])
        if fixer is None:
            hints.append(desc)
            continue
        if key in ctx.applied:
            hints.append(desc + " (ya intenté arreglarlo y sigue fallando)")
            continue
        ctx.applied.add(key)
        ctx.log(f"\n🔧 Detectado: {desc} Intentando arreglarlo automáticamente...")
        try:
            if fixer(m, ctx):
                return True, desc
        except BuildError as e:
            hints.append(f"{desc} No pude arreglarlo: {e}")
    return False, " ".join(hints)


# ======================================================================= results
def is_native_bin(fp):
    try:
        if fp.suffix or fp.name.startswith(".") or fp.stat().st_size < 50_000:
            return False
        with open(fp, "rb") as f:
            h = f.read(4)
        return h in (b"\x7fELF", b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe", b"\xca\xfe\xba\xbe")
    except OSError:
        return False


def collect(ctx, info, started):
    out = OUT_ROOT / safe_name(ctx.name)
    out.mkdir(parents=True, exist_ok=True)
    bundle = info.get("bundle")
    if bundle:
        bundle = Path(bundle)
        if not bundle.exists():
            raise BuildError(f"No encuentro la carpeta de resultado: {bundle}")
        dst = out / safe_name(ctx.name)
        shutil.rmtree(dst, ignore_errors=True)
        shutil.copytree(bundle, dst)
        ctx.log(f"✔ Generado (carpeta con el programa): {dst}")
        return out, [], dst
    found, seen = [], set()
    for base in info.get("search", [ctx.root]):
        base = Path(base)
        if not base.exists():
            continue
        for dp, dn, fn in os.walk(base):
            dn[:] = [d for d in dn if d not in FIND_SKIP and "unpacked" not in d.lower()]
            depth = len(Path(dp).relative_to(base).parts)
            if info.get("maxdepth") is not None and depth >= info["maxdepth"]:
                dn[:] = []
            for f in fn:
                fp, low = Path(dp) / f, f.lower()
                ok = low.endswith((".exe", ".apk", ".aab")) and not low.startswith(("build-script", "uninstall"))
                ok = ok and "androidtest" not in low and "unaligned" not in low
                ok = ok or (depth == 0 and is_native_bin(fp))
                if ok and fp.stat().st_mtime >= started - 2 and f not in seen:
                    seen.add(f)
                    found.append(fp)
    copied = []
    for fp in found:
        dest = out / fp.name
        if ctx.opts["name"].strip() and len(found) == 1:
            dest = out / (safe_name(ctx.opts["name"]) + fp.suffix)
        shutil.copy2(fp, dest)
        copied.append(dest)
        ctx.log(f"✔ Generado: {dest}")
    return out, copied, None


def set_pe_subsystem(path, gui):
    """Switch an .exe between console (3) and windowed/no-console (2) subsystem."""
    with open(path, "r+b") as f:
        f.seek(0x3C)
        pe = struct.unpack("<I", f.read(4))[0]
        f.seek(pe)
        if f.read(4) != b"PE\0\0":
            return False
        f.seek(pe + 24 + 68)
        f.write(struct.pack("<H", 2 if gui else 3))
    return True


def post_process(ctx, out, files, bundle):
    o = ctx.opts
    exes = [f for f in files if f.suffix.lower() == ".exe"]
    if exes and ctx.kind != "python":
        if o["console"] in ("show", "hide"):
            for e in exes:
                if set_pe_subsystem(e, o["console"] == "hide"):
                    ctx.log(f"✔ Modo {'sin consola' if o['console'] == 'hide' else 'consola'}: {e.name}")
        if o["icon"] and IS_WIN and o["icon"].lower().endswith(".ico"):
            rc = ensure_rcedit(ctx.log)
            for e in exes:
                ctx.run(f'"{rc}" "{e}" --set-icon "{o["icon"]}"', check=False)
    result = list(files)
    apks = [f for f in files if f.suffix.lower() == ".apk"]
    if apks and o["sign"]:
        ctx.status("Firmando APK...")
        for a in apks:
            try:
                signed = sign_apk(a, ctx.log, ctx.status)
                if signed.exists():
                    a.unlink(missing_ok=True)
                    result[result.index(a)] = signed
                    ctx.log(f"✔ APK firmado: {signed}")
            except BuildError as e:
                ctx.log(f"⚠ No pude firmar {a.name}: {e}")
    if o["installer"] and IS_WIN and (exes or bundle):
        try:
            result.append(make_setup(ctx, out, exes[0] if exes else None, bundle))
        except BuildError as e:
            ctx.log(f"⚠ No pude crear el Setup.exe: {e}")
    return result


def make_setup(ctx, out, exe, bundle):
    ctx.status("Creando Setup.exe...")
    iscc = ensure_inno(ctx.log, ctx.status)
    name = safe_name(ctx.name)
    if bundle:
        exe_name = next((p.name for p in Path(bundle).glob("*.exe")), None)
        if not exe_name:
            raise BuildError("No encuentro el .exe dentro de la carpeta.")
        files = f'Source: "{bundle}\\*"; DestDir: "{{app}}"; Flags: ignoreversion recursesubdirs createallsubdirs'
    else:
        exe_name = exe.name
        files = f'Source: "{exe}"; DestDir: "{{app}}"; Flags: ignoreversion'
    ico = ctx.opts["icon"] or next((str(p) for p in find_files(ctx.root, r".*\.ico", 3)), "")
    icon_line = f"SetupIconFile={ico}" if ico else ""
    iss = f"""[Setup]
AppName={name}
AppVersion=1.0
DefaultDirName={{autopf}}\\{name}
DefaultGroupName={name}
OutputDir={out}
OutputBaseFilename=Setup_{name}
Compression=lzma2
SolidCompression=yes
PrivilegesRequired=lowest
UninstallDisplayIcon={{app}}\\{exe_name}
{icon_line}
[Files]
{files}
[Icons]
Name: "{{group}}\\{name}"; Filename: "{{app}}\\{exe_name}"
Name: "{{autodesktop}}\\{name}"; Filename: "{{app}}\\{exe_name}"
[Run]
Filename: "{{app}}\\{exe_name}"; Description: "Abrir {name}"; Flags: nowait postinstall skipifsilent
"""
    script = Path(tempfile.mkdtemp(prefix="cu_iss_")) / "setup.iss"
    script.write_text(iss, encoding="utf-8-sig")
    run(f'"{iscc}" "{script}"', None, ctx.log, env=ctx.env)
    setup = out / f"Setup_{name}.exe"
    if not setup.exists():
        raise BuildError("Inno Setup no generó el instalador.")
    ctx.log(f"✔ Instalador creado: {setup}")
    return setup


# ======================================================================= main entry
def compile_project(src, opts, log, status):
    STATE["cancel"] = False
    refresh_path()
    ctx = Ctx(src, opts, log, status)
    status("Leyendo proyecto...")
    prepare(ctx)
    ctx.kind = detect(ctx.root)
    if not ctx.kind:
        raise BuildError("No reconozco el tipo de proyecto. ¿Está el código dentro de la carpeta/zip?")
    ctx.log(f"Tipo de proyecto detectado: {KIND_NAMES[ctx.kind]}")
    started = time.time()
    info = None
    for attempt in range(1, 5):
        try:
            info = BUILDERS[ctx.kind](ctx) or {}
            break
        except BuildError as e:
            if STATE["cancel"] or "Cancelado" in str(e):
                raise
            fixed, why = diagnose(ctx, e)
            if fixed and attempt < 4:
                ctx.log(f"\n🔁 Reintentando ({attempt}/3)...")
                continue
            raise BuildError(f"{e}" + (f"\n💡 {why}" if why else "")) from e
    out, files, bundle = collect(ctx, info, started)
    if not files and not bundle:
        raise BuildError("La compilación terminó, pero no encontré ningún .exe/.apk. Mira el registro.")
    files = post_process(ctx, out, files, bundle)
    ctx.log(f"\n✅ LISTO. Archivos en: {out}")
    return {"out": out, "kind": KIND_NAMES[ctx.kind], "files": [str(f) for f in files] or [str(bundle)]}
