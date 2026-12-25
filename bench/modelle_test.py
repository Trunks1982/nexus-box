"""Klappt der Modellwechsel, auch wenn etwas schiefgeht? Braucht kein Sprachmodell.  python modelle_test.py"""
import asyncio, json, os, sys, tempfile
from pathlib import Path

ORT = Path(tempfile.mkdtemp())
os.environ.update(NEXUS_DATEN=str(ORT), NEXUS_API_KEY='geheim', NEXUS_MDNS='0', NEXUS_LLM_URL='http://127.0.0.1:9', NEXUS_STT_PORT='0',
                  NEXUS_LLM_MODELL='gut.gguf', NEXUS_MODELL_ORDNER=str(ORT), NEXUS_REGELN=str(Path(__file__).resolve().parent.parent / 'kern/regeln.yaml'))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'kern'))
import httpx
from nexus_kern import server
from nexus_kern.modelle import Modelle, karte, nvidia_lesen

gut = alle = 0


def ok(was, stimmt):
    global gut, alle
    alle += 1
    gut += bool(stimmt)
    if not stimmt:
        print('FEHLER:', was)


class Server:  # spielt llama.cpp mit mehreren Modellen; 'kaputt' laesst sich nicht laden
    def __init__(self, einfach=False): self.z, self.einfach, self.gefragt = {'gut': 'loaded', 'neu': 'unloaded', 'kaputt': 'unloaded', 'mmproj-x': 'unloaded'}, einfach, []
    def a(self, d, code=200): return httpx.Response(code, json=d, request=httpx.Request('GET', 'http://x'))
    async def get(self, url, **k):
        return self.a({'data': [{'id': n} if self.einfach else {'id': n, 'status': {'value': 'unloaded' if s == 'failed' else s, 'failed': s == 'failed'}} for n, s in self.z.items()]})
    async def post(self, url, json=None):
        n = json.get('model')
        if url.endswith('/unload'): self.z[n] = 'unloaded'
        elif url.endswith('/load'):
            await asyncio.sleep(.2)
            self.z[n] = 'failed' if n == 'kaputt' else 'loaded'
        else:
            self.gefragt.append(n)
            return self.a({'choices': [{'message': {'content': 'Hallo.'}}]})
        return self.a({'success': True})


