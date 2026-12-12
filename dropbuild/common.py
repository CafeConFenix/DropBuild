"""Shared helpers: paths, command execution and configuration."""
import os, sys, re, json, subprocess, zipfile
from pathlib import PurePosixPath
from pathlib import Path

from . import __version__ as VERSION

APP_NAME = "DropBuild"
FROZEN = getattr(sys, "frozen", False)
IS_WIN = os.name == "nt"
IS_MAC = sys.platform == "darwin"
HOST = "win" if IS_WIN else ("mac" if IS_MAC else "linux")
NOWIN = 0x08000000 if IS_WIN else 0           # do not pop up console windows
ENC = "oem" if IS_WIN else "utf-8"

BASE = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / ".local/share")) / "DropBuild"
TOOLS, WORK = BASE / "tools", BASE / "work"
CFG, HIST, KEYSTORE = BASE / "config.json", BASE / "history.json", BASE / "apk-signing.jks"
DESKTOP = Path.home() / "Desktop"
OUT_ROOT = (DESKTOP if DESKTOP.exists() else Path.home()) / "DropBuild Output"
# One-time migration from the pre-release name ("Compilador Universal"), keeps your APK signing key.
_OLD = BASE.parent / "CompiladorUniversal"
if _OLD.exists() and not BASE.exists():
    try:
        _OLD.rename(BASE)
        if (BASE / "firma-apk.jks").exists() and not KEYSTORE.exists():
            (BASE / "firma-apk.jks").rename(KEYSTORE)
    except OSError:
        pass
for _d in (BASE, TOOLS, WORK):
    try:
        _d.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass

STATE = {"proc": None, "cancel": False}


class BuildError(RuntimeError):
    pass


def load_json(p, default):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except Exception:
        return default


def save_json(p, data):
    try:
        Path(p).write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


def safe_extract_zip(archive, destination, max_uncompressed=2 * 1024**3, max_entries=100000):
    """Extract a ZIP only after checking paths, entry count and expanded size."""
    destination = Path(destination).resolve()
    total = 0
    with zipfile.ZipFile(archive) as zf:
        infos = zf.infolist()
        if len(infos) > max_entries:
            raise BuildError(f"El ZIP contiene demasiados archivos ({len(infos)}).")
        for info in infos:
            member = PurePosixPath(info.filename.replace("\\\\", "/"))
            if member.is_absolute() or ".." in member.parts or (member.parts and ":" in member.parts[0]):
                raise BuildError(f"Ruta no permitida dentro del ZIP: {info.filename}")
            if ((info.external_attr >> 16) & 0o170000) == 0o120000:
                raise BuildError(f"El ZIP contiene un enlace simbólico no permitido: {info.filename}")
            total += info.file_size
            if total > max_uncompressed:
                raise BuildError("El ZIP supera el límite de tamaño descomprimido (2 GB).")
            target = (destination / Path(*member.parts)).resolve()
            if target != destination and destination not in target.parents:
                raise BuildError(f"Ruta fuera del destino de extracción: {info.filename}")
        zf.extractall(destination)


def safe_name(s):
    return re.sub(r"[^\w\-. ]", "_", str(s)).strip() or "app"


def run(cmd, cwd, log, check=True, input_text=None, env=None):
    """Run a shell command and stream its output to the log in real time."""
    log(f"\n$ {cmd}")
    p = subprocess.Popen(
        cmd, cwd=cwd, shell=True, text=True, encoding=ENC, errors="replace",
        stdin=subprocess.PIPE if input_text else subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, creationflags=NOWIN,
        env={**os.environ, **(env or {})})
    STATE["proc"] = p
    if input_text:
        try:
            p.stdin.write(input_text)
            p.stdin.close()
        except OSError:
            pass
    for line in p.stdout:
        if STATE["cancel"]:
            break
        log(line.rstrip())
    if STATE["cancel"]:
        cancel()
    p.wait()
    STATE["proc"] = None
    if STATE["cancel"]:
        raise BuildError("Cancelado por el usuario")
    if check and p.returncode != 0:
        raise BuildError(f"Falló el comando (código {p.returncode}): {cmd}")
    return p.returncode


def quiet(cmd, timeout=60):
    try:
        r = subprocess.run(cmd, shell=True, capture_output=True, text=True, encoding=ENC,
                           errors="replace", creationflags=NOWIN, stdin=subprocess.DEVNULL,
                           timeout=timeout)
        return r.returncode, (r.stdout or "") + (r.stderr or "")
    except Exception:
        return 1, ""


def cancel():
    STATE["cancel"] = True
    p = STATE.get("proc")
    if p and p.poll() is None:
        if IS_WIN:
            subprocess.run(f"taskkill /F /T /PID {p.pid}", shell=True, creationflags=NOWIN,
                           capture_output=True)
        else:
            p.kill()


def open_folder(p):
    try:
        if IS_WIN:
            os.startfile(str(p))
        elif IS_MAC:
            subprocess.Popen(["open", str(p)])
        else:
            subprocess.Popen(["xdg-open", str(p)])
    except Exception:
        pass
