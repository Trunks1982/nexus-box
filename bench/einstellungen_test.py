"""Wirken die Einstellungen der Webseite, und wird Unsinn abgelehnt? Braucht kein Sprachmodell.  python einstellungen_test.py"""
import asyncio, json, os, sys, tempfile
from pathlib import Path

ORT = Path(tempfile.mkdtemp())
os.environ.update(NEXUS_DATEN=str(ORT), NEXUS_API_KEY='geheim', NEXUS_MDNS='0', NEXUS_LLM_URL='http://127.0.0.1:9',
                  NEXUS_STT_PORT='0', NEXUS_REGELN=str(Path(__file__).resolve().parent.parent / 'kern/regeln.yaml'))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'kern'))
import httpx
from musterhaus import TOOLS, system_text
from nexus_kern import server
from nexus_kern.einstellungen import Einstellungen

SKRIPT = {'type': 'function', 'function': {'name': 'script__kaffee', 'description': 'Kocht Kaffee', 'parameters': {'type': 'object', 'properties': {}}}}
TIMER = {'type': 'function', 'function': {'name': 'intent__HassStartTimer', 'description': 'Starts a timer', 'parameters': {'type': 'object', 'properties': {}}}}
gut = alle = 0


def ok(was, stimmt):
    global gut, alle
    alle += 1
    gut += bool(stimmt)
    if not stimmt:
        print('FEHLER:', was)


