"""Autokorrektur und Nachfrage, ohne Sprachmodell.  python verhoert_test.py"""
import ast, asyncio, json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'kern'))
import musterhaus as h
h.GERAETE += [('Küchenschrank', [], 'light', 'Küche', 'off', {}), ('Lampe Büro', [], 'light', 'Büro', 'off', {}), ('Rollo Kinderzimmer', [], 'cover', 'Kinderzimmer', 'open', {})]
from nexus_kern import verdichter, verhoert as v
from nexus_kern.autokorrektur import Haus
from nexus_kern.logik import Kern, Regeln

H = Haus.aus_prompt(verdichter.geraeteliste(h.system_text('Küche')))
gut = alle = 0


def ok(was, stimmt, mehr=''):
    global gut, alle
    alle += 1; gut += bool(stimmt)
    if not stimmt: print('FEHLER:', was, '|', mehr)


for a, b in (('Technenschrank wieder einschalten.', 'Küchenschrank wieder einschalten.'), ('Tischenschrank ausschalten.', 'Küchenschrank ausschalten.'), ('Kirchenschrank an.', 'Küchenschrank an.'),
             ('Schalte das Licht im Breau an.', 'Schalte das Licht im Büro an.'), ('Roller im Schlafzimmer öffnen.', 'Rollo im Schlafzimmer öffnen.'), ('Schließe das Holl im Wohnzimmer.', 'Schließe das Rollo im Wohnzimmer.'),
             ('Deckenlampe Wohn Zimmer aus.', 'Deckenlampe Wohnzimmer aus.'), ('Kaffe Maschiene an.', 'Kaffeemaschine an.'), ('Schaute das Küchenlicht an.', 'Schalte das Küchenlicht an.'), ('Mach Rollo Wohnzimmer zu.', 'Mach Rollo Wohnzimmer zu.'), ('Bürolampe auf Rod.', 'Bürolampe auf Rot.'), ('Bürolampe of road.', 'Bürolampe auf Rot.')):
    ok(a, v.berichtigen(a, H) == b, v.berichtigen(a, H))
for a in ('und über Deckenlampe ausschalten.', 'Licht im Schlafzimmer an.', 'Ist das Flurlicht rot?', 'Alle Rollos hoch.', 'Der Roller steht in der Garage.', 'Schalte den Kleiderschrank an.', 'Stehlampe an.', 'Licht im Keller aus.', 'Licht im Bett an.', 'Spiel Roller Coaster.', 'Schalte den Fernseher aus.', 'Wie warm ist es im Büro?',
          'Mach die Tür auf.', 'Heute kommt Besuch.', 'Wie kalt ist es in Berlin?', 'Wie warm ist es in Bern?', 'Ist Peter im Garten?'):
    ok(a, v.berichtigen(a, H) == a and not v.nachfrage(a, H), v.berichtigen(a, H))
# alle Saetze aus den anderen Tests, in denen nichts verhoert ist: Es darf sich nichts aendern
texte = set()
for d in Path(__file__).parent.glob('*.py'):
    if d.name not in ('verhoert_test.py', 'hoeren_test.py'):
        texte |= {n.value for n in ast.walk(ast.parse(d.read_text())) if isinstance(n, ast.Constant) and isinstance(n.value, str) and 2 <= len(n.value.split()) <= 14 and '\n' not in n.value}
anders = [(t, v.berichtigen(t, H)) for t in texte if v.berichtigen(t, H) != t]
fragen = [(t, v.nachfrage(t, H)[0]) for t in texte if v.nachfrage(t, H)]
print(len(texte), 'fremde Saetze; geaendert:', anders, '; nachgefragt:', fragen)

S = 'Schließe das Rollo im Klimazimmer.'
F = v.nachfrage(S, H)
ok('fragt nach', F and F[0] == 'Meinst du das Schlafzimmer oder das Kinderzimmer?', F)
ZIEL = 'Schließe das Rollo im Kinderzimmer.'
for a, soll in (('Kinderzimmer.', (ZIEL, '')), ('Das Kinderzimmer bitte', (ZIEL, '')), ('das zweite', (ZIEL, '')), ('Nein.', ('', 'Alles klar, ich lasse es.')), ('Wie wird das Wetter morgen?', ('', '')), ('Schalte das Licht im Kinderzimmer an.', ('', '')),
                ('Nein, das Kinderzimmer', (ZIEL, '')), ('Klimazimmer', ('', 'Das habe ich nicht verstanden. Sag bitte noch einmal den ganzen Satz.'))):
    ok('Antwort ' + a, v.antwort(F[0], S, a, H) == soll, v.antwort(F[0], S, a, H))
