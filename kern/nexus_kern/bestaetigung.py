"""Kurze Bestaetigung nach dem Schalten, ohne das Modell noch einmal zu fragen. Nur wenn Home Assistant Erfolg meldet und alles eindeutig ist."""
from __future__ import annotations

import json
import re

from . import wahrheit
from .zuhause import arten_im_satz

SCHALTEN = {'HassTurnOn', 'HassTurnOff', 'HassLightSet', 'HassSetPosition'}
# Mehrere Wuensche, Bedingungen und Fragen formuliert weiter das Modell
MEHR = re.compile(r'\?|,|\b(und|dann|danach|außerdem|aber|sondern|wenn|falls|außer|nur|bis|für|noch ein\w*)\b', re.I)
FARBEN = {'red': 'rot', 'green': 'grün', 'blue': 'blau', 'yellow': 'gelb', 'orange': 'orange', 'purple': 'lila', 'pink': 'rosa', 'white': 'weiß', 'warm white': 'warmweiß', 'turquoise': 'türkis', 'magenta': 'magenta'}


def _im_raum(raum: str) -> str:
    """ "im Büro", "in der Küche"; leer, wenn die Beugung nicht sicher ist"""
    wort = (raum.split() or [''])[0]
    if re.search(r'(küche|garage|diele|kammer)$', wort, re.I):
        return f' in der {raum}'
    if re.search(r'terrasse$', wort, re.I):
        return f' auf der {raum}'
    if re.search(r'(dachboden|balkon)$', wort, re.I):
        return f' auf dem {raum}'
    if re.search(r'(zimmer|büro|bad|flur|keller|garten|raum|carport)$', wort, re.I):
        return f' im {raum}'
    return ''


def _erfolg(inhalt: str) -> tuple[list[str], list[str]] | None:
    """-> (Namen, Typen) der geschalteten Geraete; None = Fehler oder unbekanntes Format"""
    try:
        d = json.loads(inhalt)
    except (json.JSONDecodeError, TypeError):
        return None
    if not isinstance(d, dict) or wahrheit.fehlgeschlagen(inhalt):
        return None
    while isinstance(d, dict) and 'success' not in d:
        if d.get('response_type') not in (None, 'action_done'):
            return None
        d = d.get('data')
    if not isinstance(d, dict) or d.get('failed') or not isinstance(d['success'], list):
        return None
    namen, typen = [], []
    for x in d['success']:
        if isinstance(x, str):
            namen.append(x)
            typen.append('')
        elif isinstance(x, dict) and x.get('type') == 'entity':
            namen.append(str(x.get('name') or ''))
            typen.append(str(x.get('id') or '').split('.')[0])
    return (namen, typen) if namen else None


def bestaetigung(satz: str, aufrufe: list[tuple[str, dict, str]], haus) -> str | None:
    """aufrufe: (Kurzname, Angaben, Ergebnis) dieser Runde. None = das Modell soll antworten."""
    if len(aufrufe) != 1 or aufrufe[0][0] not in SCHALTEN or MEHR.search(satz) or wahrheit.nur_frage(satz) or len(arten_im_satz(satz)) > 1:
        return None
    name, a, inhalt = aufrufe[0]
    e = _erfolg(inhalt)
    if not e:
        return None
    namen, typen = e
    typen = {t or next((g.domain for g in haus.geraete if n in g.alle_namen()), '') for n, t in zip(namen, typen)}
    if len(typen) != 1:
        return None
    typ, eins = typen.pop(), len(namen) == 1
    wo = _im_raum(a['area']) if isinstance(a.get('area'), str) and a['area'] else ''
    genau = namen[0] if a.get('name') and eins else ''
    if typ == 'light':
        wer = f'{genau} ist' if genau else f'Das Licht{wo} ist'
        if name in ('HassTurnOn', 'HassTurnOff'):
            return f'{wer} {"an" if name == "HassTurnOn" else "aus"}.'
        if name == 'HassLightSet' and not a.get('temperature'):
            hell, farbe = a.get('brightness'), a.get('color')
            if hell == 0 and not farbe:
                return f'{wer} jetzt aus.'
            if hell is not None and not farbe:
                return f'{wer} jetzt auf {hell} Prozent.'
            if farbe and hell is None and str(farbe).lower() in FARBEN:
                return f'{wer} jetzt {FARBEN[str(farbe).lower()]}.'
        return None
    if typ == 'cover':
        if not all(re.search(r'roll?l?[oa]', n, re.I) for n in namen):  # Tore, Vorhaenge und Markisen beschreibt das Modell
            return None
        wer = f'{genau} fährt' if genau else f'Das Rollo{wo} fährt' if eins else f'Die Rollos{wo} fahren'
        if name == 'HassSetPosition' and a.get('position') is not None:
            return f'{wer} auf {a["position"]} Prozent.'
        return f'{wer} {"hoch" if name == "HassTurnOn" else "runter"}.' if name in ('HassTurnOn', 'HassTurnOff') else None
    if typ in ('switch', 'fan') and genau and name in ('HassTurnOn', 'HassTurnOff'):
        return f'{genau} ist {"an" if name == "HassTurnOn" else "aus"}.'
    return None
