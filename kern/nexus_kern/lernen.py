"""Aus Verbesserungen lernen: ein Merkzettel, kein Training. Liegt in /daten/gelernt.json, abschaltbar, einzeln loeschbar.

Gemerkt wird: "dieser Satz ging schief" -> "dieser Aufruf war danach richtig". Beim naechsten aehnlichen Satz bekommt das
Modell den Aufruf als Hinweis und entscheidet weiter selbst. Messwerte und Zustaende werden nie gemerkt.
"""
from __future__ import annotations

import difflib
import json
import logging
import re
import time
import uuid
from pathlib import Path

from .autokorrektur import _n
from .verhoert import _klang, verbessert
from .wahrheit import nur_frage

LOG = logging.getLogger('nexus_kern')
MAX = 60
FENSTER = 60  # Sekunden: so schnell muss die Verbesserung folgen
ERLAUBT = {'HassTurnOn', 'HassTurnOff', 'HassLightSet', 'HassSetPosition', 'HassMediaPause', 'HassMediaUnpause',
           'HassMediaNext', 'HassMediaPrevious', 'HassSetVolume'}
ZUGANG = re.compile(r'schloss|schloesser|tuer|\btor|tor\b|garage|lock|gate|door|alarm')
FUELL = {'bitte', 'mal', 'doch', 'der', 'die', 'das', 'dem', 'den', 'im', 'in', 'am', 'mir', 'jetzt', 'gerade', 'nexus', 'hey'}


def _woerter(satz: str) -> list[str]:
    return [w for w in _n(satz).split() if w not in FUELL]


def aehnlich(a: str, b: str) -> bool:
    """Gleicher Satz bis auf Fuellwoerter und kleine Hoerfehler. "an"/"aus" oder ein anderer Raum ist NICHT aehnlich."""
    x, y = _woerter(a), _woerter(b)
    if not x or not y:
        return _n(a) == _n(b)
    rest = [w for w in y if w not in x]
    fehlt = [w for w in x if w not in y]
    if len(rest) != len(fehlt) or len(x) != len(y) or len(rest) > 1:
        return False
    return all(len(v) >= 6 and len(w) >= 6 and difflib.SequenceMatcher(None, v, w).ratio() >= 0.85 for v, w in zip(fehlt, rest))


def heikel(aufruf: dict, haus) -> bool:
    """Schloesser, Tueren, Tore und die Garage werden nie gelernt."""
    a = aufruf['args']
    typen = a.get('domain') or []
    text = _n(' '.join(str(a.get(k) or '') for k in ('name', 'area', 'device_class')) + ' ' + ' '.join([typen] if isinstance(typen, str) else typen))
    treffer = [g for g in haus.geraete if (a.get('name') and _n(a['name']) in map(_n, g.alle_namen()))
               or (not a.get('name') and a.get('area') and _n(g.bereich) == _n(a['area']) and (not typen or g.domain in typen))]
    return bool(ZUGANG.search(text)) or not (a.get('name') or a.get('area')) or any(
        g.domain in ('lock', 'alarm_control_panel') or (g.domain == 'cover' and ZUGANG.search(_n(' '.join(g.alle_namen())))) for g in treffer)


def genannt(satz: str, aufruf: dict, haus) -> bool:
    """Steht das geschaltete Geraet (oder ohne Geraet der Raum) woertlich im Satz?"""
    a = aufruf['args']
    if a.get('name'):
        ziele = next((g.alle_namen() for g in haus.geraete if _n(a['name']) in map(_n, g.alle_namen())), [a['name']])
    else:
        ziele = [a.get('area') or '-']
    s = _n(satz).replace(' ', '')
    return any(_n(z).replace(' ', '') in s for z in ziele)


