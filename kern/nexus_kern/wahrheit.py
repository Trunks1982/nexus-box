"""Nichts erfinden, bei Fragen nichts schalten. Prueft Aufrufe und Antworten gegen das, was wirklich gemeldet wurde."""
from __future__ import annotations

import difflib
import json
import re

from .autokorrektur import _n

FRAGE = re.compile(r'^\W*(?:(?:und|also|sag mal|hallo|hey|bitte)\W+)*(?:(?:kannst|könntest|würdest) du (?:mir |uns )?(?:bitte |mal )*(?:sagen|verraten)\W+|'
                   r'(?:sag|sage|verrat) (?:mir|uns)\W+(?:bitte\W+|mal\W+)*|weißt du\W+|ich (?:möchte|will|würde gern\w*) wissen\W+)?'
                   r'(?:ob|ist|sind|war|waren|hat|haben|habe|hab|wo|wohin|woher|wann|was|wer|wen|wem|wie|wieso|warum|weshalb|wieviel\w*|welche\w*|'
                   r'gibt|brennt|brennen|läuft|laufen|steht|stehen|scheint|regnet|schneit)\b', re.I)
# Steckt trotzdem eine Bitte darin? ("Ist das Licht noch an? Dann mach es aus", "Mir ist kalt", "Wie waere es mit Licht")
BITTE = re.compile(r'\b(mach|mache|machst|schalt|schalte|schaltest|stell|stelle|stellst|öffne|schließe|schließ|dreh|drehe|fahr|fahre|dimm|dimme|spiel|spiele|'
                   r'starte|stopp|stoppe|setz|setze|lass|sperr|sperre|\w*(?:zu)?(?:machen|schalten|stellen|drehen|dimmen))\b|^\W*ist (?:mir|es mir|uns)\b|\bwie wäre\b', re.I)
LESEND = re.compile(r'^(Get|get_|search_)|Status$|get_items$|GetWeather$|^(internet_suche|neueste_musik)$')

UNWISSEN = re.compile(r'\b(gibt es\b[^.!?]*\b(nicht|kein\w*)|gibt kein\w*|weiß (ich )?(\w+ ){0,4}nicht|unbekannt|'
                      r'(kann|konnte|habe|finde|sehe|kenne)\b[^.!?]*\b(nicht|nichts|kein\w*)|kein\w* (info\w*|angabe\w*|daten|sensor\w*|zugriff)|'
                      r'nicht (\w+ ){0,3}(erfasst|freigegeben|verfügbar|bekannt|gefunden|vorhanden|sehen|finden))\b', re.I)
VERMUTUNG = re.compile(r'\b(wahrscheinlich|vermutlich|möglicherweise|womöglich|wohl|anscheinend|scheinbar|ich (vermute|denke|glaube|nehme an))\b', re.I)
OEFFNUNG = re.compile(r'\b([A-ZÄÖÜ][\wäöüß]*?)(tür|türen|tor|tore|fenster|schloss|schlösser)\b')
NICHT_SICHTBAR = 'Das kann ich leider nicht sehen.'
# Messwerte in der Antwort: Zahl mit Einheit. Uhrzeiten, Minuten und Anzahlen gehoeren nicht dazu.
MESSWERT = re.compile(r'(?<![\w.,:])(minus |-)?(\d+(?:[.,]\d+)?)\s*(°\s?C?|grad\b|prozent\b|%|(?:kilo)?watt(?:stunden?)?\b|kwh?\b|wh?\b|volt\b|ampere\b|ppm\b|lux\b|'
                      r'(?:hekto)?pascal\b|hpa\b|bar\b|km/h|kilometer pro stunde)', re.I)
