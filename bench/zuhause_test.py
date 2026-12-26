"""Live-Zustaende: richtige Auswahl, Neustart von Home Assistant, Freigaben. Braucht kein Sprachmodell.  python zuhause_test.py"""
import asyncio, json, logging, os, sys, tempfile, time
from pathlib import Path

ORT = Path(tempfile.mkdtemp())
WURZEL = Path(__file__).resolve().parent.parent / 'kern'
os.environ.update(NEXUS_DATEN=str(ORT), NEXUS_API_KEY='geheim', NEXUS_MDNS='0', NEXUS_LLM_URL='http://127.0.0.1:9', NEXUS_STT_PORT='0',
                  NEXUS_REGELN=str(WURZEL / 'regeln.yaml'), NEXUS_LOG='ERROR')
sys.path.insert(0, str(WURZEL))
import httpx
from websockets.asyncio.server import serve
import musterhaus as h
from nexus_kern import server, verdichter
from nexus_kern.autokorrektur import Haus
from nexus_kern.zuhause import Zuhause, auswahl

gut = alle = 0


def ok(was, stimmt, mehr=''):
    global gut, alle
    alle += 1
    gut += bool(stimmt)
    if not stimmt:
        print('FEHLER:', was, mehr)


class FalschesHA:
    """Spricht wie Home Assistant und kann neu starten, haengen und Freigaben aendern."""
    def __init__(self):
        self.zu, self.frei, self.state, self.token, self.admin = {}, set(), 'RUNNING', 'tok', True
        self.kunden, self.anmeldungen, self.abonniert, self.srv, self.stumm = {}, 0, None, None, False
        for n, (name, _, typ, _, z, attr) in enumerate(h.GERAETE):
            k = f'{typ}.geraet_{n}'
            a = {x: (float(y) if x == 'volume_level' else int(int(y) * 2.55 + .5) if x == 'brightness' else y.strip("'")) for x, y in attr.items()}
            self.zu[k] = {'s': z, 'lc': 1700000000.5 + n, 'a': {**a, 'friendly_name': name, 'geheim': 'x'}}
            self.frei.add(k)
        self.zu['lock.tresor'] = {'s': 'locked', 'a': {'friendly_name': 'Tresor'}}  # NICHT freigegeben

    def k(self, name):
        return next(k for k, z in self.zu.items() if z['a']['friendly_name'] == name)

    async def an(self, port=0):
        self.srv = await serve(self.kunde, '127.0.0.1', port, ping_interval=None)
        self.port = self.srv.sockets[0].getsockname()[1]

    async def aus(self):
        self.srv.close()
        await self.srv.wait_closed()
        self.kunden.clear()

    async def kunde(self, ws):
        await ws.send('{"type":"auth_required"}')
        self.anmeldungen += 1
        if json.loads(await ws.recv())['access_token'] != self.token:
            await ws.send('{"type":"auth_invalid"}')
            return
        await ws.send('{"type":"auth_ok"}')
        abo = self.kunden[ws] = {}
        async for m in ws:
            m = json.loads(m)
            t, r = m['type'], None
            if t == 'get_config':
                r = {'state': self.state, 'time_zone': 'Europe/Berlin'}
            elif t == 'homeassistant/expose_entity/list':
                if not self.admin:
                    await ws.send(json.dumps({'id': m['id'], 'type': 'result', 'success': False, 'error': {'code': 'unauthorized', 'message': 'Unauthorized'}}))
                    continue
                r = {'exposed_entities': {k: {'conversation': True} for k in self.frei} | {'lock.tresor': {'cloud.alexa': True}}}
            elif t == 'config/entity_registry/list_for_display':
                r = {'entities': [{'ei': self.k('Temperatur Wohnzimmer'), 'dp': 1}, {'ei': 'device_tracker.kims_handy', 'di': 'g1'}, {'ei': 'sensor.pixel_geocoded_location', 'di': 'g1'}]}
            elif t == 'subscribe_events':
                abo['register'] = m['id']
            elif t == 'unsubscribe_events':
                abo.pop('zu', None)
            await ws.send(json.dumps({'id': m['id'], 'type': 'result', 'success': True, 'result': r}))
            if t == 'subscribe_entities':
                self.abonniert = set(m['entity_ids'])
                abo['zu'] = m['id']
                await ws.send(json.dumps({'id': m['id'], 'type': 'event', 'event': {'a': {k: self.zu[k] for k in m['entity_ids'] if k in self.zu}}}))

    async def melden(self, name, s=None, a=None, weg=()):
        k = self.k(name)
        plus = {}
        if s is not None:
            self.zu[k]['s'] = plus['s'] = s
            self.zu[k]['lc'] = plus['lc'] = 1800000000.0
        if a:
            self.zu[k]['a'].update(a)
            plus['a'] = a
        for ws, abo in self.kunden.items():
            if 'zu' in abo:
                await ws.send(json.dumps({'id': abo['zu'], 'type': 'event', 'event': {'c': {k: {'+': plus, '-': {'a': list(weg)}}}}}))

    async def register(self):
        for ws, abo in self.kunden.items():
            await ws.send(json.dumps({'id': abo['register'], 'type': 'event', 'event': {'event_type': 'entity_registry_updated', 'data': {}}}))


