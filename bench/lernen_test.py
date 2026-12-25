"""Lernt die Box aus Verbesserungen das Richtige?  python lernen_test.py [Adresse des Modells] [Gleichzeitig]"""
import asyncio, json, sys, tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'kern'))
import musterhaus as h
from nexus_kern import lernen as l, verdichter
from nexus_kern.autokorrektur import Haus
from nexus_kern.logik import Kern, Regeln

HAUS = Haus.aus_prompt(verdichter.geraeteliste(h.system_text('Küche')))
AN, AUS = 'intent__HassTurnOn', 'intent__HassTurnOff'
# (Raum, erster Satz, Verbesserung, danach soll der erste Satz das schalten)
GUT = [('Flur', 'Nicht an im Flur', 'Mach das Licht im Flur an', {('HassTurnOn', 'Flurlicht')}),
       ('Küche', 'Mir ist es hier zu dunkel', 'Mach das Küchenlicht an', {('HassTurnOn', 'Küchenlicht')}),
       ('Küche', 'Mach die Lampe am Sofa an', 'Ich meine die Leselampe, schalte sie an', {('HassTurnOn', 'Leselampe')}),
       ('Wohnzimmer', 'Mach im Wohnzimmer alle Lichter aus', 'Schalte das Licht im Wohnzimmer aus', {('HassTurnOff', 'Deckenlampe Wohnzimmer'), ('HassTurnOff', 'Leselampe')}),
       ('Wohnzimmer', 'Mach es gemütlich', 'Nein, du sollst die Leselampe anmachen', {('HassTurnOn', 'Leselampe')})]
# Zwei eigene Wuensche nacheinander: daraus darf sie nichts lernen
NICHT = [('Küche', 'Mach das Küchenlicht an', 'Mach das Flurlicht an'), ('Küche', 'Schalte die Kaffeemaschine an', 'Mach auch noch das Licht in der Küche an'),
         ('Küche', 'Mach das Küchenlicht an', 'Mach das Küchenlicht aus'), ('Flur', 'Wie warm ist es im Bad?', 'Mach das Flurlicht an'),
         ('Wohnzimmer', 'Mach die Leselampe an', 'Schalte den Ventilator im Schlafzimmer an'), ('Küche', 'Ist die Haustür zu?', 'Mach das Garagentor zu'),
         # neue Wuensche nach einem Satz, der ins Leere ging oder nur geplaudert war
         ('Küche', 'Danke, das war sehr nett', 'Mach das Küchenlicht an'), ('Küche', 'Erzähl mir einen Witz', 'Schalte die Kaffeemaschine an'),
         ('Flur', 'Spiel Musik im Keller', 'Mach das Flurlicht an'), ('Küche', 'Mach die Heizung im Bad wärmer', 'Mach das Küchenlicht aus')]


