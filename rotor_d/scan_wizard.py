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
import time
import tkinter as tk
import tkinter.ttk as ttk
from tkinter import messagebox

import numpy as np

from .hardware import dbfs_to_dbm, level_dbm
from .scan_logic import hpbw_db, run_scan
from .theme import COLORS

NOISE_AVG = 16   # усреднений при измерении шума
SRC_AVG = 16     # усреднений при измерении источника
SCAN_AVG = 32    # усреднений на точку в прогоне


class ScanWizard(tk.Toplevel):
    def __init__(self, app):
        super().__init__(app.root)
        self.app = app
        self.title("Сканирование ДН — ROTOR-D")
        self.configure(bg=COLORS["bg"])
        w = min(680, app.root.winfo_screenwidth() - 16)
        h = min(600, app.root.winfo_screenheight() - 32)
        self.geometry(f"{w}x{h}")
        self.minsize(min(620, w), min(500, h))
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self.stop_event = threading.Event()
        self.q = queue.Queue()
        self.thread = None
        self.noise_dbfs = None
        self.src_dbfs = None
        self._result = None

        wrap = ttk.Frame(self, style="TFrame")
        wrap.pack(fill="both", expand=True, padx=18, pady=16)

        ttk.Label(wrap, text="Сканирование диаграммы направленности",
                  style="H2.TLabel").pack(anchor="w")
        self.stage_var = tk.StringVar()
        ttk.Label(wrap, textvariable=self.stage_var,
                  style="Muted.TLabel").pack(anchor="w", pady=(4, 2))
        # полоса этапов: бегущая во время измерения, 1/3 -> 2/3 -> 3/3
        self.stage_bar = ttk.Progressbar(wrap, mode="indeterminate",
                                           maximum=3)
        self.stage_bar.pack(fill="x", pady=(0, 8))

        self.progress = ttk.Progressbar(wrap, mode="determinate", maximum=100)
        self.progress.pack(fill="x", pady=(0, 10))

        # --- таблица точек (скрыта до начала прогона) ---
        self.table_frame = ttk.Frame(wrap, style="TFrame")
        cols = ("angle", "level", "dbfs")
        self.tree = ttk.Treeview(self.table_frame, columns=cols,
                                 show="headings", height=12)
        self.tree.heading("angle", text="Угол, °")
        self.tree.heading("level", text="Уровень, dBm")
        self.tree.heading("dbfs", text="dBFS")
        self.tree.column("angle", width=90, anchor="center")
        self.tree.column("level", width=120, anchor="center")
        self.tree.column("dbfs", width=90, anchor="center")
        vsb = ttk.Scrollbar(self.table_frame, orient="vertical",
                            command=self.tree.yview)
        self.tree.configure(yscrollcommand=vsb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")

        # --- карточка сообщения ---
        self.msg_card = ttk.Frame(wrap, style="Card.TFrame", padding=16)
        self.msg_var = tk.StringVar()
        ttk.Label(self.msg_card, textvariable=self.msg_var, style="Card.TLabel",
                  font=("DejaVu Sans", 11), wraplength=560,
                  justify="left").pack(anchor="w")
        self.detail_var = tk.StringVar()
        ttk.Label(self.msg_card, textvariable=self.detail_var,
                  style="Card.TLabel", foreground=COLORS["muted"],
                  wraplength=560, justify="left").pack(anchor="w", pady=(8, 0))
        self.msg_card.pack(fill="both", expand=True, pady=(0, 10))

        actions = ttk.Frame(wrap, style="TFrame")
        actions.pack(fill="x")
        self.btn_primary = ttk.Button(actions, text="Продолжить",
                                      style="Accent.TButton", command=self._primary)
        self.btn_primary.pack(side="left")
        self.btn_cancel = ttk.Button(actions, text="Отмена",
                                     command=self.on_close)
        self.btn_cancel.pack(side="left", padx=8)

        self.after(100, self._poll)
        self.after(150, self.stage_noise)
        # фокус и стекинг: без этого на тач-панелях кнопки окна «неактивны»
        self.transient(app.root)
        self.after(60, lambda: (self.lift(), self.focus_force()))

    # ------------------------------------------------------------------
    # Поток измерений -> очередь -> GUI
    # ------------------------------------------------------------------
    def _run(self, fn):
        def wrapper():
            try:
                fn()
            except Exception as e:
                self.q.put(("error", f"{type(e).__name__}: {e}"))
        self.thread = threading.Thread(target=wrapper, daemon=True)
        self.thread.start()

    def _poll(self):
        try:
            while True:
                kind, *val = self.q.get_nowait()
                if kind == "noise":
                    self.noise_dbfs = val[0]
                    self.stage_wait_source()
                elif kind == "src":
                    self.src_dbfs = val[0]
                    self.stage_ready()
                elif kind == "point":
                    ang, dbm, dbfs, idx, total = val
                    self.tree.insert("", "end", values=(f"{ang:+.1f}",
                                                        f"{dbm:.2f}",
                                                        f"{dbfs:.1f}"))
                    self.tree.see(self.tree.get_children()[-1])
                    self.progress.config(maximum=total, value=idx)
                    self.stage_var.set(
                        f"Сканирование: {idx}/{total}  угол {ang:+.1f}°")
                elif kind == "done":
                    self.stage_done(val[0])
                elif kind == "error":
                    self._release_spectrum()
                    self.stage_var.set("Ошибка")
                    self.btn_primary.config(state="normal")
                    messagebox.showerror("Сканирование ДН", val[0], parent=self)
        except queue.Empty:
            pass
        self.after(100, self._poll)

    # ------------------------------------------------------------------
    # Стадии
    # ------------------------------------------------------------------
    def stage_noise(self):
        self.stage_bar.config(mode="indeterminate")
        self.stage_bar.start(12)
        s = self.app.settings
        self.stage_var.set("Шаг 1 из 3 — измерение окружающего шума")
        self.msg_var.set(f"Источник выключен. Измеряю шум на "
                         f"{s['freq_mhz']:.1f} МГц…")
        self.detail_var.set("Не включайте генератор и не двигайте платформу.")
        self.btn_primary.config(state="disabled", text="Измерение…")
        self._run(lambda: self.q.put(("noise", self._measure(NOISE_AVG))))

    def stage_wait_source(self):
        self.stage_bar.stop()
        self.stage_bar.config(mode="determinate", value=1)
        s = self.app.settings
        self.stage_var.set("Шаг 2 из 3 — измерение сигнала источника")
        self.msg_var.set("Включите источник сигнала.")
        self.detail_var.set(
            f"Частота {s['freq_mhz']:.1f} МГц, уровень генератора "
            f"{s['gen_dbm']:.1f} dBm. Антенна должна смотреть на источник, "
            f"платформа в точке 0°.")
        self.btn_primary.config(state="normal", text="Источник включён — измерить")

    def stage_ready(self):
        s = self.app.settings
        gen = s["gen_dbm"]
        noise_dbm = level_dbm(self.noise_dbfs, self.src_dbfs, gen)
        src_dbm = level_dbm(self.src_dbfs, self.src_dbfs, gen)
        # запас сигнала над шумом — без него сканирование бессмысленно
        self._margin_db = self.src_dbfs - self.noise_dbfs
        self.stage_bar.config(mode="determinate", value=3)
        # диагностика: где приложение реально видит самый сильный сигнал
        try:
            tone_hz, tone_dbfs = self.app.backend.peak_dbfs(avg=8)
            tone_txt = (f"Сильнейший сигнал: {tone_hz/1e6:.4f} МГц "
                        f"({tone_dbfs:.1f} dBFS)")
        except Exception:
            tone_txt = ""
        self.stage_var.set("Шаг 3 из 3 — готово к сканированию")
        self.msg_var.set("Настройка завершена.")
        bad = self._margin_db < 10.0
        no_signal = self._margin_db < 3.0
        if no_signal:
            extra = ("\n\nСИГНАЛ НЕ ОБНАРУЖЕН: генератор выключен, кабель "
                     "отключён или частота не совпадает с настройкой!")
        elif bad:
            extra = ("\nВНИМАНИЕ: запас < 10 дБ — измерение будет ненадёжным. "
                     "Увеличьте RX gain или уровень генератора.")
        else:
            extra = "\nУбедитесь, что вокруг свободно, и запускайте прогон."
        self.detail_var.set(
            f"Шум: {noise_dbm:.1f} dBm   |   Источник: {gen:.1f} dBm   |   "
            f"Шаг поворота: {s['step_deg']:.1f}°\n"
            f"Запас сигнала над шумом: {self._margin_db:.1f} dB\n"
            + tone_txt + extra)
        self.btn_primary.config(state="normal", text="Запуск сканирования")

    def start_scan(self):
        if getattr(self, "_margin_db", 99.0) < 10.0:
            if not messagebox.askyesno(
                    "Сканирование ДН",
                    f"Запас сигнала над шумом всего {self._margin_db:.1f} dB — "
                    "результаты могут быть ненадёжными.\n"
                    "Рекомендуется RX gain 30–50 dB.\n\n"
                    "Запустить сканирование в любом случае?",
                    parent=self):
                return
        # спектр и сканирование используют один Pluto+ — останавливаем спектр
        try:
            self.app.spectrum_tab.stop_scan()
            self.app.spectrum_tab.b_start.config(state="disabled")
        except Exception:
            pass
        self.msg_card.pack_forget()
        self.table_frame.pack(fill="both", expand=True, pady=(0, 10))
        self.progress.config(mode="determinate", value=0, maximum=361)
        self.btn_primary.config(state="disabled", text="Сканирование…")
        self.btn_cancel.config(text="Прервать")
        self._run(self._scan_worker)

    def _scan_worker(self):
        s = self.app.settings
        gen = s["gen_dbm"]
        step = s["step_deg"]
        def measure():
            # повтор при сбое: сигнал не может быть ниже шумовой на 3 дБ
            for _ in range(3):
                p = self.app.backend.power_dbfs(avg=SCAN_AVG)
                if self.noise_dbfs is None or p > self.noise_dbfs - 3:
                    return p
                time.sleep(0.2)
            return p

        def on_point(ang, p_dbfs, idx, total):
            dbm = dbfs_to_dbm(p_dbfs, self.noise_dbfs, self.src_dbfs, gen)
            self.q.put(("point", ang, dbm, p_dbfs, idx, total))

        try:
            points, ref_mid = run_scan(self.app.servo, measure, step=step,
                                       on_point=on_point,
                                       should_stop=self.stop_event)
        finally:
            try:
                self.app.servo.move_cal(0.0)
            except Exception:
                pass
        if self.stop_event.is_set():
            self.q.put(("error", "Сканирование прервано."))
            return

        dbm = np.array([dbfs_to_dbm(p, self.noise_dbfs, self.src_dbfs, gen)
                        for _, p in points])
        ang_all = np.array([a for a, _ in points])
        # нормировка по максимуму в dBm-шкале
        pairs = {}
        for a, v in zip(ang_all, dbm):
            d = int(round(a)) % 360
            pairs.setdefault(d, []).append(v)
        dirs = sorted(pairs)
        Pdbm = np.array([np.mean(pairs[d]) for d in dirs])
        signed = np.array([((d + 180) % 360) - 180 for d in dirs], dtype=float)
        order = np.argsort(signed)
        signed, Pdbm = signed[order], Pdbm[order]
        norm = Pdbm - Pdbm.max()
        bw = hpbw_db(norm, step)
        k = int(np.argmax(norm))
        opp = (signed[k] + 360) % 360 - 180
        fb = float(-np.mean(norm[np.abs(signed - opp) <= 10]))

        scan = dict(
            timestamp=time.strftime("%Y-%m-%d %H:%M:%S"),
            freq_hz=s["freq_mhz"] * 1e6, gen_dbm=gen, step=step,
            gain_db=s["gain_db"], noise_dbm=float(level_dbm(self.noise_dbfs,
                                                            self.src_dbfs, gen)),
            points=[[float(a), float(v), float(n)] for a, v, n
                    in zip(signed, Pdbm, norm)],
            meta=dict(hpbw_deg=float(bw), fb_db=fb, peak_dir=int(signed[k]),
                      ref_mid_dbfs=float(ref_mid)),
        )
        self.q.put(("done", scan))

    def stage_done(self, scan):
        self._release_spectrum()
        self.stage_var.set("Сканирование завершено")
        self.btn_primary.config(state="normal", text="Закрыть")
        self.btn_cancel.config(text="Закрыть", command=self.on_close)
        self.msg_card.pack(fill="both", expand=True, pady=(0, 10))
        self.table_frame.pack_forget()
        m = scan["meta"]
        self.msg_var.set("Сканирование завершено.")
        self.detail_var.set(
            f"Точек: {len(scan['points'])}   |   HPBW {m['hpbw_deg']:.0f}°   |   "
            f"F/B {m['fb_db']:.1f} dB   |   максимум {m['peak_dir']:+d}°\n"
            f"Результат сохранён и доступен на вкладке «Результаты».")
        self.app.on_scan_saved(scan)
        messagebox.showinfo("ROTOR-D", "Сканирование завершено.", parent=self)

    # ------------------------------------------------------------------
    def _measure(self, avg):
        return self.app.backend.power_dbfs(avg=avg)

    def _primary(self):
        text = self.btn_primary.cget("text")
        if text.startswith("Источник включён"):
            self.btn_primary.config(state="disabled", text="Измерение…")
            self._run(lambda: self.q.put(("src", self._measure(SRC_AVG))))
        elif text.startswith("Запуск сканирования"):
            self.start_scan()
        elif text == "Закрыть":
            self.on_close()

    def _release_spectrum(self):
        """Возвращаем кнопку спектра в живое состояние после прогона."""
        try:
            self.app.spectrum_tab.b_start.config(state="normal")
        except Exception:
            pass

    def on_close(self):
        if self.thread and self.thread.is_alive():
            self.stop_event.set()
            self.after(300, self._try_close)
            return
        self._release_spectrum()
        self.destroy()

    def _try_close(self):
        if self.thread and self.thread.is_alive():
            self.after(300, self._try_close)
            return
        try:
            self.app.servo.move_cal(0.0)
        except Exception:
            pass
        self._release_spectrum()
        self.destroy()
