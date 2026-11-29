#!/usr/bin/env python3
"""
tessera_gui.py - grafische Oberflaeche fuer tessera.py.

Die Eingabefelder werden direkt aus den Kommandozeilen-Parametern von tessera.py
erzeugt, dadurch ist jeder Parameter auch hier einstellbar. Die letzten
Einstellungen werden in ~/.tessera_gui.json gespeichert (ohne API-Key).

Start:  python3 tessera_gui.py
"""
import argparse
import json
import os
import queue
import re
import subprocess
import sys
import threading
import traceback
from pathlib import Path

import tkinter as tk
from tkinter import colorchooser, filedialog, messagebox, ttk
from tkinter.scrolledtext import ScrolledText

import tessera

APP_TITLE = "Tessera - Foto-Mosaik"
SETTINGS = Path.home() / ".tessera_gui.json"
PICTURES = Path.home() / "Pictures" / "Tessera"

DIRS = {"input_dir", "cache"}
OPEN_FILES = {"mask"}
SAVE_FILES = {"out"}
COLORS = {"gap_color", "text_color", "bg_color"}
SECRET = {"api_key"}
GUI_DEFAULTS = {"out": str(PICTURES / "mosaik"), "cache": str(PICTURES / "immich_cache")}
LABELS = {  # lesbare Namen, sonst wird der Optionsname verwendet
    "immich": "Immich-URL", "album": "Album", "api_key": "API-Key", "input_dir": "Bilder-Ordner",
    "cache": "Download-Ordner", "text": "Schriftzug", "shape": "Form", "mask": "Masken-Bild",
    "invert_mask": "Maske umkehren", "width_cm": "Breite (cm)", "height_cm": "Hoehe (cm)",
    "cols": "Bilder pro Reihe", "dpi": "DPI", "gap_mm": "Fuge (mm)", "gap_color": "Fugenfarbe",
    "background": "Hintergrund-Look", "dim": "Abdunklung", "sort": "Sortierung", "layout": "Layout",
    "seed": "Zufallswert", "render": "Darstellung", "text_color": "Motivfarbe",
    "bg_color": "Hintergrundfarbe", "text_tone": "Motiv-Helligkeit", "tint": "Einfaerben max.",
    "tolerance": "Toleranz (Delta E)", "edge": "Kanten-Angleichung", "min_contrast": "Mindestkontrast",
    "drop_blurry": "Unscharfe verwerfen", "out": "Ausgabedatei",
}
NOTES = {
    "Quelle": "Entweder einen Bilder-Ordner angeben ODER Immich-URL + Album + API-Key. "
              "Ist ein Ordner angegeben, wird er verwendet.",
    "Motiv (eins davon)": "Schriftzug, Form oder Masken-Bild - genau eins davon ausfuellen. "
                          "Im Schriftzug steht \\n fuer einen Zeilenumbruch.",
    "Darstellung des Motivs": "dim: Motiv in voller Farbe, Rest abgedunkelt.  color: Bilder werden nach "
                              "Farbe verteilt; Motiv-/Hintergrundfarbe 'auto' oder eine Farbe.",
    "Ausgabe": "Es entstehen <Name>.jpg, <Name>.pdf, <Name>_vorschau.jpg und <Name>_auswahl.csv.",
}


def resource(name):
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return base / name


class QueueWriter:
    """Leitet print()-Ausgaben des Rechen-Threads in das Log-Fenster um."""

    def __init__(self, q):
        self.q = q

    def write(self, s):
        if s:
            self.q.put(("text", s))
        return len(s)

    def flush(self):
        pass


