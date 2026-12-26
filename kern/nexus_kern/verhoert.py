"""Autokorrektur fuer Hausbefehle, gleich nach dem Hoeren: „Tischenschrank einschalten“ -> „Küchenschrank einschalten“.

Verglichen wird nur mit Namen aus diesem Haus und nur in kurzen Saetzen, die etwas im Haus wollen. Berichtigt wird, was eindeutig ist.
Kommen mehrere Raeume in Frage, fragt die Box nach und fuehrt den Satz nach der Antwort aus.
"""
from __future__ import annotations

import difflib
import re

from .autokorrektur import _n

BEFEHL = re.compile(r'^\W*(?:bitte )?(?:schalte?|mache?|öffne|schließe?|stelle?|dimme?|fahre?|drehe?)\b|\b(?:an|aus|ein|auf|zu|hoch|runter|\w*(?:schalten|machen|öffnen|schließen|dimmen))\W*$|'
                    r'\b(?:auf|of|off) \w+(?: prozent| grad)?\W*$|^\W*(?:wie (?:warm|kalt|feucht)|temperatur|ist|sind|welche)\b', re.I)
ANDERES = re.compile(r'\b(?:spiele?|such|suche|timer|wecker|erinner\w*|termin|kalender|liste|erzähle?|musik|lied|album|sender|nachricht|wetter)\b', re.I)
SCHALTBAR = ('light', 'switch', 'cover', 'fan', 'media_player', 'climate')
RAND = set('an aus ein auf zu im in ins der die das den dem am und oder mach mache schalt schalte öffne schließe schließ stell stelle bitte wieder mal ist es wie warm kalt einschalten ausschalten anschalten anmachen ausmachen öffnen schließen hoch runter hochfahren prozent grad alle nicht'.split())
FAHREN = re.compile(r'\b(?:öffne\w*|schließ\w*|hoch\w*|runter\w*|herunter\w*|auf|zu|aufmachen|zumachen)\b', re.I)
ROLLO = re.compile(r'\b(?:(?:das|den|die|der) )?(?:roller|rolle|roll|rolo|holl|rollen|rollok|rollof+|rollous|rollosh)\b', re.I)
ROT = re.compile(r'\b(?:auf|of|off) (?:rod|rott|road|roth|oad|ord|rohr)\b(?=\W*$)', re.I)
SCHAU = re.compile(r'^schaut?e?(?= (?!mal|ob|nach).* (?:an|aus|ein)\W*$)', re.I)
NICHT = re.compile(r'^(schalte?) das nicht (?=(?:im|in der|in) ([^\W\d_]+) (?:an|aus|ein)\W*$)()', re.I)  # „Schalte das Licht im Büro an“
FRAGESATZ = re.compile(r'^\W*(?:wie|was|wer|wo|wann|ist|sind|welche\w*|gibt|hat|war)\b', re.I)
FRAGE = re.compile(r'^Meinst du (.+)\?$')
NEIN = re.compile(r'^\W*(?:nein|nee|nö|keins?|keines|stopp?|abbrechen|egal|vergiss es|lass es|schon gut)\b', re.I)
JA = re.compile(r'^\W*(?:ja|jo|jawohl|genau|richtig|stimmt|korrekt)\b', re.I)


def _bekannt(haus) -> dict[str, str]:
    """alle Woerter aus Raum- und Geraetenamen"""
    return {_n(w): w for name in [*haus.bereiche, *(x for g in haus.geraete for x in g.alle_namen())] for w in re.findall(r'[^\W\d_]+', name) if len(w) >= 3}


def _gleich(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, a, b, autojunk=False).ratio()


def _geruest(w: str) -> str:
    """Mitlaute, wie sie klingen: „breau“ und „buero“ -> „br“"""
    w = w.replace('ch', 'x').translate(str.maketrans('dgvzpc', 'tkfsbk'))
    return re.sub(r'(.)\1+', r'\1', re.sub(r'[aeiouyhwj]', '', w))


def _im_haus(satz: str) -> bool:
    return len(satz.split()) <= 12 and bool(BEFEHL.search(satz)) and not ANDERES.search(satz)


