"""Klare Befehle und Fragen selbst verstehen, ohne Sprachmodell: Das spart mit Grafikkarte etwa eine Sekunde, auf dem Prozessor mehrere.

Wie die eingebaute Erkennung von Home Assistant, aber ohne Satzliste: Tunwort, Geraet und Raum muessen im Satz stehen, und es darf kein Wort
uebrig bleiben, das hier niemand kennt. Sonst entscheidet das Modell. Schloesser, Tore und Rollos bleiben immer beim Modell,
Musik nur mit Grafikkarte.
"""
from __future__ import annotations

import json
import re

import yaml

from .autokorrektur import _n
from .bestaetigung import _im_raum
from .musik import _name as _musikname
from .sparsam import ALLERWELT, LICHT, PROZENT, SCHALTBAR, SCHALTWORT, SPIEL, TEILE, VERNEINT, WO, _ziel_typen, ohne_fuellwort, raeume_schalten, raumnamen, richtung
from .wahrheit import fehlgeschlagen, nennt_raum, nur_frage
from .zuhause import arten_im_satz

NEBENBEI = set('ich wir du mir uns mal bitte doch jetzt gerade wieder das die der den dem ein eine einen im in ins am an aus ab auf bei beim vom von zu und hier '
               'schalte schalt schaltet schalten mach mache macht machen knips knipse stell stelle stellt dimm dimme dimmt dreh drehe anschalten ausschalten '
               'einschalten abschalten anmachen ausmachen licht lichter lampe lampen alle prozent kannst koenntest wuerdest moechte dass nexus hey ok okay danke'.split())
FARBWORT = {'rot': 'red', 'gruen': 'green', 'blau': 'blue', 'gelb': 'yellow', 'orange': 'orange', 'lila': 'purple', 'violett': 'purple', 'rosa': 'pink', 'pink': 'pink',
            'tuerkis': 'turquoise', 'magenta': 'magenta', 'weiss': 'white'}  # Warmweiss, Tageslicht und bunt entscheidet das Modell
FENSTERFRAGE = set('welche welches ist sind steht stehen das die der ein eins eines irgendein irgendeins irgendwo irgendwelche noch alle fenster offen geoeffnet auf zu geschlossen '
                   'gerade jetzt aktuell denn eigentlich bitte mal im in haus hause kannst du mir uns sagen ob nexus hey'.split())
BEZUG = {'es', 'sie', 'ihn', 'beide', 'beides'}
UNGENAU = re.compile(r'\b(musik|was|etwas|irgend\w*|lied(er)?|songs?|titel|sender|weiter|noch ?mal|wieder|nächste\w*|vorherige\w*|letzte\w*|neu\w*|aktuell\w*|lauter|leiser|'
                     r'playlist\w*|hörb\w*|spiel\w*|favorit\w*|prozent|uhr|minuten?|album|alben|cd|von|timer|wenn|danach|dann)\b', re.I)
FRAGEND = set('wo ist sind und gerade jetzt denn kannst du mir uns mal bitte sagen wie warm kalt hoch es im in der die das dem den temperatur temperaturen '
              'aktuell aktuelle welche wir haben eigentlich raumtemperatur nexus hey'.split())


def _farben(teil: str) -> list[str]:
    return [FARBWORT[w] for w in _n(teil).split() if w in FARBWORT]


