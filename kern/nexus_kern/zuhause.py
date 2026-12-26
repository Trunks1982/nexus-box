"""Live-Verbindung zu Home Assistant: aktuelle Zustaende liegen schon bereit, wenn eine Frage kommt.

Home Assistant meldet jede Aenderung von selbst, abonniert werden nur fuer Assist freigegebene Geraete. Geschaltet
wird hierueber nie. Eingetragen wird nur etwas, wenn es jemand im Einrichtungs-Assistenten anklickt (einrichtung.py). Reisst die Verbindung ab (z. B. Neustart von Home Assistant), werden alle Zustaende sofort
verworfen; bis zum Wiederverbinden sieht die Box wie bisher ueber das Werkzeug GetLiveContext nach.
"""
from __future__ import annotations

import asyncio
import difflib
import json
import logging
import re
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

import yaml

from . import verdichter, wahrheit
from .autokorrektur import _n

LOG = logging.getLogger('nexus_kern')
ATTRIBUTE = ('temperature', 'current_temperature', 'temperature_unit', 'brightness', 'humidity', 'unit_of_measurement', 'device_class',
             'current_position', 'percentage', 'volume_level', 'media_title', 'media_artist', 'media_album_name')  # wie Home Assistant
MAX_GERAETE = 40

# ---------- Welche Geraete braucht die Frage? ----------
# Art -> (Woerter im Satz, passende Geraete als Typ oder (Typ, Klasse))
ARTEN = {
    'temperatur': (r'temperatur\w*|(?:wie|zu) (?:warm|kalt|heiß)|wärmer|kälter|wie viel grad', {('sensor', 'temperature'), 'climate'}),
    'feuchte': (r'\w*feucht\w*', {('sensor', 'humidity')}),
    'licht': (r'\w*licht(?:er)?|\w*lampen?|\w*leuchten?|beleuchtung', {'light'}),
    'fenster': (r'\w*fenster', {('binary_sensor', 'window'), ('binary_sensor', 'opening')}),
    'tuer': (r'\w*tür(?:en)?|\w*(?<![aiko])tore?|\w*schloss|\w*schlösser|garage', {
        ('binary_sensor', 'door'), ('binary_sensor', 'garage_door'), ('binary_sensor', 'opening'), 'lock',
        ('cover', 'garage'), ('cover', 'gate'), ('cover', 'door')}),
    'rollo': (r'\w*rollos?|\w*roll?l[aä]den|\w*jalousien?|\w*vorh[aä]ng\w*|\w*markisen?', {'cover'}),
    'person': (r'zu ?hause|daheim|unterwegs|wo (?:sind|stecken) (?:alle|die anderen)', {'person'}),
}
# Danach fragt GetLiveContext nicht oder nicht allein: Zeitpunkte, Verlauf, Termine, Wetter ...
ANDERES = re.compile(r'\b(wann|warum|wieso|weshalb|seit|bis|morgen|gestern|heute|vorhin|nachher|später|zuletzt|letzte\w*|woche|wetter\w*|regnet|vorhersage|'
                     r'termine?|kalender|timer|wecker|soll\w*|kannst|könntest|darf\w*|muss|wie viele? (?:kostet|personen)|bedeutet|heißt|normal|optimal|ideal|empf\w+)\b', re.I)
