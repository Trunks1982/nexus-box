"""Regeln nur fuer Rechner ohne Grafikkarte (Auswahl „Prozessor“).

Dort laeuft ein kleineres Modell. Es schreibt langsam, erfindet oefter Angaben und macht nach dem Erledigen gern weiter.
Mit Grafikkarte wird hiervon nichts benutzt.
"""
from __future__ import annotations

import difflib
import json
import re

import httpx

from .autokorrektur import _n
from .bestaetigung import bestaetigung
from .musik import _treffer as musik_treffer
from .wahrheit import fehlgeschlagen, nennt_raum, nur_frage

SCHALTBAR = {'light', 'switch', 'fan'}
AUS = re.compile(r'\b(aus|ab|ausmach\w*|ausschalt\w*|abschalt\w*|abstell\w*|ausknips\w*)\b', re.I)
AN = re.compile(r'\b(an|ein|anmach\w*|anschalt\w*|einschalt\w*|anknips\w*)\b', re.I)
VERNEINT = re.compile(r'\b(nicht|kein\w*|statt|sondern)\b', re.I)
TEILE = re.compile(r',|\bund\b|\bdann\b', re.I)
LICHT = re.compile(r'\b(licht|lichter|lampen?)\b', re.I)
ALLGEMEIN = re.compile(r'^(das |die |der )?(licht|lichter|lampen?|rollos?|rollladen|rolladen)\b', re.I)
UEBERALL = re.compile(r'\b(wo|wer|welche\w*|überall|räume\w*|haus|hause|am \w+sten)\b', re.I)
PLURAL = re.compile(r'\b(alle\w*|lichter|lampen)\b', re.I)
FARBE = re.compile(r'(?<![a-zäöüß])(rot|grün|blau|gelb|orange|lila|violett|pink|rosa|türkis|cyan|magenta|weiß|warm|kalt|kühl|neutral|bunt|gold)|farb|kelvin|tageslicht', re.I)
WERT = re.compile(r'\d|prozent|hell|dunk|dimm|halb|voll|stark|schwach|maxim|minim|stufe', re.I)
PROZENT = re.compile(r'\b(\d{1,3}) ?(?:%|prozent\b)', re.I)
WO = re.compile(r'\b(wo|wohin)\b', re.I)
SPIEL = re.compile(r'\b(spiel\w*|abspiel\w*)\b', re.I)
STUMM = re.compile(r'stumm|mute|\b(ton|laut\w*|leise\w*|still|ruhe)\b', re.I)
SCHALTWORT = re.compile(r'\b(mach\w*|\w*schalt\w*|stell\w*|dreh\w*|fahr\w*|fähr\w*|öffne\w*|schließ\w*|knips\w*|lass\w*|setz\w*|sperr\w*|dimm\w*|auf|zu|hoch|runter|rauf|rollo\w*|rol+ad\w*|tür\w*|tor|schloss)\b', re.I)
LENKBAR = {'light', 'switch', 'fan', 'cover', 'lock', 'media_player'}
KAPUTT = re.compile(r'<\s*/?\s*(tool_?call|function|parameter)', re.I)
FUELL = re.compile(r'^\W*(?:(?:und|dann|so|ok|okay|also|jetzt)\b\W*)+', re.I)


def ohne_fuellwort(satz: str) -> str:
    """„und schalte das Licht aus“ ist ein Wunsch, nicht zwei."""
    return FUELL.sub('', satz)


def richtung(satz: str) -> str | None:
    """'HassTurnOn' oder 'HassTurnOff', wenn der Satz eindeutig nur eins davon verlangt."""
    if satz.strip().endswith('?') or nur_frage(satz) or VERNEINT.search(satz) or SPIEL.search(satz):  # „Spiel … ab“
        return None
    an, aus = bool(AN.search(satz)), bool(AUS.search(satz))
    return None if an == aus else 'HassTurnOn' if an else 'HassTurnOff'