def _teil(teil: str, haus, r: str | None, licht: bool, einziger: bool, knapp: bool = False, farbe: str = '') -> tuple[str, dict] | None:
    """Ein Wunsch -> (Kurzname des Werkzeugs, Angaben); None = nicht eindeutig"""
    text = f' {_n(teil)} '
    raeume_ = raumnamen(haus) | ALLERWELT
    genannt = [(max(n, key=len), g) for g in haus.geraete if (n := [_n(x) for x in g.alle_namen() if _n(x) and _n(x) not in raeume_ and nennt_raum(teil, x)])]
    genannt = [(n, g) for n, g in genannt if not any(n != m and f' {n} ' in f' {m} ' for m, _ in genannt)]
    im_raum = [f' {_n(b)} ' for b in haus.bereiche if f' {_n(b)} ' in text]
    genannt = [(n, g) for n, g in genannt if not any(f' {n} ' in b for b in im_raum)]  # „Kinderzimmer Mia“ ist der Raum, nicht die Person
    if len(genannt) > 1:
        return None
    if genannt:
        text = text.replace(f' {genannt[0][0]} ', ' ')
    raeume = [b for b in haus.bereiche if f' {_n(b)} ' in text]
    raeume = [b for b in raeume if not any(b != c and f' {_n(b)} ' in f' {_n(c)} ' for c in raeume)]
    if len(raeume) > 1:
        return None
    if raeume:
        text = text.replace(f' {_n(raeume[0])} ', ' ')
    elif not genannt:  # „Bürolicht“
        for b in sorted(haus.bereiche, key=len, reverse=True):
            if m := re.search(rf' {re.escape(_n(b))}(licht|lichter|lampe|lampen) ', text):
                raeume, licht, text = [b], True, text.replace(m.group(0), ' ')
                break
    prozent = PROZENT.findall(teil)
    zahlen = re.findall(r'\d+', text)
    if len(zahlen) != len(prozent) or len(prozent) > 1 or any(int(x) > 100 for x in prozent):
        return None
    farben = [w for w in text.split() if w in FARBWORT]
    if [w for w in text.split() if w not in NEBENBEI and w not in prozent and w not in farben and not (farben and w == 'farbe')]:
        return None
    if len(farben) > 1 or (farben and (prozent or r == 'HassTurnOff')):
        return None
    farbe = FARBWORT[farben[0]] if farben else '' if r or prozent else farbe
    if genannt:
        g = genannt[0][1]
        if g.domain not in SCHALTBAR or (raeume and g.bereich != raeume[0]) or sum(_n(g.name) in map(_n, x.alle_namen()) for x in haus.geraete) != 1:
            return None
        ziel, nur_licht = {'name': g.name}, g.domain == 'light'
    else:
        raum = raeume[0] if raeume else getattr(haus, 'raum', '') if einziger else ''
        lampen = [g for g in haus.geraete if g.domain == 'light' and raum and _n(g.bereich or '') == _n(raum)]
        if not (licht or LICHT.search(teil) or (knapp and raeume)) or not lampen:  # „Büro an“ meint das Licht
            return None
        einzig = len(lampen) == 1 and sum(_n(lampen[0].name) in map(_n, x.alle_namen()) for x in haus.geraete) == 1
        ziel, nur_licht = {'name': lampen[0].name} if einzig else {'area': lampen[0].bereich, 'domain': ['light']}, True
    if farbe:
        return ('HassLightSet', {**ziel, 'color': farbe}) if nur_licht else None
    if prozent:
        return ('HassLightSet', {**ziel, 'brightness': int(prozent[0])}) if nur_licht and r != 'HassTurnOff' else None
    return (r, ziel) if r else None


def zuletzt(msgs: list[dict]) -> list[dict]:
    """Was wurde im Satz davor geschaltet? Fuer „Schalte es wieder aus“. msgs: das Gespraech vor dem jetzigen Satz"""
    ab = max((i for i, m in enumerate(msgs) if m['role'] == 'user'), default=len(msgs))
    erg = {m.get('tool_call_id'): m.get('content') for m in msgs[ab:] if m['role'] == 'tool'}
    out = []
    for m in msgs[ab:]:
        for tc in m.get('tool_calls') or []:
            inhalt = erg.get(tc.get('id'))
            if tc['function']['name'].split('__')[-1] not in ('HassTurnOn', 'HassTurnOff', 'HassLightSet') or not isinstance(inhalt, str) or fehlgeschlagen(inhalt):
                continue
            try:
                a = json.loads(tc['function'].get('arguments') or '{}')
            except json.JSONDecodeError:
                return []
            ziel = {'name': a['name']} if a.get('name') else {k: a[k] for k in ('area', 'domain') if a.get(k)}
            if ziel and ziel not in out:
                out.append(ziel)
    return out


def _bezug(satz: str, haus, r: str | None) -> list[tuple[str, dict]]:
    """„Schalte es wieder aus“ -> dasselbe wie eben"""
    worte, ziele = _n(satz).split(), getattr(haus, 'zuletzt', [])
    if not r or not ziele or PROZENT.search(satz) or any(w not in NEBENBEI | BEZUG for w in worte) or not (BEZUG & set(worte) or 'wieder' in worte):
        return []
    typen = set().union(*(_ziel_typen(a, haus) or {'?'} for a in ziele))
    return [(r, a) for a in ziele] if typen <= (SCHALTBAR if not LICHT.search(satz) else {'light'}) else []