class App:
    def __init__(self, root):
        self.root = root
        self.parser = tessera.build_parser()
        self.vars, self.actions = {}, {}
        self.q = queue.Queue()
        self.running = False
        self.cr_pending = False
        self.last_out = None

        root.title(APP_TITLE)
        root.geometry("980x820")
        root.minsize(760, 600)
        try:
            root.iconphoto(True, tk.PhotoImage(file=str(resource("assets/tessera.png"))))
        except Exception:  # noqa
            pass

        nb = ttk.Notebook(root)
        nb.pack(fill="both", expand=False, padx=8, pady=(8, 4))
        for title, actions in self.groups():
            self.build_tab(nb, title, actions)

        bar = ttk.Frame(root)
        bar.pack(fill="x", padx=8, pady=4)
        self.btn_start = ttk.Button(bar, text="Mosaik erstellen", command=self.start)
        self.btn_start.pack(side="left")
        self.btn_preview = ttk.Button(bar, text="Vorschau oeffnen", command=self.open_preview,
                                      state="disabled")
        self.btn_preview.pack(side="left", padx=6)
        self.btn_folder = ttk.Button(bar, text="Ausgabeordner oeffnen", command=self.open_folder)
        self.btn_folder.pack(side="left")
        ttk.Button(bar, text="Standardwerte", command=self.reset).pack(side="right")
        ttk.Button(bar, text="Befehl kopieren", command=self.copy_command).pack(side="right", padx=6)
        self.progress = ttk.Progressbar(root, mode="indeterminate")
        self.progress.pack(fill="x", padx=8)

        self.log = ScrolledText(root, height=12, font=("Consolas", 9), state="disabled")
        self.log.pack(fill="both", expand=True, padx=8, pady=(4, 8))

        self.load_settings()
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        sys.stdout = sys.stderr = QueueWriter(self.q)  # bei --windowed sind beide sonst None
        self.root.after(100, self.poll)

    # ------------------------------------------------------------ Aufbau ---
    def groups(self):
        out = []
        for g in self.parser._action_groups:
            acts = [a for a in g._group_actions if not isinstance(a, argparse._HelpAction)]
            if not acts:
                continue
            title = "Ausgabe" if g.title in ("options", "optional arguments") else g.title
            out.append((title, acts))
        out.sort(key=lambda t: t[0] == "Ausgabe")  # Ausgabe als letzter Reiter
        return out

    def build_tab(self, nb, title, actions):
        outer = ttk.Frame(nb, padding=10)
        nb.add(outer, text=title.split(" (")[0])
        if title in NOTES:
            ttk.Label(outer, text=NOTES[title], wraplength=900, foreground="#555").grid(
                row=0, column=0, columnspan=4, sticky="w", pady=(0, 8))
        for i, a in enumerate(actions, 1):
            self.build_row(outer, i, a)
        outer.columnconfigure(1, weight=1)

    def build_row(self, parent, row, a):
        key = a.dest
        self.actions[key] = a
        ttk.Label(parent, text=LABELS.get(key, a.option_strings[-1])).grid(
            row=row, column=0, sticky="w", padx=(0, 8), pady=3)
        cell = ttk.Frame(parent)
        cell.grid(row=row, column=1, sticky="ew", pady=3)
        if isinstance(a, argparse._StoreTrueAction):
            var = tk.BooleanVar(value=bool(a.default))
            ttk.Checkbutton(cell, variable=var).pack(side="left")
        elif a.choices:
            var = tk.StringVar()
            values = ([""] if a.default is None else []) + list(a.choices)
            ttk.Combobox(cell, textvariable=var, values=values, state="readonly",
                         width=14).pack(side="left")
        else:
            var = tk.StringVar()
            ent = ttk.Entry(cell, textvariable=var, show="*" if key in SECRET else "")
            ent.pack(side="left", fill="x", expand=True)
            if key in DIRS:
                ttk.Button(cell, text="...", width=3,
                           command=lambda v=var: self.pick_dir(v)).pack(side="left", padx=2)
            elif key in OPEN_FILES:
                ttk.Button(cell, text="...", width=3,
                           command=lambda v=var: self.pick_open(v)).pack(side="left", padx=2)
            elif key in SAVE_FILES:
                ttk.Button(cell, text="...", width=3,
                           command=lambda v=var: self.pick_save(v)).pack(side="left", padx=2)
            elif key in COLORS:
                sw = tk.Label(cell, width=3, relief="groove")
                sw.pack(side="left", padx=2)
                ttk.Button(cell, text="Farbe...",
                           command=lambda v=var: self.pick_color(v)).pack(side="left")
                var.trace_add("write", lambda *_, v=var, s=sw: self.show_swatch(v, s))
        self.vars[key] = var
        help_text = (a.help or "").replace("\n", " ").replace("%%", "%")
        ttk.Label(parent, text=help_text, wraplength=430, foreground="#666").grid(
            row=row, column=2, sticky="w", padx=(10, 0))
        self.set_default(key)

    def default_of(self, key):
        a = self.actions[key]
        if key in GUI_DEFAULTS:
            return GUI_DEFAULTS[key]
        if key in SECRET:
            return ""
        return a.default

    def set_default(self, key):
        v = self.default_of(key)
        var = self.vars[key]
        if isinstance(var, tk.BooleanVar):
            var.set(bool(v))
        else:
            var.set("" if v is None else str(v))

    # --------------------------------------------------------- Dialoge -----
    def pick_dir(self, var):
        p = filedialog.askdirectory(initialdir=var.get() or str(Path.home()))
        if p:
            var.set(p)

    def pick_open(self, var):
        p = filedialog.askopenfilename(filetypes=[("Bilder", "*.png *.jpg *.jpeg *.bmp *.gif"),
                                                  ("Alle Dateien", "*.*")])
        if p:
            var.set(p)

    def pick_save(self, var):
        cur = Path(var.get() or GUI_DEFAULTS["out"])
        p = filedialog.asksaveasfilename(initialdir=str(cur.parent), initialfile=cur.name,
                                         defaultextension=".jpg", filetypes=[("JPEG", "*.jpg")])
        if p:
            var.set(re.sub(r"\.(jpe?g|pdf)$", "", p, flags=re.I))

    def pick_color(self, var):
        cur = var.get()
        try:
            init = cur if cur and cur != "auto" else None
            c = colorchooser.askcolor(color=init, parent=self.root)
        except tk.TclError:
            c = colorchooser.askcolor(parent=self.root)
        if c and c[1]:
            var.set(c[1])

    def show_swatch(self, var, swatch):
        try:
            swatch.configure(bg=var.get(), text="")
        except tk.TclError:  # 'auto' oder ungueltig
            swatch.configure(bg=self.root.cget("bg"), text="A" if var.get() == "auto" else "?")

    # ------------------------------------------------------- Parameter ------
    def values(self):
        return {k: v.get() for k, v in self.vars.items()}

    def argv(self):
        args = []
        for key, a in self.actions.items():
            val = self.vars[key].get()
            flag = a.option_strings[-1]
            if isinstance(a, argparse._StoreTrueAction):
                if val:
                    args.append(flag)
            else:
                val = str(val).strip()
                if val:
                    args += [flag, val]
        return args

    def copy_command(self):
        parts, prev = [], None
        for x in self.argv():
            if prev == "--api-key":
                x = "***"
            prev = x
            parts.append(x if re.fullmatch(r"[\w./:#=\\-]+", x) else '"' + x.replace('"', '\\"') + '"')
        cmd = "python tessera.py " + " ".join(parts)
        self.root.clipboard_clear()
        self.root.clipboard_append(cmd)
        self.write_log(cmd + "\n(in die Zwischenablage kopiert, API-Key ausgeblendet)\n")

    def load_settings(self):
        try:
            data = json.loads(SETTINGS.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        for k, v in data.items():
            if k in self.vars and k not in SECRET:
                try:
                    self.vars[k].set(v)
                except tk.TclError:
                    pass

    def save_settings(self):
        data = {k: v for k, v in self.values().items() if k not in SECRET}
        try:
            SETTINGS.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass

    def reset(self):
        for k in self.vars:
            if k not in SECRET:
                self.set_default(k)

    # ----------------------------------------------------------- Ablauf -----
    def start(self):
        if self.running:
            return
        v = self.values()
        if not (v["text"].strip() or v["shape"] or v["mask"].strip()):
            messagebox.showwarning(APP_TITLE, "Bitte im Reiter 'Motiv' einen Schriftzug, eine Form "
                                              "oder ein Masken-Bild angeben.")
            return
        if not v["input_dir"].strip() and not (v["immich"].strip() and v["album"].strip()):
            messagebox.showwarning(APP_TITLE, "Bitte im Reiter 'Quelle' einen Bilder-Ordner oder "
                                              "Immich-URL und Album angeben.")
            return
        out = Path(v["out"].strip() or GUI_DEFAULTS["out"])
        try:
            out.parent.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            messagebox.showerror(APP_TITLE, f"Ausgabeordner nicht anlegbar:\n{e}")
            return
        self.save_settings()
        self.last_out = out
        argv = self.argv()
        self.running = True
        self.btn_start.configure(state="disabled")
        self.btn_preview.configure(state="disabled")
        self.progress.start(12)
        self.clear_log()
        threading.Thread(target=self.worker, args=(argv,), daemon=True).start()

    def worker(self, argv):
        ok = False
        try:
            tessera.main(argv)
            ok = True
        except SystemExit as e:
            if e.code not in (None, 0):
                if isinstance(e.code, str):
                    print("\nFEHLER: " + e.code)
                else:
                    print("\nFEHLER: ungueltige Eingabe (siehe Meldung oben)")
            else:
                ok = True
        except MemoryError:
            print("\nFEHLER: zu wenig Arbeitsspeicher - DPI oder Format verkleinern.")
        except Exception:  # noqa
            print("\nFEHLER:\n" + traceback.format_exc())
        self.q.put(("done", ok))

    def poll(self):
        try:
            while True:
                kind, payload = self.q.get_nowait()
                if kind == "text":
                    self.write_log(payload)
                else:
                    self.finish(payload)
        except queue.Empty:
            pass
        self.root.after(100, self.poll)

    def finish(self, ok):
        self.running = False
        self.progress.stop()
        self.btn_start.configure(state="normal")
        if ok and Path(f"{self.last_out}_vorschau.jpg").exists():
            self.btn_preview.configure(state="normal")
            self.write_log("\nFertig.\n")
        elif not ok:
            messagebox.showerror(APP_TITLE, "Das Mosaik konnte nicht erstellt werden. "
                                            "Details stehen im Protokoll.")

    def clear_log(self):
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")
        self.cr_pending = False

    def write_log(self, text):
        """Schreibt Text ins Protokoll; '\\r' ueberschreibt die aktuelle Zeile (Fortschritt)."""
        self.log.configure(state="normal")
        for part in re.split(r"(\r|\n)", text):
            if part == "\r":
                self.cr_pending = True
            elif part == "\n":
                self.log.insert("end", "\n")
                self.cr_pending = False
            elif part:
                if self.cr_pending:
                    self.log.delete("end-1c linestart", "end-1c")
                    self.cr_pending = False
                self.log.insert("end", part)
        self.log.see("end")
        self.log.configure(state="disabled")

    def open_path(self, path):
        try:
            if sys.platform.startswith("win"):
                os.startfile(str(path))  # noqa
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(path)])
            else:
                subprocess.Popen(["xdg-open", str(path)])
        except Exception as e:  # noqa
            messagebox.showerror(APP_TITLE, f"Konnte {path} nicht oeffnen:\n{e}")

    def open_preview(self):
        if self.last_out:
            self.open_path(Path(f"{self.last_out}_vorschau.jpg"))

    def open_folder(self):
        out = Path(self.vars["out"].get().strip() or GUI_DEFAULTS["out"]).parent
        out.mkdir(parents=True, exist_ok=True)
        self.open_path(out)

    def on_close(self):
        if self.running and not messagebox.askyesno(
                APP_TITLE, "Das Mosaik wird noch berechnet. Trotzdem beenden?"):
            return
        self.save_settings()
        self.root.destroy()


def main():
    root = tk.Tk()
    try:
        ttk.Style().theme_use("vista" if sys.platform.startswith("win") else "clam")
    except tk.TclError:
        pass
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
