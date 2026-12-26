"""Interpreten und Sender richtig verstehen: „Spiel Katie Perry“ -> „Spiel Katy Perry“.

Bei Musikwuenschen hoert dasselbe Modell den Satz ein zweites Mal, mit Musiknamen als Hoerhilfe (hoeren.py). Hier wird entschieden,
welcher Name gemeint ist. Quellen: musiknamen.txt, die eigene Bibliothek aus Music Assistant und was die Box selbst gelernt hat.
Unbekannte Namen bleiben, wie sie sind.

So verbessert sich die Box von allein (runde):
- Was gespielt wurde und klingt wie gehoert, merkt sie sich: beim naechsten Mal hilft der Name schon beim Hoeren.
- Fand sie nichts und klappt es gleich danach mit einem aehnlich klingenden Namen, war der erste verhoert.
- Klingt kein Treffer wie das Gehoerte, sucht sie von selbst noch einmal anders (anders).
"""
from __future__ import annotations

import json
import logging
import re
import time
import uuid
from pathlib import Path

from .autokorrektur import _n
from .verhoert import _fehler

LOG = logging.getLogger('nexus_kern')
MAX, FENSTER = 200, 120  # gemerkte Namen; Sekunden bis zum zweiten Versuch
WUNSCH = re.compile(r'^\W*(?:bitte )?(?:spiel|schalter? ?radio)|\b(?:ab|vor)?spielen\W*$|\bspiel\w* .*\bab\W*$', re.I)
KEINE = re.compile(r'\b(?:lauter|leiser|pause|weiter|nächste\w*|timer|licht|rollo|spielst|gespielt|spielt)\b', re.I)
RAUM = r'(?:im|ins|in der|in dem|in|auf der|auf dem) (?:[\wäöüß-]*(?:zimmer|küche|bad|büro|flur|diele|keller|garage|stube|terrasse|balkon|garten|wc|toilette|werkstatt|dachboden))\b'
VORN = re.compile(r'^\W*(?:bitte )?(?:(?:kannst|könntest|würdest) du |ich möchte |ich will )?(?:bitte |mir |uns |mal )*(?:spiel(?:e|er|t|te|en|st)?\b|schalter? ?(?=radio))?\W*(?:(?:mir|uns|mal|bitte|doch|jetzt)\s+)*'
                  rf'(?:{RAUM}\W*)?(?:(?:mir|uns|mal|bitte)\s+)*'
                  r'(?:(?:et)?was(?: es)? (?:von|vom)\b|war(?: es)? (?:von|vom)\b|(?:musik|lieder|songs|den sender|die band) (?:von\b)?)?\W*', re.I)
HINTEN = re.compile(r'(?:\s+(?:ab|an|bitte|abspielen|spielen|anmachen|einschalten|(?:im|in der|in|auf der|auf dem) [\wäöüß-]+))+\W*$|\W+$', re.I)
UNGENAU = re.compile(r'^(?:(?:et)?was|musik|irgend\w*|(?:das |ein )?(?:lied|radio|album)\w*|sender)$', re.I)
KLANG = (('sch', 'S'), ('sh', 'S'), ('tsch', 'S'), ('ch', 'k'), ('ph', 'f'), ('th', 't'), ('ck', 'k'), ('qu', 'kw'), ('x', 'ks'), ('c', 'k'), ('ee', 'i'), ('ea', 'i'), ('ie', 'i'), ('ey', 'ai'), ('ei', 'ai'), ('ay', 'ai'), ('oo', 'u'), ('ou', 'u'),
         ('ue', 'u'), ('oe', 'o'), ('ae', 'a'), ('y', 'i'), ('v', 'f'), ('w', 'f'), ('z', 's'), ('tt', 't'), ('d', 't'), ('b', 'p'), ('g', 'k'), ('j', 'i'))


EINZELN = {'i': 'ai', 'v': 'wi'}  # so klingen einzelne Buchstaben: „I Liver V“ = „Ayliva Wie“
ZAHLWORT = {str(i): w for i, w in enumerate('null eins zwei drei vier fuenf sechs sieben acht neun zehn'.split())}


