"""Klingen Antworten natuerlich, wenn der Sprecher bekannt ist?  python gespraech_test.py [http://127.0.0.1:18080] [Gleichzeitig]"""
import asyncio, json, re, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'kern'))
from musterhaus import TOOLS, ausfuehren, system_text
from nexus_kern.logik import Kern, Regeln

KAL = {'type': 'function', 'function': {'name': 'calendar__get_events', 'description': 'Get events from a calendar.', 'parameters': {
    'type': 'object', 'properties': {'calendar': {'type': 'string', 'enum': ['Alex', 'Kim']}, 'range': {'type': 'string', 'enum': ['today', 'week']}},
    'required': ['calendar', 'range']}}}
TERMINE = {'Alex': 'Zahnarzt', 'Kim': 'Elternabend'}
NIE = r'es spricht|klammer|nehme ich an|hinweis|laut |stimme|angabe'
F = [('Wer bin ich?', 'Alex', r'alex', r'nexus'), ('Kannst du mir sagen, wer ich bin?', 'Alex', r'alex', r'nexus'), ('Weißt du, mit wem du redest?', 'Kim', r'kim', ''),
     ('Wer bin ich?', 'unbekannte Person', r'nicht|kenne', r'alex|kim'), ('Wer bist du?', 'Alex', r'nexus', ''), ('Wie heiße ich?', 'Kim', r'kim', r'nexus'),
     ('Was steht bei mir diese Woche an?', 'Alex', r'zahnarzt', r'elternabend'), ('Habe ich diese Woche Termine?', 'Kim', r'elternabend', r'zahnarzt'),
     ('Wie warm ist es im Bad?', 'Alex', r'23[,.]6', r'nexus'), ('Danke dir', 'Kim', r'.', r'nexus,'), ('Mach das Flurlicht an', 'Alex', r'flur|an', r'nexus'), ('Guten Abend', 'Alex', r'abend|hallo|hi|hey', '')]


class Fest:
    def __init__(self, name): self.name = name
    def zu_satz(self, _): return {'name': self.name, 'anlernen': None}


async def einer(url, f, sperre):
    satz, wer, soll, nicht = f
    k = Kern(Regeln.laden(Path(__file__).parent.parent / 'kern/regeln.yaml'), url)
    k.stimmen = Fest(wer)
    m = [{'role': 'system', 'content': system_text('Küche')}, {'role': 'user', 'content': satz}]
    async with sperre:
        for _ in range(5):
            a = (await k.verarbeiten({'messages': m, 'tools': TOOLS + [KAL]}))['choices'][0]['message']
            if not a.get('tool_calls'):
                break
            m.append(a)
            for t in a['tool_calls']:
                g = json.loads(t['function']['arguments'])
                e = json.dumps({'data': {'events': [{'start': '2030-05-15 10:00', 'summary': TERMINE.get(g.get('calendar'), '')}]}}) \
                    if 'get_events' in t['function']['name'] else ausfuehren(t['function']['name'], g)[0]
                m.append({'role': 'tool', 'tool_call_id': t['id'], 'content': e})
    x = a.get('content') or ''
    return bool(re.search(soll, x, re.I)) and not re.search(NIE + ('|' + nicht if nicht else ''), x, re.I), satz, wer, x


async def main():
    url = (sys.argv + ['http://127.0.0.1:18080'])[1] if len(sys.argv) > 1 else 'http://127.0.0.1:18080'
    s = asyncio.Semaphore(int(sys.argv[2]) if len(sys.argv) > 2 else 1)
    r = await asyncio.gather(*(einer(url, f, s) for f in F))
    print(f'{sum(x[0] for x in r)}/{len(r)} natuerliche Antworten')
    for ok, satz, wer, x in r:
        print('ok ' if ok else 'XX ', f'[{wer}] {satz} -> {x[:170]}')
asyncio.run(main())
