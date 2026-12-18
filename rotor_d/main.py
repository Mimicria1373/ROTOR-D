# ROTOR-D — измерение диаграммы направленности антенн
# Copyright (C) 2026  <Mimicria>
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU Affero General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU Affero General Public License for more details.
#
# You should have received a copy of the GNU Affero General Public License
# along with this program.  If not, see <https://www.gnu.org/licenses/>.
import argparse
import os
import queue
import threading
import tkinter as tk
import tkinter.ttk as ttk
from tkinter import messagebox
from . import storage, theme
from .hardware import HardwareError, make_backend, make_servo
from .results_tab import ResultsTab
from .spectrum_tab import SpectrumTab
from .scan_wizard import ScanWizard
from .calibration import CalibrationWindow

try:
    from .web_server import WebServer
    _HAVE_WEB = True
except Exception:                       # websockets не обязателен для GUI
    _HAVE_WEB = False


class Splash(tk.Toplevel):
    def __init__(self, root):
        super().__init__(root)
        self.overrideredirect(True)
        self.configure(bg=theme.COLORS["bg"],
                       highlightthickness=1,
                       highlightbackground=theme.COLORS["border"])
        w, h = 420, 220
        x = root.winfo_screenwidth() // 2 - w // 2
        y = root.winfo_screenheight() // 2 - h // 2
        self.geometry(f"{w}x{h}+{x}+{y}")
        c = theme.COLORS
        tk.Label(self, text="ROTOR-D", bg=c["bg"], fg=c["accent"],
                 font=("DejaVu Sans", 30, "bold")).pack(pady=(46, 4))
        tk.Label(self, text="измерение диаграммы направленности",
                 bg=c["bg"], fg=c["muted"],
                 font=("DejaVu Sans", 11)).pack()
        self.status = tk.Label(self, text="инициализация…", bg=c["bg"],
                               fg=c["fg"], font=("DejaVu Sans", 10))
        self.status.pack(pady=(26, 0))
        self.update_idletasks()