async def main():
    k, m = server.kern, server.kern.modelle
    k.http = s = Server()
    c = httpx.AsyncClient(transport=httpx.ASGITransport(server.app), base_url='http://t')
    ok('ohne Schluessel gesperrt', (await c.get('/modelle')).status_code == 401 and (await c.post('/modelle', json={'id': 'neu'})).status_code == 401)
    c.headers['Authorization'] = 'Bearer geheim'

    async def fertig():
        for _ in range(100):
            d = (await c.get('/modelle')).json()
            if not d['laedt']:
                return d
            await asyncio.sleep(.05)
    frage = lambda: c.post('/v1/chat/completions', json={'messages': [{'role': 'user', 'content': 'Hallo'}]})
    d = (await c.get('/modelle')).json()
    ok('Liste ohne Bildmodelle', [x['id'] for x in d['liste']] == ['gut', 'kaputt', 'neu'] and d['aktiv'] == 'gut' and d['waehlbar'])
    d = (await c.post('/modelle', json={'id': 'neu'})).json()
    ok('Wechsel beginnt', d['laedt'] == 'neu')
    ok('waehrenddessen verstaendliche Antwort', 'lade gerade' in (await frage()).json()['choices'][0]['message']['content'])
    ok('nicht zwei gleichzeitig', (await c.post('/modelle', json={'id': 'gut'})).status_code == 409)
    d = await fertig()
    ok('gewechselt', d['aktiv'] == 'neu' and not d['fehler'] and d['geladen'])
    await frage()
    ok('Fragen gehen an das neue Modell', s.gefragt[-1] == 'neu')
    ok('nach Neustart gemerkt', json.loads((ORT / 'modelle.json').read_text())['aktiv'] == 'neu')
    await c.post('/modelle', json={'id': 'kaputt'})
    d = await fertig()
    ok('Rueckfall auf das vorherige', d['aktiv'] == 'neu' and d['fehler'] and s.z['neu'] == 'loaded')
    for x in ({'id': '../x'}, {'id': None}, {}, []):
        ok(f'abgelehnt {x}', (await c.post('/modelle', json=x)).status_code == 400)
    k.llm_modell = 'geloescht'
    await m.bereitstellen()
    ok('fehlende Datei: Standardmodell', k.llm_modell == 'gut')
    (ORT / 'modelle.json').write_text('[kaputt')
    ok('kaputte Datei stoert nicht', Modelle(k, str(ORT), 'gut.gguf', ORT / 'modelle.json') and k.llm_modell == 'gut')
    k.http = Server(einfach=True)
    d = (await c.get('/modelle')).json()
    ok('Server ohne Auswahl', not d['waehlbar'] and d['liste'] == [] and d['geladen'])
    w = ORT / 'drm/card3/device'
    (w / 'hwmon/hwmon0').mkdir(parents=True)
    for n, v in (('mem_info_vram_total', 8000), ('mem_info_vram_used', 2000), ('gpu_busy_percent', 7), ('hwmon/hwmon0/power1_average', 50_000_000), ('hwmon/hwmon0/temp1_input', 41000)):
        (w / n).write_text(str(v))
    ok('Kartenwerte', karte(str(ORT / 'drm')) == {'name': 'AMD-Grafikkarte', 'belegt': 2000, 'gesamt': 8000, 'auslastung': 7, 'watt': 50, 'watt_max': None, 'grad': 41})
    n = nvidia_lesen('NVIDIA GeForce GT 1030, 100, 2048, 1, [N/A], [N/A], 40\nNVIDIA GeForce RTX 3060, 5123, 12288, 37, 88.41, 170.00, 61\n')
    ok('NVIDIA: groesste Karte', n == {'name': 'NVIDIA GeForce RTX 3060', 'belegt': 5123 * 2**20, 'gesamt': 12288 * 2**20, 'auslastung': 37, 'watt': 88, 'watt_max': 170, 'grad': 61})
    n = nvidia_lesen('Tesla T4, 0, 15360, 0, [Not Supported], [N/A], 0')
    ok('NVIDIA: fehlende Werte', n and n['watt'] is None and n['auslastung'] == 0 and n['grad'] == 0)
    ok('NVIDIA: Fehlertext', nvidia_lesen('No devices were found') is None and nvidia_lesen('') is None and nvidia_lesen('Orin, [N/A], [N/A], 5, 1, 1, 1') is None)
    (ORT / 'bin').mkdir()
    smi, pfad = ORT / 'bin/nvidia-smi', os.environ['PATH']
    os.environ['PATH'] = f"{ORT / 'bin'}:{pfad}"
    smi.write_text('#!/bin/sh\n[ "$1" = "--query-gpu=name,memory.used,memory.total,utilization.gpu,power.draw,power.limit,temperature.gpu" ] && echo "RTX, 1024, 8192, 5, 20.4, 100.0, 50"\n')
    smi.chmod(0o755)
    d = (await c.get('/status')).json()
    ok('NVIDIA auf der Seite', d['gpu'] and d['gpu']['name'] == 'RTX' and d['gpu']['watt'] == 20)
    from nexus_kern import modelle
    smi.write_text('#!/bin/sh\nexit 9\n')
    modelle._nv_zuletzt = (0.0, None)
    ok('Treiberfehler: AMD-Werte', karte(str(ORT / 'drm'))['gesamt'] == 8000)
    os.environ['PATH'] = pfad
    ok('ohne Karte', karte(str(ORT / 'leer')) is None)
    print(f'Modelle: {gut}/{alle} richtig')

asyncio.run(main())
