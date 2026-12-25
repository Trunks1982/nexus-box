#!/usr/bin/env bash
# Startet, aktualisiert und wechselt die Teile der Box. Wartet auf Signale der Webseite in /steuerung:
#   karte      "<amd|amdcpu|nvidia|nvidia570|nvidiacpu|prozessor> <pruefen|laden|start>"
#   neustart, update   der Inhalt wird nicht beachtet
# Zurück gehen hardware.json, update.json und pakete. Netzwerk braucht der Helfer nicht, das Laden macht Docker.
set -uo pipefail
S=${NEXUS_STEUERUNG:-/steuerung}; ORT=${NEXUS_HELFER_ORT:-/helfer}; PROJEKT=${NEXUS_PROJEKT:-nexusbox}
KARTE=''; NR=0
NV_PAKET=ghcr.io/ggml-org/llama.cpp:server-cuda
NV_FRAGE=(--query-gpu=name,memory.used,memory.total,utilization.gpu,power.draw,power.limit,temperature.gpu --format=csv,noheader,nounits)

ablegen() { # stdin -> Datei für die Webseite; mv ersetzt auch einen untergeschobenen Verweis, statt ihm zu folgen
  local t; t=$(mktemp "$S/.ablage.XXXXXX") && cat > "$t" && chmod 644 "$t" && mv -fT "$t" "$S/$1"
}
sagt() { printf '{"zustand":"%s","schritt":"%s","karte":"%s","zeit":%s}\n' "$1" "$2" "$3" "$(date +%s)" | ablegen hardware.json; }
melde() { printf '{"zustand":"%s","schritt":"%s","zeit":%s}\n' "$1" "$2" "$(date +%s)" | ablegen update.json; }
signal() { # Name -> Inhalt (höchstens 30 Zeichen), das Signal ist danach weg
  if [ -L "$S/$1" ]; then unlink "$S/$1"; return 1; fi
  [ -f "$S/$1" ] || return 1
  head -c 30 "$S/$1" | tr -d '\0'; unlink "$S/$1"
}
gueltig() { case $1 in amd|amdcpu|nvidia|nvidia570|nvidiacpu|prozessor) return 0;; *) return 1;; esac; }
wer_bin_ich() { # Manche Systeme (TrueNAS) geben der App einen eigenen Projektnamen. Der Rechnername ist die Kennung des Containers.
  local p; p=$(docker inspect --format '{{index .Config.Labels "com.docker.compose.project"}}' "${HOSTNAME:-$(hostname)}" 2>/dev/null)
  if [ -n "$p" ] && [ "$p" != '<no value>' ]; then PROJEKT=$p; fi
}
ordner() { # Liegen Daten oder Modelle in einem eigenen Ordner statt in einem Volume? Dann Schreibrechte geben und den Ordner
  # für die übrigen Teile als Volume anmelden. Ziel und Quelle stehen in compose.yaml, nicht in einem Signal.
  local bild ziel quelle
  bild=$(docker inspect --format '{{.Image}}' "${HOSTNAME:-$(hostname)}") || return 0
  while IFS='|' read -r ziel quelle; do
    case $ziel in /daten|/models) ;; *) continue;; esac
    docker run --rm --network none --security-opt label=disable -v "$quelle:/x" --entrypoint chown "$bild" 65534:65534 /x </dev/null || echo "Keine Schreibrechte für $quelle"
    if [ "$ziel" = /models ] && [ "$(docker volume inspect --format '{{.Options.device}}' "${PROJEKT}_modelle-ordner" 2>/dev/null)" != "$quelle" ]; then
      docker volume rm "${PROJEKT}_modelle-ordner" >/dev/null 2>&1   # nur die eigene Anmeldung, die Dateien im Ordner bleiben
      docker volume create --opt type=none --opt o=bind --opt "device=$quelle" "${PROJEKT}_modelle-ordner" >/dev/null
    fi
  done < <(docker inspect --format '{{range .Mounts}}{{if eq .Type "bind"}}{{.Destination}}|{{.Source}}{{println}}{{end}}{{end}}' "$(kern)" 2>/dev/null)
}
teile() {
  local k=$1 v; shift
  v=$(docker inspect --format '{{range .Mounts}}{{if eq .Destination "/models"}}{{.Name}}{{end}}{{end}}' "$(kern)" 2>/dev/null)
  MODELLE_VOLUME=${v:-${PROJEKT}_modelle-ordner} docker compose -p "$PROJEKT-teile" -f "$ORT/teile.yaml" -f "$ORT/teile.$k.yaml" "$@" </dev/null
}
kern() { docker ps -q --filter "label=com.docker.compose.project=$PROJEKT" --filter label=com.docker.compose.service=kern | head -1; }

