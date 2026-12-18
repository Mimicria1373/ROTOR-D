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
import os
import threading
import time

import numpy as np

DUTY = "/sys/class/pwm/pwmchip0/pwm2/duty_cycle"
GEAR = 0.75                    # ° серво на 1° выходной оси
NS_PER_SERVO_DEG = 2_000_000 / 270.0
CENTER_NS = 1_500_000
NS_MIN, NS_MAX = 500_000, 2_500_000
OUT_MAX = 180.0
TONE_OFFSET = 0.5e6            # тон уводим от DC/LO-leakage


class HardwareError(Exception):
    pass


# ---------------------------------------------------------------------------
# Серво
# ---------------------------------------------------------------------------
def wait_for_pwm(path=DUTY, timeout=90):
    t0 = time.time()
    while not (os.path.exists(path) and os.access(path, os.W_OK)):
        if time.time() - t0 > timeout:
            return False
        time.sleep(0.5)
    return True


class Servo:
    def __init__(self, duty_path=DUTY, dwell=0.35, backlash=4.0, wait=True):
        self.duty_path = duty_path
        self.dwell = dwell
        self.backlash = backlash
        if wait and not wait_for_pwm(duty_path):
            raise HardwareError(f"Канал ШИМ не появился за 90 с: {duty_path}")

    @staticmethod
    def _ns(out_deg):
        out_deg = max(-OUT_MAX, min(OUT_MAX, out_deg))
        return max(NS_MIN, min(NS_MAX,
                    CENTER_NS + round(out_deg * GEAR * NS_PER_SERVO_DEG)))

    def read(self):
        with open(self.duty_path) as f:
            ns = int(f.read())
        return (ns - CENTER_NS) / (GEAR * NS_PER_SERVO_DEG)

    def _write(self, out_deg):
        with open(self.duty_path, "w") as f:
            f.write(str(self._ns(out_deg)))

    def move(self, out_deg, settle=None):
        cur = self.read()
        n = max(1, int(abs(out_deg - cur) / 2.0))
        for i in range(1, n + 1):
            self._write(cur + (out_deg - cur) * i / n)
            time.sleep(0.02)
        time.sleep(self.dwell if settle is None else settle)

    def move_cal(self, out_deg):
        pre = max(-OUT_MAX, min(OUT_MAX, out_deg - self.backlash))
        if abs(pre - out_deg) > 0.1:
            self.move(pre, settle=0.12)
        self.move(out_deg)


class MockServo:
    """Тот же интерфейс без железа — для тестов логики."""

    def __init__(self, *a, **k):
        self.pos = 0.0

    def read(self):
        return self.pos

    def move(self, out_deg, settle=None):
        self.pos = out_deg
        time.sleep(0.001)

    def move_cal(self, out_deg):
        self.move(out_deg)


