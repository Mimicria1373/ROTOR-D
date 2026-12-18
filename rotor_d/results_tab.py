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
import csv
import time
import tkinter as tk
import tkinter.ttk as ttk
from tkinter import filedialog, messagebox

import numpy as np
from matplotlib.figure import Figure
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg

from . import storage
from .theme import COLORS, mpl_dark
from .scan_logic import hpbw_db

FLOOR = -40  # нижняя граница шкалы ДН, дБ


class DNWindow(tk.Toplevel):
    """Отдельное окно с полярным графиком ДН выбранного прогона."""

    def __init__(self, app, scan):
        super().__init__(app.root)
        self.app = app
        self.title(f"ДН — {scan['timestamp']}")
        self.configure(bg=COLORS["bg"])
        w = min(760, app.root.winfo_screenwidth() - 20)
        h = min(720, app.root.winfo_screenheight() - 30)
        self.geometry(f"{w}x{h}")
        self.minsize(420, 420)
        self.scan = scan
        # фокус и стекинг (иначе на тач-панелях кнопки не отвечают)
        self.transient(app.root)
        self.after(60, lambda: (self.lift(), self.focus_force()))

        wrap = ttk.Frame(self, style="TFrame")
        wrap.pack(fill="both", expand=True, padx=10, pady=10)

        self.fig = Figure(figsize=(5.0, 5.0), dpi=100)
        self.ax = self.fig.add_subplot(111, projection="polar")
        self.canvas = FigureCanvasTkAgg(self.fig, master=wrap)
        pw = self.canvas.get_tk_widget()
        pw.pack(fill="both", expand=True)
        pw.bind("<Configure>", self._resize)

        self.info = ttk.Label(wrap, text="", style="Muted.TLabel")
        self.info.pack(pady=(6, 0))

        btns = ttk.Frame(wrap, style="TFrame")
        btns.pack(fill="x", pady=(8, 0))
        ttk.Button(btns, text="Экспорт PNG", command=self.export_png
                   ).pack(side="left")
        ttk.Button(btns, text="Экспорт CSV", command=self.export_csv
                   ).pack(side="left", padx=8)
        ttk.Button(btns, text="Закрыть", command=self.destroy
                   ).pack(side="right")

        self._plot()

    def _resize(self, event):
        try:
            side = max(2.5, min(event.width, event.height) / self.fig.dpi)
            if abs(side - self.fig.get_figwidth()) > 0.05:
                self.fig.set_size_inches(side, side, forward=False)
                self.canvas.draw_idle()
        except Exception:
            pass

    def _plot(self, save_path=None):
        scan = self.scan
        self.ax.clear()
        arr = np.array(scan["points"])
        signed, norm = arr[:, 0], arr[:, 2]
        th = np.radians(signed)
        r = np.clip(norm, FLOOR, 0)
        self.ax.plot(np.append(th, th[0]), np.append(r, r[0]),
                     lw=1.3, color=COLORS["accent"])
        self.ax.set_theta_zero_location("N")
        self.ax.set_theta_direction(-1)
        self.ax.set_rlim(FLOOR, 0)
        self.ax.set_rticks([0, -10, -20, -30, -40])
        self.ax.grid(alpha=0.5)
        m = scan.get("meta", {})
        self.ax.set_title(
            f"ДН {scan['freq_hz']/1e6:.0f} МГц | HPBW {m.get('hpbw_deg', 0):.0f}°"
            f" | F/B {m.get('fb_db', 0):.1f} дБ", pad=18)
        self.fig.tight_layout()
        self.canvas.draw_idle()
        self.info.config(
            text=f"{scan['timestamp']}   |   шаг {scan['step']:.1f}°   |   "
                 f"шум {scan.get('noise_dbm', 0):.1f} dBm   |   "
                 f"максимум {m.get('peak_dir', 0):+d}°")
        if save_path:
            self.fig.savefig(save_path, dpi=160)

    def export_png(self):
        path = filedialog.asksaveasfilename(
            parent=self, defaultextension=".png",
            initialfile=f"roton_dn_{self.scan['timestamp'].replace(':', '-')}.png",
            filetypes=[("PNG", "*.png")])
        if path:
            self._plot(save_path=path)
            messagebox.showinfo("Экспорт", f"ДН сохранена:\n{path}", parent=self)

    def export_csv(self):
        path = filedialog.asksaveasfilename(
            parent=self, defaultextension=".csv",
            initialfile=f"roton_dn_{self.scan['timestamp'].replace(':', '-')}.csv",
            filetypes=[("CSV", "*.csv")])
        if path:
            storage.export_csv(self.scan, path)
            messagebox.showinfo("Экспорт", f"Таблица сохранена:\n{path}",
                                parent=self)