def klang(s: str) -> str:
    """Grob, wie es klingt: „Katie“ = „Katy“, „Brian“ = „Bryan“, „Krönemeyer“ = „Grönemeyer“"""
    s = re.sub(r'^(?:the|die|der|das) ', '', _n(s))
    worte = [EINZELN.get(w) or ZAHLWORT.get(w, w) for w in re.sub(r'(?<=[a-z])(?=\d)|(?<=\d)(?=[a-z])', ' ', s).split()]
    s = ''.join(re.sub(r'(?<=[a-z]{2})er$', 'a', w) for w in worte)
    for a, b in KLANG:
        s = s.replace(a, b)
    return re.sub(r'(.)\1+', r'\1', s[:1] + re.sub(r'h', '', s[1:]))


def abstand(a: str, b: str) -> float:
    x, y = klang(a), klang(b)
    return _fehler(x, y) / max(len(x), len(y)) if x and y else 1.0


def lesarten(titel: str) -> list[str]:
    """„Nena - 99 Luftballons“ -> so koennte es jemand gesagt haben, der Interpret zuerst"""
    wer, _, was = re.sub(r'\s*[(\[][^)\]]*[)\]]', '', titel).partition(' - ')
    wer = re.split(r'\s*(?:,| & | feat\.? | x )\s*', wer)[0] if was else wer
    was = was.rstrip('?!. ')
    return [n.strip() for n in ([wer, f'{wer} {was}', f'{was} {wer}', was] if was else [wer]) if n.strip()]


def mitgeliefert() -> list[str]:
    zeilen = (Path(__file__).parent / 'musiknamen.txt').read_text(encoding='utf-8').splitlines()
    return [n for z in zeilen if z.strip() and not z.startswith('#') for n in z.strip().split('|')]


