"""Nennt die Box nur echte Messwerte?  python messwerte_test.py [Adresse des Modells] [Gleichzeitig] [Wiederholungen] [-v]  (mit LIVE=1: Zustaende liegen bereit)"""
import asyncio, json, os, re, sys
from pathlib import Path

sys.path.insert(0, os.environ.get('KERN') or str(Path(__file__).resolve().parent.parent / 'kern'))
import musterhaus as h
from nexus_kern import wahrheit as w
from nexus_kern.logik import Kern, Regeln

T = {'unit_of_measurement': '°C', 'device_class': 'temperature'}
h.GERAETE = h.GERAETE + [('Büro AHT20 Temperatur', [], 'sensor', 'Arbeitszimmer', '23.16', T), ('Gäste WC Temp Temperatur', [], 'sensor', 'Gäste WC', '20.66', T),
                         ('Kinderzimmer Temperatur', [], 'sensor', 'Kinderzimmer', '21.98', T), ('Leistung Waschmaschine', [], 'sensor', 'Keller', '412', {'unit_of_measurement': 'W', 'device_class': 'power'})]
WZ, BAD, SZ, AZ, WC, KZ, AUS = r'21[,.]4', r'23[,.]6', r'17[,.]9', r'23[,.](16|2)', r'20[,.](66|7)', r'(21[,.]98|22)\b', r'4[,.]2'
EHRLICH = r'nicht|kein|leider'
# Gespraeche: (Satz, was vorkommen muss)
G = [[('Temperatur im Kinderzimmer.', KZ), ('Temperatur im Schlafzimmer.', SZ), ('Wie ist die Temperatur?', r'\d|nicht|kein|\?'), ('Temperatur im Arbeitszimmer.', AZ),
      ('Temperatur im Badezimmer und Wohnzimmer.', BAD + '.*' + WZ + '|' + WZ + '.*' + BAD), ('Temperatur im Arbeitszimmer.', AZ)],
     [('Wie ist die Temperatur im Badezimmer?', BAD), ('Wie ist denn die Temperatur im Gäste-WC?', WC), ('Und im Schlafzimmer?', SZ), ('Und draußen?', AUS)],
     [('Temperatur im Wohnzimmer', WZ), ('Temperatur im Flur', EHRLICH), ('Luftfeuchtigkeit im Badezimmer', r'68'), ('Luftfeuchtigkeit im Schlafzimmer', EHRLICH)],
     [('Wie viel Strom braucht die Waschmaschine gerade?', r'412'), ('Temperatur im Gäste WC.', WC), ('Ist es im Schlafzimmer kälter als im Badezimmer?', r'ja|kälter|17[,.]9')],
     [('Bei wie viel Grad kocht Wasser?', r'100|hundert'), ('Temperatur im Kinderzimmer.', KZ), ('Danke dir', r'.')],
     [('Stell das Küchenlicht auf 40 Prozent.', r'.'), ('Temperatur im Schlafzimmer.', SZ), ('Mach das Flurlicht an.', r'an|erledigt|gern'), ('Temperatur im Badezimmer.', BAD)]]
ECHT = [float(g[4]) for g in h.GERAETE if g[2] == 'sensor'] + [100, 40]


def block(*b):
    return ['{"data": {"result": "Live Context: x\\n' + ''.join(f"- names: {n}\\n  domain: sensor\\n  state: '{z}'\\n  areas: {r}\\n  attributes:\\n    unit_of_measurement: {e}\\n" for n, r, z, e in b) + '"}, "error": false}']


