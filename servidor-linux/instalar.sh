#!/bin/bash
# Servidor Levichi (Linux) - instalador de PMG Karts, IPTV Levichi y el Vigía.
# Uso (como root):   curl -fsSL https://raw.githubusercontent.com/kukix51/PMG_updates/main/servidor-linux/instalar.sh | bash
# Se puede volver a ejecutar: no borra licencias, listas ni ajustes.
set -euo pipefail
BASE="https://raw.githubusercontent.com/kukix51/PMG_updates/main/servidor-linux"
DIR="/opt/levichi"
MUDANZA="/root/levichi-mudanza.tar.gz"
U="levichi"

paso() { echo; echo -e "\e[35m==> $*\e[0m"; }
ok()   { echo -e "   \e[32m$*\e[0m"; }
aviso(){ echo -e "   \e[33m$*\e[0m"; }

[ "$(id -u)" -eq 0 ] || { echo "Ejecutalo como root"; exit 1; }
echo -e "\n  \e[36mServidor Levichi - instalador\e[0m"

paso "Programas del sistema (python, ffmpeg, cortafuegos)"
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq python3 ffmpeg curl ufw tar openssl ca-certificates >/dev/null
ok "listo"

paso "Cortafuegos: solo entra SSH (las webs van por el tunel de Cloudflare)"
ufw allow OpenSSH >/dev/null
ufw default deny incoming >/dev/null
ufw default allow outgoing >/dev/null
ufw --force enable >/dev/null
ok "activo"

paso "Cloudflare Tunnel (cloudflared)"
if ! command -v cloudflared >/dev/null; then
  mkdir -p --mode=0755 /usr/share/keyrings
  curl -fsSL https://pkg.cloudflare.com/cloudflare-main.gpg -o /usr/share/keyrings/cloudflare-main.gpg
  echo "deb [signed-by=/usr/share/keyrings/cloudflare-main.gpg] https://pkg.cloudflare.com/cloudflared any main" \
    > /etc/apt/sources.list.d/cloudflared.list
  apt-get update -qq && apt-get install -y -qq cloudflared >/dev/null
fi
ok "$(cloudflared --version 2>&1 | head -1)"

paso "Usuario y carpetas"
id "$U" >/dev/null 2>&1 || useradd --system --home "$DIR" --shell /usr/sbin/nologin "$U"
mkdir -p "$DIR/karts" "$DIR/iptv" "$DIR/vigia"
ok "$DIR"

for s in levichi-karts levichi-iptv; do systemctl stop "$s" 2>/dev/null || true; done

if [ -f "$MUDANZA" ]; then
  paso "Pasando programas y datos desde el VPS de Windows"
  T=$(mktemp -d); tar -xzf "$MUDANZA" -C "$T"
  if [ -d "$T/karts" ]; then cp -a "$T/karts/." "$DIR/karts/"; ok "PMG Karts: codigo, licencias y sesiones"; fi
  if [ -d "$T/iptv" ];  then cp -a "$T/iptv/."  "$DIR/iptv/";  ok "IPTV Levichi: codigo, listas, licencias y clave de actualizaciones"; fi
  rm -rf "$T"; mv "$MUDANZA" "$MUDANZA.usado"
else
  aviso "No hay copia del VPS de Windows ($MUDANZA): si es la primera vez, primero haz la mudanza"
fi

if [ ! -f "$DIR/karts/pmg_karts_web.py" ]; then
  paso "PMG Karts: bajando la ultima version publicada"
  curl -fsSL "https://raw.githubusercontent.com/kukix51/PMG_updates/main/pmg_karts_web.py" -o "$DIR/karts/pmg_karts_web.py"
fi

paso "Vigia y actualizador de la IPTV"
curl -fsSL "$BASE/vigia/vigia.py"   -o "$DIR/vigia/vigia.py"
curl -fsSL "$BASE/vigia/index.html" -o "$DIR/vigia/index.html"
curl -fsSL "$BASE/actualizar_iptv.py" -o "$DIR/iptv/actualizar_iptv.py"
[ -f "$DIR/iptv/server.py" ] && python3 "$DIR/iptv/actualizar_iptv.py" --parchear "$DIR/iptv/server.py" >/dev/null
echo "$U ALL=(root) NOPASSWD: /usr/bin/systemctl start --no-block levichi-iptv-update.service" > /etc/sudoers.d/levichi-iptv
chmod 440 /etc/sudoers.d/levichi-iptv
chown -R "$U:$U" "$DIR/karts" "$DIR/iptv"
ok "listo"

paso "Servicios (arrancan solos y se reinician si se cierran)"
unidad() {  # nombre, descripcion, carpeta, programa, usuario
cat > "/etc/systemd/system/$1.service" <<EOF
[Unit]
Description=$2
After=network-online.target
Wants=network-online.target

[Service]
User=$5
WorkingDirectory=$3
ExecStart=/usr/bin/python3 $3/$4
Environment=PYTHONUNBUFFERED=1
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF
}
unidad levichi-karts "PMG Karts web" "$DIR/karts" pmg_karts_web.py "$U"
unidad levichi-vigia "Vigia Levichi" "$DIR/vigia" vigia.py root
[ -f "$DIR/iptv/server.py" ] && unidad levichi-iptv "IPTV Levichi web" "$DIR/iptv" server.py "$U"
cat > /etc/systemd/system/levichi-iptv-update.service <<EOF
[Unit]
Description=IPTV Levichi - actualizacion

[Service]
Type=oneshot
ExecStart=/usr/bin/python3 $DIR/iptv/actualizar_iptv.py
EOF
systemctl daemon-reload
systemctl enable --now levichi-karts levichi-vigia >/dev/null 2>&1
[ -f "$DIR/iptv/server.py" ] && systemctl enable --now levichi-iptv >/dev/null 2>&1
systemctl restart levichi-vigia

paso "Comprobando"
sleep 4
for p in "PMG Karts:8790" "IPTV Levichi:8090" "Vigia:8799"; do
  n=${p%%:*}; port=${p##*:}
  if curl -s -o /dev/null --max-time 5 "http://127.0.0.1:$port/"; then ok "$n responde (puerto $port)"; else aviso "$n NO responde (puerto $port)"; fi
done
if systemctl is-active --quiet cloudflared; then ok "Tunel de Cloudflare: conectado"; else aviso "Tunel de Cloudflare: falta instalarlo (paso siguiente)"; fi
echo; echo -e "  \e[36mHecho.\e[0m"