def gelerntes_passt(e: dict, schritte: list[tuple[str, dict]], haus) -> bool:
    """Sagt das Gelernte nur, was ohnehin im Satz steht (oder nur einen Teil davon)? Dann zaehlt der Satz."""
    def geraete(name, a):
        n, b = _n(a.get('name') or ''), _n(a.get('area') or '')
        return {(name.split('__')[-1], g.name) for g in haus.geraete if (n in map(_n, g.alle_namen()) if n else b and _n(g.bereich or '') == b and g.domain == 'light')}
    soll = set().union(*(geraete(n, a) for n, a in schritte))
    da = [geraete(a['name'], a['args']) for a in e['aufrufe']]
    return all(x and x <= soll for x in da)


def gelerntes_halb(e: dict, satz: str) -> bool:
    """Zwei Wuensche im Satz, aber nur einer gemerkt"""
    return len(e['aufrufe']) < len([x for x in TEILE.split(ohne_fuellwort(satz)) if x.strip()])


# ---------- Musik ----------
def musik_suche(satz: str, haus) -> str:
    """„Spiel Radio Beispiel im Badezimmer ab“ -> „Radio Beispiel“; '' = das Modell soll entscheiden"""
    satz = re.sub(r'^\W*(?:kannst|könntest|würdest) du (?:bitte |mir |uns |mal )*(.+?) (?:ab)?spielen\W*$', r'Spiel \1', satz, flags=re.I)
    for b in haus.bereiche:  # „Spiel im Badezimmer …“
        satz = re.sub(rf'^(\W*(?:bitte )?spiele? )(?:im|in der|in|auf der|auf dem) {re.escape(b)}\s+(?=\S+)(?!(?:ab|an|bitte)\W*$)', r'\1', satz, flags=re.I)
    m = re.match(r'^\W*(?:bitte )?(?:spiele?|schalter?(?= ?radio))\b\W*(.+)$', re.sub(r'^(\W*schalte)r?(radio)\b', r'\1 Radio', satz, flags=re.I), re.I)
    if not m or satz.strip().endswith('?') or nur_frage(satz) or any(g.domain == 'media_player' and any(nennt_raum(satz, x) for x in g.alle_namen() if _n(x) not in raumnamen(haus)) for g in haus.geraete):
        return ''
    q = re.sub(r'\W+$', '', m.group(1))
    for _ in range(3):  # Raum und „ab“ stehen in beliebiger Reihenfolge am Ende
        q = re.sub(r'\s+(?:ab|an|bitte)$', '', q, flags=re.I)
        for b in haus.bereiche:
            q = re.sub(rf'\s+(?:im|in der|in|auf der|auf dem) {re.escape(b)}$', '', q, flags=re.I)
        q = re.sub(r'\s+im \w+zimmer$', '', q, flags=re.I)  # verhoerter Raum
    q = re.sub(r'^(?:(?:mir|uns|mal|bitte|doch|jetzt)\s+)+', '', q, flags=re.I).strip()
    return '' if len(q) < 2 or q.lower() == 'radio' or UNGENAU.search(q) or SCHALTWORT.search(q) or any(nennt_raum(q, b) for b in haus.bereiche) else q


def musik_nummer(liste: str, frage: str) -> int | None:
    """Ist der erste Treffer eindeutig der gewuenschte? liste: Text aus musik.verdichten"""
    m = re.search(r'^Nummer (\d+) \| ([^|]+) \| ([^|\n]+)', liste, re.M)
    if not m or not frage:
        return None
    art, titel, zahlen = m.group(2).strip(), m.group(3).strip(), re.findall(r'\d+', frage)
    genau = _musikname(titel) == _musikname(frage)
    sender = art == 'Radiosender' and 'radio' in _n(frage).split() and set(_musikname(frage).split()) <= set(_n(titel).split())
    return int(m.group(1)) if genau or sender or (zahlen and all(z in re.findall(r'\d+', titel) for z in zahlen)) else None


