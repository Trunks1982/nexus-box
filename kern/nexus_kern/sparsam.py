"""Regeln nur fuer Rechner ohne Grafikkarte (Auswahl „Prozessor“).

Dort laeuft ein kleineres Modell. Es schreibt langsam, erfindet oefter Angaben und macht nach dem Erledigen gern weiter.
Mit Grafikkarte wird hiervon nichts benutzt.
"""
from __future__ import annotations

import re

from .autokorrektur import _n
from .wahrheit import nennt_raum, nur_frage

SCHALTBAR = {'light', 'switch', 'fan'}
AUS = re.compile(r'\b(aus|ab|ausmach\w*|ausschalt\w*|abschalt\w*|abstell\w*|ausknips\w*)\b', re.I)
AN = re.compile(r'\b(an|ein|anmach\w*|anschalt\w*|einschalt\w*|anknips\w*)\b', re.I)
VERNEINT = re.compile(r'\b(nicht|kein\w*|statt|sondern)\b', re.I)
TEILE = re.compile(r',|\bund\b|\bdann\b', re.I)
LICHT = re.compile(r'\b(licht|lichter|lampen?)\b', re.I)
ALLGEMEIN = re.compile(r'^(das |die |der )?(licht|lichter|lampen?|rollos?|rollladen|rolladen)\b', re.I)
UEBERALL = re.compile(r'\b(wo|wer|welche\w*|überall|räume\w*|haus|hause|am \w+sten)\b', re.I)
PLURAL = re.compile(r'\b(alle\w*|lichter|lampen)\b', re.I)
FUELL = re.compile(r'^\W*(?:(?:und|dann|so|ok|okay|also|jetzt)\b\W*)+', re.I)


def ohne_fuellwort(satz: str) -> str:
    """„und schalte das Licht aus“ ist ein Wunsch, nicht zwei."""
    return FUELL.sub('', satz)


def richtung(satz: str) -> str | None:
    """'HassTurnOn' oder 'HassTurnOff', wenn der Satz eindeutig nur eins davon verlangt."""
    if satz.strip().endswith('?') or nur_frage(satz) or VERNEINT.search(satz):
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
    # „Schalte das Licht aus“ ohne Raum und Geraet meint den Raum, in dem gesprochen wird
    raum = getattr(haus, 'raum', '')
    if (kurz in ('HassTurnOn', 'HassTurnOff', 'HassLightSet') and getattr(haus, 'allein', False) and raum and _n(raum) in raeume and bekannt
            and all(g.domain == 'light' and _n(g.bereich or '') != _n(raum) for g in bekannt) and LICHT.search(satz)
            and not [w for w in re.findall(r'(?<=\s)[A-ZÄÖÜ]\w+', satz) if not LICHT.fullmatch(w)] and not _nennt(satz, args, haus)
            and any(g.domain == 'light' and _n(g.bereich or '') == _n(raum) for g in haus.geraete)):
        args = {**{k: v for k, v in args.items() if k not in ('name', 'floor')}, 'area': raeume[_n(raum)], 'domain': ['light']}
    return args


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
