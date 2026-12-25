#!/usr/bin/env bash
# Macht der Helfer das Richtige, auch wenn etwas schiefgeht? Mit nachgemachtem Docker, es wird nichts geladen.  ./helfer_test.sh
set -u
Q=$(cd "$(dirname "$0")/.." && pwd); T=$(mktemp -d); trap 'rm -rf "${T:?}"' EXIT; mkdir -p "$T/bin"; gut=0; alle=0; export T
cat > "$T/bin/docker" <<'D'
#!/bin/bash
echo "$*" >> "$T/rufe"; b() { echo "$T/tags/$(tr '/:' '__' <<<"$1")"; }
case "$1" in
  compose) echo "VOLUME $MODELLE_VOLUME" >> "$T/rufe"; case "$*" in
    *" pull"*) [ ! -f "$T/ladefehler" ];;
    *" up -d"*) for f in "$T"/startfehler*; do [ ! -f "$f" ] || { grep -q "$(cat "$f")" <<<"$*" && { mv "$f" "$T/war"; exit 1; }; }; done
      while read -r s p _; do echo "$s $p $(cat "$(b "$p")")"; done < "$T/laeuft" > "$T/l2"; mv "$T/l2" "$T/laeuft";;
    esac;;
  run) [ ! -f "$T/ohne_toolkit" ];;
  ps) case "$*" in *service=helfer*) echo helfer1;; *service=kern*) echo kern1;; *) cut -d' ' -f1 "$T/laeuft";; esac;;
  inspect) case "$*" in *project*meinname) echo ix-nexus;; *Mounts*) echo ix-nexus_modelle;; *) cat "$T/laeuft";; esac;;
  image) case "$4" in '{{.Id}}') cat "$(b "$5")";; *) case "$5" in *vorher*) [ -e "$(b "$5")" ] || exit 1;; esac; echo "2023-11-14T22:13:20Z|v1|x@$5";; esac;;
  exec) [ ! -f "$T/stumm" ] || exit 7; grep -q '^llm.*kaputt' "$T/laeuft" && echo "modell fehler" || echo "modell ok"; echo "sprechen ok";;
  pull) [ ! -f "$T/ladefehler" ] || [ "$2" != "$(cat "$T/ladefehler")" ] || exit 1; n="$T/neu/$(basename "$(b "$2")")"; [ ! -f "$n" ] || cp "$n" "$(b "$2")";;
  tag) echo "$2" > "$(b "$3")";;
  rmi) unlink "$(b "$2")";;
esac
D
chmod +x "$T/bin/docker"; export PATH="$T/bin:$PATH" NEXUS_WARTEN=0.1 NEXUS_PRUEFZEIT=1
neu() { T0=$T; T=$(mktemp -d "$T0/fall.XXXX"); mkdir -p "$T"/{s,tags,neu}; export T NEXUS_STEUERUNG="$T/s"
  printf 'llm a.io/llm:v sha256:l1\npiper b.io/piper:v sha256:p1\n' > "$T/laeuft"; echo sha256:l1 > "$T/tags/a.io_llm_v"; echo sha256:p1 > "$T/tags/b.io_piper_v"; touch "$T/rufe"; }
