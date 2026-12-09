# Mudanza al servidor Linux: copia PMG Karts e IPTV Levichi (programa + datos) al servidor nuevo.
# Uso en el VPS de Windows (PowerShell como administrador):
#   $ip='IP-DEL-SERVIDOR-NUEVO'; [Net.ServicePointManager]::SecurityProtocol='Tls12'; iex (irm https://raw.githubusercontent.com/kukix51/PMG_updates/main/servidor-linux/exportar.ps1)
# No para ni borra nada aqui: solo hace una copia y la manda.
$ErrorActionPreference = 'Stop'
if (-not $ip) { Write-Host 'Falta la IP: pon primero  $ip=''IP-DEL-SERVIDOR-NUEVO''' -ForegroundColor Red; return }
function Paso($t) { Write-Host ''; Write-Host "==> $t" -ForegroundColor Magenta }
$Stage = 'C:\levichi-mudanza'
$Tgz   = 'C:\levichi-mudanza.tar.gz'
if (Test-Path $Stage) { Remove-Item $Stage -Recurse -Force }
New-Item -ItemType Directory -Force -Path "$Stage\karts", "$Stage\iptv" | Out-Null
$fuera = @('python','ffmpeg','tmp','update_tmp','grabaciones','__pycache__','logs')

Paso 'Buscando PMG Karts'
$karts = $null
try {
    $t = Get-ScheduledTask -TaskName 'PMG Karts web' -ErrorAction Stop
    foreach ($a in $t.Actions) { if ($a.Arguments -match '"([^"]*pmg_karts_web\.py)"') { $karts = Split-Path $Matches[1] } }
} catch {}
if (-not $karts) { $karts = 'C:\PMG_Karts_servidor-1.3\PMG_Karts_servidor' }
if (-not (Test-Path "$karts\pmg_karts_web.py")) { Write-Host "   No encuentro PMG Karts en $karts" -ForegroundColor Red; return }
Write-Host "   $karts"
robocopy $karts "$Stage\karts" /E /NFL /NDL /NJH /NJS /NP /XD $fuera /XF *.exe *.log *.bat | Out-Null

Paso 'Buscando IPTV Levichi'
$iptv = 'C:\IPTVLevichi'
if (Test-Path "$iptv\server.py") {
    Write-Host "   $iptv  (las grabaciones no se copian)"
    robocopy $iptv "$Stage\iptv" /E /NFL /NDL /NJH /NJS /NP /XD $fuera /XF *.exe *.log *.zip *.bin *.ps1 *.bat Caddyfile | Out-Null
} else { Write-Host '   No esta instalada en este VPS, se salta' -ForegroundColor Yellow; Remove-Item "$Stage\iptv" -Recurse -Force }

Paso 'Empaquetando'
if (Test-Path $Tgz) { Remove-Item $Tgz -Force }
tar -czf $Tgz -C $Stage .
$mb = [math]::Round((Get-Item $Tgz).Length / 1MB, 1)
Write-Host "   $Tgz ($mb MB)"

Paso "Enviando al servidor nuevo ($ip) - te pedira la contrasena del servidor nuevo"
scp -o StrictHostKeyChecking=accept-new $Tgz "root@${ip}:/root/levichi-mudanza.tar.gz"
if ($LASTEXITCODE -ne 0) { Write-Host '   No se pudo enviar. Revisa la IP y la contrasena y vuelve a pegar el comando.' -ForegroundColor Red; return }
Remove-Item $Stage -Recurse -Force
Write-Host ''
Write-Host '  Copia enviada. Ahora ejecuta el instalador en el servidor nuevo.' -ForegroundColor Cyan