async def main():
    k, gesendet = server.kern, []

    class Modell:  # spielt das Sprachmodell und merkt sich, was es zu sehen bekommt
        async def get(self, *a, **b): return httpx.Response(200, request=httpx.Request('GET', 'http://x'))
        async def post(self, url, json=None):
            r = httpx.Request('POST', url)
            if 'chat' not in url:
                return httpx.Response(200, json={'prompt': '', 'tokens': []}, request=r)
            gesendet.append(json)
            return httpx.Response(200, json={'choices': [{'message': {'content': ' '.join(f'Satz {i}.' for i in range(9))}}]}, request=r)
    k.http = Modell()
    c = httpx.AsyncClient(transport=httpx.ASGITransport(server.app), base_url='http://t')
    ok('Seite ohne Schluessel', (await c.get('/')).status_code == 200)
    for m, p in (('GET', '/einstellungen'), ('PUT', '/einstellungen'), ('GET', '/status')):
        ok(f'{m} {p} gesperrt', (await c.request(m, p)).status_code == 401)
    c.headers['Authorization'] = 'Bearer geheim'
    ok('Lernen ist ab Werk aus', (await c.get('/gelernt')).json() == {'an': False, 'liste': []})
    k.lernen.merken({'alt': 'Lampe an', 'raum': 'Bad', 'neu': [{'name': 'intent__HassTurnOn', 'args': {'name': 'Leselampe'}}]})
    k.lernen.merken({'alt': 'Rollo hoch', 'raum': 'Bad', 'neu': [{'name': 'intent__HassTurnOn', 'args': {'area': 'Bad', 'domain': ['cover']}}]})
    g = (await c.get('/gelernt')).json()['liste']
    ok('Gelerntes sichtbar', [x['gemeint'] for x in g] == ['Bad (cover) an/auf', 'Leselampe an/auf'])
    ok('Eins vergessen', len((await c.delete('/gelernt/' + g[0]['id'])).json()['liste']) == 1)
    ok('Alles vergessen', (await c.delete('/gelernt')).json()['liste'] == [])
    ok('Gelerntes gesperrt', (await c.get('/gelernt', headers={'Authorization': 'x'})).status_code == 401)

    async def setze(d): return await c.put('/einstellungen', json=d)

    async def frage():
        n = len(gesendet)
        r = await c.post('/v1/chat/completions', json={'messages': [
            {'role': 'system', 'content': system_text('Küche')}, *[m for i in range(6) for m in (
                {'role': 'user', 'content': f'alt {i}'}, {'role': 'assistant', 'content': 'Gut.'})],
            {'role': 'user', 'content': 'Sag etwas'}], 'tools': TOOLS + [TIMER, SKRIPT]})
        a = gesendet[n]
        return r.json()['choices'][0]['message']['content'], a['messages'], [t['function']['name'] for t in a['tools']]
    text, msgs, namen = await frage()
    ok('Vorgabe 3 Saetze', text.count('.') == 3)
    ok('Vorgabe 2 Runden', sum(m['content'].startswith('alt') for m in msgs) == 2)
    ok('Skript sichtbar', 'script__kaffee' in namen and any('Timer' in n for n in namen))
    f = {x['id'] for x in (await c.get('/einstellungen')).json()['faehigkeiten']}
    ok('Faehigkeiten gelistet', {'script__kaffee', 'timer'} <= f and not any('TurnOn' in x for x in f))
    r = await setze({'laenge': 'kurz', 'anweisung': ' Sprich wie ein Pirat. ', 'verlauf': 0, 'aus': ['timer', 'script__kaffee', 'intent__HassTurnOn']})
    ok('gespeichert', r.status_code == 200 and r.json()['werte']['anweisung'] == 'Sprich wie ein Pirat.')
    ok('An/Aus bleibt immer', r.json()['werte']['aus'] == ['script__kaffee', 'timer'])
    from nexus_kern.logik import satzgrenze
    ok('Geschichte und Doppelfrage duerfen laenger sein', [satzgrenze(s, 2) for s in ('Erzähl mir eine Geschichte', 'Wie spät ist es und wie warm ist es?', 'Licht an')] == [8, 3, 2])
    text, msgs, namen = await frage()
    ok('kurz 2 Saetze', text.count('.') == 2)
    ok('Anweisung kommt an', 'Pirat' in msgs[0]['content'])
    ok('kein Verlauf', not any(m['content'].startswith('alt') for m in msgs))
    ok('ausgeblendet', 'script__kaffee' not in namen and not any('Timer' in n for n in namen) and any('TurnOn' in n for n in namen))
    f = {x['id']: x['an'] for x in (await c.get('/einstellungen')).json()['faehigkeiten']}
    ok('Ausgeschaltetes bleibt auf der Seite', f.get('timer') is False and f.get('script__kaffee') is False)
    vorher = dict(k.e.werte)
    for schlecht in ({'laenge': 'x'}, {'laenge': []}, {'verlauf': 9}, {'verlauf': True}, {'schwelle': 0}, {'schwelle': 'a'}, {'stimmen': 1}, {'aus': [1]},
                     {'aus': 'timer'}, {'neu': 1}, {'anweisung': 'x' * 501}, [], None, {'verlauf': 3, 'schwelle': 9}):
        ok(f'abgelehnt: {str(schlecht)[:40]}', (await setze(schlecht)).status_code == 400)
    ok('kaputtes JSON', (await c.put('/einstellungen', content=b'{')).status_code == 400)
    ok('Abgelehntes aendert nichts', k.e.werte == vorher)
    datei = ORT / 'einstellungen.json'
    ok('nach Neustart noch da', Einstellungen(datei).werte['laenge'] == 'kurz' and Einstellungen(datei).werte['aus'] == vorher['aus'])
    ok('nur fuer den Dienst lesbar', datei.stat().st_mode & 0o77 == 0)
    r = await setze(k.e.vorgabe)
    ok('zuruecksetzen', r.json()['werte'] == k.e.vorgabe and json.loads(datei.read_text()) == {})
    datei.write_text('{"laenge": 5, "verlauf": 1')
    ok('kaputte Datei stoert nicht', Einstellungen(datei).werte['laenge'] == 'normal')
    datei.write_text('{"laenge": "falsch", "verlauf": 1}')
    ok('nur Gueltiges uebernommen', Einstellungen(datei).werte['verlauf'] == 1 and Einstellungen(datei).werte['laenge'] == 'normal')
    n = len(gesendet)
    await k.aufwaermen()
    ok('Einlesen gleicht der Frage', gesendet[n]['tools'] == gesendet[0]['tools'] and
       gesendet[0]['messages'][0]['content'].startswith(gesendet[n]['messages'][0]['content']))
    print(f'Einstellungen: {gut}/{alle} richtig')

asyncio.run(main())
