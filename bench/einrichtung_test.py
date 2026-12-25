"""Legt der Assistent das Richtige an, nichts doppelt und nichts Fremdes? Mit nachgemachtem Home Assistant.  python einrichtung_test.py"""
import asyncio, json, os, socket, sys, tempfile
from pathlib import Path

ORT = Path(tempfile.mkdtemp())
os.environ.update(NEXUS_DATEN=str(ORT), NEXUS_API_KEY='sk-1', NEXUS_MDNS='0', NEXUS_LLM_URL='http://127.0.0.1:9', NEXUS_STT_PORT='0',
                  NEXUS_REGELN=str(Path(__file__).resolve().parent.parent / 'kern/regeln.yaml'))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'kern'))
import httpx
from nexus_kern import einrichtung as m, server

gut = alle = 0


def ok(was, stimmt):
    global gut, alle
    alle += 1
    gut += bool(stimmt)
    if not stimmt:
        print('FEHLER:', was)


class Haus:  # spielt Home Assistant
    def __init__(self):
        self.eintraege, self.assistenten, self.ablaeufe, self.rufe, self.installiert, self.fehler = [], [], [], [], True, {}
        self.standard = 'alt'

    async def frage(self, art, **d):
        self.rufe.append((art, d))
        if art == 'manifest/get':
            if d['integration'] != m.NEXUS or not self.installiert:
                raise RuntimeError('fehlt')
            return {}
        if art == 'config_entries/get':
            return self.eintraege
        if art == 'config/entity_registry/list':
            return [{'entity_id': {'nexus-whisper': 'stt.w', 'piper': 'tts.p', 'Nexus': 'conversation.n'}[e['title']], 'config_entry_id': e['entry_id'], 'platform': e['domain']}
                    for e in self.eintraege if e['title'] != 'fremd'] + [{'entity_id': 'light.a', 'device_id': 'd', 'platform': 'x'}, {'entity_id': 'light.b', 'name': 'B', 'platform': 'x'}]
        if art == 'assist_pipeline/pipeline/list':
            return {'pipelines': self.assistenten, 'preferred_pipeline': self.standard}
        if art == 'assist_pipeline/pipeline/create':
            self.assistenten.append({'id': 'neu', **d})
        if art == 'assist_pipeline/pipeline/set_preferred':
            self.standard = d['pipeline_id']
        return {'config_entries/flow/progress': self.ablaeufe, 'stt/engine/list': {'providers': [{'engine_id': 'stt.w', 'supported_languages': ['de']}]},
                'tts/engine/list': {'providers': [{'engine_id': 'tts.p', 'supported_languages': ['de_DE', 'en_US']}]},
                'tts/engine/voices': {'voices': [{'voice_id': 'de_DE-x'}, {'voice_id': 'de_DE-thorsten-high'}]},
                'homeassistant/expose_entity/list': {'exposed_entities': {'light.a': {'conversation': True}, 'light.b': {'conversation': True}, 'lock.x': {'conversation': False}}},
                'config/device_registry/list': [{'id': 'd', 'area_id': 'k'}], 'config/area_registry/list': [{'area_id': 'k', 'name': 'Küche'}]}.get(art, {})

    async def rest(self, art, pfad, daten=None):
        self.rufe.append((art + pfad, daten))
        if art == 'DELETE':
            return {}
        if pfad == '':
            return {'type': 'form', 'step_id': 'user', 'flow_id': daten['handler']}
        h = pfad[1:]
        if h in self.fehler:
            return {'type': 'form', 'flow_id': h, 'errors': {'base': self.fehler[h]}}
        titel = 'Nexus' if h != 'wyoming' else {1: 'nexus-whisper', 2: 'piper'}[daten['port']]
        self.eintraege.append({'domain': m.NEXUS if h != 'wyoming' else h, 'title': titel, 'entry_id': titel})
        return {'type': 'create_entry'}