# Irgendein Befehl im Satz ("... und schaltet das Licht aus")? Dann nichts vorgeben, sonst redet das Modell nur, statt zu schalten.
BEFEHL = re.compile(r'\b(schalt|mach|stell|dreh|fahr|fähr|öffne|schließ|dimm|spiel|start|stopp|pausier|lass|setz)\w*\b', re.I)
ENDET_MIT_BEFEHL = re.compile(r'\b(an|aus|ein|auf|zu|hoch|runter|rauf)\W*$', re.I)
# "Kannst du mal sagen, wo ..." ist eine ganz normale Frage
HOEFLICH = re.compile(r'^\W*(?:kannst|könntest|würdest) du (?:mir |uns )?(?:bitte |mal |kurz )*(?:sagen|verraten)\W+', re.I)
NUR_WERT = re.compile(r'^\W*(?:und\W+)?(?:die |aktuelle )*(?:raum|innen|außen)?(?:temperatur(?:en)?|luftfeuchtigkeit|luftfeuchte)\b', re.I)
ORT = re.compile(r'\b(?:im|in der|in dem|in den|in|auf der|auf dem|am|vom|beim)\s+([\wäöüß-]+(?: [\wäöüß-]+)?)', re.I)
KEIN_ORT = {'haus', 'hause', 'moment', 'ganzen', 'gesamten', 'augenblick', 'zimmer', 'raum', 'ordnung', 'wohnung', 'der', 'dem'}
DRAUSSEN = re.compile(r'\b(draußen|außen\w*|outdoor)\b', re.I)
# "Garagentor", "Küchenfenster": das Wort davor muss zu Name oder Raum passen
ZUSAMMEN = re.compile(r'\b(\w{3,}?)(?:tür(?:en)?|(?<![aiko])tore?|fenster|rollos?|lichter|licht|lampen?|leuchten?)\b', re.I)
EINES = re.compile(r'\b(das|die|der|mein\w*) (?!lichter|lampen|leuchten)\w*(licht|lampe|leuchte|beleuchtung)\b', re.I)


def arten_im_satz(satz: str) -> list[str]:
    return [k for k, (muster, _) in ARTEN.items() if re.search(rf'\b(?:{muster})\b', satz, re.I)]


def _passt(arten: list[str], typ: str, klasse: str) -> bool:
    return any(typ in ARTEN[a][1] or (typ, klasse) in ARTEN[a][1] for a in arten)


def _raeume(satz: str, haus) -> list[str] | None:
    """Genannte Raeume; None = da ist ein Ort, den die Geraeteliste nicht kennt."""
    out = [b for b in haus.bereiche if wahrheit.nennt_raum(satz, b)]
    for m in ORT.finditer(satz):
        worte = m.group(1)
        if any(wahrheit.nennt_raum(worte, b) for b in out) or worte.split()[0].lower() in KEIN_ORT:
            continue
        b = haus.bereich_finden(worte) or haus.bereich_finden(worte.split()[0])
        if not b:
            return None
        if b not in out:
            out.append(b)
    for w in re.findall(r'\bund (?:im |in der )?([A-ZÄÖÜ][\wäöüß-]+)', satz):  # "im Bad und Wohnzimmer"
        b = haus.bereich_finden(w)
        if b and b not in out:
            out.append(b)
    return out


