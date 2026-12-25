# Nexus-Box

Lokaler, deutscher Sprachassistent für Home Assistant. Spracherkennung, Sprachmodell und Stimme laufen auf dem eigenen Rechner. Nach dem ersten Herunterladen braucht er kein Internet, außer die Internetsuche ist eingeschaltet.

## Voraussetzungen
- Linux-Rechner mit Docker (mit Compose) oder `podman-compose`
- Grafikkarte mit 8 GB Speicher. Mit weniger Speicher kann die Spracherkennung auf dem Prozessor laufen (siehe `compose.prozessor.yaml`). Getestet mit AMD (Vulkan). Die Karte wird bei jedem Start selbst erkannt.
- NVIDIA: Fehlt der Treiber, bietet `./einrichten.sh` den neuesten stabilen samt *NVIDIA Container Toolkit* an (Ubuntu und Verwandte, Debian 12/13, Fedora, Nobara, Arch; einzeln mit `./treiber.sh`). Danach hält ihn das normale System-Update aktuell. Diese Variante ist **noch nicht auf einer echten NVIDIA-Karte getestet**.
- Home Assistant mit Geräten, die für Assist freigegeben sind

## Einrichten
1. `./einrichten.sh` starten. Später genügt `./start.sh`, zum Beispiel nach Änderungen an `.env`. Wer lieber direkt `docker compose up -d` benutzt: Das geht nach der ersten Einrichtung auch, nur wird die Grafikkarte dann nicht neu erkannt. Mit Podman zusätzlich `--autostart`, damit die Box nach der Anmeldung von selbst startet.
2. `http://<IP>:8090/` im Browser öffnen. Beim ersten Mal führt ein **Einrichtungs-Assistent** durch alles Weitere: Er prüft die Box, verbindet sie mit Home Assistant, trägt sie dort auf Knopfdruck ein und zeigt, welche Geräte freigegeben sind. Nur die Nexus-Integration installiert man selbst über HACS. Später steht er unter *System*.

Wer lieber alles von Hand macht:

2. In Home Assistant über HACS die Integration *Nexus* von FutureProofHomes installieren (`https://github.com/FutureProofHomes/nexus-hacs-integration`). Die Box erscheint dann unter *Geräte & Dienste* als gefunden, ein Klick auf *Hinzufügen* genügt. Von Hand: Adresse `http://<IP>:8090/v1`, Schlüssel `sk-1`.
3. In den Einstellungen der Integration bei der Steuerung **nur** *Device control* (Assist) auswählen. Andere Punkte bringen Werkzeuge mit, die sich möglicherweise nicht an die Freigaben halten.
4. Zweimal die Integration **Wyoming** hinzufügen: Port 10300 (Spracherkennung) und Port 10200 (Stimme).
5. Unter *Sprachassistenten* einen neuen Assistenten mit diesen drei Teilen anlegen.
6. Empfohlen: die **Live-Verbindung** einrichten (siehe unten), dann werden Fragen nach Zuständen schneller beantwortet.

## Einstellungsseite
`http://<IP>:8090/` im Browser öffnen. Änderungen gelten sofort, ohne Neustart:
- **Übersicht:** Läuft alles, und wie schnell? Dazu Speicher, Auslastung und Stromverbrauch der Grafikkarte (AMD und NVIDIA)
- **Geräte:** alle freigegebenen Geräte mit Zustand und Uhrzeit der letzten Änderung (braucht die Live-Verbindung)
- **Stimmen:** anlernen, löschen, Strenge der Erkennung
- **Antworten:** Länge, schnelle Bestätigung, Grundanweisung, eigene Anweisung, Gedächtnis im Gespräch
- **Fähigkeiten:** Timer, Musik, Kalender, Skripte usw. ausschalten. Freigaben selbst werden nur in Home Assistant vergeben.
- **Modell:** Sprachmodell wechseln. Zur Auswahl steht, was als `.gguf` im Ordner `models/` liegt (nach dem Hinzufügen die Box neu starten).
- **Technik:** Welche Modelle und Programme laufen (Name, Größe, Version), was gespeichert ist und was den Rechner verlässt
- **Updates:** nach neuen Versionen der Programme suchen und sie installieren (siehe unten)
- **System:** Live-Verbindung zu Home Assistant, Box neu starten, Schlüssel, Mitschreiben zur Fehlersuche, Zurücksetzen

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
- `.env`: Modell, Stimme, Ports
- `kern/regeln.yaml`: Verhalten, Beschreibungen für eigene Skripte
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