async def main():
    ip = server._eigene_ip()

    def adr(x, erlaubt=''):
        try:
            return m.eigene_adresse(x, erlaubt)
        except m.Problem:
            return None
    ok('eigene Adresse', ip.startswith('127.') or adr(ip) == ip)
    for x in ('8.8.8.8', '', 'localhost', '127.0.0.1', '0.0.0.0', 'http://x', 'a b', 'x@y', '192.0.2.1', 'gibt.es.invalid'):
        ok('fremd: ' + x, adr(x) is None)
    ok('in .env erlaubt', adr('box.fern', 'box.fern') == 'box.fern' and adr('andere.fern', 'box.fern') is None)

    async def name(port, art):
        return {1: 'nexus-whisper', 2: 'piper'}[port]
    m.dienstname = name

    def neu():
        h = Haus()
        server.kern.zuhause.stand = 'verbunden'
        server.kern.zuhause._frage = h.frage
        e = m.Einrichtung(server.kern, ORT / 'einrichtung.json', {'kern': 8090, 'stt': 1, 'tts': 2}, 'sk-1', 'de_DE-thorsten-high')
        e._rest, e.erlaubt = h.rest, 'box'
        return h, e

    async def los(e, standard=False):
        e.anlegen('box', standard)
        await e._aufgabe
        return {k: v['stand'] for k, v in e.ergebnis.items()}
    h, e = neu()
    ok('Lesen legt nichts an', (await e.stand())['lage']['da'] == dict.fromkeys(m.TEILE) and not h.eintraege and not any('create' in r[0] or r[0].startswith('POST') for r in h.rufe))
    ok('alles neu', await los(e) == dict.fromkeys(m.TEILE, 'neu') and len(h.eintraege) == 3 and len(h.assistenten) == 1)
    a = h.assistenten[0]
    ok('Assistent richtig', (a['stt_engine'], a['tts_engine'], a['conversation_engine'], a['tts_language'], a['tts_voice']) == ('stt.w', 'tts.p', 'conversation.n', 'de_DE', 'de_DE-thorsten-high'))
    ok('Standard unberuehrt', h.standard == 'alt')
    ok('Adresse und Schluessel', ('POST/' + m.NEXUS, {'base_url': 'http://box:8090/v1', 'api_key': 'sk-1'}) in h.rufe)
    ok('zweites Mal nichts doppelt', await los(e, True) == {**dict.fromkeys(m.TEILE, 'da'), 'standard': 'neu'} and len(h.eintraege) == 3 and len(h.assistenten) == 1)
    ok('Standard auf Wunsch', h.standard == 'neu')
    h, e = neu()
    h.eintraege = [{'domain': 'wyoming', 'title': 'fremd', 'entry_id': 'f'}]
    h.assistenten = [{'id': 'alt', 'name': 'Meiner', 'conversation_engine': 'conversation.home_assistant'}]
    await los(e)
    ok('Fremdes bleibt', h.eintraege[0]['title'] == 'fremd' and h.assistenten[0]['name'] == 'Meiner' and len(h.assistenten) == 2)
    h, e = neu()
    await los(e)
    next(x for x in h.eintraege if x['title'] == 'nexus-whisper')['title'] = 'Mein Whisper'
    vorher, alt = len(h.eintraege), h.frage

    async def umbenannt(art, **d):
        if art == 'config/entity_registry/list':
            return [{'entity_id': 'stt.w', 'config_entry_id': 'nexus-whisper', 'platform': 'wyoming'}, {'entity_id': 'tts.p', 'config_entry_id': 'piper', 'platform': 'wyoming'},
                    {'entity_id': 'conversation.n', 'config_entry_id': 'Nexus', 'platform': m.NEXUS}]
        return await alt(art, **d)
    server.kern.zuhause._frage = umbenannt
    ok('umbenannter Eintrag: kein zweiter', await los(e) == dict.fromkeys(m.TEILE, 'da') and len(h.eintraege) == vorher)
    h, e = neu()
    h.installiert = False
    ok('Integration fehlt', await los(e) == {'hoeren': 'neu', 'sprechen': 'neu', 'nexus': 'fehler'} and not h.assistenten)
    h.installiert = True
    ok('danach geht es weiter', await los(e) == {'hoeren': 'da', 'sprechen': 'da', 'nexus': 'neu', 'assistent': 'neu'})
    h, e = neu()
    h.fehler = {'wyoming': 'cannot_connect'}
    ok('nicht erreichbar', await los(e) == {'hoeren': 'fehler'} and 'Firewall' in e.ergebnis['hoeren']['text'] and ('DELETE/wyoming', None) in h.rufe)
    h, e = neu()
    h.ablaeufe = [{'handler': m.NEXUS, 'step_id': 'discovery_confirm', 'flow_id': 'fremd', 'context': {'title_placeholders': {'host': 'andere'}}},
                  {'handler': m.NEXUS, 'step_id': 'discovery_confirm', 'flow_id': 'fund', 'context': {'title_placeholders': {'host': 'box'}}}]
    await los(e)
    ok('eigenen Fund bestaetigt', ('POST/fund', {}) in h.rufe and not any(r[0] == 'POST/fremd' for r in h.rufe))
    h, e2 = neu()
    e2.melder = type('M', (), {'namen': {1: 'Box a Hören._wyoming._tcp.local.', 2: 'Box a Stimme._wyoming._tcp.local.'}})()
    h.ablaeufe = [{'handler': 'wyoming', 'step_id': 'zeroconf_confirm', 'flow_id': 'andere-box', 'context': {'unique_id': 'Box b Hören._wyoming._tcp.local._nexus-whisper'}},
                  {'handler': 'wyoming', 'step_id': 'zeroconf_confirm', 'flow_id': 'ohr', 'context': {'unique_id': 'Box a Hören._wyoming._tcp.local._nexus-whisper'}}]
    await e2._wyoming('box', 1); await e2._wyoming('box', 2)
    ok('Wyoming: eigenen Fund bestaetigt, sonst neu', ('POST/ohr', {}) in h.rufe and not any(r[0] == 'POST/andere-box' for r in h.rufe) and ('POST/wyoming', {'host': 'box', 'port': 2}) in h.rufe)
    server.kern.zuhause._frage = (h := Haus()).frage
    e.schluessel = 'eigener'
    ok('eigener Schluessel: Fund nicht nehmen', await e._gefunden('box') is None)
    g = await e.geraete()
    ok('Geraete und Raeume', g == {'anzahl': 2, 'raeume': ['Küche'], 'ohne_raum': ['B'], 'ohne_raum_mehr': 0, 'schloesser': 0})
    server.einrichtung = e
    c = httpx.AsyncClient(transport=httpx.ASGITransport(server.app), base_url='http://t')
    for art, p in (('GET', ''), ('GET', '/geraete'), ('POST', '/anlegen'), ('POST', '/probe'), ('POST', '/test'), ('POST', '/fertig')):
        ok('gesperrt ' + p, (await c.request(art, '/einrichtung' + p)).status_code == 401)
    c.headers['Authorization'] = 'Bearer sk-1'
    ok('Muell', (await c.post('/einrichtung/anlegen', content=b'[')).status_code == 409 and (await c.post('/einrichtung/anlegen', json={'adresse': '8.8.8.8'})).status_code == 409)
    server.kern.zuhause.stand = 'weg'
    ok('ohne Verbindung', (await c.post('/einrichtung/anlegen', json={'adresse': 'box'})).status_code == 409 and (await c.get('/einrichtung')).json()['lage'] is None)
    ok('neue Box: von selbst auf', e.noetig())
    ok('weggeklickt bleibt weg', (await c.post('/einrichtung/fertig')).json() == {'noetig': False})
    (ORT / 'einrichtung.json').unlink()
    (ORT / 'geraeteliste.json').write_text('{}')
    ok('benutzte Box: nie von selbst', not e.noetig())
    print(f'Einrichtung: {gut}/{alle} richtig')

asyncio.run(main())