def auswahl(satz: str, haus, klasse_von, vorher: str = '') -> list[tuple[dict, list]]:
    """Reine Zustandsfrage? -> [(Angaben wie bei GetLiveContext, Geraete)]; [] = lieber das Modell entscheiden lassen.
    klasse_von(geraet) liefert die Geraeteklasse, vorher ist der Satz davor (fuer "Und im Bad?")."""
    satz = HOEFLICH.sub('', satz)
    if wahrheit.BITTE.search(satz) or BEFEHL.search(satz) or ANDERES.search(satz) or len(satz) > 160:
        return []
    arten = arten_im_satz(satz)
    if ENDET_MIT_BEFEHL.search(satz) and (len(arten) > 1 or not wahrheit.nur_frage(satz)):  # "Temperatur im Bad und Licht im Büro aus"
        return []
    if not arten and re.match(r'^\W*(und|um)\b', satz, re.I) and len(satz.split()) <= 6 and vorher and not wahrheit.BITTE.search(vorher) \
            and not ANDERES.search(vorher) and (wahrheit.nur_frage(vorher) or NUR_WERT.search(vorher)):
        arten = arten_im_satz(vorher)
        if not arten:
            return []
    elif not (wahrheit.nur_frage(satz) or NUR_WERT.search(satz)):
        return []
    raeume = _raeume(satz, haus)
    if raeume is None:
        return []

    def passend(liste, arten=arten):
        return [g for g in liste if _passt(arten, g.domain, klasse_von(g))]

    if WO.search(satz) or 'person' in arten:  # Vornamen schreibt die Spracherkennung oft anders: "Mattias" statt "Matthias"
        personen = {_n(g.name): g for g in haus.geraete if g.domain == 'person'}
        if not any(f' {n} ' in f' {_n(satz)} ' for n in personen):
            for w in re.findall(r'\b[A-ZÄÖÜ]\w{3,}\b', satz):
                nah = difflib.get_close_matches(_n(w), list(personen), n=2, cutoff=0.75)
                if len(nah) == 1:
                    return [({'name': personen[nah[0]].name}, [personen[nah[0]]])]
    genannt = [g for g in haus.geraete if any(len(_n(x)) >= 3 and wahrheit.nennt_raum(satz, x) for x in g.alle_namen())]
    # "Fenster Küche" steckt auch in "Fenster Küche links": nur der laengste Name zaehlt
    laenge = {id(g): max(len(_n(x)) for x in g.alle_namen() if wahrheit.nennt_raum(satz, x)) for g in genannt}
    genannt = [g for g in genannt if not any(laenge[id(h)] > laenge[id(g)] and any(_n(x) in _n(y) for x in g.alle_namen() for y in h.alle_namen()) for h in genannt)]
    if not arten:
        # ohne bekanntes Stichwort nur, wenn genau ein Geraet beim Namen genannt wird ("Ist die Kaffeemaschine an?", "Wo ist Alex?")
        if len(genannt) != 1 or genannt[0].domain in ('weather', 'calendar', 'todo', 'script', 'automation', 'scene', 'timer', 'event', 'media_player'):
            return []
        return [({'name': genannt[0].name}, genannt)]
    out = []
    if raeume:
        for r in raeume:
            # Fuehler ohne Bereich zaehlen mit, wenn der Raum im Namen steht
            g = passend([g for g in haus.geraete if g.bereich == r or (not g.bereich and _n(r) in _n(' '.join(g.alle_namen())))])
            if not g:
                return []
            out.append(({'area': r, 'domain': sorted({x.domain for x in g})}, g))
        return out if sum(len(g) for _, g in out) <= MAX_GERAETE else []
    gut = passend(genannt)
    if gut:
        return [({'name': g.name}, [g]) for g in gut[:4]]
    if 'temperatur' in arten or 'feuchte' in arten:
        if DRAUSSEN.search(satz):
            g = passend([g for g in haus.geraete if DRAUSSEN.search(' '.join([*g.alle_namen(), g.bereich]))])
        elif haus.raum:
            g = passend([g for g in haus.geraete if g.bereich == haus.raum])
        else:
            g = []
        return [({'domain': ['sensor']} if not haus.raum or DRAUSSEN.search(satz) else {'area': haus.raum, 'domain': ['sensor']}, g)] if g and len(arten) == 1 else []
    g = passend(haus.geraete)
    vorne = [_n(m.group(1)) for m in ZUSAMMEN.finditer(satz)]
    if vorne:
        staemme = [re.sub(r'(en|n|s)$', '', v) if len(v) > 4 else v for v in vorne]
        g = [x for x in g if any(v in _n(' '.join([*x.alle_namen(), x.bereich])) for v in staemme)]
        return [({'domain': sorted({x.domain for x in g})}, g)] if g and len(g) <= MAX_GERAETE else []
    if arten == ['licht'] and haus.raum and EINES.search(satz):  # "Ist das Licht an?" meint den eigenen Raum
        hier = [x for x in g if x.bereich == haus.raum]
        return [({'area': haus.raum, 'domain': ['light']}, hier)] if hier else []
    return [({'domain': sorted({x.domain for x in g})}, g)] if g and len(g) <= MAX_GERAETE else []


WO = re.compile(r'\b(wo|wohin|unterwegs|steckt|stecken)\b', re.I)
HELLIGKEIT = re.compile(r'\b(heller|dunkler|dimm\w*|gedimmt\w*|blendet)\b|\b(zu|so|ganz schön|bisschen|etwas) (hell|dunkel)\b', re.I)
TYPEN = {'light': 'Licht', 'switch': 'Schalter', 'sensor': 'Messwert', 'binary_sensor': 'Melder', 'cover': 'Rollo', 'lock': 'Schloss', 'person': 'Person',
         'media_player': 'Musik und TV', 'climate': 'Heizung', 'fan': 'Lüfter', 'weather': 'Wetter', 'todo': 'Liste', 'vacuum': 'Sauger',
         'input_boolean': 'Schalter', 'device_tracker': 'Gerät', 'timer': 'Timer', 'number': 'Wert', 'input_number': 'Wert', 'select': 'Auswahl'}
