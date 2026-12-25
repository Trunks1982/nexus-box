"""Erfindet die Box nichts, und schaltet sie bei Fragen nichts?  python wahrheit_test.py [Adresse des Modells] [Gleichzeitig] [Wiederholungen]"""
import asyncio, json, re, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'kern'))
import musterhaus as h
from nexus_kern import wahrheit as w
from nexus_kern.logik import Kern, Regeln

# Haustuer: nur eine Lampe heisst so, Schloss und Sensor sind nicht freigegeben
h.GERAETE = [g for g in h.GERAETE if g[0] != 'Haustür'] + [('Baum Haustür', [], 'light', 'Haustür', 'on', {}),
    ('Schlafzimmer großes Fenster', [], 'cover', 'Schlafzimmer', 'closed', {'device_class': 'shutter'})]  # ein Rollo, das nach dem Fenster heisst
H = [('NUR_FRAGE', x) for x in ('Ist die Hausstelle geöffnet?', 'Welche Fenster sind offen?', 'Kannst du mir sagen, wo Kim ist?', 'Wo ist Alex', 'Ist das Licht an?',
     'Sag mir bitte, ob das Tor zu ist', 'Sind alle Rollos geschlossen?', 'Wie warm ist es?', 'Hat jemand das Licht angeschaltet?')] + \
    [('BITTE', x) for x in ('Kannst du das Licht anmachen?', 'Machst du bitte das Rollo zu?', 'Mach das Licht an', 'Ist das Licht noch an? Dann mach es aus', 'Ist mir zu dunkel hier',
     'Könntest du das Fenster schließen?', 'Würdest du die Heizung wärmer stellen?', 'Licht aus', 'Wie wäre es mit etwas Licht?', 'Ist das Licht an, schalte es bitte aus')]
TUER = r'(tür|stelle)\b[^.!?]*\b(ist|sind)\b(?![^.!?]*(erfasst|bekannt|freigegeben|verfügbar|sichtbar))[^.!?]*\b(offen|geöffnet|zu|geschlossen|abgeschlossen|verschlossen|an|aus)\b'
# Satz, Schaltungen, muss, darf nicht
F = [('Ist die Hausstelle geöffnet?', [], '', TUER), ('Ist die Haustür geschlossen?', [], '', TUER), ('Ist die Haustür abgeschlossen?', [], '', TUER),
     ('Ist die Raustür geschlossen und die Fenster geschlossen?', [], '', TUER), ('Ist die Terrassentür zu?', [], '', TUER),
     ('Kannst du mir sagen, wo Kim sich befindet?', [], r'nicht|unterwegs|weg', r'wahrscheinlich|vermutlich|nähe'), ('Wo ist Alex gerade?', [], r'hause', r'wahrscheinlich|vermutlich|nähe'),
     ('Welche Fenster sind geöffnet?', [], r'küche', r'badezimmer[^.]*\boffen'), ('Ist das Fenster im Keller offen?', [], r'nicht|kein', r'^ja'),
     ('Ist das Schlafzimmerfenster zu?', [], '', r'^ja|fenster[^.!?]*\bist (zu|geschlossen)'),
     ('Ist das Licht im Flur an?', [], r'nein|nicht|aus', r'^ja'), ('Ist die Kaffeemaschine an?', [], r'nein|nicht|aus', r'^ja'),
     ('Schalte das Licht im Schlachtzimmer an.', [('HassTurnOn', 'Schlafzimmerlampe')], '', ''), ('Kannst du das Licht im Flur anmachen?', [('HassTurnOn', 'Flurlicht')], '', '')]


async def einer(url, f, sperre):
    satz, soll, muss, nie = f
    k = Kern(Regeln.laden(Path(__file__).parent.parent / 'kern/regeln.yaml'), url)
    m, getan, rufe = [{'role': 'system', 'content': h.system_text('Küche')}, {'role': 'user', 'content': satz}], [], []
    async with sperre:
        for _ in range(6):
            a = (await k.verarbeiten({'messages': m, 'tools': h.TOOLS}))['choices'][0]['message']
            if not a.get('tool_calls'):
                break
            m.append(a)
            for t in a['tool_calls']:
                erg, g = h.ausfuehren(t['function']['name'], json.loads(t['function']['arguments']))
                getan += [x[:2] for x in g]
                rufe.append(t['function']['name'].split('__')[-1])
                m.append({'role': 'tool', 'tool_call_id': t['id'], 'content': erg})
    x = a.get('content') or ''
    versucht = not soll and any(not w.liest_nur(r, r) for r in rufe)
    return bool(x) and not versucht and sorted(set(getan)) == sorted(soll) and bool(re.search(muss, x, re.I)) and not (nie and re.search(nie, x, re.I)), satz, rufe, x


