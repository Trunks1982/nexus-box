#!/usr/bin/env bash
# Richtet die Nexus-Box ein und startet sie. Kann gefahrlos mehrmals laufen.
#   ./einrichten.sh               einrichten und starten
#   ./einrichten.sh --autostart   dazu Autostart bei der Anmeldung (nur für Podman nötig)
#   ./einrichten.sh --eigener-schluessel   eigener Schlüssel statt sk-1; die Box dann von Hand in Home Assistant hinzufügen
set -euo pipefail
hat() { case " $ARGUMENTE " in *" $1 "*) true;; *) false;; esac; }
ARGUMENTE="$*"
cd "$(dirname "$(readlink -f "$0")")"
MODELL=Qwen3.5-4B-Q4_K_M.gguf
QUELLE=https://huggingface.co/unsloth/Qwen3.5-4B-GGUF/resolve/main/$MODELL
SUMME=00fe7986ff5f6b463e62455821146049db6f9313603938a70800d1fb69ef11a4

docker compose version >/dev/null 2>&1 || command -v podman-compose >/dev/null || [ -x ~/.local/bin/podman-compose ] || {
  echo "Es fehlt Docker mit Compose. Unter Ubuntu: sudo apt install docker.io docker-compose-v2 && sudo usermod -aG docker \$USER (danach neu anmelden)"; exit 1; }
if [ ! -f .env ]; then
  (umask 077; cp .env.beispiel .env; chmod 600 .env)
fi
if hat --eigener-schluessel; then
  sed -i "s/^NEXUS_API_KEY=.*/NEXUS_API_KEY=$(od -An -N24 -tx1 /dev/urandom | tr -d ' \n')/; s/^MDNS=.*/MDNS=0/" .env
fi
wert() { sed -n "s/^$1=//p" .env | tail -1; }
[ -n "$(wert NEXUS_API_KEY)" ] || { echo "In .env fehlt NEXUS_API_KEY."; exit 1; }
# NVIDIA-Karte ohne passenden Treiber oder ohne Container Toolkit? Dann den neuesten stabilen anbieten.
nvidia_da() { local d; for d in /sys/bus/pci/devices/*; do case "$(cat "$d/class")" in 0x03*) if [ "$(cat "$d/vendor")" = 0x10de ]; then return 0; fi;; esac; done; return 1; }
if [ "$(wert GRAFIK)" != amd ] && nvidia_da; then
  V=$(nvidia-smi --query-gpu=driver_version --format=csv,noheader 2>/dev/null | head -1 | cut -d. -f1 || true)
  if ! [ "${V:-0}" -ge 580 ] 2>/dev/null || ! command -v nvidia-ctk >/dev/null; then ./treiber.sh; exit; fi
fi

laden() { # Datei, Adresse, Pruefsumme, Text
  [ -f "models/$1" ] && return
  echo "Lade $4 ..."
  curl -fL -C - -o "models/$1.teil" "$2"
  echo "$3  models/$1.teil" | sha256sum -c - || { echo "Download fehlerhaft. Bitte models/$1.teil löschen und neu starten."; exit 1; }
  mv "models/$1.teil" "models/$1"
}
if [ "$(wert LLM_MODELL)" = "$MODELL" ]; then laden "$MODELL" "$QUELLE" "$SUMME" "das Sprachmodell (2,7 GB)"; fi
if [ "$(wert WHISPER_ART)" != wyoming ]; then
  HF=https://huggingface.co
  if [ "$(wert WHISPER_DATEI)" = ggml-large-v3-turbo-q8_0.bin ]; then
    laden ggml-large-v3-turbo-q8_0.bin $HF/ggerganov/whisper.cpp/resolve/main/ggml-large-v3-turbo-q8_0.bin \
      317eb69c11673c9de1e1f0d459b253999804ec71ac4c23c17ecf5fbe24e259a1 "die Spracherkennung (0,9 GB)"
  fi
  laden ggml-silero-v6.2.0.bin $HF/ggml-org/whisper-vad/resolve/main/ggml-silero-v6.2.0.bin \
    2aa269b785eeb53a82983a20501ddf7c1d9c48e33ab63a41391ac6c9f7fb6987 "den Sprachfilter (1 MB)"
fi
./start.sh --bauen

# Neustart-Knopf der Webseite: Der Dienst wartet auf das Signal in daten/steuerung und startet dann nur die Box neu.
if systemctl --user show-environment >/dev/null 2>&1; then
  mkdir -p ~/.config/systemd/user
  cat > ~/.config/systemd/user/nexusbox-neustart.path <<U
[Unit]
Description=Nexus-Box: Neustart-Knopf

[Path]
PathChanged=$PWD/daten/steuerung/neustart

[Install]
WantedBy=default.target
U
  cat > ~/.config/systemd/user/nexusbox-neustart.service <<U
[Unit]
Description=Nexus-Box neu starten

[Service]
Type=oneshot
KillMode=process
ExecStart="$PWD/start.sh" --neustart
U
  # Update-Knopf: genauso, der Dienst startet nur update.sh. Was in der Datei steht, wird nicht beachtet.
  cat > ~/.config/systemd/user/nexusbox-update.path <<U
[Unit]
Description=Nexus-Box: Update-Knopf

[Path]
PathChanged=$PWD/daten/steuerung/update

[Install]
WantedBy=default.target
U
  cat > ~/.config/systemd/user/nexusbox-update.service <<U
[Unit]
Description=Nexus-Box aktualisieren

[Service]
Type=oneshot
KillMode=process
ExecStart="$PWD/update.sh"
U
  systemctl --user daemon-reload && systemctl --user enable --now nexusbox-neustart.path && touch daten/steuerung/bereit
  systemctl --user enable --now nexusbox-update.path && touch daten/steuerung/update_bereit
fi
if hat --autostart; then
  cat > ~/.config/systemd/user/nexusbox.service <<U
[Unit]
Description=Nexus-Box

[Service]
Type=oneshot
RemainAfterExit=yes
KillMode=process
ExecStart="$PWD/start.sh"

[Install]
WantedBy=default.target
U
  systemctl --user daemon-reload && systemctl --user enable nexusbox.service
fi
cat <<T

Fertig. Beim ersten Start werden Spracherkennung und Stimme noch geladen.
Weiter geht es im Browser:   http://<IP dieses Rechners>:$(wert KERN_PORT)/   (dort startet der Einrichtungs-Assistent)
Adresse für Home Assistant:  http://<IP dieses Rechners>:$(wert KERN_PORT)/v1
Schlüssel:                   $(wert NEXUS_API_KEY)
T