OHNE_ZUSTAND = {'script', 'calendar', 'scene', 'automation', 'button', 'input_button', 'event'}


# ---------- Verbindung ----------
class Abgelehnt(Exception):
    pass


class Zuhause:
    def __init__(self, datei: Path | None = None):
        self.musik = None  # musiknamen.Musiknamen, setzt server.py
        self.datei = datei
        self.adresse = self.schluessel = ''
        self.stand = 'aus'                     # aus, verbindet, startet, verbunden, weg, abgelehnt, rechte
        self.zustaende: dict[str, dict] = {}   # Kennung -> {'s': Zustand, 'a': Attribute}
        self.stellen: dict[str, int] = {}      # Kennung -> Nachkommastellen, wie in Home Assistant eingestellt
        self.handy: dict[str, str] = {}        # Kennung -> Geraet, um Person und Adresse zusammenzubringen
        self.zone = None
        self.genutzt = 0
        self._ws = None
        self._nr = 0
        self._antworten: dict[int, asyncio.Future] = {}
        self._abo = 0
        self._ids: list[str] = []
        self._aufgabe: asyncio.Task | None = None
        self._neu_lesen: asyncio.Task | None = None
        self._nachgelesen = 0.0
        try:
            d = json.loads(datei.read_text()) if datei else {}
            self.adresse, self.schluessel = str(d.get('adresse') or ''), str(d.get('schluessel') or '')
        except (OSError, ValueError, AttributeError):
            pass

    # ---------- Einrichten ----------
    @staticmethod
    def adresse_pruefen(text: str) -> str:
        text = (text or '').strip().rstrip('/')
        u = urlsplit(text if '://' in text else 'http://' + text)
        try:
            port = u.port
        except ValueError:
            port = -1
        if u.scheme not in ('http', 'https') or not u.hostname or u.username or port == -1 or re.search(r'\s', text):
            raise ValueError('Bitte eine Adresse wie http://homeassistant.local:8123 eingeben.')
        if port is None and u.scheme == 'http':
            port = 8123
        host = f'[{u.hostname}]' if ':' in u.hostname else u.hostname
        return f'{u.scheme}://{host}' + (f':{port}' if port else '')

    def einrichten(self, adresse: str, schluessel: str) -> None:
        """Beides immer zusammen: so geht ein gespeicherter Schluessel nie an eine fremde Adresse."""
        adresse, schluessel = self.adresse_pruefen(adresse), ''.join((schluessel or '').split())
        if not schluessel:
            raise ValueError('Bitte auch den Zugangsschlüssel aus Home Assistant eingeben.')
        if self.datei:
            neu = self.datei.with_suffix('.neu')
            neu.touch(mode=0o600)
            neu.write_text(json.dumps({'adresse': adresse, 'schluessel': schluessel}))
            neu.replace(self.datei)
        self.adresse, self.schluessel = adresse, schluessel
        self.starten()

    def trennen(self) -> None:
        self.stoppen()
        self.adresse = self.schluessel = ''
        if self.datei:
            self.datei.unlink(missing_ok=True)

    def starten(self) -> None:
        self.stoppen()
        if self.adresse and self.schluessel:
            self.stand = 'verbindet'
            self._aufgabe = asyncio.create_task(self._dauernd())

    def stoppen(self) -> None:
        for t in (self._aufgabe, self._neu_lesen):
            if t:
                t.cancel()
        self._aufgabe = self._neu_lesen = None
        self._vergessen()
        self.stand = 'aus'

    def _vergessen(self) -> None:
        self.zustaende, self._ids, self._abo = {}, [], 0
        for f in self._antworten.values():
            f.cancel()
        self._antworten = {}

    @property
    def bereit(self) -> bool:
        return self.stand == 'verbunden' and bool(self.zustaende)

    def uebersicht(self) -> dict:
        return {'stand': self.stand, 'adresse': self.adresse, 'geraete': len(self.zustaende), 'genutzt': self.genutzt}

    # ---------- Verbindung halten ----------
    async def _dauernd(self) -> None:
        pause = 1
        while True:
            t = time.time()
            try:
                await self._verbinden()
                LOG.warning('Home Assistant hat die Verbindung beendet, Zustaende verworfen, verbinde neu')
                self.stand = 'weg'
            except asyncio.CancelledError:
                raise
            except Abgelehnt as e:
                self.stand = str(e)
            except Exception as e:  # noqa: BLE001 - ohne Verbindung laeuft die Box wie bisher
                if self.stand != 'weg':
                    LOG.warning('Verbindung zu Home Assistant weg (%s), Zustaende verworfen, versuche es weiter', type(e).__name__)
                self.stand = 'weg'
            finally:
                self._vergessen()
            if self.stand in ('abgelehnt', 'rechte'):
                LOG.warning('Home Assistant lehnt den Zugangsschluessel ab (%s)', self.stand)
                await asyncio.sleep(3600)  # nicht haemmern, sonst sperrt Home Assistant die Adresse
                continue
            pause = 1 if time.time() - t > 60 else min(pause * 2, 15)
            await asyncio.sleep(pause)

    async def _verbinden(self) -> None:
        from websockets.asyncio.client import connect
        url = 'ws' + self.adresse.removeprefix('http') + '/api/websocket'
        async with connect(url, max_size=2 ** 25, open_timeout=10, ping_interval=10, ping_timeout=10, close_timeout=2, proxy=None) as ws:
            self._ws = ws
            await asyncio.wait_for(ws.recv(), 10)
            await ws.send(json.dumps({'type': 'auth', 'access_token': self.schluessel}))
            if json.loads(await asyncio.wait_for(ws.recv(), 10)).get('type') != 'auth_ok':
                raise Abgelehnt('abgelehnt')
            einrichten = asyncio.create_task(self._abonnieren_wenn_bereit())
            hoeren = asyncio.create_task(self._hoeren(ws))
            try:
                fertig, _ = await asyncio.wait({einrichten, hoeren}, return_when=asyncio.FIRST_COMPLETED)
                if einrichten in fertig:
                    einrichten.result()
                await hoeren
            finally:
                for x in (einrichten, hoeren):
                    x.cancel()
                await asyncio.gather(einrichten, hoeren, return_exceptions=True)

    async def _hoeren(self, ws) -> None:
        async for roh in ws:
            d = json.loads(roh)
            for m in d if isinstance(d, list) else [d]:
                if m.get('type') == 'result':
                    f = self._antworten.pop(m.get('id'), None)
                    if f and not f.done():
                        f.set_result(m)
                elif m.get('type') == 'event':
                    if m.get('id') == self._abo:
                        self._aenderung(m['event'])
                    elif 'event_type' in m['event'] and not (self._neu_lesen and not self._neu_lesen.done()):
                        self._neu_lesen = asyncio.create_task(self._freigaben_neu())  # Freigabe oder Name geaendert

    async def _senden(self, art: str, **mehr) -> tuple[int, asyncio.Future]:
        self._nr += 1
        f = self._antworten[self._nr] = asyncio.get_running_loop().create_future()
        nr = self._nr
        await self._ws.send(json.dumps({'id': nr, 'type': art, **mehr}))
        return nr, f

    async def _frage(self, art: str, **mehr):
        _, f = await self._senden(art, **mehr)
        r = await asyncio.wait_for(f, 20)
        if not r.get('success'):
            if (r.get('error') or {}).get('code') == 'unauthorized':
                raise Abgelehnt('rechte')
            raise RuntimeError((r.get('error') or {}).get('message') or art)
        return r.get('result')

    async def _abonnieren_wenn_bereit(self) -> None:
        while (c := await self._frage('get_config')).get('state') != 'RUNNING':
            self.stand = 'startet'  # nach einem Neustart fehlen anfangs noch Geraete
            await asyncio.sleep(2)
        try:
            from zoneinfo import ZoneInfo
            self.zone = ZoneInfo(c.get('time_zone') or '')
        except Exception:  # noqa: BLE001
            self.zone = None
        await self._frage('subscribe_events', event_type='entity_registry_updated')
        await self._freigaben()
        while self.musik:
            try:
                await self._musiknamen()
            except (RuntimeError, asyncio.TimeoutError, KeyError, TypeError, AttributeError, Abgelehnt) as e:
                LOG.info('Musiknamen aus Home Assistant nicht gelesen (%s)', type(e).__name__)  # dann gelten nur die mitgelieferten
            await asyncio.sleep(6 * 3600)

    async def _musiknamen(self) -> None:
        """Interpreten, Sender, Playlists und Titel aus der Bibliothek von Music Assistant, nur als Hoerhilfe. Bleibt im Arbeitsspeicher."""
        namen, titel = [], []
        for e in await self._frage('config_entries/get', domain='music_assistant'):
            if e.get('state') != 'loaded':
                continue
            for art in ('artist', 'radio', 'playlist'):
                r = await self._frage('call_service', domain='music_assistant', service='get_library', return_response=True,
                                      service_data={'config_entry_id': e['entry_id'], 'media_type': art, 'limit': 300})
                namen += [str(x.get('name') or '') for x in r['response']['items'] if '(' not in str(x.get('name'))]
            for art in ('album', 'track'):
                r = await self._frage('call_service', domain='music_assistant', service='get_library', return_response=True,
                                      service_data={'config_entry_id': e['entry_id'], 'media_type': art, 'limit': 500})
                titel += [(str(x['artists'][0].get('name') or ''), str(x.get('name') or '')) for x in r['response']['items'] if x.get('artists')]
        self.musik.setzen(namen, titel)
        if namen:
            LOG.info('Musiknamen: %d aus der eigenen Bibliothek', len(namen))

    async def _freigaben(self) -> None:
        """Freigegebene Geraete holen und genau diese abonnieren."""
        frei = (await self._frage('homeassistant/expose_entity/list'))['exposed_entities']
        ids = sorted(e for e, wer in frei.items() if wer.get('conversation'))
        anzeige = (await self._frage('config/entity_registry/list_for_display'))['entities']
        self.stellen = {e['ei']: e['dp'] for e in anzeige if e.get('dp') is not None}
        self.handy = {e['ei']: e['di'] for e in anzeige if e.get('di')}
        if ids == self._ids:
            return
        alt, self._ids = self._abo, ids
        self._abo, self.zustaende = 0, {}
        if alt:
            await self._frage('unsubscribe_events', subscription=alt)
        if ids:  # ohne Liste wuerde Home Assistant ALLES schicken
            self._abo, f = self._nr + 1, None
            _, f = await self._senden('subscribe_entities', entity_ids=ids)
            r = await asyncio.wait_for(f, 20)
            if not r.get('success'):
                raise RuntimeError('subscribe_entities')
        if self.stand != 'verbunden':
            LOG.info('Mit Home Assistant verbunden, %d Geraete live', len(ids))
        self.stand = 'verbunden'

    async def _freigaben_neu(self) -> None:
        await asyncio.sleep(1.5)  # mehrere Aenderungen zusammenfassen
        self._nachgelesen = time.time()
        try:
            await self._freigaben()
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001 - im Zweifel ganz neu verbinden
            LOG.warning('Freigaben nicht lesbar (%s), verbinde neu', type(e).__name__)
            await self._ws.close()

    def _aenderung(self, e: dict) -> None:
        for k, v in (e.get('a') or {}).items():
            if k in self._ids:
                self.zustaende[k] = {'s': v.get('s', ''), 'a': dict(v.get('a') or {}), 'lc': v.get('lc')}
        for k, v in (e.get('c') or {}).items():
            z = self.zustaende.get(k)
            if not z:
                continue
            plus = v.get('+') or {}
            z['s'] = plus.get('s', z['s'])
            z['lc'] = plus.get('lc', z.get('lc'))  # wann sich der Zustand geaendert hat
            z['a'].update(plus.get('a') or {})
            for a in (v.get('-') or {}).get('a') or []:
                z['a'].pop(a, None)
        for k in e.get('r') or []:
            self.zustaende.pop(k, None)

    # ---------- Zustaende fuer das Modell ----------
    def _zustand(self, kennung: str, z: dict) -> str | None:
        s = str(z['s'])
        if kennung.startswith('sensor.'):
            if kennung in self.stellen:
                try:
                    s = f'{float(s):.{self.stellen[kennung]}f}'
                except ValueError:
                    pass
            if z['a'].get('device_class') == 'timestamp' and s not in ('unknown', 'unavailable'):
                try:
                    s = datetime.fromisoformat(s).astimezone(self.zone).isoformat() if self.zone else None
                except ValueError:
                    return None
        return s

    def adresse_von(self, z: dict) -> str:
        """Wo ist diese Person gerade? Aus dem Ortssensor (Geocoded Location) der Companion App, nur wenn er freigegeben ist."""
        if z['s'] in ('home', 'unknown', 'unavailable'):
            return ''
        verfolger = [str(z['a'].get('source') or ''), *(z['a'].get('device_trackers') or [])]
        for t in dict.fromkeys(verfolger):
            for k, o in self.zustaende.items():
                if not (k.startswith('sensor.') and 'geocoded_location' in k) or o['s'] in ('unknown', 'unavailable', ''):
                    continue
                if not (self.handy.get(t) and self.handy.get(t) == self.handy.get(k)) and k != f"sensor.{t.split('.')[-1]}_geocoded_location":
                    continue
                a = {x.lower().replace(' ', '_'): str(y).strip() for x, y in o['a'].items() if y and str(y).strip().lower() not in ('n/a', 'none', 'null')}
                strasse = ' '.join(x for x in (a.get('thoroughfare'), a.get('sub_thoroughfare') if a.get('thoroughfare') else '') if x)
                ort = ', '.join(x for x in (a.get('locality', ''), strasse) if x)  # "in Musterstadt, Bahnhofstraße 5" passt immer
                if not ort:
                    ort = re.sub(r'\s+', ' ', re.sub(r',?\s*(Deutschland|Germany)$', '', str(o['s']).replace('\n', ', '))).strip()
                if ort and o.get('lc') and time.time() - o['lc'] > 1800:  # nur alte Meldungen brauchen eine Uhrzeit
                    d = datetime.fromtimestamp(o['lc'], self.zone)
                    heute = datetime.now(self.zone).date() == d.date()
                    ort += f" (zuletzt gemeldet {'um ' if heute else 'am '}{d.strftime('%H:%M' if heute else '%d.%m. %H:%M')} Uhr)"
                return ort
        return ''

    def nachsehen(self, satz: str, haus, vorher: str = '') -> list[tuple[dict, str]]:
        """-> [(Angaben, Ergebnis im Format von GetLiveContext)]; [] = ganz normal ueber Home Assistant nachsehen"""
        if not self.bereit:
            return []
        nach_name: dict[tuple, list[str]] = {}
        for k, z in self.zustaende.items():
            nach_name.setdefault((k.split('.')[0], _n(str(z['a'].get('friendly_name') or ''))), []).append(k)

        def kennungen(g):
            return next((x for n in g.alle_namen() if (x := nach_name.get((g.domain, _n(n))))), [])

        def klasse(g):
            k = kennungen(g)
            return str(self.zustaende[k[0]]['a'].get('device_class') or '') if k else ''
        out = []
        for angaben, geraete in auswahl(satz, haus, klasse, vorher):
            bloecke = []
            for g in geraete:
                k = kennungen(g)
                s = self._zustand(k[0], self.zustaende[k[0]]) if len(k) == 1 else None
                if s is None:  # unbekannt oder zwei gleichnamige Geraete: nicht raten
                    self._vermisst()
                    return []
                z = self.zustaende[k[0]]
                b = {'names': ', '.join(g.alle_namen()), 'domain': g.domain, 'state': s}
                if g.bereich:
                    b['areas'] = g.bereich
                attr = {a: str(v) if isinstance(v, int) else v for a, v in z['a'].items() if a in ATTRIBUTE and v is not None}
                if g.domain == 'light' and isinstance(h := z['a'].get('brightness'), int):
                    attr['brightness_pct'] = str(max(round(h / 255 * 100), 1) if h else 0)
                if g.domain == 'person' and (WO.search(satz) or len(geraete) == 1) and (ort := self.adresse_von(z)):
                    attr['aufenthaltsort'] = ort
                if attr:
                    b['attributes'] = attr
                bloecke.append(b)
            text = 'Live Context: An overview of the areas and the devices in this smart home:\n' + yaml.safe_dump(bloecke, allow_unicode=True, sort_keys=False)
            out.append((angaben, json.dumps({'data': {'result': text}, 'error': False}, ensure_ascii=False)))
        self.genutzt += bool(out)
        return out

    def farbig(self, g) -> bool | None:
        """Kann diese Lampe Farben? None = nicht bekannt"""
        if not self.bereit or g.domain != 'light':
            return None
        namen = set(map(_n, g.alle_namen()))
        z = [z for k, z in self.zustaende.items() if k.startswith('light.') and _n(str(z['a'].get('friendly_name') or '')) in namen]
        arten = z[0]['a'].get('supported_color_modes') if len(z) == 1 else None
        return bool({'hs', 'xy', 'rgb', 'rgbw', 'rgbww'} & set(arten)) if isinstance(arten, (list, tuple)) and arten else None

    def lampen(self, satz: str, haus) -> str:
        """ "Zu dunkel hier": welche Lampen im Raum sind an, und wie hell? Leer, wenn es nicht darum geht."""
        if not self.bereit or not HELLIGKEIT.search(satz):
            return ''
        raeume = _raeume(satz, haus)
        raum = raeume[0] if raeume else haus.raum if raeume is not None else ''
        nach_name = {_n(str(z['a'].get('friendly_name') or '')): z for k, z in self.zustaende.items() if k.startswith('light.')}
        teile = []
        for g in haus.geraete:
            z = next((nach_name[_n(n)] for n in g.alle_namen() if _n(n) in nach_name), None) if g.domain == 'light' and raum and g.bereich == raum else None
            if z and z['s'] in ('on', 'off'):
                h = z['a'].get('brightness')
                teile.append(f"{g.name} {'aus' if z['s'] == 'off' else f'an mit {max(1, round(h / 255 * 100))} %' if isinstance(h, (int, float)) and h else 'an, Helligkeit unbekannt'}")
        if not 0 < len(teile) <= 8:
            return ''
        return (f"Lampen im Raum {raum}, gerade abgefragt: {', '.join(teile)}. Nicht noch einmal nachsehen, sondern gleich ändern. "
                'Zu dunkel oder heller: eine Lampe einschalten oder deutlich mehr Prozent. Zu hell oder dunkler: etwa halb so viel Prozent, nicht 0'
                + ('. Helligkeit unbekannt: heller = 100 Prozent, dunkler = 40 Prozent' if 'unbekannt' in ' '.join(teile) else ''))

    def geraete(self, haus) -> list[dict]:
        """Alle freigegebenen Geraete mit Zustand und letzter Aenderung, fuer die Webseite."""
        raum = {(g.domain, _n(n)): g.bereich for g in haus.geraete for n in g.alle_namen()} if haus else {}
        out = []
        for k, z in self.zustaende.items():
            typ, a = k.split('.')[0], z['a']
            if typ in OHNE_ZUSTAND:
                continue
            klasse, name = str(a.get('device_class') or ''), str(a.get('friendly_name') or k)
            roh = self._zustand(k, z) or str(z['s'])
            text = verdichter.klartext(typ, klasse, roh)
            if klasse == 'timestamp' and roh not in ('unknown', 'unavailable'):
                try:
                    text = datetime.fromisoformat(roh).strftime('%d.%m. %H:%M')
                except ValueError:
                    pass
            elif re.fullmatch(r'-?\d+(\.\d+)?', text):
                text = text.replace('.', ',')
            if a.get('unit_of_measurement') and z['s'] not in ('unknown', 'unavailable'):
                text += f" {a['unit_of_measurement']}"
            h, p = a.get('brightness'), a.get('current_position')
            if typ == 'light' and z['s'] == 'on' and isinstance(h, (int, float)) and h:
                text += f', {max(1, round(h / 255 * 100))} %'
            elif typ == 'cover' and isinstance(p, (int, float)) and 0 < p < 100:
                text += f', {round(p)} %'
            elif typ == 'climate' and a.get('current_temperature') is not None:
                text += f", {str(a['current_temperature']).replace('.', ',')} °C"
            art = verdichter.KLASSEN.get((typ, klasse), '').split(',')[0] or TYPEN.get(typ, typ)
            out.append({'id': k, 'name': name, 'raum': raum.get((typ, _n(name)), ''), 'art': art, 'zustand': text, 'seit': z.get('lc'),
                        'weg': z['s'] in ('unknown', 'unavailable')})
        return sorted(out, key=lambda x: -(x['seit'] or 0))

    def _vermisst(self) -> None:
        if time.time() - self._nachgelesen > 60 and not (self._neu_lesen and not self._neu_lesen.done()):
            self._neu_lesen = asyncio.create_task(self._freigaben_neu())
