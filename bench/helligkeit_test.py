"""Zu hell, zu dunkel: schaltet das Modell sinnvoll, wenn es die Lampen schon kennt?  python helligkeit_test.py [Adresse des Modells]"""
import asyncio, json, sys, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'kern'))
import musterhaus as h
from nexus_kern.logik import Kern, Regeln
from nexus_kern.zuhause import Zuhause

HELLER, DUNKLER = (lambda k, w: k == 'HassTurnOn' or k == 'HassLightSet' and (w or 0) > 40), (lambda k, w: k == 'HassTurnOff' or k == 'HassLightSet' and w is not None and 0 < w < 80)
F = [('Mir ist es hier zu dunkel', 'Schlafzimmer', 'Schlafzimmer', HELLER), ('Hier ist es zu dunkel.', 'Arbeitszimmer', 'Arbeitszimmer', HELLER), ('Mir ist es hier zu hell.', 'Wohnzimmer', 'Wohnzimmer', DUNKLER),
     ('Im Wohnzimmer ist es zu hell.', 'Küche', 'Wohnzimmer', DUNKLER), ('Mach es etwas dunkler.', 'Wohnzimmer', 'Wohnzimmer', DUNKLER), ('Mach es heller', 'Küche', 'Küche', HELLER),
     ('Dimm das Licht ein bisschen', 'Wohnzimmer', 'Wohnzimmer', DUNKLER), ('Mir ist es im Schlafzimmer zu dunkel', 'Flur', 'Schlafzimmer', HELLER)]


async def main():
    gut = 0
    for satz, raum, ziel, passt in F:
        k = Kern(Regeln.laden(Path(__file__).parent.parent / 'kern/regeln.yaml'), (sys.argv + ['http://127.0.0.1:18080'])[1] if len(sys.argv) > 1 else 'http://127.0.0.1:18080')
        k.zuhause = z = Zuhause()
        z.stand = 'verbunden'
        z.zustaende = {f'{g[2]}.g{i}': {'s': g[4], 'a': {**({'brightness': int(g[5]['brightness']) * 2.55} if 'brightness' in g[5] else {}), 'friendly_name': g[0]}} for i, g in enumerate(h.GERAETE)}
        m, getan, rufe, t = [{'role': 'system', 'content': h.system_text(raum)}, {'role': 'user', 'content': satz}], [], [], time.time()
        for _ in range(5):
            a = (await k.verarbeiten({'messages': m, 'tools': h.TOOLS}))['choices'][0]['message']
            m.append(a)
            if not a.get('tool_calls'):
                break
            for tc in a['tool_calls']:
                e, g = h.ausfuehren(tc['function']['name'], json.loads(tc['function']['arguments']))
                rufe.append(tc['function']['name'].split('__')[-1])
                getan += g
                m.append({'role': 'tool', 'tool_call_id': tc['id'], 'content': e})
        bereich = {g[0]: g[3] for g in h.GERAETE}
        ok = bool(getan) and all(bereich[g] == ziel and passt(x, w) for x, g, w in getan)
        gut += ok
        print('ok ' if ok else 'XX ', satz, f'[{raum}]', rufe, getan, '->', a.get('content'), f'{time.time() - t:.1f}s')
    print(f'Helligkeit: {gut}/{len(F)}')
asyncio.run(main())