def _nennt(satz: str, args: dict, haus) -> bool:
    """Kommt das Geraet oder sein Raum in diesem Satz vor?"""
    namen = [x for g in haus.geraete if args.get('name') and _n(args['name']) in map(_n, g.alle_namen()) for x in [*g.alle_namen(), g.bereich] if x]
    return any(nennt_raum(satz, x) for x in [*namen, args.get('area') or ''] if x)


def teilsatz(args: dict, satz: str, haus) -> str:
    """Der Teil des Satzes, in dem das Geraet steht; „Garagentor zu und Flurlicht aus“ sind zwei Wuensche."""
    passend = [x for x in TEILE.split(satz) if x.strip() and _nennt(x, args, haus)]
    return passend[0].strip() if len(passend) == 1 and len(TEILE.split(satz)) > 1 else satz


def richtung_fuer(args: dict, satz: str, haus) -> str | None:
    """Bei „Flurlicht an und Badlicht aus“ zaehlt der Teil des Satzes, in dem das Geraet steht."""
    if r := richtung(satz):
        return r
    if satz.strip().endswith('?') or nur_frage(satz) or VERNEINT.search(satz):
        return None
    return richtung(teilsatz(args, satz, haus))


def lautsprecher(kurz: str, args: dict, satz: str, haus) -> dict:
    """„Lautstärke auf 70“ meint den Lautsprecher im genannten Raum, sonst den hier; das kleine Modell nimmt gern irgendeinen."""
    if not kurz.startswith(('HassMedia', 'HassSetVolume')) or UEBERALL.search(satz) or PLURAL.search(satz):
        return args
    genannt = [b for b in haus.bereiche if nennt_raum(satz, b)]
    genannt = [b for b in genannt if not any(b != c and nennt_raum(c, b) for c in genannt)]
    raum = genannt[0] if len(genannt) == 1 else '' if genannt else getattr(haus, 'raum', '')
    if not raum or not any(g.domain == 'media_player' and _n(g.bereich or '') == _n(raum) for g in haus.geraete):
        return args
    if args.get('name'):
        ziele = [g for g in haus.geraete if g.domain == 'media_player' and _n(args['name']) in map(_n, g.alle_namen())]
        if not ziele or any(_n(g.bereich or '') == _n(raum) for g in ziele):
            return args
        worte = {w for g in ziele for x in g.alle_namen() for w in _n(x).split() if len(w) >= 4} - {w for b in haus.bereiche for w in _n(b).split()}
        if worte & set(_n(satz).split()) or (not genannt and _nennt(satz, args, haus)):
            return args  # „Fernseher leiser“
    elif not args.get('area') or _n(args['area']) == _n(raum):
        return args
    return {**{k: v for k, v in args.items() if k not in ('name', 'floor', 'device_class')}, 'area': raum}


def _ziel_typen(args: dict, haus) -> set[str]:
    d = args.get('domain') or []
    if d:
        return {d} if isinstance(d, str) else set(d)
    return {g.domain for g in haus.geraete if args.get('name') and _n(args['name']) in map(_n, g.alle_namen())}


def helligkeit(kurz: str, args: dict, haus) -> dict | None:
    """Prozent fuer eine Lampe, aber beim falschen Werkzeug gelandet -> Angaben fuer HassLightSet"""
    wert = args.get('position' if kurz == 'HassSetPosition' else 'volume_level') if kurz in ('HassSetPosition', 'HassSetVolume') else None
    return {'name': args['name'], 'brightness': wert} if wert is not None and args.get('name') and _ziel_typen({'name': args['name']}, haus) == {'light'} else None


