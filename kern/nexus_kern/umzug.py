"""Sicherung und Umzug: Einstellungen, Stimmprofile und Gelerntes in einer Datei.

Nicht dabei ist, was zu genau dieser Box gehoert: Zugang zu Home Assistant, Grafikkarte und Modellwahl.
Erst wird die ganze Datei geprueft, dann eingespielt. Vorhandenes, das nicht in der Datei steht, bleibt.
"""
from __future__ import annotations

import time

from . import lernen as _l, stimmen as _s

MARKE = 'nexus-box-sicherung'
FASSUNG = 1
MAX_BYTES = 20_000_000
MAX_PERSONEN = 30


def name_ok(name) -> bool:
    return isinstance(name, str) and 0 < len(name) <= 40 and name == ' '.join(name.split()) and all(z.isalnum() or z in " -'." for z in name)


def packen(kern, stimmen) -> dict:
    d = {MARKE: FASSUNG, 'erstellt': int(time.time()), 'einstellungen': kern.e.werte, 'gelernt': kern.lernen.eintraege}
    if stimmen and stimmen.modell:
        d['stimmen'] = {'modell': stimmen.kennung(), 'personen': stimmen.profile, 'dazu': stimmen.dazu}
    return d


def _gruppen(g, dim: int, saetze: int, leer: bool) -> bool:
    """Je Geraet eine Gruppe von Saetzen, je Satz dim Zahlen."""
    return isinstance(g, list) and 0 < len(g) <= _s.MAX_GERAETE and all(
        isinstance(x, list) and (leer or x) and len(x) <= saetze and all(
            isinstance(e, list) and len(e) == dim and all(type(z) in (int, float) and -2 <= z <= 2 for z in e) and any(e) for e in x) for x in g)


def _stimmen(d, dim: int) -> tuple[dict, dict]:
    personen, dazu = d.get('personen'), d.get('dazu') or {}
    if not isinstance(personen, dict) or not isinstance(dazu, dict) or len(personen) > MAX_PERSONEN:
        raise ValueError
    if not all(name_ok(n) and _gruppen(g, dim, _s.SAETZE, False) for n, g in personen.items()):
        raise ValueError
    if not all(n in personen and _gruppen(g, dim, _s.MAX_DAZU, True) and len(g) == len(personen[n]) for n, g in dazu.items()):
        raise ValueError
    return personen, dazu


def _wert_ok(w) -> bool:
    return (isinstance(w, str) and len(w) <= 200) or type(w) in (int, float, bool) or (
        isinstance(w, list) and len(w) <= 20 and all(isinstance(x, str) and len(x) <= 200 for x in w))


def _gelernt(liste) -> list[dict]:
    if not isinstance(liste, list) or len(liste) > _l.MAX:
        raise ValueError
    out = []
    for e in liste:
        if not (isinstance(e['satz'], str) and 0 < len(e['satz']) <= 300 and isinstance(e['raum'], str) and len(e['raum']) <= 200
                and isinstance(e['aufrufe'], list) and 0 < len(e['aufrufe']) <= 4):
            raise ValueError
        for a in e['aufrufe']:
            if not (isinstance(a['name'], str) and len(a['name']) <= 200 and a['name'].split('__')[-1] in _l.ERLAUBT and isinstance(a['args'], dict)
                    and len(a['args']) <= 20 and all(len(k) <= 50 and _wert_ok(w) for k, w in a['args'].items())
                    and all(isinstance(a['args'].get(k, ''), str) for k in ('name', 'area'))
                    and isinstance(a['args'].get('domain', ''), (str, list))):
                raise ValueError
        out.append({'satz': e['satz'], 'raum': e['raum'], 'aufrufe': [{'name': a['name'], 'args': a['args']} for a in e['aufrufe']]})
    return out


def pruefen(d, kern, stimmen) -> dict:
    """-> {einstellungen, stimmen, gelernt, hinweis}; ValueError mit Text fuer die Webseite."""
    if not isinstance(d, dict) or MARKE not in d:
        raise ValueError('Das ist keine Sicherung einer Nexus-Box.')
    if d[MARKE] != FASSUNG:
        raise ValueError('Diese Sicherung stammt von einer neueren Box. Bitte zuerst diese Box aktualisieren.')
    out = {'einstellungen': kern.e.pruefen(d.get('einstellungen') or {}), 'stimmen': None, 'hinweis': ''}
    try:
        out['gelernt'] = _gelernt(d.get('gelernt') or [])
        s = d.get('stimmen')
        if s and s['personen']:
            if not stimmen or not stimmen.modell:
                out['hinweis'] = 'Die Stimmen fehlen, weil die Stimmerkennung hier nicht verfügbar ist.'
            elif s['modell'] != stimmen.kennung():
                out['hinweis'] = 'Die Stimmen passen nicht zum Stimm-Modell dieser Box, bitte neu anlernen.'
            else:
                out['stimmen'] = _stimmen(s, stimmen.modell.dim)
    except (ValueError, KeyError, TypeError, AttributeError):
        raise ValueError('Die Sicherung ist beschädigt. Es wurde nichts geändert.') from None
    return out
