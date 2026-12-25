#!/usr/bin/env bash
# Macht update.sh das Richtige, auch wenn etwas schiefgeht? Mit nachgemachtem Docker, es wird nichts geladen.  ./update_test.sh
set -u
Q=$(cd "$(dirname "$0")/.." && pwd); T=$(mktemp -d); trap 'rm -rf "$T"' EXIT; mkdir -p "$T/bin"; gut=0; alle=0; export T
cat > "$T/bin/docker" <<'D'
#!/bin/bash
echo "$*" >> "$T/rufe"; b() { echo "$T/tags/$(tr '/:' '__' <<<"$1")"; }
case "$1 $2" in
  "compose version") ;;
  "compose up") [ ! -f "$T/startfehler" ] || { rm "$T/startfehler"; exit 1; }
    while read -r s p _; do echo "$s $p $(cat "$(b "$p")")"; done < "$T/laeuft" > "$T/l2"; mv "$T/l2" "$T/laeuft";;
  "ps -q") cut -d' ' -f1 "$T/laeuft";;
  "inspect --format") cat "$T/laeuft";;
  "image inspect") case "$4" in '{{.Id}}') cat "$(b "$5")";; *) case "$5" in *vorher*) [ -e "$(b "$5")" ] || exit 1;; esac; echo "2023-11-14T22:13:20Z|v1|x@$5";; esac;;
  pull*) [ ! -f "$T/ladefehler" ] || [ "$2" != "$(cat "$T/ladefehler")" ] || exit 1; n="$T/neu/$(basename "$(b "$2")")"; [ ! -f "$n" ] || cp "$n" "$(b "$2")";;
  tag*) echo "${2}" > "$(b "$3")";;
  rmi*) rm "$(b "$2")";;
esac
D
cat > "$T/bin/curl" <<'D'
#!/bin/bash
grep -q geheim || exit 9
[ ! -f "$T/stumm" ] || exit 7
grep -q '^llm.*kaputt' "$T/laeuft" && echo "modell fehler" || echo "modell ok"
[ -f "$T/ohne_piper" ] && echo "sprechen fehler" || echo "sprechen ok"
D
chmod +x "$T"/bin/*
neu() { rm -rf "$T"/{box,tags,neu,laeuft,rufe,ladefehler,startfehler,stumm,ohne_piper}; mkdir -p "$T"/{box/daten/steuerung,tags,neu,pci}
  cp "$Q"/{start.sh,update.sh,compose.yaml} "$T/box/"; sed 's/^NEXUS_API_KEY=.*/NEXUS_API_KEY=geheim/; s/^GRAFIK=.*/GRAFIK=amd/' "$Q/.env.beispiel" > "$T/box/.env"
  printf 'kern box_kern:latest sha256:k1\nllm a.io/llm:v sha256:l1\npiper b.io/piper:v sha256:p1\n' > "$T/laeuft"
  echo sha256:k1 > "$T/tags/box_kern_latest"; echo sha256:l1 > "$T/tags/a.io_llm_v"; echo sha256:p1 > "$T/tags/b.io_piper_v"; }
neues() { echo "$2" > "$T/neu/$1"; }
lauf() { AUS=$(cd "$T/box" && PATH="$T/bin:/usr/bin:/bin" HOME="$T" NEXUS_PCI="$T/pci" NEXUS_WARTEN=0.1 NEXUS_PRUEFZEIT=1 ./update.sh ${1:-} 2>&1); ENDE=$?; }
ok() { alle=$((alle+1)); if eval "$2"; then gut=$((gut+1)); else echo "FEHLER: $1 (Ende $ENDE) $(cat "$T/box/daten/steuerung/update.json" 2>/dev/null) $AUS"; fi; }
stand() { grep -q "\"zustand\":\"$1\",\"schritt\":\"$2\"" "$T/box/daten/steuerung/update.json"; }
neu; lauf; ok 'nichts Neues' '[ $ENDE = 0 ] && stand fertig aktuell && ! grep -q "compose up" "$T/rufe"'
ok 'Kern wird nie geladen' '! grep -q "pull box_kern" "$T/rufe"'
neu; neues a.io_llm_v sha256:l2; lauf; ok 'neu und gut' '[ $ENDE = 0 ] && stand fertig neu && grep -q "llm .*l2" "$T/laeuft"'
ok 'alter Stand aufgehoben' '[ "$(cat "$T"/tags/localhost_nexusbox-vorher_llm_alt)" = sha256:l1 ] && [ ! -e "$T"/tags/localhost_nexusbox-vorher_piper_alt ]'
ok 'Liste fuer die Webseite' '[ "$(cut -d" " -f1-3 "$T/box/daten/steuerung/pakete" | tr "\n" ";")" = "llm a.io/llm:v 1700000000;vorher:llm a.io/llm:v 1700000000;piper b.io/piper:v 1700000000;" ]'
ok 'Versionen in der Liste' 'grep -q "^llm .* v1 x@sha256:l2" "$T/box/daten/steuerung/pakete" && grep -q "^vorher:llm .* v1 x@" "$T/box/daten/steuerung/pakete"'
neu; neues a.io_llm_v sha256:kaputt; neues b.io_piper_v sha256:p2; lauf
ok 'kaputt: alles zurueck' '[ $ENDE = 1 ] && stand fehler zurueck && grep -q "llm .*l1" "$T/laeuft" && grep -q "piper .*p1" "$T/laeuft"'
neu; neues a.io_llm_v sha256:l2; echo b.io/piper:v > "$T/ladefehler"; lauf
ok 'Laden bricht ab: nichts veraendert' '[ $ENDE = 1 ] && stand fehler laden && ! grep -q "compose up" "$T/rufe" && [ "$(cat "$T/tags/a.io_llm_v")" = sha256:l1 ]'
neu; neues a.io_llm_v sha256:l2; touch "$T/startfehler"; lauf; ok 'Start scheitert: zurueck' '[ $ENDE = 1 ] && stand fehler zurueck && grep -q "llm .*l1" "$T/laeuft"'
neu; neues a.io_llm_v sha256:l2; touch "$T/ohne_piper"; lauf; ok 'was vorher schon fehlte, zaehlt nicht' '[ $ENDE = 0 ] && stand fertig neu'
neu; touch "$T/stumm"; lauf; ok 'Box antwortet nicht: nichts tun' '[ $ENDE = 1 ] && stand fehler box && ! grep -q "^pull" "$T/rufe"'
neu; : > "$T/laeuft"; lauf; ok 'Box aus' '[ $ENDE = 1 ] && stand fehler box'
neu; echo wichtig > "$T/ziel"; ln -s "$T/ziel" "$T/box/daten/steuerung/update.json"; lauf; ok 'folgt keinem Verweis' '[ "$(cat "$T/ziel")" = wichtig ] && stand fertig aktuell'
neu; echo '$(touch '"$T"'/boese)' > "$T/box/daten/steuerung/update"; lauf; ok 'Signal wird nicht ausgefuehrt' '[ ! -e "$T/boese" ]'
neu; (cd "$T/box"; exec 7>daten/.update.sperre; flock 7; sleep 3) & sleep .3; lauf; ok 'nie zwei zugleich' '[ $ENDE = 1 ] && [[ $AUS == *"schon ein Update"* ]]'; wait
echo "Update: $gut/$alle richtig"
