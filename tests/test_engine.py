"""Engine tests: no GUI, no compilers and no network needed."""
import struct
import zipfile

import pytest

from dropbuild import builders as b


def make(tmp_path, name, files):
    d = tmp_path / name
    for rel, text in files.items():
        p = d / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    return d


@pytest.fixture(autouse=True)
def isolated_dirs(tmp_path, monkeypatch):
    monkeypatch.setattr(b, "WORK", tmp_path / "_work")
    monkeypatch.setattr(b, "OUT_ROOT", tmp_path / "_out")


CASES = {
    "python": {"main.py": "print(1)"},
    "node": {"package.json": '{"main": "a.js"}'},
    "bun": {"package.json": "{}", "bun.lockb": ""},
    "rust": {"Cargo.toml": "[package]"},
    "go": {"go.mod": "module a"},
    "flutter": {"pubspec.yaml": "name: a"},
    "android": {"app/build.gradle": "android {}"},
    "dotnet": {"a.csproj": "<Project/>"},
    "cmake": {"CMakeLists.txt": ""},
    "tauri": {"src-tauri/Cargo.toml": "", "src-tauri/tauri.conf.json": "{}", "package.json": "{}"},
    "deno": {"deno.json": "{}"},
    "zig": {"build.zig": ""},
    "java": {"pom.xml": "<project/>"},
}


@pytest.mark.parametrize("kind,files", CASES.items())
def test_detect(tmp_path, kind, files):
    assert b.detect(make(tmp_path, kind, files)) == kind


def test_every_kind_has_builder_and_name():
    assert set(b.BUILDERS) == set(b.KIND_NAMES) == set(CASES)


def test_detect_unknown(tmp_path):
    assert b.detect(make(tmp_path, "empty", {"readme.txt": "hi"})) is None


def test_sync_keeps_cache_and_removes_deleted_files(tmp_path):
    src = make(tmp_path, "proj", {"main.py": "x", "sub/a.txt": "1", "target/skip.txt": "s"})
    work = tmp_path / "work"
    b.sync(src, work)
    assert (work / "sub/a.txt").exists()
    assert not (work / "target/skip.txt").exists()          # build dirs are never copied
    (work / "target").mkdir(exist_ok=True)
    (work / "target/cache.o").write_text("cached")
    (src / "sub/a.txt").unlink()
    (src / "new.txt").write_text("n")
    b.sync(src, work)
    assert not (work / "sub/a.txt").exists()
    assert (work / "new.txt").exists()
    assert (work / "target/cache.o").exists()               # cache survives


def test_prepare_flattens_github_zip_and_reuses_cache(tmp_path):
    z = tmp_path / "repo.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("repo-main/main.py", "print(1)")
    logs = []
    ctx = b.Ctx(z, {}, logs.append, lambda s: None)
    b.prepare(ctx)
    assert (ctx.root / "main.py").exists() and ctx.name == "repo"
    ctx2 = b.Ctx(z, {}, logs.append, lambda s: None)
    b.prepare(ctx2)
    assert any("cach" in line for line in logs)


def test_prepare_rejects_other_files(tmp_path):
    f = tmp_path / "notes.txt"
    f.write_text("x")
    with pytest.raises(b.BuildError):
        b.prepare(b.Ctx(f, {}, lambda m: None, lambda s: None))


def test_diagnose_applies_known_fix_once(tmp_path):
    ctx = b.Ctx(tmp_path, {}, lambda m: None, lambda s: None)
    ctx.kind = "node"
    ctx.buf = ["npm ERR! code ERESOLVE"]
    assert b.diagnose(ctx, "failed")[0] is True
    assert ctx.flags["npm_legacy"] is True
    assert b.diagnose(ctx, "failed")[0] is False             # no endless retry loops


def test_diagnose_explains_without_fixing(tmp_path):
    ctx = b.Ctx(tmp_path, {}, lambda m: None, lambda s: None)
    ctx.kind = "go"
    ctx.buf = ["write: No space left on device"]
    fixed, why = b.diagnose(ctx, "failed")
    assert not fixed and "espacio" in why


def test_pe_subsystem_patch(tmp_path):
    exe = tmp_path / "f.exe"
    data = bytearray(1024)
    data[0:2] = b"MZ"
    struct.pack_into("<I", data, 0x3C, 0x80)
    data[0x80:0x84] = b"PE\0\0"
    exe.write_bytes(data)
    off = 0x80 + 24 + 68
    assert b.set_pe_subsystem(exe, gui=True)
    assert struct.unpack_from("<H", exe.read_bytes(), off)[0] == 2
    assert b.set_pe_subsystem(exe, gui=False)
    assert struct.unpack_from("<H", exe.read_bytes(), off)[0] == 3


def test_collect_copies_and_renames(tmp_path):
    root = make(tmp_path, "root", {"dist/app.exe": "MZ", "dist/readme.txt": "x"})
    ctx = b.Ctx(root, {"name": "MyApp"}, lambda m: None, lambda s: None)
    ctx.root = root
    out, files, bundle = b.collect(ctx, {"search": [root / "dist"], "maxdepth": 1}, 0)
    assert bundle is None and [f.name for f in files] == ["MyApp.exe"]


def test_sync_detects_same_second_same_size_changes(tmp_path):
    import os

    src = make(tmp_path, "same-second", {"main.py": "one"})
    work = tmp_path / "work-ns"
    source = src / "main.py"
    base = source.stat().st_mtime_ns // 1_000_000_000 * 1_000_000_000
    os.utime(source, ns=(base + 500_000_000, base + 500_000_000))
    b.sync(src, work)
    source.write_text("two")
    os.utime(source, ns=(base + 600_000_000, base + 600_000_000))
    b.sync(src, work)
    assert (work / "main.py").read_text() == "two"


def test_safe_extract_rejects_zip_path_traversal(tmp_path):
    archive = tmp_path / "unsafe.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("../outside.txt", "not allowed")
    with pytest.raises(b.BuildError, match="Ruta no permitida"):
        b.safe_extract_zip(archive, tmp_path / "extract")


def test_safe_extract_enforces_expanded_size_limit(tmp_path):
    archive = tmp_path / "large.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("payload.txt", "1234567890")
    with pytest.raises(b.BuildError, match="límite de tamaño"):
        b.safe_extract_zip(archive, tmp_path / "extract", max_uncompressed=5)


def test_safe_extract_rejects_windows_style_zip_traversal(tmp_path):
    archive = tmp_path / "unsafe-windows.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr(r"..\\outside.txt", "not allowed")
    with pytest.raises(b.BuildError, match="Ruta no permitida"):
        b.safe_extract_zip(archive, tmp_path / "extract-windows")
