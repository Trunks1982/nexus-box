"""Musiknamen richtig verstehen, ohne Modell.  python musiknamen_test.py"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'kern'))
from nexus_kern import hoeren as hm
from nexus_kern.musiknamen import Musiknamen

M = Musiknamen()
gut = alle = 0


def ok(was, stimmt, mehr=''):
    global gut, alle
    alle += 1; gut += bool(stimmt)
    if not stimmt: print('FEHLER:', was, '|', mehr)


for a, b in (('Spiel Katie Perry.', 'Spiel Katy Perry.'), ('Spiel was von Nora Jones im Wohnzimmer.', 'Spiel was von Norah Jones im Wohnzimmer.'), ('Kannst du Brian Adams abspielen?', 'Kannst du Bryan Adams abspielen?'),
             ('Spiel Atemlos von Helene Fischa.', 'Spiel Atemlos von Helene Fischer.'), ('Spielalligator.', 'Spiel Alligatoah.'), ('Spielkapital brat im Schlafzimmer ab.', 'Spiel Capital Bra im Schlafzimmer ab.'), ('Spiel WDR zwei.', 'Spiel WDR 2.'), ('Spiel Herbert Krönemeyer im Bad ab.', 'Spiel Herbert Grönemeyer im Bad ab.')):
    ok(a, M.gemeint(a) and M.richtig(a, a) == b, M.richtig(a, a))
for a in ('Spielzeug an.', 'Spielplatz Licht ab.', 'Spiel Musik.', 'Spiel was.', 'Spiel Quakfunk 99.', 'Spiel ein Lied.', 'Spiel Bosse.', 'Spiel Radio Nordstrand in der Küche.', 'Spiel Queen.', 'Spiel WDR 2.', 'Spiel.', 'Spiel 99 Luftballons.', 'Spiel das neueste Album von Queen.'):
    ok(a, M.richtig(a, a) == a, M.richtig(a, a))
for a in ('Licht im Büro an.', 'Mach die Musik leiser.', 'Wo spielst du das?', 'Wie wird das Wetter?', 'Spiel leiser.'):
    ok('kein Musikwunsch: ' + a, not M.gemeint(a))
ok('zweites Hinhoeren zaehlt', M.richtig('Spiel war es von Dua Rita.', 'Spiel war es von Dua Lipa.').endswith('Dua Lipa.'))
ok('passt nicht zum ersten', M.richtig('Spiel Walter Nordmann.', 'Spiel Drake.') == 'Spiel Walter Nordmann.', M.richtig('Spiel Walter Nordmann.', 'Spiel Drake.'))
M.setzen(['Quakfunk Nord', 'Björn']); ok('eigene Bibliothek', M.richtig('Spiel Kwakfunk Nord.', '') == 'Spiel Quakfunk Nord.' and any('Quakfunk' in h for h in M.hilfe), M.richtig('Spiel Kwakfunk Nord.', ''))
M.setzen(['AYLIVA'], [('AYLIVA', 'Wie?'), ('Quakfunk', 'Nordlicht (Deluxe)')])
for a, b in (('Kannst du in Badezimmer I Liver V abspielen?', 'Kannst du in Badezimmer AYLIVA Wie abspielen?'), ('Spiel Ayliva Wie im Bad ab.', 'Spiel AYLIVA Wie im Bad ab.'), ('Spiel im Wohnzimmer Katie Perry.', 'Spiel im Wohnzimmer Katy Perry.'),
             ('Spiel I Liver bei Nacht.', 'Spiel AYLIVA bei Nacht.'), ('Spiel Nordlicht Kwakfunk.', 'Spiel Quakfunk Nordlicht.'), ('Spiel Wie.', 'Spiel Wie.'), ('Spiel Nordlicht.', 'Spiel Nordlicht.'), ('Spiel In The End.', 'Spiel In The End.')):
    ok(a, M.gemeint(a) and M.richtig(a, a) == b, M.richtig(a, a))
ok('GROSS geschriebene Namen als Hoerhilfe', any(h.startswith('Ayliva ') for h in M.hilfe))
M.setzen([]); ok('Bibliothek weg', not any('Quakfunk' in h for h in M.hilfe))


class P:
    rufe = []
    def create_stream(self, hotwords=None):
        P.rufe.append(hotwords); n = len(P.rufe)
        class S:
            result = type('R', (), {'text': P.saetze[n - 1]})()
            def accept_waveform(_, rate, x): pass
        return S()
    def decode_stream(self, s): pass
h = hm.Hoeren(None, Path('/tmp')); h.musik = M
P.saetze = ['Spiel Teller Slift.', 'Spiel Taylor Swift.']; t = h._rechnen(P(), bytes(3200), 16000, 2, 1); ok('zweimal gehoert', t == 'Spiel Taylor Swift.' and len(P.rufe) == 2 and 'Taylor Swift' in P.rufe[1] and 'Taylor' not in P.rufe[0], t)
P.rufe.clear(); P.saetze = ['Licht an.']; ok('sonst nur einmal', h._rechnen(P(), bytes(3200), 16000, 2, 1) == 'Licht an.' and len(P.rufe) == 1)

# ---------- lernt von selbst ----------
import json, tempfile
D = Path(tempfile.mkdtemp()) / 'musiknamen.json'


def runde(*schritte):
    """(Suchwort, [Treffer], gespielter Titel oder None)"""
    m = []
    for i, (q, treffer, spielt) in enumerate(schritte):
        m += [{'role': 'assistant', 'tool_calls': [{'id': f's{i}', 'function': {'name': 'media_player__search_media', 'arguments': json.dumps({'search_query': q})}}]},
              {'role': 'tool', 'tool_call_id': f's{i}', 'content': json.dumps({'results': [{'title': t, 'media_content_id': 'x://' + t, 'media_class': 'track' if ' - ' in t else 'artist'} for t in treffer]})}]
        if spielt:
            m += [{'role': 'assistant', 'tool_calls': [{'id': f'p{i}', 'function': {'name': 'media_player__play_media', 'arguments': json.dumps({'media_content_id': 'x://' + spielt})}}]},
                  {'role': 'tool', 'tool_call_id': f'p{i}', 'content': '{"data": {"success": true}}'}]
    return m
L = Musiknamen(datei=D)
sagt = lambda x: L.richtig(x, x)
ok('unbekannt', sagt('Spiel Quackfung.') == 'Spiel Quackfung.')
L.runde(runde(('Quackfung', ['Quakfunk', 'Mia Muster'], 'Quakfunk')), 'Bad'); ok('aus dem Katalog gelernt', sagt('Spiel Quackfung.') == 'Spiel Quakfunk.' and any(h.startswith('Quakfunk') for h in L.hilfe), L.gelernt)
L.runde(runde(('Bella Nordstern', ['Hans Wurst'], None)), 'Bad'); L.runde(runde(('Bela Nordsturm', ['Bela Nordsturm'], None)), 'Bad'); L.runde(runde(('Bela Nordsturm', ['Bela Nordsturm'], 'Bela Nordsturm')), 'Bad')
ok('zweiter Versuch', sagt('Spiel Bella Nordstern.') == 'Spiel Bela Nordsturm.', L.gelernt)
n = len(L.gelernt); L.runde(runde(('Zebra Quintett', [], None)), 'Bad'); L.runde(runde(('Mondlicht', ['Mondlicht'], 'Mondlicht')), 'Bad'); ok('klingt anders: nicht verbunden', sagt('Spiel Zebra Quintett.') == 'Spiel Zebra Quintett.')
L.runde(runde(('Fremdwort', ['Ganz Anders'], 'Ganz Anders')), 'Bad'); ok('falsch gespielt: nichts gelernt', sagt('Spiel Fremdwort.') == 'Spiel Fremdwort.')
L.runde(runde(('Keane', [], None)), 'Bad'); L.runde(runde(('Queen', ['Queen'], 'Queen')), 'Bad'); ok('echter Name bleibt', sagt('Spiel Queen.') == 'Spiel Queen.')
L.runde(runde(('Tante Berta Regen', ['Tante Bertha - Regen?'], 'Tante Bertha - Regen?')), 'Bad'); ok('mit Titel', sagt('Spiel Tante Berta.') == 'Spiel Tante Bertha.', L.gelernt)
n = len(L.gelernt); L.runde(runde(('Weites Herz', ['Mokka - Weites Herz'], 'Mokka - Weites Herz')), 'Bad'); ok('Titel gehoert keinem Interpreten', len(L.gelernt) == n and sagt('Spiel Weites Herz.') == 'Spiel Weites Herz.', L.gelernt)
L.runde(runde(('dunkles Haus allefer', ['Aliwa - Dunkles Haus'], 'Aliwa - Dunkles Haus')), 'Bad'); ok('Interpret am Titel erkannt', sagt('Spiel Sommerwind von Allefer.') == 'Spiel Sommerwind von Aliwa.', L.gelernt)
ok('Gerede dahinter stoert nicht', L.gemeint(x := 'Spiel im Bad Lied von Katie Perry ab. Wieder da und niemand sah mich so wie du es immer wolltest.') and sagt(x) == x.replace('Katie', 'Katy'), sagt(x))
ok('Punkt im Namen', sagt('Spiel Dr. Alban.') == 'Spiel Dr. Alban.')
ok('gespeichert', len(json.loads(D.read_text())) == len(L.gelernt) and Musiknamen(datei=D).richtig('Spiel Quackfung.', '') == 'Spiel Quakfunk.' and D.stat().st_mode & 0o77 == 0)
ok('sucht selbst anders', L.anders(runde(('Hehlende Fische', ['Fortune Klaus'], None))) == 'Helene Fischer', L.anders(runde(('Hehlende Fische', ['Fortune Klaus'], None))))
ok('zusammen geschrieben', L.anders(runde(('Kwatsch Kar', ['Aniket'], None))) == 'KwatschKar')
ok('Treffer passt', L.anders(runde(('Hosier', ['Hozier'], None))) == '' and L.anders(runde(('Schöne Sommerhits', ['Die besten Sommerhits'], None))) == '')
ok('nur einmal', L.anders(runde(('Teller Slift', [], None), ('Taylor Swift', [], None))) == '')
L.loeschen(next(w['id'] for w in L.gelernt if w['gehoert'] == 'Quackfung')); ok('einzeln geloescht', sagt('Spiel Quackfung.') == 'Spiel Quackfung.')
L.an = lambda: False; n = len(L.gelernt); L.runde(runde(('Neuling', ['Neulink'], 'Neulink')), 'Bad'); ok('Lernen aus', len(L.gelernt) == n)
L.loeschen(); ok('alles geloescht', json.loads(D.read_text()) == [])
print(f'Musiknamen: {gut}/{alle} richtig')