class Musiknamen:
    def __init__(self, namen: list[str] | None = None, datei: Path | None = None):
        self.datei, self.offen, self.eigene, self.titel = datei, {}, [], []
        try:
            self.gelernt = [w for w in json.loads(datei.read_text()) if {'id', 'gehoert', 'gemeint'} <= set(w)] if datei else []
        except (OSError, ValueError, TypeError):
            self.gelernt = []
        self.an = lambda: True  # darf die Box lernen? setzt server.py
        self.fest = mitgeliefert() if namen is None else namen
        self.setzen([])

    def setzen(self, eigene: list[str], titel: list[tuple[str, str]] = ()) -> None:
        """eigene Bibliothek dazu; sie gewinnt bei gleichem Klang. titel: (Interpret, Album oder Lied), zaehlen nur zusammen"""
        self.eigene, self.titel, self.paare = list(eigene), list(titel), {}
        gelernt = self.gelernt if self.an() else []
        for wer, was in titel:
            was = re.sub(r'\s*[(\[].*$|[?!.]+$', '', was).strip()  # „Wie?“: ein Fragezeichen mitten im Satz verwirrt
            if was and len(wer) + len(was) <= 60:
                for k in (klang(f'{wer} {was}'), klang(f'{was} {wer}')):
                    if len(k) >= 6:
                        self.paare.setdefault(k, f'{wer} {was}')
        self.klang = {}
        for n in [*eigene, *(w['gemeint'] for w in gelernt), *self.fest]:
            if 2 <= len(n) <= 40 and (k := klang(n)):
                self.klang.setdefault(k, n)
        for w in gelernt:  # so hat die Box es schon einmal gehoert
            self.klang[klang(w['gehoert'])] = w['gemeint']
        worte = [re.sub(r"[^\w' -]", ' ', n) for n in dict.fromkeys(self.klang.values()) if len(n) >= 3]
        worte = [' '.join(w.capitalize() if len(w) > 4 and w.isupper() else w for w in n.split()) for n in worte]  # GROSS geschriebene Namen erkennt das Modell sonst nicht
        self.hilfe = [' '.join(n.split()) + ' :3.5' for n in worte if not re.search(r'[\d_]', n) and re.search(r'[A-Za-zÄÖÜäöü]', n) and n.isprintable() and max(n) < 'ſ'][:600]

    def gemeint(self, text: str) -> bool:
        text = self._satz(text)
        return bool(WUNSCH.search(text)) and not KEINE.search(text) and len(text.split()) <= 14

    @staticmethod
    def _satz(text: str) -> str:
        """Nur der erste Satz zaehlt: Dahinter steht oft, was im Hintergrund gesungen oder gesprochen wurde"""
        m = re.match(r'^(\W*\w+\W.{8,}?[.?!])\s+(?=[A-ZÄÖÜ])', text)
        return m[1] if m and WUNSCH.search(m[1]) else text

    @staticmethod
    def _stueck(text: str) -> tuple[int, int]:
        """Wo im Satz steht der Name? Bei „Titel von Name“ zaehlt nur der Name."""
        a = VORN.match(text).end()
        m = HINTEN.search(text, a)
        b = m.start() if m else len(text)
        if m := re.search(r'^.+\bvon (?:der |den |dem )?', text[a:b]):
            a += m.end()
        return a, b

    def finden(self, gehoert: str, streng: float = 0.25) -> str | None:
        k = klang(gehoert)
        if k in self.klang:
            return self.klang[k]
        if len(k) < 5:
            return None
        nah = sorted((_fehler(k, e) / max(len(k), len(e)), n) for e, n in self.klang.items() if abs(len(e) - len(k)) <= 3 and len(e) >= 5)[:2]
        if not nah or (len(nah) > 1 and nah[1][1] != nah[0][1] and nah[1][0] - nah[0][0] < 0.08):
            return None
        return nah[0][1] if nah[0][0] <= streng else None

    # ---------- Selbst lernen ----------
    def runde(self, nachrichten: list[dict], raum: str) -> None:
        """Nach jedem Werkzeug: Was wurde gesucht, was wurde daraus gespielt?"""
        from . import musik
        if not nachrichten or nachrichten[-1]['role'] != 'tool' or not self.an():
            return
        fragen, titel, letzte = musik.verlauf(nachrichten)
        if letzte is None:
            return
        jetzt = time.time()
        frueher = [(q, t) for q, t in self.offen.get(raum, []) if jetzt - t <= FENSTER]
        if letzte not in titel:  # gesucht, aber noch nichts gespielt
            self.offen[raum] = [(q, t) for q, t in frueher if q not in fragen][-3:] + [(q, jetzt) for q in fragen]
            return
        self.offen.pop(raum, None)
        namen = lesarten(titel[letzte])
        passt = [(abstand(q, n), n) for q in fragen for n in namen]
        if not passt or min(passt)[0] > 0.34:
            return  # gespielt wurde etwas, das nicht so klingt: daraus lernt die Box nichts
        neu = [(q, min((abstand(q, n), i, n) for i, n in enumerate(namen[:3])), 0.34) for q in fragen]
        neu += [(q, min((abstand(q, n), i, n) for i, n in enumerate(namen[:3])), 0.5) for q, _ in frueher if q not in fragen]
        for q, (d, i, n) in ((q, x) for q, x, grenze in neu if x[0] <= grenze):
            if len(namen) > 1 and abstand(q, namen[3]) <= d:
                continue  # nur der Titel war gemeint, der gehoert keinem Interpreten allein
            if i == 0:
                self.merken(q, n)
            elif wer := self._ohne_titel(q, namen[3]):  # „Schwarzes Herz allever“: Der Titel stimmt, also ist „allever“ der Interpret
                if abstand(wer, namen[0]) <= 0.5:
                    self.merken(q, f'{namen[0]} {namen[3]}')
                    self.merken(wer, namen[0])

    @staticmethod
    def _ohne_titel(gehoert: str, titel: str) -> str:
        w, t = gehoert.split(), len(titel.split())
        teile = [(abstand(' '.join(w[:t]), titel), ' '.join(w[t:])), (abstand(' '.join(w[-t:]), titel), ' '.join(w[:-t]))] if len(w) > t else []
        return min(teile)[1] if teile and min(teile)[0] <= 0.25 else ''

    def merken(self, gehoert: str, gemeint: str) -> None:
        k = klang(gehoert)
        if len(k) < 3 or len(gemeint) > 60 or (k == klang(gemeint) and k in self.klang) or any(klang(w['gehoert']) == k and w['gemeint'] == gemeint for w in self.gelernt):
            return
        if k != klang(gemeint) and k in {klang(n) for n in [*self.fest, *self.eigene]}:
            return  # ein echter Name wird nicht umgedeutet
        LOG.info('Musikname gelernt')
        self.gelernt = [*(w for w in self.gelernt if klang(w['gehoert']) != k), {'id': uuid.uuid4().hex[:12], 'gehoert': gehoert[:80], 'gemeint': gemeint}][-MAX:]
        self._sichern()

    def loeschen(self, kennung: str | None = None) -> None:
        self.gelernt = [w for w in self.gelernt if kennung and w['id'] != kennung]
        self.offen.clear()
        self._sichern()

    def _sichern(self) -> None:
        from .lernen import Lernen
        Lernen._schreiben(self.datei, self.gelernt)
        self.setzen(self.eigene, self.titel)

    def anders(self, nachrichten: list[dict]) -> str:
        """Klingt kein Treffer wie das Gehoerte? -> womit die Box von selbst noch einmal sucht, sonst ''"""
        from . import musik
        if not nachrichten or nachrichten[-1]['role'] != 'tool':
            return ''
        fragen, titel, letzte = musik.verlauf(nachrichten)
        if letzte != '' or len(fragen) != 1:
            return ''
        q = fragen[0]
        worte = {w for w in _n(q).split() if len(w) >= 4}
        if re.search(r'\d', q) or any(abstand(q, n) <= 0.34 for t in titel.values() for n in lesarten(t)) or any(worte & set(_n(t).split()) for t in titel.values()):
            return ''
        if n := self.finden(q, 0.45):
            return n
        zusammen = q.replace(' ', '')
        return zusammen if len(q.split()) == 2 and 5 <= len(zusammen) <= 12 else ''

    def _mit_titel(self, gehoert: str) -> str | None:
        """„I Liver V“ -> „Ayliva Wie?“: Interpret und Titel ohne „von“ hintereinander"""
        k, worte = klang(gehoert), gehoert.split()
        if len(worte) < 2 or k in self.klang:
            return None
        if k in self.paare:
            return self.paare[k]
        nah = sorted((_fehler(k, e) / max(len(k), len(e)), n) for e, n in self.paare.items() if len(k) >= 7 and abs(len(e) - len(k)) <= 3)
        if nah and nah[0][0] <= 0.2 and all(x - nah[0][0] >= 0.08 for x, n in nah if n != nah[0][1]):
            return nah[0][1]
        for i in range(len(worte) - 1, 0, -1):  # Titel unbekannt: nur den Interpreten richtig schreiben
            v = klang(' '.join(worte[:i]))
            if len(v) >= 5 and v in self.klang:
                return ' '.join([self.klang[v], *worte[i:]])
        return None

    def richtig(self, erstes: str, zweites: str) -> str:
        satz = self._satz(erstes)
        return self._richtig(satz, self._satz(zweites)) + erstes[len(satz):]

    def _richtig(self, erstes: str, zweites: str) -> str:
        """erstes: normal gehoert, zweites: mit Musiknamen als Hoerhilfe -> der bessere Satz"""
        if m := re.match(r'^\W*([Ss]piele?)([a-zäöü]{3,}.*)$', erstes):  # „Spielkapital brat im Bad ab“
            getrennt = f'{m[1]} {m[2]}'
            a, b = self._stueck(getrennt)
            if n := self.finden(getrennt[a:b], 0.2):
                return getrennt[:a] + n + getrennt[b:]
        a, b = self._stueck(erstes)
        eins = erstes[a:b]
        if n := self._mit_titel(eins):
            return erstes[:a] + n + erstes[b:]
        if len(eins) >= 2 and not UNGENAU.match(eins) and (n := self.finden(eins)):
            return erstes[:a] + n + erstes[b:]
        c, d = self._stueck(zweites)
        zwei = zweites[c:d]
        if (n := self._mit_titel(zwei)) and _fehler(x := klang(eins), y := klang(n)) <= 0.6 * max(len(x), len(y)):
            return zweites[:c] + n + zweites[d:]
        if zwei and (n := self.klang.get(klang(zwei)) or self.finden(zwei, 0.15)):
            x, y = klang(eins), klang(n)
            if x and _fehler(x, y) <= 0.6 * max(len(x), len(y)):  # muss auch zum ersten Hinhoeren passen
                return zweites[:c] + n + zweites[d:]
        return erstes
