"""Autocorrect + Self-healing fuer Werkzeug-Argumente (allgemein, keine festen Saetze).

Grundlage ist die Geraeteliste, die HA in den Prompt schreibt (vom Verdichter kompakt gemacht):
  - Name (auch: Alias1, Alias2) | domain | Bereich
Regeln:
  * domain normalisieren (lights -> light, rollo -> cover ...)
  * Bereich: nur eindeutige, sichere Treffer (exakt, Wortanfang/Teilwort, sehr aehnlich) -> echter Bereichsname
  * Name: exakt/Alias -> Hauptname; Raumname im Namensfeld -> Bereich; Gattungswort ("Licht") + Bereich -> nur Bereich
  * Unsicher? Nichts aendern - lieber laesst HA es scheitern und das Self-healing hilft.
"""
from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field

DOMAIN_ALIAS = {
    'lights': 'light', 'licht': 'light', 'lichter': 'light', 'lampe': 'light', 'lampen': 'light',
    'covers': 'cover', 'rollo': 'cover', 'rollos': 'cover', 'rolladen': 'cover', 'jalousie': 'cover',
    'switches': 'switch', 'schalter': 'switch', 'steckdose': 'switch', 'steckdosen': 'switch',
    'sensors': 'sensor', 'media_players': 'media_player', 'mediaplayer': 'media_player',
    'fans': 'fan', 'ventilator': 'fan', 'locks': 'lock', 'climates': 'climate',
}
# Gattungswoerter: allein im Namensfeld bedeuten sie "alle Geraete dieser Art"
GATTUNG = {
    'licht': 'light', 'lichter': 'light', 'lampe': 'light', 'lampen': 'light', 'beleuchtung': 'light', 'light': 'light',
    'lights': 'light', 'rollo': 'cover', 'rollos': 'cover', 'rollladen': 'cover', 'jalousie': 'cover',
    'jalousien': 'cover',
}
NAMENS_WERKZEUGE = {'HassTurnOn', 'HassTurnOff', 'HassLightSet', 'HassSetPosition', 'HassStopMoving',
                    'GetLiveContext', 'HassMediaPause', 'HassMediaUnpause', 'HassMediaNext', 'HassMediaPrevious',
                    'HassSetVolume', 'HassSetVolumeRelative', 'HassMediaPlayerMute', 'HassMediaPlayerUnmute'}


def _n(s: str) -> str:
    s = (s or '').lower().strip()
    for a, b in (('ä', 'ae'), ('ö', 'oe'), ('ü', 'ue'), ('ß', 'ss')):
        s = s.replace(a, b)
    return re.sub(r'[^a-z0-9 ]+', ' ', s).strip()


@dataclass
class Geraet:
    name: str
    aliase: list[str]
    domain: str
    bereich: str

    def alle_namen(self):
        return [self.name] + self.aliase


@dataclass
class Haus:
    geraete: list[Geraet] = field(default_factory=list)
    bereiche: list[str] = field(default_factory=list)
    musik: dict = field(default_factory=dict)  # Treffer dieser Runde, siehe musik.py
    raum: str = ''                             # hier steht das Sprachgeraet

    @classmethod
    def aus_prompt(cls, prompt: str) -> 'Haus':
        h = cls()
        for z in prompt.split('\n'):
            m = re.match(r'^- (.+?) \| ([a-z_]+)(?: \| (.+))?$', z.strip())
            if not m:
                continue
            namen, dom, ber = m.group(1), m.group(2), (m.group(3) or '').split(' | ')[0].strip()
            ber = ber.split(',')[0].strip()
            am = re.match(r'^(.*?) \(auch: (.*)\)$', namen)
            haupt, aliase = (am.group(1), [a.strip() for a in am.group(2).split(',')]) if am else (namen, [])
            h.geraete.append(Geraet(haupt.strip(), aliase, dom, ber))
            if ber and ber not in h.bereiche:
                h.bereiche.append(ber)
        return h

    # ---- Bereich ----
    def bereich_finden(self, wort: str) -> str | None:
        w = _n(wort)
        if not w:
            return None
        normal = {_n(b): b for b in self.bereiche}
        if w in normal:
            return normal[w]
        # Wortanfang / Teilwort, aber nur wenn eindeutig ("bad" -> "badezimmer")
        teil = [b for nb, b in normal.items() if (nb.startswith(w) or w.startswith(nb)) and min(len(w), len(nb)) >= 3]
        if len(teil) == 1:
            return teil[0]
        aehnlich = difflib.get_close_matches(w, list(normal), n=2, cutoff=0.85)
        if len(aehnlich) == 1:
            return normal[aehnlich[0]]
        return None

    # ---- Geraet ----
    def geraet_finden(self, wort: str, bereich: str | None, domains: list[str]) -> Geraet | None:
        w = _n(wort)
        kandidaten = [g for g in self.geraete if (not domains or g.domain in domains)
                      and (not bereich or g.bereich == bereich)]
        exakt = [g for g in kandidaten if w in (_n(x) for x in g.alle_namen())]
        if len(exakt) == 1:
            return exakt[0]
        if exakt:
            return None
        teil = [g for g in kandidaten if any(w and (w in _n(x) or _n(x) in w) and min(len(w), len(_n(x))) >= 4
                                               for x in g.alle_namen())]
        if len(teil) == 1:
            return teil[0]
        return None

    def namen_im_bereich(self, bereich: str | None, domains: list[str]) -> list[str]:
        return [g.name for g in self.geraete if (not bereich or g.bereich == bereich)
                and (not domains or g.domain in domains)]