def werkzeug(kurz: str, args: dict, satz: str, haus, schon_geschaltet: bool) -> str:
    """Lampen und Schalter: Das Tunwort im Satz gilt. Nachsehen statt schalten hilft bei „Licht aus“ auch niemandem."""
    if haus is None:
        return kurz
    if kurz == 'HassSetPosition' and args.get('position') in (0, 100) and not re.search(r'\d|prozent|hundert|null', satz, re.I) and not nur_frage(satz):
        return 'HassTurnOn' if args['position'] else 'HassTurnOff'  # ganz auf oder zu, das bestaetigt die Box dann auch so
    r = richtung_fuer(args, satz, haus)
    if not r:
        return kurz
    typen = _ziel_typen(args, haus)
    if not typen or not typen <= SCHALTBAR:
        return kurz
    if kurz in ('HassTurnOn', 'HassTurnOff') or (kurz == 'HassLightSet' and not any(args.get(k) is not None for k in ('brightness', 'color', 'temperature'))) or (kurz == 'GetLiveContext' and not schon_geschaltet and (args.get('name') or args.get('area'))):
        return r
    return kurz


def richten(kurz: str, args: dict, satz: str, haus) -> dict:
    """Typische Schreibfehler des kleinen Modells, bevor die uebrigen Pruefungen kommen."""
    args = dict(args)
    d = args.get('domain') or []
    d = [d] if isinstance(d, str) else [x for x in d if isinstance(x, str)]
    typen = {g.domain for g in haus.geraete}
    for x in [x for x in d if x not in typen]:  # Geraetename statt Typ
        if not args.get('name') and any(_n(x) in map(_n, g.alle_namen()) for g in haus.geraete):
            args['name'] = x
        d.remove(x)
    if d:
        args['domain'] = d
    else:
        args.pop('domain', None)
    bekannt = [g for g in haus.geraete if args.get('name') and _n(args['name']) in map(_n, g.alle_namen())]
    raeume = {_n(b): b for b in haus.bereiche}
    if args.get('name') and not bekannt and _n(args['name']) in raeume and LICHT.search(satz) and kurz in ('HassTurnOn', 'HassTurnOff', 'HassLightSet'):
        args['area'], args['domain'], d = raeume[_n(args.pop('name'))], ['light'], ['light']  # Raum statt Geraet: „Licht im Büro“
    if args.get('name') and not bekannt and d and _n(str(args.get('area') or '')) in raeume and ALLGEMEIN.search(args['name']):
        args.pop('name')  # „Licht im Badezimmer“ ist kein Geraet: der Raum genuegt
    im_satz = [g for g in haus.geraete if any(nennt_raum(satz, x) for x in g.alle_namen())]
    if args.get('name') and not bekannt and len(im_satz) == 1:
        args['name'], bekannt = im_satz[0].name, im_satz  # verschrieben, im Satz steht es richtig
    raum_genannt = nennt_raum(satz, str(args.get('area') or '-'))
    if kurz == 'GetLiveContext' and args.get('area') and not raum_genannt and not re.search(r'\bhier\b', satz, re.I):
        if len(im_satz) == 1 and not args.get('name'):
            args = {'name': im_satz[0].name}  # der Raum des Sprachgeraets war nur geraten
        elif UEBERALL.search(satz) and d:
            args.pop('area')
    if kurz == 'GetLiveContext' and d and bekannt and UEBERALL.search(satz) and not _nennt(satz, {'name': args['name']}, haus):
        args.pop('name')  # „Wo ist es am wärmsten?“ braucht alle, nicht einen
    if kurz.startswith(('HassMedia', 'HassSetVolume')) and not args.get('name') and len(im_satz) == 1 and im_satz[0].domain == 'media_player':
        args['name'] = im_satz[0].name
    if (kurz in ('HassTurnOn', 'HassTurnOff') and PLURAL.search(satz) and LICHT.search(satz) and bekannt and bekannt[0].domain == 'light'
            and bekannt[0] not in im_satz and nennt_raum(satz, bekannt[0].bereich or '-')):
        args = {'area': bekannt[0].bereich, 'domain': ['light']}  # „alle Lichter“ ist mehr als eine Lampe
        bekannt = []
    if kurz == 'HassLightSet':  # Farbe oder Helligkeit, von der im Satz nichts steht
        teil = teilsatz(args, satz, haus)
        teil = teil if richtung(teil) else satz
        if not FARBE.search(teil):
            args.pop('color', None)
            args.pop('temperature', None)
        if richtung(teil) and not WERT.search(teil):
            args.pop('brightness', None)
    # „Schalte das Licht aus“ ohne Raum und Geraet meint den Raum, in dem gesprochen wird, auch mitten im Gespraech
    raum = getattr(haus, 'raum', '')
    if (kurz in ('HassTurnOn', 'HassTurnOff', 'HassLightSet') and raum and _n(raum) in raeume and bekannt
            and all(g.domain == 'light' and _n(g.bereich or '') != _n(raum) for g in bekannt) and LICHT.search(satz)
            and not [w for w in re.findall(r'(?<=\s)[A-ZÄÖÜ]\w+', satz) if not LICHT.fullmatch(w)] and not _nennt(satz, args, haus)
            and any(g.domain == 'light' and _n(g.bereich or '') == _n(raum) for g in haus.geraete)):
        args = {**{k: v for k, v in args.items() if k not in ('name', 'floor')}, 'area': raeume[_n(raum)], 'domain': ['light']}
    return lautsprecher(kurz, args, satz, haus)