fertig() { T=$T0; }
lauf() { AUS=$(NEXUS_HELFER_ORT="$Q/helfer"; export NEXUS_HELFER_ORT; source "$Q/helfer/helfer.sh"; HOSTNAME=meinname wer_bin_ich; KARTE=${1:-}; runde 2>&1); }
ok() { alle=$((alle+1)); if eval "$2"; then gut=$((gut+1)); else echo "FEHLER: $1 $(cat "$T"/s/*.json 2>/dev/null) $AUS"; fi; }
hw() { grep -q "\"zustand\":\"$1\",\"schritt\":\"$2\",\"karte\":\"$3\"" "$T/s/hardware.json"; }
stand() { grep -q "\"zustand\":\"$1\",\"schritt\":\"$2\"" "$T/s/update.json"; }
neu; echo 'amd laden' > "$T/s/karte"; lauf; ok 'nur laden' 'hw geladen pakete amd && ! grep -q " up " "$T/rufe" && [ ! -e "$T/s/karte" ]'; fertig
neu; echo 'nvidia start' > "$T/s/karte"; lauf; ok 'starten' 'hw fertig start nvidia && [ "$(cat "$T/s/karte_aktiv")" = nvidia ] && grep -q "teile.nvidia.yaml up -d" "$T/rufe"'
ok 'Liste fuer die Webseite' '[ "$(cut -d" " -f1-4 "$T/s/pakete" | tr "\n" ";")" = "llm a.io/llm:v 1700000000 v1;piper b.io/piper:v 1700000000 v1;" ]'; fertig
neu; echo 'nvidia start' > "$T/s/karte"; echo nvidia > "$T/startfehler"; lauf amd; ok 'geht nicht: alte Karte zurueck' 'hw fehler start nvidia && grep "^compose" "$T/rufe" | tail -1 | grep -q "teile.amd.yaml up -d" && [ ! -e "$T/s/karte_aktiv" ]'; fertig
neu; echo 'nvidia pruefen' > "$T/s/karte"; lauf; ok 'NVIDIA geprueft' 'hw geprueft "" nvidia && grep -q "nvidia.yaml pull llm" "$T/rufe" && ! grep -q " up " "$T/rufe" && [ -e "$T/s/nvidia.csv" ]'; fertig
neu; echo 'nvidia570 start' > "$T/s/karte"; lauf; ok 'fremder Projektname, alter Treiber' 'hw fertig start nvidia570 && grep -q "compose -p ix-nexus-teile .*teile.nvidia570.yaml up -d" "$T/rufe" && grep -q "^VOLUME ix-nexus_modelle" "$T/rufe"'; fertig
for w in pruefen laden start; do neu; echo "nvidia $w" > "$T/s/karte"; touch "$T/ohne_toolkit"; lauf; ok "ohne Toolkit: $w" 'hw fehler toolkit nvidia && ! grep -q "^compose" "$T/rufe"'; fertig; done
neu; echo 'amd start' > "$T/s/karte"; touch "$T/ladefehler"; lauf; ok 'Laden geht nicht' 'hw fehler pakete amd && ! grep -q " up " "$T/rufe"'; fertig
for w in 'quatsch start' '$(touch boese) start' '../amd start' ''; do neu; echo "$w" > "$T/s/karte"; lauf; ok "abgelehnt: $w" '! grep -qv "^inspect.*meinname" "$T/rufe" && [ ! -e "$T/s/karte" ]'; fertig; done
neu; echo 'amd start' > "$T/ziel"; ln -s "$T/ziel" "$T/s/karte"; lauf; ok 'folgt keinem Verweis' '! grep -qv "^inspect.*meinname" "$T/rufe" && [ -e "$T/ziel" ]'; fertig
neu; touch "$T/s/neustart"; lauf amd; ok 'Neustart' 'grep -q "force-recreate" "$T/rufe" && grep -q "restart -t 5 kern1" "$T/rufe"'; fertig
neu; touch "$T/s/neustart" "$T/s/update"; lauf; ok 'ohne Karte nichts tun' '! grep -qv "^inspect.*meinname" "$T/rufe"'; fertig
neu; touch "$T/s/update"; lauf amd; ok 'Update: nichts Neues' 'stand fertig aktuell && ! grep -q " up " "$T/rufe"'; fertig
neu; touch "$T/s/update"; echo sha256:l2 > "$T/neu/a.io_llm_v"; lauf amd; ok 'Update: gut' 'stand fertig neu && grep -q "llm .*l2" "$T/laeuft" && [ "$(cat "$T/tags/localhost_ix-nexus-vorher_llm_alt")" = sha256:l1 ] && grep -q "^vorher:llm" "$T/s/pakete"'; fertig
neu; touch "$T/s/update"; echo sha256:kaputt > "$T/neu/a.io_llm_v"; echo sha256:p2 > "$T/neu/b.io_piper_v"; lauf amd; ok 'Update kaputt: alles zurueck' 'stand fehler zurueck && grep -q "llm .*l1" "$T/laeuft" && grep -q "piper .*p1" "$T/laeuft"'; fertig
neu; touch "$T/s/update"; echo sha256:l2 > "$T/neu/a.io_llm_v"; echo b.io/piper:v > "$T/ladefehler"; lauf amd; ok 'Update: Laden bricht ab' 'stand fehler laden && ! grep -q " up " "$T/rufe" && [ "$(cat "$T/tags/a.io_llm_v")" = sha256:l1 ]'; fertig
neu; touch "$T/s/update"; echo sha256:l2 > "$T/neu/a.io_llm_v"; echo amd > "$T/startfehler"; lauf amd; ok 'Update: Start scheitert' 'stand fehler zurueck && grep -q "llm .*l1" "$T/laeuft"'; fertig
neu; touch "$T/s/update" "$T/stumm"; lauf amd; ok 'Update: Box antwortet nicht' 'stand fehler box && ! grep -q "^pull" "$T/rufe"'; fertig
echo "Helfer: $gut/$alle richtig"; [ $gut = $alle ]
