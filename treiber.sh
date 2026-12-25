#!/usr/bin/env bash
# Installiert oder erneuert den neuesten stabilen NVIDIA-Treiber aus der offiziellen Quelle des Systems,
# dazu das NVIDIA Container Toolkit. Danach hält das normale System-Update beides aktuell.
#   ./treiber.sh           fragt vorher und braucht das Administrator-Passwort
#   ./treiber.sh --zeigen  zeigt nur, was ausgeführt würde
# AMD und Intel brauchen das nicht: Der Treiber steckt im System und in den Paketen der Box.
set -euo pipefail
PCI=${NEXUS_PCI:-/sys/bus/pci/devices}; . "${NEXUS_OS:-/etc/os-release}"
if [[ $(uname -r) = *truenas* ]]; then echo "TrueNAS installiert den Treiber selbst: Apps, Configuration, Settings, Install NVIDIA Drivers. Hier wird nichts verändert."; exit 1; fi
MIN=580   # ab hier laufen die NVIDIA-Pakete der Box
ZEIGEN=; [ "${1:-}" = --zeigen ] && ZEIGEN=1
da=; for d in "$PCI"/*; do case "$(cat "$d/class" 2>/dev/null)" in 0x03*) if [ "$(cat "$d/vendor")" = 0x10de ]; then da=1; fi;; esac; done
[ -n "$da" ] || { echo "Keine NVIDIA-Karte gefunden, es ist nichts zu tun."; exit 0; }
anleitung() { echo "$1"; echo "  Treiber: https://docs.nvidia.com/datacenter/tesla/driver-installation-guide/"
  echo "  Toolkit: https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html"; exit 1; }
tu() { if [ -n "$ZEIGEN" ]; then echo "  $*"; else bash -euo pipefail -c "$*"; fi; }

case " $ID ${ID_LIKE:-} " in
  *" nobara "*|*" fedora "*) ART=fedora;;
  *" ubuntu "*) ART=ubuntu;;
  *" arch "*) ART=arch;;
  *" debian "*) ART=debian; [ "$ID" = debian ] && [[ ${VERSION_ID:-} = 1[23] ]] || anleitung "Für ${PRETTY_NAME:-$ID} bitte nach Anleitung installieren:";;
  *) anleitung "Für ${PRETTY_NAME:-dieses System} kenne ich keinen geprüften Weg. Bitte nach Anleitung installieren:";;
esac
if [ "$ART" = fedora ] && [ "$ID" != fedora ] && [ "$ID" != nobara ]; then anleitung "Für ${PRETTY_NAME:-$ID} bitte nach Anleitung installieren:"; fi
if [ "$ART" != ubuntu ] && command -v mokutil >/dev/null && mokutil --sb-state 2>/dev/null | grep -qi enabled; then
  echo "Secure Boot ist eingeschaltet. Damit startet der Treiber erst, wenn du ihn vorher unterschreibst oder Secure Boot im BIOS ausschaltest."
  echo "Anleitung: https://rpmfusion.org/Howto/Secure%20Boot"; [ -n "$ZEIGEN" ] || exit 1
fi

if [ -z "$ZEIGEN" ]; then
  echo "Installiert wird der neueste stabile NVIDIA-Treiber für ${PRETTY_NAME:-$ID}. Danach muss der Rechner neu gestartet werden."
  read -rp "Fortfahren? [j/N] " a </dev/tty || a=n
  case $a in j|J|ja|Ja) ;; *) echo "Abgebrochen, es wurde nichts verändert. Ohne NVIDIA-Karte weitermachen: auf der Webseite der Box „Prozessor“ wählen."; exit 1;; esac
fi
echo "Treiber:"
case $ART in
  ubuntu)
    tu "sudo apt-get update && sudo apt-get install -y ubuntu-drivers-common curl gnupg"
    tu "sudo ubuntu-drivers install";;
  debian)  # der Treiber von Debian selbst ist zu alt, deshalb die Quelle von NVIDIA
    tu "sudo apt-get update && sudo apt-get install -y curl gnupg linux-headers-\$(uname -r)"
    tu "curl -fsSL -o /tmp/cuda-keyring.deb https://developer.download.nvidia.com/compute/cuda/repos/debian$VERSION_ID/x86_64/cuda-keyring_1.1-1_all.deb && sudo dpkg -i /tmp/cuda-keyring.deb"
    tu "sudo apt-get update && sudo apt-get install -y nvidia-open";;
  fedora)
    if [ "$ID" = fedora ]; then
      PAKETE="akmod-nvidia xorg-x11-drv-nvidia-cuda" BAUEN="akmods --force"
      tu "sudo dnf install -y https://mirrors.rpmfusion.org/free/fedora/rpmfusion-free-release-$VERSION_ID.noarch.rpm https://mirrors.rpmfusion.org/nonfree/fedora/rpmfusion-nonfree-release-$VERSION_ID.noarch.rpm"
    else  # Nobara hat eigene Pakete (Reihe "production" = stabil)
      PAKETE="nvidia-driver nvidia-driver-cuda dkms-nvidia" BAUEN="dkms autoinstall"
    fi
    tu "sudo dnf install -y --refresh $PAKETE && sudo dnf upgrade -y '*nvidia*'"
    tu "sudo $BAUEN";;
  arch) tu "sudo pacman -Syu --needed --noconfirm nvidia-open-dkms nvidia-utils linux-headers nvidia-container-toolkit";;
esac
echo "Container Toolkit:"
case $ART in
  ubuntu|debian)
    tu "curl -fsSL https://nvidia.github.io/libnvidia-container/gpgkey | sudo gpg --batch --yes --dearmor -o /usr/share/keyrings/nvidia-container-toolkit-keyring.gpg"
    tu "curl -fsSL https://nvidia.github.io/libnvidia-container/stable/deb/nvidia-container-toolkit.list | sed 's#deb https://#deb [signed-by=/usr/share/keyrings/nvidia-container-toolkit-keyring.gpg] https://#g' | sudo tee /etc/apt/sources.list.d/nvidia-container-toolkit.list >/dev/null"
    tu "sudo apt-get update && sudo apt-get install -y nvidia-container-toolkit";;
  fedora)
    tu "curl -fsSL https://nvidia.github.io/libnvidia-container/stable/rpm/nvidia-container-toolkit.repo | sudo tee /etc/yum.repos.d/nvidia-container-toolkit.repo >/dev/null"
    tu "sudo dnf install -y nvidia-container-toolkit";;
esac
if docker compose version >/dev/null 2>&1; then
  tu "sudo nvidia-ctk runtime configure --runtime=docker && sudo systemctl restart docker"
else  # Podman liest eine Beschreibung der Karte; sie muss nach jedem Treiber-Update neu geschrieben werden
  tu "sudo tee /etc/systemd/system/nexus-cdi.service >/dev/null <<U
[Unit]
Description=NVIDIA-Karte fuer Container beschreiben
[Service]
Type=oneshot
ExecStart=/usr/bin/nvidia-ctk cdi generate --output=/etc/cdi/nvidia.yaml
[Install]
WantedBy=multi-user.target
U
sudo systemctl daemon-reload && sudo systemctl enable nexus-cdi.service"
fi
[ -z "$ZEIGEN" ] || exit 0
V=$(modinfo -F version nvidia 2>/dev/null | cut -d. -f1 || true)
if [ -n "$V" ] && [ "$V" -lt "$MIN" ]; then anleitung "Dein System bietet nur Treiber $V an, die Box braucht mindestens $MIN. Bitte nach Anleitung installieren:"; fi
[ -n "$V" ] || echo "Achtung: Der Treiber ist noch nicht fertig gebaut. Warte vor dem Neustart, bis 'modinfo -F version nvidia' eine Nummer zeigt."
echo "Fertig${V:+, Treiber $V}. Jetzt den Rechner neu starten und danach auf der Webseite der Box „NVIDIA“ wählen."