def raum_pruefen(kurz: str, args: dict, satz: str, haus) -> dict:
    """„Alle Lichter im Wohnzimmer aus“ darf keine Lampe in der Küche schalten. Zum Schluss pruefen, wenn der Name feststeht."""
    if kurz not in ('HassTurnOn', 'HassTurnOff') or not LICHT.search(satz) or _ziel_typen(args, haus) != {'light'}:
        return args
    genannt = [b for b in haus.bereiche if nennt_raum(satz, b)]
    if args.get('name'):
        ziele = [g for g in haus.geraete if _n(args['name']) in map(_n, g.alle_namen())]
    else:
        ziele = [g for g in haus.geraete if g.domain == 'light' and args.get('area') and _n(g.bereich or '') == _n(args['area'])]
    if len(genannt) != 1 or not ziele or any(_n(g.bereich or '') == _n(genannt[0]) for g in ziele):
        return args
    if any(nennt_raum(satz, x) for g in ziele for x in g.alle_namen()):
        return args  # die Lampe selbst steht im Satz
    return {'area': genannt[0], 'domain': ['light']}


def angaben(args: dict, satz: str, haus) -> dict:
    """Steht das Geraet fest, genuegt sein Name. Ein Stockwerk zaehlt nur, wenn es im Satz vorkommt."""
    args = dict(args)
    if args.get('floor') and _n(str(args['floor'])).replace(' ', '') not in _n(satz).replace(' ', ''):
        args.pop('floor')
    if args.get('name') and haus is not None and sum(_n(args['name']) in map(_n, g.alle_namen()) for g in haus.geraete) == 1:
        for k in ('area', 'floor', 'domain', 'device_class'):
            args.pop(k, None)
    return args


# ---------- Weniger schreiben lassen ----------
def einzeln(satz: str) -> bool:
    """Ein einziger Wunsch, der nicht mehrere Lampen meint"""
    return len([x for x in TEILE.split(ohne_fuellwort(satz)) if x.strip()]) == 1 and not PLURAL.search(satz) and not nur_frage(satz) and not VERNEINT.search(satz)


ALLERWELT = {'licht', 'lichter', 'lampe', 'lampen', 'das licht', 'die lampe'}  # so heisst manches Geraet, gemeint ist damit im Satz aber keins davon


def raumnamen(haus) -> set[str]:
    """Manche Geraete heissen zusaetzlich wie ihr Raum („Wohnzimmer“, „im Büro“). „Licht im Wohnzimmer“ meint aber alle Lampen dort."""
    return {v + _n(b) for b in haus.bereiche for v in ('', 'im ', 'in ', 'in der ', 'auf der ', 'auf dem ')}