ZAHL = re.compile(r'(?<![\w.,])-?\d+(?:[.,]\d+)?(?![\d])')
JETZT = re.compile(r'\b(aktuell\w*|gerade|derzeit|momentan|zurzeit|hier|drinnen|draußen|außentemperatur|innentemperatur)\b', re.I)
# Behauptet die Antwort, nachgesehen zu haben?
GESEHEN = re.compile(r'\bich habe\b[^.!?]*\b(abgerufen|abgefragt|nachgesehen|nachgeschaut|nachgeprüft|geprüft|überprüft)\b|\bkein\w* (\w+ )?termin|'
                     r'\b(steht|stehen|du hast)\b[^.!?]*\btermin', re.I)


GESUCHT = re.compile(r'\bich habe\b[^.!?]*\b(gesucht|recherchiert|nachgeschlagen)\b', re.I)


def nur_frage(satz: str) -> bool:
    """Will der Nutzer nur etwas wissen? Dann wird nichts geschaltet."""
    return bool(FRAGE.search(satz)) and not BITTE.search(satz)


def liest_nur(kurzname: str, voller_name: str) -> bool:
    # Eigene Skripte koennen beides sein (z. B. ein Fahrplan), die gibt der Nutzer bewusst frei
    return bool(LESEND.search(kurzname)) or voller_name.startswith('script__')


def fehlgeschlagen(inhalt: str) -> bool:
    try:
        d = json.loads(inhalt)
    except (json.JSONDecodeError, TypeError):
        return False
    return isinstance(d, dict) and bool(d.get('error') not in (None, False, '') or d.get('error_text'))


# Welche Geraeteklasse belegt, wie es um Tuer, Tor, Fenster oder Schloss steht?
KLASSEN = {'fenster': {'window', 'opening'}, 'tür': {'door', 'garage_door', 'opening', 'lock'}, 'tor': {'garage_door', 'garage', 'gate', 'door', 'opening'},
           'schloss': {'lock'}, 'schlösser': {'lock'}}


def _geraete(ergebnisse: list[str]) -> tuple[list[dict], str]:
    """-> (gemeldete Geraete mit Klasse, Text anderer Werkzeuge)"""
    geraete, sonst = [], ''
    for e in ergebnisse:
        if '- names:' not in e:
            sonst += ' ' + e
            continue
        for block in e.replace('\\n', '\n').split('- names:')[1:]:
            def feld(k):
                m = re.search(rf"\b{k}: [\\'\"]*(\w+)", block)
                return m.group(1) if m else ''
            typ = feld('domain')
            geraete.append({'namen': [n.strip(' \'"\\') for n in block.split('\n')[0].split(',')], 'text': _n(block).replace(' ', ''),
                            'typ': typ, 'klasse': 'lock' if typ == 'lock' else feld('device_class'), 'zustand': feld('state')})
    return geraete, _n(sonst).replace(' ', '')


def nennt_raum(text: str, raum: str) -> bool:
    return f' {_n(raum)} ' in f' {_n(text)} '


def nennt_haus(text: str, haus) -> bool:
    """Kommt ein Raum oder ein Geraet aus der Geraeteliste vor?"""
    t = f' {_n(text)} '
    return any(len(n := _n(x)) >= 3 and f' {n} ' in t for x in [*haus.bereiche, *(x for g in haus.geraete for x in g.alle_namen())])


def _zahl(z: str) -> float:
    return float(z.replace(',', '.'))


def _passt(wert: float, stellen: int, prozent: bool, echte: list[float]) -> bool:
    """Runden und Abschneiden ist erlaubt, bei Prozent auch 0.3 -> 30 % und Helligkeit 0-255."""
    spanne = 10 ** -stellen
    alle = [y for x in echte for y in ((x, x * 100, x / 2.55) if prozent else (x, x / 1000))]
    return any(abs(x - wert) < spanne for x in alle)


