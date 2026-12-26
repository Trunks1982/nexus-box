# Nexus-Box: ausführliche Anleitung

Kurzfassung: [README](../README.md)

Lokaler, deutscher Sprachassistent für Home Assistant. Spracherkennung, Sprachmodell und Stimme laufen auf dem eigenen Rechner. Nach dem ersten Herunterladen braucht er kein Internet, außer für die Internetsuche (ab Werk aus) und Updates.

## Voraussetzungen
- Beliebiges Linux mit [Docker](https://docs.docker.com/engine/install/) (mit Compose), Prozessor von Intel oder AMD (64 Bit; ARM wie beim Raspberry Pi noch nicht)
- Grafikkarte mit 8 GB Speicher empfohlen. Getestet mit AMD. NVIDIA ist vorbereitet, aber **noch nicht auf einer echten Karte getestet**.
- Es geht auch ohne Grafikkarte, siehe unten
- etwa 10 GB Platz auf der Festplatte, mit NVIDIA mehr
- Home Assistant mit Geräten, die für Assist freigegeben sind

## Einrichten
1. Die Datei [`compose.yaml`](../compose.yaml) in einen leeren Ordner legen und dort starten:
   ```
   docker compose up -d
   ```
2. `http://<IP des Rechners>:8090` im Browser öffnen und die **Grafikkarte auswählen**. Die Box lädt dann selbst, was sie braucht, und zeigt den Fortschritt.
3. Danach führt der **Einrichtungs-Assistent** durch den Rest: Er prüft die Box, verbindet sie mit Home Assistant, trägt sie dort auf Knopfdruck ein und zeigt, welche Geräte freigegeben sind. Nur die Nexus-Integration installiert man selbst über HACS.

Beides findet man später unter *System* wieder, zum Beispiel nach dem Einbau einer anderen Karte.

### NVIDIA
Braucht den Treiber ab Version 570 und das *NVIDIA Container Toolkit*. Bei Treibern vor 580 nimmt die Box von selbst eine ältere, passende Spracherkennung. Fehlt etwas davon, merkt die Box das gleich nach der Auswahl und zeigt den passenden Befehl zum Kopieren. Er startet `treiber.sh` aus diesem Projekt und installiert beides (Ubuntu und Verwandte, Debian 12/13, Fedora, Nobara, Arch) und fragt vorher.

### Ohne Grafikkarte
Die Box nimmt dann ein kleineres Sprachmodell (Qwen3.5 2B). Nur bei dieser Auswahl gelten zusätzliche Regeln, die typische Fehler des kleinen Modells abfangen, zum Beispiel erfundene Stockwerke oder doppeltes Schalten. Klare Befehle und Fragen wie „Licht im Büro an“ oder „Temperatur im Schlafzimmer“ versteht die Box selbst, ohne Sprachmodell (auch mit Grafikkarte): Auf einem Ryzen 5 9600 (6 Kerne) war so ein Befehl samt Hören in 0,2 Sekunden erledigt. Alles andere geht an das Sprachmodell und dauert einige Sekunden. Von 118 Testsätzen führte die Box im letzten Lauf 114 richtig aus. Ein Teil der Sätze diente auch zum Verbessern. Bei allem, was an das Sprachmodell geht, ist die Box mit Grafikkarte schneller und genauer. Empfohlen sind mindestens 8 GB Arbeitsspeicher.

### Was die Box selbst entscheidet
Sie liest Treiber und Speicher der Karte aus und probiert, ob Whisper dort wirklich rechnet. Danach nimmt sie die beste Aufteilung, die läuft:
- ab etwa 6 GB Speicher: Sprachmodell (4B) und Whisper auf der Karte
- ab etwa 4 GB: Sprachmodell (4B) auf der Karte, Whisper auf dem Prozessor
- darunter: kleines Sprachmodell (2B) auf der Karte, Whisper auf dem Prozessor

Bei Intel-Grafik lässt sich der Speicher nicht auslesen, dort zählt nur die Probe.

### Spracherkennung wählen
Unter *Modell* stehen zwei zur Auswahl, der Wechsel geht im laufenden Betrieb:
- **[Parakeet Ultra](https://huggingface.co/moondream/parakeet-ultra)** von Moondream, eine Weiterentwicklung von NVIDIAs Parakeet v3, ist voreingestellt. Es läuft immer auf dem Prozessor und braucht keine NVIDIA-Karte. Auf einem Ryzen 5 9600 brauchte der Vorgänger v3 im Test 0,1 statt rund 2 Sekunden je Satz und machte bei 16 künstlich gesprochenen Sätzen nicht mehr Fehler als Whisper (medium). Es lädt einmalig 0,7 GB herunter und braucht etwa 1 GB Arbeitsspeicher. Es erkennt die Sprache selbst, sie lässt sich nicht festlegen.
- **Whisper** läuft je nach Rechner auf der Grafikkarte oder dem Prozessor.

Whisper bleibt immer bereit. Es hört zu, solange Parakeet noch lädt, nicht startet oder zu wenig Arbeitsspeicher frei ist. Wer selbst Whisper wählt, behält es auch nach Updates.

### TrueNAS
Unter *Apps*, *Discover Apps*, Menü (⋮), *Install via YAML* einen Namen wie `nexus-box` eingeben und den Inhalt der [`compose.yaml`](../compose.yaml) einfügen. Für NVIDIA vorher unter *Apps*, *Configuration*, *Settings* den Treiber einschalten (*Install NVIDIA Drivers*). Noch nicht auf einem echten TrueNAS getestet.

### Alles in einem eigenen Ordner speichern
Normalerweise legt Docker die Daten selbst ab. Sollen sie in einen bestimmten Ordner, in `compose.yaml` bei `kern` die Zeile `volumes` ändern, immer mit dem ganzen Pfad:
```yaml
    volumes: ["/mnt/pool/nexus-box/daten:/daten", "/mnt/pool/nexus-box/modelle:/models", "steuerung:/steuerung"]
```
Die Ordner und Schreibrechte legt die Box selbst an. In `daten` liegen Einstellungen, Stimmprofile und der Zugang zu Home Assistant, also gut für eine Sicherung.

### Podman
Zuerst `systemctl --user enable --now podman.socket`, dann neben die `compose.yaml` eine Datei `.env` legen mit `DOCKER_SOCK=/run/user/1000/podman/podman.sock` (1000 ist die eigene Benutzernummer, siehe `id -u`). Starten mit `podman-compose up -d`. Damit die Box nach dem Einschalten von selbst startet: `systemctl --user enable podman-restart.service` und `loginctl enable-linger`.

### Warum darf ein Teil der Box Docker steuern?
Der Container `helfer` startet die übrigen Teile passend zur gewählten Karte und macht Neustart und Updates. Dafür braucht er Zugriff auf Docker, und das bedeutet praktisch **volle Rechte auf dem Rechner**. Deshalb hat er selbst keinen Netzwerkzugang und nimmt von der Webseite nur feste Wörter an (Name der Karte, Neustart, Update). Die Webseite selbst kann Docker nicht steuern.

### Von Hand in Home Assistant eintragen
1. In Home Assistant über HACS die Integration *Nexus* von FutureProofHomes installieren (`https://github.com/FutureProofHomes/nexus-hacs-integration`). Die Box erscheint dann nach einem Neustart von Home Assistant unter *Geräte & Dienste* als entdeckt, ein Klick auf *Hinzufügen* genügt. Von Hand: Adresse `http://<IP>:8090/v1`, Schlüssel `sk-1`.
2. In den Einstellungen der Integration bei der Steuerung **nur** *Device control* (Assist) auswählen. Andere Punkte bringen Werkzeuge mit, die sich möglicherweise nicht an die Freigaben halten.
3. Spracherkennung und Stimme erscheinen dort ebenfalls als entdeckt (*Wyoming*), beide hinzufügen. Von Hand: zweimal die Integration **Wyoming**, Port 10300 (Spracherkennung) und Port 10200 (Stimme). Von selbst findet Home Assistant die Box nur im selben Netzwerk.
4. Unter *Sprachassistenten* einen neuen Assistenten mit diesen drei Teilen anlegen.
5. Empfohlen: die **Live-Verbindung** einrichten (siehe unten), dann werden Fragen nach Zuständen schneller beantwortet.

## Einstellungsseite
`http://<IP>:8090/` im Browser öffnen. Änderungen gelten sofort, ohne Neustart:
- **Übersicht:** Läuft alles, und wie schnell? Dazu Speicher, Auslastung und Stromverbrauch der Grafikkarte (AMD und NVIDIA)
- **Geräte:** alle freigegebenen Geräte mit Zustand und Uhrzeit der letzten Änderung (braucht die Live-Verbindung)
- **Stimmen:** anlernen, löschen, Strenge der Erkennung
- **Sprachgeräte:** Geräte direkt mit der Box verbinden (siehe unten)
- **Gelerntes:** was die Box sich aus Verbesserungen gemerkt hat, einzeln löschbar
- **Antworten:** Länge, schnelle Bestätigung, Grundanweisung, eigene Anweisung, Gedächtnis im Gespräch
- **Fähigkeiten:** Timer, Musik, Kalender, Skripte usw. ausschalten. Freigaben selbst werden nur in Home Assistant vergeben.
- **Modell:** Sprachmodell wechseln. Zur Auswahl steht, was als `.gguf` im Volume `modelle` der Box liegt (zum Beispiel `docker compose cp modell.gguf kern:/models/`, danach die Box neu starten).
- **Protokoll:** Was wurde gefragt, was hat die Box daraus gemacht, und wie lange dauerte jeder Schritt? Mit Bericht zum Weitergeben, wenn die Box langsam ist (siehe unten)
- **Technik:** Welche Modelle und Programme laufen (Name, Größe, Version), was gespeichert ist und was den Rechner verlässt
- **Updates:** nach neuen Versionen der Programme suchen und sie installieren (siehe unten)
- **System:** Live-Verbindung zu Home Assistant, Box neu starten, Schlüssel, Sicherung, Zurücksetzen

## Sicherung und Umzug
Auf der Einstellungsseite unter *System* bei *Sicherung und Umzug*: *Herunterladen* speichert Einstellungen, Stimmprofile und Gelerntes in einer Datei, *Einspielen* übernimmt sie auf derselben oder einer anderen Box.
- Nicht dabei sind der Zugang zu Home Assistant, die gewählte Grafikkarte und das Sprachmodell. Das richtet jede Box selbst ein.
- Beim Einspielen werden die Einstellungen und Stimmen mit gleichem Namen ersetzt. Andere Stimmen und anderes Gelerntes bleiben.
- Die Datei ist unverschlüsselt und enthält Stimmprofile, also nicht weitergeben. Wer den Schlüssel der Box kennt (`sk-1` kennt jeder), kann sie im Heimnetz auch herunterladen. Wer das nicht möchte, setzt einen eigenen Schlüssel.

## Ist die Box langsam?
Die Seite *Protokoll* zeigt die letzten 100 Anfragen mit allen Schritten: Sprache verstehen, Einlesen, Formulieren, Internetsuche, Ausführen in Home Assistant. Nach fünf Anfragen steht oben, was im Mittel am längsten dauert und was helfen könnte.
*Bericht herunterladen* speichert Zeiten, Schritte und Angaben zum Rechner (Prozessor, Speicher, Karte, Modell) in einer Datei. Sätze, Antworten, Gerätenamen und Adressen sind nicht enthalten, eigene Skripte stehen nur als „eigenes Werkzeug“ darin. Verschickt wird nichts, die Datei kann man einer Meldung auf [GitHub](https://github.com/Trunks1982/nexus-box/issues) beilegen.

## Autokorrektur
Kommt ein Name falsch an, vergleicht die Box ihn mit den Räumen und Geräten aus dem eigenen Home Assistant. Es muss nichts eingetragen werden.
- **Eindeutig:** „Mach Büro Rolloff zu“ wird zu „Mach Büro Rollo zu“. Dabei zählt auch, was möglich ist: Schließen lässt sich ein Rollo, keine Lampe.
- **Unklar:** Die Box fragt nach, zum Beispiel „Meinst du das Schlafzimmer oder das Kinderzimmer?“, und führt nach der Antwort den ganzen Satz aus.
- **Dazulernen** (ab Werk aus, unter *Gelerntes* einschalten): Beantwortete Nachfragen und gleich danach richtig wiederholte Sätze merkt sie sich, je nach Fall nach ein- oder zweimal. Musiknamen gehören dazu. Türen, Tore und Schlösser lernt sie nie. Gelernte Namen liegen nur auf diesem Rechner und sind noch nicht Teil der Sicherung.
- Im Versuch mit drei erfundenen Häusern und absichtlich schlechtem, künstlich gesprochenem Ton stieg die Zahl richtiger Sätze von 46 auf 54 von 132, keiner wurde schlechter. Mit echten Stimmen ist bisher nur wenig getestet.
- Geht nur auf Deutsch. Geräte sollten in Home Assistant so heißen, wie man sie ausspricht.

## Sprachgeräte direkt verbinden (optional)
Auf der Seite *Sprachgeräte* lassen sich Geräte, die über ESPHome in Home Assistant eingebunden sind, direkt mit der Box verbinden. Sie merkt dann selbst, wann der Satz zu Ende ist, und legt schneller los. Getestet mit Satellite1 und Home Assistant Voice PE.
- Nötig sind die Live-Verbindung und der Schlüssel des Geräts. Er liegt unverschlüsselt in `satelliten.json` im Volume `kern-daten`.
- Musik, Schalter und der gewählte Sprachassistent bleiben in Home Assistant. Timer am Gerät klingeln vermutlich nicht, solange es direkt verbunden ist.
- *Trennen* gibt das Gerät an Home Assistant zurück.

## Stimmen erkennen (optional)
Auf der Einstellungsseite unter *Stimmen* einen Namen eingeben, *Anlernen* klicken und am Sprachgerät sechs Sätze sagen. Danach weiß die Box, wer spricht, zum Beispiel bei „Was steht bei mir morgen an?“. Voraussetzung: Der Assistent in Home Assistant benutzt die Spracherkennung dieser Box (Port 10300).
- Gespeichert werden nur Zahlenwerte je Stimme, keine Aufnahmen. Löschen geht auf derselben Seite.
- Jedes Gerät klingt anders. Wer auch am Handy erkannt werden möchte, lernt dort mit demselben Namen noch einmal an.
- **Besser werden:** Unter *Wer war das?* stehen die letzten Sätze (nur Uhrzeit und Länge). Ein Tipp auf den richtigen Namen, und die Box lernt, wie jemand aus der Entfernung oder bei Hintergrundgeräuschen klingt. Von selbst lernt sie nicht weiter: Im Versuch hat sie dabei auch fremde Stimmen gelernt.
- Damit bestätigte Sätze nicht jeden zu dir machen, vergleicht die Box mit mitgelieferten Stimmabdrücken künstlicher Stimmen (Piper: mls, trainiert mit Multilingual LibriSpeech, CC BY 4.0, und thorsten, CC0).
- Bei sehr kurzen Sätzen bleibt die Stimme oft unbekannt.
- **Kein Schutz** für Türen oder Garage: Eine Aufnahme könnte die Erkennung täuschen.
- Bitte nur Stimmen von Personen anlernen, die einverstanden sind.

## Anpassen
- Einstellungsseite: alles für den Alltag
- `compose.yaml`: Schlüssel, Stimme, Ports
- `kern/regeln.yaml`: Verhalten, Beschreibungen für eigene Skripte. Nach Änderungen selbst bauen, siehe `compose.bauen.yaml`.
- Grundanweisung (Name, Tonfall, Regeln): Einstellungsseite unter *Antworten*. Der Anweisungstext in der Nexus-Integration wird dann nicht beachtet, außer *Grundanweisung der Box benutzen* ist ausgeschaltet.

Geräte, Räume und Personen kommen automatisch aus Home Assistant und müssen nirgends eingetragen werden.

## So arbeitet der Kern
- **Strukturierte Eingabe:** Der Raum des Sprachgeräts steht direkt beim Satz. Geräteliste und Zustände stehen in einer Zeile pro Gerät. Aus `on` bei einem Fenster wird „offen“.
- **Strukturierte Ausgabe:** Das Modell antwortet mit Werkzeugaufrufen. Der Kern prüft Räume, Namen und Richtung (auf/zu).
- **Keine leeren Behauptungen:** Sagt das Modell „ist eingeschaltet“, ohne etwas geschaltet zu haben, hakt der Kern nach.
- **Nichts erfinden:** Hat das Nachsehen nichts ergeben oder steckt eine Vermutung in der Antwort, sagt die Box ehrlich, dass sie es nicht weiß. Türen, Fenster und Rollos unterscheidet sie an der Geräteklasse aus Home Assistant.
- **Fragen schalten nichts:** Bei reinen Fragen werden Schaltbefehle des Modells verworfen. Ausnahme sind eigene, freigegebene Skripte.

## Live-Verbindung zu Home Assistant (optional)
Auf der Einstellungsseite unter *System* die Adresse von Home Assistant und einen Zugangsschlüssel eintragen (Home Assistant: Profil, *Sicherheit*, *Langlebige Zugriffstoken*; Konto mit Administrator-Rechten, sonst ist die Liste der Freigaben nicht lesbar). Home Assistant meldet der Box dann jede Änderung von selbst. Bei Fragen wie „Ist das Fenster offen?“ liegt der Zustand schon bereit, ein Schritt des Modells entfällt.
- „Hier ist es zu dunkel“: Das Modell bekommt gleich mit, welche Lampen im Raum an sind und wie hell.
- Wer den Schlüssel der Box kennt (`sk-1` kennt jeder), sieht auf der Seite *Geräte* die Zustände, auch wer zu Hause ist. In fremden oder offenen Netzen deshalb einen eigenen Schlüssel setzen.
- „Wo ist …?“: Ist jemand unterwegs, nennt die Box Straße und Ort. Dafür in Home Assistant den Sensor *Geocoded Location* aus der Companion App dieses Handys für Assist freigeben, am besten nur mit Einverständnis der Person. Er muss zum selben Handy gehören, das bei der Person als Verfolger eingetragen ist.
- Abonniert werden nur für Assist freigegebene Geräte. Geschaltet wird über diese Verbindung nie.
- Startet Home Assistant neu, verwirft die Box alle Zustände sofort und verbindet sich danach von selbst wieder. Bis dahin sieht sie wie bisher bei jeder Frage nach. Eine hängende Verbindung (Stromausfall) fällt nach gut 20 Sekunden auf.
- Der Schlüssel liegt nur auf diesem Rechner (`zuhause.json` im Volume `kern-daten`, unverschlüsselt) und wird von der Webseite nicht angezeigt. Er gilt für ganz Home Assistant: *Trennen* löscht ihn auf der Box, ungültig wird er erst durch Löschen in Home Assistant.

## Musik und Radio (optional)
Mit [Music Assistant](https://www.music-assistant.io) in Home Assistant geht „Spiel Radio Paradise in der Küche“ oder „Spiel was von Queen“. Dafür die Lautsprecher aus Music Assistant für Assist freigeben und ihrem **Gerät** den richtigen Raum geben, am besten nur einen je Raum. Ohne genannten Raum spielt es dort, wo das Sprachgerät steht.
- **Namen richtig verstehen:** Bei Musikwünschen hört die Box den Satz ein zweites Mal, mit Musiknamen als Hilfe: rund 360 bekannte Interpreten und Sender und alles aus der eigenen Bibliothek. So wird „Spiel Katie Perry“ zu „Spiel Katy Perry“. Die Bibliothek wird nur gelesen und bleibt im Arbeitsspeicher.
- **Sucht selbst weiter:** Klingt kein Treffer wie das Gehörte, probiert sie eine andere Schreibweise.
- **Lernt dazu** (wenn unter *Gelerntes* eingeschaltet): Klappt ein ähnlich klingender Name, merkt sie ihn sich. Fand sie nichts, reicht es, den Wunsch innerhalb von zwei Minuten noch einmal zu sagen.
- Grenzen: Gibt es den falsch gehörten Namen wirklich, spielt sie ihn. Daraus lernt sie noch nichts.

## Internetsuche (optional)
Ab Werk aus, einschalten auf der Einstellungsseite unter *Fähigkeiten*. Die Box sucht dann bei aktuellen Themen und Wissensfragen über den mitgelieferten Suchdienst [SearXNG](https://docs.searxng.org) und liest die besten Seiten.
- Suchwörter gehen an Suchmaschinen (zum Beispiel DuckDuckGo, Google, Brave; welche gerade wirklich benutzt werden, steht auf der Seite *Technik*), gefundene Seiten sehen die Internetadresse des Anschlusses. Namen von Personen aus Home Assistant und des erkannten Sprechers werden vorher entfernt.
- Die Antwort entsteht getrennt von der Haussteuerung: Text von Internetseiten kann nichts schalten. Adressen im Heimnetz ruft die Box nicht auf.
- „Spiel das neueste Album von …“: Das Erscheinungsdatum kommt aus Apples öffentlicher Musiksuche (ohne Anmeldung, gesendet wird nur der Interpret). Anderes Land: `NEXUS_LAND`, Vorgabe `DE`.
- Antworten können trotzdem falsch sein. Welche Suchmaschinen gefragt werden, steht in `helfer/teile.yaml`.

## Updates
Von selbst wird nichts installiert. Auf der Einstellungsseite unter *Updates* nachsehen und auf *Aktualisieren* klicken.
- Aktualisiert werden llama.cpp, whisper.cpp, Piper und SearXNG. Sprachmodelle nicht. Parakeet steht mit in der Liste, steckt aber in der Box selbst und wird mit ihr neu. Die Box selbst: `docker compose pull && docker compose up -d`.
- Vorher und nachher macht die Box einen Selbsttest: Das Modell muss einen Beispielsatz verstehen, und die Box spricht einen Satz und hört sich selbst zu, ohne Lautsprecher. Geht danach etwas nicht mehr, das vorher ging, kommen die alten Versionen zurück.
- Die Seite zeigt zu jedem Programm die installierte Version, die vor dem letzten Update und die neue. whisper.cpp nummeriert seine Pakete nicht: Bei einer neuen Fassung steht dort die Kennung des Programmstands (wie `c331e9c`), die Nummer kommt nach dem Update dazu.
- Die vorigen Pakete bleiben als `localhost/nexusbox-vorher/…` gespeichert und brauchen Platz, bis das übernächste Update sie ersetzt.
- Beim Nachsehen erfahren GitHub und Docker Hub die Internetadresse des Anschlusses und die Namen der Programme. *Täglich nach Updates sehen* ist ab Werk aus.
- Wer den Schlüssel der Box kennt, kann auch ein Update starten.

## Was der Einrichtungs-Assistent in Home Assistant anlegt
Erst nach dem Klick auf *Eintragen*, und nur, was noch fehlt: zweimal *Wyoming*, einmal *Nexus* und den Sprachassistenten *Nexus-Box*. Auf Wunsch wird er der Standard-Assistent. Alles lässt sich dort wieder löschen.
- Als Adresse nimmt die Box nur ihre eigene an, damit niemand im Netzwerk Gesprochenes umleiten kann. Erreicht Home Assistant die Box unter einer anderen Adresse, gehört die als `BOX_ADRESSE` in `compose.yaml`.

## Datenschutz und Sicherheit
- *Aus Verbesserungen lernen* ist ab Werk aus. Eingeschaltet speichert die Box falsch verstandene Sätze und was gemeint war nur auf diesem Rechner (`gelernt.json`, `verhoerer.json` und `musiknamen.json` im Volume `kern-daten`).
- Sätze, Antworten und Gerätenamen stehen nur im Protokoll, wenn *Gesprochenes mitschreiben* eingeschaltet ist (oder mit `NEXUS_LOG=DEBUG` beim Kern). Die Seite *Protokoll* vergisst alles beim Neustart, das Protokoll von Docker bleibt länger. Wer den Schlüssel der Box kennt, kann die Seite lesen.
- Der Standard-Schlüssel `sk-1` ist allgemein bekannt und schützt nicht. Wer im Netzwerk ist, kann das Sprachmodell mitbenutzen und die Einstellungen der Box ändern, aber darüber nichts direkt im Haus schalten. Eigener Schlüssel: in `compose.yaml` als `NEXUS_API_KEY` eintragen und `MDNS` auf 0 stellen, danach die Box von Hand hinzufügen.
- Der Kern merkt sich lokal die letzte Geräteliste, damit er sie beim Start einlesen kann. Gespräche speichert er nicht.
- Spracherkennung und Stimme (Wyoming) kennen keinen, deshalb die Ports nicht ins Internet freigeben.

## Testen
`bench/` enthält ein erfundenes Haus und schaltet nichts Echtes. Aufruf siehe `bench/pruefstand.py`.

## Grenzen
- Wissensfragen kann ein kleines Modell nicht zuverlässig beantworten, mit Internetsuche etwas besser.
- Verhörte Wörter („Nicht an“ statt „Licht an“) werden nicht immer richtig gedeutet.
