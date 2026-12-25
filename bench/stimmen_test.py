"""Lernt "Das war ich" die richtige Stimme und keine fremde? Rechnet mit kuenstlichen Stimmabdruecken, braucht kein Modell.  python stimmen_test.py"""
import json, sys, tempfile, time
from pathlib import Path
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'kern'))
from nexus_kern import stimmen as m

rng, gut, alle = np.random.default_rng(4), 0, 0
eins = lambda v: v / np.linalg.norm(v)


def ok(was, stimmt):
    global gut, alle
    alle += 1
    gut += bool(stimmt)
    if not stimmt:
        print('FEHLER:', was)


m.Stimmen.kennung = lambda self: 'titanet-192'
D = Path(tempfile.mkdtemp()) / 's.json'
s = m.Stimmen('/gibt/es/nicht', D)
ok('Vergleichsstimmen da', s._kohorte is not None and len(s._kohorte) > 500)
raum = eins(rng.normal(size=192))           # so klingt der Raum aus der Ferne, bei jedem gleich
wer = {n: eins(rng.normal(size=192)) for n in ('Alex', 'Kim', *map(str, range(40)))}


def satz(n, fern=0.0):
    return eins(wer[n] + fern * raum + rng.normal(size=192) * 0.045).tolist()


def hoeren(e, sek=2.0):
    s.gehoert('ein satz', e, sek)
    return s.zuletzt[-1]['name']


for n in ('Alex', 'Kim'):
    s.anlernen = {'name': n, 'werte': [], 'seit': time.time()}
    for _ in range(m.SAETZE):
        hoeren(satz(n))
ok('Anlernen zaehlt nicht als frisch', not s.frisch)
ok('nah erkannt', all(hoeren(satz(n)) == n for n in ('Alex', 'Kim') for _ in range(5)))
FERN = 1.7
vorher = sum(hoeren(satz('Alex', FERN)) == 'Alex' for _ in range(20))
for _ in range(5):
    hoeren(satz('Alex', FERN))
    s.zuordnen(s.frisch[-1]['nr'], 'Alex')
nachher = sum(hoeren(satz('Alex', FERN)) == 'Alex' for _ in range(20))
fremd = sum(hoeren(satz(str(i), FERN)) != m.UNBEKANNT for i in range(40))
ok(f'aus der Ferne besser ({vorher} -> {nachher} von 20)', vorher <= 4 and nachher >= 16)
ok(f'Fremde im gleichen Raum bleiben unbekannt ({fremd} von 40)', fremd <= 1)
ok('Kim nicht verwechselt', all(hoeren(satz('Kim', FERN)) in ('Kim', m.UNBEKANNT) for _ in range(20)))
ok('nah weiter erkannt', all(hoeren(satz(n)) == n for n in ('Alex', 'Kim') for _ in range(5)))
st = s.stand()
ok('Anzeige', st['dazu'] == {'Alex': 5} and len(st['frisch']) == 8 and set(st['frisch'][0]) == {'nr', 'zeit', 'sekunden', 'zugeordnet', 'name'})
ok('kein Text gemerkt', 'ein satz' not in json.dumps(s.frisch) and 'ein satz' not in D.read_text())
neu = m.Stimmen('/gibt/es/nicht', D)
ok('nach Neustart noch da', neu.stand()['dazu'] == {'Alex': 5} and sum(neu.vergleichen(satz('Alex', FERN))[0] == 'Alex' for _ in range(20)) >= 16)
hoeren(satz('Kim'))
nr = s.frisch[-1]['nr']


def fehler(*a):
    try:
        s.zuordnen(*a)
    except ValueError as e:
        return str(e)


ok('klar jemand anderes: abgelehnt', 'eindeutig nach Kim' in (fehler(nr, 'Alex') or '') and s.stand()['dazu'] == {'Alex': 5})
ok('unbekannte Person', fehler(nr, 'Niemand'))
ok('unbekannter Satz', fehler(99999, 'Alex'))
s.zuordnen(nr, 'Kim')
s.zuordnen(nr, 'Kim')
ok('doppelt getippt zaehlt einmal', s.stand()['dazu']['Kim'] == 1)
s.zuordnen(nr, None)
ok('rueckgaengig', s.stand()['dazu']['Kim'] == 0 and s.frisch[-1]['zugeordnet'] is None)
s.frisch[-1]['zeit'] -= 700
ok('nach zehn Minuten weg', fehler(nr, 'Kim'))
hoeren(satz('Kim'), 0.4)
ok('zu kurz: nicht anbieten', all(x['sekunden'] >= 0.6 for x in s.frisch))
s.anlernen = {'name': 'Alex', 'werte': [], 'seit': time.time()}
for _ in range(m.SAETZE):
    hoeren(satz('Alex', -1.0))
ok('zweites Geraet: Dazugelerntes bleibt beim ersten', [len(g) for g in s.dazu['Alex']] == [5, 0])
s.dazu_vergessen('Alex')
ok('Dazugelerntes vergessen, Profil bleibt', 'Alex' in s.profile and 'Alex' not in s.stand()['dazu'])
s.loeschen('Alex')
ok('Loeschen', 'Alex' not in s.profile and 'Alex' not in D.read_text())
alt = json.loads(D.read_text())
del alt['dazu']
D.write_text(json.dumps(alt))
ok('Datei ohne Dazugelerntes', list(m.Stimmen('/gibt/es/nicht', D).profile) == ['Kim'])
print(f'Stimmen: {gut}/{alle} richtig')
