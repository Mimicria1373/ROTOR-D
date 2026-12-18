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
import queue
import threading
import tkinter as tk
import tkinter.ttk as ttk

import numpy as np
from matplotlib.figure import Figure
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg

from .theme import COLORS, mpl_dark


class SpectrumTab(ttk.Frame):
    def __init__(self, master, app):
        super().__init__(master, style="TFrame")
        self.app = app
        self.q = queue.Queue()
        self.stop = threading.Event()
        self.worker = None
        mpl_dark()

        bar = ttk.Frame(self, style="TFrame")
        bar.pack(fill="x", padx=10, pady=(8, 4))
        self.b_start = ttk.Button(bar, text="▶ Запуск спектра",
                                  style="Accent.TButton", command=self.start)
        self.b_start.pack(side="left")
        self.b_stop = ttk.Button(bar, text="■ Стоп", command=self.stop_scan,
                                 state="disabled")
        self.b_stop.pack(side="left", padx=8)
        self.status = ttk.Label(bar, text="остановлено", style="Muted.TLabel")
        self.status.pack(side="left", padx=10)
        self.readout = ttk.Label(bar, text="", style="Muted.TLabel")
        self.readout.pack(side="right")

        self.fig = Figure(figsize=(8.4, 3.2), dpi=100)
        self.ax = self.fig.add_subplot(111)
        self.ax.grid(alpha=0.5)
        self.ax.set_xlabel("МГц")
        self.ax.set_ylabel("dBFS")
        self.line, = self.ax.plot([], [], lw=0.9, color=COLORS["accent"])
        self.mark, = self.ax.plot([], [], "v", color=COLORS["warn"], ms=7)
        self.canvas = FigureCanvasTkAgg(self.fig, master=self)
        widget = self.canvas.get_tk_widget()
        widget.pack(fill="both", expand=True, padx=10, pady=(0, 8))
        # график растягивается вместе с вкладкой (важно для 10" экранов)
        widget.bind("<Configure>", self._resize)
        self.after(120, self._poll)

    def _resize(self, event):
        try:
            w = max(2.0, event.width / self.fig.dpi)
            h = max(1.5, event.height / self.fig.dpi)
            if abs(w - self.fig.get_figwidth()) > 0.05 or \
                    abs(h - self.fig.get_figheight()) > 0.05:
                self.fig.set_size_inches(w, h, forward=False)
                self.canvas.draw_idle()
        except Exception:
            pass

    # ------------------------------------------------------------------
    def start(self):
        if self.worker and self.worker.is_alive():
            return
        self.stop.clear()
        self.b_start.config(state="disabled")
        self.b_stop.config(state="normal")
        self.status.config(text="подключение…")
        self.worker = threading.Thread(target=self._run, daemon=True)
        self.worker.start()

    def _run(self):
        try:
            self.q.put(("status", "работает"))
            while not self.stop.is_set():
                f_hz, db = self.app.backend.spectrum(avg=4)
                self.q.put(("data", (f_hz, db)))
            self.q.put(("status", "остановлено"))
        except Exception as e:
            self.q.put(("error", f"{type(e).__name__}: {e}"))

    def stop_scan(self):
        self.stop.set()
        self.b_stop.config(state="disabled")

    def _poll(self):
        last = None
        try:
            while True:
                kind, val = self.q.get_nowait()
                if kind == "data":
                    last = val
                elif kind == "status":
                    self.status.config(text=val)
                    if val == "остановлено":
                        self.b_start.config(state="normal")
                        self.b_stop.config(state="disabled")
                elif kind == "error":
                    self.status.config(text="ошибка")
                    self.b_start.config(state="normal")
                    self.b_stop.config(state="disabled")
                    from tkinter import messagebox
                    messagebox.showerror("Спектр", val, parent=self)
        except queue.Empty:
            pass

        if last is not None:
            f_hz, db = last
            fm = f_hz / 1e6
            self.line.set_data(fm, db)
            self.ax.set_xlim(fm[0], fm[-1])
            self.ax.set_ylim(min(-100, db.min() - 5), max(-10, db.max() + 5))
            k = int(np.argmax(db))
            self.mark.set_data([fm[k]], [db[k]])
            self.readout.config(
                text=f"пик {fm[k]:.4f} МГц   {db[k]:.1f} dBFS")
            self.canvas.draw_idle()
        self.after(120, self._poll)