def erfundener_wert(satz: str, antwort: str, ergebnisse: list[str], haus=None) -> str | None:
    """Ein Messwert aus dem Zuhause, den niemand gemeldet hat, z. B. "21,5 Grad"; None = alles belegt."""
    antwort = re.sub(r'(\d+) Komma (\d+)', r'\1,\2', antwort, flags=re.I)
    if not MESSWERT.search(antwort):
        return None
    if not ergebnisse and not (JETZT.search(antwort) or (haus and nennt_haus(satz + ' . ' + antwort, haus))):
        return None  # Allgemeinwissen: "Wasser kocht bei 100 Grad"
    gesagt = [_zahl(z) for z in ZAHL.findall(satz)]
    bloecke, sonst = [], []
    for e in ergebnisse:
        e = e.replace('\\n', '\n')
        if '- names:' not in e:
            sonst += map(_zahl, ZAHL.findall(e))
            continue
        for b in e.split('- names:')[1:]:
            m = re.search(r'\bareas: ([^\n"]+)', b)
            einheit = re.search(r"unit_of_measurement: \W*([%°\w]*)", b)
            bloecke.append(([_zahl(z) for z in ZAHL.findall(b)], _n(m.group(1)) if m else '', _n(b.split('\n')[0]),
                            '%' if "unit_of_measurement: '%'" in b or (einheit and einheit.group(1) == '%') else '°' if einheit and '°' in einheit.group(1) else ''))
    alle = [z for b in bloecke for z in b[0]] + sonst
    # Rechnen ist erlaubt: Unterschied, Summe, Durchschnitt
    werte = [b[0][0] for b in bloecke if b[0]]
    gerechnet = [abs(x - y) for x in werte for y in werte if x != y] + ([sum(werte), sum(werte) / len(werte)] if len(werte) > 1 else [])
    for teil in re.split(r'(?<=[.!?])\s+', antwort):
        raeume = [_n(x) for x in haus.bereiche if f' {_n(x)} ' in f' {_n(teil)} '] if haus else []
        for m in MESSWERT.finditer(teil):
            wert = _zahl(m.group(2)) * (-1 if m.group(1) else 1)
            stellen = len(re.split('[.,]', m.group(2))[1]) if re.search('[.,]', m.group(2)) else 0
            prozent, grad = m.group(3).lower() in ('%', 'prozent'), m.group(3).lower().startswith(('°', 'grad'))
            if wert in gesagt or _passt(wert, stellen, prozent, sonst):
                continue
            quellen = [b for b in bloecke if _passt(wert, stellen, prozent, b[0]) and not (grad and b[3] == '%') and not (prozent and b[3] == '°')]
            if not quellen:
                if re.search(r'unterschied|differenz|durchschnitt|schnitt|insgesamt|zusammen|gesamt|wärmer|kälter|kühler|mehr|weniger|höher|niedriger', teil, re.I) \
                        and _passt(wert, stellen, prozent, gerechnet):
                    continue
                return m.group(0).strip()
            # der Wert stimmt, gehoert aber zu einem anderen Raum
            if raeume and all(b[1] and not any(r in b[1] or b[1] in r or r in b[2] for r in raeume) for b in quellen):
                return m.group(0).strip()
    return None


def _belegt(art: str, vorne: str, satzteil: str, geraete: list[dict], sonst: str) -> bool:
    """Hat ein Geraet der passenden Klasse etwas zu "Haus|tuer" oder "Kuechen|fenster" gemeldet?"""
    stamm = {vorne, re.sub(r'(n|s|en|es)$', '', vorne)}
    if any(x in sonst for x in stamm):
        return True
    for g in geraete:
        # ohne Klasse zaehlt nur ein Melder; Rollos und Lampen heissen oft nur nach Fenster oder Tuer
        passt = g['klasse'] in KLASSEN[art] or (not g['klasse'] and g['typ'] == 'binary_sensor')
        if passt and any(x in g['text'] for x in stamm):
            # ein offenes Schloss sagt nur "nicht abgeschlossen", nicht ob die Tuer offen steht
            if g['klasse'] != 'lock' or g['zustand'] == 'locked' or re.search(r'(ab|auf|ver)(ge)?schlossen|riegelt', satzteil, re.I):
                return True
    return False


