"""Seite „Protokoll“: Was wurde gefragt, was hat die Box daraus gemacht, und wo blieb die Zeit?

Nur im Arbeitsspeicher, nach einem Neustart leer. Saetze, Antworten und Geraetenamen nur, wenn „Gesprochenes mitschreiben“ an ist.
Ein Satz sind oft mehrere Anfragen: Box waehlt Werkzeug -> Home Assistant fuehrt aus -> Box antwortet. Sie werden zusammengefasst.
"""
from __future__ import annotations

import json
import os
import re
import time
from collections import deque
from contextlib import contextmanager
from contextvars import ContextVar

from .einstellungen import GRUPPEN, gruppe

MAX = 100
FENSTER = 120  # Sekunden: spaeter gehoert ein Werkzeug-Ergebnis nicht mehr dazu
TEILE = ('hoeren', 'lesen', 'schreiben', 'internet', 'ha', 'sonst')
HAUPT = 'Entscheiden'
_lauf: ContextVar[dict | None] = ContextVar('lauf', default=None)


def modellruf(wofuer: str, sekunden: float, roh: dict | None) -> None:
    """Ein Aufruf des Sprachmodells in der laufenden Anfrage. Ausserhalb (Vorwaermen) wird nichts notiert."""
    if (l := _lauf.get()) is None:
        return
    t = (roh or {}).get('timings') or {}
    l['schritte'].append({'art': 'modell', 'was': wofuer, 'dauer': round(sekunden, 3), 'lesen': round((t.get('prompt_ms') or 0) / 1000, 3),
                          'schreiben': round((t.get('predicted_ms') or 0) / 1000, 3), 'neu': t.get('prompt_n'), 'bekannt': t.get('cache_n'), 'geschrieben': t.get('predicted_n')})


def notiz(text: str) -> None:
    if (l := _lauf.get()) is not None:
        l['schritte'].append({'art': 'notiz', 'was': text})


@contextmanager
def internet():
    t = time.time()
    try:
        yield
    finally:
        if (l := _lauf.get()) is not None:
            l['schritte'].append({'art': 'internet', 'was': 'Internetsuche', 'dauer': round(time.time() - t, 3)})


