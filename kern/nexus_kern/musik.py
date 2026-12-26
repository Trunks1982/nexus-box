"""Musik suchen und abspielen (Home Assistant: search_media + play_media, z. B. mit Music Assistant).

Eine Suche liefert bis zu 35 Treffer mit langen Kennungen. Das Modell sieht nur eine kurze, sortierte Liste mit Nummern und
waehlt eine Nummer; Kennung und Lautsprecher setzt der Kern ein. So kann sich das Modell nicht verschreiben.
"""
from __future__ import annotations

import copy
import difflib
import json
import re
from collections import Counter

from .autokorrektur import _n
from .wahrheit import fehlgeschlagen

SUCHEN, SPIELEN = 'search_media', 'play_media'
ZIEL = ('player_name', 'player_area', 'player_floor')
JE_ART = {'Radiosender': 5, 'Titel': 4, 'Interpret': 2, 'Album': 3, 'Playlist': 3, 'Sonstiges': 2}
ARTEN = {'artist': 'Interpret', 'album': 'Album', 'track': 'Titel', 'playlist': 'Playlist'}


def _kurz(name: str) -> str:
    return (name or '').split('__')[-1]


def werkzeuge(tools: list[dict]) -> list[dict]:
    """Abspielen per Nummer statt per Kennung."""
    if not {SUCHEN, SPIELEN} <= {_kurz(t.get('function', t)['name']) for t in tools}:
        return tools
    neues = any(_kurz(t.get('function', t)['name']) == 'neueste_musik' for t in tools)
    out = []
    for t in tools:
        name = _kurz(t.get('function', t)['name'])
        if name in (SUCHEN, SPIELEN):
            t = copy.deepcopy(t)
            fn = t.get('function', t)
            if name == SUCHEN:
                fn['description'] = ('Erster Schritt, um Musik oder RADIO abzuspielen: sucht Radiosender, Titel, Interpreten, Alben und Playlists. '
                                     'Auch bei „Mach das Radio an“. Danach play_media mit der Nummer aufrufen. NICHT für lauter, leiser, Pause, weiter oder aus.')
                props = fn['parameters']['properties']
                for f in [f for f in props if f.startswith('within_') or f == 'player_floor']:
                    props.pop(f)
                props['search_query'] = {'type': 'string', 'description': 'Nur Sender, Titel oder Interpret, z. B. "Radio Nord". Ohne "spiel" und ohne Raum. Nur "Radio" gesagt: "Radio"'}
                if neues:
                    props['wunsch'] = {'type': 'string', 'enum': ['normal', 'neuestes_album', 'neuestes_lied'],
                                       'description': 'neuestes_... = das neue, neueste oder aktuelle Album (CD) oder Lied eines Interpreten ist gewünscht; sonst normal'}
                    fn['parameters']['required'] = ['search_query', 'wunsch']
                props['player_area'] = {'type': 'string', 'description': 'Raum, nur wenn einer genannt wurde'}
            else:
                fn['description'] = 'Zweiter Schritt: spielt einen Treffer von search_media ab. Vorher immer search_media aufrufen.'
                fn['parameters'] = {'type': 'object', 'required': ['nummer'], 'properties': {
                    'nummer': {'type': 'integer', 'description': 'Nummer des Treffers aus search_media'}}}
        out.append(t)
    return out


def _treffer(text: str) -> list[dict] | None:
    try:
        d = json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return None
    for _ in range(3):
        if isinstance(d, dict) and 'results' not in d:
            d = d.get('data', d.get('result'))
    r = d.get('results') if isinstance(d, dict) else None
    return [x for x in r if isinstance(x, dict) and x.get('media_content_id') and x.get('can_play', True)] if isinstance(r, list) else None


def _art(x: dict) -> str:
    return 'Radiosender' if '://radio/' in x['media_content_id'] else ARTEN.get(x.get('media_class'), 'Sonstiges')


