"""Whisper oder Parakeet: Laden, Abbruch, Wechsel im Betrieb, Rueckfall. Mit nachgemachtem Internet und Modell.  python hoeren_test.py"""
import asyncio, hashlib, json, os, sys, tempfile
from pathlib import Path

ORT = Path(tempfile.mkdtemp())
os.environ.update(NEXUS_DATEN=str(ORT), NEXUS_API_KEY='geheim', NEXUS_MDNS='0', NEXUS_LLM_URL='http://127.0.0.1:9', NEXUS_STT_PORT='18300', NEXUS_STT_ZIEL='127.0.0.1:18301',
                  NEXUS_STT_MODELL='medium-int8', NEXUS_MODELL_ORDNER=str(ORT / 'models'), NEXUS_REGELN=str(Path(__file__).resolve().parent.parent / 'kern/regeln.yaml'))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'kern'))
import httpx
from wyoming.asr import Transcript
from wyoming.audio import AudioChunk, AudioStart, AudioStop
from wyoming.event import async_read_event, async_write_event
from wyoming.info import Describe, Info
from nexus_kern import hoeren as hm, server, stimmen as st

gut = alle = 0


def ok(was, stimmt, mehr=''):
    global gut, alle
    alle += 1
    gut += bool(stimmt)
    if not stimmt:
        print('FEHLER:', was, mehr)


INHALT = {'a.txt': b'a' * 300_000, 'b.onnx': b'b' * 2_500_000}
hm.DATEIEN = [(n, 'https://x/' + n, len(b), hashlib.sha256(b).hexdigest(), 'Parakeet') for n, b in INHALT.items()]
hm.GESAMT = sum(map(len, INHALT.values()))
netz = {'art': 'gut', 'gefragt': []}


def internet(q):
    n = q.url.path[1:]
    netz['gefragt'].append((n, q.headers.get('range')))
    if netz['art'] == 'weg':
        raise httpx.ConnectError('weg')
    b = INHALT[n] if netz['art'] != 'kaputt' else b'x' * len(INHALT[n])
    ab = int(q.headers['range'][6:-1]) if 'range' in q.headers else 0
    return httpx.Response(206 if ab else 200, content=b[ab:])


class Programm:
    """statt sherpa-onnx"""
    toene, namen = [], ''
    def create_stream(self, hotwords=None):
        Programm.namen = hotwords
        class S:
            result = type('R', (), {'text': ' Licht  an. '})()
            def accept_waveform(_, rate, x): Programm.toene.append((rate, len(x), float(abs(x).max()) if len(x) else 0))
        return S()
    def decode_stream(self, s): pass


def neu(starten=lambda o: Programm()):
    return hm.Hoeren(ORT / 'hoeren.json', ORT / 'models', httpx.AsyncClient(transport=httpx.MockTransport(internet)), starten, speicher=lambda: 8e9)


async def fertig(h):
    await asyncio.wait_for(h._aufgabe, 20)


async def sprechen(port, ton=b'\x00\x10' * 16000):
    l, s = await asyncio.open_connection('127.0.0.1', port)
    for e in (AudioStart(16000, 2, 1), AudioChunk(16000, 2, 1, ton), AudioStop()):
        await async_write_event(e.event(), s)
    try:
        while (e := await asyncio.wait_for(async_read_event(l), 5)) is not None:
            if Transcript.is_type(e.type):
                return Transcript.from_event(e).text
    finally:
        s.close()


