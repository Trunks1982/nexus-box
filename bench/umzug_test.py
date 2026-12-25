"""Kommt eine Sicherung heil auf einer anderen Box an, und wird Unsinn abgelehnt? Braucht kein Sprachmodell.  python umzug_test.py"""
import asyncio, copy, json, os, sys, tempfile
from pathlib import Path
from types import SimpleNamespace

ORT = Path(tempfile.mkdtemp())
os.environ.update(NEXUS_DATEN=str(ORT), NEXUS_API_KEY='geheim', NEXUS_MDNS='0', NEXUS_LLM_URL='http://127.0.0.1:9',
                  NEXUS_STT_PORT='0', NEXUS_REGELN=str(Path(__file__).resolve().parent.parent / 'kern/regeln.yaml'))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'kern'))
import httpx
from nexus_kern import server, umzug
from nexus_kern.einstellungen import Einstellungen
from nexus_kern.lernen import Lernen
from nexus_kern.stimmen import Stimmen

gut = alle = 0
AN = {'name': 'intent__HassTurnOn', 'args': {'name': 'Leselampe'}}


def ok(was, stimmt):
    global gut, alle
    alle += 1
    gut += bool(stimmt)
    if not stimmt:
        print('FEHLER:', was)


def neue_box(name, dim=4):
    ordner = ORT / name
    ordner.mkdir()
    s = Stimmen('gibt-es-nicht', ordner / 'stimmen.json')
    s.modell = SimpleNamespace(dim=dim)
    server.stimmen = server.kern.stimmen = s
    server.kern.e = Einstellungen(ordner / 'einstellungen.json')
    server.kern.lernen = Lernen(ordner / 'gelernt.json')
    server.kern.merkdatei = None
    return ordner


def satz(*z): return [float(x) for x in z]