def einwand(satz: str, antwort: str, ergebnisse: list[str], haus=None, geschaltet: bool = False) -> str | None:
    """Was an der Antwort nicht belegt ist, als Hinweis fuer das Modell; None = in Ordnung."""
    if not antwort:
        return None
    gut = [e for e in ergebnisse if not fehlgeschlagen(e)]
    wert = None if geschaltet else erfundener_wert(satz, antwort, gut, haus)
    if wert:
        return f'Der Wert „{wert}“ steht so nicht in den Ergebnissen. Nenne nur gemeldete Werte und sag ehrlich, was du nicht sehen kannst.'
    if not nur_frage(satz):
        return None
    if ergebnisse and not gut and not UNWISSEN.search(antwort) and not antwort.rstrip().endswith('?'):
        return 'Das Nachsehen hat NICHTS ergeben. Du kennst die Antwort nicht und darfst keinen Zustand nennen.'
    if ergebnisse and VERMUTUNG.search(antwort):
        return 'Deine Antwort enthält eine Vermutung. Nenne nur, was wörtlich in den Ergebnissen steht.'
    if not re.search(r'offen|öffnet|schlossen|riegelt|\bzu\b|\bauf\b|tür|\btor|fenster|schloss', satz, re.I):
        return None
    geraete, sonst = _geraete(gut)
    for name in (n for g in geraete if g['typ'] not in ('binary_sensor', 'cover', 'lock') for n in g['namen'] if n):
        antwort = antwort.replace(name, '')  # eine Lampe darf mit vollem Namen genannt werden
    for teil in re.split(r'(?<=[.!?])\s+|, aber |; ', antwort):
        if UNWISSEN.search(teil) or teil.rstrip().endswith('?'):
            continue
        for m in OEFFNUNG.finditer(teil):
            if re.match(r'\s*-?(rollo|rollladen|jalousie|vorhang)', teil[m.end():], re.I):
                continue
            art, vorne = m.group(2).lower(), _n(m.group(1))
            art = 'tür' if art.startswith('tür') else 'tor' if art.startswith('tor') else art
            if len(vorne) >= 3 and not _belegt(art, vorne, teil, geraete, sonst):
                return f'Zu „{m.group(0)}“ steht nichts in den Ergebnissen. Sag ehrlich, dass du das nicht sehen kannst.'
    return None


def ohne_vermutung(antwort: str) -> str:
    """Letzter Ausweg: den vermuteten Teil abschneiden, das Belegte behalten."""
    out = []
    for s in re.split(r'(?<=[.!?])\s+', antwort):
        m = VERMUTUNG.search(s)
        if not m:
            out.append(s)
        elif ',' in s[:m.start()]:
            out.append(s[:s[:m.start()].rindex(',')].rstrip() + '.')
    return ' '.join(out)


def verhoert(satz: str, haus) -> list[tuple[str, str]]:
    """Klingt ein unbekanntes Wort fast wie ein echter Raum oder ein Geraet? -> [(gehoert, gemeint)]"""
    echte = {}
    for name in [*haus.bereiche, *(x for g in haus.geraete for x in g.alle_namen())]:
        for w in re.findall(r'[\wäöüß]+', name):
            if len(w) >= 6 and not w.isdigit():
                echte.setdefault(_n(w), w)
    out = []
    for w in re.findall(r'\b[A-ZÄÖÜ][\wäöüß]{5,}\b', satz):
        n = _n(w)
        if any(n in e or e in n for e in echte):
            continue
        nah = difflib.get_close_matches(n, list(echte), n=2, cutoff=0.82)
        if nah and (len(nah) == 1 or difflib.SequenceMatcher(None, n, nah[0]).ratio() - difflib.SequenceMatcher(None, n, nah[1]).ratio() > 0.03):
            out.append((w, echte[nah[0]]))
    return out