def genuegt(kurz: str, name: str, satz: str, haus) -> dict | None:
    """Das Modell hat Werkzeug und Geraet geschrieben. Steht damit alles fest? -> Angaben, sonst weiterschreiben lassen"""
    if kurz in ('HassTurnOn', 'HassTurnOff', 'HassLightSet') and raeume_schalten(satz, haus):
        return {'name': name}  # die Raeume stehen alle im Satz, siehe je_raum
    ziele = [g for g in haus.geraete if _n(name) in map(_n, g.alle_namen())]
    if len(ziele) != 1:
        return None
    g = ziele[0]
    allein = g.domain == 'light' and LICHT.search(satz) and g.bereich and sum(x.domain == 'light' and x.bereich == g.bereich for x in haus.geraete) == 1
    raeume = raumnamen(haus) | ALLERWELT
    if not allein and not any(nennt_raum(satz, x) for x in g.alle_namen() if _n(x) not in raeume):
        return None
    if kurz in ('HassTurnOn', 'HassTurnOff'):
        return None if WERT.search(satz) or FARBE.search(satz) else {'name': name}
    if kurz not in ('HassLightSet', 'HassSetPosition') or FARBE.search(satz):
        return None
    zahlen = PROZENT.findall(satz)
    if len(zahlen) == 1 and len(re.findall(r'\d+', satz)) == 1 and int(zahlen[0]) <= 100:
        return {'name': name, 'brightness' if kurz == 'HassLightSet' else 'position': int(zahlen[0])}
    return {'name': name} if kurz == 'HassLightSet' and richtung(satz) and not WERT.search(satz) else None


async def kurz_fragen(http, url: str, anfrage: dict, satz: str, haus) -> httpx.Response:
    """Wie eine normale Anfrage, hoert aber auf, sobald Werkzeug und Geraet feststehen. Raum, Stockwerk und Typ danach braucht niemand."""
    inhalt, rufe, zeiten, ende, letzte = '', [], {}, None, {}
    async with http.stream('POST', url, json={**anfrage, 'stream': True, 'timings_per_token': True, 'stream_options': {'include_usage': True}}) as r:
        if r.status_code >= 400:
            return httpx.Response(r.status_code, content=await r.aread(), request=r.request)
        async for zeile in r.aiter_lines():
            if not zeile.startswith('data:') or zeile[5:].strip() == '[DONE]':
                continue
            d = json.loads(zeile[5:])
            if d.get('error'):
                return httpx.Response(500, json=d, request=r.request)
            zeiten, letzte = d.get('timings') or zeiten, {**letzte, **{k: v for k, v in d.items() if v is not None}}
            for c in d.get('choices') or []:
                ende = c.get('finish_reason') or ende
                inhalt += (c.get('delta') or {}).get('content') or ''
                for t in (c.get('delta') or {}).get('tool_calls') or []:
                    i, f = t.get('index', 0), t.get('function') or {}
                    while len(rufe) <= i:
                        rufe.append({'id': '', 'type': 'function', 'function': {'name': '', 'arguments': ''}})
                    rufe[i]['id'] = t.get('id') or rufe[i]['id']
                    rufe[i]['function']['name'] += f.get('name') or ''
                    rufe[i]['function']['arguments'] += f.get('arguments') or ''
            if len(rufe) == 1 and (m := re.match(r'\{\s*"(?:name|area)"\s*:\s*("(?:[^"\\]|\\.)*")', rufe[0]['function']['arguments'])):
                if a := genuegt(rufe[0]['function']['name'].split('__')[-1], json.loads(m.group(1)) if '"name"' in m.group(0) or raeume_schalten(satz, haus) else '', satz, haus):
                    rufe[0]['function']['arguments'], ende = json.dumps(a, ensure_ascii=False), 'tool_calls'
                    break  # Verbindung zu = das Modell hoert auf zu rechnen
    nutzung = letzte.get('usage') or {'prompt_tokens': (zeiten.get('cache_n') or 0) + (zeiten.get('prompt_n') or 0), 'completion_tokens': zeiten.get('predicted_n') or 0}
    nutzung.setdefault('total_tokens', nutzung['prompt_tokens'] + nutzung['completion_tokens'])
    nachricht = {'role': 'assistant', 'content': inhalt or None, **({'tool_calls': rufe} if rufe else {})}
    return httpx.Response(200, request=httpx.Request('POST', url), json={
        'id': letzte.get('id', 'nexus'), 'object': 'chat.completion', 'created': letzte.get('created', 0), 'model': letzte.get('model', ''),
        'choices': [{'index': 0, 'message': nachricht, 'finish_reason': ende or 'stop'}], 'usage': nutzung, 'timings': zeiten})