def korrigieren(kurzname: str, args: dict, haus: Haus, satz: str = '') -> tuple[dict, list[str]]:
    """-> (neue Argumente, Liste der Aenderungen fuers Log)"""
    if kurzname not in NAMENS_WERKZEUGE or not haus.geraete:
        return args, []
    args = dict(args)
    log = []
    # domain
    dom = args.get('domain')
    if dom:
        liste = dom if isinstance(dom, list) else [dom]
        neu = [DOMAIN_ALIAS.get(str(d).lower().strip(), str(d).lower().strip()) for d in liste]
        if neu != liste:
            log.append(f'domain {liste} -> {neu}')
        args['domain'] = neu if isinstance(dom, list) else neu[0]
    domains = args.get('domain') or []
    domains = domains if isinstance(domains, list) else [domains]
    # Bereich
    if args.get('area'):
        b = haus.bereich_finden(args['area'])
        if b and b != args['area']:
            log.append(f"area {args['area']!r} -> {b!r}")
            args['area'] = b
    # Geraet gibt es genau einmal, aber in einem anderen Raum, den der Nutzer gar nicht genannt hat -> Raum weglassen
    if args.get('name') and args.get('area') and _n(args['area']) not in _n(satz):
        g = [x for x in haus.geraete if (not domains or x.domain in domains)
             and _n(args['name']) in (_n(y) for y in x.alle_namen())]
        if len(g) == 1 and g[0].bereich != args['area']:
            log.append(f"area {args['area']!r} entfernt, {g[0].name!r} steht woanders")
            args.pop('area')
    # Name - Reihenfolge: exakter Geraetename > Gattungswort > Raumname > eindeutiger Teiltreffer
    name = args.get('name')
    if name:
        nn = _n(name)
        bereich_ok = args.get('area') if args.get('area') in haus.bereiche else None
        exakt = [g for g in haus.geraete if (not domains or g.domain in domains)
                 and (not bereich_ok or g.bereich == bereich_ok)
                 and nn in (_n(x) for x in g.alle_namen())]
        b = haus.bereich_finden(name)
        b_exakt = next((x for x in haus.bereiche if _n(x) == nn), None)
        if b_exakt and exakt and all(_n(g.name) != nn for g in exakt):
            exakt = []  # Wort ist genau ein Raumname und nur Alias eines Geraets -> Raum gewinnt
        if len(exakt) == 1:
            if exakt[0].name != name:
                log.append(f'name {name!r} -> {exakt[0].name!r} (Alias)')
                args['name'] = exakt[0].name
        elif nn in GATTUNG and (args.get('area') or b):
            args.pop('name')
            if not domains:
                args['domain'] = [GATTUNG[nn]]
            log.append(f'name {name!r} (Gattung) -> domain {args.get("domain")}')
        elif b and (not args.get('area') or args.get('area') == b):
            args.pop('name')
            args['area'] = b
            log.append(f'name {name!r} ist ein Bereich -> area {b!r}')
        elif not exakt:
            g = haus.geraet_finden(name, bereich_ok, domains)
            if g and g.name != name:
                log.append(f'name {name!r} -> {g.name!r}')
                args['name'] = g.name
    return args, log


def fehler_hinweis(kurzname: str, args: dict, fehlertext: str, haus: Haus) -> str | None:
    """Self-healing: Hinweis mit echten Namen, wenn HA kein passendes Geraet fand."""
    if kurzname not in NAMENS_WERKZEUGE or not re.search(r'match|not found|kein|no .*(entit|device|area)', fehlertext, re.I):
        return None
    domains = args.get('domain') or []
    domains = domains if isinstance(domains, list) else [domains]
    bereich = haus.bereich_finden(args.get('area') or '') if args.get('area') else None
    if args.get('area') and not bereich:
        return (f"Den Bereich '{args['area']}' gibt es nicht. Vorhandene Bereiche: {', '.join(haus.bereiche)}. "
                'Wenn einer davon eindeutig gemeint ist, versuche es einmal damit, sonst sag dem Nutzer ehrlich, '
                'dass es den Bereich nicht gibt.')
    namen = haus.namen_im_bereich(bereich, domains)[:15]
    # Geraete, die nach dem Raum heissen, aber keinen (anderen) Bereich eingetragen haben
    if bereich:
        nb = _n(bereich)
        benannt = [g.name for g in haus.geraete if g.bereich != bereich and (not domains or g.domain in domains)
                   and any(nb in _n(x) for x in g.alle_namen())][:10]
        if benannt:
            return (f"Im Bereich {bereich} ist dazu nichts eingetragen. Diese Geräte heißen aber nach dem Raum: "
                    f"{', '.join(benannt)}. Frag das passende davon einmal über den Namen ab (name statt area).")
    if not namen and bereich:
        namen = haus.namen_im_bereich(bereich, [])[:15]
    if not namen:
        return ('Das Werkzeug hat kein passendes Gerät gefunden. Diesen Raum oder dieses Gerät gibt es offenbar '
                'nicht. Sag das dem Nutzer ehrlich und kurz.')
    wo = f' im Bereich {bereich}' if bereich else ''
    return (f'Das Werkzeug hat kein passendes Gerät gefunden. Vorhandene Geräte{wo}: {", ".join(namen)}. '
            'Wenn eines davon eindeutig gemeint ist, rufe das Werkzeug einmal mit genau diesem Namen auf. '
            'Sonst sag dem Nutzer ehrlich, dass es das Gerät nicht gibt, oder frag kurz nach.')
