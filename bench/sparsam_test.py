"""Regeln fuer Rechner ohne Grafikkarte: Wirken sie, und bleibt mit Grafikkarte alles beim Alten? Ohne Sprachmodell.  python sparsam_test.py"""
import asyncio, json, os, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'kern'))
import httpx
import musterhaus as h
import nexus_kern
from nexus_kern import sparsam as s, verdichter
from nexus_kern.autokorrektur import Haus
from nexus_kern.logik import Kern, Regeln

gut = alle = 0
WURZEL = Path(__file__).resolve().parent.parent


def ok(was, stimmt):
    global gut, alle
    alle += 1
    gut += bool(stimmt)
    if not stimmt:
        print('FEHLER:', was)


def haus(raum='Küche', allein=True):
    x = Haus.aus_prompt(verdichter.geraeteliste(h.system_text(raum))); x.raum = raum; x.allein = allein
    return x


async def main():
    # nur die Wahl "Prozessor" schaltet die Regeln ein
    for karte, soll in (('prozessor', '1'), ('amd', '0'), ('amdcpu', '0'), ('nvidia', '0'), ('nvidia570', '0'), ('nvidiacpu', '0'), (None, '0')):
        d = Path(tempfile.mkdtemp())
        if karte: (d / 'hardware.json').write_text(json.dumps({'karte': karte}))
        e = {'KERN_PORT': '1', 'NEXUS_DATEN': str(d)}
        nexus_kern.umgebung(e)
        ok(f'Schalter bei {karte}', e['NEXUS_PROZESSOR'] == soll)
    ok('ab Werk aus', Kern(Regeln.laden(WURZEL / 'kern/regeln.yaml'), 'http://x').sparsam is False)

    for satz, soll in (('Licht aus', 'HassTurnOff'), ('Schalte das Licht wieder an', 'HassTurnOn'), ('Ist das Licht aus?', None), ('Mach das Licht nicht aus', None),
                       ('Flurlicht an und Badlicht aus', None), ('Wie warm ist es', None)):
        ok('Richtung: ' + satz, s.richtung(satz) == soll)
    H = haus()
    ok('je Teilsatz', s.richtung_fuer({'name': 'Badlicht'}, 'Flurlicht an und Badlicht aus', H) == 'HassTurnOff' and s.richtung_fuer({'name': 'Flurlicht'}, 'Flurlicht an und Badlicht aus', H) == 'HassTurnOn')
    ok('Teilsatz fuer die Gegenprobe', s.teilsatz({'name': 'Garagentor'}, 'Mach das Garagentor zu und das Flurlicht aus', H) == 'Mach das Garagentor zu' and s.teilsatz({'name': 'Garagentor'}, 'Mach das Garagentor zu', H) == 'Mach das Garagentor zu')
    k = Kern(Regeln.laden(WURZEL / 'kern/regeln.yaml'), 'http://x'); k.sparsam = True
    tor = [{'function': {'name': 'intent__HassTurnOn', 'arguments': '{"name": "Garagentor", "domain": ["cover"]}'}}]
    ok('Garagentor zu geht nie auf', [t['function']['name'] for t in k.waechter(tor, 'Mach das Garagentor zu und das Flurlicht aus', {'intent__HassTurnOn', 'intent__HassTurnOff'}, [], {}, H)] == ['intent__HassTurnOff'])
    ok('Tunwort gilt', s.werkzeug('HassTurnOn', {'name': 'Badlicht'}, 'Schalte das Badlicht wieder aus', H, True) == 'HassTurnOff')
    ok('schalten statt nachsehen', s.werkzeug('GetLiveContext', {'area': 'Flur', 'domain': ['light']}, 'Licht im Flur aus', H, False) == 'HassTurnOff')
    ok('Frage bleibt Frage', s.werkzeug('GetLiveContext', {'area': 'Flur', 'domain': ['light']}, 'Ist das Licht im Flur aus?', H, False) == 'GetLiveContext')
    ok('Schloss und Tor nie umdrehen', s.werkzeug('HassTurnOn', {'name': 'Haustür'}, 'Haustür aus', H, False) == 'HassTurnOn' and s.werkzeug('GetLiveContext', {'name': 'Garagentor'}, 'Garagentor aus', H, False) == 'GetLiveContext')
    ok('Stockwerk erfunden', s.angaben({'area': 'Flur', 'floor': 'Erstgeschoss', 'domain': ['light']}, 'Licht im Flur aus', H) == {'area': 'Flur', 'domain': ['light']})
    ok('Stockwerk genannt', 'floor' in s.angaben({'floor': 'Obergeschoss', 'domain': ['light']}, 'Licht im Obergeschoss aus', H))
    ok('Name genuegt, Wert bleibt', s.angaben({'name': 'Badlicht', 'area': 'Flur', 'floor': 'x', 'domain': ['light'], 'brightness': 5}, 'x', H) == {'name': 'Badlicht', 'brightness': 5})
    ok('hier gesprochen', s.richten('HassTurnOff', {'name': 'Küchenlicht'}, 'Schalte das Licht aus', haus('Badezimmer')) == {'area': 'Badezimmer', 'domain': ['light']})
    ok('im Gespraech gilt der Bezug', s.richten('HassTurnOff', {'name': 'Küchenlicht'}, 'Schalte das Licht aus', haus('Badezimmer', False)) == {'name': 'Küchenlicht'})
    WZ, WL = 'Mach im Wohnzimmer alle Lichter aus', {'area': 'Wohnzimmer', 'domain': ['light']}
    ok('falscher Raum bei Lampen', s.raum_pruefen('HassTurnOff', {'name': 'Küchenlicht'}, WZ, H) == WL and s.raum_pruefen('HassTurnOff', {'area': 'Küche', 'domain': ['light']}, WZ, H) == WL)
    ok('richtiger Raum bleibt', s.raum_pruefen('HassTurnOff', {'name': 'Leselampe'}, WZ, H) == {'name': 'Leselampe'} and s.raum_pruefen('HassTurnOff', {'name': 'Küchenlicht'}, 'Küchenlicht und das Licht im Wohnzimmer aus', H) == {'name': 'Küchenlicht'})
    for a in ({'name': 'Küchenlampe', 'domain': ['light']}, {'area': 'Küche', 'domain': ['light']}, {'area': 'Küche', 'domain': ['light'], 'floor': 'Erdgeschoss'}, {'name': 'Küchenlicht', 'area': 'Küche'}, {'name': 'Licht in der Küche'}):
        r = k.waechter([{'function': {'name': 'intent__HassTurnOff', 'arguments': json.dumps(a)}}], WZ, {'intent__HassTurnOn', 'intent__HassTurnOff'}, [], {}, H)
        ok(f'nie die Kueche: {a}', all('Küche' not in t['function']['arguments'] for t in r))
    ok('unbekanntes Geraet bleibt unbekannt', s.richten('HassTurnOff', {'name': 'Stehlampe'}, 'Schalte die Stehlampe aus', H) == {'name': 'Stehlampe'})
    ok('Helligkeit', s.helligkeit('HassSetPosition', {'name': 'Bürolampe', 'position': 30}, H) == {'name': 'Bürolampe', 'brightness': 30} and s.helligkeit('HassSetPosition', {'name': 'Rollo Wohnzimmer', 'position': 30}, H) is None)

    # ganzer Ablauf: dieselben Antworten des Modells, einmal mit und einmal ohne die Regeln
    async def ablauf(an):
        k = Kern(Regeln.laden(WURZEL / 'kern/regeln.yaml'), 'http://x'); k.sparsam = an
        gesendet = []
        def ruf(werkzeug, **a): return {'content': None, 'tool_calls': [{'id': f'c{len(gesendet)}', 'type': 'function', 'function': {'name': 'intent__' + werkzeug, 'arguments': json.dumps(a)}}]}
        folge = [lambda: ruf('HassTurnOff', name='Badlicht', area='Badezimmer', floor='Erstgeschoss', domain=['light']), lambda: ruf('HassTurnOff', name='Badlicht'), lambda: ruf('HassTurnOn', name='Badlicht'), lambda: {'content': 'Fertig.'}]
        class M:
            async def post(self, url, json=None):
                gesendet.append(json)
                return httpx.Response(200, json={'choices': [{'message': (folge.pop(0) if folge else (lambda: {'content': 'Fertig.'}))()}]}, request=httpx.Request('POST', url))
        k.http = M()
        m, getan = [{'role': 'system', 'content': h.system_text('Badezimmer')}, {'role': 'user', 'content': 'Schalte das Badlicht wieder aus'}], []
        for _ in range(6):
            a = (await k.verarbeiten({'messages': m, 'tools': h.TOOLS}))['choices'][0]['message']
            if not a.get('tool_calls'): break
            m.append(a)
            for t in a['tool_calls']:
                e, g = h.ausfuehren(t['function']['name'], json.loads(t['function']['arguments'])); getan += [x[0] for x in g]
                m.append({'role': 'tool', 'tool_call_id': t['id'], 'content': e})
        return getan, len(gesendet), a.get('content')
    ok('Prozessor: einmal schalten, sofort bestaetigen', await ablauf(True) == (['HassTurnOff'], 1, 'Badlicht ist aus.'))
    mit_karte = await ablauf(False)
    ok('mit Grafikkarte unveraendert', mit_karte[0] == ['HassTurnOff', 'HassTurnOn'] and mit_karte[1] >= 4)
    print(f'Sparsam: {gut}/{alle} richtig')
    sys.exit(gut != alle)
asyncio.run(main())
