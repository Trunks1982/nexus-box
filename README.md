# Nexus-Box

Lokaler, deutscher Sprachassistent für Home Assistant. Spracherkennung, Sprachmodell und Stimme laufen auf dem eigenen Rechner, ohne Cloud.

![Oberfläche der Nexus-Box mit Beispieldaten](docs/oberflaeche.png)

*Einstellungsseite im Browser, hier mit Beispieldaten*

## Was sie kann
- **Haus steuern:** Licht, Rollos und andere freigegebene Geräte, dazu Fragen wie „Ist das Fenster offen?“. Klare Befehle versteht sie ohne Sprachmodell.
- **Autokorrektur:** Falsch gehörte Raum- und Gerätenamen vergleicht sie mit deinem Home Assistant. Ist etwas unklar, fragt sie nach.
- **Musik und Radio** über Music Assistant. Sie versteht Interpreten besser und sucht selbst weiter, wenn nichts passt.
- **Dazulernen:** Was du richtigstellst, merkt sie sich (ab Werk aus, einschalten unter *Gelerntes*).
- **Stimmen erkennen**, **Sprachgeräte direkt verbinden** (ESPHome) und auf Wunsch **Internetsuche**.

## Voraussetzungen
- Linux mit [Docker](https://docs.docker.com/engine/install/) (mit Compose), Prozessor von Intel oder AMD (kein Raspberry Pi)
- Empfohlen: Grafikkarte mit 8 GB Speicher. Getestet mit AMD, NVIDIA **noch nicht auf einer echten Karte**. Ohne Grafikkarte geht es auch, dann langsamer und ungenauer.
- mindestens 8 GB Arbeitsspeicher, etwa 10 GB Festplatte, mit NVIDIA mehr
- Home Assistant mit Geräten, die für Assist freigegeben sind

## Einrichten
1. Die Datei [`compose.yaml`](compose.yaml) in einen leeren Ordner legen und dort starten:
   ```
   docker compose up -d
   ```
2. `http://<IP des Rechners>:8090` im Browser öffnen und die **Grafikkarte auswählen**. Die Box lädt dann selbst, was sie braucht.
3. Der **Einrichtungs-Assistent** führt durch den Rest. Nur die [Nexus-Integration](https://github.com/FutureProofHomes/nexus-hacs-integration) installiert man selbst über HACS.

**Aktualisieren:** `docker compose pull && docker compose up -d`

NVIDIA, TrueNAS, Podman, eigener Speicherordner und alle Funktionen im Einzelnen: **[ausführliche Anleitung](docs/ANLEITUNG.md)**

## Sicherheit und Datenschutz
- Ins Internet geht die Box zum Herunterladen und nur auf Wunsch für Internetsuche und Updates. Music Assistant hat eigene Verbindungen.
- Der Standard-Schlüssel `sk-1` ist allgemein bekannt und **schützt nicht**. Wer im Netzwerk ist, kann damit die Einstellungen ändern und Gerätezustände sehen. Einen eigenen setzt man in `compose.yaml` (`NEXUS_API_KEY`). Die Ports nie ins Internet freigeben.
- Der Container `helfer` steuert Docker und hat damit praktisch **volle Rechte auf dem Rechner**. [Warum das so ist](docs/ANLEITUNG.md#warum-darf-ein-teil-der-box-docker-steuern)
- Die Stimmerkennung ist **kein Schutz** für Türen oder Garage.
- Mehr dazu: [Datenschutz und Sicherheit](docs/ANLEITUNG.md#datenschutz-und-sicherheit)

## Grenzen
- Nur auf Deutsch.
- Wissensfragen kann ein kleines Modell nicht zuverlässig beantworten.
- Verhörte Wörter und Musiknamen werden nicht immer richtig gedeutet. Mit echten Stimmen ist die Autokorrektur bisher wenig getestet.

## Unterstützen
Wenn dir die Box gefällt: [Spenden über PayPal](https://www.paypal.com/donate/?hosted_button_id=H94LZRQW9PFQ4)

## Lizenz
[MIT](LICENSE). Die Programme und Modelle, die die Box herunterlädt, haben eigene Lizenzen; das Sprachmodell zeigt seine auf der Seite *Technik*. Parakeet Ultra stammt von Moondream und beruht auf Parakeet TDT 0.6B v3 von NVIDIA (beide [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)), genutzt wird die [verkleinerte Fassung für sherpa-onnx](https://huggingface.co/csukuangfj/sherpa-onnx-nemo-parakeet-tdt-0.6b-ultra-int8).

Dies ist ein unabhängiges Projekt und gehört nicht zu FutureProofHomes oder Home Assistant. Es benutzt die Nexus-Integration von FutureProofHomes, um mit Home Assistant zu sprechen.