def auswahl(treffer: list[dict], frage: str) -> list[tuple[int, dict, str]]:
    """-> [(Stelle, Treffer, Art)], das Passendste zuerst, je Art nur ein paar, nichts doppelt."""
    q, w = _n(frage), set(_n(frage).split())

    def wert(x):
        t = _n(x.get('title') or '')
        return (0.5 * difflib.SequenceMatcher(None, q, t).ratio() + 0.5 * len(w & set(t.split())) / max(1, len(w))
                + (0.3 if t == q else 0.25 if _name(t) == _name(q) else 0) + 0.25 * x['media_content_id'].startswith('library://'))
    out, zahl, gesehen = [], {}, set()
    for i, x in sorted(enumerate(treffer), key=lambda ix: -wert(ix[1])):
        art = _art(x)
        k = (art, _n(x.get('title') or ''))
        if k in gesehen or zahl.get(art, 0) >= JE_ART[art]:
            continue
        gesehen.add(k)
        zahl[art] = zahl.get(art, 0) + 1
        out.append((i, x, art))
    return out[:12]


def _name(s: str) -> str:
    return ' '.join(w for w in _n(s).split() if w != 'radio') or _n(s)


def _ist_sender(x: dict) -> bool:
    return _art(x) == 'Radiosender'


def zweideutig(msgs: list[dict]) -> str:
    """Gerade gesucht, und ein Radiosender heisst genau wie ein Interpret, Titel oder Album? -> der Name, sonst ''"""
    if not msgs or msgs[-1]['role'] != 'tool' or not (t := _treffer(msgs[-1].get('content'))):
        return ''
    fn = next((tc['function'] for m in reversed(msgs) for tc in m.get('tool_calls') or [] if tc.get('id') == msgs[-1].get('tool_call_id')), None)
    if not fn or _kurz(fn['name']) != SUCHEN:
        return ''
    try:
        frage = str(json.loads(fn.get('arguments') or '{}').get('search_query') or '')
    except json.JSONDecodeError:
        return ''
    gleich = {_ist_sender(x) for x in t if _name(x.get('title') or '') == _name(frage)}
    return frage if len(gleich) == 2 else ''


ROEMISCH = {'1': 'i', '2': 'ii', '3': 'iii', '4': 'iv', '5': 'v', '6': 'vi', '7': 'vii', '8': 'viii', '9': 'ix', '10': 'x'}
FUELL = {'radio', 'folge', 'episode', 'nummer', 'teil', 'of', 'the', 'a', 'von', 'der', 'die', 'das', 'und', 'and'}
MAX_SUCHEN = 3
SPIELT = re.compile(r'gespielt|gestartet|\bspielt?\b|\bspiele\b|läuft', re.I)
NICHT = re.compile(r'\b(nicht|nichts|kein\w*)\b', re.I)


def _zahlen(s: str) -> list[str]:
    return [w for w in _n(s).split() if w.isdigit()]


def _aehnlich(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, a, b).ratio()


def passend(treffer: list[dict], frage: str) -> list[dict]:
    """Wurde eine Nummer genannt (Folge, Sender, Teil), muss der Treffer sie auch tragen. Sonst spielt die Box irgendetwas."""
    zahlen = _zahlen(frage)
    if not zahlen:
        return treffer
    alle = [w for w in _n(frage).split() if not w.isdigit()]
    worte = [w for w in alle if w not in FUELL] or alle

    def gut(x):
        t = _n(x.get('title') or '').split()
        if not all(z in t or ROEMISCH.get(z) in t for z in zahlen):
            return False
        return not worte or sum(any(_aehnlich(w, y) >= 0.8 for y in t) for w in worte) >= len(worte) / 2
    out = [x for x in treffer if gut(x)]
    if not out and all(re.fullmatch(r'19[5-9]\d|20[0-4]\d', z) for z in zahlen):
        return treffer  # nur ein Jahr ("Hits 2024"): steht oft nicht im Titel
    return out


