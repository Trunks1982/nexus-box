"""Regeln fuer Rechner ohne Grafikkarte: Wirken sie, und bleibt mit Grafikkarte alles beim Alten? Ohne Sprachmodell.  python sparsam_test.py"""
import asyncio, json, os, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'kern'))
import httpx
import musterhaus as h
import nexus_kern
from nexus_kern import direkt, sparsam as s, verdichter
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
    BZ = haus('Badezimmer', False)
    for BZ.zuletzt in ([], [{'name': 'Küchenlicht'}], [{'name': 'Badlicht'}]):  # der Raum des Sprachgeraets gilt auch mitten im Gespraech
        ok(f'hier trotz Gespraech {BZ.zuletzt}', direkt.plan('Licht aus.', BZ) == [('HassTurnOff', {'name': 'Badlicht'})] and s.richten('HassTurnOff', {'name': 'Küchenlicht'}, 'Schalte das Licht aus', BZ) == {'area': 'Badezimmer', 'domain': ['light']})
    BZ.zuletzt = [{'name': 'Küchenlicht'}]; ok('„es wieder“ meint die Lampe von eben', direkt.plan('Schalte es wieder aus', BZ) == [('HassTurnOff', {'name': 'Küchenlicht'})])
    ok('klein getippt und abgekuerzt', s.verstanden('temp küche', H) == 'Temperatur küche' and s.verstanden('Temp Temperatur', H) == 'Temp Temperatur')
    KU, V = haus('Küche', False), 'HassSetVolume'
    TV, HIER = {'name': 'Fernseher', 'area': 'Küche', 'volume_level': 70}, {'area': 'Küche', 'volume_level': 70}
    ok('Lautstaerke hier', s.richten(V, TV, 'Lautstärke auf 70 Prozent.', KU) == HIER and s.richten(V, {'area': 'Wohnzimmer', 'volume_level': 70}, 'Lautstärke auf 70', KU) == HIER)
    ok('Lautstaerke im genannten Raum', s.richten(V, TV, 'Lautstärke in der Küche auf 70', haus('Badezimmer')) == HIER)
    ok('genanntes Geraet bleibt', s.richten(V, TV, 'Fernseher auf 70', KU)['name'] == 'Fernseher' and s.richten(V, TV, 'TV im Wohnzimmer auf 70', KU)['name'] == 'Fernseher')
    ok('Raum ohne Lautsprecher bleibt', s.richten(V, TV, 'Lautstärke auf 70', haus('Badezimmer'))['name'] == 'Fernseher')
    WZ, WL = 'Mach im Wohnzimmer alle Lichter aus', {'area': 'Wohnzimmer', 'domain': ['light']}
    ok('falscher Raum bei Lampen', s.raum_pruefen('HassTurnOff', {'name': 'Küchenlicht'}, WZ, H) == WL and s.raum_pruefen('HassTurnOff', {'area': 'Küche', 'domain': ['light']}, WZ, H) == WL)
    ok('richtiger Raum bleibt', s.raum_pruefen('HassTurnOff', {'name': 'Leselampe'}, WZ, H) == {'name': 'Leselampe'} and s.raum_pruefen('HassTurnOff', {'name': 'Küchenlicht'}, 'Küchenlicht und das Licht im Wohnzimmer aus', H) == {'name': 'Küchenlicht'})
    for a in ({'name': 'Küchenlampe', 'domain': ['light']}, {'area': 'Küche', 'domain': ['light']}, {'area': 'Küche', 'domain': ['light'], 'floor': 'Erdgeschoss'}, {'name': 'Küchenlicht', 'area': 'Küche'}, {'name': 'Licht in der Küche'}):
        r = k.waechter([{'function': {'name': 'intent__HassTurnOff', 'arguments': json.dumps(a)}}], WZ, {'intent__HassTurnOn', 'intent__HassTurnOff'}, [], {}, H)
        ok(f'nie die Kueche: {a}', all('Küche' not in t['function']['arguments'] for t in r))
    ok('unbekanntes Geraet bleibt unbekannt', s.richten('HassTurnOff', {'name': 'Stehlampe'}, 'Schalte die Stehlampe aus', H) == {'name': 'Stehlampe'})
    ok('Helligkeit', s.helligkeit('HassSetPosition', {'name': 'Bürolampe', 'position': 30}, H) == {'name': 'Bürolampe', 'brightness': 30} and s.helligkeit('HassSetPosition', {'name': 'Rollo Wohnzimmer', 'position': 30}, H) is None)

    # Farbe, Helligkeit und Raum, die nicht im Satz stehen
    ok('erfundene Farbe weg', s.richten('HassLightSet', {'name': 'Badlicht', 'color': 'red'}, 'Schalte das Badlicht aus', H) == {'name': 'Badlicht'})
    ok('genannte Farbe bleibt', s.richten('HassLightSet', {'name': 'Badlicht', 'color': 'red'}, 'Mach Flurlicht und Badlicht rot', H)['color'] == 'red' and s.richten('HassLightSet', {'name': 'Badlicht', 'color': 'red'}, 'Mach das Badlicht rot an', H)['color'] == 'red')
    ok('genannte Helligkeit bleibt', s.richten('HassLightSet', {'name': 'Badlicht', 'brightness': 40}, 'Mach das Badlicht auf 40 Prozent an', H)['brightness'] == 40)
    ok('Raum als Name', s.richten('HassLightSet', {'name': 'Arbeitszimmer', 'color': 'white'}, 'Mach das Badlicht rot und das Licht im Arbeitszimmer an', H) == {'area': 'Arbeitszimmer', 'domain': ['light']})

    # abkuerzen nur, wenn alles feststeht
    g = lambda kurz, name, satz: s.genuegt(kurz, name, satz, H)
    ok('genuegt: Name im Satz', g('HassTurnOff', 'Badlicht', 'Schalte das Badlicht aus') == {'name': 'Badlicht'})
    ok('genuegt: einzige Lampe im Raum', g('HassTurnOn', 'Bürolampe', 'Licht im Arbeitszimmer an') == {'name': 'Bürolampe'})
    ok('mehrere Lampen im Raum: weiterschreiben', g('HassTurnOff', 'Leselampe', 'Licht im Wohnzimmer aus') is None)
    ok('Prozent aus dem Satz', g('HassLightSet', 'Bürolampe', 'Dimme das Licht im Arbeitszimmer auf 50%.') == {'name': 'Bürolampe', 'brightness': 50} and g('HassSetPosition', 'Rollo Wohnzimmer', 'Rollo Wohnzimmer auf 30 Prozent') == {'name': 'Rollo Wohnzimmer', 'position': 30})
    ok('Farbe, zwei Zahlen, unbekannt: weiterschreiben', g('HassLightSet', 'Badlicht', 'Badlicht rot') is None and g('HassLightSet', 'Badlicht', 'Badlicht in 5 Minuten auf 50 Prozent') is None and g('HassTurnOff', 'Stehlampe', 'Stehlampe aus') is None)
    ok('andere Werkzeuge nie', g('GetLiveContext', 'Badlicht', 'Badlicht aus') is None and g('HassSetVolume', 'Fernseher', 'Fernseher auf 20 Prozent') is None)
    ok('nur Einzelwuensche', s.einzeln('und schalte das Licht aus.') and not any(map(s.einzeln, ('Badlicht aus und Flurlicht an', 'Alle Lichter aus', 'Ist das Badlicht aus?', 'Mach das Badlicht nicht aus'))))

    # zwei Wuensche, beide erledigt
    gut_ = lambda n: json.dumps({'data': {'success': [{'name': n, 'type': 'entity', 'id': 'light.x'}], 'failed': []}, 'error': False})
    ZWEI, r1, r2 = 'Schalte das Badlicht aus und das Flurlicht an', ('HassTurnOff', {'name': 'Badlicht'}, gut_('Badlicht')), ('HassTurnOn', {'name': 'Flurlicht'}, gut_('Flurlicht'))
    ok('beide bestaetigt', s.bestaetigungen(ZWEI, [r1, r2], H) == 'Badlicht ist aus. Flurlicht ist an.')
    ok('erst einer erledigt: weiter', s.bestaetigungen(ZWEI, [r1], H) is None and s.bestaetigungen(ZWEI, [r1, r1], H) is None)
    ok('Personen', s.personen('Wo ist Alex und Kim?', H) == ['Alex', 'Kim'] and s.personen('Wo ist Alex?', H) == [] and s.personen('Wo sind Alex und das Badlicht?', H) == [])

    # Abbruch mitten in der Antwort, vollstaendige Antwort und Fehler des Modells
    async def strom(satz, stuecke, status=200):
        gelesen = []
        class Strom(httpx.AsyncByteStream):
            async def __aiter__(self):
                for i, x in enumerate(stuecke):
                    gelesen.append(i)
                    yield ('data: ' + json.dumps({'choices': [{'index': 0, 'delta': x, 'finish_reason': None}], 'timings': {'cache_n': 5, 'prompt_n': 2, 'predicted_n': i + 1, 'predicted_ms': 9}}) + '\n\n').encode()
                yield b'data: [DONE]\n\n'
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda q: httpx.Response(status, stream=Strom()))) as c:
            r = await s.kurz_fragen(c, 'http://x/v1/chat/completions', {}, satz, H)
        return r, len(gelesen)
    tc = lambda t, n=None: {'tool_calls': [{'index': 0, **({'id': 'a'} if n else {}), 'function': {**({'name': n} if n else {}), 'arguments': t}}]}
    st = [tc('{', 'intent__HassTurnOff'), tc('"name":'), tc('"Bad'), tc('licht"'), tc(',"floor":"Erst'), tc('geschoss"}')]
    r, n = await strom('Badlicht aus', st)
    ok('hoert nach dem Namen auf', n == 4 and json.loads(r.json()['choices'][0]['message']['tool_calls'][0]['function']['arguments']) == {'name': 'Badlicht'} and r.json()['usage'] == {'prompt_tokens': 7, 'completion_tokens': 4, 'total_tokens': 11})
    r, n = await strom('Badlicht rot', st)
    ok('sonst vollstaendig', n == 6 and json.loads(r.json()['choices'][0]['message']['tool_calls'][0]['function']['arguments'])['floor'] == 'Erstgeschoss')
    r, n = await strom('Badlicht aus', [{'content': 'Hal'}, {'content': 'lo.'}])
    ok('reiner Text', r.json()['choices'][0]['message'] == {'role': 'assistant', 'content': 'Hallo.'})
    ok('Fehler bleibt Fehler', (await strom('Badlicht aus', st, 503))[0].status_code == 503)

    # mehrere Raeume, grundlose Aufrufe, Abschluss
    B = 'Schalte das Licht im Schlafzimmer und Badezimmer an.'
    ok('beide Raeume', s.raeume_schalten(B, H) == ['Schlafzimmer', 'Badezimmer'] and s.raeume_schalten('Schalte Flur, Lampe und Schlafzimmer aus.', H) == ['Flur', 'Schlafzimmer'])
    ok('nicht bei anderem', not any(s.raeume_schalten(x, H) for x in ('Licht im Schlafzimmer an', 'Licht im Flur an und im Schlafzimmer aus', 'Licht im Flur und Schlafzimmer rot an', 'Licht im Flur aus und das Rollo im Schlafzimmer', 'Ist das Licht im Flur und Schlafzimmer an?', 'Licht im Flur und Schlafzimmer auf 20 Prozent an')))
    fehlt = s.je_raum(B, H, [], {'intent__HassTurnOn'})
    ok('je Raum ein Aufruf', [a['area'] for _, a in fehlt] == ['Schlafzimmer', 'Badezimmer'] and s.je_raum(B, H, [(n, json.dumps(a, sort_keys=True)) for n, a in fehlt[:1]], {'intent__HassTurnOn'}) == fehlt[1:])
    ok('verhoerter Raum', s.verstanden('Schalte das Licht im Wadezimmer an.', H) == 'Schalte das Licht im Badezimmer an.' and s.verstanden(B, H) == B)
    ok('Spiel … ab ist nicht aus', s.richtung('Spiel Radio Beispiel ab.') is None)
    L, IM = {'name': 'Bürolampe'}, haus('Küche', False)
    ok('Spiel schaltet keine Lampe', s.begruendet('HassTurnOff', L, 'Spiel, Karl Beispiel.', H) is None and s.begruendet('HassTurnOff', L, 'Spiel, Karl Beispiel.', IM) is None)
    ok('Raum von eben berichtigt', s.begruendet('HassTurnOn', L, 'Badezimmer war es.', IM) == {'area': 'Badezimmer', 'domain': ['light']} and s.begruendet('HassTurnOn', L, 'Badezimmer war es.', H) is None)
    ok('echte Wuensche bleiben', all(s.begruendet('HassTurnOn', L, x, H) == L for x in ('Mach mal hell hier', 'Bürolampe', 'Licht an', 'Mir ist es zu dunkel')) and s.begruendet('HassTurnOn', L, 'Ja bitte', IM) == L)
    ok('Tor und Rollo bleiben', s.begruendet('HassTurnOn', {'name': 'Garagentor'}, 'Mach die Garage auf', H) == {'name': 'Garagentor'})
    WL_ = {'area': 'Wohnzimmer', 'domain': ['light']}
    ok('Unbekanntes schaltet nichts anderes', s.begruendet('HassTurnOff', WL_, 'Schalte die Stehlampe aus', H) is None and s.begruendet('HassTurnOff', WL_, 'Licht im Gästezimmer aus', H) is None)
    ok('andere Schreibweise bleibt', s.begruendet('HassTurnOff', {'name': 'Deckenlampe Wohnzimmer'}, 'Deckenlicht aus', H) and s.begruendet('HassTurnOff', L, 'Bürolicht aus', H))
    G = haus(); G.gelernt = True
    ok('Gelerntes bleibt', s.begruendet('HassTurnOff', WL_, 'Schalte die Stehlampe aus', G) == WL_)
    ok('stumm nur auf Wunsch', s.begruendet('HassMediaPlayerMute', {'name': 'x'}, 'Spiel Radio Beispiel ab.', H) is None and s.begruendet('HassMediaPlayerMute', {'name': 'x'}, 'Mach das Radio stumm', H))
    ok('Vorname anders geschrieben', s.personen('Wo ist Alex und Kimm?', H) == ['Alex', 'Kim'] and s.personen('Wo ist Alex und Sebastian?', H) == [])
    such = json.dumps({'data': {'results': [{'title': 'Radio Beispiel', 'media_content_id': 'radiobrowser://radio/1'}]}})
    ok('Musik laeuft', s.fazit([('play_media', {'media_content_id': 'radiobrowser://radio/1'}, '{"data": {"success": true}}')], H, [such]) == 'Radio Beispiel läuft.')
    ok('nur Gelungenes sagen', s.fazit([r1, ('HassTurnOn', {'name': 'x'}, '{"error": "MatchFailedError"}')], H, []) == 'Badlicht ist aus.' and s.fazit([], H, []) == '')
    ok('Werkzeug als Text', bool(s.KAPUTT.search('<tool_call> <function=x>')) and not s.KAPUTT.search('Es sind 5 < 6 Grad.'))

    # selbst verstehen, ohne Modell
    P = lambda satz, haus_=H: direkt.plan(satz, haus_)
    AN_, AUS_, W = 'HassTurnOn', 'HassTurnOff', {'area': 'Wohnzimmer', 'domain': ['light']}
    for satz, soll in {'Schalte das Licht im Arbeitszimmer an.': [(AN_, {'name': 'Bürolampe'})], 'Badlicht aus': [(AUS_, {'name': 'Badlicht'})], 'Mach bitte das Licht im Wohnzimmer aus': [(AUS_, W)],
                       'Dimme das Licht im Arbeitszimmer auf 50%.': [('HassLightSet', {'name': 'Bürolampe', 'brightness': 50})], 'Leselampe auf 30 Prozent': [('HassLightSet', {'name': 'Leselampe', 'brightness': 30})],
                       'Badlicht und Flurlicht aus': [(AUS_, {'name': 'Badlicht'}), (AUS_, {'name': 'Flurlicht'})], 'Mach das Licht im Wohnzimmer aus und das in der Küche an': [(AUS_, W), (AN_, {'area': 'Küche', 'domain': ['light']})],
                       'Mach im Wohnzimmer alle Lichter aus': [(AUS_, W)], 'Ventilator ausschalten': [(AUS_, {'name': 'Ventilator'})], 'Schalte das Licht aus': [(AUS_, {'area': 'Küche', 'domain': ['light']})]}.items():
        ok(f'versteht „{satz}“ {P(satz)}', P(satz) == soll)
    for satz in ('Mach das Garagentor zu', 'Haustür aufschließen', 'Rollo im Wohnzimmer zu', 'Ist das Badlicht aus?', 'Mach das Badlicht nicht aus', 'Badlicht in 5 Minuten aus', 'Badlicht aus, wenn ich gehe', 'Stehlampe aus',
                 'Badlicht warmweiß', 'Badlicht rot 50 Prozent', 'Badlicht rot aus', 'Badlicht rot blau', 'Ventilator rot', 'Badlicht hellblau', 'Badlicht bunt', 'Ist das Badlicht rot', 'Badlicht nicht rot', 'Spiel Musik im Badezimmer an', 'Fernseher aus', 'Alles aus', 'Heizung im Badezimmer aus', 'Licht im Flur aus und das Rollo im Schlafzimmer zu', 'Badlicht an aus', 'Mach alle Lichter außer Badlicht aus',
                 'Badlicht auf 500 Prozent', 'Erinnere mich, das Badlicht auszuschalten', 'Badezimmer war es.', 'Licht im Keller aus', 'Mach das Badlicht heller', 'Badlicht für 10 Minuten an', 'Das Licht im Badezimmer war heute lange an'):
        ok(f'ueberlaesst dem Modell „{satz}“ {P(satz)}', P(satz) == [])
    F_ = lambda n, c: ('HassLightSet', {'name': n, 'color': c})
    for satz, soll in {'Badlicht rot': [F_('Badlicht', 'red')], 'Mach das Licht im Arbeitszimmer blau.': [F_('Bürolampe', 'blue')], 'Stell die Leselampe auf die Farbe Grün': [F_('Leselampe', 'green')],
                       'Schalte das Licht im Arbeitszimmer aus und das Badlicht auf Grün.': [(AUS_, {'name': 'Bürolampe'}), F_('Badlicht', 'green')], 'Badlicht und Flurlicht auf Rot': [F_('Badlicht', 'red'), F_('Flurlicht', 'red')],
                       'Badlicht rot und Flurlicht an': [F_('Badlicht', 'red'), (AN_, {'name': 'Flurlicht'})], 'Badlicht an und Flurlicht rot': [(AN_, {'name': 'Badlicht'}), F_('Flurlicht', 'red')],
                       'Mach das Licht im Wohnzimmer lila': [('HassLightSet', {**W, 'color': 'purple'})]}.items():
        ok(f'Farbe „{satz}“ {P(satz)}', P(satz) == soll)
    # nur manche Lampen koennen Farben
    FB = haus(); FB.farbig = lambda g: {'Badlicht': True, 'Leselampe': True}.get(g.name, False)
    ok('Farbe geht', P('Badlicht rot', FB) == [F_('Badlicht', 'red')] and direkt.ohne_farbe('Badlicht rot', FB) == '')
    ok('Farbe geht nicht', P('Flurlicht rot', FB) == [] and direkt.ohne_farbe('Flurlicht rot', FB) == 'Flurlicht kann keine Farben.' and direkt.ohne_farbe('Mach das Flurlicht doch mal schön rot', FB) == 'Flurlicht kann keine Farben.')
    ok(f'im Raum nur die Farblampen {P("Mach das Licht im Wohnzimmer rot", FB)}', P('Mach das Licht im Wohnzimmer rot', FB) == [F_('Leselampe', 'red')])
    ok('Raum ohne Farblampe', direkt.ohne_farbe('Mach das Licht in der Küche rot', FB) == 'Küchenlicht kann keine Farben.')
    KF = haus(); KF.farbig = lambda g: False; ok(f'mehrere ohne Farbe {direkt.ohne_farbe("Mach das Licht im Wohnzimmer rot", KF)}', direkt.ohne_farbe('Mach das Licht im Wohnzimmer rot', KF) == 'Im Wohnzimmer kann keine Lampe Farben.')
    ok('halb machbar', P('Badlicht rot und Flurlicht blau', FB) == [F_('Badlicht', 'red')] and direkt.ohne_farbe('Badlicht rot und Flurlicht blau', FB) == 'Flurlicht kann keine Farben.')
    ok('weiss und Fragen: Modell', P('Flurlicht weiß', FB) == [] and direkt.ohne_farbe('Flurlicht weiß', FB) == '' and direkt.ohne_farbe('Ist das Flurlicht rot?', FB) == '' and direkt.ohne_farbe('Flurlicht an', FB) == '')
    FB.farbig = lambda g: None; ok('unbekannt: wie bisher', P('Flurlicht rot', FB) == [F_('Flurlicht', 'red')] and direkt.ohne_farbe('Flurlicht rot', FB) == '')
    ZL = haus(); next(g for g in ZL.geraete if g.name == 'Flurlicht').name = 'Flur Deckenlampe'
    for satz, soll in {'Flurdeckenlampe aus': 'Flur Deckenlampe aus', 'Flurdecken, Lampe an und Badlicht aus.': 'Flur Deckenlampe an und Badlicht aus.', 'Badlicht of road.': 'Badlicht auf rot.', 'Flur Deckenlampe an': 'Flur Deckenlampe an',
                       'Spiel Road to Hell': 'Spiel Road to Hell', 'Was heißt road?': 'Was heißt road?', 'Licht im Flur, Decken Lampe': 'Licht im Flur Deckenlampe'}.items():
        ok(f'Name „{satz}“ {s.verstanden(satz, ZL)}', s.verstanden(satz, ZL) == soll)
    ne = lambda satz, a: s.nichts_erfinden('HassLightSet', a, satz, H)
    ok('nichts erfinden', ne('Badlicht an und Flurlicht aus', {'name': 'Badlicht', 'color': 'red', 'brightness': 100}) == (AN_, {'name': 'Badlicht'}) and ne('Badlicht an und Flurlicht aus', {'name': 'Flurlicht', 'color': 'red'}) == (AUS_, {'name': 'Flurlicht'}))
    ok('Modell darf waehlen', all(ne(x, {'name': 'Badlicht', 'color': 'orange'})[0] == 'HassLightSet' for x in ('Mach das Badlicht gemütlich', 'Badlicht rot an', 'Badlicht heller', 'Badlicht wie im Kino')))
    ZI = haus(); ZI.bereiche = ['Badezimmer', 'Schlafzimmer', 'Wohnzimmer', 'Kinderzimmer', 'Büro', 'Küche']; ZI.geraete = []
    for wort, soll in {'Stafzimmer': 'Schlafzimmer', 'Strafzimmer': 'Schlafzimmer', 'Schafzimmer': 'Schlafzimmer', 'Wadezimmer': 'Badezimmer', 'Kinnerzimmer': 'Kinderzimmer', **{x: x for x in (
            'Gästezimmer', 'Gastzimmer', 'Esszimmer', 'Arbeitszimmer', 'Schulzimmer', 'Nähzimmer', 'Musikzimmer', 'Spielzimmer', 'Wartezimmer', 'Herrenzimmer', 'Hobbyzimmer', 'Bügelzimmer', 'Badezimmer')}}.items():
        ok(f'verhoert „{wort}“ {s.verstanden(f"Licht im {wort} an", ZI)}', s.verstanden(f'Licht im {wort} an', ZI) == f'Licht im {soll} an')
    Z = haus(); next(g for g in Z.geraete if g.name == 'Leselampe').aliase += ['Wohnzimmer', 'S Zimmer Lampe']
    ok('Lampe heisst wie der Raum', P('Licht im Wohnzimmer aus', Z) == [(AUS_, W)] and P('Leselampe aus', Z) == [(AUS_, {'name': 'Leselampe'})] and s.genuegt(AUS_, 'Leselampe', 'Licht im Wohnzimmer aus', Z) is None)
    next(g for g in Z.geraete if g.name == 'Fernseher').aliase += ['im Arbeitszimmer']
    ok('Lautsprecher heisst „im Raum“', P('im Arbeitszimmer an.', Z) == [(AN_, {'name': 'Bürolampe'})] and direkt.musik_suche('Spiel Karl im Arbeitszimmer', Z) == 'Karl')
    ok('verhoert trotz „S Zimmer“', s.verstanden('Licht im Wadezimmer an', Z) == 'Licht im Badezimmer an' and s.verstanden('Licht im Gästezimmer an', Z) == 'Licht im Gästezimmer an')
    ok('nur Raum und Tunwort', P('im Arbeitszimmer an.') == [(AN_, {'name': 'Bürolampe'})] and P(s.verstanden('Nicht im Arbeitszimmer an.', H)) == [(AN_, {'name': 'Bürolampe'})] and s.verstanden('Mach das Licht nicht an', H) == 'Mach das Licht nicht an')
    B_ = haus(allein=False); eben = lambda ok_, *a: [{'role': 'user', 'content': 'x'}, {'role': 'assistant', 'tool_calls': [{'id': '1', 'function': {'name': 'intent__' + a[0], 'arguments': json.dumps(a[1])}}]}, {'role': 'tool', 'tool_call_id': '1', 'content': gut_('x') if ok_ else '{"error": "MatchFailedError"}'}]
    B_.zuletzt = direkt.zuletzt(eben(True, AN_, {'name': 'Bürolampe', 'area': 'Arbeitszimmer'}))
    ok('es wieder aus', P('Schalte es wieder aus.', B_) == [(AUS_, {'name': 'Bürolampe'})] and P('Schalte das Licht wieder aus', B_) == [(AUS_, {'name': 'Bürolampe'})] and P('Schalte es wieder aus.', H) == [] and P('Mach es wieder warm', B_) == [])
    ok('Bezug nur auf Gelungenes und Lampen', direkt.zuletzt(eben(False, AN_, {'name': 'Bürolampe'})) == [] and direkt.zuletzt(eben(True, 'HassMediaPause', {'name': 'Fernseher'})) == [])
    ok('„Nicht wieder aus“ war „Licht wieder aus“', P(s.verstanden('Nicht wieder aus.', B_), B_) == [(AUS_, {'name': 'Bürolampe'})] and s.verstanden('Mach das bitte nicht wieder aus', B_) == 'Mach das bitte nicht wieder aus')
    B_.zuletzt = [{'name': 'Garagentor'}]; ok('Tor nie ueber „es“', P('Mach es wieder aus', B_) == [])
    lern = lambda *x: {'aufrufe': [{'name': 'intent__' + n, 'args': a} for n, a in x]}
    ok('Gelerntes gleich oder halb: Satz zaehlt', direkt.gelerntes_passt(lern((AUS_, {'name': 'Leselampe', 'area': 'Wohnzimmer'})), [(AUS_, W)], H) and not direkt.gelerntes_passt(lern((AUS_, {'name': 'Badlicht'})), [(AUS_, W)], H))
    ok('halb Gelerntes gilt nicht', direkt.gelerntes_halb(lern((AN_, {})), 'Badlicht rot und Flurlicht an') and not direkt.gelerntes_halb(lern((AN_, {})), 'Badlicht an'))
    M = lambda x: direkt.musik_suche(x, H)
    for satz, soll in {'Spiel Radio Beispiel im Badezimmer ab.': 'Radio Beispiel', 'Schalterradio Beispiel im Badezimmer an.': 'Radio Beispiel', 'Spiele State of Dance 1304 im Badezimmer ab.': 'State of Dance 1304', 'Spiel State of Dance 1304 im Bahnzimmer.': 'State of Dance 1304',
                       'Spiel, Karl Beispiel.': 'Karl Beispiel', 'Spiel Musik': '', 'Spiel was von Karl': '', 'Spiel das neueste Album von Karl': '', 'Spiel Radio': '', 'Schalte das Radio an': '', 'Schalte das Licht an': '',
                       'Spiel Karl und mach das Licht aus': '', 'Spielt gerade Musik?': '', 'Spiel Karl auf dem Fernseher': '', 'Kannst du im Badezimmer Karl Beispiel abspielen?': 'Karl Beispiel', 'Kannst du Karl Beispiel im Badezimmer spielen?': 'Karl Beispiel',
                       'Spiel im Badezimmer Karl Beispiel.': 'Karl Beispiel', 'Spiel im Badezimmer ab.': '', 'Kannst du Musik abspielen?': '', 'Was kannst du abspielen?': ''}.items():
        ok(f'Musik „{satz}“ {M(satz)!r}', M(satz) == soll)
    N = lambda t, q: direkt.musik_nummer('Gefunden:\n' + t, q)
    ok('eindeutiger Treffer', N('Nummer 1 | Radiosender | Radio Beispiel', 'Radio Beispiel') == 1 and N('Nummer 1 | Album | State of Dance Episode 1304', 'Estate of Dance 1304') == 1)
    ok('sonst entscheidet das Modell', N('Nummer 1 | Titel | Anderes Lied', 'Karl') is None and N('Nummer 1 | Album | State of Dance 1303', 'State of Dance 1304') is None and N('Nichts Passendes gefunden.', 'Karl') is None)
    z = lambda name, typ, wert, **a: json.dumps({'data': {'result': 'Live Context: x\n' + json.dumps([{'names': name, 'domain': typ, 'state': wert, 'attributes': a}])}, 'error': False})
    ok('Warmwasser', direkt.antwort('Wie ist die Warmwassertemperatur?', [({'name': 'Warmwassertemperatur'}, z('Warmwassertemperatur', 'sensor', '45.1', device_class='temperature', unit_of_measurement='°C'))]) == 'Die Warmwassertemperatur beträgt 45,1 Grad.')
    ok('auch im Gespraech gilt der eigene Raum', P('Schalte das Licht aus', IM) == P('Schalte das Licht aus', H) != [])
    t1, t2 = [({'area': r_, 'domain': ['sensor']}, z('Fühler', 'sensor', w, device_class='temperature', unit_of_measurement='°C')) for r_, w in (('Schlafzimmer', '21.08'), ('Badezimmer', '20.0'))]
    fe = lambda raum, *x: [({'area': raum} if raum else {'domain': ['binary_sensor']}, json.dumps({'data': {'result': 'Live Context: x\n' + json.dumps([{'names': n, 'domain': 'binary_sensor', 'state': w, 'attributes': {'device_class': k}} for n, w, k in x])}}))]
    A = lambda satz, *x: direkt.antwort(satz, fe(*x))
    zu1, zu2, auf1, auf2 = ('Fenster Bad', 'off', 'window'), ('Fenster Flur', 'off', 'window'), ('Fenster Küche', 'on', 'window'), ('Fenster Büro', 'on', 'window')
    ok('Fenster zu', all(A(x, '', zu1, zu2) == 'Alle Fenster sind zu.' for x in ('Welche Fenster sind geöffnet?', 'Sind irgendwo Fenster geöffnet.', 'Sind alle Fenster zu?', 'Ist noch ein Fenster offen?')))
    ok('Fenster offen', A('Welche Fenster sind offen?', '', zu1, auf1) == 'Fenster Küche ist offen.' and A('Sind alle Fenster geschlossen?', '', auf1, zu1, auf2) == 'Offen sind Fenster Küche und Fenster Büro.')
    ok('Fenster im Raum', A('Ist im Badezimmer ein Fenster offen?', 'Badezimmer', zu1, zu2) == 'Im Badezimmer sind alle Fenster zu.' and A('Ist das Fenster im Badezimmer zu?', 'Badezimmer', zu1) == 'Fenster Bad ist zu.')
    ok('Fenster: sonst das Modell', A('Welche Fenster sind offen?', '', zu1, ('Fenster Flur', 'unavailable', 'window')) is None and A('Welche Fenster sind offen?', '', zu1, ('Kellertür', 'on', 'opening')) is None
       and A('Welche Fenster sind gekippt?', '', zu1, zu2) is None and A('Welche Fenster sind seit gestern offen?', '', zu1, zu2) is None and A('Welche Fenster gibt es?', '', zu1, zu2) is None and A('Sind Fenster auf der Südseite offen?', '', zu1, zu2) is None)
    p1, p2 = ({'name': 'Alex'}, z('Alex', 'person', 'home')), ({'name': 'Kim'}, z('Kim', 'person', 'not_home'))
    ok('Temperatur', direkt.antwort('Temperatur im Schlafzimmer.', [t1]) == 'Im Schlafzimmer sind es 21,1 Grad.' and direkt.antwort('Wie warm ist es im Schlafzimmer und Badezimmer?', [t1, t2]) == 'Im Schlafzimmer sind es 21,1 Grad und im Badezimmer 20 Grad.')
    ok('Personen daheim', direkt.antwort('Wo ist Alex?', [p1]) == 'Alex ist zu Hause.' and direkt.antwort('Wo ist Alex und Kim?', [p1, p2]) is None)
    ok('Bewertung macht das Modell', direkt.antwort('Ist es im Schlafzimmer wärmer als im Badezimmer?', [t1, t2]) is None and direkt.antwort('Ist es im Schlafzimmer zu warm?', [t1]) is None)
    ok('kaputter Fuehler', direkt.antwort('Temperatur im Schlafzimmer', [({'area': 'Schlafzimmer'}, z('F', 'sensor', 'unavailable', device_class='temperature', unit_of_measurement='°C'))]) is None)

    # ein ganz anderes Haus: Allerweltsnamen, Personen im Raumnamen, doppelte Namen, englische Namen
    from nexus_kern.autokorrektur import Geraet as G
    F = Haus(); F.raum, F.allein, F.zuletzt = 'Hobbyraum', True, []
    F.geraete = [G(n, al, t, b) for n, al, t, b in (('Licht', [], 'light', 'Stube'), ('Hue Go', ['Leuchtkugel'], 'light', 'Stube'), ('Lampe 1', [], 'light', 'Hobbyraum'), ('Lampe 2', [], 'light', 'Hobbyraum'), ('Pendel', [], 'light', 'Flur OG'),
                 ('Strahler', [], 'light', 'Flur EG'), ('Spots', [], 'light', 'Küche'), ('Spots', [], 'light', 'Bad'), ('Nachtlicht Mia', [], 'light', 'Kinderzimmer Mia'), ('Nachtlicht Ben', [], 'light', 'Kinderzimmer Ben'), ('Kaffee', ['Kaffeemaschine'], 'switch', 'Küche'),
                 ('Mia', [], 'person', ''), ('Ben', [], 'person', ''), ('Kitchen Light', [], 'light', 'Kitchen'), ('Tor', [], 'cover', 'Garage'), ('Licht Garage', ['Garagenlicht'], 'light', 'Garage'), ('Aquarium', [], 'switch', 'Stube'))]
    F.bereiche = sorted({x.bereich for x in F.geraete if x.bereich})
    raum_ = lambda b: {'area': b, 'domain': ['light']}
    for satz, soll in {'Licht aus': [(AUS_, raum_('Hobbyraum'))], 'Licht in der Stube aus': [(AUS_, raum_('Stube'))], 'Licht im Hobbyraum an': [(AN_, raum_('Hobbyraum'))], 'Lampe 2 auf 40 Prozent': [('HassLightSet', {'name': 'Lampe 2', 'brightness': 40})],
                       'Licht im Flur OG an': [(AN_, {'name': 'Pendel'})], 'Licht im Flur an': [], 'Spots an': [], 'Licht im Bad aus': [(AUS_, raum_('Bad'))], 'Licht im Kinderzimmer aus': [], 'Licht im Kinderzimmer Mia aus': [(AUS_, {'name': 'Nachtlicht Mia'})],
                       'Nachtlicht Ben an': [(AN_, {'name': 'Nachtlicht Ben'})], 'Kaffeemaschine an': [(AN_, {'name': 'Kaffee'})], 'Kitchen Light an': [(AN_, {'name': 'Kitchen Light'})], 'Licht in der Garage aus': [(AUS_, {'name': 'Licht Garage'})],
                       'Leuchtkugel aus': [(AUS_, {'name': 'Hue Go'})], 'Licht im Bad an und Aquarium aus': [(AN_, raum_('Bad')), (AUS_, {'name': 'Aquarium'})], 'Tor zu': [], 'Mach überall das Licht aus': [], 'Licht im Garten an': [], 'Mia aus': []}.items():
        ok(f'fremdes Haus „{satz}“ {P(satz, F)}', P(satz, F) == soll)
    ok('fremdes Haus, Personen', s.personen('Wo ist Mia und Benn?', F) == ['Mia', 'Ben'] and direkt.musik_suche('Spiel Benjamin Blümchen in der Stube ab', F) == 'Benjamin Blümchen')

    # ganzer Ablauf: dieselben Antworten des Modells, einmal mit und einmal ohne die Regeln
    async def ablauf(an):
        k = Kern(Regeln.laden(WURZEL / 'kern/regeln.yaml'), 'http://x'); k.sparsam = an
        k.selbst_verstanden = lambda *_: []  # hier geht es um die Antworten des Modells
        gesendet = []
        def ruf(werkzeug, **a): return {'content': None, 'tool_calls': [{'id': f'c{len(gesendet)}', 'type': 'function', 'function': {'name': 'intent__' + werkzeug, 'arguments': json.dumps(a)}}]}
        folge = [lambda: ruf('HassTurnOff', name='Badlicht', area='Badezimmer', floor='Erstgeschoss', domain=['light']), lambda: ruf('HassTurnOff', name='Badlicht'), lambda: ruf('HassTurnOn', name='Badlicht'), lambda: {'content': 'Fertig.'}]
        class M:
            async def post(self, url, json=None):
                gesendet.append(json)
                return httpx.Response(200, json={'choices': [{'message': (folge.pop(0) if folge else (lambda: {'content': 'Fertig.'}))()}]}, request=httpx.Request('POST', url))
        k.http = M()
        async def ganz(http, url, anfrage, satz, haus): return await http.post(url, json=anfrage)  # hier zaehlt der Ablauf, das Abkuerzen ist oben geprueft
        s.kurz_fragen, vorher = ganz, s.kurz_fragen
        m, getan = [{'role': 'system', 'content': h.system_text('Badezimmer')}, {'role': 'user', 'content': 'Schalte das Badlicht wieder aus'}], []
        for _ in range(6):
            a = (await k.verarbeiten({'messages': m, 'tools': h.TOOLS}))['choices'][0]['message']
            if not a.get('tool_calls'): break
            m.append(a)
            for t in a['tool_calls']:
                e, g = h.ausfuehren(t['function']['name'], json.loads(t['function']['arguments'])); getan += [x[0] for x in g]
                m.append({'role': 'tool', 'tool_call_id': t['id'], 'content': e})
        s.kurz_fragen = vorher
        return getan, len(gesendet), a.get('content')
    ok('Prozessor: einmal schalten, sofort bestaetigen', await ablauf(True) == (['HassTurnOff'], 1, 'Badlicht ist aus.'))
    mit_karte = await ablauf(False)
    ok('mit Grafikkarte unveraendert', mit_karte[0] == ['HassTurnOff', 'HassTurnOn'] and mit_karte[1] >= 4)
    async def gang(satz, folge, davor=()):
        """Antworten des Modells vorgeben und Home Assistant nachspielen -> (geschaltet, Zahl der Modellaufrufe, Antwort)"""
        k = Kern(Regeln.laden(WURZEL / 'kern/regeln.yaml'), 'http://x'); k.sparsam = True
        n, folge = [0], list(folge)
        async def modell(http, url, anfrage, *_):
            n[0] += 1
            x = folge.pop(0) if folge else 'Fertig.'
            m = {'content': x} if isinstance(x, str) else {'content': None, 'tool_calls': [{'id': f'c{n[0]}_{i}', 'type': 'function', 'function': {'name': 'intent__' + w, 'arguments': json.dumps(a)}} for i, (w, a) in enumerate(x)]}
            return httpx.Response(200, json={'choices': [{'message': m}]}, request=httpx.Request('POST', url))
        class M:
            async def post(self, url, json=None): return await modell(self, url, json)
        k.http, alt, s.kurz_fragen = M(), s.kurz_fragen, modell
        m, getan = [{'role': 'system', 'content': h.system_text('Badezimmer')}, *davor, {'role': 'user', 'content': satz}], []
        for _ in range(6):
            a = (await k.verarbeiten({'messages': m, 'tools': h.TOOLS}))['choices'][0]['message']
            if not a.get('tool_calls'): break
            m.append(a)
            for t in a['tool_calls']:
                e, g = h.ausfuehren(t['function']['name'], json.loads(t['function']['arguments'])); getan += [(x[0], x[1]) for x in g]
                m.append({'role': 'tool', 'tool_call_id': t['id'], 'content': e})
        s.kurz_fragen = alt
        return getan, n[0], a.get('content')
    g = await gang('Schalte das Licht ins Schlafzimmer und Wadezimmer an.', [[('HassTurnOn', {'name': 'Schlafzimmerlampe'})]])
    ok(f'zwei Raeume in einem Schritt {g}', g[:2] == ([('HassTurnOn', 'Schlafzimmerlampe'), ('HassTurnOn', 'Badlicht')], 0) and 'Schlafzimmer' in g[2] and 'Bad' in g[2])
    g = await gang('Schalte bitte Badlicht und Bürolampe aus', [[('HassTurnOff', {'name': 'Badlicht'}), ('HassTurnOff', {'name': 'Bürolampe'})], [('HassTurnOff', {'name': 'Bürolampe'})]])
    ok(f'nach Erfolg nie „nicht geklappt“ {g}', len(g[0]) == 2 and 'nicht geklappt' not in g[2] and 'Badlicht ist aus' in g[2])
    g = await gang('Spiel, Karl Beispiel.', [[('HassTurnOff', {'name': 'Bürolampe'})], 'Das habe ich nicht verstanden.'], [{'role': 'user', 'content': 'Bürolampe aus'}, {'role': 'assistant', 'content': 'Bürolampe ist aus.'}])
    ok(f'Musikwunsch laesst Lampen in Ruhe {g}', g[0] == [])
    g = await gang('Schalte das Badlicht aus', ['<tool_call><function=x></function></tool_call>'])
    ok(f'Werkzeugtext wird nie gesprochen {g}', '<' not in g[2])
    g = await gang('Mach das Licht im Arbeitszimmer an', [])
    ok(f'ganz ohne Modell {g}', g == ([('HassTurnOn', 'Bürolampe')], 0, 'Bürolampe ist an.'))
    # Musik: suchen, eindeutigen Treffer spielen, bestaetigen, alles ohne Modell
    k = Kern(Regeln.laden(WURZEL / 'kern/regeln.yaml'), 'http://x'); k.sparsam = True
    async def nie(*a, **w): raise AssertionError('Modell gefragt')
    k._llm, S_ = nie, {'type': 'string'}
    MT = h.TOOLS + [h._t('media_player__search_media', 'x', {'search_query': S_, 'player_area': S_}, ['search_query']), h._t('media_player__play_media', 'x', {'media_content_id': S_, 'media_content_type': S_, 'player_area': S_}, ['media_content_id', 'media_content_type'])]
    m, schritte = [{'role': 'system', 'content': h.system_text('Badezimmer')}, {'role': 'user', 'content': 'Spiel Radio Beispiel im Badezimmer ab.'}], []
    treffer = {'data': {'results': [{'title': 'Radio Beispiel', 'media_class': 'music', 'media_content_id': 'radiobrowser://radio/1', 'media_content_type': 'music', 'can_play': True}]}, 'error': False}
    for _ in range(4):
        a = (await k.verarbeiten({'messages': m, 'tools': MT}))['choices'][0]['message']
        if not a.get('tool_calls'): break
        f = a['tool_calls'][0]; schritte.append((f['function']['name'].split('__')[-1], json.loads(f['function']['arguments'])))
        m += [a, {'role': 'tool', 'tool_call_id': f['id'], 'content': json.dumps(treffer if len(schritte) == 1 else {'data': {'success': True}, 'error': False})}]
    ok(f'Musik ohne Modell {schritte} {a}', [x[0] for x in schritte] == ['search_media', 'play_media'] and all(x[1]['player_area'] == 'Badezimmer' for x in schritte) and schritte[1][1]['media_content_id'] == 'radiobrowser://radio/1' and a['content'] == 'Radio Beispiel läuft.')
    # Mit Grafikkarte: klare Befehle auch ohne Modell, alles andere kommt unveraendert beim Modell an
    k2 = Kern(Regeln.laden(WURZEL / 'kern/regeln.yaml'), 'http://x'); k2.ohne_modell, gefragt = True, []
    async def modell(ziel, anfrage, *a, **w):
        gefragt.append(anfrage['messages'][-1]['content'].split('\n')[0] if anfrage['messages'][-1]['role'] == 'user' else '')
        return httpx.Response(200, json={'choices': [{'message': {'role': 'assistant', 'content': 'Das weiß ich nicht.'}}]}, request=httpx.Request('POST', 'http://x'))
    k2._llm = modell
    async def karte(satz, *davor, werkzeuge=h.TOOLS):
        gefragt.clear(); m, getan = [{'role': 'system', 'content': h.system_text('Badezimmer')}, *davor, {'role': 'user', 'content': satz}], []
        for _ in range(3):
            a = (await k2.verarbeiten({'messages': m, 'tools': werkzeuge}))['choices'][0]['message']
            if not a.get('tool_calls'): break
            m.append(a)
            for t in a['tool_calls']:
                e, g = h.ausfuehren(t['function']['name'], json.loads(t['function']['arguments'])); getan += g
                m.append({'role': 'tool', 'tool_call_id': t['id'], 'content': e})
        return getan, len(gefragt), a.get('content')
    davor = [{'role': 'user', 'content': 'Licht in der Küche an'}, {'role': 'assistant', 'content': 'Das Licht ist an.'}]
    for satz, d_, n in (('Licht aus.', [], 1), ('Licht aus.', davor, 1), ('licht in der küche an', [], 1), ('Licht im Wadezimmer an', [], 1), ('Badlicht aus und Küchenlicht an', [], 2)):
        x = await karte(satz, *d_); ok(f'Karte ohne Modell: {satz} {x}', len(x[0]) == n and x[1] == 0 and x[2])
    for satz in ('Mach das Garagentor zu', 'Mir ist es zu dunkel', 'Spiel Radio Beispiel ab', 'Schließ die Haustür auf', 'Mach das Licht nicht an', 'Was ist im Wadezimmer los'):
        x = await karte(satz, werkzeuge=MT); ok(f'Karte: Modell entscheidet, Satz unveraendert: {satz} {x} {gefragt}', not x[0] and x[1] >= 1 and gefragt[0].startswith(satz))
    print(f'Sparsam: {gut}/{alle} richtig')
    sys.exit(gut != alle)
asyncio.run(main())