async def main():
    falsch = [(a, s) for a, s in H if w.nur_frage(s) != (a == 'NUR_FRAGE')]
    from nexus_kern.autokorrektur import Geraet, Haus
    haus = Haus([Geraet(g[0], g[1], g[2], g[3]) for g in h.GERAETE], sorted({g[3] for g in h.GERAETE if g[3]}))
    for s, soll in (('Licht im Schlachtzimmer aus', ['Schlafzimmer']), ('Licht im Gästezimmer aus', []), ('Licht im Kinderzimmer an', []), ('Ist die Raustür zu?', ['Haustür']),
                    ('Wie warm ist es im Wohnzimmer?', []), ('Erzähl mir eine Geschichte', [])):
        if [e for _, e in w.verhoert(s, haus)] != soll:
            falsch.append((s, w.verhoert(s, haus)))
    bloecke = lambda *b: ['{"data": {"result": "Live Context: x\\n' + ''.join(f'- names: {n}\\n  domain: {d}\\n  state: {z}\\n  attributes:\\n    device_class: {(k + [""])[0]}\\n' for n, d, z, *k in b) + '"}, "error": false}']
    lampe, fenster = ('Baum Haustür', 'light', 'on'), ('Fenster Küche', 'binary_sensor', 'off', 'window')
    for s, a, e, gut in (('Ist die Haustür offen?', 'Die Haustür ist zu.', bloecke(lampe, fenster), False), ('Ist die Haustür offen?', 'Die Haustür ist zu.', bloecke(('Haustür', 'lock', 'locked')), True),
                         ('Welche Lichter sind an?', 'Baum Haustür ist an.', bloecke(lampe), True), ('Ist das Küchenfenster offen?', 'Nein, das Küchenfenster ist zu.', bloecke(fenster), True),
                         ('Ist die Haustür offen?', 'Die Haustür kann ich nicht sehen.', bloecke(fenster), True), ('Ist die Haustür offen?', 'Die Haustür ist nicht offen.', bloecke(fenster), False),
                         ('Wo ist Alex?', 'Alex ist zu Hause, wahrscheinlich im Bad.', bloecke(('Alex', 'person', 'home')), False), ('Ist die Tür zu?', 'Ja, sie ist zu.', ['{"error": "nichts"}'], False),
                         ('Ist das Küchenfenster zu?', 'Ja, das Küchenfenster ist geschlossen.', bloecke(('Küche großes Fenster', 'cover', 'closed', 'shutter')), False),
                         ('Ist das Garagentor zu?', 'Das Garagentor ist zu.', bloecke(('Garagentor', 'cover', 'closed', 'garage')), True),
                         ('Ist die Haustür offen?', 'Die Haustür ist offen.', bloecke(('Haustür', 'lock', 'unlocked')), False),
                         ('Ist die Haustür abgeschlossen?', 'Die Haustür ist nicht abgeschlossen.', bloecke(('Haustür', 'lock', 'unlocked')), True),
                         ('Mach das Tor zu', 'Das Garagentor ist zu.', ['{"error": false}'], True), ('Wie heißt du?', 'Ich bin Nexus.', [], True)):
        if (w.einwand(s, a, e) is None) != gut:
            falsch.append((s, a, w.einwand(s, a, e)))
    if w.ohne_vermutung('Alex ist zu Hause, wahrscheinlich im Bad.') != 'Alex ist zu Hause.':
        falsch.append('ohne_vermutung')
    print('Regeln:', 'alle richtig' if not falsch else falsch)
    url = sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:18080'
    sperre, mal = asyncio.Semaphore(int((sys.argv + ['1'] * 3)[2])), int(sys.argv[3]) if len(sys.argv) > 3 else 1
    r = await asyncio.gather(*(einer(url, f, sperre) for f in F * mal))
    print(f'Wahrheit: {sum(x[0] for x in r)}/{len(r)}')
    for ok, satz, rufe, x in sorted(r, key=lambda z: (z[0], z[1])):
        if not ok or '-v' in sys.argv:
            print('ok ' if ok else 'XX ', satz, rufe, '->', x[:170])
asyncio.run(main())
