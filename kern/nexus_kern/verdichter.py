"""Verdichter: schreibt Prompt und Werkzeuge kuerzer, OHNE Inhalt wegzulassen.
Ziel: Anfragen von Home Assistant passen in 8192 Tokens (schneller + genauer).

1. Geraeteliste ("Static Context") von HA: YAML mit 3-5 Zeilen pro Geraet -> eine Zeile pro Geraet.
2. Werkzeug-Schemas: Felder ohne Bedeutung fuer das Modell entfernen.
3. Werkzeug-Ergebnisse (GetLiveContext): eine Zeile pro Geraet mit Zustand.
4. Feste Auswahllisten fuer Raum und Geraetetyp.
"""
from __future__ import annotations

import copy
import json
import re

WEG_SCHLUESSEL = {'additionalProperties', 'minimum', 'maximum', 'title', 'default', '$schema'}
WEG_PARAMETER = {'device_class'}  # verursacht nur Fehler (z. B. Lampen mit device_class switch)


def _nur_ein_typ(feld: str, schema) -> bool:
    """'domain' mit nur einer erlaubten Angabe sagt dem Modell nichts."""
    return feld == 'domain' and isinstance(schema, dict) and len((schema.get('items') or {}).get('enum') or []) == 1


def _schema_saeubern(s):
    if isinstance(s, dict):
        out = {}
        for k, v in s.items():
            if k in WEG_SCHLUESSEL:
                continue
            if k == 'properties' and isinstance(v, dict):
                v = {pk: pv for pk, pv in v.items() if pk not in WEG_PARAMETER and not _nur_ein_typ(pk, pv)}
            out[k] = _schema_saeubern(v)
        if 'required' in out and 'properties' in out:
            out['required'] = [r for r in out['required'] if r in out['properties']]
            if not out['required']:
                out.pop('required')
        return out
    if isinstance(s, list):
        return [_schema_saeubern(x) for x in s]
    return s


def werkzeuge(tools: list[dict], ausblenden: set[str] | None = None) -> list[dict]:
    out = []
    for t in tools:
        t = copy.deepcopy(t)
        fn = t.get('function', t)
        if ausblenden and fn['name'] in ausblenden:
            continue
        d = fn.get('description') or ''
        d = re.sub(r"\.?\.?\s*Aliases: \[[^\]]*\]\s*$", '.', d).strip()
        d = re.sub(r'\.\.+$', '.', d)
        fn['description'] = d
        if 'parameters' in fn:
            fn['parameters'] = _schema_saeubern(fn['parameters'])
        out.append(t)
    return out


def _namen(block: dict) -> list[str]:
    """Hauptname zuerst, doppelte Aliase raus."""
    out, gesehen = [], set()
    for n in str(block.get('names', '')).split(','):
        n = re.sub(r'\s+', ' ', n).strip().strip("'\"")
        if n and n.lower() not in gesehen:
            gesehen.add(n.lower())
            out.append(n)
    return out


def _bloecke(zeilen: list[str]) -> tuple[list[dict], int]:
    """Liest die Geraeteliste von HA -> (Geraete, Zeile, an der die Liste endet)."""
    bloecke, akt, ziel, letzter, ende = [], None, None, None, len(zeilen)
    for n, z in enumerate(zeilen):
        if z.startswith('- '):
            akt = ziel = {}
            letzter = None
            bloecke.append(akt)
            z, einzug = z[2:], 2
        elif z.startswith('  ') and akt is not None:
            einzug = len(z) - len(z.lstrip())
            z = z.strip()
        elif not z.strip() and akt is not None:
            continue
        else:
            ende = n
            break
        m = re.match(r'^([a-z_]+):(?:\s+(.*))?$', z)
        if not m:  # umgebrochener Wert gehoert zur Zeile davor
            if letzter:
                ziel[letzter] = f'{ziel[letzter]} {z}'.strip()
            continue
        k, v = m.group(1), (m.group(2) or '').strip()
        if einzug <= 2:
            ziel = akt
        if k == 'attributes' and not v:
            ziel = akt['attributes'] = {}
            letzter = None
            continue
        ziel[k], letzter = v, k
    return bloecke, ende


def _wert(v: str) -> str:
    v = v.strip()
    return v[1:-1] if len(v) >= 2 and v[0] == v[-1] and v[0] in '\'"' else v


def _geraete_zeile(block: dict) -> str:
    namen = _namen(block)
    if not namen:
        return ''
    kopf = namen[0] + (' (auch: ' + ', '.join(namen[1:]) + ')' if len(namen) > 1 else '')
    rest = [block.get('domain', ''), _wert(block.get('areas', ''))]
    if block.get('state'):
        rest.append('Zustand ' + _wert(block['state']))
    return '- ' + ' | '.join([kopf] + [r for r in rest if r])