async def bis(was, sek=8.0):
    for _ in range(int(sek * 50)):
        if was():
            return True
        await asyncio.sleep(.02)
    return False


def haus(raum='Küche'):
    x = Haus.aus_prompt(verdichter.geraeteliste(h.system_text(raum)))
    x.raum = raum
    return x


KL = {g[0]: g[5].get('device_class', '') for g in h.GERAETE}
# (Satz, Satz davor, erwartete Geraete; None = das Modell soll wie bisher selbst entscheiden)
WAHL = [
    ('Wie warm ist es im Wohnzimmer?', '', {'Temperatur Wohnzimmer'}), ('Temperatur im Schlafzimmer.', '', {'Temperatur Schlafzimmer'}),
    ('Wie warm ist es im Bad?', '', {'Temperatur Badezimmer'}), ('Wie feucht ist es im Bad?', '', {'Luftfeuchtigkeit Badezimmer'}),
    ('Und im Schlafzimmer?', 'Wie warm ist es im Wohnzimmer?', {'Temperatur Schlafzimmer'}), ('Und im Schlafzimmer?', 'Mach das Licht im Bad an', None),
    ('um Schlafzimmer.', 'Temperaturen im Wohnzimmer.', {'Temperatur Schlafzimmer'}), ('Um acht im Schlafzimmer', 'Mach das Licht an', None),
    ('Temperatur im Badezimmer und Wohnzimmer.', '', {'Temperatur Badezimmer', 'Temperatur Wohnzimmer'}),
    ('Wie warm ist es draußen?', '', {'Außentemperatur'}), ('Ist das Fenster in der Küche offen?', '', {'Fenster Küche'}),
    ('Sind alle Fenster zu?', '', {'Fenster Küche', 'Fenster Badezimmer'}), ('Ist das Garagentor offen?', '', {'Garagentor'}),
    ('Ist die Haustür abgeschlossen?', '', {'Haustür'}), ('Welche Lichter sind noch an?', '', {g[0] for g in h.GERAETE if g[2] == 'light'}),
    ('Ist das Licht an?', '', {'Küchenlicht', 'Unterschrank LED'}), ('Ist im Badezimmer noch Licht an?', '', {'Badlicht'}),
    ('Ist die Kaffeemaschine an?', '', {'Kaffeemaschine'}), ('Wo ist Kim?', '', {'Kim'}), ('Wo ist Alexx gerade?', '', {'Alex'}), ('Wo sind alle?', '', {'Alex', 'Kim'}), ('Wer ist unterwegs?', '', {'Alex', 'Kim'}), ('Wo ist Berlin?', '', None), ('Wer ist zu Hause?', '', {'Alex', 'Kim'}),
    ('Ist das Rollo im Schlafzimmer unten?', '', {'Rollo Schlafzimmer'}),
    ('Ist das Küchenfenster offen?', '', {'Fenster Küche'}), ('Ist das Badezimmerfenster offen?', '', {'Fenster Badezimmer'}), ('Ist der Ventilator an?', '', {'Ventilator'}),
    ('Temperaturen im Schlafzimmer.', '', {'Temperatur Schlafzimmer'}), ('Temperatur Schlafzimmer und Badezimmer.', '', {'Temperatur Schlafzimmer', 'Temperatur Badezimmer'}),
    # hier nichts vorgeben
    ('Temperatur im Schlafzimmer und schaltet das Licht im Büro aus.', '', None), ('Temperatur im Schlafzimmer und Licht in der Küche aus', '', None), ('Wie warm ist es im Bad und Licht in der Küche an', '', None),
    ('Ist das Licht im Badezimmer und in der Küche an?', '', {'Badlicht', 'Küchenlicht', 'Unterschrank LED'}),
    ('Ist das Kellerfenster offen?', '', None), ('Ist die Kellertür zu?', '', None), ('Ist das Hoftor zu?', '', None), ('Ist der Monitor an?', '', None),
    ('Mach das Licht im Bad an', '', None), ('Ist das Licht noch an? Dann mach es aus', '', None), ('Wann kommt Kim nach Hause?', '', None),
    ('Seit wann ist das Fenster offen?', '', None), ('Wie wird das Wetter morgen?', '', None), ('Wie warm ist es im Keller?', '', None),
    ('Wie warm ist es in Berlin?', '', None), ('Temperatur im Flur', '', None), ('Mir ist kalt', '', None), ('Wie spät ist es?', '', None),
    ('Wie warm soll es im Schlafzimmer sein?', '', None), ('Was läuft gerade im Wohnzimmer?', '', None), ('Wer war Goethe?', '', None),
    ('Welche Temperatur ist im Schlafzimmer ideal?', '', None), ('Wie viele Lampen passen in ein Auto?', '', None),
    ('Alles aus', '', None), ('Licht aus', '', None), ('Wie geht es Alex heute?', '', None), ('Kannst du mir sagen, wie warm es im Bad ist?', '', {'Temperatur Badezimmer'}), ('Kannst du mal sagen, wo Alex ist?', '', {'Alex'}), ('Kannst du das Licht im Bad ausschalten?', '', None), ('Kannst du mir sagen, wann Kim kommt?', '', None),
]