def _fremd(w: str, bekannt: dict) -> bool:
    n = _n(w)
    if n in bekannt:
        return False
    if n.endswith('zimmer'):  # „Klimazimmer“ ist fremd, auch wenn ein Geraet „Klima“ heisst
        return len(n) > 6 and not any(n in b for b in bekannt)
    return not any(n in b or (len(b) >= 5 and b in n) for b in bekannt)


def _zusammengesetzt(w: str, bekannt: dict) -> bool:
    """„Schlafzimmerlampe“ besteht nur aus Bekanntem, „Tischenschrank“ nicht"""
    rest = _n(w)
    for b in sorted(bekannt, key=len, reverse=True):
        rest = rest.replace(b, ' ')
    return len(rest.replace(' ', '')) <= 1


def _fremde(satz: str, bekannt: dict) -> list[str]:
    """grossgeschriebene Woerter, die in keinem Namen vorkommen"""
    return [w for w in dict.fromkeys(re.findall(r'\b[A-ZÄÖÜ][a-zäöüß]{3,}\b', satz)) if _fremd(w, bekannt)]


def _klang(w: str) -> str:
    """Schreibweise vereinheitlicht, ohne Luecken: „Kinder Zimmer“ = „Kinderzimmer“, „Caport“ ~ „Carport“"""
    w = _n(w).replace(' ', '')
    for a, b in (('ue', 'u'), ('oe', 'o'), ('ae', 'a'), ('sch', 'S'), ('ch', 'X'), ('ck', 'k'), ('c', 'k'), ('ph', 'f'), ('v', 'f'), ('th', 't'), ('ie', 'i'), ('tz', 'z'), ('dt', 't')):
        w = w.replace(a, b)
    return re.sub(r'(.)\1+', r'\1', w)


def _passend(satz: str, haus) -> list:
    """Geraete, mit denen man das Gewuenschte tun kann: Schliessen geht beim Rollo, Einschalten nicht"""
    geraete = [g for g in haus.geraete if g.domain in SCHALTBAR]
    if re.search(r'\b(?:öffnen?|schließen?|hochfahren|runterfahren|hoch|runter|zu|zumachen|aufmachen)\W*$|^\W*(?:öffne|schließe?)\b', satz, re.I):
        return [g for g in geraete if g.domain == 'cover']
    if re.search(r'\b(?:ein|aus|an)(?:schalten)?\W*$|\bdimme?n?\b|\bauf (?:rot|blau|grün|gelb|weiß|lila|orange|pink)\W*$', satz, re.I):
        return [g for g in geraete if g.domain != 'cover']
    return geraete


def _ziele(satz: str, haus) -> dict[str, tuple[str, str]]:
    """Klang -> (Name, wozu er gehoert). Mehrere Schreibweisen desselben Geraets sind keine Konkurrenz."""
    aus = {}
    for name, was in [*((b, 'raum ' + b) for b in haus.bereiche), *((x, g.name) for g in _passend(satz, haus) for x in g.alle_namen())]:
        if len(k := _klang(name)) >= 6 and re.fullmatch(r"[^\W\d_]+(?:[ -][^\W\d_]+)*", name):
            if k not in aus or (aus[k][1] == was and re.search('[äöü]', name) and not re.search('[äöü]', aus[k][0])):  # „Küche“ spricht sich besser als „Kuche“
                aus[k] = (name, was)
    return aus


def _naechste(k: str, ziele: dict, spanne: int = 3) -> list[tuple[int, str, str]]:
    """[(Fehler, Name, wozu)], je Geraet nur der beste Name"""
    beste = {}
    for e, (name, was) in ziele.items():
        if abs(len(e) - len(k)) <= spanne and ((f := _fehler(k, e)), name) < beste.get(was, (99, '')):
            beste[was] = (f, name)
    return sorted((f, name, was) for was, (f, name) in beste.items())


