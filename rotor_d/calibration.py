# -*- coding: utf-8 -*-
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
import queue
import threading
import time
import tkinter as tk
from tkinter import ttk, messagebox, filedialog

from .theme import COLORS

GAIN_LIST = list(range(0, 71, 10))      # 0..70 шаг 10
CLIP_DBFS = -1.0                          # выше — клиппинг АЦП
TARGET_DBFS = -10.0                       # цель: пик не выше этого уровня


class CalibrationWindow(tk.Toplevel):
    def __init__(self, app):
        super().__init__(app.root)
        self.app = app
        self.title("Калибровка Pluto+")
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        w = min(760, sw - 16)
        self.geometry(f"{w}x{int(sh*0.85)}+{(sw-w)//2}+8")
        self.transient(app.root)
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.configure(bg=COLORS["bg"])
        self.after(60, lambda: (self.lift(), self.focus_force()))

        self._q = queue.Queue()
        self._thread = None
        self._stop = threading.Event()
        self._gains = list(GAIN_LIST)
        self._prev_pin = None   # для линейности: предыдущий P_in
        self._prev_pout = None
        self._last_pin = "-20.0"
        self._step_pin = 0.0
        # спектр и калибровка делят Pluto+ — останавливаем живой спектр
        try:
            self.app.spectrum_tab.stop_scan()
            self.app.spectrum_tab.b_start.config(state="disabled")
        except Exception:
            pass

        top = tk.Frame(self, bg=COLORS["bg"])
        top.pack(fill="x", padx=10, pady=8)
        tk.Label(top, text="Калибровка Pluto+", font=("Segoe UI", 16, "bold"),
                 bg=COLORS["bg"], fg=COLORS["fg"]).pack(side="left")

        info = tk.Label(self,
            text=("Подключите генератор к входу RX через аттенюатор, выставьте частоту "
                  "настроек. Порядок: сначала п.1 с ВЫКЛЮЧЕННЫМ генератором, "
                  "затем п.2–4 с ВКЛЮЧЁННЫМ."),
            bg=COLORS["bg"], fg=COLORS["muted"], wraplength=w - 40,
            justify="left", font=("Segoe UI", 11))
        info.pack(fill="x", padx=12, pady=(0, 4))

        # выбор процедуры
        row = tk.Frame(self, bg=COLORS["bg"])
        row.pack(fill="x", padx=10, pady=4)
        self.proc = tk.StringVar(value="noise")
        procs = [("1. Шум по gain (ген. ВЫКЛ)", "noise"),
                 ("2. Разбор по gain (ген. ВКЛ)", "gain"),
                 ("3. Линейность (ручная)", "power"),
                 ("4. Частота (ручная)", "freq")]
        for i, (txt, key) in enumerate(procs):
            ttk.Radiobutton(row, text=txt, value=key, variable=self.proc
                            ).grid(row=0, column=i, sticky="w", padx=6)
        self.gains_var = tk.StringVar(value="0,10,20,30,40,50,60,70")
        gf = tk.Frame(self, bg=COLORS["bg"])
        gf.pack(fill="x", padx=12, pady=2)
        tk.Label(gf, text="Gain (через запятую):", bg=COLORS["bg"],
                 fg=COLORS["fg"]).pack(side="left")
        tk.Entry(gf, textvariable=self.gains_var, width=24).pack(side="left", padx=6)

        # кнопки
        btns = tk.Frame(self, bg=COLORS["bg"])
        btns.pack(fill="x", padx=10, pady=6)
        self.btn_run = ttk.Button(btns, text="▶ Запустить", command=self._run)
        self.btn_run.pack(side="left", padx=4)
        self.btn_step = ttk.Button(btns, text="● Измерить (шаг)", command=self._step)
        self.btn_step.pack(side="left", padx=4)
        ttk.Button(btns, text="Экспорт CSV", command=self._export).pack(side="left", padx=4)
        ttk.Button(btns, text="Очистить", command=self._clear).pack(side="left", padx=4)
        ttk.Button(btns, text="Закрыть", command=self._on_close).pack(side="right", padx=4)

        self.prog = ttk.Progressbar(self, mode="determinate")
        self.prog.pack(fill="x", padx=12, pady=(2, 4))
        self.status = tk.StringVar(value="Готово.")
        tk.Label(self, textvariable=self.status, bg=COLORS["bg"],
                 fg=COLORS["accent"]).pack(anchor="w", padx=12)

        # таблица результатов
        cols = ("proc", "x1", "x2", "y", "note")
        heads = ("Процедура", "Парам. 1", "Парам. 2", "Результат, дБПС", "Примечание")
        wrap = tk.Frame(self, bg=COLORS["bg"])
        wrap.pack(fill="both", expand=True, padx=10, pady=6)
        self.tree = ttk.Treeview(wrap, columns=cols, show="headings", height=14)
        for c, h in zip(cols, heads):
            self.tree.heading(c, text=h)
        self.tree.column("proc", width=110, anchor="center")
        self.tree.column("x1", width=80, anchor="e")
        self.tree.column("x2", width=80, anchor="e")
        self.tree.column("y", width=110, anchor="e")
        self.tree.column("note", width=260, anchor="w")
        sb = ttk.Scrollbar(wrap, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)

        self.summary = tk.Label(self, text="", bg=COLORS["bg"], fg=COLORS["fg"],
                                justify="left", font=("Segoe UI", 11, "bold"))
        self.summary.pack(anchor="w", padx=12, pady=(0, 8))

        self.after(120, self._poll)

    # ---------- поток измерений ----------

    def _busy(self):
        return self._thread is not None and self._thread.is_alive()

    def _parse_gains(self):
        try:
            gs = [int(x) for x in self.gains_var.get().replace(";", ",").split(",")
                  if x.strip() != ""]
        except ValueError:
            return None
        return gs or None

    def _run(self):
        if self._busy():
            messagebox.showinfo("Калибровка", "Измерение уже выполняется.", parent=self)
            return
        gains = self._parse_gains()
        if gains is None:
            messagebox.showerror("Калибровка", "Неверный спис gain: ожидаются числа через запятую.",
                                 parent=self)
            return
        self._gains = gains
        proc = self.proc.get()
        if proc == "power" or proc == "freq":
            messagebox.showinfo("Калибровка",
                "Для ручной процедуры используйте кнопку «● Измерить (шаг)».",
                parent=self)
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._auto_thread, args=(proc,),
                                       daemon=True)
        self._thread.start()
        self._q.put(("status", f"Выполняется: {'шум по gain' if proc == 'noise' else 'разбор по gain'}..."))

    def _auto_thread(self, proc):
        try:
            be = self.app.backend
            rows = []
            if proc == "noise":
                for i, g in enumerate(self._gains):
                    if self._stop.is_set():
                        break
                    be.set_gain(g)
                    time.sleep(0.15)
                    p = be.noise_dbfs(avg=16)
                    rows.append(("Шум по gain", g, "-", round(p, 2), ""))
                    self._q.put(("point", i + 1, len(self._gains), rows[-1]))
            else:  # gain sweep с тоном
                best = None
                for i, g in enumerate(self._gains):
                    if self._stop.is_set():
                        break
                    be.set_gain(g)
                    time.sleep(0.15)
                    p = be.power_dbfs(avg=16)
                    note = ""
                    if p > CLIP_DBFS:
                        note = "КЛИППИНГ АЦП — избыточный gain"
                    elif p <= TARGET_DBFS:
                        best = g
                    rows.append(("Разбор по gain", g, "-", round(p, 2), note))
                    self._q.put(("point", i + 1, len(self._gains), rows[-1]))
                if best is not None:
                    self._q.put(("summary",
                        f"Рекомендуемый рабочий gain: {best} "
                        f"(пик ≤ {TARGET_DBFS:.0f} дБПС)."))
                else:
                    self._q.put(("summary",
                        "Все значения gain дают пик выше цели — "
                        "уменьшите мощность генератора/аттенюацию."))
            self._q.put(("done", None))
        except Exception as e:  # noqa: BLE001
            self._q.put(("error", str(e)))

    def _step(self):
        """Одно ручное измерение для процедур «Линейность» и «Частота».
        Работает в GUI-потоке коротко: измерение — в рабочем потоке."""
        if self._busy():
            messagebox.showinfo("Калибровка", "Измерение уже выполняется.", parent=self)
            return
        proc = self.proc.get()
        if proc not in ("power", "freq"):
            messagebox.showinfo("Калибровка",
                "Для автоматических процедур используйте «▶ Запустить».", parent=self)
            return
        if proc == "power":
            dlg = tk.Toplevel(self)
            dlg.title("Мощность генератора")
            dlg.transient(self)
            tk.Label(dlg, text="P генератора на входе Pluto (дБм):").pack(padx=12, pady=(10, 2))
            var = tk.StringVar(value=self._last_pin or "-20.0")
            tk.Entry(dlg, textvariable=var, width=12).pack(padx=12)
            tk.Label(dlg, text="(P входа = P ген. − аттенюация)",
                     fg="gray").pack(padx=12, pady=(0, 8))
            result = {}
            def ok():
                try:
                    result["pin"] = float(var.get().replace(",", "."))
                except ValueError:
                    result["pin"] = None
                dlg.destroy()
            ttk.Button(dlg, text="OK", command=ok).pack(pady=8)
            dlg.wait_window()
            if "pin" not in result:
                return
            self._last_pin = f"{result['pin']:.1f}"
            self._step_pin = result["pin"]
        self._stop.clear()
        self._thread = threading.Thread(target=self._step_thread, args=(proc,),
                                       daemon=True)
        self._thread.start()

    def _step_thread(self, proc):
        try:
            be = self.app.backend
            if proc == "power":
                p = be.power_dbfs(avg=16)
                pin = self._step_pin
                note = ""
                if self._prev_pin is not None:
                    d_in = pin - self._prev_pin
                    d_out = p - self._prev_pout
                    note = f"Δin {d_in:+.1f} → Δout {d_out:+.1f} дБ"
                self._prev_pin, self._prev_pout = pin, p
                row = ("Линейность", round(pin, 1), f"g={be.gain}", round(p, 2), note)
            else:  # freq
                f = be.freq
                p = be.power_dbfs(avg=16)
                row = ("Частота", round(f / 1e6, 2), f"g={be.gain}", round(p, 2),
                       f"след. шаг +10 МГц в настройках")
            self._q.put(("point", 1, 1, row))
            self._q.put(("done", None))
        except Exception as e:  # noqa: BLE001
            self._q.put(("error", str(e)))

    # ---------- очередь -> GUI ----------

    def _poll(self):
        try:
            while True:
                msg = self._q.get_nowait()
                kind = msg[0]
                if kind == "status":
                    self.status.set(msg[1])
                elif kind == "point":
                    _, i, n, row = msg
                    self.tree.insert("", "end", values=row)
                    self.tree.see(self.tree.get_children()[-1])
                    self.prog.configure(mode="determinate", maximum=n, value=i)
                    self.status.set(f"Точка {i}/{n}")
                elif kind == "summary":
                    self.summary.configure(text=msg[1])
                elif kind == "done":
                    self.status.set("Готово.")
                    self._thread = None
                elif kind == "error":
                    self.status.set(f"Ошибка: {msg[1]}")
                    self._thread = None
        except queue.Empty:
            pass
        self.after(120, self._poll)

    # ---------- прочее ----------

    def _export(self):
        path = filedialog.asksaveasfilename(
            parent=self, defaultextension=".csv",
            filetypes=[("CSV", "*.csv")],
            initialfile="calibration.csv")
        if not path:
            return
        with open(path, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["Процедура", "Парам1", "Парам2", "дБПС", "Примечание"])
            for item in self.tree.get_children(""):
                w.writerow(self.tree.item(item, "values"))
        self.status.set(f"Сохранено: {path}")

    def _clear(self):
        self.tree.delete(*self.tree.get_children())
        self.summary.configure(text="")
        self.prog.configure(mode="determinate", value=0)

    def _on_close(self):
        if self._busy():
            if not messagebox.askyesno("Калибровка",
                                       "Измерение выполняется. Прервать?", parent=self):
                return
            self._stop.set()
            self.after(300, self._on_close)
            return
        try:
            self.app.spectrum_tab.b_start.config(state="normal")
        except Exception:
            pass
        self.destroy()