def _abkuerzungen(treffer: list[dict], frage: str) -> list[str]:
    """Folgen heissen oft nur nach den Anfangsbuchstaben der Reihe. Die Reihe steht meist in den Treffern, auch wenn sie leicht verhoert wurde."""
    zahlen, name = _zahlen(frage), ' '.join(w for w in _n(frage).split() if not w.isdigit())
    if not zahlen or not name:
        return []
    reihen = Counter()
    for x in treffer:
        for teil in re.split(r' - |[|:()\[\]]', x.get('title') or ''):
            teil = ' '.join(w for w in _n(teil).split() if not w.isdigit())
            if len(teil.split()) >= 3 and _aehnlich(teil.replace(' ', ''), name.replace(' ', '')) >= 0.85:
                reihen[teil] += 1
    namen = [r for r, _ in reihen.most_common()] + [name]
    return list(dict.fromkeys(' '.join([''.join(w[0] for w in r.split()), *zahlen]).upper() for r in namen if len(r.split()) >= 3))


def nochmal(msgs: list[dict], ab: int) -> tuple[str, dict] | None:
    """Die Suche brachte die genannte Nummer nicht: -> (Werkzeug, Angaben) fuer eine weitere Suche"""
    if not msgs or msgs[-1]['role'] != 'tool':
        return None
    rufe = {tc.get('id'): tc['function'] for m in msgs[ab:] for tc in m.get('tool_calls') or []}
    gesucht, alle, letzte = [], [], None
    for m in msgs[ab:]:
        fn = rufe.get(m.get('tool_call_id')) if m['role'] == 'tool' else None
        if not fn:
            continue
        t = _treffer(m.get('content')) if _kurz(fn['name']) == SUCHEN else None
        if t is None:
            return None  # Fehler oder etwas anderes als eine Suche
        try:
            letzte = (fn['name'], json.loads(fn.get('arguments') or '{}'))
        except json.JSONDecodeError:
            return None
        frage = str(letzte[1].get('search_query') or '')
        if passend(t, frage):
            return None
        gesucht.append(frage)
        alle.append(t)
    if not letzte or len(gesucht) >= MAX_SUCHEN:
        return None
    neu = next((k for t, f in zip(alle, gesucht) for k in _abkuerzungen(t, f) if _n(k) not in map(_n, gesucht)), None)
    return (letzte[0], {**letzte[1], 'search_query': neu}) if neu else None


def _fehler(name: str, fehler: str, args: dict, haus) -> str:
    """Fehler von Home Assistant in Klartext, sonst haelt das Modell den Sender fuer unbekannt."""
    ort = args.get('player_area') or args.get('player_name') or (haus.raum if haus else '')
    wo = f' ({ort})' if ort else ''
    if 'did not match any entities' in fehler or 'unavailable' in fehler:
        grund = f'Der Lautsprecher{wo} ist gerade nicht erreichbar'
    elif 'Match' in fehler or 'No entities' in fehler:
        grund = f'Hier{wo} ist kein Lautsprecher freigegeben, der Musik suchen und abspielen kann'
    elif name == SPIELEN:
        grund = f'Der Sender oder Titel wurde gefunden, aber der Lautsprecher{wo} hat das Abspielen abgelehnt'
    else:
        grund = f'Die Musiksuche{wo} hat gerade nicht geklappt'
    return f'FEHLER: {grund}. Es spielt NICHTS. Sag genau das. Behaupte nicht, der Sender sei unbekannt, und versuche es nicht noch einmal.'