def geraeteliste(prompt: str) -> str:
    """Findet den 'Static Context'-Block von HA und schreibt ihn kompakt."""
    i = prompt.find('Static Context:')
    if i < 0:
        return prompt
    zeilen = prompt[prompt.find('\n', i) + 1:].split('\n')
    bloecke, ende = _bloecke(zeilen)
    if not bloecke:
        return prompt
    kompakt = '\n'.join(x for x in map(_geraete_zeile, bloecke) if x)
    rest = '\n'.join(zeilen[ende:])
    return prompt[:i] + 'Geräte im Haus (Name | Typ | Bereich):\n' + kompakt + ('\n' + rest if rest.strip() else '')


_FUELL = {'im', 'in', 'der', 'die', 'das', 'dem', 'den', 'am', 'an', 'vom', 'von'}


def aliase_sparen(prompt: str) -> str:
    """Laesst Aliase weg, die nur Woerter aus Name und Bereich umstellen ("Lampe im Bad" zu "Bad Lampe").
    Vorher die Hausliste einlesen: der Kern erkennt die weggelassenen Aliase weiterhin."""
    def woerter(s):
        return {w for w in re.findall(r'\w+', s.lower()) if w not in _FUELL}

    def zeile(m):
        name, aliase, rest = m.groups()
        bekannt = [woerter(name + ' ' + rest)]
        behalten = []
        for a in aliase.split(', '):
            w = woerter(a)
            if w and not any(w <= b for b in bekannt) and ''.join(sorted(w)) not in ''.join(sorted(bekannt[0])):
                behalten.append(a)
                bekannt.append(w)
        return f"- {name}{' (auch: ' + ', '.join(behalten) + ')' if behalten else ''} | {rest}"
    return re.sub(r'^- (.+?) \(auch: (.*?)\) \| (.+)$', zeile, prompt, flags=re.M)


# ---------- Werkzeug-Ergebnisse ----------
# HA meldet z. B. offene Fenster als "on". Kleine Modelle deuten das oft falsch, deshalb Klartext.
_OFFEN = ('offen', 'geschlossen')
KLARTEXT_MELDER = {
    'window': _OFFEN, 'door': _OFFEN, 'garage_door': _OFFEN, 'opening': _OFFEN,
    'lock': ('nicht abgeschlossen', 'abgeschlossen'), 'motion': ('Bewegung erkannt', 'keine Bewegung'),
    'occupancy': ('belegt', 'nicht belegt'), 'presence': ('anwesend', 'nicht anwesend'),
    'moisture': ('nass', 'trocken'), 'smoke': ('Rauch erkannt', 'kein Rauch'), 'gas': ('Gas erkannt', 'kein Gas'),
    'battery': ('Batterie schwach', 'Batterie in Ordnung'), 'problem': ('Problem', 'kein Problem'),
    'connectivity': ('verbunden', 'getrennt'),
}
KLARTEXT = {
    'cover': {'open': 'offen', 'closed': 'geschlossen', 'opening': 'öffnet gerade', 'closing': 'schließt gerade'},
    'lock': {'locked': 'abgeschlossen', 'unlocked': 'nicht abgeschlossen'},
    'media_player': {'playing': 'spielt gerade', 'paused': 'pausiert', 'buffering': 'lädt gerade', 'idle': 'spielt nichts', 'standby': 'spielt nichts',
                     'on': 'an', 'off': 'aus'},
    'person': {'home': 'zu Hause', 'not_home': 'nicht zu Hause'},
}
AN_AUS = {'on': 'an', 'off': 'aus'}
# Was ein Geraet laut Geraeteklasse ist. Der Name taeuscht oft: 'Kueche grosses Fenster' kann ein Rollo sein.
KLASSEN = {('binary_sensor', 'window'): 'Fenster', ('binary_sensor', 'door'): 'Tür', ('binary_sensor', 'garage_door'): 'Garagentor',
           ('binary_sensor', 'opening'): 'Öffnung', ('cover', 'shutter'): 'Rollo, kein Fenster', ('cover', 'blind'): 'Jalousie, kein Fenster',
           ('cover', 'shade'): 'Rollo, kein Fenster', ('cover', 'curtain'): 'Vorhang, kein Fenster', ('cover', 'awning'): 'Markise',
           ('cover', 'garage'): 'Garagentor', ('cover', 'gate'): 'Tor', ('cover', 'door'): 'Tür', ('cover', 'window'): 'Fenster'}