class Protokoll:
    def __init__(self):
        self.liste: deque[dict] = deque(maxlen=MAX)
        self._nr = 0

    # ---------- Aufschreiben ----------
    @staticmethod
    def beginnen():
        return _lauf.set({'schritte': [], 't0': time.time()})

    def beenden(self, marke, satz: str, runde: list[dict], erg: dict | None, gehoert: dict | None, text: bool, misslungen, art: str = 'satz') -> None:
        """runde: Nachrichten nach dem letzten Satz des Nutzers. erg: Antwort der Box, None bei einem Fehler."""
        l, jetzt = _lauf.get(), time.time()
        _lauf.reset(marke)
        ids = {m.get('tool_call_id') for m in runde if m.get('role') == 'tool'}
        e = next((e for e in reversed(self.liste) if ids & e['_offen'] and l['t0'] - e['_ende'] < FENSTER), None) if ids else None
        if e:
            warten = max(0.0, l['t0'] - e['_ende'])
            e['zeiten']['ha'] += warten
            for s in e['schritte']:
                if s['art'] == 'werkzeug' and s['_id'] in ids:
                    inhalt = next(str(m.get('content') or '') for m in runde if m.get('tool_call_id') == s['_id'])
                    s.update(ok=not misslungen(inhalt), dauer=round(warten, 3))
        else:
            self._nr += 1
            e = {'nr': self._nr, 'zeit': l['t0'], 'art': art, 'satz': satz[:500] if text else None, 'antwort': None, 'fehler': False, 'schritte': [],
                 'zeiten': dict.fromkeys(TEILE, 0.0), '_offen': set(), '_ende': 0.0}
            if gehoert and gehoert.get('dauer') and not gehoert.get('gezaehlt'):
                gehoert['gezaehlt'] = True
                e['zeiten']['hoeren'] = gehoert['dauer']
            self.liste.append(e)
        z, modell, netz = e['zeiten'], 0.0, 0.0
        for s in list(l['schritte']):
            e['schritte'].append(s)
            if s['art'] == 'modell':
                z['lesen'] += s['lesen']
                z['schreiben'] += s['schreiben']
                modell += s['lesen'] + s['schreiben']
            elif s['art'] == 'internet':
                netz += s['dauer']
        z['internet'] += netz
        z['sonst'] += max(0.0, jetzt - l['t0'] - modell - netz)
        e['_ende'], e['_offen'] = jetzt, set()
        if erg is None:
            e['fehler'] = True
            return
        m = erg['choices'][0]['message']
        for tc in m.get('tool_calls') or []:
            e['_offen'].add(tc['id'])
            try:
                angaben = json.loads(tc['function'].get('arguments') or '{}')
            except ValueError:
                angaben = {}
            e['schritte'].append({'art': 'werkzeug', 'was': tc['function']['name'], '_id': tc['id'], 'ok': None, 'dauer': None,
                                  'angaben': ', '.join(str(', '.join(map(str, v)) if isinstance(v, list) else v)[:80] for v in angaben.values())[:200] if text else None})
        if m.get('content') and text:
            e['antwort'] = m['content'][:500]

    def vergessen(self) -> None:
        """Mitschreiben ausgeschaltet: Texte weg, Zeiten bleiben."""
        for e in self.liste:
            e['satz'] = e['antwort'] = None
            for s in e['schritte']:
                if s['art'] == 'werkzeug':
                    s['angaben'] = None

    # ---------- Anzeigen ----------
    @staticmethod
    def _sauber(e: dict) -> dict:
        d = {k: v for k, v in e.items() if k[0] != '_'}
        d['zeiten'] = {k: round(v, 2) for k, v in e['zeiten'].items()}
        d['gesamt'] = round(sum(e['zeiten'].values()), 2)
        d['schritte'] = [{**{k: v for k, v in s.items() if k[0] != '_'}, **({'was': s['was'].split('__')[-1]} if s['art'] == 'werkzeug' else {})} for s in e['schritte']]
        return d

    def stand(self, geraete: int, prozessor: bool) -> dict:
        return {'liste': [self._sauber(e) for e in reversed(self.liste)], **self.auswerten(geraete, prozessor)}

    def auswerten(self, geraete: int, prozessor: bool) -> dict:
        """Wo bleibt die Zeit im Mittel, und was hilft?"""
        x = [e for e in self.liste if e['art'] == 'satz' and not e['fehler'] and any(s['art'] == 'modell' or s['was'].startswith('Selbst ') for s in e['schritte'])]
        if len(x) < 5:
            return {'anzahl': len(x), 'mittel': None, 'hinweis': f'Nach 5 Fragen oder Befehlen steht hier, was am längsten dauert. Bisher: {len(x)}.'}
        mittel = {t: sum(e['zeiten'][t] for e in x) / len(x) for t in TEILE}
        gesamt = sum(mittel.values()) or 1
        rufe = [s for e in x for s in e['schritte'] if s['art'] == 'modell']
        neu = sum(s['neu'] or 0 for s in rufe) / max(1, len(rufe))
        extra = sum(s['lesen'] + s['schreiben'] for s in rufe if s['was'] != HAUPT) / len(x)
        am = max(TEILE, key=mittel.get)
        hinweis = {
            'hoeren': 'Am längsten dauert das Verstehen der Sprache.' + (' Es läuft auf dem Prozessor, mit einer Grafikkarte ginge es deutlich schneller.' if prozessor else ''),
            'lesen': f'Am längsten dauert das Einlesen, im Mittel {neu:.0f} Wortteile je Schritt.' + (
                f' Weniger freigegebene Geräte (zurzeit {geraete}) und abgeschaltete Fähigkeiten helfen.' if neu > 300 else ''),
            'schreiben': 'Am längsten dauert das Formulieren.' + ' Kurze Antworten (Seite „Antworten“) oder ein kleineres Modell helfen.',
            'internet': 'Am längsten dauert die Internetsuche.',
            'ha': 'Am längsten braucht Home Assistant zum Ausführen, nicht die Box.',
            'sonst': 'Am längsten dauern Vorbereitung und Prüfungen der Box.'}[am]
        if extra > 0.25 * gesamt:
            hinweis += f' Auffällig: {extra / gesamt * 100:.0f} % der Zeit gehen für zusätzliche Rückfragen an das Modell drauf.'
        return {'anzahl': len(x), 'mittel': {t: round(v, 2) for t, v in mittel.items()}, 'hinweis': hinweis}

    def bericht(self, geraete: int, prozessor: bool, technik: dict) -> dict:
        """Zum Weitergeben: nur Zeiten und Technik. Keine Saetze, Antworten, Namen, Uhrzeiten; eigene Skripte ohne Namen."""
        def schritt(s):
            if s['art'] != 'werkzeug':
                return {k: v for k, v in s.items() if k[0] != '_'}
            g = gruppe(s['was'])
            return {'art': 'werkzeug', 'was': s['was'].split('__')[-1] if g is None or g in GRUPPEN else 'eigenes Werkzeug', 'ok': s['ok'], 'dauer': s['dauer']}
        return {'nexus-box-tempo': 1, 'rechner': technik, 'geraete': geraete, 'auswertung': self.auswerten(geraete, prozessor),
                'anfragen': [{'art': e['art'], 'fehler': e['fehler'], 'zeiten': {k: round(v, 3) for k, v in e['zeiten'].items()}, 'schritte': [schritt(s) for s in e['schritte']]}
                             for e in self.liste]}


def rechner() -> dict:
    def lesen(datei, muster):
        try:
            with open(datei) as f:
                m = re.search(muster, f.read(), re.M)
            return m[1].strip() if m else None
        except OSError:
            return None
    kb = lesen('/proc/meminfo', r'^MemTotal:\s*(\d+)')
    return {'prozessor': lesen('/proc/cpuinfo', r'^model name\s*:\s*(.+)$'), 'kerne': os.cpu_count(), 'speicher_gb': round(int(kb) / 2 ** 20) if kb else None,
            'last': round(os.getloadavg()[0], 1)}