def verdichten(msgs: list[dict], ab: int, haus=None, sender: bool | None = None) -> tuple[list[dict], dict[int, dict]]:
    """Suchergebnisse dieser Runde kurz schreiben. -> (Nachrichten, {Nummer: Angaben fuer play_media})
    sender: bei gleichem Namen (siehe zweideutig) ist der Radiosender gemeint (True) oder die Musik (False)"""
    rufe, nummern, titel, out, suche = {}, {}, {}, list(msgs[:ab]), 0
    for m in msgs[ab:]:
        for tc in m.get('tool_calls') or []:
            rufe[tc.get('id')] = tc['function']
        fn = rufe.get(m.get('tool_call_id')) if m['role'] == 'tool' else None
        if fn and _kurz(fn['name']) in (SUCHEN, SPIELEN) and fehlgeschlagen(m.get('content')):
            try:
                args = json.loads(fn.get('arguments') or '{}')
            except json.JSONDecodeError:
                args = {}
            m = dict(m, content=_fehler(_kurz(fn['name']), m['content'], args, haus))
        elif fn and _kurz(fn['name']) == SUCHEN and isinstance(m.get('content'), str) and (t := _treffer(m['content'])) is not None:
            try:
                args = json.loads(fn.get('arguments') or '{}')
            except json.JSONDecodeError:
                args = {}
            zeilen = []
            frage, genau = _n(str(args.get('search_query') or '')), {}
            t = passend(t, frage)
            if sender is not None:
                t = [x for x in t if _ist_sender(x) == sender or (not sender and _name(x.get('title') or '') != _name(frage))]
            for rang, (_, x, art) in enumerate(auswahl(t, frage), 1):
                nr = suche * 50 + rang  # das Beste ist Nummer 1
                nummern[nr] = {'media_content_id': x['media_content_id'], 'media_content_type': x.get('media_content_type') or 'music',
                               **{k: args[k] for k in ZIEL if args.get(k)}}
                # Heisst ein Treffer genau wie gesucht, gilt er auch, wenn das Modell daneben einen aehnlichen derselben Art waehlt
                if art in genau:
                    nummern[nr] = nummern[genau[art]]
                elif _name(x.get('title') or '') == _name(frage):
                    genau[art] = nr
                titel[x['media_content_id']] = (x.get('title') or '').strip()
                eigen = ' | Favorit' if x['media_content_id'].startswith('library://') else ''
                zeilen.append(f"Nummer {nr} | {art} | {(x.get('title') or '').strip()[:80]}{eigen}")
            suche += 1
            m = dict(m, content=('Gefunden, noch wird NICHTS gespielt. Rufe play_media mit der passenden Nummer auf (das Beste steht oben):\n' + '\n'.join(zeilen))
                     if zeilen else 'Nichts Passendes gefunden. Es spielt NICHTS. Sag ehrlich, dass du es nicht gefunden hast.')
        elif fn and _kurz(fn['name']) == SPIELEN and '"success": true' in str(m.get('content')).replace('\\', '').replace(':true', ': true'):
            try:
                args = json.loads(fn.get('arguments') or '{}')
            except json.JSONDecodeError:
                args = {}
            # Home Assistant meldet nur "success"; den Raum wuerde das Modell sonst raten
            raum = args.get('player_area') or args.get('player_name')
            if not raum and haus and any(g.domain == 'media_player' and g.bereich == haus.raum for g in haus.geraete):
                raum = haus.raum
            m = dict(m, content=f"Läuft jetzt: {titel.get(args.get('media_content_id'), 'die Musik')}. " + (f'Ort: {raum}.' if raum else 'Der Ort ist nicht bekannt, nenne keinen.'))
        out.append(m)
    return out, nummern


def verlauf(msgs: list[dict]) -> tuple[list[str], dict[str, str], str | None]:
    """-> (gesuchte Namen, {Kennung: Titel aller Treffer}, was der letzte Aufruf spielte: Kennung, '' = nur gesucht, None = keine Musik oder Fehler)"""
    rufe, fragen, titel, letzte = {}, [], {}, None
    for m in msgs:
        for tc in m.get('tool_calls') or []:
            rufe[tc.get('id')] = tc['function']
        fn = rufe.get(m.get('tool_call_id')) if m['role'] == 'tool' else None
        if not fn:
            continue
        letzte = None
        try:
            a = json.loads(fn.get('arguments') or '{}')
        except json.JSONDecodeError:
            continue
        if fehlgeschlagen(m.get('content')):
            continue
        if _kurz(fn['name']) == SUCHEN and (t := _treffer(m.get('content'))) is not None:
            fragen.append(str(a.get('search_query') or ''))
            titel.update({x['media_content_id']: (x.get('title') or '').strip() for x in t})
            letzte = ''
        elif _kurz(fn['name']) == SPIELEN:
            letzte = str(a.get('media_content_id') or '') or None
    return fragen, titel, letzte