## Internetsuche (optional)
Ab Werk aus, einschalten auf der Einstellungsseite unter *Fähigkeiten*. Die Box sucht dann bei aktuellen Themen und Wissensfragen über den mitgelieferten Suchdienst [SearXNG](https://docs.searxng.org) und liest die besten Seiten.
- Suchwörter gehen an Suchmaschinen (zum Beispiel DuckDuckGo, Google, Brave; welche gerade wirklich benutzt werden, steht auf der Seite *Technik*), gefundene Seiten sehen die Internetadresse des Anschlusses. Namen von Personen aus Home Assistant und des erkannten Sprechers werden vorher entfernt.
- Die Antwort entsteht getrennt von der Haussteuerung: Text von Internetseiten kann nichts schalten. Adressen im Heimnetz ruft die Box nicht auf.
- „Spiel das neueste Album von …“: Das Erscheinungsdatum kommt aus Apples öffentlicher Musiksuche (ohne Anmeldung, gesendet wird nur der Interpret). Anderes Land: `NEXUS_LAND`, Vorgabe `DE`.
- Antworten können trotzdem falsch sein. Welche Suchmaschinen gefragt werden, steht in `suche/settings.yml`.

## Updates
Von selbst wird nichts installiert. Auf der Einstellungsseite unter *Updates* nachsehen und auf *Aktualisieren* klicken, oder `./update.sh` starten.
- Aktualisiert werden llama.cpp, whisper.cpp, Piper und SearXNG. Sprachmodelle und die Box selbst (Ordner `kern`) nicht.
- Vorher und nachher macht die Box einen Selbsttest: Das Modell muss einen Beispielsatz verstehen, und die Box spricht einen Satz und hört sich selbst zu, ohne Lautsprecher. Geht danach etwas nicht mehr, das vorher ging, kommen die alten Versionen zurück.
- Die Seite zeigt zu jedem Programm die installierte Version, die vor dem letzten Update und die neue. whisper.cpp nummeriert seine Pakete nicht: Bei einer neuen Fassung steht dort die Kennung des Programmstands (wie `c331e9c`), die Nummer kommt nach dem Update dazu.
- Die vorigen Pakete bleiben als `localhost/nexusbox-vorher/…` gespeichert und brauchen Platz, bis das übernächste Update sie ersetzt.
- Beim Nachsehen erfahren GitHub und Docker Hub die Internetadresse des Anschlusses und die Namen der Programme. *Täglich nach Updates sehen* ist ab Werk aus.
- Wer den Schlüssel der Box kennt, kann auch ein Update starten.

## Was der Einrichtungs-Assistent in Home Assistant anlegt
Erst nach dem Klick auf *Eintragen*, und nur, was noch fehlt: zweimal *Wyoming*, einmal *Nexus* und den Sprachassistenten *Nexus-Box*. Auf Wunsch wird er der Standard-Assistent. Alles lässt sich dort wieder löschen.
- Als Adresse nimmt die Box nur ihre eigene an, damit niemand im Netzwerk Gesprochenes umleiten kann. Erreicht Home Assistant die Box unter einer anderen Adresse, gehört die als `BOX_ADRESSE` in `.env`.

## Datenschutz und Sicherheit
- *Aus Verbesserungen lernen* ist ab Werk aus. Eingeschaltet speichert die Box falsch verstandene Sätze und was gemeint war nur auf diesem Rechner (`gelernt.json` im Volume `kern-daten`).
- Gesprochenes steht nur im Protokoll, wenn *Gesprochenes mitschreiben* eingeschaltet ist (oder `NEXUS_LOG=DEBUG`).
- Der Standard-Schlüssel `sk-1` ist allgemein bekannt und schützt nicht. Wer im Netzwerk ist, kann das Sprachmodell mitbenutzen und die Einstellungen der Box ändern, aber darüber nichts direkt im Haus schalten. Eigener Schlüssel: `./einrichten.sh --eigener-schluessel`, danach die Box von Hand hinzufügen.
- Der Kern merkt sich lokal die letzte Geräteliste, damit er sie beim Start einlesen kann. Gespräche speichert er nicht.
- Spracherkennung und Stimme (Wyoming) kennen keinen, deshalb die Ports nicht ins Internet freigeben.

## Testen
`bench/` enthält ein erfundenes Haus und schaltet nichts Echtes. Aufruf siehe `bench/pruefstand.py`.

## Grenzen
- Wissensfragen kann ein kleines Modell nicht zuverlässig beantworten, mit Internetsuche etwas besser.
- Verhörte Wörter („Nicht an“ statt „Licht an“) werden nicht immer richtig gedeutet.