# ---------------------------------------------------------------------------
# Pluto+ (AD9361)
# ---------------------------------------------------------------------------
class Pluto:
    def __init__(self, uri, freq=2.4e9, span=2e6, gain=30, n=8192):
        try:
            import adi
        except ImportError:
            raise HardwareError("pyadi-iio не установлен: pip install pyadi-iio")
        try:
            s = adi.ad9361(uri=uri)
        except Exception as e:
            raise HardwareError(f"Не удалось подключиться к Pluto+ {uri}: {e}")
        self._s = s
        self._lock = threading.Lock()
        self.n = n
        self.span = span
        self.offset = TONE_OFFSET
        self._tone_f = None   # измеренная позиция тона, Гц относительно freq
        s.rx_enabled_channels = [0]
        s.rx_buffer_size = n   # rx() должен возвращать ровно n отсчётов
        s.sample_rate = int(span)
        s.rx_rf_bandwidth = int(span)
        s.gain_control_mode_chan0 = "manual"   # AGC выкл — уровень только от сигнала
        s.rx_hardwaregain_chan0 = gain
        self.gain = gain
        self.set_freq(freq)
        self._win = np.hanning(n)
        self._cg = self._win.sum()
        self._f = np.fft.fftshift(np.fft.fftfreq(n, 1 / span))

    def set_freq(self, freq):
        with self._lock:
            self.freq = freq
            self._tone_f = None      # LO сменился — позицию тона ищем заново
            self._s.rx_lo = int(freq - self.offset)

    def set_gain(self, gain):
        with self._lock:
            self.gain = gain
            self._s.rx_hardwaregain_chan0 = gain

    def _rx(self, tries=4):
        """Чтение буфера с повторами: сеть/iiod иногда отвечают сбоем."""
        last = None
        for k in range(tries):
            try:
                x = np.asarray(self._s.rx()).ravel()
                if x.size == self.n:
                    return x
                last = RuntimeError(
                    f"unexpected buffer size {x.size}, want {self.n}")
            except Exception as e:
                last = e
            time.sleep(0.15 * (k + 1))
        raise last

    def _psd(self, avg):
        acc = np.zeros(self.n)
        with self._lock:
            for _ in range(avg):
                x = self._rx()
                acc += (np.abs(np.fft.fftshift(np.fft.fft(x * self._win)))
                        / self._cg) ** 2
        return acc / avg

    def power_dbfs(self, avg=8, search=50e3, nb=3):
        """Мощность тона: пик ищется в окне ±search вокруг последней известной
        позиции тона (первый раз — по всей полосе), затем позиция уточняется.
        Так тон отслеживается сам, даже если он не ровно на freq - offset."""
        P = self._psd(avg)
        if self._tone_f is None:
            cand = np.arange(self.n)      # первый поиск — по всей полосе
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
        """Самый сильный пик во всей полосе: (abs_hz, dbfs). Для диагностики."""
        P = self._psd(avg)
        k = int(np.argmax(P))
        return float(self.freq + self._f[k]), float(10 * np.log10(max(P[k], 1e-30)))

    def noise_dbfs(self, avg=16):
        """Уровень шумового пола: медиана спектра, дБПС (для калибровки)."""
        P = self._psd(avg)
        return float(10 * np.log10(max(float(np.median(P)), 1e-30)))

    def spectrum(self, avg=4):
        """(f_abs_hz, psd_db) для отображения."""
        P = self._psd(avg)
        return self._f + self.freq, 10 * np.log10(np.maximum(P, 1e-30))

    def close(self):
        with self._lock:
            try:
                self._s.rx_destroy_buffer()
            except Exception:
                pass
            del self._s


class MockPluto:
    """Симуляция приёмника: меняйте sim_dbfs как «уровень на входе»."""

    def __init__(self, uri="mock", freq=2.4e9, span=2e6, gain=30, n=32768):
        self.freq = freq
        self.span = span
        self.gain = gain
        self.sim_dbfs = -35.0
        self.floor_dbfs = -95.0
        self._f = np.fft.fftshift(np.fft.fftfreq(n, 1 / span))

    def set_freq(self, freq):
        self.freq = freq

    def set_gain(self, gain):
        self.gain = gain

    def power_dbfs(self, avg=8, search=50e3, nb=3):
        return self.sim_dbfs + np.random.normal(0, 0.05)

    def noise_dbfs(self, avg=16):
        return self.floor_dbfs

    def peak_dbfs(self, avg=8):
        return self.freq + TONE_OFFSET, self.sim_dbfs

    def spectrum(self, avg=4):
        db = np.full_like(self._f, self.floor_dbfs + np.random.normal(0, 0.5))
        k = np.argmin(np.abs(self._f - TONE_OFFSET))
        db[k - 2:k + 3] = self.sim_dbfs + np.random.normal(0, 0.2, 5)
        return self._f + self.freq, db

    def close(self):
        pass


def make_backend(mock, uri, freq, span=2e6, gain=30):
    cls = MockPluto if mock else Pluto
    return cls(uri=uri, freq=freq, span=span, gain=gain)


def make_servo(mock, **kw):
    return MockServo() if mock else Servo(**kw)


# ---------------------------------------------------------------------------
# Калибровка в dBm
# ---------------------------------------------------------------------------
def noise_correct_dbfs(p_dbfs, noise_dbfs):
    """Вычитание шума в линейной мощности.

    Если сигнал ниже шумовой опоры — возвращаем исходное значение
    (вместо провала в -300 dB): это честнее и не портит шкалу."""
    lin = 10 ** (p_dbfs / 10) - 10 ** (noise_dbfs / 10)
    if lin <= 0:
        return p_dbfs
    return 10 * np.log10(lin)


def dbfs_to_dbm(p_dbfs, noise_dbfs, src_dbfs, gen_dbm):
    """dBFS -> dBm: компенсация шума + привязка к известному уровню генератора."""
    return gen_dbm + noise_correct_dbfs(p_dbfs, noise_dbfs) - src_dbfs


def level_dbm(p_dbfs, src_dbfs, gen_dbm):
    """dBm без шумовой компенсации (для отображения уровней шума/источника)."""
    return gen_dbm + p_dbfs - src_dbfs