def bestaetigungen(satz: str, rufe: list, haus) -> str | None:
    """„Licht am Bett aus und das Licht im Büro an“: Ist jeder Teil erledigt, je ein kurzer Satz statt einer weiteren Runde"""
    teile = [x.strip() for x in TEILE.split(satz) if x.strip()]
    if len(teile) < 2 or len(rufe) != len(teile) or _frage(satz):
        return None
    passend = [teilsatz(a, satz, haus) for _, a, _ in rufe]
    if sorted(passend) != sorted(teile):
        return None
    saetze = [bestaetigung(t, [r], haus) for t, r in zip(passend, rufe)]
    return ' '.join(saetze) if all(saetze) else None


def _frage(satz: str) -> bool:
    return satz.strip().endswith('?') or nur_frage(satz) or bool(VERNEINT.search(satz))


def personen(satz: str, haus) -> list[str]:
    """„Wo sind Alex und Kim?“ -> beide; [] = nicht eindeutig nur danach gefragt"""
    if not WO.search(satz) or AN.search(satz) or AUS.search(satz):
        return []
    da = [g for g in haus.geraete if any(nennt_raum(satz, x) for x in g.alle_namen())]
    namen = {_n(g.name): g for g in haus.geraete if g.domain == 'person'}
    for w in re.findall(r'(?<=\s)[A-ZÄÖÜ]\w{2,}', satz):  # Vornamen kommen oft in anderer Schreibweise an
        if not any(nennt_raum(w, t) for g in da for x in g.alle_namen() for t in x.split()):
            nah = difflib.get_close_matches(_n(w), list(namen), n=2, cutoff=0.8)
            if len(nah) != 1:
                return []  # nach jemand Unbekanntem gefragt: nicht einfach weglassen
            if namen[nah[0]] not in da:
                da.append(namen[nah[0]])
    return [g.name for g in da] if len(da) > 1 and all(g.domain == 'person' for g in da) else []


# ---------- Mehrere Raeume, grundlose Aufrufe, Abschluss ----------
def verstanden(satz: str, haus) -> str:
    """„Wadezimmer“ -> „Badezimmer“, wenn es nur ein Raum sein kann"""
    satz = _lampennamen(satz, haus)
    raeume = {_n(b): b for b in haus.bereiche}
    bekannt = [*haus.bereiche, *(x for g in haus.geraete for x in g.alle_namen())]
    if not re.search(r'temperatur', satz, re.I):  # „temp büro“
        satz = re.sub(r'\btemp\b\.?', 'Temperatur', satz, flags=re.I)
    if len(satz.split()) <= 6 and (AN.search(satz) or AUS.search(satz)):  # „Nicht im Büro an“ war „Licht im Büro an“
        satz = re.sub(r'^\W*Nicht(?= (?:an|aus|im|in|wieder)\b)', 'Licht', satz)
    for w in re.findall(r'\b[A-ZÄÖÜ]\w{5,}', satz):
        if any(nennt_raum(x, w) for x in bekannt):
            continue
        nah = sorted(((difflib.SequenceMatcher(None, _n(w), n).ratio(), b) for n, b in raeume.items()), reverse=True)
        if nah and nah[0][0] >= 0.88 and (len(nah) == 1 or nah[0][0] - nah[1][0] > 0.05):
            satz = re.sub(rf'\b{re.escape(w)}\b', nah[0][1], satz)
        elif b := _zimmer(_n(w), raeume):
            satz = re.sub(rf'\b{re.escape(w)}\b', b, satz)
    return satz


ENGLISCH = {'of': 'auf', 'road': 'rot', 'red': 'rot', 'blue': 'blau', 'green': 'grün'}


