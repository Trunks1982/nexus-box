"""Findet die Webseite neue Versionen, und meldet sie Fehler ehrlich? Fragt nichts im Internet.  python updates_test.py"""
import asyncio, json, os, sys, tempfile, time
from pathlib import Path

ORT, ST = Path(tempfile.mkdtemp()), Path(tempfile.mkdtemp())
os.environ.update(NEXUS_DATEN=str(ORT), NEXUS_STEUERUNG=str(ST), NEXUS_API_KEY='geheim', NEXUS_MDNS='0', NEXUS_LLM_URL='http://127.0.0.1:9',
                  NEXUS_STT_PORT='0', NEXUS_REGELN=str(Path(__file__).resolve().parent.parent / 'kern/regeln.yaml'))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'kern'))
import httpx
from nexus_kern import server, updates

gut = alle = 0


def ok(was, stimmt):
    global gut, alle
    alle += 1
    gut += bool(stimmt)
    if not stimmt:
        print('FEHLER:', was)


def anbieter(r):
    u = str(r.url)
    if 'token' in u:
        return httpx.Response(200, json={'token': 't'})
    if r.headers.get('authorization') != 'Bearer t':
        return httpx.Response(401, headers={'www-authenticate': 'Bearer realm="https://x.io/token",service="x",scope="s"'})
    if 'weg' in u:
        return httpx.Response(500)
    if 'tags/list' in u:
        return httpx.Response(200, json={'tags': ['2.5.10', '2.5.9', 'latest', '2.5.7']})
    if r.method == 'HEAD' and '2.5.' in u:
        return httpx.Response(200, headers={'docker-content-digest': {'10': 'sha256:alt', '.7': 'sha256:p7'}.get(u[-2:], 'sha256:p9')})
    if r.method == 'HEAD':
        return httpx.Response(200, headers={'docker-content-digest': 'sha256:neu' if 'llama' in u else 'sha256:alt'})
    if 'blobs' in u:
        return httpx.Response(200, json={'created': '2026-12-24T10:00:00.123456789Z', 'config': {'Labels': {'org.opencontainers.image.source': 'x', 'org.opencontainers.image.version': 'b2'}}})
    if u.endswith('sha256:neu'):
        return httpx.Response(200, json={'manifests': [{'digest': 'sha256:m', 'platform': {'architecture': a}} for a in ('amd64', 'arm64')]})
    return httpx.Response(200, json={'config': {'digest': 'sha256:c'}})


async def main():
    ok('Adressen', [updates.adresse(x) for x in ('ghcr.io/a/b:c', 'docker.io/a/b', 'redis:7', 'a/b:1')] == [
        ('ghcr.io', 'a/b', 'c'), ('registry-1.docker.io', 'a/b', 'latest'), ('registry-1.docker.io', 'library/redis', '7'), ('registry-1.docker.io', 'a/b', '1')])
    u = server.updates
    u.http = httpx.AsyncClient(transport=httpx.MockTransport(anbieter), follow_redirects=True)
    c = httpx.AsyncClient(transport=httpx.ASGITransport(server.app), base_url='http://t')
    for m, p in (('GET', ''), ('POST', '/suchen'), ('POST', '/installieren')):
        ok('gesperrt ' + p, (await c.request(m, '/updates' + p)).status_code == 401)
    ok('Selbsttest gesperrt', (await c.post('/selbsttest')).status_code == 401)
    c.headers['Authorization'] = 'Bearer geheim'
    ok('ohne Liste', (await c.post('/updates/suchen')).status_code == 409 and (await c.get('/updates')).json()['teile'] == [])
    (ST / 'pakete').write_text('llm ghcr.io/x/llama:v 1700000000 b1 g@sha256:l0\nvorher:llm ghcr.io/x/llama:v 1600000000 b0 g@sha256:ganzalt\npiper docker.io/x/piper:v 0 - g@sha256:x g@sha256:alt\nvorher:piper docker.io/x/piper:v 3 - g@sha256:p7\nsuche a.io/weg:v 5 - g@sha256:w\nkaputt\n')
    ok('vorher unbekannt', [t['neu'] for t in (await c.get('/updates')).json()['teile']] == [None] * 3)
    d = (await c.post('/updates/suchen')).json()
    ok('neu, aktuell, nicht abfragbar', [(t['neu'], t['fehler']) for t in d['teile']] == [(True, False), (False, False), (None, True)])
    ok('Datum', d['teile'][0]['neu_datum'] == 1798106400 and d['teile'][1]['datum'] is None)
    t = d['teile']
    ok('Versionen vorher, installiert, neu', (t[0]['vorher']['version'], t[0]['version'], t[0]['neu_version']) == ('b0', 'b1', 'b2'))
    ok('Version ueber die Nummern', (t[1]['vorher']['version'], t[1]['version']) == ('2.5.7', '2.5.10'))
    ok('unbekannt bleibt unbekannt', t[2]['version'] is None and t[2]['neu_version'] is None)
    p = {'version': '1.9', 'digests': {'sha256:alt'}}
    ok('Nummer und Kennung', u._version(p) == '1.9 (2.5.10)')
    ok('gemerkt', updates.Updates(ST, merkdatei=ORT / 'versionen.json').version('piper') == '2.5.10')
    liste = (ST / 'pakete').read_text()
    (ST / 'pakete').write_text(liste.replace('sha256:ganzalt', 'sha256:l0'))
    ok('zurueckgestellt: kein Vorher', u.stand()['teile'][0]['vorher'] is None)
    (ST / 'pakete').write_text(liste)
    ok('ohne Dienst kein Update', (await c.post('/updates/installieren')).status_code == 409 and not (ST / 'update').exists())
    (ST / 'update_bereit').touch()
    d = (await c.post('/updates/installieren')).json()
    ok('angestossen', d['laeuft'] and (ST / 'update').exists())
    ok('nicht doppelt', (await c.post('/updates/installieren')).status_code == 409)
    server.START -= 100
    ok('kein Neustart waehrenddessen', (await c.post('/neustart')).status_code == 409)

    async def lage(zustand, schritt, vor=0):
        (ST / 'update.json').write_text(json.dumps({'zustand': zustand, 'schritt': schritt, 'zeit': int(time.time()) - vor}))
        d = (await c.get('/updates')).json()
        return d['laeuft'], d['letztes']['zustand'], d['letztes']['schritt']
    ok('laeuft', await lage('laeuft', 'laden') == (True, 'laeuft', 'laden'))
    ok('fertig', await lage('fertig', 'neu') == (False, 'fertig', 'neu'))
    u._angestossen = 0.0
    ok('haengt', await lage('laeuft', 'laden', 4000) == (False, 'fehler', 'abgebrochen'))
    u._angestossen = time.time() - 60
    ok('Dienst antwortet nicht', await lage('fertig', 'neu', 900) == (False, 'fehler', 'dienst'))
    (ST / 'update.json').write_text('{')
    ok('kaputte Datei', (await c.get('/updates')).status_code == 200)
    ok('Schalter ab Werk aus', not server.kern.e.werte['update_suche'])
    ok('Schalter', (await c.put('/einstellungen', json={'update_suche': True})).json()['werte']['update_suche'] and (await c.get('/technik')).json()['updates'])
    r = await c.post('/selbsttest')
    ok('Selbsttest meldet Ausfall', r.text == 'modell fehler\n')
    print(f'Updates: {gut}/{alle} richtig')

asyncio.run(main())