class App:
    def __init__(self, root, mock=False):
        self.root = root
        self.mock = mock
        self.backend = None
        self.servo = None
        self.settings = storage.load_settings()
        self._scan_window = None
        self._fs = False

        root.title("ROTOR-D")
        sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
        root.geometry(f"{min(1120, sw)}x{min(760, sh)}")
        root.minsize(min(980, sw), min(620, sh))
        root.configure(bg=theme.COLORS["bg"])
        theme.apply_theme(root)
        # окно во весь экран БЕЗ override-redirect: полноэкранные окна
        # перехватывают фокус у дочерних (неактивные кнопки в окнах)
        if theme._want_touch(root):
            root.geometry(f"{sw}x{sh}+0+0")
        if os.environ.get("ROTOR_FULLSCREEN", "0") == "1":
            root.attributes("-fullscreen", True)
            self._fs = True
        root.bind("<Escape>", lambda e: self._toggle_fullscreen())

        # ---------- шапка ----------
        head = ttk.Frame(root, style="TFrame")
        head.pack(fill="x", padx=12, pady=(8, 4))
        ttk.Label(head, text="ROTOR-D", style="Title.TLabel").pack(side="left")
        # кнопки управления окном (важно в полноэкранном режиме)
        ttk.Button(head, text="⛶", width=3,
                   command=self._toggle_fullscreen).pack(side="right")
        ttk.Button(head, text="✕", width=3,
                   command=root.destroy).pack(side="right", padx=(0, 4))
        self.hw_status = ttk.Label(head, text="", style="Muted.TLabel")
        self.hw_status.pack(side="right", padx=(0, 10))

        # ---------- настройки ----------
        card = ttk.Frame(root, style="Card.TFrame", padding=8)
        card.pack(fill="x", padx=12, pady=(0, 6))
        ttk.Label(card, text="Настройки измерения",
                  style="Card.TLabel",
                  font=("DejaVu Sans", 11, "bold")).pack(anchor="w", pady=(0, 6))

        grid = ttk.Frame(card, style="Card.TFrame")
        grid.pack(fill="x")
        self.vars = {}
        fields = [("Частота сигнала, МГц", "freq_mhz", 10),
                  ("Уровень генератора, dBm", "gen_dbm", 10),
                  ("Шаг поворота, °", "step_deg", 6),
                  ("RX gain, dB", "gain_db", 6),
                  ("Адрес Pluto+", "uri", 16)]
        for i, (label, key, width) in enumerate(fields):
            ttk.Label(grid, text=label, style="Card.TLabel",
                      foreground=theme.COLORS["muted"]).grid(
                row=0, column=i, sticky="w", padx=(0 if i == 0 else 14, 0))
            v = tk.StringVar(value=str(self.settings[key]))
            self.vars[key] = v
            e = ttk.Entry(grid, textvariable=v, width=width)
            e.grid(row=1, column=i, sticky="we", padx=(0 if i == 0 else 14, 0),
                   pady=(4, 0))
            v.trace_add("write", lambda *a: self._save_settings())

        btns = ttk.Frame(card, style="Card.TFrame")
        btns.pack(fill="x", pady=(8, 0))
        self.b_scan = ttk.Button(btns, text="Сканирование ДН",
                                 style="Accent.TButton", command=self.open_scan)
        self.b_scan.pack(side="left")
        ttk.Button(btns, text="Калибровка",
                   command=self.open_calibration).pack(side="left", padx=4)
        ttk.Button(btns, text="Показать спектр",
                   command=self.show_spectrum).pack(side="left", padx=8)
        self.b_apply_hw = ttk.Button(btns, text="Применить к Pluto+",
                                     command=self.apply_hw_settings)
        self.b_apply_hw.pack(side="left")

        # ---------- ручное вращение платформы ----------
        man = ttk.Frame(card, style="Card.TFrame")
        man.pack(fill="x", pady=(8, 0))
        ttk.Label(man, text="Ручное вращение:", style="Card.TLabel",
                  foreground=theme.COLORS["muted"]).pack(side="left")
        self._man_busy = False
        self.man_angle = tk.StringVar(value=" 0.0°")
        self.b_ccw = ttk.Button(man, text="⟲ −шаг",
                                command=lambda: self._manual_step(-1))
        self.b_ccw.pack(side="left", padx=(12, 4))
        self.b_zero = ttk.Button(man, text="В ноль", command=self._manual_zero)
        self.b_zero.pack(side="left", padx=4)
        self.b_cw = ttk.Button(man, text="+шаг ⟳",
                               command=lambda: self._manual_step(1))
        self.b_cw.pack(side="left", padx=4)
        ttk.Label(man, textvariable=self.man_angle,
                  style="Card.TLabel").pack(side="left", padx=10)
        ttk.Label(man, text="шаг = «Шаг поворота» из настроек",
                  style="Card.TLabel",
                  foreground=theme.COLORS["muted"]).pack(side="left")

        # ---------- вкладки ----------
        self.nb = ttk.Notebook(root)
        self.nb.pack(fill="both", expand=True, padx=12, pady=(0, 8))
        self.spectrum_tab = SpectrumTab(self.nb, self)
        self.results_tab = ResultsTab(self.nb, self)
        self.nb.add(self.spectrum_tab, text="  Спектр  ")
        self.nb.add(self.results_tab, text="  Результаты  ")

        # ---------- веб-интерфейс (HTTP :8080, WebSocket :8081) ----------
        self._webq = queue.Queue()
        root.bind("<<WebEvent>>", self._on_web_event)
        self.web = None
        if _HAVE_WEB:
            try:
                port = int(os.environ.get("ROTOR_WEB_PORT", "8080"))
                self.web = WebServer(self, port=port)
                self.web.start()
                print(f"Веб-интерфейс: http://<IP устройства>:{port}")
            except Exception as e:
                print(f"Веб-сервер не запущен: {e}")

    # ------------------------------------------------------------------
    # окно
    # ------------------------------------------------------------------
    def _toggle_fullscreen(self):
        self._fs = not self._fs
        self.root.attributes("-fullscreen", self._fs)

    def show_spectrum(self):
        self.nb.select(self.spectrum_tab)
        self.spectrum_tab.start()

    # ------------------------------------------------------------------
    # настройки
    # ------------------------------------------------------------------
    def _save_settings(self):
        try:
            s = self.settings
            s["freq_mhz"] = float(self.vars["freq_mhz"].get())
            s["gen_dbm"] = float(self.vars["gen_dbm"].get())
            s["step_deg"] = float(self.vars["step_deg"].get())
            s["gain_db"] = float(self.vars["gain_db"].get())
            s["uri"] = self.vars["uri"].get().strip()
            storage.save_settings(s)
        except ValueError:
            pass                        # в поле вводят — дожидаемся полного числа

    def apply_hw_settings(self):
        self._save_settings()
        if not self.backend:
            messagebox.showwarning("Pluto+", "Pluto+ ещё не подключён.",
                                   parent=self.root)
            return
        try:
            self.backend.set_freq(self.settings["freq_mhz"] * 1e6)
            self.backend.set_gain(self.settings["gain_db"])
        except Exception as e:
            messagebox.showerror("Pluto+", str(e), parent=self.root)

    # ------------------------------------------------------------------
    # Ручное вращение — в отдельном потоке, чтобы GUI не замирал
    # ------------------------------------------------------------------
    def _manual_step(self, direction):
        if not self.servo or self._man_busy:
            return
        target = self.servo.read() + direction * self.settings["step_deg"]
        self._manual_run(target)

    def _manual_zero(self):
        if not self.servo or self._man_busy:
            return
        self._manual_run(0.0)

    def _manual_run(self, target):
        self._man_busy = True
        for b in (self.b_ccw, self.b_zero, self.b_cw):
            b.config(state="disabled")

        def worker():
            err, pos = None, None
            try:
                self.servo.move_cal(target)
                pos = self.servo.read()
            except Exception as e:      # noqa: BLE001
                err = e
            self.root.after(0, lambda: self._manual_done(err, pos))
        threading.Thread(target=worker, daemon=True).start()

    def _manual_done(self, err, pos):
        self._man_busy = False
        for b in (self.b_ccw, self.b_zero, self.b_cw):
            b.config(state="normal")
        if err is not None:
            messagebox.showerror("Поворот платформы", str(err), parent=self.root)
        elif pos is not None:
            self.man_angle.set(f" {pos:.1f}°")

    # ------------------------------------------------------------------
    # окна сканирования / калибровки (синглтоны)
    # ------------------------------------------------------------------
    def open_scan(self):
        if self._scan_window and self._scan_window.winfo_exists():
            self._scan_window.lift()
            return
        try:
            self._save_settings()
        except Exception:
            pass
        for key, msg in (("freq_mhz", "Частота сигнала"),
                         ("gen_dbm", "Уровень генератора в dBm"),
                         ("step_deg", "Шаг поворота")):
            v = self.settings.get(key)
            if v is None or (isinstance(v, float) and v <= 0 and key != "gen_dbm"):
                messagebox.showwarning(
                    "Настройки", f"Проверьте поле «{msg}» — оно пустое или нулевое.",
                    parent=self.root)
                return
        self._scan_window = ScanWizard(self)

    def open_calibration(self):
        if not self.backend:
            messagebox.showwarning("Калибровка", "Pluto+ ещё не подключён.",
                                   parent=self.root)
            return
        if self._scan_window and self._scan_window.winfo_exists():
            self._scan_window.lift()
            return
        try:
            self._save_settings()
        except Exception:
            pass
        self._scan_window = CalibrationWindow(self)

    # ------------------------------------------------------------------
    # События веб-сервера -> GUI-поток
    # ------------------------------------------------------------------
    def on_web_event(self, ev):
        """Потокобезопасный вход для событий от веб-сервера."""
        self._webq.put(ev)
        try:
            self.root.event_generate("<<WebEvent>>", when="tail")
        except Exception:
            pass

    def _on_web_event(self, _evt=None):
        try:
            while True:
                ev = self._webq.get_nowait()
                kind = ev.get("type")
                if kind == "settings_changed":
                    for k, v in ev["settings"].items():
                        if k in self.vars:
                            self.vars[k].set(str(v))
                elif kind == "web_scan_started":
                    try:
                        self.spectrum_tab.stop_scan()
                        self.spectrum_tab.b_start.config(state="disabled")
                    except Exception:
                        pass
                elif kind == "web_scan_done":
                    try:
                        self.results_tab.refresh(select_last=False)
                    except Exception:
                        pass
                    try:
                        self.spectrum_tab.b_start.config(state="normal")
                    except Exception:
                        pass
                elif kind == "web_scan_finished":
                    try:
                        self.spectrum_tab.b_start.config(state="normal")
                    except Exception:
                        pass
                elif kind == "server_error":
                    self.hw_status.config(text=ev.get("text", "веб-сервер: ошибка"))
        except queue.Empty:
            pass

    def on_scan_saved(self, scan):
        storage.add_scan(scan)
        self.results_tab.refresh(select_last=True)
        self.nb.select(self.results_tab)

    # ------------------------------------------------------------------
    def set_backend(self, backend, servo, status_text):
        self.backend = backend
        self.servo = servo
        self.hw_status.config(text=status_text)