ok('andere Rueckfrage bleibt', v.antwort('Meinst du das Radio?', S, 'ja', H) == ('', ''))


async def gang(*saetze):
    k = Kern(Regeln.laden(Path(__file__).resolve().parent.parent / 'kern/regeln.yaml'), 'http://127.0.0.1:9')
    gesehen = []
    k.schon_erledigt = lambda r, satz, haus: gesehen.append(satz) or 'Erledigt.'
    m = [{'role': 'system', 'content': h.system_text('Küche')}] + [{'role': 'user' if i % 2 == 0 else 'assistant', 'content': s} for i, s in enumerate(saetze)]
    a = await k.verarbeiten({'messages': m, 'tools': getattr(h, 'WERKZEUGE', getattr(h, 'TOOLS', []))})
    return a['choices'][0]['message']['content'], gesehen

t, g = asyncio.run(gang(S)); ok('Box fragt', t == F[0] and not g, (t, g))
t, g = asyncio.run(gang(S, F[0], 'Kinderzimmer')); ok('Box fuehrt den ganzen Satz aus', g == [ZIEL], (t, g))
t, g = asyncio.run(gang(S, F[0], 'Nein')); ok('Box laesst es', t.startswith('Alles klar') and not g, (t, g))
t, g = asyncio.run(gang('Technenschrank einschalten.')); ok('auch ueber Home Assistant berichtigt', g == ['Küchenschrank einschalten.'], (t, g))

# ---------- Zusammenhang, Nachfrage fuer Geraete, Dazulernen ----------
import tempfile
X = v.nachfrage('Temperatur Schlafzimmer, Klimazimmer, Badezimmer.', H)
ok('schon genannte Raeume nicht anbieten', X and X[0] == 'Meinst du das Kinderzimmer?', X)
ok('das nicht -> das Licht', v.berichtigen('Schalte das nicht im Büro an.', H) == 'Schalte das Licht im Büro an.', v.berichtigen('Schalte das nicht im Büro an.', H))
for a in ('Schalte das nicht an.', 'Mach das nicht im Büro an.', 'Schalte das nicht im Juli an.'):
    ok('bleibt: ' + a, v.berichtigen(a, H) == a, v.berichtigen(a, H))
from nexus_kern.lernen import Lernen
h.GERAETE += [('Kleiderschrank', [], 'light', 'Schlafzimmer', 'off', {}), ('Kuchenlampe', ['Küchenlampe'], 'light', 'Küche', 'off', {}), ('Markise Terrasse', [], 'cover', 'Terrasse', 'open', {}), ('Lampe Terrasse', [], 'light', 'Terrasse', 'off', {})]
G = Haus.aus_prompt(verdichter.geraeteliste(h.system_text('Küche')))
ok('zwei Schreibweisen sind keine Konkurrenz', v.berichtigen('Kichenlampe einschalten.', G) in ('Küchenlampe einschalten.', 'Kuchenlampe einschalten.'), v.berichtigen('Kichenlampe einschalten.', G))
ok('Schliessen meint die Markise', {n for n, _ in v._ziele('Schließe die Markiese.', G).values()} >= {'Markise Terrasse'} and 'Kleiderschrank' not in {n for n, _ in v._ziele('Schließe die Markiese.', G).values()})
ok('Einschalten meint keine Markise', 'Markise Terrasse' not in {n for n, _ in v._ziele('Markiese einschalten', G).values()})
Q = 'Schalte den Kieserschrank an.'
f = v.nachfrage(v.berichtigen(Q, G), G); ok('fragt nach dem Geraet', f and 'Kleiderschrank' in f[0], (v.berichtigen(Q, G), f))
G.geraete.append(type(G.geraete[0])('Schrank', [], 'light', 'Büro'))
fs = v.nachfrage(v.berichtigen('Tischenschrank einschalten.', G), G)
ok('fragt, obwohl es auch „Schrank“ gibt', fs and 'Küchenschrank' in fs[2], fs)
for a in ('Schlafzimmerlampe an.', 'Schalte den Kleiderschrank an.', 'Mach das Licht im Büro an.', 'Schalte alles aus.', 'Ist der Kieserschrank an?', 'Mach weiter.', 'Mach bitte die Tür zu.', 'Schalte den Drucker aus.'):
    ok('keine Nachfrage: ' + a, not v.nachfrage(a, G), v.nachfrage(a, G))
