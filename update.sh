#!/usr/bin/env bash
# Bringt die mitgelieferten Programme (llama.cpp, whisper.cpp, Piper, SearXNG) auf den neuesten Stand.
#   ./update.sh            herunterladen, neu starten, prüfen; klappt danach etwas nicht mehr, kommt der alte Stand zurück
#   ./update.sh --merken   nur aufschreiben, welcher Stand installiert ist (macht start.sh, für die Webseite)
# Sprachmodelle und die Box selbst (Ordner kern) werden dabei nicht verändert.
set -uo pipefail
cd "$(dirname "$(readlink -f "$0")")"
PATH="$PATH:$HOME/.local/bin"
S=daten/steuerung
wert() { sed -n "s/^$1=//p" .env | tail -1; }
if docker compose version >/dev/null 2>&1; then M=docker; else M=podman; fi
PROJEKT=$(sed -n 's/^name: *//p' compose.yaml | head -1)
mkdir -p $S

ablegen() { # stdin -> Datei für die Webseite; mv ersetzt auch einen untergeschobenen Verweis, statt ihm zu folgen
  local t; t=$(mktemp daten/.ablage.XXXXXX) && cat > "$t" && chmod 644 "$t" && mv -fT "$t" "$S/$1"
}
melde() { # Zustand, Schritt oder Grund (nur feste Wörter)
  printf '{"zustand":"%s","schritt":"%s","zeit":%s}\n' "$1" "$2" "$(date +%s)" | ablegen update.json
}
teile() { # Zeilen: Teil, Paketname, Kennung des laufenden Pakets. Der Kern wird hier gebaut, nicht geladen.
  local c; c=$($M ps -q --filter "label=com.docker.compose.project=$PROJEKT") || return 1
  [ -n "$c" ] || return 0
  # shellcheck disable=SC2086
  $M inspect --format '{{index .Config.Labels "com.docker.compose.service"}} {{.Config.Image}} {{.Image}}' $c |
    grep -E '^[a-z]+ [^ @]+ [^ ]+$' | grep -v '^kern ' | sort
}
angaben() { # Paket -> Zeitpunkt, Version (oder -), Kennungen beim Anbieter
  local form='{{.Created}}' zeit rest   # Version nur, wenn das Paket sich selbst beschreibt; sonst waere es die des Grundsystems
  [ $M = docker ] || form='{{.Created.Unix}}'
  IFS='|' read -r zeit rest < <($M image inspect --format "$form"'|{{if index .Config.Labels "org.opencontainers.image.source"}}{{index .Config.Labels "org.opencontainers.image.version"}}{{end}}|{{range .RepoDigests}}{{.}} {{end}}' "$1" 2>/dev/null)
  [ -n "$zeit" ] || return 1
  [ $M != docker ] || zeit=$(date -d "$zeit" +%s 2>/dev/null || echo 0)
  local v=${rest%%|*}
  # whisper.cpp nennt seine Version nur im Namen der Programmbibliothek. Kurz hineinsehen, ohne Netz.
  if [ -z "$v" ] && [ "${2:-}" = whisper ]; then
    v=$(timeout 20 $M run --rm --network none --entrypoint find "$1" / -xdev -name 'libwhisper.so.*.*.*' </dev/null 2>/dev/null | head -1)
    v=${v##*.so.}
  fi
  [[ $v =~ ^[A-Za-z0-9._+-]+$ ]] || v=-
  echo "$zeit $v ${rest#*|}"
}
merken() { # laufender Stand, dazu der vorige, solange er aufgehoben ist
  local alt
  teile | while read -r teil paket id; do
    echo "$teil $paket $(angaben "$id" "$teil" || echo '0 -')"
    alt=$(angaben "localhost/$PROJEKT-vorher/$teil:alt" "$teil") && echo "vorher:$teil $paket $alt"
  done | ablegen pakete
}
probe() { # Zeilen wie "modell ok"; der Schlüssel steht nicht in der Prozessliste
  printf 'header = "Authorization: Bearer %s"\n' "$(wert NEXUS_API_KEY)" |
    curl -sf -m 90 -K - -X POST "http://127.0.0.1:$(wert KERN_PORT)/selbsttest"
}
gesund() { # Geht alles noch, was vorher ging? Nach dem Start braucht das Modell etwas.
  local ende=$((SECONDS + ${NEXUS_PRUEFZEIT:-300})) jetzt t fehlt
  while :; do
    jetzt=$(probe) && { fehlt=''; for t in $VORHER; do grep -qx "$t ok" <<<"$jetzt" || fehlt="$fehlt $t"; done
                        [ -n "$fehlt" ] || return 0; }
    [ $SECONDS -lt $ende ] || { echo "Geht nicht mehr:${fehlt:- die Box antwortet nicht}"; return 1; }
    sleep "${NEXUS_WARTEN:-5}"
  done
}
zurueck() { # alte Pakete bekommen ihren Namen wieder
  while read -r _ paket id; do $M tag "$id" "$paket" || echo "Achtung: $paket ließ sich nicht zurückstellen"; done <<<"$ALT"
}

if [ "${1:-}" = --merken ]; then merken; exit; fi
exec 8>daten/.update.sperre; flock -n 8 || { echo "Es läuft schon ein Update."; exit 1; }
ALT=$(teile)
[ -n "$ALT" ] || { echo "Die Box läuft nicht. Bitte zuerst ./start.sh"; melde fehler box; exit 1; }
trap 'melde fehler abgebrochen; zurueck; exit 1' INT TERM
melde laeuft laden
VORHER=$(probe | sed -n 's/^\([a-z]*\) ok$/\1/p')
[ -n "$VORHER" ] || { echo "Die Box antwortet gerade nicht, deshalb lässt sich ein Update nicht prüfen."; melde fehler box; exit 1; }

echo "Lade neue Versionen ..."
while read -r _ paket _; do
  $M pull "$paket" </dev/null || { echo "Herunterladen hat nicht geklappt, es bleibt alles beim Alten."; zurueck; melde fehler laden; exit 1; }
done <<<"$ALT"
NEU=''
while read -r teil paket id; do
  [ "$($M image inspect --format '{{.Id}}' "$paket" | sed 's/^sha256://')" = "${id#sha256:}" ] || NEU="$NEU $teil"
done <<<"$ALT"
if [ -z "$NEU" ]; then echo "Alles ist schon aktuell."; merken; melde fertig aktuell; exit 0; fi

# Der vorige Stand behält einen eigenen Namen, damit ihn kein Aufräumen löscht. Der vorvorige fällt weg.
while read -r teil _ id; do
  case " $NEU " in *" $teil "*)
    $M rmi "localhost/$PROJEKT-vorher/$teil:alt" >/dev/null 2>&1
    $M tag "$id" "localhost/$PROJEKT-vorher/$teil:alt";;
  esac
done <<<"$ALT"
echo "Starte neu mit neuen Versionen:$NEU"
melde laeuft starten
if ./start.sh --neustart 8>&- && melde laeuft pruefen && gesund; then
  echo "Fertig, alles läuft."; merken; melde fertig neu; exit 0
fi
echo "Mit den neuen Versionen läuft nicht alles. Hole den alten Stand zurück ..."
melde laeuft zurueck
zurueck
if ./start.sh --neustart 8>&- && gesund; then melde fehler zurueck; echo "Der alte Stand läuft wieder."
else melde fehler kaputt; echo "Auch der alte Stand läuft nicht richtig. Bitte das Protokoll ansehen: $M logs ${PROJEKT}_kern_1"; fi
merken
exit 1