def _connect_worker(q, mock, settings):
    try:
        backend = make_backend(mock, settings["uri"],
                               freq=settings["freq_mhz"] * 1e6,
                               gain=settings["gain_db"])
        if mock:
            servo = make_servo(mock=True)
        else:
            q.put(("status", "подключение серво…"))
            servo = make_servo(mock=False)
        q.put(("ok", (backend, servo)))
    except HardwareError as e:
        q.put(("err", str(e)))
    except Exception as e:
        q.put(("err", f"{type(e).__name__}: {e}"))


def main():
    ap = argparse.ArgumentParser(description="ROTOR-D — сканер диаграммы направленности")
    ap.add_argument("--mock", action="store_true",
                    help="режим симуляции без Pluto+ и серво")
    args = ap.parse_args()

    root = tk.Tk()
    root.withdraw()
    splash = Splash(root)
    settings = storage.load_settings()

    q = queue.Queue()
    threading.Thread(target=_connect_worker,
                     args=(q, args.mock, settings), daemon=True).start()

    state = {}

    def poll():
        try:
            while True:
                kind, val = q.get_nowait()
                if kind == "status":
                    splash.status.config(text=val)
                elif kind == "ok":
                    backend, servo = val
                    splash.destroy()
                    app = App(root, mock=args.mock)
                    state["app"] = app
                    root.deiconify()
                    st = "Pluto+ подключён"
                    try:
                        st += f" · серво {servo.read():.0f}°"
                    except Exception:
                        st += " · серво подключён"
                    app.set_backend(backend, servo, st)
                elif kind == "err":
                    splash.status.config(text=val)
                    messagebox.showerror("ROTOR-D", val, parent=splash)
        except queue.Empty:
            pass
        root.after(100, poll)

    root.after(100, poll)
    root.mainloop()


if __name__ == "__main__":
    main()
