# -*- coding: utf-8 -*-
"""Vigía Levichi - arranca, para y vigila las apps Python del VPS desde la web (vigia.levichi.com).

Solo maneja las apps que están en vigia_config.json (en Windows, tareas programadas; en Linux, servicios systemd)
y su puerto.
Desde la web no se puede ejecutar ningún otro comando.
"""
import json, os, socket, subprocess, sys, threading, time, urllib.request
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler

VERSION = "1.1"
DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG = os.path.join(DIR, "vigia_config.json")
ESTADO = os.path.join(DIR, "vigia_estado.json")
LOG = os.path.join(DIR, "vigia_log.txt")
WIN = os.name == "nt"
SIN_VENTANA = 0x08000000 if WIN else 0

CONFIG_INICIAL = {
    "puerto": 8799,
    "vigilar_cada_seg": 60,
    "apps": [
        {"id": "karts", "nombre": "PMG Karts", "tarea": "PMG Karts web", "puerto": 8790,
         "url": "https://karts.levichi.com", "color": "255,80,170"},
        {"id": "iptv", "nombre": "IPTV Levichi", "tarea": "IPTVLevichi", "puerto": 8090,
         "url": "https://iptv.levichi.com", "color": "224,55,63"},
        {"id": "copiador", "nombre": "Copiador Levichi", "tarea": "CopiadorLevichi", "puerto": 8791,
         "url": "https://copiador.levichi.com", "color": "60,207,122"},
    ],
}
if not WIN:   # servidor Linux: las apps son servicios systemd
    CONFIG_INICIAL["apps"] = [
        {"id": "karts", "nombre": "PMG Karts", "servicio": "levichi-karts", "puerto": 8790,
         "url": "https://karts.levichi.com", "color": "255,80,170"},
        {"id": "iptv", "nombre": "IPTV Levichi", "servicio": "levichi-iptv", "puerto": 8090,
         "url": "https://iptv.levichi.com", "color": "224,55,63"},
    ]

bloqueo = threading.Lock()
eventos = []          # últimos sucesos para la web
ocupadas = set()      # apps con una acción en marcha


def ahora():
    return time.strftime("%d/%m %H:%M:%S")


def registrar(texto):
    linea = "%s  %s" % (ahora(), texto)
    eventos.insert(0, linea)
    del eventos[80:]
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(linea + "\n")
        if os.path.getsize(LOG) > 512 * 1024:
            with open(LOG, encoding="utf-8") as f:
                ultimas = f.readlines()[-500:]
            with open(LOG, "w", encoding="utf-8") as f:
                f.writelines(ultimas)
    except OSError:
        pass