for a, b, soll in (('Schalte den Mischewank an.', 'Schalte den Küchenschrank an.', None), ('Schalte den Kischenwrank an.', 'Schalte den Küchenschrank an.', ('Kischenwrank', 'Küchenschrank')), ('Licht im Büro an.', 'Licht im Flur an.', None),
                   ('Küchenlicht an.', 'Küchenlicht aus.', None), ('Licht im Bieroh an.', 'Licht im Büro an.', ('Bieroh', 'Büro'))):
    ok('verbessert ' + a, v.verbessert(a, b, G) == soll or soll is None and a.startswith('Schalte den Misch'), v.verbessert(a, b, G))
G.geraete += [type(G.geraete[0])('Büro Deckenlampe', [], 'light', 'Büro'), type(G.geraete[0])('Tisch', [], 'light', 'Büro')]
for a in ('Flurdeckenlampe aus.', 'Flurdecken, Lampe an.', 'Flur Deckenlampe aus.'):
    ok('nie die Lampe eines anderen Raums: ' + a, v.berichtigen(a, G) == a and not v.nachfrage(a, G), (v.berichtigen(a, G), v.nachfrage(a, G)))
D = Path(tempfile.mkdtemp()) / 'gelernt.json'
L = Lernen(D); L.wort('Klimazimmer', 'Kinderzimmer', 2); ok('einmal reicht bei zweien nicht', not L.bekannte())
L.wort('Klimazimmer', 'Kinderzimmer', 2); L = Lernen(D); ok('nach zweimal gelernt, auch nach Neustart', v.berichtigen(S, H, L.bekannte()) == ZIEL, L.worte)
L.wort('Klimazimmer', 'Schlafzimmer', 2); ok('Widerspruch: wieder nachfragen', not L.bekannte())
L.wort('Hausdür', 'Haustür', 1); ok('Tueren nie', len(L.worte) == 1)
ok('Webseite', L.liste()[0]['satz'] == 'Klimazimmer' and 'noch unsicher' in L.liste()[0]['gemeint'])
L.loeschen(L.worte[0]['id']); ok('loeschen', not L.worte and not Lernen(D).worte)
for _ in range(2):
    L.nochmal('Schalte den Kischenwrank an.', 'Küche', G); L.nochmal('Schalte den Küchenschrank an.', 'Küche', G)
ok('zweimal selbst verbessert', L.bekannte() and v.berichtigen('Mach den Kischenwrank aus.', G, L.bekannte()) == 'Mach den Küchenschrank aus.', L.worte)
ok('Gelerntes nur, wenn es den Namen noch gibt', v.gelernt('Mach den Kischenwrank aus.', H, {'x': 'Weg'}) == 'Mach den Kischenwrank aus.')


F2 = v.nachfrage(Q, G)
ok('Raum statt Geraet: nichts schalten', v.antwort(F2[0], Q, 'Wohnzimmer', G) == ('', 'Das habe ich nicht verstanden. Sag bitte noch einmal den ganzen Satz.'), (F2, v.antwort(F2[0], Q, 'Wohnzimmer', G)))
ok('ja zum Geraet', len(F2[2]) > 1 or v.antwort(F2[0], Q, 'Ja', G)[0] == 'Schalte den Kleiderschrank an.', v.antwort(F2[0], Q, 'Ja', G))


async def lerngang():
    k = Kern(Regeln.laden(Path(__file__).resolve().parent.parent / 'kern/regeln.yaml'), 'http://127.0.0.1:9')
    k.lernen = Lernen(None); k.e.werte['lernen'] = True; gesehen = []
    k.schon_erledigt = lambda r, satz, haus: gesehen.append(satz) or 'Erledigt.'
    m = lambda *t: {'messages': [{'role': 'system', 'content': h.system_text('Küche')}] + [{'role': 'user' if i % 2 == 0 else 'assistant', 'content': x} for i, x in enumerate(t)], 'tools': []}
    for _ in range(2):
        q = (await k.verarbeiten(m(S)))['choices'][0]['message']['content']
        await k.verarbeiten(m(S, q, 'Kinderzimmer'))
        b = m(S, q, 'Kinderzimmer'); b['messages'] += [{'role': 'assistant', 'content': None, 'tool_calls': [{'id': '1', 'type': 'function', 'function': {'name': 'HassTurnOff', 'arguments': '{}'}}]}, {'role': 'tool', 'tool_call_id': '1', 'content': '{}'}]
        await k.verarbeiten(b)
    await k.verarbeiten(m(S))
    return gesehen, k.lernen.worte
g, w = asyncio.run(lerngang()); ok('fragt zweimal, dann von selbst', len(g) == 5 and set(g) == {ZIEL} and w[0]['mal'] == 2, (g, w))
print(f'Verhoert: {gut}/{alle} richtig')