def _kann_farbe(schritte: list[tuple[str, dict]], haus) -> tuple[list, list[str]]:
    """Farben nur an Lampen schicken, die das koennen. -> (Schritte, Saetze ueber Lampen ohne Farbe)"""
    kann = getattr(haus, 'farbig', None)
    out, nicht = [], []
    for name, a in schritte:
        if not kann or not a.get('color'):
            out.append((name, a))
            continue
        lampen = [g for g in haus.geraete if g.domain == 'light' and (_n(a['name']) in map(_n, g.alle_namen()) if a.get('name') else g.bereich == a.get('area'))]
        faehig = [kann(g) for g in lampen]
        if True not in faehig and None not in faehig:
            if a['color'] == 'white':
                return [], []  # Weiss geht auch ohne Farbe, das regelt das Modell
            wo = _im_raum(a.get('area') or '').strip()
            nicht.append(f"{a['name']} kann keine Farben." if a.get('name') else f'{wo[0].upper() + wo[1:]} kann keine Lampe Farben.' if wo else 'Dort kann keine Lampe Farben.')
        elif a.get('area') and False in faehig and True in faehig:  # im Raum nur die, die es koennen
            namen = [g.name for g, x in zip(lampen, faehig) if x]
            if any(sum(_n(n) in map(_n, g.alle_namen()) for g in haus.geraete) != 1 for n in namen):
                return [], []
            out += [(name, {'name': n, 'color': a['color']}) for n in namen]
        else:
            out.append((name, a))
    return out, nicht


def ohne_farbe(satz: str, haus) -> str:
    """„Schlafzimmer Deckenlampe kann keine Farben.“; '' = kein solcher Wunsch dabei"""
    if schritte := _plan(satz, haus):
        return ' '.join(dict.fromkeys(_kann_farbe(schritte, haus)[1]))
    if haus is None or not getattr(haus, 'farbig', None) or satz.strip().endswith('?') or nur_frage(satz) or VERNEINT.search(satz) or len(satz.split()) > 12 or len(_farben(satz)) != 1 or len([x for x in TEILE.split(satz) if x.strip()]) != 1:
        return ''
    genannt = [g for g in haus.geraete if any(nennt_raum(satz, x) and _n(x) not in raumnamen(haus) | ALLERWELT for x in g.alle_namen())]
    return f'{genannt[0].name} kann keine Farben.' if len(genannt) == 1 and haus.farbig(genannt[0]) is False and 'weiss' not in _n(satz).split() else ''


def plan(satz: str, haus) -> list[tuple[str, dict]]:
    """-> alle Schaltungen, die der Satz verlangt und die gehen; [] = das Modell soll entscheiden"""
    return _kann_farbe(_plan(satz, haus), haus)[0]


def _plan(satz: str, haus) -> list[tuple[str, dict]]:
    """-> alle Schaltungen, die der Satz verlangt; [] = das Modell soll entscheiden"""
    satz = ohne_fuellwort(satz)
    if haus is None or satz.strip().endswith('?') or nur_frage(satz) or VERNEINT.search(satz) or SPIEL.search(satz) or len(satz) > 160:
        return []
    if raeume := raeume_schalten(satz, haus):
        return [(richtung(satz), {'area': b, 'domain': ['light']}) for b in raeume]
    teile = [x for x in TEILE.split(satz) if x.strip()]
    if not 1 <= len(teile) <= 4:
        return []
    richtungen, farben, danach, farbe = [], [], None, ''  # farben: fuer „Badlicht und Flurlicht auf Rot“
    for t in reversed(teile):  # „Badlicht und Flurlicht aus“: das Tunwort steht am Ende
        eigene = richtung(t)
        if not eigene and re.search(r'\b(an|aus|ein|ab)\b', t, re.I) and not PROZENT.search(t):
            return []  # an und aus in einem Teil
        hier = _farben(t)
        danach, farbe = eigene or (None if PROZENT.search(t) or hier else danach), hier[0] if hier else '' if eigene or PROZENT.search(t) else farbe
        richtungen.insert(0, danach)
        farben.insert(0, farbe)
    if len(teile) == 1 and (x := _bezug(teile[0], haus, richtungen[0])):
        return x
    out, licht = [], False
    for t, r, f in zip(teile, richtungen, farben):
        x = _teil(t, haus, r, licht, len(teile) == 1, len(teile) == 1 and len(t.split()) <= 4, f)
        if not x or x in out:
            return []
        licht = licht or bool(LICHT.search(t))
        out.append(x)
    return out


def erledigt(satz: str, rufe: list, haus) -> bool:
    """Ist jede Schaltung des Plans gelungen? rufe: nur die gelungenen"""
    getan = [(n, a) for n, a, _ in rufe]
    p = plan(satz, haus)
    return bool(p) and all(x in getan for x in p)