def _ganze_namen(satz: str, haus, bekannt: dict) -> str:
    """„Kinder Zimmer nach Geschlampe aus“ -> „Kinderzimmer Nachttischlampe aus“: ein bis fuenf Woerter gegen ganze Raum- und Geraetenamen"""
    echte = _ziele(satz, haus)
    raeume = {_klang(b) for b in haus.bereiche}
    alle = raeume | {_klang(x) for g in haus.geraete for x in g.alle_namen()}
    worte = list(re.finditer(r'[^\W_]+', satz))
    fenster = [(i, j, [w[0] for w in worte[i:j]], _klang(' '.join(w[0] for w in worte[i:j]))) for i in range(len(worte)) for j in range(i + 1, min(i + 5, len(worte)) + 1)]
    richtig = [(i, j, k) for i, j, _, k in fenster if k in alle]  # schon richtig gehoert: nicht anfassen
    funde = []
    for i, j, teil, k in fenster:
        if len(k) < 6 or any(w.lower() in RAND or w.isdigit() for w in teil) or not (teil[0][0].isupper() and teil[-1][0].isupper()) or all(_n(w) in bekannt for w in teil):
            continue
        drin = [(a, b, r) for a, b, r in richtig if a < j and b > i and (a, b) != (i, j)]
        if any(r not in raeume or a < i or b > j for a, b, r in drin):
            continue
        if len(teil) == 1 and _n(teil[0]).endswith('zimmer'):  # hier zaehlt nur der Anfang: „Klafzimmer“ ja, „Gästezimmer“ nein
            kopf = _klang(_n(teil[0])[:-6])
            nah = sorted(((_gleich(kopf, _klang(_n(b)[:-6])), b) for b in haus.bereiche if ' ' not in b and _n(b).endswith('zimmer')), reverse=True)
            if len(kopf) >= 3 and nah and nah[0][0] >= 0.75 and (len(nah) == 1 or nah[0][0] - nah[1][0] >= 0.2):
                funde.append((0.9, 1, worte[i].start(), worte[i].end(), nah[0][1]))
            continue
        ohne = _klang(' '.join(w for w in teil if _n(w) in bekannt))  # nur ein Wort zu viel ist kein Verhoerer
        nah = _naechste(k, {e: z for e, z in echte.items() if e != ohne and all(r in e and r != e for _, _, r in drin)})
        if nah and nah[0][0] and _zusammengesetzt(''.join(teil), bekannt):
            continue  # „Flurdeckenlampe“ ist richtig gehoert, auch wenn es nur eine „Büro Deckenlampe“ gibt
        if nah and nah[0][0] <= (1 if len(k) < 8 else 2 if len(k) < 11 else 3) and (len(nah) == 1 or nah[1][0] > nah[0][0]) and nah[0][0] * 4 <= len(k) and (not drin or nah[0][0] * 3 <= len(k) - max(len(r) for _, _, r in drin)):
            funde.append((1 - nah[0][0] / len(k), j - i, worte[i].start(), worte[j - 1].end(), nah[0][1]))
    if funde:
        _, _, a, b, name = max(funde)
        satz = satz[:a] + name + satz[b:]
    return satz


def _fehler(a: str, b: str) -> int:
    """So viele Buchstaben muessten anders sein"""
    zeile = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        vor, zeile[0] = zeile[0], i
        for j, y in enumerate(b, 1):
            vor, zeile[j] = zeile[j], min(zeile[j] + 1, zeile[j - 1] + 1, vor + (x != y))
    return zeile[-1]


def _ersetzen(satz: str, alt: str, neu: str) -> str:
    return re.sub(rf'\b{re.escape(alt)}\b', lambda _: neu, satz, count=1)


def gelernt(satz: str, haus, worte: dict[str, str]) -> str:
    """worte: Klang -> gemeinter Name, vom Nutzer bestaetigt (lernen.py)"""
    da = {_n(x) for x in [*haus.bereiche, *(x for g in haus.geraete for x in g.alle_namen())]}
    w = list(re.finditer(r'[^\W_]+', satz))
    for n in range(5, 0, -1):
        for i in range(len(w) - n + 1):
            stueck = satz[w[i].start():w[i + n - 1].end()]
            if (ziel := worte.get(_klang(stueck))) and _n(ziel) in da and _n(stueck) not in da:
                return satz[:w[i].start()] + ziel + satz[w[i + n - 1].end():]
    return satz