# ---------- Grafikkarte ----------
nvidia_da() { # Kommt die Karte im Container an? Podman meldet eine fehlende nicht, deshalb drinnen nachsehen.
  local ich; ich=$(docker ps -q --filter "label=com.docker.compose.project=$PROJEKT" --filter label=com.docker.compose.service=helfer | head -1)
  docker run --rm --network none --gpus all --entrypoint test "$(docker inspect --format '{{.Image}}' "$ich")" -e /dev/nvidiactl </dev/null
}
karte() { # Karte, Schritt
  local neu=$1 alt=$KARTE
  if [[ $neu = nvidia* ]] && ! nvidia_da; then sagt fehler toolkit "$neu"; return; fi
  if [ "$2" = pruefen ]; then
    if [[ $neu = nvidia* ]]; then   # Wie viel Speicher hat die Karte? Das Werkzeug dafür steckt im Paket des Sprachmodells.
      sagt laeuft pakete "$neu"
      teile "$neu" pull llm || { sagt fehler pakete "$neu"; return; }
      docker run --rm --network none --gpus all --entrypoint nvidia-smi "$NV_PAKET" "${NV_FRAGE[@]}" </dev/null 2>/dev/null | ablegen nvidia.csv
    fi
    sagt geprueft '' "$neu"; return
  fi
  sagt laeuft pakete "$neu"
  if ! teile "$neu" pull; then sagt fehler pakete "$neu"; return; fi
  if [ "$2" != start ]; then sagt geladen pakete "$neu"; return; fi
  sagt laeuft start "$neu"
  if teile "$neu" up -d --remove-orphans; then
    KARTE=$neu; echo "$neu" | ablegen karte_aktiv; merken; sagt fertig start "$neu"
  else
    echo "Start mit $neu hat nicht geklappt."
    if [ -n "$alt" ]; then teile "$alt" up -d --remove-orphans; else teile "$neu" down; fi
    sagt fehler start "$neu"
  fi
}
neu_starten() { teile "$KARTE" up -d --force-recreate && docker restart -t 5 "$(kern)" >/dev/null; }