def _fenster(satz: str, funde: list[tuple[dict, str]]) -> str | None:
    """„Welche Fenster sind offen?“ -> Satz aus den Live-Zustaenden; None = das Modell soll antworten"""
    if len(funde) != 1:
        return None
    angaben, ergebnis = funde[0]
    raum = str(angaben.get('area') or '')
    try:
        geraete = yaml.safe_load(json.loads(ergebnis)['data']['result'].split('\n', 1)[1])
        namen = [str(g['names']).split(', ')[0] for g in geraete]
        if not geraete or any(g.get('domain') != 'binary_sensor' or (g.get('attributes') or {}).get('device_class') not in ('window', 'opening') or 'fenster' not in _n(g['names']) for g in geraete):
            return None  # auch Tueren oder Rollos dabei
        zu = [{'on': False, 'off': True, True: False, False: True}[g.get('state')] for g in geraete]
        erlaubt = FENSTERFRAGE | set(_n(raum).split()) | (set(_n(geraete[0]['names']).split()) if len(geraete) == 1 else set())
    except (ValueError, KeyError, IndexError, TypeError, yaml.YAMLError):
        return None  # auch: ein Fenster meldet sich nicht
    if any(w not in erlaubt for w in _n(satz).split()) or not {'offen', 'geoeffnet', 'auf', 'zu', 'geschlossen'} & set(_n(satz).split()):
        return None
    offen = [n for n, x in zip(namen, zu) if not x]
    if len(namen) == 1:
        return f'{namen[0]} ist {"offen" if offen else "zu"}.'
    if not offen:
        wo = _im_raum(raum).strip() if raum else ''
        return f'{wo[0].upper() + wo[1:]} sind alle Fenster zu.' if wo else 'Alle Fenster sind zu.' if not raum else None
    if len(offen) == len(namen) > 4 and not raum:
        return 'Alle Fenster sind offen.'
    return f'{offen[0]} ist offen.' if len(offen) == 1 else f'Offen sind {", ".join(offen[:-1])} und {offen[-1]}.'


def antwort(satz: str, funde: list[tuple[dict, str]]) -> str | None:
    """Einfache Messwerte und „Wo ist …?“ aus den Live-Zustaenden vorlesen; None = das Modell soll formulieren"""
    if arten_im_satz(satz) == ['fenster']:
        return _fenster(satz, funde)
    gefragt = {w for a, _ in funde for k in ('area', 'name') for w in _n(str(a.get(k) or '')).split()}  # getippt steht der Raum oft klein: „temperatur im büro“
    if any(_n(w) not in FRAGEND | gefragt for w in re.findall(r'\b[a-zäöüß]\w*', satz)):
        return None
    teile = []
    for angaben, ergebnis in funde:
        try:
            geraete = yaml.safe_load(json.loads(ergebnis)['data']['result'].split('\n', 1)[1])
        except (ValueError, KeyError, IndexError, TypeError, yaml.YAMLError):
            return None
        if not isinstance(geraete, list) or len(geraete) != 1:
            return None
        g = geraete[0]
        a = g.get('attributes') or {}
        if g.get('domain') == 'person' and WO.search(satz) and str(g.get('state')) == 'home':
            teile.append(f"{str(g['names']).split(',')[0]} ist zu Hause")
        elif g.get('domain') == 'sensor' and a.get('device_class') == 'temperature' and '°C' in str(a.get('unit_of_measurement')) and re.search(r'temperatur|wie (warm|kalt)', satz, re.I):
            wo = _im_raum(str(angaben.get('area') or '')).strip()
            try:
                wert = f'{float(g.get("state")):.1f}'.replace('.', ',').removesuffix(',0')
            except (TypeError, ValueError):
                return None
            if not wo:
                name = next((x for x in [str(angaben.get('name') or ''), *str(g['names']).split(', ')] if re.fullmatch(r'\w+temperatur', x) and nennt_raum(satz, x)), None)
                return f'Die {name} beträgt {wert} Grad.' if name and len(funde) == 1 else None
            teile.append(f'{wo} sind es {wert} Grad' if not teile else f'{wo} {wert} Grad')
        else:
            return None
    if not teile:
        return None
    text = ' und '.join(teile) if len(teile) < 3 else ', '.join(teile[:-1]) + ' und ' + teile[-1]
    return text[0].upper() + text[1:] + '.'
