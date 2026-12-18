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
import sys, types, tkinter as tk
sys.path.insert(0, "/mnt/agents/output/caltest")

# stub adi до импорта hardware
import numpy as np
adi = types.ModuleType("adi")
class _S:
    def __init__(self, uri=None): pass
    def __setattr__(self, k, v): object.__setattr__(self, k, v)
    def rx(self):
        n = getattr(self, "rx_buffer_size", 8192)
        return (np.random.normal(0, 1, n) + 1j*np.random.normal(0, 1, n))
class ad9361(_S): pass
adi.ad9361 = ad9361
sys.modules["adi"] = adi

import hardware
hw = hardware.Pluto("ip:mock", freq=2.3505e9, span=2e6, gain=30, n=8192)
print("gain attr:", hw.gain)
hw.set_gain(45); print("after set_gain:", hw.gain)
print("noise_dbfs:", round(hw.noise_dbfs(avg=2), 1))
print("peak_dbfs:", [round(v,1) for v in hw.peak_dbfs(avg=2)])
mp = hardware.MockPluto()
print("mock gain:", mp.gain, "mock noise:", mp.noise_dbfs())

# проверка окна калибровки на mock-бэкенде
import calibration
class FakeSpectrum:
    def stop_scan(self): pass
    b_start = None
class FakeApp:
    backend = mp
    spectrum_tab = FakeSpectrum()
    root = None
try:
    root = tk.Tk()
    FakeApp.root = root
    cal = calibration.CalibrationWindow(FakeApp())
    # имитация авто-прогона шума
    cal._gains = [0, 10]
    cal._thread = None
    import threading
    cal._auto_thread("noise")
    rows = [cal.tree.item(i, "values") for i in cal.tree.get_children()]
    print("rows:", rows)
    cal.destroy()
    print("OK")
except tk.TclError as e:
    print("no display, skipped GUI test:", e)