async def main():
    for satz, davor, soll in WAHL:
        funde = auswahl(satz, haus(), lambda g: KL.get(g.name, ''), davor)
        ist = {g.name for _, gs in funde for g in gs} or None
        ok(f'Auswahl „{satz}“', ist == soll, ist)

    ha = FalschesHA()
    await ha.an()
    z = Zuhause(ORT / 'a.json')
    z.einrichten(f'http://127.0.0.1:{ha.port}', 'tok')
    ok('verbunden', await bis(lambda: z.bereit), z.stand)
    ok('Datei nur fuer den Besitzer', (ORT / 'a.json').stat().st_mode & 0o777 == 0o600)
    ok('nur Freigegebenes abonniert', ha.abonniert == ha.frei and 'lock.tresor' not in z.zustaende)

    # gleiches Ergebnis wie das Werkzeug von Home Assistant?
    satz = 'Welche Lichter sind noch an?'
    e = z.nachsehen(satz, haus())[0][1]
    ok('gleich wie GetLiveContext', all(
        n in verdichter.ergebnis(e) for n in ('Deckenlampe Wohnzimmer | light | Wohnzimmer | Zustand an', 'brightness_pct 80')), verdichter.ergebnis(e))
    ok('unwichtige Attribute bleiben draussen', 'geheim' not in e)
    await ha.melden('Temperatur Wohnzimmer', '19.87654')
    ok('neuer Wert sofort da, gerundet wie in Home Assistant', await bis(lambda: "'19.9'" in z.nachsehen('Wie warm ist es im Wohnzimmer?', haus())[0][1], 1))
    await ha.melden('Fenster Küche', 'off')
    ok('Fenster zu', await bis(lambda: '| Zustand geschlossen' in verdichter.ergebnis(z.nachsehen('Ist das Fenster in der Küche offen?', haus())[0][1]), 1))
    await ha.melden('Deckenlampe Wohnzimmer', 'off', weg=['brightness'])
    ok('Attribut weg', await bis(lambda: 'brightness' not in z.nachsehen('Ist im Wohnzimmer Licht an?', haus())[0][1], 1))

    # Lampen bei "zu dunkel" und Liste fuer die Webseite
    ok('zu dunkel: Lampen im Raum', z.lampen('Mir ist es hier zu dunkel', haus()).startswith('Lampen im Raum Küche, gerade abgefragt: Küchenlicht aus, Unterschrank LED an mit 40 %. '), z.lampen('Mir ist es hier zu dunkel', haus()))
    ok('genannter Raum zaehlt', 'Badlicht an' in z.lampen('Im Bad ist es zu hell', haus()))
    ok('unbekannte Helligkeit: heller heisst 100 Prozent', 'Badlicht an, Helligkeit unbekannt' in z.lampen('Mach es im Bad heller', haus()) and 'heller = 100' in z.lampen('Mach es im Bad heller', haus()) and 'unbekannt' not in z.lampen('Mach es heller', haus()))
    ok('sonst nichts', z.lampen('Mach das Licht an', haus()) == '' and z.lampen('Zu hell im Keller', haus()) == '')
    l = {x['name']: x for x in z.geraete(haus())}
    ok('Geraeteliste', len(l) == len(h.GERAETE) and l['Fenster Badezimmer']['zustand'] == 'geschlossen' and l['Unterschrank LED']['zustand'] == 'an, 40 %'
       and l['Temperatur Wohnzimmer'] | {'id': 0} == {'id': 0, 'name': 'Temperatur Wohnzimmer', 'raum': 'Wohnzimmer', 'art': 'Messwert', 'zustand': '19,9 °C', 'seit': 1800000000.0, 'weg': False}, l.get('Temperatur Wohnzimmer'))
    ok('neueste Aenderung zuerst', z.geraete(haus())[0]['seit'] == 1800000000.0 and z.geraete(None))

    # Wo ist eine Person? Adresse nur, wenn der Ortssensor freigegeben ist
    kim, wo = ha.k('Kim'), lambda s='Wo ist Kim?': verdichter.ergebnis(z.nachsehen(s, haus())[0][1])
    ha.zu['sensor.pixel_geocoded_location'] = {'s': 'Bahnhofstr. 5, 12345 Musterstadt, Deutschland', 'lc': time.time() - 60, 'a': {
        'friendly_name': 'Pixel Geocoded Location', 'Thoroughfare': 'Bahnhofstraße', 'Sub Thoroughfare': '5', 'Locality': 'Musterstadt', 'Sub Locality': 'N/A'}}
    await ha.melden('Kim', a={'source': 'device_tracker.kims_handy', 'device_trackers': ['device_tracker.kims_handy']})
    await asyncio.sleep(.1)
    ok('Ort nicht freigegeben: keine Adresse', 'aufenthaltsort' not in wo() and 'nicht zu Hause' in wo(), wo())
    ha.frei.add('sensor.pixel_geocoded_location')
    await ha.register()
    ok('Adresse der Person', await bis(lambda: z.bereit and wo().endswith('aufenthaltsort Musterstadt, Bahnhofstraße 5'), 4), wo())
    z.zustaende['sensor.pixel_geocoded_location']['lc'] -= 7200
    ok('alte Meldung mit Uhrzeit', 'Bahnhofstraße 5 (zuletzt gemeldet ' in wo(), wo())
    ok('Adresse nur, wenn nach dem Ort gefragt', 'Bahnhof' not in wo('Wer ist zu Hause?') and 'Bahnhof' in wo('Wo sind alle?'))
    await ha.melden('Kim', 'home')
    ok('zu Hause: keine Adresse', await bis(lambda: 'zu Hause' in wo() and 'Bahnhof' not in wo(), 1), wo())
    await ha.melden('Kim', 'Arbeit')
    ok('Zone mit Adresse', await bis(lambda: 'Zustand Arbeit' in wo() and 'Bahnhof' in wo(), 1), wo())
    await ha.melden('Kim', 'not_home')
    ha.frei.discard('sensor.pixel_geocoded_location')
    del ha.zu['sensor.pixel_geocoded_location']
    await ha.register()
    await bis(lambda: 'sensor.pixel_geocoded_location' not in z.zustaende and z.bereit, 4)

    # Freigabe entzogen und wieder erteilt
    k = ha.k('Haustür')
    ha.frei.discard(k)
    await ha.register()
    ok('Freigabe entzogen: Zustand weg', await bis(lambda: z.bereit and k not in z.zustaende, 4) and z.nachsehen('Ist die Haustür abgeschlossen?', haus()) == [])
    ha.frei.add(k)
    await ha.register()
    ok('Freigabe erteilt: Zustand da', await bis(lambda: k in z.zustaende, 4))

    # Neustart von Home Assistant
    port = ha.port
    await ha.aus()
    ok('Neustart: alte Werte sofort weg', await bis(lambda: not z.bereit and not z.zustaende, 2) and z.nachsehen('Wie warm ist es im Wohnzimmer?', haus()) == [], z.stand)
    await asyncio.sleep(1.5)
    ha.state = 'STARTING'
    await ha.melden('Temperatur Wohnzimmer', '15.0')
    await ha.an(port)
    ok('startet noch: abwarten', await bis(lambda: z.stand == 'startet', 6) and not z.bereit, z.stand)
    ha.state = 'RUNNING'
    ok('von selbst wieder verbunden, frischer Wert', await bis(lambda: z.bereit, 6) and "'15.0'" in z.nachsehen('Wie warm ist es im Wohnzimmer?', haus())[0][1], z.stand)

    # doppelte Namen: nicht raten
    ha.zu['sensor.doppelt'] = {'s': '99', 'a': {'friendly_name': 'Temperatur Wohnzimmer', 'device_class': 'temperature'}}
    ha.frei.add('sensor.doppelt')
    await ha.register()
    ok('zwei gleiche Namen: normal nachsehen', await bis(lambda: 'sensor.doppelt' in z.zustaende, 4) and z.nachsehen('Wie warm ist es im Wohnzimmer?', haus()) == [])
    ha.frei.discard('sensor.doppelt')

    # falscher Schluessel: nur EIN Versuch, sonst sperrt Home Assistant die Box aus
    n = ha.anmeldungen
    z.einrichten(f'127.0.0.1:{port}', 'falsch')
    ok('falscher Schluessel erkannt', await bis(lambda: z.stand == 'abgelehnt', 4), z.stand)
    await asyncio.sleep(2)
    ok('kein Haemmern', ha.anmeldungen == n + 1, ha.anmeldungen - n)
    ha.admin = False
    z.einrichten(f'127.0.0.1:{port}', 'tok')
    ok('fehlende Rechte erkannt', await bis(lambda: z.stand == 'rechte', 4), z.stand)
    ha.admin = True
    z.trennen()
    ok('getrennt, Schluessel geloescht', z.stand == 'aus' and not (ORT / 'a.json').exists() and z.nachsehen(satz, haus()) == [])
    for schlecht in ('', 'ftp://x', 'http://a b', 'http://ich:pw@ha:8123', 'http://ha:99999'):
        try:
            Zuhause.adresse_pruefen(schlecht)
            ok(f'Adresse „{schlecht}“ abgelehnt', False)
        except ValueError:
            ok('', True)
    ok('Adresse ergaenzt', Zuhause.adresse_pruefen('ha.local') == 'http://ha.local:8123' and Zuhause.adresse_pruefen('https://ha.example/') == 'https://ha.example')

    # ganzer Weg durch den Kern mit nachgebautem Modell
    kern, gesendet = server.kern, []
    kern.ohne_modell = False  # hier geht es um den Weg ueber das Modell, die Abkuerzung prueft sparsam_test.py
    antworten = []

    class Modell:
        async def post(self, url, json=None, **_):
            r = httpx.Request('POST', url)
            if 'chat' not in url:
                return httpx.Response(200, json={'prompt': '', 'tokens': []}, request=r)
            gesendet.append(json)
            return httpx.Response(200, json={'choices': [{'message': antworten.pop(0) if antworten else {'content': 'Es sind 15 Grad.'}}]}, request=r)
    kern.http = Modell()
    c = httpx.AsyncClient(transport=httpx.ASGITransport(server.app), base_url='http://t')
    H = {'Authorization': 'Bearer geheim'}
    ok('Webseite: ohne Schluessel der Box kein Zugriff', (await c.get('/zuhause')).status_code == 401)
    ok('Webseite: Adresse allein reicht nicht', (await c.put('/zuhause', json={'adresse': 'http://fremd:8123'}, headers=H)).status_code == 400)
    r = await c.put('/zuhause', json={'adresse': f'127.0.0.1:{port}', 'schluessel': 'tok'}, headers=H)
    ok('Webseite: verbunden', r.status_code == 200 and await bis(lambda: kern.zuhause.bereit), r.text)
    ok('Webseite: Schluessel bleibt geheim', 'tok' not in (await c.get('/zuhause', headers=H)).text)

    async def frage(satz):
        gesendet.clear()
        return (await kern.verarbeiten({'messages': [{'role': 'system', 'content': h.system_text('Küche')}, {'role': 'user', 'content': satz}], 'tools': h.TOOLS}))['choices'][0]['message']
    a = await frage('Wie warm ist es im Wohnzimmer?')
    ok('ein Schritt statt zwei', a['content'] == 'Es sind 15 Grad.' and not a.get('tool_calls') and len(gesendet) == 1, (a, len(gesendet)))
    ok('Modell sieht den Wert', '15.0' in str(gesendet[0]['messages'][-1]['content']) and gesendet[0]['messages'][-1]['role'] == 'tool')
    antworten[:] = [{'content': 'Im Wohnzimmer sind es 23 Grad.'}, {'content': 'Im Wohnzimmer sind es 15 Grad.'}]
    a = await frage('Wie warm ist es im Wohnzimmer?')
    ok('erfundener Wert wird trotzdem abgefangen', '23' not in str(a.get('content')), a)
    await frage('Mir ist es hier zu dunkel')
    ok('Modell sieht die Lampen am Satz', 'Lampen im Raum Küche, gerade abgefragt: Küchenlicht aus' in str(gesendet[0]['messages'][-1]['content']), gesendet[0]['messages'][-1])
    gesendet.clear()
    lese = {'role': 'assistant', 'content': None, 'tool_calls': [{'id': 'y', 'type': 'function', 'function': {'name': 'homeassistant__GetLiveContext', 'arguments': '{"area":"Küche"}'}}]}
    await kern.verarbeiten({'messages': [{'role': 'system', 'content': h.system_text('Küche')}, {'role': 'user', 'content': 'Mach es heller'}, lese,
                                         {'role': 'tool', 'tool_call_id': 'y', 'content': h.ausfuehren('homeassistant__GetLiveContext', {'area': 'Küche'})[0]}], 'tools': h.TOOLS})
    ok('Lampen bleiben sichtbar, bis geschaltet wurde', 'Unterschrank LED an mit 40 %' in str([m for m in gesendet[0]['messages'] if m['role'] == 'user']))
    # Alter Aufenthaltsort: Uhrzeit wird ergaenzt, frischer nicht
    zk = next(x for x in kern.zuhause.zustaende.values() if x['a'].get('friendly_name') == 'Kim')
    zk['a']['source'], zk['s'] = 'device_tracker.kim', 'not_home'
    for minuten, mit in ((180, True), (2, False)):
        kern.zuhause.zustaende['sensor.kim_geocoded_location'] = {'s': 'x', 'lc': time.time() - 60 * minuten, 'a': {'friendly_name': 'Ort', 'Thoroughfare': 'Bahnhofstraße', 'Sub Thoroughfare': '5', 'Locality': 'Musterstadt'}}
        antworten[:] = [{'content': 'Kim ist unterwegs, in Musterstadt, Bahnhofstraße 5.'}]
        a = await frage('Wo ist Kim?')
        ok(f'Aufenthaltsort vor {minuten} min', ('zuletzt' in a['content'] and 'Uhr gemeldet.' in a['content']) == mit, a)
    del kern.zuhause.zustaende['sensor.kim_geocoded_location']

    # Nie "ist jetzt aus" sagen, ohne geschaltet zu haben
    behaupten = {'content': 'Im Schlafzimmer sind es 17,9 Grad. Das Licht in der Küche ist jetzt aus.'}
    schalten = {'content': None, 'tool_calls': [{'id': 's', 'type': 'function', 'function': {'name': 'intent__HassTurnOff', 'arguments': '{"area":"Küche","domain":["light"]}'}}]}
    doppelt = 'Temperatur im Schlafzimmer und schaltet das Licht in der Küche aus.'
    runde2 = [{'role': 'system', 'content': h.system_text('Küche')}, {'role': 'user', 'content': doppelt}, lese | {'tool_calls': [{'id': 'y', 'type': 'function', 'function': {'name': 'homeassistant__GetLiveContext', 'arguments': '{"area":"Schlafzimmer"}'}}]},
              {'role': 'tool', 'tool_call_id': 'y', 'content': h.ausfuehren('homeassistant__GetLiveContext', {'area': 'Schlafzimmer'})[0]}]
    for was, m2 in (('ohne', runde2[:2]), ('nach', runde2)):
        antworten[:] = [dict(behaupten), dict(schalten)]
        a = (await kern.verarbeiten({'messages': m2, 'tools': h.TOOLS}))['choices'][0]['message']
        # ohne Nachsehen ist auch die Temperatur erfunden, dann wird zuerst nachgesehen
        ok(f'behauptet {was} Nachsehen: es wird gehandelt statt behauptet', ('HassTurnOff' if was == 'nach' else 'name') in str(a.get('tool_calls')) and not a.get('content'), a)
        antworten[:] = [dict(behaupten), dict(behaupten)]
        a = (await kern.verarbeiten({'messages': m2, 'tools': h.TOOLS}))['choices'][0]['message']
        ok(f'behauptet {was} Nachsehen: sonst ehrlich', 'jetzt aus' not in str(a.get('content')), a)
    antworten[:] = []
    g = (await c.get('/geraete', headers=H)).json()
    ok('Webseite: Geraete mit Raum', g['verbunden'] and any(x['raum'] == 'Küche' for x in g['liste']) and 'Tresor' not in str(g))
    ok('Webseite: Geraete nur mit Schluessel', (await c.get('/geraete')).status_code == 401)
    gesendet.clear()
    ruf = {'role': 'assistant', 'content': None, 'tool_calls': [{'id': 'x', 'type': 'function', 'function': {'name': 'intent__HassTurnOn', 'arguments': '{"name":"Küchenlicht"}'}}]}
    runde = [{'role': 'system', 'content': h.system_text('Küche')}, {'role': 'user', 'content': 'Mach das Küchenlicht an'}, ruf,
             {'role': 'tool', 'tool_call_id': 'x', 'content': h.ausfuehren('intent__HassTurnOn', {'name': 'Küchenlicht'})[0]}]
    a = (await kern.verarbeiten({'messages': runde, 'tools': h.TOOLS}))['choices'][0]['message']
    ok('Bestaetigung ohne Modell', a['content'] == 'Küchenlicht ist an.' and not gesendet, (a, len(gesendet)))
    kern.e.werte['bestaetigung'] = False
    await kern.verarbeiten({'messages': runde, 'tools': h.TOOLS})
    ok('abgeschaltet: Modell antwortet', len(gesendet) >= 1)
    kern.e.werte['bestaetigung'] = True
    antworten[:] = [{'content': 'Mach ich.'}]
    await frage('Mach das Küchenlicht an')
    ok('Befehle bleiben unveraendert', gesendet[0]['messages'][-1]['role'] == 'user')
    await ha.aus()
    await bis(lambda: not kern.zuhause.bereit)
    antworten[:] = [{'content': None, 'tool_calls': [{'id': '1', 'type': 'function', 'function': {'name': 'homeassistant__GetLiveContext', 'arguments': '{"area":"Wohnzimmer"}'}}]}]
    a = await frage('Wie warm ist es im Wohnzimmer?')
    ok('ohne Verbindung wie bisher', bool(a.get('tool_calls')), a)
    kern.zuhause.trennen()



