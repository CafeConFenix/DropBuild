"""DropBuild GUI (tkinter): drop projects, queue builds, watch folders, browse history."""
import os, sys, time, queue, threading, hashlib
from datetime import datetime
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, scrolledtext, ttk

from .common import *
from .builders import compile_project, DEFAULT_OPTS, SYNC_IGNORE
from .icon_data import ICON_B64

try:
    from tkinterdnd2 import TkinterDnD, DND_FILES
except Exception:
    TkinterDnD = None

BG, PANEL, ACC, FG, MUTED, OK, BAD = "#0f1226", "#191c3a", "#7c5cff", "#e8e9ff", "#9aa0c8", "#4ade80", "#f87171"
TARGETS = {"Automático": "auto", "Windows (.exe)": "win", "Android (.apk)": "apk", "Linux": "linux", "macOS": "mac"}
MODES = {"Release": "release", "Debug": "debug"}
ARCHS = {"64 bits": "x64", "32 bits": "x86"}
CONSOLES = {"Auto": "auto", "Mostrar": "show", "Ocultar": "hide"}


def inv(d, v):
    return next((k for k, x in d.items() if x == v), next(iter(d)))


def fingerprint(path):
    p = Path(path)
    try:
        if p.is_file():
            st = p.stat()
            return f"{st.st_mtime_ns}-{st.st_size}"
        h, n = hashlib.md5(), 0
        for dp, dn, fn in os.walk(p):
            dn[:] = [d for d in dn if d not in SYNC_IGNORE]
            for f in fn:
                st = os.stat(os.path.join(dp, f))
                h.update(f"{dp}{f}{st.st_mtime_ns}{st.st_size}".encode())
                n += 1
                if n > 30000:
                    return h.hexdigest()
        return h.hexdigest()
    except OSError:
        return ""


def make_root():
    if TkinterDnD:
        try:
            return TkinterDnD.Tk(), True
        except Exception:
            pass
    return tk.Tk(), False