async def main():
    for a, b in (('Schaut ihn wieder aus.', 'Schalt ihn wieder aus.'), ('Erzählen wir eine kleine Geschichte.', 'Erzähl mir eine kleine Geschichte.'), ('Wie lang ist es im Wohnzimmer?', 'Wie warm ist es im Wohnzimmer?'),
                 ('Schließe das Fall im Büro.', 'Schließe das Rollo im Büro.'), ('Wohnzimmer Stellamphöhe auf 40 Prozent.', 'Wohnzimmer Stehlampe auf 40 Prozent.'), ('Stell am Höhe auf 40', 'Stehlampe auf 40')):
        ok('Verhoerer', hm.verhoert(a) == b, hm.verhoert(a))
    for a in ('Schaut ihn euch an.', 'Schau das mal an.', 'Schaut mal aus dem Fenster.', 'Erzählen wir ihm davon.', 'Wie lang ist der Film?', 'Wie lang ist es noch hell?', 'Der Fall ist klar.', 'Stell die Höhe auf 40.', 'Auf jeden Fall.'):
        ok('normaler Satz bleibt', hm.verhoert(a) == a, hm.verhoert(a))
    ok('viel Uhr', hm.uhrzeit('Wie für haben wir?') == 'Wie viel Uhr haben wir?' and hm.uhrzeit('Wie vier haben wir gewonnen?') == 'Wie vier haben wir gewonnen?', hm.uhrzeit('Wie für haben wir?'))
    import numpy as np
    ok('leiser Ton wird lauter', abs(hm.lauter(np.array([0.02, -0.03]))).max() == 0.5)
    ok('Stille und lauter Ton bleiben', abs(hm.lauter(np.array([0.001, 0.0]))).max() == 0.001 and hm.lauter(np.array([0.9]))[0] == 0.9 and len(hm.lauter(np.zeros(0))) == 0)
    h = neu()
    ok('ab Werk Parakeet, bis es da ist hoert Whisper', h.wahl == 'parakeet' and h.stand()['wahl'] == 'whisper' and not h.aktiv and not h.stand()['da'])
    netz['art'] = 'weg'; h.waehlen('parakeet'); ok('laedt', h.stand()['laedt']); await fertig(h)
    ok('ohne Internet bleibt Whisper', h.stand()['wahl'] == 'whisper' and 'unterbrochen' in h.fehler and not (ORT / 'hoeren.json').exists())
    netz['art'] = 'kaputt'; h.waehlen('parakeet'); await fertig(h)
    ok('beschaedigte Datei wird nicht benutzt', not h.aktiv and 'beschädigt' in h.fehler and not list((ORT / 'models').rglob('*.onnx')))
    netz['art'] = 'gut'; (h.modelle / 'b.onnx.teil').write_bytes(INHALT['b.onnx'][:1_000_000]); h.waehlen('parakeet')
    try: h.waehlen('whisper'); ok('waehrend des Ladens gesperrt', False)
    except hm.Fehler: ok('waehrend des Ladens gesperrt', True)
    await fertig(h)
    ok('laedt weiter, wo es aufhoerte', ('b.onnx', 'bytes=1000000-') in netz['gefragt'] and h.aktiv and h.stand()['geladen'] == hm.GESAMT, h.stand())
    ok('gemerkt', json.loads((ORT / 'hoeren.json').read_text()) == {'wahl': 'parakeet'})
    netz['gefragt'].clear(); h2 = neu(); ok('nach dem Start erst Whisper', not h2.aktiv); await h2.bereitstellen()
    ok('dann Parakeet, ohne Download', h2.aktiv and not netz['gefragt'])
    def platzt(o): raise RuntimeError('kein Speicher')
    h3 = neu(platzt); await h3.bereitstellen(); ok('startet nicht: Whisper, Wahl bleibt', not h3.aktiv and 'Whisper' in h3.fehler and h3.wahl == 'parakeet')
    (h.modelle / 'a.txt').unlink(); h4 = neu(); await h4.bereitstellen(); ok('fehlende Datei kommt beim Start von selbst', h4.aktiv and [n for n, _ in netz['gefragt']] == ['a.txt'], netz['gefragt'])
    netz['gefragt'].clear(); (h.modelle / 'a.txt').unlink(); netz['art'] = 'weg'; h5 = neu(); await h5.bereitstellen(); ok('ohne Internet hoert Whisper', not h5.aktiv and h5.fehler and h5.wahl == 'parakeet'); netz['art'] = 'gut'; await h5.bereitstellen(); ok('spaeter klappt es', h5.aktiv)
    h6 = neu(); h6.speicher = lambda: 5e8; netz['gefragt'].clear(); await h6.bereitstellen(); ok('zu wenig Arbeitsspeicher: Whisper, kein Download', not h6.aktiv and 'Arbeitsspeicher' in h6.fehler and not netz['gefragt'])
    h7 = neu(); h7.waehlen('whisper'); h8 = neu(); await h8.bereitstellen(); ok('selbst gewaehltes Whisper bleibt', h8.wahl == 'whisper' and not h8.aktiv); h8.waehlen('parakeet'); await fertig(h8)
    ok('Speicher lesbar', (hm._frei() or 0) > 1e8)
    stereo = (b'\x00\x40\x00\xc0') * 100
    Programm.toene.clear(); ok('Text gesaeubert', await h.erkennen(stereo, [48000, 2, 2]) == 'Licht an.'); ok('Stereo gemittelt', Programm.toene == [(48000, 100, 0.0)], Programm.toene)
    ok('halbes Tonstueck am Ende', await h.erkennen(b'\x00\x10\x00', [16000, 2, 1]) == 'Licht an.')
    h.namen = lambda: ['Gäste WC', 'Lampe 2 (LED)', 'Bad/Flur', None, '', 'Küchenschrank']; await h.erkennen(stereo, [48000, 2, 2]); w = Programm.namen.split('/')
    ok('Namen aus dem Haus helfen beim Hoeren', {'Gäste', 'Bad', 'Flur', 'Küchenschrank', 'Schalte', 'viel Uhr'} <= set(w) and not {'WC', 'LED', '2', ''} & set(w) and len(w) == len(set(w)), w)
    h.namen = lambda: [f'Wort{chr(97 + i % 26)}{chr(97 + i // 26)}' for i in range(600)]; ok('nicht beliebig viele', len(hm.woerter(h.namen())) == hm.MAX_WOERTER); h.namen = lambda: ()
    try: h.waehlen('anderes'); ok('unbekannte Wahl', False)
    except hm.Fehler: ok('unbekannte Wahl', True)

    for text, soll in {'Folge 13hundert ab': 'Folge 1300 ab', '13hundertvier': '1304', '13hundertvierundzwanzig': '1324', '12hundert7': '1207', 'tausendreihundert ab.': '1300 ab.', 'tausenddreihundertvier': '1304', 'Tausend dreihundert vier': '1304',
                       'eintausenddreihundertvier': '1304', 'dreizehnhundertvier.': '1304.', 'dreizehn hundert vier': '1304', '13 hundert 4': '1304', 'tausendvier': '1004', 'zweitausendsechsundzwanzig': '2026', '1.304': '1304', 'auf hundert Prozent': 'auf 100 Prozent',
                       'auf fünfzig Prozent': 'auf fünfzig Prozent', 'Tausend Dank': 'Tausend Dank', '3hundertmal': '3hundertmal', 'Hunderte Lichter': 'Hunderte Lichter', 'Tausendsassa': 'Tausendsassa', 'in zehn Minuten': 'in zehn Minuten',
                       'Licht an, dann in 10 Minuten aus.': 'Licht an, dann in 10 Minuten aus.', 'Es sind 21.5 Grad': 'Es sind 21.5 Grad', 'eins und zwei': 'eins und zwei', '': ''}.items():
        ok(f'Zahl „{text}“ {hm.zahlen(text)!r}', hm.zahlen(text) == soll)

    for text, soll in {'Erzähl was und, ähm, wie Flur haben wir gerade?': 'Erzähl was und, ähm, wie viel Uhr haben wir gerade?', 'Wie Flur ist es?': 'Wie viel Uhr ist es?', 'Wie warm ist es im Flur?': 'Wie warm ist es im Flur?',
                       'Wie ist der Flur?': 'Wie ist der Flur?', 'Licht im Flur an.': 'Licht im Flur an.'}.items():
        ok(f'Uhrzeit „{text}“', hm.uhrzeit(text) == soll, hm.uhrzeit(text))

    # im Betrieb: derselbe Anschluss fuer Home Assistant, mal Whisper, mal Parakeet
    async def whisper(l, s):
        while (e := await async_read_event(l)) is not None:
            if AudioStop.is_type(e.type): await async_write_event(Transcript(text='von Whisper').event(), s)
        s.close()
    w = await asyncio.start_server(whisper, '127.0.0.1', 18301)
    S = server.stimmen
    v = await st.vermittler(S, 18310, '127.0.0.1:18301', h)
    ok('Parakeet hoert', await sprechen(18310) == 'Licht an.' and S.zu_satz('Licht an.') is not None and len(S.dauer) == 1)
    h.waehlen('whisper'); ok('Whisper ohne Neustart', await sprechen(18310) == 'von Whisper' and not h.aktiv)
    h.waehlen('parakeet'); await fertig(h); ok('und zurueck', await sprechen(18310) == 'Licht an.')
    l, s = await asyncio.open_connection('127.0.0.1', 18310); await async_write_event(Describe().event(), s)
    ok('stellt sich vor', Info.from_event(await asyncio.wait_for(async_read_event(l), 5)).asr[0].models[0].languages == ['de']); s.close()
    ohne = await st.vermittler(S, 18311, '127.0.0.1:18301'); ok('ohne Auswahl wie bisher', await sprechen(18311) == 'von Whisper')
    karte = await st.karten_erkennung(S, 18312, 'http://127.0.0.1:9', hoeren=h); ok('auch neben Whisper auf der Karte', await sprechen(18312) == 'Licht an.')
    for x in (v, ohne, karte, w): x.close()

    # Webseite
    server.hoeren = h
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=server.app), base_url='http://x', headers={'Authorization': 'Bearer geheim'}) as c:
        d = (await c.get('/hoeren')).json(); ok('Seite zeigt die Wahl', d['wahl'] == 'parakeet' and d['whisper'] == 'Whisper medium' and d['karte'] is False, d)
        z = (await c.get('/status')).json(); ok('Uebersicht', z['hoeren'] is True and z['hoeren_name'] == 'Parakeet Ultra' and z['karte'] is False)
        t = (await c.get('/technik')).json(); ok('Technik', t['hoeren']['hersteller'].startswith('Moondream') and t['hoeren']['lizenz'] == 'cc-by-4.0')
        ok('Bericht', (await c.get('/protokoll/bericht')).json()['rechner']['hoeren'] == 'Parakeet Ultra')
        u = (await c.get('/updates')).json(); ok('steht bei den Updates', u['fest'][0]['name'].startswith('Parakeet') and 'sherpa-onnx' in u['fest'][0]['version'] and u['fest'][0]['aktiv'], u)
        ok('falsche Wahl', (await c.post('/hoeren', json={'wahl': '../x'})).status_code == 409 and (await c.post('/hoeren', content=b'[')).status_code == 409)
        d = (await c.post('/hoeren', json={'wahl': 'whisper'})).json(); ok('zurueck zu Whisper', d['wahl'] == 'whisper' and (await c.get('/technik')).json()['hoeren']['name'] == 'Whisper medium')
        ok('nur mit Schluessel', (await c.post('/hoeren', json={'wahl': 'parakeet'}, headers={'Authorization': 'x'})).status_code == 401)
    print(f'Spracherkennung: {gut}/{alle} richtig')
    sys.exit(gut != alle)
asyncio.run(main())
