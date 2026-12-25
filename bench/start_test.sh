#!/usr/bin/env bash
# Erkennt start.sh die Karte richtig? Startet nichts Echtes.  ./start_test.sh
set -u
Q=$(cd "$(dirname "$0")/.." && pwd); T=$(mktemp -d); trap 'rm -rf "$T"' EXIT; mkdir -p "$T/bin"; gut=0; alle=0
printf '#!/bin/sh\n[ "$1 $2" = "compose version" ] && exit 0\necho "RUF $COMPOSE_FILE $*"\n' > "$T/bin/docker"; chmod +x "$T/bin/docker"
karte() { mkdir -p "$T/pci/$1"; echo "$2" > "$T/pci/$1/vendor"; echo "${3:-0x030000}" > "$T/pci/$1/class"; }
smi() { rm -f "$T/bin/nvidia-smi"; [ -z "$1" ] || { printf '#!/bin/sh\nexit %s\n' "$1" > "$T/bin/nvidia-smi"; chmod +x "$T/bin/nvidia-smi"; }; }
pruefe() { # Text, erwartetes Muster, Argument
  alle=$((alle+1)); local a; a=$(cd "$T/box" && PATH="$T/bin:/usr/bin:/bin" HOME="$T" NEXUS_WARTEN=0 NEXUS_PCI="$T/pci" ./start.sh ${3:-} 2>&1; echo "ENDE $? $(grep ^COMPOSE_FILE .env)")
  if [[ $(echo "$a" | tr '\n' ' ') =~ $2 ]]; then gut=$((gut+1)); else echo "FEHLER: $1 -> $a"; fi; }
neu() { rm -rf "$T/pci" "$T/box"; mkdir -p "$T/pci" "$T/box"; cp "$Q/start.sh" "$T/box/"; cp "$Q/.env.beispiel" "$T/box/.env"; }
neu; karte 1 0x1002; smi ''; pruefe 'AMD' 'RUF compose.yaml compose up -d ENDE 0'
pruefe 'Neustart' 'RUF compose.yaml compose up -d --force-recreate ENDE 0' --neustart
pruefe 'nur anzeigen' '^Grafikkarte: AMD[^R]*ENDE 0' --karte
karte 2 0x10de; smi 0; pruefe 'NVIDIA dazu gesteckt' 'RUF compose.yaml:compose.nvidia.yaml .*ENDE 0 COMPOSE_FILE=compose.yaml:compose.nvidia.yaml $'
rm -r "$T/pci/2"; pruefe 'NVIDIA wieder raus, Treiber noch da' 'AMD.*COMPOSE_FILE=compose.yaml $'
karte 2 0x10de; smi 9; pruefe 'NVIDIA ohne Treiber, AMD vorhanden' 'Achtung.*RUF compose.yaml compose'
rm -r "$T/pci/1"; pruefe 'nur NVIDIA ohne Treiber' 'treiber.sh.*ENDE 1'
sed -i 's/^GRAFIK=.*/GRAFIK=nvidia/' "$T/box/.env"; pruefe 'von Hand festgelegt' 'RUF compose.yaml:compose.nvidia.yaml'
sed -i 's/^GRAFIK=.*/GRAFIK=quatsch/' "$T/box/.env"; pruefe 'falscher Wert' 'muss auto, amd oder nvidia.*ENDE 1'
neu; karte 1 0x8086; karte 3 0x10de 0x040300; smi ''; pruefe 'nur der Ton-Teil von NVIDIA zaehlt nicht' '^Grafikkarte: AMD oder Intel'
sed -i 's/^WHISPER_ART=.*/WHISPER_ART=wyoming/; /^GRAFIK/d; /^COMPOSE_FILE/d' "$T/box/.env"; pruefe 'alte .env, Erkennung auf dem Prozessor' 'RUF compose.yaml:compose.prozessor.yaml .*COMPOSE_FILE=compose.yaml:compose.prozessor.yaml'
echo "Start: $gut/$alle richtig"