def genau_dies(msgs: list[dict], ab: int, gemerkt: dict[str, str]) -> tuple[str, dict | None] | None:
    """Wurde eben gezielt nach einem bekannten Titel gesucht? -> (Titel, Angaben fuer play_media oder None = nicht dabei)"""
    if not msgs or msgs[-1]['role'] != 'tool' or (t := _treffer(msgs[-1].get('content'))) is None:
        return None
    fn = next((tc['function'] for m in msgs[ab:] for tc in m.get('tool_calls') or [] if tc.get('id') == msgs[-1].get('tool_call_id')), None)
    if not fn or _kurz(fn['name']) != SUCHEN:
        return None
    try:
        args = json.loads(fn.get('arguments') or '{}')
    except json.JSONDecodeError:
        return None
    titel = gemerkt.get(args.get('search_query'))
    if not titel:
        return None
    worte = _n(re.sub(r'[(\[].*?[)\]]', '', titel)).split()
    rang = {'Album': 0, 'Titel': 1}
    gut = [x for _, x, art in auswahl(t, args['search_query']) if art in rang and all(w in _n(x.get('title') or '').split() for w in worte)]
    gut.sort(key=lambda x: rang[_art(x)])
    return titel, ({'media_content_id': gut[0]['media_content_id'], 'media_content_type': gut[0].get('media_content_type') or 'music',
                    **{k: args[k] for k in ZIEL if args.get(k)}} if gut else None)


def als_neuheit(args: dict) -> dict | None:
    """Suche mit dem Wunsch nach dem Neuesten -> Angaben fuer neueste_musik"""
    art = {'neuestes_album': 'album', 'neuestes_lied': 'lied'}.get(args.get('wunsch'))
    wer = re.sub(r'\b(das|die|der|von|neu(e\w*)?|aktuell\w*|album|cd|lied|song|single)\b', ' ', str(args.get('search_query') or ''), flags=re.I)
    wer = ' '.join(wer.split())
    return {'interpret': wer, 'art': art, 'abspielen': True, 'player_area': args.get('player_area')} if art and wer else None


def pruefen(name: str, args: dict, satz: str, haus) -> dict | None:
    """Aufruf des Modells -> Aufruf fuer Home Assistant; None = verwerfen."""
    from .wahrheit import nennt_raum
    if _kurz(name) == SPIELEN:
        if 'nummer' not in args:
            return None  # eigene Adressen spielt die Box nicht ab
        try:
            return haus.musik.get(int(args['nummer']))
        except (TypeError, ValueError):
            return None
    neu = {'search_query': re.sub(r'\bradio(?=antenne\b)', 'Radio ', str(args.get('search_query') or '').strip(), flags=re.I)}  # „Radioantenne Bayern“
    if not neu['search_query']:
        return None
    # Eine genannte Nummer darf nicht verloren gehen ("... 1304"); Prozent, Uhrzeiten und Mengen gehoeren nicht zum Titel
    rest = _n(satz)
    for b in haus.bereiche:
        rest = rest.replace(_n(b), ' ')
    for z in re.findall(r'(?<![a-z0-9])\d{2,}(?![a-z0-9]| (?:prozent|uhr|grad|sekunden?|minuten?|stunden?|lieder|titel|songs)\b)', rest):
        if not re.fullmatch(r'19[5-9]\d|20[0-4]\d', z) and '%' not in satz and ' uhr' not in rest and 'lautstaerke' not in rest and z not in re.findall(r'\d+', neu['search_query']):
            neu['search_query'] += ' ' + z
    # Raum oder Lautsprecher nur, wenn genannt; sonst nimmt Home Assistant den Raum des Sprachgeraets
    raum = haus.bereich_finden(str(args.get('player_area') or '')) if args.get('player_area') else None
    genannt = [b for b in haus.bereiche if nennt_raum(satz, b)]
    if len(genannt) == 1:
        raum = genannt[0]
    if raum and (genannt or raum != haus.raum):
        neu['player_area'] = raum
    geraet = next((g for g in haus.geraete if g.domain == 'media_player' and args.get('player_name')
                   and _n(str(args['player_name'])) in map(_n, g.alle_namen())), None)
    if geraet and not genannt and any(nennt_raum(satz, x) for x in geraet.alle_namen()):
        neu['player_name'] = geraet.name
        neu.pop('player_area', None)
    return neu
