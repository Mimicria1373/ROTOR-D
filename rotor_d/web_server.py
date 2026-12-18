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
import asyncio
import json
import queue
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

import numpy as np

from . import storage
from .hardware import dbfs_to_dbm, level_dbm
from .scan_logic import hpbw_db, run_scan
from .web_ui import INDEX_HTML

NOISE_AVG = 16
SRC_AVG = 16
SCAN_AVG = 32
SPEC_DECIM = 16          # 8192 бина -> 512 точек для сети
SPEC_FPS = 6


class _WSClient:
    """Очередь исходящих сообщений одного WS-подключения (потокобезопасна)."""
    def __init__(self, ws):
        self.ws = ws
        self.q = asyncio.Queue()
        self.want_spectrum = False

    def send(self, msg):
        self.q.put_nowait(msg)


class WebServer:
    def __init__(self, app, port=8080):
        self.app = app
        self.port = port
        self.clients = set()          # _WSClient
        self._clients_lock = threading.Lock()
        self._loop = None

        self._spec_thread = None
        self._spec_lock = threading.Lock()
        self._spec_wanters = 0

        self._scan_thread = None
        self._scan_stop = threading.Event()
        self._scan_continue = threading.Event()
        self.scan_state = "idle"      # idle|noise|wait_source|ready|running
        self.noise_dbfs = None
        self.src_dbfs = None

    # ------------------------------------------------------------------
    # запуск/останов
    # ------------------------------------------------------------------
    def start(self):
        threading.Thread(target=self._http_run, daemon=True).start()
        threading.Thread(target=self._ws_run, daemon=True).start()

    def _http_run(self):
        srv = self
        app = self.app

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):      # тишина в консоли
                pass

            def _json(self, obj, code=200):
                body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                u = urlparse(self.path)
                if u.path in ("/", "/index.html"):
                    body = INDEX_HTML.encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type",
                                     "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                elif u.path == "/api/state":
                    s = app.settings
                    pos = None
                    try:
                        pos = app.servo.read() if app.servo else None
                    except Exception:
                        pass
                    try:
                        hw_text = app.hw_status.cget("text")
                    except Exception:
                        hw_text = ""
                    self._json({
                        "connected": app.backend is not None,
                        "hw_status": hw_text,
                        "settings": s,
                        "servo_pos": pos,
                        "web_clients": srv.client_count(),
                        "scan_state": srv.scan_state,
                    })
                elif u.path == "/api/scans":
                    self._json(storage.load_results())
                elif u.path == "/api/export":
                    sid = int(parse_qs(u.query).get("id", [0])[0])
                    scan = next((r for r in storage.load_results()
                                 if r.get("id") == sid), None)
                    if not scan:
                        self._json({"error": "not found"}, 404)
                        return
                    body = ("angle_deg,p_dbm,norm_db\n" + "".join(
                        f"{r[0]},{r[1]:.3f},{r[2]:.3f}\n"
                        for r in scan["points"])).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "text/csv; charset=utf-8")
                    self.send_header("Content-Disposition",
                                     f'attachment; filename="scan_{sid}.csv"')
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self._json({"error": "not found"}, 404)

            def do_POST(self):
                u = urlparse(self.path)
                try:
                    n = int(self.headers.get("Content-Length", 0))
                    data = json.loads(self.rfile.read(n) or b"{}")
                except Exception:
                    self._json({"error": "bad json"}, 400)
                    return
                if u.path == "/api/settings":
                    ok, err = srv.update_settings(data)
                    self._json({"ok": ok, "error": err}, 200 if ok else 400)
                elif u.path == "/api/servo":
                    delta = float(data.get("delta", 0))
                    if data.get("zero"):
                        srv.servo_to(0.0)
                    elif delta:
                        srv.servo_step(delta)
                    self._json({"ok": True})
                else:
                    self._json({"error": "not found"}, 404)

        try:
            httpd = ThreadingHTTPServer(("0.0.0.0", self.port), Handler)
            httpd.daemon_threads = True
            httpd.serve_forever()
        except OSError as e:
            app.on_web_event({"type": "server_error",
                              "text": f"Веб-сервер: {e}"})

    def _ws_run(self):
        try:
            import websockets
        except Exception as e:      # noqa: BLE001 — старые версии падают
            import traceback
            traceback.print_exc()
            self.app.on_web_event({
                "type": "server_error",
                "text": f"websockets не загрузился ({type(e).__name__}: {e}). "
                        "Нужна версия >= 8: pip install -U websockets"})
            return
        print(f"websockets версии {getattr(websockets, '__version__', '?')}")
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)

        async def _serve():
            await websockets.serve(self._ws_handler, "0.0.0.0",
                                   self.port + 1)
        try:
            self._loop.run_until_complete(_serve())
            self._loop.run_forever()
        except Exception as e:      # noqa: BLE001
            import traceback
            traceback.print_exc()
            self.app.on_web_event({
                "type": "server_error",
                "text": f"WS-сервер: {type(e).__name__}: {e}. "
                        "Обновите websockets: pip install -U websockets"})

    # ------------------------------------------------------------------
    # WebSocket
    # ------------------------------------------------------------------
    async def _ws_handler(self, ws, *args):
        # старые версии websockets (<8) передают второй аргумент path
        client = _WSClient(ws)
        with self._clients_lock:
            self.clients.add(client)
        try:
            await ws.send(json.dumps({"type": "hello",
                                      "scan_state": self.scan_state}))

            async def sender():
                while True:
                    msg = await client.q.get()
                    await ws.send(json.dumps(msg, ensure_ascii=False))

            send_task = asyncio.ensure_future(sender())
            try:
                # совместимость со старыми websockets: recv()-цикл
                # (async-итератор появился только в websockets 8)
                while True:
                    raw = await ws.recv()
                    try:
                        msg = json.loads(raw)
                    except ValueError:
                        continue
                    self._on_client_msg(client, msg)
            finally:
                send_task.cancel()
        except Exception:
            pass
        finally:
            with self._clients_lock:
                self.clients.discard(client)
            self._update_spectrum_wanters()

    def _on_client_msg(self, client, msg):
        cmd = msg.get("cmd")
        if cmd == "spectrum":
            client.want_spectrum = bool(msg.get("on"))
            self._update_spectrum_wanters()
        elif cmd == "servo":
            if msg.get("zero"):
                self.servo_to(0.0)
            else:
                self.servo_step(float(msg.get("delta", 0)))
        elif cmd == "scan_start":
            self.scan_start()
        elif cmd == "scan_continue":
            self._scan_continue.set()
        elif cmd == "scan_run":
            self._scan_continue.set()      # подтверждение ready -> запуск
        elif cmd == "scan_stop":
            self._scan_stop.set()
        elif cmd == "settings":
            self.update_settings(msg.get("values", {}))

    # ------------------------------------------------------------------
    # рассылка
    # ------------------------------------------------------------------
    def broadcast(self, msg):
        with self._clients_lock:
            clients = list(self.clients)
        loop = self._loop
        for c in clients:
            if loop is not None and loop.is_running():
                # put_nowait из чужого потока не будит ожидающий get —
                # пробуждение только через call_soon_threadsafe
                loop.call_soon_threadsafe(c.q.put_nowait, msg)
            else:
                c.q.put_nowait(msg)

    def client_count(self):
        with self._clients_lock:
            return len(self.clients)

    def _update_spectrum_wanters(self):
        with self._clients_lock:
            n = sum(1 for c in self.clients if c.want_spectrum)
        with self._spec_lock:
            need = n > 0
            running = self._spec_thread is not None
        if need and not running:
            t = threading.Thread(target=self._spectrum_loop, daemon=True)
            with self._spec_lock:
                self._spec_thread = t
            t.start()
        elif not need and running:
            # поток сам завершится после текущей итерации
            pass

    # ------------------------------------------------------------------
    # спектр
    # ------------------------------------------------------------------
    def _spectrum_loop(self):
        be = self.app.backend
        while True:
            with self._clients_lock:
                any_want = any(c.want_spectrum for c in self.clients)
            if not any_want or be is not self.app.backend:
                break
            try:
                f, db = be.spectrum(avg=4)
                fd = f[::SPEC_DECIM]
                dd = db[::SPEC_DECIM]
                self.broadcast({"type": "spectrum",
                                "f0": float(fd[0]),
                                "df": float(fd[1] - fd[0]),
                                "data": [round(float(v), 2) for v in dd]})
            except Exception as e:
                self.broadcast({"type": "error", "text": f"Спектр: {e}"})
                break
            time.sleep(1.0 / SPEC_FPS)
        with self._spec_lock:
            self._spec_thread = None

    # ------------------------------------------------------------------
    # серво
    # ------------------------------------------------------------------
    def servo_step(self, delta):
        servo = self.app.servo
        if not servo:
            self.broadcast({"type": "error", "text": "Серво не подключена"})
            return
        try:
            target = servo.read() + delta
            threading.Thread(target=self._servo_move, args=(target,),
                             daemon=True).start()
        except Exception as e:
            self.broadcast({"type": "error", "text": f"Серво: {e}"})

    def servo_to(self, target):
        servo = self.app.servo
        if not servo:
            return
        threading.Thread(target=self._servo_move, args=(float(target),),
                         daemon=True).start()

    def _servo_move(self, target):
        try:
            self.app.servo.move_cal(target)
            pos = self.app.servo.read()
            self.broadcast({"type": "servo", "pos": float(pos)})
        except Exception as e:
            self.broadcast({"type": "error", "text": f"Серво: {e}"})

    # ------------------------------------------------------------------
    # настройки
    # ------------------------------------------------------------------
    def update_settings(self, values):
        s = self.app.settings
        try:
            if "freq_mhz" in values:
                s["freq_mhz"] = float(values["freq_mhz"])
            if "gen_dbm" in values:
                s["gen_dbm"] = float(values["gen_dbm"])
            if "step_deg" in values:
                st = float(values["step_deg"])
                if st <= 0 or st > 90:
                    return False, "Шаг поворота должен быть в (0, 90]"
                s["step_deg"] = st
            if "gain_db" in values:
                s["gain_db"] = float(values["gain_db"])
            if "uri" in values:
                s["uri"] = str(values["uri"])
        except (TypeError, ValueError):
            return False, "Неверные значения настроек"
        storage.save_settings(s)
        try:
            if self.app.backend:
                self.app.backend.set_freq(s["freq_mhz"] * 1e6)
                self.app.backend.set_gain(s["gain_db"])
        except Exception as e:
            return False, f"Pluto+: {e}"
        self.app.on_web_event({"type": "settings_changed", "settings": dict(s)})
        self.broadcast({"type": "settings", "settings": dict(s)})
        return True, ""

    # ------------------------------------------------------------------
    # сканирование (зеркало ScanWizard, управляется командами WS)
    # ------------------------------------------------------------------
    def scan_start(self):
        if self._scan_thread and self._scan_thread.is_alive():
            self.broadcast({"type": "error", "text": "Сканирование уже идёт"})
            return
        if not self.app.backend or not self.app.servo:
            self.broadcast({"type": "error", "text": "Pluto+/серво не подключены"})
            return
        self._scan_stop.clear()
        self._scan_continue.clear()
        self.scan_state = "noise"
        self.app.on_web_event({"type": "web_scan_started"})
        self._scan_thread = threading.Thread(target=self._scan_worker, daemon=True)
        self._scan_thread.start()

    def _scan_worker(self):
        be, app = self.app.backend, self.app
        s = app.settings
        gen = s["gen_dbm"]
        try:
            # --- этап 1: шум ---
            self.broadcast({"type": "stage", "stage": "noise",
                            "text": "Шаг 1/3 — измерение шума. "
                                    "Выключите генератор и не двигайте платформу."})
            time.sleep(2.0)   # пауза, чтобы пользователь выключил генератор
            self.noise_dbfs = be.power_dbfs(avg=NOISE_AVG)
            self.scan_state = "wait_source"
            self.broadcast({"type": "stage", "stage": "noise_done",
                            "noise_dbfs": round(self.noise_dbfs, 2),
                            "text": "Шаг 2/3 — включите генератор. "
                                    "Антенна на источник, платформа в 0°. "
                                    "Нажмите «Источник включён»."})
            self._scan_continue.wait()
            self._scan_continue.clear()
            if self._scan_stop.is_set():
                raise RuntimeError("Прервано пользователем")
            self.src_dbfs = be.power_dbfs(avg=SRC_AVG)
            margin = self.src_dbfs - self.noise_dbfs
            try:
                tone_hz, tone_dbfs = be.peak_dbfs(avg=8)
                tone_txt = (f"Сильнейший сигнал: {tone_hz/1e6:.4f} МГц "
                            f"({tone_dbfs:.1f} dBFS)")
            except Exception:
                tone_txt = ""
            warn = ("\nСИГНАЛ НЕ ОБНАРУЖЕН!" if margin < 3 else
                    "\nВНИМАНИЕ: запас < 10 дБ — результат будет ненадёжным."
                    if margin < 10 else "")
            self.scan_state = "ready"
            self.broadcast({"type": "stage", "stage": "ready",
                            "margin": round(margin, 2),
                            "text": f"Шаг 3/3 — готово. Запас над шумом: "
                                    f"{margin:.1f} дБ.\n{tone_txt}{warn}\n"
                                    f"Нажмите «Запуск прогона»."})
            self._scan_continue.wait()
            self._scan_continue.clear()
            if self._scan_stop.is_set():
                raise RuntimeError("Прервано пользователем")

            # --- этап 3: прогон ---
            self.scan_state = "running"
            self.broadcast({"type": "stage", "stage": "running", "text": "Сканирование…"})
            step = s["step_deg"]

            def measure():
                for _ in range(3):
                    p = be.power_dbfs(avg=SCAN_AVG)
                    if self.noise_dbfs is None or p > self.noise_dbfs - 3:
                        return p
                    time.sleep(0.2)
                return p

            def on_point(ang, p_dbfs, idx, total):
                dbm = dbfs_to_dbm(p_dbfs, self.noise_dbfs, self.src_dbfs, gen)
                self.broadcast({"type": "point", "angle": ang, "dbm": dbm,
                                "dbfs": p_dbfs, "idx": idx, "total": total})
                if self._scan_stop.is_set():
                    raise RuntimeError("Прервано пользователем")

            points, ref_mid = run_scan(app.servo, measure, step=step,
                                       on_point=on_point,
                                       should_stop=self._scan_stop)
            if self._scan_stop.is_set():
                raise RuntimeError("Прервано пользователем")

            dbm = np.array([dbfs_to_dbm(p, self.noise_dbfs, self.src_dbfs, gen)
                            for _, p in points])
            ang_all = np.array([a for a, _ in points])
            pairs = {}
            for a, v in zip(ang_all, dbm):
                d = int(round(a)) % 360
                pairs.setdefault(d, []).append(v)
            dirs = sorted(pairs)
            Pdbm = np.array([np.mean(pairs[d]) for d in dirs])
            signed = np.array([((d + 180) % 360) - 180 for d in dirs],
                              dtype=float)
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
                gain_db=s["gain_db"],
                noise_dbm=float(level_dbm(self.noise_dbfs, self.src_dbfs, gen)),
                points=[[float(a), float(v), float(n)] for a, v, n
                        in zip(signed, Pdbm, norm)],
                meta=dict(hpbw_deg=float(bw), fb_db=fb,
                          peak_dir=int(signed[k]),
                          ref_mid_dbfs=float(ref_mid)),
            )
            scan_id = storage.add_scan(scan)
            self.app.on_web_event({"type": "web_scan_done", "id": scan_id})
            self.broadcast({"type": "scan_done", "scan": scan, "id": scan_id})
            self.scan_state = "idle"
        except Exception as e:  # noqa: BLE001
            self.scan_state = "idle"
            try:
                app.servo.move_cal(0.0)
            except Exception:
                pass
            self.app.on_web_event({"type": "web_scan_finished"})
            self.broadcast({"type": "scan_error", "text": str(e)})
