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
import json
import os
import time

DIR = os.path.expanduser("~/.rotor_d")
RESULTS = os.path.join(DIR, "results.json")
SETTINGS = os.path.join(DIR, "settings.json")

DEFAULT_SETTINGS = {
    "freq_mhz": 2400.0,
    "gen_dbm": 10.0,
    "step_deg": 3.0,
    "gain_db": 30.0,
    "uri": "ip:192.168.2.14",
}


def _read_json(path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except Exception:
        return default


def _write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def load_settings():
    s = dict(DEFAULT_SETTINGS)
    s.update(_read_json(SETTINGS, {}))
    return s


def save_settings(s):
    _write_json(SETTINGS, s)


def load_results():
    rs = _read_json(RESULTS, [])
    return rs if isinstance(rs, list) else []


def save_results(rs):
    _write_json(RESULTS, rs)


def add_scan(scan):
    rs = load_results()
    scan["id"] = int(time.time() * 1000)
    rs.append(scan)
    save_results(rs)
    return scan["id"]


def delete_scan(scan_id):
    rs = [r for r in load_results() if r.get("id") != scan_id]
    save_results(rs)


def export_csv(scan, path):
    with open(path, "w") as f:
        f.write("angle_deg,p_dbm,norm_db\n")
        for row in scan["points"]:
            f.write(f"{row[0]},{row[1]:.3f},{row[2]:.3f}\n")