def leer_json(ruta, defecto):
    try:
        with open(ruta, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return defecto


def guardar_json(ruta, datos):
    tmp = ruta + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(datos, f, ensure_ascii=False, indent=1)
    os.replace(tmp, ruta)


def cargar_config():
    if not os.path.exists(CONFIG):
        guardar_json(CONFIG, CONFIG_INICIAL)
    return leer_json(CONFIG, CONFIG_INICIAL)


def cargar_estado():
    # por app: mantener (bool) y parada_manual (bool)
    return leer_json(ESTADO, {})


def ajustes_app(estado, app_id):
    a = estado.setdefault(app_id, {})
    a.setdefault("mantener", True)
    a.setdefault("parada_manual", False)
    return a


def ejecutar(args, espera=30):
    try:
        r = subprocess.run(args, capture_output=True, timeout=espera, creationflags=SIN_VENTANA)
        salida = (r.stdout or b"") + (r.stderr or b"")
        for cod in ("utf-8", "cp850", "cp1252"):
            try:
                return r.returncode, salida.decode(cod).strip()
            except UnicodeDecodeError:
                continue
        return r.returncode, salida.decode("utf-8", "replace").strip()
    except Exception as e:  # noqa: BLE001
        return -1, str(e)


def puerto_abierto(puerto):
    try:
        with socket.create_connection(("127.0.0.1", int(puerto)), timeout=1.5):
            return True
    except OSError:
        return False


def netstat():
    if not WIN:
        return ejecutar(["ss", "-ltnpH"], 15)[1]
    return ejecutar(["netstat", "-ano", "-p", "TCP"], 15)[1]


def pids_en_puerto(puerto, txt=None):
    """PIDs que escuchan en el puerto (Windows: netstat -ano)."""
    return pids_de_netstat(netstat() if txt is None else txt, puerto)


def pids_de_netstat(txt, puerto):
    pids = []
    if not WIN:   # ss -ltnpH:  LISTEN 0 5 127.0.0.1:8790 0.0.0.0:* users:(("python3",pid=123,fd=3))
        import re
        for linea in txt.splitlines():
            partes = linea.split()
            if len(partes) >= 4 and partes[3].rsplit(":", 1)[-1] == str(puerto):
                for pid in re.findall(r"pid=(\d+)", linea):
                    if int(pid) not in pids:
                        pids.append(int(pid))
        return pids
    for linea in txt.splitlines():
        partes = linea.split()
        if len(partes) >= 5 and partes[0].upper() == "TCP" and partes[3].upper() in ("LISTENING", "ESCUCHANDO"):
            local = partes[1]
            if local.rsplit(":", 1)[-1] == str(puerto) and partes[4].isdigit() and partes[4] != "0":
                if int(partes[4]) not in pids:
                    pids.append(int(partes[4]))
    return pids


def memoria_mb(pid):
    if not WIN:
        try:
            with open("/proc/%d/status" % pid) as f:
                for linea in f:
                    if linea.startswith("VmRSS:"):
                        return int(linea.split()[1]) // 1024
        except (OSError, ValueError):
            pass
        return None
    cod, txt = ejecutar(["tasklist", "/FI", "PID eq %d" % pid, "/FO", "CSV", "/NH"], 10)
    try:
        campo = txt.splitlines()[0].split('","')[-1]
        return int("".join(c for c in campo if c.isdigit())) // 1024
    except (IndexError, ValueError):
        return None


def info_vps():
    datos = {"version": VERSION, "equipo": socket.gethostname()}
    if WIN:
        try:
            import ctypes

            class MEM(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
            m = MEM()
            m.dwLength = ctypes.sizeof(MEM)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
            datos["ram_pct"] = int(m.dwMemoryLoad)
            datos["ram_total_gb"] = round(m.ullTotalPhys / 1024 ** 3, 1)
            datos["encendido_h"] = round(ctypes.windll.kernel32.GetTickCount64() / 3.6e6, 1)
        except Exception:  # noqa: BLE001
            pass
    else:
        try:
            mem = {}
            with open("/proc/meminfo") as f:
                for linea in f:
                    k, v = linea.split(":", 1)
                    mem[k] = int(v.split()[0])
            total, libre = mem["MemTotal"], mem.get("MemAvailable", mem.get("MemFree", 0))
            datos["ram_pct"] = int(round(100 * (total - libre) / total))
            datos["ram_total_gb"] = round(total / 1024 ** 2, 1)
            with open("/proc/uptime") as f:
                datos["encendido_h"] = round(float(f.read().split()[0]) / 3600, 1)
        except Exception:  # noqa: BLE001
            pass
    return datos


def estado_apps():
    cfg = cargar_config()
    est = cargar_estado()
    lista = []
    tabla = netstat()
    for app in cfg.get("apps", []):
        aj = ajustes_app(est, app["id"])
        activa = puerto_abierto(app["puerto"])
        pids = pids_en_puerto(app["puerto"], tabla) if activa else []
        lista.append({
            "id": app["id"], "nombre": app["nombre"], "puerto": app["puerto"], "url": app.get("url", ""),
            "color": app.get("color", "255,170,60"), "tarea": app.get("tarea") or app.get("servicio", ""),
            "activa": activa, "pids": pids, "ram_mb": memoria_mb(pids[0]) if pids else None,
            "mantener": aj["mantener"], "parada_manual": aj["parada_manual"],
            "ocupada": app["id"] in ocupadas,
        })
    return lista


def buscar_app(app_id):
    for app in cargar_config().get("apps", []):
        if app["id"] == app_id:
            return app
    return None


def iniciar(app, motivo="desde la web"):
    if puerto_abierto(app["puerto"]):
        return True, "%s ya estaba en marcha" % app["nombre"]
    if not WIN and app.get("servicio"):
        cod, txt = ejecutar(["systemctl", "start", app["servicio"]])
        if cod != 0:
            registrar("No se pudo iniciar %s: %s" % (app["nombre"], txt))
            return False, "No se pudo iniciar el servicio «%s»: %s" % (app["servicio"], txt)
    elif WIN and app.get("tarea"):
        cod, txt = ejecutar(["schtasks", "/Run", "/TN", app["tarea"]])
        if cod != 0:
            registrar("No se pudo iniciar %s: %s" % (app["nombre"], txt))
            return False, "Windows no pudo iniciar la tarea «%s»: %s" % (app["tarea"], txt)
    elif app.get("comando"):
        subprocess.Popen(app["comando"], cwd=app.get("carpeta") or None, shell=True, creationflags=SIN_VENTANA)
    else:
        return False, "Esta app no tiene tarea ni servicio configurado"
    for _ in range(40):
        time.sleep(0.5)
        if puerto_abierto(app["puerto"]):
            registrar("%s iniciada (%s)" % (app["nombre"], motivo))
            return True, "%s en marcha" % app["nombre"]
    registrar("%s: se lanzó la tarea pero no responde en el puerto %s" % (app["nombre"], app["puerto"]))
    return False, "Se lanzó, pero %s todavía no responde en el puerto %s" % (app["nombre"], app["puerto"])


def parar(app, motivo="desde la web"):
    if not WIN and app.get("servicio"):
        ejecutar(["systemctl", "stop", app["servicio"]], 30)
    elif WIN and app.get("tarea"):
        ejecutar(["schtasks", "/End", "/TN", app["tarea"]], 20)
    if WIN:
        for pid in pids_en_puerto(app["puerto"]):
            if pid != os.getpid():
                ejecutar(["taskkill", "/PID", str(pid), "/T", "/F"], 20)
    for _ in range(20):
        if not puerto_abierto(app["puerto"]):
            registrar("%s parada (%s)" % (app["nombre"], motivo))
            return True, "%s parada" % app["nombre"]
        time.sleep(0.5)
    registrar("%s: no se pudo parar del todo" % app["nombre"])
    return False, "%s sigue respondiendo en el puerto %s" % (app["nombre"], app["puerto"])


def accion(app_id, que):
    app = buscar_app(app_id)
    if not app:
        return 404, {"ok": False, "error": "App desconocida"}
    if app_id in ocupadas:
        return 409, {"ok": False, "error": "Ya hay una acción en marcha con %s" % app["nombre"]}
    ocupadas.add(app_id)
    try:
        est = cargar_estado()
        aj = ajustes_app(est, app_id)
        if que == "iniciar":
            aj["parada_manual"] = False
            guardar_json(ESTADO, est)
            ok, msg = iniciar(app)
        elif que == "parar":
            aj["parada_manual"] = True   # que el vigilante no la vuelva a encender
            guardar_json(ESTADO, est)
            ok, msg = parar(app)
        elif que == "reiniciar":
            aj["parada_manual"] = False
            guardar_json(ESTADO, est)
            parar(app, "reinicio")
            time.sleep(1)
            ok, msg = iniciar(app, "reinicio")
            msg = msg.replace("en marcha", "reiniciada")
        else:
            return 400, {"ok": False, "error": "Acción desconocida"}
        return 200, {"ok": ok, "mensaje": msg}
    finally:
        ocupadas.discard(app_id)


def vigilante():
    time.sleep(20)  # deja arrancar Windows y las tareas al inicio
    while True:
        try:
            cfg = cargar_config()
            est = cargar_estado()
            for app in cfg.get("apps", []):
                aj = ajustes_app(est, app["id"])
                if aj["mantener"] and not aj["parada_manual"] and app["id"] not in ocupadas \
                        and not puerto_abierto(app["puerto"]):
                    time.sleep(3)
                    if not puerto_abierto(app["puerto"]):
                        registrar("%s estaba cerrada: la vuelvo a encender" % app["nombre"])
                        ocupadas.add(app["id"])
                        try:
                            iniciar(app, "automático")
                        finally:
                            ocupadas.discard(app["id"])
            time.sleep(max(15, int(cfg.get("vigilar_cada_seg", 60))))
        except Exception as e:  # noqa: BLE001
            registrar("Error del vigilante: %s" % e)
            time.sleep(60)


class Web(BaseHTTPRequestHandler):
    server_version = "VigiaLevichi/" + VERSION

    def log_message(self, *a):
        pass

    def responder(self, codigo, cuerpo, tipo="application/json; charset=utf-8"):
        datos = cuerpo if isinstance(cuerpo, bytes) else json.dumps(cuerpo, ensure_ascii=False).encode("utf-8")
        self.send_response(codigo)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(datos)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.end_headers()
        self.wfile.write(datos)

    def do_GET(self):
        ruta = self.path.split("?")[0]
        if ruta == "/":
            with open(os.path.join(DIR, "index.html"), "rb") as f:
                return self.responder(200, f.read(), "text/html; charset=utf-8")
        if ruta == "/ping":
            return self.responder(200, b"ok", "text/plain")
        if ruta == "/api/estado":
            return self.responder(200, {"vps": info_vps(), "apps": estado_apps(), "eventos": eventos[:40]})
        return self.responder(404, {"ok": False, "error": "No encontrado"})

    def do_POST(self):
        # la web siempre manda esta cabecera; un formulario de otra página no puede
        if self.headers.get("X-Levichi") != "1":
            return self.responder(403, {"ok": False, "error": "Petición no válida"})
        try:
            n = int(self.headers.get("Content-Length") or 0)
            datos = json.loads(self.rfile.read(min(n, 4096)) or b"{}")
        except ValueError:
            return self.responder(400, {"ok": False, "error": "Datos no válidos"})
        ruta = self.path.split("?")[0]
        if ruta == "/api/accion":
            codigo, res = accion(str(datos.get("app", "")), str(datos.get("accion", "")))
            return self.responder(codigo, res)
        if ruta == "/api/mantener":
            app = buscar_app(str(datos.get("app", "")))
            if not app:
                return self.responder(404, {"ok": False, "error": "App desconocida"})
            with bloqueo:
                est = cargar_estado()
                ajustes_app(est, app["id"])["mantener"] = bool(datos.get("valor"))
                guardar_json(ESTADO, est)
            registrar("%s: mantener encendida %s" % (app["nombre"], "SÍ" if datos.get("valor") else "NO"))
            return self.responder(200, {"ok": True})
        return self.responder(404, {"ok": False, "error": "No encontrado"})


def main():
    cfg = cargar_config()
    puerto = int(cfg.get("puerto", 8799))
    registrar("Vigía Levichi v%s arrancado en el puerto %d" % (VERSION, puerto))
    threading.Thread(target=vigilante, daemon=True).start()
    srv = ThreadingHTTPServer(("127.0.0.1", puerto), Web)
    print("Vigía Levichi v%s en http://127.0.0.1:%d" % (VERSION, puerto))
    srv.serve_forever()


if __name__ == "__main__":
    main()
