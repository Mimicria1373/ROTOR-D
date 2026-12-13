#!/usr/bin/env python3
"""Калибровка Pluto+ (AD9361) генератором с известной мощностью.

Три процедуры в одном скрипте:
  1. Разбор по gain     — фиксированная мощность на входе, gain 0..70:
                          находит зону клиппинга и рекомендует рабочий gain.
  2. Линейность по мощности — фиксированный gain, уровень генератора
                          меняется с шагом 10 дБ: проверяет 1:1 (dBFS/dBm).
  3. Частотный отклик   — фиксированные gain/мощность, частота 2300..2400 МГц.

DSP-ядро то же, что в ROTOR-D (окно Ханна, FFT, отслеживание пика),
поэтому результаты прямо переносимы на измерения ДН.

Запуск:
  python3 calibrate_pluto.py --uri ip:192.168.2.14 --freq 2350.5e6 \
      --gen-dbm -20 --atten-db 30

--gen-dbm   уровень генератора на его выходе, dBm
--atten-db  суммарные потери кабеля/аттенюаторов между генератором и Pluto, dB
            (тогда P_in = gen-dbm - atten-db). Если уровень известен уже на
            входе Pluto — укажите --atten-db 0.

Результаты: CSV-файл calib_<время>.csv + сводка на экране.
"""
import argparse
import csv
import sys
import time

import numpy as np

TONE_OFFSET = 0.5e6   # тон на freq, LO уводим на -500 кГц (как в ROTOR-D)


class PlutoCal:
    """Тот же метод измерения, что в ROTOR-D (hardware.Pluto)."""

    def __init__(self, uri, freq, span=2e6, n=8192, gain=30):
        import adi  # pyadi-iio
        self._s = adi.ad9361(uri=uri)
        self.n = n
        self.span = span
        self._tone_f = None
        self._lock = None  # скрипт однопоточный
        s = self._s
        s.rx_enabled_channels = [0]
        s.rx_buffer_size = n
        s.sample_rate = int(span)
        s.rx_rf_bandwidth = int(span)
        s.gain_control_mode_chan0 = "manual"
        s.rx_hardwaregain_chan0 = gain
        self.set_freq(freq)
        self._win = np.hanning(n)
        self._cg = self._win.sum()
        self._f = np.fft.fftshift(np.fft.fftfreq(n, 1 / span))

    # ------------------------------------------------------------------
    def set_freq(self, freq):
        self.freq = freq
        self._tone_f = None
        self._s.rx_lo = int(freq - TONE_OFFSET)

    def set_gain(self, gain):
        self._s.rx_hardwaregain_chan0 = gain

    def close(self):
        try:
            self._s.rx_destroy_buffer()
        except Exception:
            pass
        del self._s

    # ------------------------------------------------------------------
    def _rx(self, tries=4):
        last = None
        for k in range(tries):
            try:
                x = np.asarray(self._s.rx()).ravel()
                if x.size == self.n:
                    return x
                last = RuntimeError(f"buffer {x.size} != {self.n}")
            except Exception as e:
                last = e
            time.sleep(0.15 * (k + 1))
        raise last

    def _psd(self, avg):
        acc = np.zeros(self.n)
        for _ in range(avg):
            x = self._rx()
            acc += (np.abs(np.fft.fftshift(np.fft.fft(x * self._win)))
                    / self._cg) ** 2
        return acc / avg

    def power_dbfs(self, avg=16, search=50e3, nb=3):
        """Мощность тона (dBFS) с отслеживанием его позиции."""
        P = self._psd(avg)
        if self._tone_f is None:
            cand = np.arange(self.n)
        else:
            cand = np.flatnonzero(np.abs(self._f - self._tone_f) < search)
            if cand.size == 0:
                cand = np.arange(self.n)
        k = int(cand[np.argmax(P[cand])])
        self._tone_f = float(self._f[k])
        lo, hi = max(0, k - nb), min(self.n, k + nb + 1)
        m = np.ones(self.n, bool)
        m[lo:hi] = False
        nd = float(np.median(P[m]))
        sig = float(P[lo:hi].sum() - nd * (hi - lo))
        return 10 * np.log10(max(sig, 1e-30))

    def peak_dbfs(self, avg=8):
        P = self._psd(avg)
        k = int(np.argmax(P))
        return float(self.freq + self._f[k]), float(10 * np.log10(max(P[k], 1e-30)))

    def noise_dbfs(self, avg=16):
        """Медианный шумовой пол (dBFS/бин) при текущем gain."""
        P = self._psd(avg)
        return float(10 * np.log10(max(np.median(P), 1e-30)))


# ---------------------------------------------------------------------------
def line(tag=""):
    print("-" * 64)