# ---------- Updates ----------
laufende() { # Zeilen: Teil, Paketname, Kennung des laufenden Pakets
  local c; c=$(docker ps -q --filter "label=com.docker.compose.project=$PROJEKT-teile") || return 1
  [ -n "$c" ] || return 0
  # shellcheck disable=SC2086
  docker inspect --format '{{index .Config.Labels "com.docker.compose.service"}} {{.Config.Image}} {{.Image}}' $c |
    grep -E '^[a-z]+ [^ @]+ [^ ]+$' | sort
}
angaben() { # Paket -> Zeitpunkt, Version (oder -), Kennungen beim Anbieter
  local zeit rest v   # Version nur, wenn das Paket sich selbst beschreibt; sonst wäre es die des Grundsystems
  IFS='|' read -r zeit rest < <(docker image inspect --format '{{.Created}}|{{if index .Config.Labels "org.opencontainers.image.source"}}{{index .Config.Labels "org.opencontainers.image.version"}}{{end}}|{{range .RepoDigests}}{{.}} {{end}}' "$1" 2>/dev/null)
  [ -n "$zeit" ] || return 1
  v=${rest%%|*}
  # whisper.cpp nennt seine Version nur im Namen der Programmbibliothek. Kurz hineinsehen, ohne Netz.
  if [ -z "$v" ] && [ "${2:-}" = whisper ]; then
    v=$(timeout 20 docker run --rm --network none --entrypoint find "$1" / -xdev -name 'libwhisper.so.*.*.*' </dev/null 2>/dev/null | head -1)
    v=${v##*.so.}
  fi
  [[ $v =~ ^[A-Za-z0-9._+-]+$ ]] || v=-
  echo "$(date -d "$zeit" +%s 2>/dev/null || echo 0) $v ${rest#*|}"
}
merken() { # laufender Stand, dazu der vorige, solange er aufgehoben ist
  local teil paket id alt
  laufende | while read -r teil paket id; do
    echo "$teil $paket $(angaben "$id" "$teil" || echo '0 -')"
    alt=$(angaben "localhost/$PROJEKT-vorher/$teil:alt" "$teil") && echo "vorher:$teil $paket $alt"
  done | ablegen pakete
}
probe() { # Zeilen wie "modell ok"; der Kern prüft sich selbst
  docker exec "$(kern)" python -c 'import os,urllib.request as u; print(u.urlopen(u.Request("http://127.0.0.1:"+os.environ["KERN_PORT"]+"/selbsttest",b"",{"Authorization":"Bearer "+os.environ["NEXUS_API_KEY"]}),timeout=90).read().decode())' </dev/null 2>/dev/null
}
gesund() { # Geht alles noch, was vorher ging? Nach dem Start braucht das Modell etwas.
  local ende=$((SECONDS + ${NEXUS_PRUEFZEIT:-300})) jetzt t fehlt=''
  while :; do
    jetzt=$(probe) && { fehlt=''; for t in $VORHER; do grep -qx "$t ok" <<<"$jetzt" || fehlt="$fehlt $t"; done
                        [ -n "$fehlt" ] || return 0; }
    [ $SECONDS -lt $ende ] || { echo "Geht nicht mehr:${fehlt:- die Box antwortet nicht}"; return 1; }
    sleep "${NEXUS_WARTEN:-5}"
  done
}
zurueck() { local paket id; while read -r _ paket id; do docker tag "$id" "$paket" || echo "$paket ließ sich nicht zurückstellen"; done <<<"$ALT"; }
aktualisieren() {
  local teil paket id neu=''
  ALT=$(laufende)
  [ -n "$ALT" ] || { melde fehler box; return; }
  melde laeuft laden
  VORHER=$(probe | sed -n 's/^\([a-z]*\) ok$/\1/p')
  [ -n "$VORHER" ] || { melde fehler box; return; }
  while read -r _ paket _; do
    docker pull "$paket" </dev/null || { zurueck; melde fehler laden; return; }
  done <<<"$ALT"
  while read -r teil paket id; do
    [ "$(docker image inspect --format '{{.Id}}' "$paket" | sed 's/^sha256://')" = "${id#sha256:}" ] || neu="$neu $teil"
  done <<<"$ALT"
  if [ -z "$neu" ]; then merken; melde fertig aktuell; return; fi
  # Der vorige Stand behält einen eigenen Namen, damit ihn kein Aufräumen löscht. Der vorvorige fällt weg.
  while read -r teil _ id; do
    case " $neu " in *" $teil "*)
      docker rmi "localhost/$PROJEKT-vorher/$teil:alt" >/dev/null 2>&1
      docker tag "$id" "localhost/$PROJEKT-vorher/$teil:alt";;
    esac
  done <<<"$ALT"
  melde laeuft starten
  if neu_starten && melde laeuft pruefen && gesund; then merken; melde fertig neu; return; fi
  echo "Mit den neuen Versionen läuft nicht alles. Hole den alten Stand zurück ..."
  melde laeuft zurueck; zurueck
  if neu_starten && gesund; then melde fehler zurueck; else melde fehler kaputt; fi
  merken
}

werte_nvidia() { # Speicher, Last und Verbrauch der Karte für die Webseite
  local c; c=$(docker ps -q --filter "label=com.docker.compose.project=$PROJEKT-teile" --filter label=com.docker.compose.service=llm | head -1)
  [ -z "$c" ] || timeout 5 docker exec "$c" nvidia-smi "${NV_FRAGE[@]}" </dev/null 2>/dev/null | ablegen nvidia.csv
}

runde() {
  local w k s
  if w=$(signal karte); then read -r k s <<<"$w"; if gueltig "${k:-}"; then karte "$k" "${s:-}"; fi; fi
  if signal neustart >/dev/null && [ -n "$KARTE" ]; then neu_starten; fi
  if signal update >/dev/null && [ -n "$KARTE" ]; then aktualisieren; fi
  if [[ $KARTE = nvidia* ]] && [ $((NR++ % 5)) = 0 ]; then werte_nvidia; fi
}
[ "${BASH_SOURCE[0]}" = "$0" ] || return 0

# Wird die Box angehalten, gehen auch die übrigen Teile aus. Beim nächsten Start holt der Helfer sie wieder.
trap '[ -z "$KARTE" ] || teile "$KARTE" down; exit 0' TERM INT
chmod 1777 "$S"
until docker version >/dev/null 2>&1; do sagt fehler docker ''; sleep 5; done
if grep -q '"schritt":"docker"' "$S/hardware.json" 2>/dev/null; then sagt neu '' ''; fi
wer_bin_ich
for _ in $(seq 30); do [ -z "$(kern)" ] || break; sleep 1; done
ordner
k=$(cat "$S/karte_aktiv" 2>/dev/null); if gueltig "$k"; then KARTE=$k; teile "$k" up -d --remove-orphans && merken; fi
touch "$S/bereit" "$S/update_bereit"
while :; do runde; sleep 1 & wait $!; done
