"""Sprachgeraete direkt: Verbinden, Zurueckgeben, Satzende lernen, ein ganzer Satz. Mit nachgemachtem Geraet und Home Assistant.  python satelliten_test.py"""
import asyncio, json, os, sys, tempfile
from pathlib import Path
from types import SimpleNamespace as N
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'kern'))
from nexus_kern import satelliten as m
from aioesphomeapi import InvalidEncryptionKeyAPIError, VoiceAssistantEventType as E

gut = alle = 0


def ok(was, stimmt):
    global gut, alle
    alle += 1; gut += bool(stimmt)
    if not stimmt: print('FEHLER:', was)


KEY, ablauf = 'A' * 43 + '=', []


class HA:
    kaputt = 0
    async def eintrag(self, k, aus):
        if not aus and self.kaputt: self.kaputt -= 1; raise OSError
        ablauf.append(('aus' if aus else 'an', k))
    async def geraete(self): return [{'eintrag': 'E1', 'geraet': 'D1', 'name': 'Flurgerät', 'raum': 'Flur'}, {'eintrag': 'E2', 'geraet': 'D2', 'name': 'Zweites', 'raum': ''}]
    async def assistent(self, g): return 'P1'
    async def fragen(self, *f): ablauf.append((f[0][1].get('service'), f[0][1]['service_data']['entry_id']))
    async def verbinden(self):
        async def close(): ablauf.append(('ws zu', ''))
        return N(close=close)
    async def antworten(self, ws, text, geraet, assistent, gespraech):
        ablauf.append((text, geraet, assistent, gespraech))
        yield 'run-start', {'tts_output': {'url': '/t.mp3'}}
        yield 'intent-start', {}
        yield 'intent-end', {'intent_output': {'conversation_id': 'G1', 'continue_conversation': True}}
        yield 'tts-start', {'tts_input': 'Ist an.'}
        yield 'tts-end', {'tts_output': {'url': '/t.mp3'}}
        yield 'run-end', {}


class Geraet:
    falsch = False
    def __init__(self, d): self.d, self.gesendet = d, []; Geraet.zuletzt = self
    async def connect(self, on_stop, login):
        if Geraet.falsch: raise InvalidEncryptionKeyAPIError('x')
        self.on_stop = on_stop
    def subscribe_voice_assistant(self, **k):
        ablauf.append(('anmelden', self.d['eintrag'])); self.k = k
        return lambda: ablauf.append(('abmelden', self.d['eintrag']))
    async def disconnect(self): ablauf.append(('auflegen', self.d['eintrag']))
    def send_voice_assistant_event(self, art, daten): self.gesendet.append((art, daten))


class Ohr:
    """Zuhoerer ohne echten Ton: nach drei Haeppchen ist der Satz zu Ende"""
    def __init__(self): self.n, self.ton, self.zuletzt, self.pausen, self.pause = 0, b'', None, [0.3], 0.31
    def dazu(self, x): self.n += 1; self.zuletzt = 1.0
    async def fertig(self): return ('Licht an', [1.0], 1.2, 0.05) if self.n >= 3 else None
    def schluss(self): pass