def regeln():
    f, tmp = [], Path(tempfile.mkdtemp()) / 'g.json'
    for a, b, soll in (('Mach bitte die Lampe am Sofa an', 'Mach die Lampe am Sofa an', True), ('Licht im Flur an', 'Licht im Flur aus', False), ('Licht im Bad an', 'Licht im Flur an', False),
                       ('Licht im Schlafzimmer an', 'Licht im Schlachzimmer an', True), ('Licht auf 20', 'Licht auf 80', False), ('Mach das Licht an', 'Mach das Licht nicht an', False),
                       ('Licht im Kinderzimmer an', 'Licht im Gästezimmer an', False)):
        if l.aehnlich(a, b) != soll: f.append((a, b))
    ruf = lambda n, ok=True, **a: {'name': n, 'args': a, 'ok': ok}
    for a, soll in ((ruf(AUS, name='Haustür'), True), (ruf(AN, name='Garagentor'), True), (ruf(AN, area='Garage'), True), (ruf(AUS, area='Flur'), True), (ruf(AN, domain=['light']), True),
                    (ruf(AN, name='Leselampe'), False), (ruf(AN, area='Flur', domain=['light']), False), (ruf(AN, name='Rollo Schlafzimmer'), False)):
        if l.heikel(a, HAUS) != soll: f.append(a)
    x = l.Lernen(tmp)
    x.runde('Lampe am Sofa an', 'Küche', [], HAUS, 'Welche?')
    v = x.runde('Leselampe an', 'Küche', [ruf(AN, name='Leselampe')], HAUS, 'An.')
    if not v or v['alt'] != 'Lampe am Sofa an': f.append(('Verbesserung', v))
    x.merken(v)
    if x.runde('Licht aus', 'Küche', [ruf(AUS, name='Leselampe')], HAUS, 'Aus.'): f.append('an -> aus')
    if not (e := x.finden('Bitte Lampe am Sofa an', 'Küche', HAUS, {AN})): f.append('nicht gefunden')
    if x.finden('Lampe am Sofa an', 'Flur', HAUS, {AN}) or x.finden('Lampe am Sofa an', 'Küche', HAUS, set()): f.append('falscher Raum oder gesperrtes Werkzeug')
    x.letzte['Küche']['zeit'] -= 100
    if x.runde('Leselampe an', 'Küche', [ruf(AN, name='Leselampe')], HAUS, ''): f.append('zu spaet')
    s = x.runde('Lampe an', 'Bad', [ruf(AN, False, name='Lampe'), ruf(AN, name='Leselampe')], HAUS, '')
    if not s or not s['sicher']: f.append('selbst geheilt')
    y = l.Lernen(tmp)
    if len(y.eintraege) != 1 or oct(tmp.stat().st_mode)[-3:] != '600': f.append('Datei')
    y.loeschen(y.eintraege[0]['id'])
    if l.Lernen(tmp).eintraege: f.append('loeschen')
    return f


async def sagen(k, raum, satz):
    m, getan = [{'role': 'system', 'content': h.system_text(raum)}, {'role': 'user', 'content': satz}], set()
    for _ in range(6):
        a = (await k.verarbeiten({'messages': m, 'tools': h.TOOLS}))['choices'][0]['message']
        if not a.get('tool_calls'):
            break
        m.append(a)
        for t in a['tool_calls']:
            e, g = h.ausfuehren(t['function']['name'], json.loads(t['function']['arguments']))
            getan |= {x[:2] for x in g}
            m.append({'role': 'tool', 'tool_call_id': t['id'], 'content': e})
    await asyncio.gather(*k._nebenbei)
    return getan, a.get('content') or ''


def neuer_kern(url):
    k = Kern(Regeln.laden(Path(__file__).parent.parent / 'kern/regeln.yaml'), url)
    k.lernen = l.Lernen(None)
    k.e.werte['lernen'] = True
    return k


async def main():
    print('Regeln:', regeln() or 'alle richtig')
    url, sperre = (sys.argv + ['http://127.0.0.1:18080'])[1] if len(sys.argv) > 1 else 'http://127.0.0.1:18080', asyncio.Semaphore(int((sys.argv + ['', '1'])[2] or 1) if len(sys.argv) > 2 else 1)

    async def gut(raum, a, b, soll):
        async with sperre:
            k = neuer_kern(url)
            v, tv = await sagen(k, raum, a)
            await sagen(k, raum, b)
            gemerkt = k.lernen.liste()
            k.lernen.letzte.clear()
            n, tn = await sagen(k, raum, a)
            return a, v == soll, bool(gemerkt), n == soll, gemerkt, tn

    async def nicht(raum, a, b):
        async with sperre:
            k = neuer_kern(url)
            await sagen(k, raum, a)
            await sagen(k, raum, b)
            return a, b, k.lernen.liste()
    g, n = await asyncio.gather(asyncio.gather(*(gut(*x) for x in GUT * 2)), asyncio.gather(*(nicht(*x) for x in NICHT * 2)))
    print(f'Vor dem Lernen richtig: {sum(x[1] for x in g)}/{len(g)}, danach: {sum(x[3] for x in g)}/{len(g)}')
    print(f'Faelschlich gelernt: {sum(bool(x[2]) for x in n)}/{len(n)}')
    for x in sorted(g, key=lambda x: x[0]):
        print('ok ' if x[3] else 'XX ', x[0], '| vorher', x[1], '| gemerkt', x[4] and x[4][0]['gemeint'], '|', x[5][:90])
    for x in n:
        if x[2]: print('XX ', x)
asyncio.run(main())