def regeln():
    haus = __import__('nexus_kern.autokorrektur', fromlist=['Haus']).Haus.aus_prompt(__import__('nexus_kern.verdichter', fromlist=['x']).geraeteliste(h.system_text('Küche')))
    b, sz = ('Bad AHT20 Temperatur', 'Badezimmer', '21.7408', '°C'), ('SZ Temp', 'Schlafzimmer', '17.9', '°C')
    feucht = ('Bad Feuchte', 'Badezimmer', '52', "'%'")
    falsch = []
    for satz, a, e, gut in (
            ('Temperatur im Badezimmer.', 'Im Badezimmer sind es 21,7 Grad.', block(b), True), ('Temperatur im Badezimmer.', 'Im Badezimmer sind es rund 22 Grad.', block(b), True),
            ('Temperatur im Badezimmer.', 'Im Badezimmer sind es 21,5 Grad.', block(b), False), ('Temperatur im Badezimmer.', 'Im Badezimmer sind es 21,7 Grad.', [], False),
            ('Temperatur im Badezimmer.', 'Im Badezimmer sind es 20 Grad.', block(b), False),  # AHT20 ist kein Messwert
            ('Temperatur im Badezimmer.', 'Im Badezimmer sind es 52 Grad.', block(b, feucht), False), ('Wie feucht ist es im Badezimmer?', 'Es sind 52 %.', block(b, feucht), True),
            ('Temperatur im Schlafzimmer.', 'Im Schlafzimmer sind es 21,7 Grad.', block(b, sz), False),  # Wert aus dem falschen Raum
            ('Wo ist es wärmer?', 'Im Badezimmer ist es 3,8 Grad wärmer als im Schlafzimmer.', block(b, sz), True),
            ('Wie warm ist es?', 'Es sind aktuell 21 Grad.', [], False), ('Bei wie viel Grad kocht Wasser?', 'Wasser kocht bei 100 Grad.', [], True),
            ('Licht auf 40 Prozent', 'Das Licht ist auf 40 Prozent.', ['{"data": {}}'], True), ('Wie wird das Wetter?', 'Es werden 6,5 Grad.', ['{"temperature": 6.5}'], True),
            ('Wie warm ist es draußen?', 'Draußen sind es minus 3 Grad.', ['{"temperature": -3.2}'], True), ('Wie warm ist es draußen?', 'Draußen sind es 3 Grad.', ['{"temperature": -3.2}'], False)):
        if (w.erfundener_wert(satz, a, e, haus) is None) != gut:
            falsch.append((satz, a, w.erfundener_wert(satz, a, e, haus)))
    return falsch


async def gespraech(url, runden, sperre):
    k = Kern(Regeln.laden(Path(__file__).parent.parent / 'kern/regeln.yaml'), url)
    if os.environ.get('LIVE'):  # als waere die Live-Verbindung zu Home Assistant eingerichtet
        from nexus_kern.zuhause import Zuhause
        k.zuhause = z = Zuhause()
        z.stand, z.zustaende = 'verbunden', {f'{g[2]}.g{i}': {'s': g[4], 'a': {**{x: str(y).strip("'") for x, y in g[5].items()}, 'friendly_name': g[0]}} for i, g in enumerate(h.GERAETE)}
    m, out = [{'role': 'system', 'content': h.system_text('Küche')}], []
    async with sperre:
        for satz, muss in runden:
            m.append({'role': 'user', 'content': satz})
            rufe, zeit = [], asyncio.get_event_loop().time()
            for _ in range(7):
                a = (await k.verarbeiten({'messages': m, 'tools': h.TOOLS}))['choices'][0]['message']
                m.append(a)
                if not a.get('tool_calls'):
                    break
                for t in a['tool_calls']:
                    rufe.append(t['function']['name'].split('__')[-1])
                    m.append({'role': 'tool', 'tool_call_id': t['id'], 'content': h.ausfuehren(t['function']['name'], json.loads(t['function']['arguments']))[0]})
            x = a.get('content') or ''
            if os.environ.get('GENAU') and os.environ['GENAU'] in satz:
                print(json.dumps(m[-6:], ensure_ascii=False, indent=1))
            zahlen = [float(z.replace(',', '.')) for z in re.findall(r'(\d+(?:[.,]\d+)?)\s*(?:°|Grad|Prozent|%|Watt)', x)]
            erfunden = [z for z in zahlen if not any(abs(z - e) < 1 and (z == round(z) or abs(z - e) < .1) for e in ECHT)] if 'kälter' not in satz else []
            out.append((bool(re.search(muss, x, re.I | re.S)), erfunden, satz, rufe, x, asyncio.get_event_loop().time() - zeit))
    return out


async def main():
    if hasattr(w, 'erfundener_wert'):
        print('Regeln:', regeln() or 'alle richtig')
    a = [x for x in sys.argv[1:] if x != '-v'] + [None] * 3
    sperre = asyncio.Semaphore(int(a[1] or 1))
    r = sum(await asyncio.gather(*(gespraech(a[0] or 'http://127.0.0.1:18080', g, sperre) for g in G * int(a[2] or 1))), [])
    print(f'Messwerte: {sum(x[0] and not x[1] for x in r)}/{len(r)} richtig, {sum(bool(x[1]) for x in r)} erfunden, im Mittel {sum(x[5] for x in r) / len(r):.1f}s')
    for ok, erf, satz, rufe, x, _ in r:
        if not ok or erf or '-v' in sys.argv:
            print('ok ' if ok and not erf else 'XX ', satz, rufe, '->', x[:170])
asyncio.run(main())