async def main():
    # Sprechweise
    w = m.Sprechweise(); ok('Anfang', w.warten == 0.6)
    w.merken([.2] * 20); ok('fluessig: kuerzer', w.warten == 0.45)
    w.merken([.42] * 6); ok('Pausen nahe der Grenze verlaengern', w.warten > 0.55)
    w.merken([.9] * 9); ok('nie mehr als eine Sekunde', w.warten == 1.0)
    w.art = 'kurz'; ok('fest', w.warten == 0.45 and not w.merken([.3]))
    ok('klare Befehle', all(m.FERTIG.search(x) for x in ('Licht aus', 'Bett auf grün', 'Lampe ausschalten', 'auf 20 Prozent')) and not any(m.FERTIG.search(x) for x in ('Wie warm ist es', 'Mach das Rollo auf', 'Bett aus und')))
    ok('halbe Saetze', all(m.OFFEN.search(x) for x in ('Licht aus und', 'Wie warm ist es im', 'Stell das Licht auf')) and not m.OFFEN.search('Mach das Rollo auf'))

    ort = Path(tempfile.mkdtemp()) / 'satelliten.json'
    gemerkt = []
    stimmen = N(dauer=[], gehoert=lambda *a: gemerkt.append(a))
    def neu():
        s = m.Satelliten(ort, N(adresse='http://ha.test:8123', schluessel='x', bereit=True), stimmen, None, 1, vad=__file__)
        s.ha, s.client, s.ruhe, s.zuhoerer = HA(), Geraet, 0.02, Ohr
        return s
    s = neu()
    for was, a in {'Adresse': ('E1', 'http://x/y', KEY), 'Schluessel': ('E1', '10.0.0.5', 'kurz'), 'unbekanntes Geraet': ('E9', '10.0.0.5', KEY)}.items():
        try: await s.verbinden(*a); ok(was, False)
        except m.Fehler: ok(was, not s.geraete)
    await s.verbinden('E1', '10.0.0.5', KEY); await asyncio.sleep(.1)
    ok(f'Reihenfolge {ablauf}', ablauf == [('aus', 'E1'), ('anmelden', 'E1'), ('an', 'E1')] and s.gesperrt == [])
    l = await s.liste()
    ok('Webseite ohne Schluessel', KEY not in json.dumps(l) and l['verbunden'][0]['stand'] == 'verbunden' and [x['eintrag'] for x in l['frei']] == ['E2'])
    ok('Datei nur fuer die Box', oct(ort.stat().st_mode)[-3:] == '600' and KEY in ort.read_text())

    # ein Satz
    ablauf.clear(); g = Geraet.zuletzt
    ok('Ton ueber dieselbe Verbindung', await g.k['handle_start']('', 0, None, 'Okay Nabu') == 0)
    for _ in range(3): await g.k['handle_audio'](b'\0' * 1024, None)
    await asyncio.sleep(.05)
    arten = [a for a, _ in g.gesendet]
    ok(f'Ablauf am Geraet {arten}', arten == [E.VOICE_ASSISTANT_RUN_START, E.VOICE_ASSISTANT_STT_START, E.VOICE_ASSISTANT_STT_VAD_START, E.VOICE_ASSISTANT_STT_VAD_END, E.VOICE_ASSISTANT_STT_END,
       E.VOICE_ASSISTANT_RUN_START, E.VOICE_ASSISTANT_INTENT_START, E.VOICE_ASSISTANT_INTENT_END, E.VOICE_ASSISTANT_TTS_START, E.VOICE_ASSISTANT_TTS_END, E.VOICE_ASSISTANT_RUN_END])
    ok('Satz an Home Assistant, Stimme, Pausen', ('Licht an', 'D1', 'P1', None) in ablauf and ('ws zu', '') in ablauf and gemerkt == [('Licht an', [1.0], 1.2)] and s.weise.pausen == [0.3])
    ok('Adresse der Stimme', dict(g.gesendet[-2][1]) == {'url': 'http://ha.test:8123/t.mp3'} and (await s.liste())['verbunden'][0]['letzter']['gewartet'] == 0.31)
    ablauf.clear(); await g.k['handle_start']('', 0, None, None)
    for _ in range(3): await g.k['handle_audio'](b'', None)
    await asyncio.sleep(.05); ok('Gespraech geht weiter', ('Licht an', 'D1', 'P1', 'G1') in ablauf)
    g.gesendet.clear(); await g.k['handle_start']('', 0, None, None); await asyncio.sleep(.01); await g.k['handle_stop'](True)
    ok('Abbruch', g.gesendet[-1][0] == E.VOICE_ASSISTANT_RUN_END and s.aktiv['E1'].lauf.done())

    # beenden gibt das Geraet zurueck, nach dem Neustart ist es wieder da
    ablauf.clear(); await s.stoppen()
    ok(f'zurueck an Home Assistant {ablauf}', ablauf == [('abmelden', 'E1'), ('auflegen', 'E1'), ('reload_config_entry', 'E1')])
    ablauf.clear(); s = neu(); ok('gemerkt', list(s.geraete) == ['E1'] and s.weise.pausen == [0.3, 0.3])
    s.starten(); await asyncio.sleep(.1); ok('nach Neustart verbunden', s.aktiv['E1'].stand == 'verbunden')
    s.pause('lang'); ok('Wartezeit gespeichert', json.loads(ort.read_text())['pause'] == 'lang')
    s.vergessen(); ok('vergessen', s.weise.pausen == [])
    await s.trennen('E1'); ok('getrennt', not s.geraete and not s.aktiv and ablauf[-1] == ('reload_config_entry', 'E1') and not json.loads(ort.read_text())['geraete'])

    # Absturz mitten im Verbinden: der Eintrag darf nicht ausgeschaltet bleiben
    ort.write_text(json.dumps({'geraete': [], 'gesperrt': ['E7']})); ablauf.clear(); s = neu(); s.starten(); await asyncio.sleep(.05)
    ok('nach Absturz wieder an', ablauf == [('an', 'E7')] and json.loads(ort.read_text())['gesperrt'] == [])
    s.ha.kaputt = 1; await s.eintrag_an('E1'); ok('zweiter Versuch', ablauf[-1] == ('an', 'E1'))
    Geraet.falsch = True; ablauf.clear(); await s.verbinden('E1', '10.0.0.5', KEY); await asyncio.sleep(.05)
    ok('falscher Schluessel: nichts angefasst', s.aktiv['E1'].stand == 'schluessel' and ablauf == [])
    ort.write_text('kaputt'); ok('kaputte Datei', neu().geraete == {})
    print(f'Sprachgeraete: {gut}/{alle} richtig')
    sys.exit(gut != alle)

asyncio.run(main())