def berichtigen(satz: str, haus, worte: dict | None = None) -> str:
    if haus is None or not haus.geraete or not _im_haus(satz):
        return satz
    if worte:
        satz = gelernt(satz, haus, worte)
    if (m := NICHT.match(satz)) and haus.bereich_finden(m[2]):
        satz = f'{m[1]} das Licht {satz[m.end(1):][m.start(3) - m.end(1):]}'
    bekannt = _bekannt(haus)
    schaltbar = _bekannt(type(haus)(geraete=[g for g in haus.geraete if g.domain in SCHALTBAR]))
    if any(g.domain == 'cover' for g in haus.geraete) and FAHREN.search(satz) and (m := ROLLO.search(satz)) and _n(m[0].split()[-1]) not in bekannt:
        satz = satz[:m.start()] + ('das Rollo' if ' ' in m[0] else 'Rollo') + satz[m.end():]
        satz = satz[0].upper() + satz[1:]
    if ROT.search(satz) and any(g.domain == 'light' for g in haus.geraete) and not any(_n(w) in bekannt for w in ROT.search(satz)[0].split()[1:]):
        satz = ROT.sub('auf Rot', satz)
    for _ in range(3):  # erst „Kinder Zimmer“, dann „Kinderzimmer nach Geschlampe“
        if (neu := _ganze_namen(satz, haus, bekannt)) == satz:
            break
        satz = neu
    if SCHAU.search(satz) and any(g.domain in SCHALTBAR and any(len(x) >= 5 and _n(x) in _n(satz) for x in g.alle_namen()) for g in haus.geraete):
        satz = SCHAU.sub('Schalte', satz)
    for w in _fremde(satz, bekannt):
        n = _n(w)
        if n.endswith('zimmer'):  # Raeume mit …zimmer: siehe nachfrage() und sparsam.verstanden()
            continue
        if len(n) >= 8:  # lange Geraetenamen
            nah = sorted(((_gleich(n, b), echt) for b, echt in schaltbar.items() if len(b) >= 8 and b[-4:] == n[-4:]), reverse=True)
            if nah and nah[0][0] >= 0.78 and (len(nah) == 1 or nah[0][0] - nah[1][0] >= 0.08):
                satz = _ersetzen(satz, w, nah[0][1])
        elif re.search(rf'\b(?:im|ins|in der|in die) {w}\b', satz):  # kurze Raumnamen
            nah = [b for b in haus.bereiche if ' ' not in b and len(_geruest(_n(b))) >= 2 and _geruest(_n(b)) == _geruest(n) and _gleich(_n(b), n) >= 0.4]
            if len(nah) == 1:
                satz = _ersetzen(satz, w, nah[0])
    return satz


def nachfrage(satz: str, haus) -> tuple[str, str, list[str]] | None:
    """-> (Frage, gehoertes Wort, moegliche Raeume), wenn der genannte Raum fehlt und aehnliche da sind"""
    if haus is None or not _im_haus(satz):
        return None
    for w in _fremde(satz, _bekannt(haus)):
        n = _n(w)
        if not n.endswith('zimmer') or len(n) < 8:
            continue
        nah = sorted(((_gleich(n[:-6], _n(b)[:-6]), b) for b in haus.bereiche if ' ' not in b and _n(b).endswith('zimmer') and _n(b) not in _n(satz) and abs(len(_n(b)) - len(n)) <= 2), reverse=True)
        nah = [(x, b) for x, b in nah if x >= 0.3 and x >= nah[0][0] - 0.15][:2]
        if nah:
            raeume = [b for _, b in nah]
            return 'Meinst du ' + ' oder '.join('das ' + b for b in raeume) + '?', w, raeume
    return _geraet_unklar(satz, haus)


def _geraet_unklar(satz: str, haus) -> tuple[str, str, list[str]] | None:
    """Etwas soll geschaltet werden, aber das Geraet gibt es so nicht"""
    if FRAGESATZ.search(satz) or satz.strip().endswith('?'):
        return None
    bekannt, ziele = _bekannt(haus), {k: z for k, z in _ziele(satz, haus).items() if not z[1].startswith('raum ')}
    alle = {_klang(x) for x in [*haus.bereiche, *(x for g in haus.geraete for x in g.alle_namen())]}
    worte, beste = list(re.finditer(r'[^\W_]+', satz)), None
    for i in range(len(worte)):
        for j in range(i + 1, min(i + 4, len(worte)) + 1):
            teil = [w[0] for w in worte[i:j]]
            k = _klang(' '.join(teil))
            if k in alle:
                return None  # der Satz nennt schon etwas Echtes
            if len(k) < 8 or any(w.lower() in RAND or w.isdigit() for w in teil) or not teil[-1][0].isupper() or _zusammengesetzt(''.join(teil), bekannt):
                continue
            nah = _naechste(k, ziele, 4)
            if nah and nah[0][0] <= 0.31 * len(k) and (beste is None or nah[0][0] / len(k) < beste[0]):
                beste = nah[0][0] / len(k), satz[worte[i].start():worte[j - 1].end()], [n for f, n, _ in nah if f <= nah[0][0] + 1][:2]
    return ('Meinst du ' + ' oder '.join(beste[2]) + '?', beste[1], beste[2]) if beste else None


