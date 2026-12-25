"""Das Neueste eines Interpreten, mit Erscheinungsdatum. Home Assistant liefert bei der Musiksuche kein Datum, das Modell wuerde raten.

Quelle ist Apples oeffentliche Musiksuche (ohne Anmeldung). Hinaus geht nur der Name des Interpreten, und nur bei eingeschalteter Internetsuche.
"""
from __future__ import annotations

import logging
import re
import time

import httpx

from .autokorrektur import _n

LOG = logging.getLogger('nexus_kern')
NAME = 'neueste_musik'
WERKZEUG = {'type': 'function', 'function': {
    'name': NAME,
    'description': 'Findet das NEUESTE Album oder Lied (neu, neueste, aktuelle CD) eines Interpreten mit Erscheinungsdatum und spielt es auf Wunsch gleich ab. '
                   'Immer dieses Werkzeug nehmen, wenn etwas Neues eines Interpreten gewünscht oder gefragt ist, auch bei "guck im Internet". Nie raten.',
    'parameters': {'type': 'object', 'required': ['interpret', 'art', 'abspielen'], 'properties': {
        'interpret': {'type': 'string', 'description': 'Nur der Name des Interpreten'},
        'art': {'type': 'string', 'enum': ['album', 'lied'], 'description': 'album = Album oder CD, lied = Lied oder Single'},
        'abspielen': {'type': 'boolean', 'description': 'true, wenn es gespielt werden soll; false bei einer Frage oder "such"'},
        'player_area': {'type': 'string', 'description': 'Raum, nur wenn einer genannt wurde'}}}}}
MONATE = 'Januar Februar März April Mai Juni Juli August September Oktober November Dezember'.split()
NEBENBEI = re.compile(r'\b(dj mix|mixed|remix\w*|karaoke|instrumental)\b', re.I)


def datum(tag: str) -> str:
    j, m, t = tag.split('-')
    return f'{int(t)}. {MONATE[int(m) - 1]} {j}'


def ordnen(roh: list[dict], heute: str) -> dict[str, dict]:
    """Eintraege von Apple -> {'album': Neuestes, 'lied': Neuestes}, je {'titel', 'von', 'tag'}"""
    arten: dict[str, list[dict]] = {'album': [], 'lied': []}
    for x in roh:
        titel, tag = x.get('collectionName') or '', (x.get('releaseDate') or '')[:10]
        if not titel or not re.fullmatch(r'\d{4}-\d\d-\d\d', tag) or tag > heute:  # Vorbestellungen gibt es noch nicht zu hoeren
            continue
        m = re.search(r' - (Single|EP)$', titel)
        art = 'lied' if m and m[1] == 'Single' else 'album' if not m and (x.get('trackCount') or 0) >= 5 else None
        if art:
            arten[art].append({'titel': titel[:m.start()] if m else titel, 'von': x.get('artistName') or '', 'tag': tag})
    out = {}
    for art, liste in arten.items():
        liste.sort(key=lambda y: y['tag'], reverse=True)
        gut = [y for y in liste if not NEBENBEI.search(y['titel'])] or liste
        if gut:
            out[art] = gut[0]
    return out


def suchwort(x: dict) -> str:
    return f"{x['von']} {re.sub(r'[(\[].*?[)\]]', '', x['titel'])}".strip()


def satz(interpret: str, art: str, d: dict[str, dict]) -> str:
    wort = {'album': 'Das neueste Album', 'lied': 'Das neueste Lied'}
    x, y = d[art], d.get('lied')
    text = f"{wort[art]} von {interpret} heißt „{x['titel']}“ und ist vom {datum(x['tag'])}."
    if art == 'album' and y and y['tag'] > x['tag']:
        text += f" Noch neuer ist das einzelne Lied „{y['titel']}“ vom {datum(y['tag'])}."
    return text


class Neuheiten:
    def __init__(self, land: str = 'DE'):
        self.land = land
        self.http = httpx.AsyncClient(timeout=6, headers={'User-Agent': 'Mozilla/5.0'})

    async def finden(self, interpret: str) -> tuple[str, dict[str, dict]]:
        """-> (Name, Neuestes je Art); ('', {}) = nichts gefunden"""
        t = time.time()
        try:
            r = await self.http.get('https://itunes.apple.com/search', params={'term': interpret, 'entity': 'musicArtist', 'country': self.land, 'limit': 5})
            r.raise_for_status()
            wer = [x for x in r.json().get('results') or [] if x.get('artistId')]
            if not wer:
                return '', {}
            x = next((x for x in wer if _n(x.get('artistName')) == _n(interpret)), wer[0])
            r = await self.http.get('https://itunes.apple.com/lookup', params={'id': x['artistId'], 'entity': 'album', 'sort': 'recent', 'country': self.land, 'limit': 200})
            r.raise_for_status()
            d = ordnen([y for y in r.json().get('results') or [] if y.get('wrapperType') == 'collection'], time.strftime('%Y-%m-%d'))
        except (httpx.HTTPError, ValueError) as e:
            LOG.warning('Neue Musik nicht abrufbar: %s', type(e).__name__)
            return '', {}
        LOG.info('Neue Musik nachgeschlagen, %.1fs', time.time() - t)
        return x['artistName'], d