def main():
    ap = argparse.ArgumentParser(description="Калибровка Pluto+ генератором")
    ap.add_argument("--uri", default="ip:192.168.2.14")
    ap.add_argument("--freq", type=float, default=2350.5e6, help="частота тона, Гц")
    ap.add_argument("--gen-dbm", type=float, required=True, help="уровень генератора, dBm")
    ap.add_argument("--atten-db", type=float, default=0.0,
                    help="потери тракта генератор->Pluto, dB (P_in = gen - atten)")
    ap.add_argument("--gain", type=float, default=30.0, help="gain для процедур 2 и 3")
    ap.add_argument("--avg", type=int, default=16)
    ap.add_argument("--gains", default="0,10,20,30,40,50,60,70",
                    help="список gain для процедуры 1")
    ap.add_argument("--powers", default="-70,-60,-50,-40,-30,-20",
                    help="список уровней на ВХОДЕ Pluto для процедуры 2, dBm")
    ap.add_argument("--freqs", default="2300e6,2320e6,2340e6,2350.5e6,2360e6,2380e6,2400e6",
                    help="список частот для процедуры 3, Гц")
    ap.add_argument("--skip", default="", help="какие процедуры пропустить: 1,2,3")
    args = ap.parse_args()

    p_in_cal = args.gen_dbm - args.atten_db
    skip = {int(x) for x in args.skip.split(",") if x.strip()}

    print(f"Подключение к Pluto+ {args.uri} …")
    try:
        rx = PlutoCal(args.uri, freq=args.freq, gain=args.gain)
    except Exception as e:
        sys.exit(f"Не удалось подключиться: {e}")
    print(f"OK. Частота тона {args.freq/1e6:.1f} МГц, "
          f"P_in(калибр.) = {p_in_cal:.1f} dBm\n")

    out = time.strftime("calib_%Y-%m-%d_%H-%M-%S.csv")
    rows = []

    # ---------------- Процедура 1: разбор по gain --------------------------
    gain_rows = []
    if 1 not in skip:
        line()
        print("ПРОЦЕДУРА 1: пик dBFS при P_in = const, разбор по gain")
        print(f"  Установите генератор: {args.freq/1e6:.1f} МГц, "
              f"уровень на входе Pluto = {p_in_cal:.1f} dBm")
        print("  Генератор включён? Жмите Enter.")
        input()
        print(f"  {'gain':>6} {'пик, dBFS':>12} {'шум, dBFS/бин':>16}")
        prev = None
        for g in [float(x) for x in args.gains.split(",")]:
            rx.set_gain(g)
            time.sleep(0.3)
            peak_hz, peak = rx.peak_dbfs(avg=args.avg)
            noise = rx.noise_dbfs(avg=args.avg)
            delta = f"{peak - prev:+.1f}" if prev is not None else "  ---"
            warn = "  <-- КЛИППИНГ/насыщение" if peak > -1.0 else ""
            print(f"  {g:>6.0f} {peak:>12.1f} {noise:>16.1f}   Δ={delta}{warn}")
            gain_rows.append((g, peak, noise, peak - noise))
            prev = peak
        rows += [("gain", g, p, ns, snr) for g, p, ns, snr in gain_rows]

        # рекомендация
        lin = [r for r in gain_rows if r[1] <= -10.0]
        if lin:
            rec = max(lin, key=lambda r: r[0])
            print(f"\n  Рекомендация: рабочий gain ≈ {rec[0]:.0f} "
                  f"(пик {rec[1]:.1f} dBFS, запас {abs(rec[1]):.0f} dB до перегруза)")
        else:
            print("\n  ВНИМАНИЕ: даже минимальный gain даёт пик выше -10 dBFS — "
                  "сигнал слишком сильный, добавьте аттенюацию!")

    # ---------------- Процедура 2: линейность по мощности -------------------
    if 2 not in skip:
        line()
        print(f"ПРОЦЕДУРА 2: линейность при gain = {args.gain:.0f} dB")
        print("  Меняйте уровень генератора по списку (уровни на ВХОДЕ Pluto):")
        print("  " + ", ".join(f"{float(x):.0f} dBm" for x in args.powers.split(",")))
        print("  Жмите Enter.")
        input()
        print(f"  {'P_in, dBm':>10} {'пик, dBFS':>12} {'Δ dBFS/10dB':>14}")
        prev = None
        for p in [float(x) for x in args.powers.split(",")]:
            input(f"  Установите {p:.0f} dBm на входе Pluto и нажмите Enter…")
            peak_hz, peak = rx.peak_dbfs(avg=args.avg)
            d = f"{peak - prev:+.1f}" if prev is not None else "  ---"
            mark = ""
            if prev is not None and abs((peak - prev) - 10.0) > 1.0:
                mark = "  <-- НЕЛИНЕЙНО (перегруз или порог видимости)"
            print(f"  {p:>10.0f} {peak:>12.1f} {d:>14}{mark}")
            rows.append(("power", args.gain, p, peak, ""))
            prev = peak

    # ---------------- Процедура 3: частотный отклик ------------------------
    if 3 not in skip:
        line()
        print(f"ПРОЦЕДУРА 3: частотный отклик при gain = {args.gain:.0f} dB, "
              f"P_in = const")
        print("  Генератор: уровень не менять, частота меняется по списку:")
        print("  " + ", ".join(f"{float(x)/1e6:.1f}" for x in args.freqs.split(",")))
        print("  Жмите Enter.")
        input()
        print(f"  {'f, МГц':>10} {'пик, dBFS':>12}")
        base = None
        for fq in [float(x) for x in args.freqs.split(",")]:
            input(f"  Установите {fq/1e6:.1f} МГц и нажмите Enter…")
            rx.set_freq(fq)
            time.sleep(0.3)
            peak_hz, peak = rx.peak_dbfs(avg=args.avg)
            if base is None:
                base = peak
            print(f"  {fq/1e6:>10.1f} {peak:>12.1f}   отклик {peak - base:+.1f} дБ")
            rows.append(("freq", fq, peak, peak - base, ""))

    # ---------------- Сохранение --------------------------------------------
    rx.close()
    with open(out, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["section", "x1", "x2", "y", "extra"])
        for r in rows:
            w.writerow(r)
    line()
    print(f"Готово. Таблицы сохранены в {out}")


if __name__ == "__main__":
    main()
