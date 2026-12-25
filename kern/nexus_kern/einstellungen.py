"""Einstellungen der Webseite: liegen in /daten/einstellungen.json und gelten sofort, ohne Neustart."""
from __future__ import annotations

import json
import logging
import re
from pathlib import Path

LOG = logging.getLogger('nexus_kern')

LAENGEN = {'kurz': (2, 'Antworte möglichst in einem einzigen kurzen Satz.'), 'normal': (3, ''),
           'ausfuehrlich': (6, 'Du darfst etwas ausführlicher antworten, höchstens fünf Sätze.')}

# Abschaltbare Faehigkeiten: Kennung -> (Titel, Erklaerung, Muster fuer den Kurznamen des Werkzeugs)
GRUPPEN = {
    'timer': ('Timer', 'Stellen, ändern und abfragen', r'Hass\w*Timer\w*'),
    'medien': ('Musik und Fernseher', 'Abspielen, Pause, Lautstärke', r'HassMedia\w*|HassSetVolume\w*|search_media|play_media'),
    'kalender': ('Kalender', 'Termine vorlesen', r'get_events'),
    'spaeter': ('Später ausführen', '„Mach in 10 Minuten das Licht aus“', r'schedule_command'),
    'licht': ('Lichtfarbe und Helligkeit', 'An und aus geht immer', r'HassLightSet'),
    'rollos': ('Rollo-Position', 'Prozent und Anhalten; auf und zu geht immer', r'HassSetPosition|HassStopMoving'),
    'listen': ('Listen', 'Einkaufs- und Aufgabenlisten', r'HassList\w*|HassShopping\w*|\w*get_items'),
    'klima': ('Heizung und Klima', 'Temperatur einstellen', r'HassClimate\w*'),
    'durchsage': ('Durchsagen', 'Nachricht auf anderen Sprachgeräten', r'broadcast|HassBroadcast'),
}
PROMPT = (Path(__file__).parent / 'prompt.txt').read_text(encoding='utf-8').strip()  # Grundanweisung, auf der Webseite aenderbar
MAX_PROMPT = 8000
IMMER = {'HassTurnOn', 'HassTurnOff', 'GetLiveContext', 'GetDateTime'}


def gruppe(werkzeug: str) -> str | None:
    """Kennung zum vollen Werkzeugnamen; None = immer an."""
    if werkzeug.startswith('script__'):
        return werkzeug
    name = werkzeug.split('__')[-1]
    if name in IMMER:
        return None
    return next((k for k, (_, _, muster) in GRUPPEN.items() if re.fullmatch(muster, name)), werkzeug)