async def haenger():
    """Home Assistant haengt, ohne aufzulegen (Stromausfall, Netz weg)"""
    async def stumm(lesen, schreiben):
        s = await asyncio.open_connection('127.0.0.1', ha2.port)

        async def pumpe(a, b):
            while (d := await a.read(65536)):
                if not ha2.stumm:
                    b.write(d)
                    await b.drain()
        await asyncio.gather(pumpe(lesen, s[1]), pumpe(s[0], schreiben), return_exceptions=True)
    ha2 = FalschesHA()
    await ha2.an()
    p = await asyncio.start_server(stumm, '127.0.0.1', 0)
    z = Zuhause()
    z.einrichten(f'127.0.0.1:{p.sockets[0].getsockname()[1]}', 'tok')
    await bis(lambda: z.bereit)
    ha2.stumm = True
    t = asyncio.get_event_loop().time()
    ok('haengende Verbindung erkannt', await bis(lambda: not z.bereit, 25))
    print(f'  haengende Verbindung nach {asyncio.get_event_loop().time() - t:.0f} s erkannt')
    z.stoppen()


logging.getLogger('websockets').setLevel(logging.CRITICAL)


async def beide():  # gleichzeitig, der Haenger-Test wartet nur
    await asyncio.gather(main(), haenger())
    print(f'Live-Zustaende: {gut}/{alle} richtig', flush=True)
    os._exit(gut != alle)
asyncio.run(beide())
