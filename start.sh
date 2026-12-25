#!/usr/bin/env bash
# Startet die Box und erkennt dabei jedes Mal selbst, welche Grafikkarte im Rechner steckt.
#   ./start.sh             starten (Änderungen an .env werden übernommen)
#   ./start.sh --neustart  alle Teile neu starten
#   ./start.sh --bauen     vorher den Kern neu bauen (macht ./einrichten.sh)
#   ./start.sh --karte     nur anzeigen, was erkannt wurde
# Selbst festlegen: in .env GRAFIK=amd oder GRAFIK=nvidia (sonst GRAFIK=auto)
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
PATH="$PATH:$HOME/.local/bin"
PCI=${NEXUS_PCI:-/sys/bus/pci/devices}   # nur für Tests änderbar
wert() { sed -n "s/^$1=//p" .env | tail -1; }
[ -f .env ] || { echo "Bitte zuerst ./einrichten.sh starten."; exit 1; }

steckt() { # Herstellernummer: 0x10de NVIDIA, 0x1002 AMD, 0x8086 Intel
  local d
  for d in "$PCI"/*; do
    case "$(cat "$d/class" 2>/dev/null)" in 0x03*) [ "$(cat "$d/vendor" 2>/dev/null)" = "$1" ] && return 0;; esac
  done
  return 1
}
nvidia_laeuft() { # der Treiber braucht nach dem Einschalten manchmal einen Moment
  command -v nvidia-smi >/dev/null || return 1
  local i
  for i in 1 2 3 4 5; do nvidia-smi >/dev/null 2>&1 && return 0; sleep "${NEXUS_WARTEN:-2}"; done
  return 1
}

GRAFIK=$(wert GRAFIK); GRAFIK=${GRAFIK:-auto}
if [ "$GRAFIK" = auto ]; then
  if steckt 0x10de && nvidia_laeuft; then GRAFIK=nvidia
  elif steckt 0x10de && ! steckt 0x1002 && ! steckt 0x8086; then
    echo "NVIDIA-Karte gefunden, aber der Treiber läuft nicht. Bitte ./treiber.sh starten und danach den Rechner neu starten."; exit 1
  else
    if steckt 0x10de; then echo "Achtung: NVIDIA-Karte gefunden, aber ihr Treiber läuft nicht (./treiber.sh). Die Box nimmt so lange die andere Karte."; fi
    GRAFIK=amd
  fi
fi
case $GRAFIK in
  nvidia) DATEIEN=compose.yaml:compose.nvidia.yaml; echo "Grafikkarte: NVIDIA";;
  amd) DATEIEN=compose.yaml; echo "Grafikkarte: AMD oder Intel (Vulkan)"
       [ -e /dev/dri ] || echo "Achtung: keine Grafikkarte unter /dev/dri gefunden.";;
  *) echo "GRAFIK in .env muss auto, amd oder nvidia sein."; exit 1;;
esac
if [ "$(wert WHISPER_ART)" = wyoming ]; then DATEIEN=$DATEIEN:compose.prozessor.yaml; fi
if [ "$(wert COMPOSE_FILE)" != "$DATEIEN" ]; then
  if grep -q '^COMPOSE_FILE=' .env; then sed -i "s/^COMPOSE_FILE=.*/COMPOSE_FILE=$DATEIEN/" .env; else echo "COMPOSE_FILE=$DATEIEN" >> .env; fi
fi
if [ "${1:-}" = --karte ]; then exit 0; fi

if docker compose version >/dev/null 2>&1; then COMPOSE="docker compose"
elif command -v podman-compose >/dev/null; then COMPOSE=$(command -v podman-compose)
else echo "Es fehlt Docker mit Compose. Unter Ubuntu: sudo apt install docker.io docker-compose-v2 && sudo usermod -aG docker \$USER (danach neu anmelden)"; exit 1; fi
mkdir -p daten/whisper daten/piper daten/steuerung
chmod 1777 daten/steuerung   # hier legt die Webseite nur das Neustart-Signal ab
export COMPOSE_FILE=$DATEIEN
exec 9>daten/.start.sperre; flock 9   # nie zwei Starts gleichzeitig
case ${1:-} in
  --neustart) $COMPOSE up -d --force-recreate 9>&-;;
  --bauen) $COMPOSE up -d --build 9>&-;;
  *) $COMPOSE up -d 9>&-;;
esac
if [ -x ./update.sh ]; then ./update.sh --merken 9>&- || true; fi   # installierte Versionen für die Webseite