def antwort(frage: str, vorher: str, satz: str, haus) -> tuple[str, str]:
    """Antwort auf nachfrage(). -> (neuer Satz, '') oder ('', Text zum Sprechen) oder ('', '') = gehoert nicht dazu"""
    if not FRAGE.match(frage.strip()) or not (offen := nachfrage(vorher, haus)) or offen[0] != frage.strip():
        return '', ''
    _, wort, raeume = offen
    if NEIN.search(satz) and not any(_n(b) in _n(satz) for b in haus.bereiche):
        return '', 'Alles klar, ich lasse es.'
    if len(satz.split()) > 6:
        return '', ''
    genannt = [b for b in dict.fromkeys([*raeume, *haus.bereiche]) if re.search(rf'\b{_n(b)}\b', _n(satz))]
    if not frage.startswith('Meinst du das ') and any(b not in raeume for b in genannt):  # nach einem Geraet gefragt: nie stattdessen einen ganzen Raum schalten
        genannt = [b for b in genannt if b in raeume]
        if not genannt:
            return '', 'Das habe ich nicht verstanden. Sag bitte noch einmal den ganzen Satz.'
    if len(genannt) > 1:  # „Wohnzimmer Lampe“ nennt auch „Wohnzimmer“
        genannt = [b for b in genannt if b in raeume and not any(b != c and _n(b) in _n(c) for c in genannt)]
    if not genannt:  # die Antwort selbst kann leicht verhoert sein
        nah = sorted((_fehler(_klang(satz), _klang(b)), b) for b in raeume)
        genannt = [nah[0][1]] if nah[0][0] <= 2 and (len(nah) == 1 or nah[1][0] > nah[0][0] + 1) else []
    if not genannt and len(raeume) == 1 and JA.search(satz):
        genannt = raeume
    if not genannt and len(raeume) == 2 and (m := re.search(r'\b(?:das )?(erste|zweite)\b', satz, re.I)):
        genannt = [raeume[m[1].lower() == 'zweite']]
    if len(genannt) == 1:
        return ('', '') if BEFEHL.search(satz) and len(satz.split()) > 3 else (_ersetzen(vorher, wort, genannt[0]), '')
    if JA.search(satz) or (len(satz.split()) <= 3 and 'zimmer' in satz.lower()):
        return '', 'Das habe ich nicht verstanden. Sag bitte noch einmal den ganzen Satz.'
    return '', ''


def verbessert(vorher: str, satz: str, haus) -> tuple[str, str] | None:
    """Derselbe Satz noch einmal, diesmal mit einem echten Namen -> (verhoertes Stueck, Name). So lernt auch ein Handy."""
    if not _im_haus(vorher) or not _im_haus(satz):
        return None
    a, b = re.findall(r'[^\W_]+', vorher), re.findall(r'[^\W_]+', satz)
    vorn = next((i for i, (x, y) in enumerate(zip(a, b)) if _n(x) != _n(y)), min(len(a), len(b)))
    hinten = 0
    while hinten < min(len(a), len(b)) - vorn and _n(a[-1 - hinten]) == _n(b[-1 - hinten]):
        hinten += 1
    alt, neu = a[vorn:len(a) - hinten], ' '.join(b[vorn:len(b) - hinten])
    echt = {_n(x): x for x in [*haus.bereiche, *(x for g in haus.geraete for x in g.alle_namen())]}
    if not alt or not vorn + hinten or len(alt) > 5 or _n(neu) not in echt or all(_n(w) in _bekannt(haus) or w.lower() in RAND for w in alt):
        return None
    k, z = _klang(' '.join(alt)), _klang(neu)
    return (' '.join(alt), echt[_n(neu)]) if len(k) >= 5 and _fehler(k, z) <= 0.6 * max(len(k), len(z)) else None