class Einstellungen:
    def __init__(self, datei: Path | None, vorgabe: dict | None = None):
        self.datei = datei
        self.vorgabe = {'laenge': 'normal', 'anweisung': '', 'verlauf': 2, 'stimmen': True, 'schwelle': 0.53,
                        'mitschreiben': False, 'lernen': False, 'internet': False, 'update_suche': False, 'bestaetigung': True, 'prompt_box': True, 'prompt': '', 'aus': [], **(vorgabe or {})}
        self.vorgabe['verlauf'] = min(5, max(0, int(self.vorgabe['verlauf'])))
        self.vorgabe['schwelle'] = min(0.75, max(0.4, float(self.vorgabe['schwelle'])))
        self.werte = dict(self.vorgabe)
        try:
            gelesen = json.loads(datei.read_text()) if datei else {}
        except (OSError, ValueError):
            gelesen = {}
        for k, v in (gelesen.items() if isinstance(gelesen, dict) else ()):
            try:
                self.werte.update(self.pruefen({k: v}))
            except ValueError as e:
                LOG.warning('Einstellung uebergangen: %s', e)

    @staticmethod
    def pruefen(neu: dict) -> dict:
        """Nur bekannte Felder mit erlaubten Werten; sonst ValueError mit verstaendlichem Text."""
        if not isinstance(neu, dict):
            raise ValueError('Ungültige Einstellungen.')
        out = {}
        for k, v in neu.items():
            zahl = isinstance(v, (int, float)) and not isinstance(v, bool)
            if k == 'laenge' and isinstance(v, str) and v in LAENGEN:
                out[k] = v
            elif k == 'anweisung' and isinstance(v, str):
                if len(v.strip()) > 500:
                    raise ValueError('Die eigene Anweisung darf höchstens 500 Zeichen haben.')
                out[k] = v.strip()
            elif k == 'prompt' and isinstance(v, str):
                v = v.replace('\r\n', '\n').strip()
                if len(v) > MAX_PROMPT:
                    raise ValueError(f'Die Grundanweisung darf höchstens {MAX_PROMPT} Zeichen haben.')
                if re.search(r'^\s*(Static Context:|- names:)', v, re.M):
                    raise ValueError('Bitte ohne die Geräteliste, die kommt von selbst aus Home Assistant.')
                out[k] = '' if v == PROMPT else v  # '' = mitgelieferter Text, wird mit der Box aktualisiert
            elif k == 'verlauf' and zahl and v in range(6):
                out[k] = int(v)
            elif k == 'schwelle' and zahl and 0.4 <= v <= 0.75:
                out[k] = round(float(v), 2)
            elif k in ('stimmen', 'mitschreiben', 'lernen', 'internet', 'update_suche', 'bestaetigung', 'prompt_box') and isinstance(v, bool):
                out[k] = v
            elif k == 'aus' and isinstance(v, list) and len(v) <= 300 and all(isinstance(x, str) and len(x) <= 200 for x in v):
                out[k] = sorted({x for x in v if x.split('__')[-1] not in IMMER or x.startswith('script__')})
            else:
                raise ValueError(f'Ungültiger Wert für „{str(k)[:40]}“.')
        return out

    def aendern(self, neu: dict) -> set[str]:
        """Prueft alles, speichert, uebernimmt dann. -> geaenderte Felder"""
        neu = self.pruefen(neu)
        werte = {**self.werte, **neu}
        geaendert = {k for k in werte if werte[k] != self.werte[k]}
        if geaendert and self.datei:
            tmp = self.datei.with_suffix('.neu')
            tmp.touch(mode=0o600)
            # nur Abweichungen speichern, damit neue Vorgaben spaeter weiter wirken
            tmp.write_text(json.dumps({k: v for k, v in werte.items() if v != self.vorgabe[k]}, ensure_ascii=False))
            tmp.replace(self.datei)
        self.werte = werte
        return geaendert

    # ---------- Wirkung ----------
    def erlaubt(self, werkzeug: str) -> bool:
        return gruppe(werkzeug) not in self.werte['aus']

    def grundanweisung(self, system: str) -> str:
        """Ersetzt den Text aus der Nexus-Integration durch den der Box. Was Home Assistant selbst dahinter schreibt, bleibt."""
        if not self.werte['prompt_box']:
            return system
        stellen = [i for x in ('You ARE equipped to answer questions', 'Static Context:') if (i := system.find(x)) >= 0]
        if not stellen:
            return system  # unbekannter Aufbau: nichts wegwerfen
        return (self.werte['prompt'] or PROMPT) + '\n' + system[min(stellen):]

    @property
    def max_saetze(self) -> int:
        return LAENGEN[self.werte['laenge']][0]

    @property
    def zusatz(self) -> str:
        teile = [LAENGEN[self.werte['laenge']][1], self.werte['anweisung']]
        return ''.join('\n\n' + t for t in teile if t)

    def faehigkeiten(self, tools: list[dict]) -> list[dict]:
        """Was Home Assistant freigibt, zusammengefasst fuer die Webseite."""
        out = {}
        for t in tools:
            fn = t.get('function', t)
            k = gruppe(fn['name'])
            if k is None or k in out:
                continue
            if k in GRUPPEN:
                titel, text, art = GRUPPEN[k][0], GRUPPEN[k][1], 'gruppe'
            else:
                titel = fn['name'].split('__')[-1].replace('_', ' ')
                text = ' '.join((fn.get('description') or '').split())[:140]
                art = 'skript' if k.startswith('script__') else 'sonstiges'
            out[k] = {'id': k, 'titel': titel, 'text': text, 'art': art, 'an': k not in self.werte['aus']}
        reihe = list(GRUPPEN)
        return sorted(out.values(), key=lambda x: (reihe.index(x['id']) if x['id'] in GRUPPEN else 99, x['titel'].lower()))