class ResultsTab(ttk.Frame):
    def __init__(self, master, app):
        super().__init__(master, style="TFrame")
        self.app = app
        self._dn_window = None
        mpl_dark()

        bar = ttk.Frame(self, style="TFrame")
        bar.pack(fill="x", padx=10, pady=(8, 4))
        ttk.Label(bar, text="Прогон:", style="Muted.TLabel").pack(side="left")
        self.combo = ttk.Combobox(bar, state="readonly", width=46)
        self.combo.pack(side="left", padx=8)
        self.combo.bind("<<ComboboxSelected>>", lambda e: self._open_plot())

        actions = ttk.Frame(self, style="TFrame")
        actions.pack(fill="x", padx=10, pady=(0, 4))
        ttk.Button(actions, text="▶ Открыть график",
                   style="Accent.TButton",
                   command=self._open_plot).pack(side="left")
        ttk.Button(actions, text="Импорт CSV",
                   command=self.import_csv).pack(side="left", padx=8)
        ttk.Button(actions, text="Экспорт CSV",
                   command=self.export_csv).pack(side="left")
        ttk.Button(actions, text="Удалить",
                   command=self.delete_scan).pack(side="right")

        self.hint = ttk.Label(
            self, style="Muted.TLabel", justify="left",
            text="Выберите прогон из списка — откроется окно с полярной ДН.\n"
                 "«Импорт CSV» загружает таблицу значений (угол, dBm) и строит "
                 "по ней ДН.")
        self.hint.pack(anchor="w", padx=10, pady=(4, 0))

        self.scans = []
        self.refresh()

    # ------------------------------------------------------------------
    def refresh(self, select_last=True):
        self.scans = storage.load_results()
        labels = [f"{r['timestamp']}   {r['freq_hz']/1e6:.0f} МГц   "
                  f"{r['gen_dbm']:.1f} dBm   ({len(r['points'])} точек)"
                  for r in self.scans]
        self.combo.config(values=labels)
        if not self.scans:
            self.combo.set("")
            return
        self.combo.current(len(self.scans) - 1 if select_last else
                           max(0, min(self.combo.current(), len(self.scans) - 1)))

    def _current(self):
        i = self.combo.current()
        return self.scans[i] if 0 <= i < len(self.scans) else None

    def _open_plot(self):
        scan = self._current()
        if not scan:
            messagebox.showinfo("Результаты", "Нет сохранённых прогонов.",
                                parent=self)
            return
        if self._dn_window and self._dn_window.winfo_exists():
            self._dn_window.scan = scan
            self._dn_window.title(f"ДН — {scan['timestamp']}")
            self._dn_window._plot()
            self._dn_window.lift()
        else:
            self._dn_window = DNWindow(self.app, scan)

    # ------------------------------------------------------------------
    def import_csv(self):
        """Загрузка таблицы значений (угол, уровень) -> построение ДН."""
        path = filedialog.askopenfilename(
            parent=self,
            filetypes=[("CSV", "*.csv"), ("Все файлы", "*")])
        if not path:
            return
        try:
            scan = self._scan_from_csv(path)
        except Exception as e:
            messagebox.showerror("Импорт CSV",
                                 f"Не удалось разобрать файл:\n{e}", parent=self)
            return
        self.app.on_scan_saved(scan)   # сохраняет и обновляет вкладку
        self.refresh(select_last=True)
        self._open_plot()
        messagebox.showinfo(
            "Импорт CSV",
            f"Загружено точек: {len(scan['points'])}\n"
            f"HPBW {scan['meta']['hpbw_deg']:.0f}°   "
            f"F/B {scan['meta']['fb_db']:.1f} дБ   "
            f"максимум {scan['meta']['peak_dir']:+d}°", parent=self)

    def _scan_from_csv(self, path):
        angles, levels = [], []
        with open(path, newline="", encoding="utf-8-sig") as f:
            for row in csv.reader(f):
                if not row or len(row) < 2:
                    continue
                try:
                    a, v = float(row[0]), float(row[1])
                except ValueError:
                    continue   # заголовок или мусор
                angles.append(a)
                levels.append(v)
        if len(angles) < 8:
            raise ValueError(f"Слишком мало данных: {len(angles)} точек")
        ang = np.array(angles, dtype=float)
        dbm = np.array(levels, dtype=float)
        order = np.argsort(ang)
        ang, dbm = ang[order], dbm[order]

        norm = dbm - dbm.max()
        steps = np.diff(ang)
        steps = steps[steps > 0]
        step = float(np.median(steps)) if steps.size else 1.0
        bw = hpbw_db(norm, step)
        k = int(np.argmax(norm))
        opp = (ang[k] + 360.0) % 360.0 - 180.0   # направление против пика
        d = np.abs(ang - opp)
        fb = float(-np.mean(norm[d <= max(10.0, step)]))

        s = self.app.settings
        return dict(
            timestamp=time.strftime("%Y-%m-%d %H:%M:%S"),
            freq_hz=s["freq_mhz"] * 1e6, gen_dbm=s["gen_dbm"], step=step,
            gain_db=s["gain_db"], noise_dbm=0.0,
            points=[[float(a), float(v), float(n)]
                    for a, v, n in zip(ang, dbm, norm)],
            meta=dict(hpbw_deg=float(bw), fb_db=fb,
                      peak_dir=int(round(ang[k])), ref_mid_dbfs=0.0),
        )

    # ------------------------------------------------------------------
    def export_csv(self):
        scan = self._current()
        if not scan:
            messagebox.showinfo("Результаты", "Нет сохранённых прогонов.",
                                parent=self)
            return
        path = filedialog.asksaveasfilename(
            parent=self, defaultextension=".csv",
            initialfile=f"roton_dn_{scan['timestamp'].replace(':', '-')}.csv",
            filetypes=[("CSV", "*.csv")])
        if path:
            storage.export_csv(scan, path)
            messagebox.showinfo("Экспорт", f"Таблица сохранена:\n{path}",
                                parent=self)

    def delete_scan(self):
        scan = self._current()
        if not scan:
            return
        if not messagebox.askyesno("Результаты", "Удалить выбранный прогон?",
                                   parent=self):
            return
        storage.delete_scan(scan["id"])
        if self._dn_window and self._dn_window.winfo_exists():
            self._dn_window.destroy()
            self._dn_window = None
        self.refresh()
