"""Stimmen die Angaben der Seite „Technik“? Braucht kein Sprachmodell.  python technik_test.py"""
import asyncio, os, struct, sys, tempfile
from pathlib import Path

ORT = Path(tempfile.mkdtemp())
os.environ.update(NEXUS_DATEN=str(ORT), NEXUS_API_KEY='geheim', NEXUS_MDNS='0', NEXUS_LLM_URL='http://127.0.0.1:9', NEXUS_STT_PORT='0',
                  NEXUS_MODELL_ORDNER=str(ORT), NEXUS_LLM_MODELL='Test-4B-Q4_K_M.gguf', NEXUS_REGELN=str(Path(__file__).resolve().parent.parent / 'kern/regeln.yaml'))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'kern'))
import httpx
from musterhaus import TOOLS, system_text
from nexus_kern import server, technik

gut = alle = 0


def ok(was, stimmt):
    global gut, alle
    alle += 1
    gut += bool(stimmt)
    if not stimmt:
        print('FEHLER:', was)


def text(s):
    return struct.pack('<Q', len(s)) + s.encode()


async def main():
    for n, b in (('Qwen3.5-4B-Q4_K_M', 4), ('x-IQ3_XS', 3), ('ggml-large-v3-turbo-q8_0', 8), ('medium-int8', 8), ('x-BF16', 16), ('Qwen3-8B', None), ('', None)):
        ok(f'bits {n}', technik.bits(n) == b)
    ok('Whisper-Namen', [technik.whisper_name(x) for x in ('ggml-large-v3-turbo-q8_0.bin', 'medium-int8', '')] == ['Whisper large-v3-turbo', 'Whisper medium', 'Whisper'])
    datei = ORT / 'Test-4B-Q4_K_M.gguf'
    datei.write_bytes(b'GGUF' + struct.pack('<IQQ', 3, 0, 3) + text('general.license') + struct.pack('<I', 8) + text('mit')
                      + text('general.tags') + struct.pack('<IIQ', 9, 8, 1) + text('a') + text('general.quantized_by') + struct.pack('<I', 8) + text('Wer'))
    ok('Modelldatei', technik.gguf_lesen(datei) == {'license': 'mit', 'quantized_by': 'Wer'})
    for i, roh in enumerate((b'', b'GGUF', b'GGUF' + b'\xff' * 60, b'quatsch' * 9)):
        (ORT / f'k{i}').write_bytes(roh)
        ok(f'kaputte Datei {i}', technik.gguf_lesen(ORT / f'k{i}') == {})

    class Modell:
        async def get(self, *a, **b): raise httpx.ConnectError('aus')
        async def post(self, url, json=None):
            r = httpx.Request('POST', url)
            if 'chat' not in url:
                return httpx.Response(200, json={'prompt': '', 'tokens': []}, request=r)
            return httpx.Response(200, json={'choices': [{'message': {'content': 'Gern.'}}], 'usage': {'prompt_tokens': 4321},
                                             'timings': {'predicted_n': 20, 'predicted_per_second': 67.6}}, request=r)
    server.kern.http = Modell()
    c = httpx.AsyncClient(transport=httpx.ASGITransport(server.app), base_url='http://t')
    ok('gesperrt', (await c.get('/technik')).status_code == 401)
    c.headers['Authorization'] = 'Bearer geheim'
    d = (await c.get('/technik')).json()
    ok('geht auch, wenn Dienste fehlen', d['denken']['lizenz'] == 'mit' and d['denken']['parameter'] is None and d['programme'][0]['version'] is None)
    ok('vor der ersten Frage leer', d['denken']['tempo'] is None and d['denken']['belegt'] is None)
    await c.post('/v1/chat/completions', json={'messages': [{'role': 'system', 'content': system_text('Küche')}, {'role': 'user', 'content': 'Erzähl etwas'}], 'tools': TOOLS})
    d = (await c.get('/technik')).json()
    ok('Tempo und Kontext', d['denken']['tempo'] == 68 and d['denken']['belegt'] == 4321)
    ok('Gespeichertes', [x['titel'] for x in d['gespeichert']] == ['Geräteliste'])
    print(f'Technik: {gut}/{alle} richtig')

asyncio.run(main())