class Lernen:
    def __init__(self, datei: Path | None):
        self.datei = datei
        self.eintraege: list[dict] = []
        self.worte: list[dict] = []  # verhoerte Namen: {id, gehoert, gemeint, mal, noetig, genutzt}
        self.woerter_datei = datei.with_name('verhoerer.json') if datei else None
        self.voriger: dict[str, tuple] = {}
        self.musik = None  # musiknamen.Musiknamen, setzt server.py
        try:
            self.worte = [w for w in json.loads(self.woerter_datei.read_text()) if {'id', 'gehoert', 'gemeint', 'mal', 'noetig'} <= set(w)] if datei else []
        except (OSError, ValueError, TypeError):
            pass
        self.letzte: dict[str, dict] = {}  # je Raum die vorige Runde, nur im Arbeitsspeicher
        try:
            d = json.loads(datei.read_text()) if datei else []
            self.eintraege = [e for e in d if {'id', 'satz', 'raum', 'aufrufe'} <= set(e)]
        except (OSError, ValueError, TypeError):
            pass

    def _speichern(self) -> None:
        self._schreiben(self.datei, self.eintraege)

    @staticmethod
    def _schreiben(datei: Path | None, inhalt: list) -> None:
        if not datei:
            return
        try:
            neu = datei.with_suffix('.neu')
            neu.touch(mode=0o600)
            neu.write_text(json.dumps(inhalt, ensure_ascii=False))
            neu.replace(datei)
        except OSError as e:
            LOG.warning('Gelerntes konnte nicht gespeichert werden: %s', e)

    # ---------- Verhoerte Namen ----------
    def bekannte(self) -> dict[str, str]:
        return {_klang(w['gehoert']): w['gemeint'] for w in self.worte if w['mal'] >= w['noetig']}

    def wort(self, gehoert: str, gemeint: str, noetig: int) -> None:
        """Vom Nutzer richtiggestellt. War es beim letzten Mal etwas anderes, zaehlt es neu, und die Box fragt weiter nach."""
        self.voriger.clear()
        if ZUGANG.search(_n(gemeint)):
            return
        alt = next((w for w in self.worte if _klang(w['gehoert']) == _klang(gehoert)), None)
        if alt and alt['gemeint'] == gemeint:
            alt['mal'] += 1
        elif alt:
            alt.update(gemeint=gemeint, mal=1, noetig=3)
        else:
            self.worte = [*self.worte, {'id': uuid.uuid4().hex[:12], 'gehoert': gehoert[:80], 'gemeint': gemeint[:80], 'mal': 1, 'noetig': noetig}][-MAX:]
        self._schreiben(self.woerter_datei, self.worte)

    def nochmal(self, satz: str, raum: str, haus) -> None:
        """Sagt jemand gleich danach denselben Satz mit dem richtigen Namen, war der erste verhoert"""
        vor, self.voriger[raum] = self.voriger.get(raum), (satz, time.time())
        if vor and time.time() - vor[1] <= FENSTER and (v := verbessert(vor[0], satz, haus)):
            self.wort(*v, noetig=2)

    def loeschen(self, kennung: str | None = None) -> None:
        self.eintraege = [e for e in self.eintraege if kennung and e['id'] != kennung]
        self.worte = [w for w in self.worte if kennung and w['id'] != kennung]
        self.voriger.clear()
        if self.musik:
            self.musik.loeschen(kennung)
        self._schreiben(self.woerter_datei, self.worte)
        self.letzte.clear()
        self._speichern()

    # ---------- Benutzen ----------
    def finden(self, satz: str, raum: str, haus, erlaubt: set[str]) -> dict | None:
        namen = {_n(x) for g in haus.geraete for x in g.alle_namen()}
        raeume = {_n(b) for b in haus.bereiche}
        for e in reversed(self.eintraege):
            if e['raum'] == raum and aehnlich(satz, e['satz']) and all(
                    a['name'] in erlaubt and (not a['args'].get('name') or _n(a['args']['name']) in namen)
                    and (not a['args'].get('area') or _n(a['args']['area']) in raeume) and not heikel(a, haus) for a in e['aufrufe']):
                return e
        return None

    @staticmethod
    def hinweis(e: dict) -> str:
        return 'gemeint ist erfahrungsgemäß: ' + ' und '.join(
            f"{a['name'].split('__')[-1]} {json.dumps(a['args'], ensure_ascii=False)}" for a in e['aufrufe'])

    # ---------- Lernen ----------
    def runde(self, satz: str, raum: str, aufrufe: list[dict], haus, antwort: str) -> dict | None:
        """Nach jeder Antwort. aufrufe: [{name, args, ok}] ohne reine Abfragen.
        -> Vorschlag {alt, neu, sicher}; sicher = Home Assistant hat den ersten Versuch abgelehnt, der naechste ging."""
        jetzt = time.time()
        gut = [{'name': a['name'], 'args': a['args']} for a in aufrufe if a['ok']]
        schlecht = [a for a in aufrufe if not a['ok']]
        vorige = self.letzte.get(raum)
        self.letzte[raum] = {'satz': satz, 'gut': gut, 'antwort': antwort, 'zeit': jetzt}
        lernbar = gut and len(gut) <= 4 and all(a['name'].split('__')[-1] in ERLAUBT and not heikel(a, haus) for a in gut)
        if not lernbar:
            return None
        if schlecht:
            if {a['name'] for a in schlecht} <= {a['name'] for a in gut} and len(gut) == len(schlecht):
                return {'alt': satz, 'neu': gut, 'raum': raum, 'sicher': True}
            return None
        if not vorige or jetzt - vorige['zeit'] > FENSTER or vorige['gut'] == gut or len(_woerter(vorige['satz'])) < 2:
            return None
        # Hatte der erste Versuch etwas geschaltet, muss es dieselbe Art Befehl sein ("Licht an" -> "Licht aus" ist keine Verbesserung)
        if vorige['gut'] and {a['name'] for a in vorige['gut']} != {a['name'] for a in gut}:
            return None
        # Eine Frage oder ein Befehl, bei dem genau das Genannte geschaltet wurde, war nicht falsch: Das hier ist ein neuer Wunsch
        if nur_frage(vorige['satz']) or (vorige['gut'] and all(genannt(vorige['satz'], a, haus) for a in vorige['gut'])):
            return None
        return {'alt': vorige['satz'], 'neu': gut, 'raum': raum, 'sicher': False, 'antwort': vorige['antwort'], 'jetzt': satz}

    @staticmethod
    def frage(v: dict) -> str:
        return ('Eine Person sagte kurz nacheinander zwei Sätze zu einem Sprachassistenten.\n'
                f"Satz 1: „{v['alt'][:300]}“\nAntwort der Box: „{v['antwort'][:200]}“\nSatz 2: „{v['jetzt'][:300]}“\n"
                'Geht es in beiden Sätzen um denselben Wunsch, nur anders gesagt, oder um zwei verschiedene Wünsche? '
                'Antworte nur mit GLEICH oder VERSCHIEDEN.')

    def merken(self, v: dict) -> None:
        self.eintraege = [e for e in self.eintraege if not (e['raum'] == v['raum'] and aehnlich(e['satz'], v['alt']))]
        self.eintraege.append({'id': uuid.uuid4().hex[:12], 'satz': v['alt'][:300], 'raum': v['raum'], 'aufrufe': v['neu'],
                               'zeit': int(time.time()), 'genutzt': 0})
        self.eintraege = self.eintraege[-MAX:]
        self._speichern()
        LOG.info('Gelernt: jetzt %d Eintraege', len(self.eintraege))

    def einspielen(self, liste: list[dict]) -> None:
        """Geprueftes aus einer Sicherung (umzug.py). Zum selben Satz im selben Raum gilt die Sicherung."""
        if not liste:
            return
        rest = [e for e in self.eintraege if not any(e['raum'] == n['raum'] and aehnlich(e['satz'], n['satz']) for n in liste)]
        neu = [{'id': uuid.uuid4().hex[:12], **n, 'zeit': int(time.time()), 'genutzt': 0} for n in liste]
        self.eintraege = (rest + neu)[-MAX:]
        self._speichern()

    def genutzt(self, e: dict) -> None:
        e['genutzt'] = e.get('genutzt', 0) + 1
        self._speichern()

    def liste(self) -> list[dict]:
        def text(a):
            x = a['args']
            wert = next((f' auf {x[k]}' for k in ('brightness', 'color', 'position', 'volume_level') if x.get(k) is not None), '')
            art = {'HassTurnOn': 'an/auf', 'HassTurnOff': 'aus/zu'}.get(a['name'].split('__')[-1], '')
            typ = x.get('domain') or []
            return f"{x.get('name') or x.get('area')}{'' if x.get('name') else ' (' + (typ if isinstance(typ, str) else ', '.join(typ) or 'alles') + ')'} {art}{wert}".strip()
        worte = [{'id': w['id'], 'satz': w['gehoert'], 'raum': 'alle Räume', 'gemeint': w['gemeint'] + ('' if w['mal'] >= w['noetig'] else f" (noch unsicher, {w['mal']} von {w['noetig']})"), 'genutzt': 0} for w in reversed(self.worte)]
        worte += [{'id': w['id'], 'satz': w['gehoert'], 'raum': 'Musik', 'gemeint': w['gemeint'], 'genutzt': 0} for w in reversed(self.musik.gelernt if self.musik else [])]
        return worte + [{'id': e['id'], 'satz': e['satz'], 'raum': e['raum'], 'gemeint': ', '.join(map(text, e['aufrufe'])),
                 'genutzt': e.get('genutzt', 0)} for e in reversed(self.eintraege)]
