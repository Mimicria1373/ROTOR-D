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
import time

SETTLE = 0.15   # пауза успокоения платформы после хода серво, с


def run_scan(servo, measure, step=1.0, on_point=None, should_stop=None):
    """Полный прогон.

    servo      — объект с move_cal(angle_deg)
    measure    — функция без аргументов, возвращает p_dbfs
    on_point   — callback(angle, p_dbfs, index, total)
    should_stop— threading.Event для отмены

    Возвращает (points, ref_mid), где points — список (angle, p_dbfs) по ходу
    прогона (точка 0° встречается один раз, ±180° — дважды).
    """
    n = int(round(180 / step))
    total = 1 + 2 * n
    points = []

    def emit(ang):
        p = measure()
        points.append((ang, p))
        if on_point:
            on_point(ang, p, len(points), total)

    emit(0.0)
    for i in range(1, n + 1):
        if should_stop is not None and should_stop.is_set():
            break
        servo.move_cal(-i * step)
        time.sleep(SETTLE)
        emit(-i * step)

    servo.move_cal(0.0)
    ref_mid = measure()

    for i in range(1, n + 1):
        if should_stop is not None and should_stop.is_set():
            break
        servo.move_cal(i * step)
        time.sleep(SETTLE)
        emit(i * step)

    servo.move_cal(0.0)  # платформа всегда возвращается в ноль
    return points, ref_mid


def merge_directions(points):
    """Усреднение ±180° в одно направление -> (angles_signed, p_dbfs) по возрастанию угла."""
    import numpy as np
    bydir = {}
    for ang, p in points:
        d = int(round(ang)) % 360
        bydir.setdefault(d, []).append(p)
    dirs = sorted(bydir)
    P = np.array([float(np.mean(bydir[d])) for d in dirs])
    signed = np.array([((d + 180) % 360) - 180 for d in dirs], dtype=float)
    order = np.argsort(signed)
    return signed[order], P[order]


def hpbw_db(norm, step, level=-3.0):
    """Ширина ДН по уровню level дБ с заворотом через границу."""
    import numpy as np
    k = int(np.argmax(norm))
    n = len(norm)
    w = 1
    i = k - 1
    while norm[i % n] >= level and w < n:
        w += 1
        i -= 1
    i = k + 1
    while norm[i % n] >= level and w < n:
        w += 1
        i += 1
    return w * step