def klartext(typ: str, klasse: str, zustand: str) -> str:
    if zustand in ('unavailable', 'unknown'):
        return 'nicht erreichbar' if zustand == 'unavailable' else 'unbekannt'
    if typ == 'binary_sensor' and klasse in KLARTEXT_MELDER and zustand in AN_AUS:
        return KLARTEXT_MELDER[klasse][zustand == 'off']
    return KLARTEXT.get(typ, AN_AUS).get(zustand, zustand)


def _zustand_zeile(b: dict) -> str:
    """Ein Geraet mit Zustand in einer Zeile. Alle Attribute bleiben erhalten, die Einheit steht beim Wert."""
    attr = dict(b.get('attributes') or {})
    einheit = _wert(attr.pop('unit_of_measurement', ''))
    zustand = klartext(b.get('domain', ''), _wert(attr.get('device_class', '')), _wert(b.get('state', '')))
    if b.get('domain') == 'media_player' and _wert(b.get('state', '')) not in ('playing', 'paused', 'buffering', 'on'):
        attr = {k: v for k, v in attr.items() if not k.startswith(('media_', 'app_'))}  # sonst wirkt der letzte Titel, als liefe er noch
    klasse = KLASSEN.get((b.get('domain', ''), _wert(attr.get('device_class', ''))))
    if klasse:
        attr.pop('device_class')
    teile = [_namen(b)[0], b.get('domain', '') + (f' ({klasse})' if klasse else ''), _wert(b.get('areas', '')),
             'Zustand ' + zustand + (' ' + einheit if einheit else '')]
    teile += [f'{k} {_wert(v)}' for k, v in attr.items()]
    return '- ' + ' | '.join(t for t in teile if t)


def ergebnis(text: str) -> str:
    """'Live Context' von HA kompakt; alles andere bleibt unveraendert."""
    if 'Live Context' not in text or '- names:' not in text:
        return text
    try:
        d = json.loads(text)
        while isinstance(d, dict):
            d = d.get('result', d.get('data'))
    except json.JSONDecodeError:
        d = text
    if not isinstance(d, str):
        return text
    zeilen = d[d.index('- names:'):].split('\n')
    bloecke, ende = _bloecke(zeilen)
    if any(z.strip() for z in zeilen[ende:]) or not all(_namen(b) for b in bloecke):
        return text  # unbekanntes Format: lieber lang als unvollstaendig
    return 'Aktuelle Zustände (Name | Typ | Bereich | Zustand):\n' + '\n'.join(map(_zustand_zeile, bloecke))


def ergebnisse(msgs: list[dict]) -> list[dict]:
    return [dict(m, content=ergebnis(m['content'])) if m['role'] == 'tool' and isinstance(m.get('content'), str) else m
            for m in msgs]


# ---------- Eigene Skripte passend machen ----------
# (Zeichen fuer die Beschreibung, Zeichen je Feld): so wenig kuerzen wie noetig
KUERZUNGEN = [(None, None), (300, 90), (200, 60), (140, 40), (100, 0)]


def _kurz(text: str, n: int) -> str:
    text = re.sub(r'\s+', ' ', text or '').strip()
    if len(text) <= n:
        return text
    stueck = text[:n]
    punkt = max(stueck.rfind('. '), stueck.rfind('; '))
    return stueck[:punkt + 1] if punkt > n // 2 else stueck.rsplit(' ', 1)[0]


def skripte_kuerzen(tools: list[dict], stufe: int) -> list[dict]:
    n_text, n_feld = KUERZUNGEN[stufe]
    if n_text is None:
        return tools
    out = []
    for t in tools:
        if t.get('function', t)['name'].startswith('script__'):
            t = copy.deepcopy(t)
            fn = t.get('function', t)
            fn['description'] = _kurz(fn.get('description', ''), n_text)
            for p in ((fn.get('parameters') or {}).get('properties') or {}).values():
                if n_feld and p.get('description'):
                    p['description'] = _kurz(p['description'], n_feld)
                else:
                    p.pop('description', None)
        out.append(t)
    return out


# ---------- Strukturierte Ausgabe ----------
def feste_listen(tools: list[dict], haus) -> None:
    """Raum und Geraetetyp als feste Auswahl ins Schema schreiben, damit das Modell nichts erfindet."""
    from .autokorrektur import NAMENS_WERKZEUGE
    typen = sorted({g.domain for g in haus.geraete})
    if not typen:
        return
    for t in tools:
        fn = t.get('function', t)
        if fn['name'].split('__')[-1] not in NAMENS_WERKZEUGE:
            continue
        props = (fn.get('parameters') or {}).get('properties') or {}
        if 'area' in props and haus.bereiche:
            props['area'] = {**props['area'], 'type': 'string', 'enum': sorted(haus.bereiche)}
        dom = props.get('domain')
        if dom and 'enum' not in json.dumps(dom):
            props['domain'] = {'type': 'array', 'items': {'type': 'string', 'enum': typen}}
