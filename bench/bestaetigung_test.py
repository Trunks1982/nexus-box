"""Schnelle Bestaetigung nach dem Schalten und Grundanweisung der Box. Braucht kein Sprachmodell.  python bestaetigung_test.py"""
import json, logging, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'kern'))
import musterhaus as h
from nexus_kern import verdichter
from nexus_kern.autokorrektur import Haus
from nexus_kern.bestaetigung import bestaetigung
from nexus_kern.einstellungen import PROMPT, Einstellungen

logging.disable(logging.CRITICAL)
haus = Haus.aus_prompt(verdichter.geraeteliste(h.system_text('Küche')))


def echt(*g, failed=(), art='action_done'):  # so antwortet Home Assistant
    return json.dumps({'data': {'speech': {}, 'response_type': art, 'data': {'success': [{'name': 'Büro', 'type': 'area', 'id': 'buro'}] + [
        {'name': n, 'type': 'entity', 'id': i} for n, i in g], 'failed': list(failed)}}, 'error': False}, ensure_ascii=False)


L, L2, R, R2 = ('Deckenlampe', 'light.a'), ('Stehlampe', 'light.b'), ('Büro Rollo', 'cover.a'), ('Rollo Bad', 'cover.b')
AN, AUS, HELL, POS = 'HassTurnOn', 'HassTurnOff', 'HassLightSet', 'HassSetPosition'
B = {'area': 'Büro', 'domain': ['light']}
F = [  # (Satz, Aufrufe, erwarteter Satz; None = das Modell antwortet)
    ('Mach das Licht im Büro aus', [(AUS, B, echt(L))], 'Das Licht im Büro ist aus.'),
    ('Du kannst das Licht im Büro ausschalten.', [(AUS, B, echt(L, L2))], 'Das Licht im Büro ist aus.'),
    ('Licht an', [(AN, {'area': 'Küche', 'domain': ['light']}, echt(L))], 'Das Licht in der Küche ist an.'),
    ('Licht an', [(AN, {'area': 'Hobbyecke', 'domain': ['light']}, echt(L))], 'Das Licht ist an.'),
    ('Zu hell im Büro', [(HELL, {'area': 'Büro', 'brightness': 70}, echt(L))], 'Das Licht im Büro ist jetzt auf 70 Prozent.'),
    ('Zu hell', [(HELL, {'area': 'Büro', 'brightness': 0}, echt(L))], 'Das Licht im Büro ist jetzt aus.'),
    ('Stehlampe rot', [(HELL, {'name': 'Stehlampe', 'color': 'red'}, echt(L2))], 'Stehlampe ist jetzt rot.'),
    ('Mach die Stehlampe an', [(AN, {'name': 'Stehlampe'}, echt(L2))], 'Stehlampe ist an.'),
    ('Rollo im Büro runter', [(AUS, {'area': 'Büro', 'domain': ['cover']}, echt(R))], 'Das Rollo im Büro fährt runter.'),
    ('Alle Rollos hoch', [(AN, {'domain': ['cover']}, echt(R, R2))], 'Die Rollos fahren hoch.'),
    ('Rollo im Büro auf 50 Prozent', [(POS, {'area': 'Büro', 'position': 50}, echt(R))], 'Das Rollo im Büro fährt auf 50 Prozent.'),
    ('Kaffeemaschine an', [(AN, {'name': 'Kaffeemaschine'}, echt(('Kaffeemaschine', 'switch.k')))], 'Kaffeemaschine ist an.'),
    # hier formuliert weiter das Modell
    ('Licht aus und Rollo runter', [(AUS, B, echt(L))], None), ('Licht aus, Rollo runter', [(AUS, B, echt(L))], None), ('Licht aus Rollo runter', [(AUS, B, echt(L))], None),
    ('Ist das Licht aus?', [(AUS, B, echt(L))], None), ('Mach das Licht aus, wenn keiner da ist', [(AUS, B, echt(L))], None),
    ('Licht für zehn Minuten an', [(AN, B, echt(L))], None), ('Licht aus', [(AUS, B, echt(L, failed=[{'name': 'x'}]))], None),
    ('Licht aus', [(AUS, B, echt(L, art='error'))], None), ('Licht aus', [(AUS, B, '{"error":"MatchFailedError","error_text":"nichts"}')], None),
    ('Licht aus', [(AUS, B, echt())], None), ('Alles aus', [(AUS, {'area': 'Büro'}, echt(L, R))], None), ('Licht aus', [(AUS, B, 'kein json')], None),
    ('Schließ die Haustür ab', [(AN, {'name': 'Haustür'}, echt(('Haustür', 'lock.h')))], None), ('Garagentor zu', [(AUS, {'name': 'Garagentor'}, echt(('Garagentor', 'cover.g')))], None),
    ('Licht aus', [(AUS, B, echt(L)), (AUS, B, echt(L2))], None), ('Pause', [('HassMediaPause', {}, echt(('TV', 'media_player.t')))], None), ('Licht aus', [], None),
    ('Licht wärmer', [(HELL, {'area': 'Büro', 'temperature': 2700}, echt(L))], None),
]
gut = alle = 0


def ok(was, stimmt, mehr=''):
    global gut, alle
    alle += 1
    gut += bool(stimmt)
    if not stimmt:
        print('FEHLER:', was, mehr)


for satz, rufe, soll in F:
    ist = bestaetigung(satz, rufe, haus)
    ok(satz, ist == soll, ist)

e = Einstellungen(None)
alt = 'EIGENER TEXT\nYou ARE equipped to answer questions about x\nStatic Context: y\n- names: Lampe\n  domain: light\nYou are in area Büro and all generic commands'
neu = e.grundanweisung(alt)
ok('Text der Box ersetzt den aus Home Assistant', neu.startswith(PROMPT) and 'EIGENER TEXT' not in neu)
ok('Rest von Home Assistant bleibt', neu.endswith(alt[alt.index('You ARE'):]))
ok('leere Anweisung in Home Assistant', e.grundanweisung('Static Context: y').startswith(PROMPT))
ok('unbekannter Aufbau bleibt', e.grundanweisung('ganz anders') == 'ganz anders')
e.aendern({'prompt': 'Du bist Otto.'})
ok('eigener Text', e.grundanweisung(alt).startswith('Du bist Otto.\nYou ARE'))
e.aendern({'prompt': PROMPT.replace('\n', '\r\n')})
ok('Standard wird nicht als eigener Text gespeichert', e.werte['prompt'] == '')
e.aendern({'prompt_box': False})
ok('ausgeschaltet: Text aus Home Assistant', e.grundanweisung(alt) == alt)
for schlecht in ('x' * 8001, 'Static Context: a', 'a\n- names: b'):
    try:
        e.aendern({'prompt': schlecht})
        ok('schlechter Text abgelehnt', False, schlecht[:20])
    except ValueError:
        ok('', True)
print(f'Bestaetigung und Grundanweisung: {gut}/{alle} richtig')
sys.exit(gut != alle)
