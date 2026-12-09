# -*- coding: utf-8 -*-
"""IPTV Levichi Web - actualizador para el servidor Linux (equivalente a update.ps1 de Windows).

Lo lanza la propia web al pulsar «Buscar actualizaciones» (como servicio aparte levichi-iptv-update, con permisos de root):
descarga el paquete cifrado, comprueba la firma con update.key, instala server.py y web/ y reinicia.
Con --parchear solo añade a server.py el enganche de este actualizador (lo usa el instalador).
"""
import hashlib, hmac, io, json, os, shutil, subprocess, sys, time, urllib.request, zipfile

DIR = "/opt/levichi/iptv"
SERVICIO = "levichi-iptv"
API = "https://api.github.com/repos/kukix51/IPTVLevi-updates/contents/web-vps"
RAW = "https://raw.githubusercontent.com/kukix51/IPTVLevi-updates/main/web-vps"
LOG = os.path.join(DIR, "update.log")

VIEJO = 'return self._err("La actualización automática solo está en el VPS de Windows", 400)'
NUEVO = ('if os.path.exists("/opt/levichi/iptv/actualizar_iptv.py"):  # servidor Linux (Levichi)\n'
         '                subprocess.Popen(["sudo", "-n", "/usr/bin/systemctl", "start", "--no-block", "levichi-iptv-update.service"],\n'
         '                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\n'
         '                return self._json({"ok": True})\n'
         '            ' + VIEJO)


def log(m):
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(time.strftime("%Y-%m-%dT%H:%M:%S") + "  " + m + "\n")


def parchear(ruta):
    with open(ruta, encoding="utf-8") as f:
        s = f.read()
    if "actualizar_iptv.py" in s or VIEJO not in s:
        return False
    with open(ruta, "w", encoding="utf-8") as f:
        f.write(s.replace(VIEJO, NUEVO, 1))
    return True


def bajar(nombre):
    try:
        req = urllib.request.Request(API + "/" + nombre, headers={"Accept": "application/vnd.github.raw", "User-Agent": "IPTVLevichi"})
        return urllib.request.urlopen(req, timeout=60).read()
    except Exception:  # noqa: BLE001
        return urllib.request.urlopen(RAW + "/" + nombre + "?t=%d" % time.time(), timeout=60).read()


def ver(v):
    return tuple(int(x) for x in str(v).split(".") if x.isdigit())


def actualizar():
    info = json.loads(bajar("version.json").decode("utf-8"))
    actual = "0.0"
    try:
        with open(os.path.join(DIR, "version.txt")) as f:
            actual = f.read().strip() or "0.0"
    except OSError:
        pass
    if ver(info["version"]) <= ver(actual):
        log("al dia (%s)" % actual)
        return
    log("nueva version %s (tenia %s), descargando" % (info["version"], actual))
    datos = bajar(info["file"])
    with open(os.path.join(DIR, "update.key")) as f:
        clave = f.read().strip()
    ek = hashlib.sha256((clave + "enc").encode("ascii")).hexdigest()
    mk = hashlib.sha256((clave + "mac").encode("ascii")).digest()
    cuerpo, firma = datos[:-32], datos[-32:]
    if not hmac.compare_digest(hmac.new(mk, cuerpo, hashlib.sha256).digest(), firma):
        raise RuntimeError("la actualizacion no esta firmada correctamente")
    iv, cifrado = cuerpo[:16], cuerpo[16:]
    zipb = subprocess.run(["openssl", "enc", "-d", "-aes-256-cbc", "-K", ek, "-iv", iv.hex()],
                          input=cifrado, capture_output=True, check=True).stdout
    z = zipfile.ZipFile(io.BytesIO(zipb))
    if "server.py" not in z.namelist():
        raise RuntimeError("paquete incompleto")
    tmp = os.path.join(DIR, "update_tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    z.extractall(tmp)
    compile(open(os.path.join(tmp, "server.py"), encoding="utf-8").read(), "server.py", "exec")
    parchear(os.path.join(tmp, "server.py"))
    subprocess.run(["systemctl", "stop", SERVICIO], check=False)
    shutil.copy2(os.path.join(tmp, "server.py"), os.path.join(DIR, "server.py"))
    os.makedirs(os.path.join(DIR, "web"), exist_ok=True)
    for n in os.listdir(os.path.join(tmp, "web")):
        shutil.copy2(os.path.join(tmp, "web", n), os.path.join(DIR, "web", n))
    with open(os.path.join(DIR, "version.txt"), "w") as f:
        f.write(info["version"])
    subprocess.run(["chown", "-R", "levichi:levichi", DIR], check=False)
    subprocess.run(["systemctl", "start", SERVICIO], check=False)
    shutil.rmtree(tmp, ignore_errors=True)
    log("actualizado a %s" % info["version"])


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--parchear":
        print("parcheado" if parchear(sys.argv[2]) else "ya estaba")
        sys.exit(0)
    try:
        actualizar()
    except Exception as e:  # noqa: BLE001
        log("error: %s" % e)
        subprocess.run(["systemctl", "start", SERVICIO], check=False)