def _lampennamen(satz: str, haus) -> str:
    """„Flurdecken, Lampe an“ oder „Flurdeckenlampe an“ -> „Flur Deckenlampe an“; „Badlicht of road“ -> „Badlicht auf rot“"""
    schaltbar = [x for g in haus.geraete if g.domain in SCHALTBAR for x in g.alle_namen()]
    zusammen = {re.sub(r'\W', '', x.lower()): x for x in schaltbar if ' ' in x}
    for z, name in sorted(zusammen.items(), key=lambda x: -len(x[0])):
        if len(z) >= 8 and not nennt_raum(satz, name) and sum(re.sub(r'\W', '', x.lower()) == z for x in schaltbar) == 1:
            satz = re.sub(r'\b' + r'[\s,.-]{0,2}'.join(map(re.escape, z)) + r'\b', lambda _: name, satz, flags=re.I)
    if len(satz.split()) <= 12 and not SPIEL.search(satz) and any(g.domain == 'light' and any(nennt_raum(satz, x) for x in g.alle_namen()) for g in haus.geraete):
        eigene = {w for x in [*haus.bereiche, *(y for g in haus.geraete for y in g.alle_namen())] for w in _n(x).split()}
        satz = re.sub(r'\b(' + '|'.join(ENGLISCH) + r')\b', lambda m: m[0] if m[0].lower() in eigene else ENGLISCH[m[0].lower()], satz, flags=re.I)
    return satz


def nichts_erfinden(kurz: str, args: dict, satz: str, haus) -> tuple[str, dict]:
    """„Lampe an“ ist kein Wunsch nach Rot: Verlangt der Satz nur an oder aus, faellt eine erfundene Farbe oder Helligkeit weg"""
    if kurz != 'HassLightSet' or FARBE.search(satz) or WERT.search(satz) or nur_frage(satz) or not (args.get('name') or args.get('area')):
        return kurz, args
    r = richtung(teilsatz(args, satz, haus))
    if not r and not (AN.search(satz) and AUS.search(satz)):
        return kurz, args  # „gemütlich“, „wie im Kino“: hier darf das Modell waehlen
    return r or 'HassTurnOn', {k: v for k, v in args.items() if k not in ('color', 'temperature', 'brightness')}


def _zimmer(wort: str, raeume: dict[str, str]) -> str | None:
    """„Stafzimmer“ -> „Schlafzimmer“: Bei …zimmer zaehlt nur der Anfang. Gleiche Selbstlaute, sonst wuerde aus „Schulzimmer“ das Schlafzimmer."""
    laute = lambda x: re.sub(r'[^aeiou]', '', x)
    vorn = wort.removesuffix('zimmer')
    if vorn == wort or len(vorn) < 3:
        return None
    nah = sorted(((difflib.SequenceMatcher(None, vorn, v).ratio(), laute(vorn) == laute(v), b) for n, b in raeume.items() if (v := n.removesuffix('zimmer')) != n), reverse=True)
    return nah[0][2] if nah and nah[0][0] >= 0.54 and nah[0][1] and (len(nah) == 1 or nah[0][0] - nah[1][0] >= 0.2) else None


def raeume_schalten(satz: str, haus) -> list[str]:
    """„Licht im Schlafzimmer und Badezimmer an“ -> beide Raeume; [] = der Satz verlangt noch etwas anderes"""
    if not richtung(satz) or not LICHT.search(satz) or WERT.search(satz) or FARBE.search(satz) or re.search(r'\b(außer|wenn|falls|bis|in \w+ (minute|stunde)\w*)\b', satz, re.I):
        return []
    da = [b for b in haus.bereiche if nennt_raum(satz, b)]
    da = [b for b in da if not any(b != c and _n(b) in _n(c) for c in da)]
    if len(da) < 2 or not all(any(g.domain == 'light' and g.bereich == b for g in haus.geraete) for b in da):
        return []
    rest = f' {_n(satz)} '
    for b in da:
        rest = rest.replace(f' {_n(b)} ', ' ')
    fremd = [w for w in re.findall(r'(?<=\s)[A-ZÄÖÜ]\w+', satz) if f' {_n(w)} ' in rest and not LICHT.fullmatch(w)]
    return [] if fremd else sorted(da, key=lambda b: _n(satz).find(_n(b)))