class App:
    def __init__(self, paths):
        self.root, self.dnd = make_root()
        r = self.root
        r.title(f"{APP_NAME} {VERSION}")
        r.geometry("980x780")
        r.minsize(760, 620)
        r.configure(bg=BG)
        try:
            self.icon = tk.PhotoImage(data=ICON_B64)
            r.iconphoto(True, self.icon)
            self.logo = self.icon.subsample(4)
        except Exception:
            self.icon = self.logo = None

        self.cfg = load_json(CFG, {})
        o = {**DEFAULT_OPTS, **self.cfg.get("opts", {})}
        self.v_target = tk.StringVar(value=inv(TARGETS, o["target"]))
        self.v_mode = tk.StringVar(value=inv(MODES, o["mode"]))
        self.v_arch = tk.StringVar(value=inv(ARCHS, o["arch"]))
        self.v_console = tk.StringVar(value=inv(CONSOLES, o["console"]))
        self.v_name = tk.StringVar(value="")
        self.v_icon = tk.StringVar(value="")
        self.v_installer = tk.BooleanVar(value=o["installer"])
        self.v_sign = tk.BooleanVar(value=o["sign"])
        self.v_cache = tk.BooleanVar(value=o["cache"])
        self.v_watch = tk.BooleanVar(value=False)

        self.jobs, self.q, self.counter = {}, queue.Queue(), 0
        self.view_id = None
        self.watched = {}
        self.running = False
        self.build_ui()
        self.load_history()
        threading.Thread(target=self.worker, daemon=True).start()
        threading.Thread(target=self.watcher, daemon=True).start()
        r.protocol("WM_DELETE_WINDOW", self.on_close)
        for p in paths:
            self.add_job(p)

    # ------------------------------------------------------------------ UI
    def mkbtn(self, parent, text, cmd, color=ACC):
        return tk.Button(parent, text=text, command=cmd, bg=color, fg="white", relief="flat", padx=11,
                         pady=4, activebackground=color, activeforeground="white", cursor="hand2",
                         font=("Segoe UI", 9, "bold"))

    def build_ui(self):
        r = self.root
        head = tk.Frame(r, bg=BG)
        head.pack(fill="x", padx=18, pady=(12, 2))
        if self.logo:
            tk.Label(head, image=self.logo, bg=BG).pack(side="left")
        box = tk.Frame(head, bg=BG)
        box.pack(side="left", padx=12)
        tk.Label(box, text=f"{APP_NAME}  {VERSION}", font=("Segoe UI", 18, "bold"), fg=FG, bg=BG).pack(anchor="w")
        tk.Label(box, text="Suelta tus proyectos y obtén el .exe o .apk. Instala lo que falte y arregla errores solo.",
                 font=("Segoe UI", 10), fg=MUTED, bg=BG).pack(anchor="w")

        self.canvas = tk.Canvas(r, height=100, bg=PANEL, highlightthickness=0)
        self.canvas.pack(fill="x", padx=18, pady=8)
        self.canvas.bind("<Configure>", lambda e: self.draw_zone())
        self.hot = False
        if self.dnd:
            self.canvas.drop_target_register(DND_FILES)
            self.canvas.dnd_bind("<<Drop>>", self.on_drop)
            self.canvas.dnd_bind("<<DropEnter>>", lambda e: self.set_hot(True))
            self.canvas.dnd_bind("<<DropLeave>>", lambda e: self.set_hot(False))
        self.canvas.bind("<Button-1>", lambda e: self.pick_dir())

        st = ttk.Style()
        st.theme_use("clam")
        st.configure("TCombobox", fieldbackground=PANEL, background=PANEL, foreground=FG, arrowcolor=FG)
        st.map("TCombobox", fieldbackground=[("readonly", PANEL)], foreground=[("readonly", FG)])
        st.configure("A.Horizontal.TProgressbar", troughcolor=PANEL, background=ACC, bordercolor=BG,
                     lightcolor=ACC, darkcolor=ACC)
        st.configure("TNotebook", background=BG, borderwidth=0)
        st.configure("TNotebook.Tab", background=PANEL, foreground=MUTED, padding=(14, 5))
        st.map("TNotebook.Tab", background=[("selected", ACC)], foreground=[("selected", "white")])
        st.configure("Treeview", background="#080a1a", fieldbackground="#080a1a", foreground=FG, rowheight=24,
                     borderwidth=0)
        st.configure("Treeview.Heading", background=PANEL, foreground=FG, relief="flat")
        st.map("Treeview", background=[("selected", ACC)])

        opt = tk.Frame(r, bg=PANEL)
        opt.pack(fill="x", padx=18)

        def combo(col, label, var, values):
            tk.Label(opt, text=label, fg=MUTED, bg=PANEL, font=("Segoe UI", 8)).grid(row=0, column=col, sticky="w", padx=8, pady=(6, 0))
            cb = ttk.Combobox(opt, textvariable=var, values=list(values), state="readonly", width=12)
            cb.grid(row=1, column=col, padx=8, pady=(0, 6), sticky="w")

        combo(0, "Destino", self.v_target, TARGETS)
        combo(1, "Modo", self.v_mode, MODES)
        combo(2, "Arquitectura", self.v_arch, ARCHS)
        combo(3, "Consola", self.v_console, CONSOLES)
        tk.Label(opt, text="Nombre (opcional)", fg=MUTED, bg=PANEL, font=("Segoe UI", 8)).grid(row=0, column=4, sticky="w", padx=8, pady=(6, 0))
        tk.Entry(opt, textvariable=self.v_name, width=14, bg="#080a1a", fg=FG, insertbackground="white",
                 relief="flat").grid(row=1, column=4, padx=8, pady=(0, 6), sticky="w")
        tk.Label(opt, text="Icono .ico (opcional)", fg=MUTED, bg=PANEL, font=("Segoe UI", 8)).grid(row=0, column=5, sticky="w", padx=8, pady=(6, 0))
        f = tk.Frame(opt, bg=PANEL)
        f.grid(row=1, column=5, padx=8, pady=(0, 6), sticky="w")
        tk.Entry(f, textvariable=self.v_icon, width=11, bg="#080a1a", fg=FG, insertbackground="white",
                 relief="flat").pack(side="left")
        tk.Button(f, text="…", command=self.pick_icon, bg=ACC, fg="white", relief="flat").pack(side="left", padx=3)

        chk = tk.Frame(r, bg=BG)
        chk.pack(fill="x", padx=18, pady=(6, 0))
        for text, var in (("Crear Setup.exe", self.v_installer), ("Firmar APK", self.v_sign),
                          ("Usar caché (más rápido)", self.v_cache), ("👁 Vigilar carpeta y recompilar", self.v_watch)):
            tk.Checkbutton(chk, text=text, variable=var, fg=FG, bg=BG, selectcolor=PANEL, activebackground=BG,
                           activeforeground=FG).pack(side="left", padx=(0, 14))

        row = tk.Frame(r, bg=BG)
        row.pack(fill="x", padx=18, pady=8)
        self.mkbtn(row, "📦 Elegir ZIP(s)", self.pick_zip).pack(side="left", padx=(0, 6))
        self.mkbtn(row, "📁 Elegir carpeta", self.pick_dir).pack(side="left", padx=6)
        self.cancel_btn = self.mkbtn(row, "✖ Cancelar todo", self.cancel_all, "#c0392b")
        self.mkbtn(row, "🧹 Limpiar caché", self.clear_cache, "#2a2f5c").pack(side="right")
        self.mkbtn(row, "📋 Copiar registro", self.copy_log, "#2a2f5c").pack(side="right", padx=6)

        self.status = tk.Label(r, text="Listo.", anchor="w", fg=FG, bg=BG, font=("Segoe UI", 10, "bold"))
        self.status.pack(fill="x", padx=18)
        self.bar = ttk.Progressbar(r, mode="indeterminate", style="A.Horizontal.TProgressbar")
        self.bar.pack(fill="x", padx=18, pady=(2, 6))

        nb = ttk.Notebook(r)
        nb.pack(fill="both", expand=True, padx=18, pady=(0, 12))
        self.nb = nb
        t1 = tk.Frame(nb, bg=BG)
        t2 = tk.Frame(nb, bg=BG)
        nb.add(t1, text="  Registro  ")
        nb.add(t2, text="  Cola e historial  ")
        self.logbox = scrolledtext.ScrolledText(t1, bg="#080a1a", fg="#b8f7c8", insertbackground="white",
                                                font=("Consolas", 9), relief="flat", borderwidth=0)
        self.logbox.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(t2, columns=("tipo", "estado", "hora"), selectmode="browse")
        for c, t, w in (("#0", "Proyecto", 330), ("tipo", "Tipo", 150), ("estado", "Estado", 180), ("hora", "Hora", 120)):
            self.tree.heading(c, text=t)
            self.tree.column(c, width=w, anchor="w")
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", self.on_select)
        self.tree.bind("<Double-1>", lambda e: self.open_selected())
        bt = tk.Frame(t2, bg=BG)
        bt.pack(fill="x", pady=6)
        self.mkbtn(bt, "📂 Abrir resultado", self.open_selected).pack(side="left")
        self.mkbtn(bt, "🔁 Recompilar", self.rebuild_selected).pack(side="left", padx=6)
        self.mkbtn(bt, "🗑 Borrar historial", self.clear_history, "#2a2f5c").pack(side="right")
        self.log0("Arrastra uno o varios .zip / carpetas de código a la zona de arriba.")

    def draw_zone(self):
        c = self.canvas
        c.delete("all")
        w, h = c.winfo_width(), c.winfo_height()
        c.create_rectangle(8, 8, w - 8, h - 8, outline=ACC if self.hot else "#4a4f86", width=2, dash=(7, 5))
        c.create_text(w / 2, h / 2 - 10, fill=FG, font=("Segoe UI", 14, "bold"),
                      text="⬇  Suelta aquí tus .zip o carpetas  ⬇" if self.dnd else "Haz clic para elegir una carpeta")
        c.create_text(w / 2, h / 2 + 20, fill=MUTED, font=("Segoe UI", 9),
                      text="Python · Node/Electron · Tauri · C# · Rust · Go · C++ · Java · Zig · Deno · Bun · Android · Flutter")

    def set_hot(self, v):
        self.hot = v
        self.draw_zone()
        return "copy"

    # ------------------------------------------------------------------ log
    def ui(self, fn):
        self.root.after(0, fn)

    def log0(self, msg):
        self.logbox.insert("end", msg + "\n")
        self.logbox.see("end")

    def jlog(self, jid, msg):
        j = self.jobs.get(jid)
        if j is not None:
            j["log"].append(msg)
            del j["log"][:-3000]
        if self.view_id == jid:
            self.ui(lambda: self.log0(msg))

    def set_status(self, msg):
        self.ui(lambda: self.status.config(text=msg))

    def copy_log(self):
        self.root.clipboard_clear()
        self.root.clipboard_append(self.logbox.get("1.0", "end"))
        self.set_status("📋 Registro copiado: pégalo donde necesites ayuda.")

    # ------------------------------------------------------------------ options
    def current_opts(self):
        o = {"target": TARGETS[self.v_target.get()], "mode": MODES[self.v_mode.get()],
             "arch": ARCHS[self.v_arch.get()], "console": CONSOLES[self.v_console.get()],
             "name": self.v_name.get().strip(), "icon": self.v_icon.get().strip(),
             "installer": self.v_installer.get(), "sign": self.v_sign.get(), "cache": self.v_cache.get()}
        self.cfg["opts"] = {k: v for k, v in o.items() if k not in ("name", "icon")}
        save_json(CFG, self.cfg)
        return o

    def pick_icon(self):
        p = filedialog.askopenfilename(filetypes=[("Icono", "*.ico")])
        p and self.v_icon.set(p)

    # ------------------------------------------------------------------ project input
    def on_drop(self, e):
        self.set_hot(False)
        for p in self.root.tk.splitlist(e.data):
            self.add_job(p)

    def pick_zip(self):
        for p in filedialog.askopenfilenames(filetypes=[("Proyecto ZIP", "*.zip")]):
            self.add_job(p)

    def pick_dir(self):
        p = filedialog.askdirectory()
        p and self.add_job(p)

    def add_job(self, path, opts=None, auto=False):
        path = str(path)
        if not Path(path).exists():
            return
        self.counter += 1
        jid = f"j{self.counter}"
        p = Path(path)
        name = p.stem if p.is_file() else p.name
        opts = opts or self.current_opts()
        job = {"id": jid, "path": path, "name": name, "opts": opts, "state": "⏳ En cola", "kind": "", "out": "",
               "when": datetime.now().strftime("%H:%M:%S"), "log": [], "auto": auto}
        self.jobs[jid] = job
        self.tree.insert("", 0, iid=jid, text=name, values=("", job["state"], job["when"]))
        self.q.put(jid)
        if self.v_watch.get() and not auto and path not in self.watched:
            self.watched[path] = {"last": fingerprint(path), "pend": None, "t": 0}
            self.log0(f"👁 Vigilando {name}: se recompilará al guardar cambios.")
        if not self.running and self.view_id is None:
            self.view_id = jid
        self.nb.select(0)

    def refresh_row(self, job):
        def f():
            if self.tree.exists(job["id"]):
                self.tree.item(job["id"], values=(job["kind"], job["state"], job["when"]))
        self.ui(f)

    # ------------------------------------------------------------------ worker
    def worker(self):
        while True:
            jid = self.q.get()
            job = self.jobs.get(jid)
            if not job or job["state"].startswith("🚫"):
                continue
            self.running = True
            job["state"], job["when"] = "⚙ Compilando…", datetime.now().strftime("%H:%M:%S")
            self.refresh_row(job)
            self.view_id = jid
            self.ui(lambda: (self.logbox.delete("1.0", "end"), self.bar.start(12),
                             self.cancel_btn.pack(side="right", padx=6)))
            self.jlog(jid, f"Proyecto: {job['path']}")
            ok = False
            try:
                res = compile_project(job["path"], job["opts"], lambda m: self.jlog(jid, m), self.set_status)
                job.update(state="✅ Listo", kind=res["kind"], out=str(res["out"]))
                self.set_status(f"✅ {job['name']} listo → {res['out']}")
                ok = True
            except Exception as ex:
                cancelled = "Cancelado" in str(ex)
                job["state"] = "🚫 Cancelado" if cancelled else "❌ Error"
                self.jlog(jid, f"\n❌ {ex}")
                self.set_status("🚫 Cancelado" if cancelled else f"❌ {job['name']}: error (mira el registro)")
            job["when"] = datetime.now().strftime("%H:%M:%S")
            self.refresh_row(job)
            self.save_history(job)
            if ok and self.q.empty() and not job["auto"]:
                open_folder(job["out"])
            if self.q.empty():
                self.running = False
                self.ui(lambda: (self.bar.stop(), self.cancel_btn.pack_forget(), self.root.bell()))

    def cancel_all(self):
        while True:
            try:
                jid = self.q.get_nowait()
                if jid in self.jobs:
                    self.jobs[jid]["state"] = "🚫 Cancelado"
                    self.refresh_row(self.jobs[jid])
            except queue.Empty:
                break
        cancel()

    # ------------------------------------------------------------------ folder watcher
    def watcher(self):
        while True:
            time.sleep(1.5)
            if not self.v_watch.get():
                self.watched.clear()
                continue
            for path, st in list(self.watched.items()):
                if not Path(path).exists():
                    self.watched.pop(path, None)
                    continue
                cur = fingerprint(path)
                if cur == st["last"]:
                    st["pend"] = None
                elif st["pend"] == cur and time.time() - st["t"] > 2:
                    st["last"], st["pend"] = cur, None
                    busy = any(j["path"] == path and (j["state"].startswith(("⏳", "⚙"))) for j in self.jobs.values())
                    if not busy:
                        self.ui(lambda p=path: self.add_job(p, self.current_opts(), auto=True))
                elif st["pend"] != cur:
                    st["pend"], st["t"] = cur, time.time()

    # ------------------------------------------------------------------ history
    def save_history(self, job):
        h = load_json(HIST, [])
        h.insert(0, {k: job[k] for k in ("path", "name", "opts", "state", "kind", "out", "when")} |
                 {"date": datetime.now().strftime("%Y-%m-%d")})
        save_json(HIST, h[:100])

    def load_history(self):
        for i, h in enumerate(reversed(load_json(HIST, []))):
            jid = f"h{i}"
            self.jobs[jid] = {**h, "id": jid, "log": [], "auto": False}
            self.tree.insert("", 0, iid=jid, text=h["name"],
                             values=(h.get("kind", ""), h["state"], f"{h.get('date', '')} {h['when']}"))

    def clear_history(self):
        save_json(HIST, [])
        for j in [j for j in self.jobs if j.startswith("h")]:
            self.tree.delete(j)
            self.jobs.pop(j, None)

    def selected(self):
        s = self.tree.selection()
        return self.jobs.get(s[0]) if s else None

    def on_select(self, _):
        j = self.selected()
        if j:
            self.view_id = j["id"]
            self.logbox.delete("1.0", "end")
            if j["log"]:
                self.logbox.insert("end", "\n".join(j["log"]) + "\n")
                self.logbox.see("end")
            else:
                self.log0("(No hay registro guardado de este proyecto en esta sesión.)")

    def open_selected(self):
        j = self.selected()
        if j and j.get("out") and Path(j["out"]).exists():
            open_folder(j["out"])

    def rebuild_selected(self):
        j = self.selected()
        if j:
            self.add_job(j["path"], j["opts"])

    def clear_cache(self):
        import shutil
        shutil.rmtree(WORK, ignore_errors=True)
        WORK.mkdir(parents=True, exist_ok=True)
        self.set_status("🧹 Caché de compilación borrada.")

    def on_close(self):
        cancel()
        self.root.destroy()
        os._exit(0)


def main(argv=None):
    paths = [a for a in (sys.argv[1:] if argv is None else argv) if Path(a).exists()]
    App(paths).root.mainloop()


if __name__ == "__main__":
    main()