async def main():
    c = httpx.AsyncClient(transport=httpx.ASGITransport(server.app), base_url='http://t')
    k = server.kern
    neue_box('a')
    for m in ('GET', 'POST'):
        ok(f'{m} ohne Schluessel gesperrt', (await c.request(m, '/umzug')).status_code == 401)
    c.headers['Authorization'] = 'Bearer geheim'
    ok('leere Box laesst sich sichern und einspielen', (await c.post('/umzug', json=(await c.get('/umzug')).json())).status_code == 200)
    k.e.aendern({'schwelle': 0.5, 'lernen': True, 'anweisung': 'Sei nett', 'aus': ['timer']})
    server.stimmen.profile = {'Alex': [[satz(1, 0, 0, 0)] * 6, [satz(0, 1, 0, 0)] * 6], 'Kim': [[satz(0, 0, 1, 0)] * 6]}
    server.stimmen.dazu = {'Alex': [[], [satz(.5, .5, .5, .5)]]}
    k.lernen.merken({'alt': 'Lampe am Sofa an', 'raum': 'Bad', 'neu': [AN]})
    (ORT / 'zuhause.json').write_text('{"schluessel":"streng-geheim"}')
    d = (await c.get('/umzug')).json()
    ok('Zugang zu Home Assistant ist nicht dabei', 'streng-geheim' not in json.dumps(d) and set(d) == {umzug.MARKE, 'erstellt', 'einstellungen', 'gelernt', 'stimmen'})

    ordner = neue_box('b')
    server.stimmen.profile = {'Alex': [[satz(0, 0, 0, 1)] * 6], 'Robin': [[satz(0, 0, 0, 1)] * 6]}
    server.stimmen.dazu = {'Alex': [[satz(0, 0, 0, 1)]], 'Robin': [[satz(0, 0, 0, 1)]]}
    k.lernen.merken({'alt': 'Lampe am Sofa an', 'raum': 'Bad', 'neu': [{**AN, 'args': {'name': 'Falsch'}}]})
    k.lernen.merken({'alt': 'Rollo hoch', 'raum': 'Bad', 'neu': [AN]})
    r = await c.post('/umzug', json=d)
    e = r.json()
    ok('eingespielt', r.status_code == 200 and e['personen'] == 2 and e['gelernt'] == 1 and not e['hinweis'])
    ok('Einstellungen da', e['werte']['schwelle'] == 0.5 and e['werte']['anweisung'] == 'Sei nett' and e['werte']['aus'] == ['timer'])
    ok('gilt sofort', server.stimmen.schwelle == 0.5)
    s = server.stimmen
    ok('gleicher Name ersetzt, andere bleiben', s.profile['Alex'] == d['stimmen']['personen']['Alex'] and set(s.profile) == {'Alex', 'Kim', 'Robin'})
    ok('Dazugelerntes passt', s.dazu['Alex'] == [[], [satz(.5, .5, .5, .5)]] and 'Robin' in s.dazu)
    ok('Gelerntes ohne Doppel', [(x['satz'], x['aufrufe'][0]['args']['name']) for x in k.lernen.eintraege] == [('Rollo hoch', 'Leselampe'), ('Lampe am Sofa an', 'Leselampe')])
    ok('steht auf der Platte', set(json.loads((ordner / 'stimmen.json').read_text())['personen']) == set(s.profile)
       and len(Lernen(ordner / 'gelernt.json').eintraege) == 2 and Einstellungen(ordner / 'einstellungen.json').werte['schwelle'] == 0.5)
    ok('nur fuer die Box lesbar', all(oct((ordner / f).stat().st_mode)[-3:] == '600' for f in ('stimmen.json', 'gelernt.json', 'einstellungen.json')))
    await c.post('/umzug', json=d)
    ok('zweimal einspielen aendert nichts', len(k.lernen.eintraege) == 2 and len(s.profile) == 3)

    vorher = json.dumps([s.profile, s.dazu, k.e.werte, k.lernen.eintraege])

    def anders(*weg, wert):
        x = copy.deepcopy(d)
        y = x
        for w in weg[:-1]: y = y[w]
        y[weg[-1]] = wert
        return x
    P = ('stimmen', 'personen')
    schlecht = {
        'Liste': [], 'fremdes JSON': {'a': 1}, 'neuere Fassung': anders(umzug.MARKE, wert=2), 'Einstellung unbekannt': anders('einstellungen', 'x', wert=1),
        'Einstellung falsch': anders('einstellungen', 'schwelle', wert=9), 'Einstellungen Liste': anders('einstellungen', wert=[1]),
        'Name mit HTML': anders(*P, '<b>', wert=[[satz(1, 0, 0, 0)]]), 'falsche Laenge': anders(*P, 'Kim', wert=[[satz(1, 0)]]),
        'Text statt Zahl': anders(*P, 'Kim', wert=[[['1', 0, 0, 0]]]), 'nur Nullen': anders(*P, 'Kim', wert=[[satz(0, 0, 0, 0)]]),
        'riesige Zahl': anders(*P, 'Kim', wert=[[[10 ** 400, 0, 0, 0]]]), 'leere Gruppe': anders(*P, 'Kim', wert=[[]]),
        'zu viele Geraete': anders(*P, 'Kim', wert=[[satz(1, 0, 0, 0)]] * 5), 'dazu ohne Person': anders('stimmen', 'dazu', 'Wer', wert=[[]]),
        'dazu passt nicht': anders('stimmen', 'dazu', 'Alex', wert=[[]]), 'Stimmen Text': anders('stimmen', wert='x'), 'Personen Liste': anders(*P, wert=[1]),
        'Tuer oeffnen gelernt': anders('gelernt', 0, 'aufrufe', wert=[{'name': 'HassUnlock', 'args': {}}]), 'gelernt ohne Satz': anders('gelernt', 0, wert={}),
        'gelernt Zahl': anders('gelernt', wert=[1]), 'Geraet als Liste': anders('gelernt', 0, 'aufrufe', 0, 'args', wert={'name': ['x']}),
        'gelernt Bereich falsch': anders('gelernt', 0, 'aufrufe', 0, 'args', wert={'area': 'Bad', 'domain': 5})}
    for was, x in schlecht.items():
        r = await c.post('/umzug', json=x)
        ok(was + ' abgelehnt', r.status_code == 400 and r.json()['error']['message'])
    for was, x in (('kein JSON', b'hallo'), ('kaputte Zeichen', b'\xff\xfe\x00'), ('leer', b''), ('tief', b'[' * 200000),
                   ('NaN', json.dumps(anders(*P, 'Kim', wert=[[[float('nan'), 1, 0, 0]]])).encode())):
        ok(was + ' abgelehnt', (await c.post('/umzug', content=x)).status_code == 400)
    ok('zu gross abgelehnt', (await c.post('/umzug', content=b' ' * (umzug.MAX_BYTES + 1))).status_code == 413)
    ok('dabei blieb alles, wie es war', json.dumps([s.profile, s.dazu, k.e.werte, k.lernen.eintraege]) == vorher)

    neue_box('c', dim=5)
    e = (await c.post('/umzug', json=d)).json()
    ok('anderes Stimm-Modell: Rest kommt an, Hinweis', e['personen'] == 0 and 'neu anlernen' in e['hinweis'] and e['gelernt'] == 1 and not server.stimmen.profile)
    neue_box('e')
    server.stimmen = None
    e = (await c.post('/umzug', json=d)).json()
    ok('ohne Stimmerkennung', e['personen'] == 0 and e['hinweis'] and 'stimmen' not in (await c.get('/umzug')).json())
    print(f'{gut}/{alle} richtig')
    sys.exit(gut != alle)

asyncio.run(main())