def je_raum(satz: str, haus, vorher: list, erlaubt: set[str]) -> list[tuple[str, dict]] | None:
    """-> die noch fehlenden Aufrufe, einer je Raum; None = trifft hier nicht zu"""
    raeume = raeume_schalten(satz, haus)
    ziel = next((e for e in erlaubt if e.split('__')[-1] == richtung(satz)), None) if raeume else None
    if not ziel:
        return None
    alle = [(ziel, {'area': b, 'domain': ['light']}) for b in raeume]
    return [(n, a) for n, a in alle if (n, json.dumps(a, sort_keys=True)) not in vorher]


def begruendet(kurz: str, args: dict, satz: str, haus) -> dict | None:
    """Kommt der Aufruf ueberhaupt aus diesem Satz? „Spiel …“ darf keine Lampe ausschalten. -> Angaben oder None"""
    if kurz in ('HassMediaPlayerMute', 'HassMediaPlayerUnmute'):
        return args if STUMM.search(satz) else None
    if kurz not in ('HassTurnOn', 'HassTurnOff', 'HassLightSet', 'HassSetPosition'):
        return args
    typen = _ziel_typen(args, haus)
    if not typen or not typen <= LENKBAR or _nennt(satz, args, haus):
        return args
    genannt = [b for b in haus.bereiche if nennt_raum(satz, b)]
    if typen == {'light'} and not getattr(haus, 'gelernt', False):  # „Stehlampe“, „Gästezimmer“: gibt es nicht, also auch nichts anderes schalten
        ziele = [g for g in haus.geraete if g.domain == 'light' and (_n(args['name']) in map(_n, g.alle_namen()) if args.get('name') else _n(g.bereich or '') == _n(args.get('area') or '-'))]
        worte = _n(' '.join(x for g in ziele for x in [*g.alle_namen(), g.bereich or '']))
        bekannte = [*haus.bereiche, *(x for g in haus.geraete for x in g.alle_namen())]
        for w in re.findall(r'\b[A-ZÄÖÜ]\w+', satz):
            if (m := re.fullmatch(r'(\w{3,}?)(lampen?|lichter|licht|leuchten?|zimmer|raum)', _n(w))) and m.group(1) not in worte and not any(nennt_raum(x, w) for x in bekannte):
                return None
    if genannt and kurz in ('HassTurnOn', 'HassTurnOff') and typen == {'light'} and not getattr(haus, 'allein', False) and len(genannt) == 1:
        return {'area': genannt[0], 'domain': ['light']}  # „Badezimmer war es“: der Raum gilt, nicht das Geraet von vorhin
    if SPIEL.search(satz):
        return None
    if any(x.search(satz) for x in (AN, AUS, LICHT, WERT, FARBE, SCHALTWORT)):
        return args
    return args if not genannt and not getattr(haus, 'allein', False) and len(satz.split()) <= 3 else None  # „Ja bitte“


def fazit(rufe: list, haus, ergebnisse: list[str]) -> str:
    """Was in dieser Runde wirklich geklappt hat, je ein kurzer Satz; '' = nichts Eindeutiges"""
    saetze = []
    for name, a, inhalt in rufe:
        if fehlgeschlagen(inhalt):
            continue
        if name == 'play_media' and '"success":true' in inhalt.replace('\\', '').replace(' ', ''):
            titel = next((x.get('title') for e in ergebnisse for x in musik_treffer(e) or [] if x['media_content_id'] == a.get('media_content_id')), None)
            saetze.append(f'{titel.strip()} läuft.' if titel else 'Die Musik läuft.')
        elif x := bestaetigung('Licht', [(name, a, inhalt)], haus):
            saetze.append(x)
    return ' '.join(dict.fromkeys(saetze))
