"""Stehen Schritte und Zeiten richtig im Protokoll, und verraet der Bericht nichts? Braucht kein Sprachmodell.  python protokoll_test.py"""
import asyncio, json, os, sys, tempfile, time
from pathlib import Path

ORT = Path(tempfile.mkdtemp())
os.environ.update(NEXUS_DATEN=str(ORT), NEXUS_API_KEY='geheim', NEXUS_MDNS='0', NEXUS_LLM_URL='http://127.0.0.1:9',
                  NEXUS_STT_PORT='0', NEXUS_REGELN=str(Path(__file__).resolve().parent.parent / 'kern/regeln.yaml'))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'kern'))
import httpx
from musterhaus import TOOLS, system_text
from nexus_kern import server
server.kern.ohne_modell = False  # hier geht es um die Schritte des Modells

SKRIPT = {'type': 'function', 'function': {'name': 'script__geheimtuer', 'description': 'x', 'parameters': {'type': 'object', 'properties': {}}}}
gut = alle = 0


def ok(was, stimmt):
    global gut, alle
    alle += 1
    gut += bool(stimmt)
    if not stimmt:
        print('FEHLER:', was)


async def main():
    k = server.kern
    naechste = []

    class Modell:
        async def get(self, *a, **b): return httpx.Response(200, request=httpx.Request('GET', 'http://x'))
        async def post(self, url, json=None):
            r = httpx.Request('POST', url)
            if 'chat' not in url:
                return httpx.Response(200, json={'prompt': '', 'tokens': []}, request=r)
            if naechste and naechste[0] == 'kaputt':
                naechste.pop(0)
                return httpx.Response(500, text='x', request=r)
            return httpx.Response(200, json={'choices': [{'message': naechste.pop(0) if naechste else {'content': 'Gern.'}}],
                                             'timings': {'prompt_n': 50, 'cache_n': 900, 'prompt_ms': 200, 'predicted_n': 12, 'predicted_ms': 300}}, request=r)
    k.http = Modell()
    c = httpx.AsyncClient(transport=httpx.ASGITransport(server.app, raise_app_exceptions=False), base_url='http://t')
    for m, p in (('GET', '/protokoll'), ('DELETE', '/protokoll'), ('GET', '/protokoll/bericht')):
        ok(f'{m} {p} gesperrt', (await c.request(m, p)).status_code == 401)
    c.headers['Authorization'] = 'Bearer geheim'
    lies = lambda p='/protokoll': c.get(p)
    await c.put('/einstellungen', json={'mitschreiben': True, 'bestaetigung': False})

    def ruf(werkzeug, **a): return {'content': None, 'tool_calls': [{'id': 'r1', 'type': 'function', 'function': {'name': werkzeug, 'arguments': json.dumps(a)}}]}

    async def frage(msgs, tools=TOOLS + [SKRIPT]):
        r = await c.post('/v1/chat/completions', json={'messages': [{'role': 'system', 'content': system_text('Küche')}] + msgs, 'tools': tools})
        return r.json() if r.status_code == 200 else {}

    # Befehl mit zwei Anfragen: Werkzeug waehlen, Home Assistant fuehrt aus, Box antwortet
    satz = {'role': 'user', 'content': 'Schalte die Leselampe an'}
    naechste.append(ruf('intent__HassTurnOn', name='Leselampe'))
    a = (await frage([satz]))['choices'][0]['message']
    ok('Werkzeug gewaehlt', a.get('tool_calls'))
    await asyncio.sleep(.3)
    naechste.append({'content': 'Die Leselampe ist an.'})
    await frage([satz, a, {'role': 'tool', 'tool_call_id': a['tool_calls'][0]['id'], 'content': '{"success": true, "response_type": "action_done"}'}])
    d = (await lies()).json()
    ok('ein Satz, ein Eintrag', len(d['liste']) == 1)
    e = d['liste'][0]
    ok('Satz und Antwort', e['satz'] == satz['content'] and e['antwort'] and 'an' in e['antwort'])
    arten = [s['art'] for s in e['schritte']]
    ok('Reihenfolge der Schritte', arten[:2] == ['modell', 'werkzeug'] and arten.count('modell') >= 2)
    w = next(s for s in e['schritte'] if s['art'] == 'werkzeug')
    ok('Werkzeug mit Ergebnis', w['was'] == 'HassTurnOn' and w['ok'] is True and 'Leselampe' in w['angaben'] and w['dauer'] >= .28)
    n = arten.count('modell')
    ok('Zeiten stimmen', abs(e['zeiten']['lesen'] - .2 * n) < .02 and abs(e['zeiten']['schreiben'] - .3 * n) < .02 and .28 <= e['zeiten']['ha'] < 1.5)
    ok('Summe', abs(e['gesamt'] - sum(e['zeiten'].values())) < .05)
    ok('nichts Internes', not any(x[0] == '_' for x in e) and not any(x[0] == '_' for s in e['schritte'] for x in s))

    # derselbe Satz spaeter ist ein neuer Eintrag; Fehlschlag wird gemerkt
    naechste.append(ruf('intent__HassTurnOn', name='Leselampe'))
    a = (await frage([satz]))['choices'][0]['message']
    await frage([satz, a, {'role': 'tool', 'tool_call_id': a['tool_calls'][0]['id'], 'content': '{"error": "MatchFailedError"}'}])
    d = (await lies()).json()['liste']
    ok('zweites Mal: neuer Eintrag, oben', len(d) == 2 and d[0]['nr'] > d[1]['nr'])
    ok('Fehlschlag', next(s for s in d[0]['schritte'] if s['art'] == 'werkzeug')['ok'] is False)

    # Modell faellt aus: Eintrag mit Fehler, die Box laeuft weiter
    naechste.append('kaputt')
    await frage([{'role': 'user', 'content': 'Erzähl was Schönes'}])
    ok('Fehler vermerkt', (await lies()).json()['liste'][0]['fehler'])

    # Spracherkennung zaehlt genau einmal
    k.stimmen = type('S', (), {'zu_satz': lambda s, x, g={'dauer': 1.5, 'anlernen': None, 'name': None}: g})()
    naechste.append(ruf('script__geheimtuer'))
    s2 = {'role': 'user', 'content': 'Öffne die Geheimtür für Kim'}
    a = (await frage([s2]))['choices'][0]['message']
    if a.get('tool_calls'):
        await frage([s2, a, {'role': 'tool', 'tool_call_id': a['tool_calls'][0]['id'], 'content': '{"success": true}'}])
    ok('Hoeren einmal gezaehlt', (await lies()).json()['liste'][0]['zeiten']['hoeren'] == 1.5)
    k.stimmen = None
    ok('zu wenig fuer eine Auswertung', (await lies()).json()['mittel'] is None)
    for i in range(6): await frage([{'role': 'user', 'content': f'Hallo Nummer {i}'}])
    d = (await lies()).json()
    ok('Auswertung', d['mittel'] and d['hinweis'].startswith('Am längsten'))
    await frage([], []); ok('ohne Satz kein Absturz', (await lies()).status_code == 200)

    # Bericht: nichts Persoenliches
    b = (await lies('/protokoll/bericht')).text
    ok('Bericht ohne Texte und Namen', not any(x in b for x in ('Leselampe', 'Geheim', 'geheim', 'Kim', 'Hallo', 'Gern', '"satz":', '"antwort":', '"zeit":', 'angaben')))
    j = json.loads(b)
    ok('Bericht mit Technik und Zeiten', j['rechner']['kerne'] and j['rechner']['prozessor'] and j['anfragen'][0]['zeiten']['lesen'] > 0)
    ok('eigenes Skript ohne Namen', any(s.get('was') == 'eigenes Werkzeug' for x in j['anfragen'] for s in x['schritte']))
    ok('bekanntes Werkzeug mit Namen', any(s.get('was') == 'HassTurnOn' for x in j['anfragen'] for s in x['schritte']))

    # Ausschalten loescht Texte, danach kommen keine dazu
    await c.put('/einstellungen', json={'mitschreiben': False})
    naechste.append(ruf('intent__HassTurnOn', name='Leselampe'))
    await frage([satz])
    t = (await lies()).text
    ok('ohne Mitschreiben keine Texte', not any(x in t for x in ('Leselampe', 'Hallo', 'Gern')) and json.loads(t)['liste'][0]['schritte'])
    for i in range(110): await frage([{'role': 'user', 'content': 'Hallo'}])
    ok('hoechstens 100', len((await lies()).json()['liste']) == 100)
    ok('leeren', (await c.delete('/protokoll')).json()['liste'] == [])
    k.protokoll.beenden = lambda *a: 1 / 0
    ok('Protokoll kaputt: Antwort kommt trotzdem', (await frage([{'role': 'user', 'content': 'Hallo'}]))['choices'][0]['message']['content'])
    print(f'Protokoll: {gut}/{alle} richtig')
    sys.exit(gut != alle)

asyncio.run(main())
