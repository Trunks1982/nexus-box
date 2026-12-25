"""Waehlen, Laden, Weitermachen nach Abbruch, Fehlerfaelle. Mit nachgemachtem Internet und Helfer.  python hardware_test.py"""
import asyncio, hashlib, json, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'kern'))
import httpx
import nexus_kern
from nexus_kern import hardware as m

gut = alle = 0


def ok(was, stimmt):
    global gut, alle
    alle += 1; gut += bool(stimmt)
    if not stimmt: print('FEHLER:', was)


INHALT = b'Modell' * 500_000
def datei(n, inhalt=INHALT): return (n, 'https://x.test/' + n, len(inhalt), hashlib.sha256(inhalt).hexdigest(), n)
m.GROSS, m.KLEIN, m.HOEREN = datei('gross'), datei('klein'), [datei('ohr')]
rufe, jetzt, starts = [], [''], []
def netz(kaputt=False, stumm=()):
    def antwort(q):
        if q.url.path == '/inference':
            return httpx.Response(500) if jetzt[0] in stumm else httpx.Response(200, json={'text': ''})
        ab = int(q.headers.get('range', 'bytes=0-')[6:-1]); rufe.append((q.url.path[1:], ab))
        return httpx.Response(206 if ab else 200, content=(b'Falsch' * 500_000 if kaputt else INHALT)[ab:])
    return httpx.AsyncClient(transport=httpx.MockTransport(antwort))


async def helfer(ort, zustand='fertig', schritt='start', toolkit=True):
    while True:
        p = ort / 'karte'
        if p.exists():
            k, s = p.read_text().split(); p.unlink(); jetzt[0] = k
            if s == 'start': starts.append(k)
            (ort / 'hardware.json').write_text(json.dumps({'zustand': ('geprueft' if toolkit else 'fehler') if s == 'pruefen' else 'geladen' if s == 'laden' else zustand, 'schritt': schritt if toolkit else 'toolkit', 'karte': k, 'zeit': int(time.time())}))
        await asyncio.sleep(.05)


def rechner(treiber='580.95.05'):
    P = Path(tempfile.mkdtemp())
    for d in ('class/drm/renderD128', 'module/nvidia', 'bus/pci/devices/1'): (P / d).mkdir(parents=True)
    (P / 'bus/pci/devices/1/class').write_text('0x030000\n'); (P / 'bus/pci/devices/1/vendor').write_text('0x10de\n')
    if treiber: (P / 'module/nvidia/version').write_text(treiber + '\n')
    return P


async def fall(karte, vorher=None, kaputt=False, sys_=None, gb=8, stumm=(), **h):
    T = Path(tempfile.mkdtemp()); (T / 'm').mkdir(); (T / 's').mkdir(); (T / 's/bereit').touch(); rufe.clear(); starts.clear()
    for n, b in (vorher or {}).items(): (T / 'm' / n).write_bytes(b)
    neu = []; x = m.Hardware(T / 'h.json', T / 's', T / 'm', lambda: neu.append(1), netz(kaputt, stumm), str(sys_ or rechner()), 'http://ohr.test', lambda: gb and int(gb * 1e9))
    t = asyncio.create_task(helfer(T / 's', **h)); x.waehlen(karte); await asyncio.wait_for(x._aufgabe, 20); t.cancel()
    return x, T, neu


async def los():
    x, T, neu = await fall('amd')
    ok('AMD: beide Modelle', {r[0] for r in rufe} == {'gross', 'ohr'} and (T / 'm/gross').read_bytes() == INHALT and x.geladen == x.gesamt)
    ok('fertig, Neustart', neu and x.stand()['karte'] == 'amd' and not x.stand()['noetig'] and not x.fehler)
    ok('gemerkt', m.Hardware(T / 'h.json', T, T, None).karte == 'amd')
    x, T, neu = await fall('prozessor')
    ok('Prozessor: nur das kleine', [r[0] for r in rufe] == ['klein'] and neu)
    e = {'KERN_PORT': '1', 'NEXUS_DATEN': str(T)}; (T / 'hardware.json').write_text((T / 'h.json').read_text()); nexus_kern.umgebung(e)
    ok('Prozessor: Umgebung', e['NEXUS_STT_ART'] == 'wyoming' and '2B' in e['NEXUS_LLM_MODELL'])
    x, T, neu = await fall('amd', {'gross.teil': INHALT[:1000], 'ohr': INHALT})
    ok('macht weiter, laedt nichts doppelt', rufe == [('gross', 1000)] and (T / 'm/gross').read_bytes() == INHALT and neu)
    x, T, neu = await fall('amd', kaputt=True)
    ok('beschaedigt', 'beschädigt' in x.fehler and not neu and not (T / 'm/gross').exists() and x.stand()['noetig'] and not x.laeuft)
    x, T, neu = await fall('nvidia', zustand='fehler')
    ok('NVIDIA ohne Treiber', 'Toolkit' in x.fehler and not neu and x.karte is None)
    x, T, neu = await fall('nvidia')
    ok('NVIDIA komplett', neu and x.karte == 'nvidia')
    for was, wie, wort in (('Toolkit fehlt', {'toolkit': False}, 'Toolkit'), ('Treiber fehlt', {'sys_': rechner('')}, 'fehlt'), ('Treiber zu alt', {'sys_': rechner('550.10')}, 'zu alt: Version 550.10')):
        x, T, neu = await fall('nvidia', **wie)
        ok(was + ': vor dem Laden gemerkt, Befehl gezeigt', wort in x.fehler and x.stand()['befehl'] and not rufe and not neu)
    def umgebung(T):
        e = {'KERN_PORT': '1', 'NEXUS_DATEN': str(T)}; (T / 'hardware.json').write_text((T / 'h.json').read_text()); nexus_kern.umgebung(e)
        return ('4B' if '4B' in e['NEXUS_LLM_MODELL'] else '2B') + ' ' + e['NEXUS_STT_ART']
    alt = rechner('570.172.08')
    for was, karte, wie, variante, soll in (
            ('NVIDIA 580', 'nvidia', {}, ['nvidia'], '4B karte'), ('NVIDIA 570: trotzdem auf der Karte', 'nvidia', {'sys_': alt}, ['nvidia570'], '4B karte'),
            ('neues Paket laeuft nicht: das aeltere', 'nvidia', {'stumm': ['nvidia']}, ['nvidia', 'nvidia570'], '4B karte'),
            ('beide nicht: Prozessor', 'nvidia', {'stumm': ['nvidia', 'nvidia570']}, ['nvidia', 'nvidia570', 'nvidiacpu'], '4B wyoming'),
            ('AMD, 4 GB', 'amd', {'gb': 4.3}, ['amdcpu'], '4B wyoming'), ('AMD, 2 GB', 'amd', {'gb': 2}, ['amdcpu'], '2B wyoming'),
            ('NVIDIA, 6 GB', 'nvidia', {'gb': 6.4}, ['nvidia'], '4B karte'), ('Intel, Speicher unbekannt', 'amd', {'gb': None}, ['amd'], '4B karte')):
        x, T, neu = await fall(karte, **wie)
        ok(was, neu and starts == variante and umgebung(T) == soll and x.stand()['karte'] == karte and x.stand()['auf_karte'])
    m.platform.release = lambda: '6.12.33-production+truenas'
    x, T, neu = await fall('nvidia', sys_=rechner(''))
    ok('TrueNAS: Hinweis statt Befehl', 'Install NVIDIA' in x.fehler and not x.stand()['befehl'])
    m.platform.release = lambda: '6.1'
    leer = Path(tempfile.mkdtemp())
    for k in ('nvidia', 'amd'):
        x, T, neu = await fall(k, sys_=leer)
        ok(f'{k}: keine Karte', x.fehler and not x.stand()['befehl'] and not rufe)
    x, T, neu = await fall('amd', zustand='fehler', schritt='pakete')
    ok('Programme nicht ladbar', 'herunterladen' in x.fehler and not neu)
    for w in ('quatsch', None, 'amd; rm'):
        try: x.waehlen(w); ok(f'abgelehnt {w}', False)
        except m.Fehler: ok(f'abgelehnt {w}', True)
    P = Path(tempfile.mkdtemp())
    for n, h, k in (('1', '0x10de', '0x030000'), ('2', '0x8086', '0x038000'), ('3', '0x1002', '0x040300')):
        (P / n).mkdir(); (P / n / 'vendor').write_text(h + '\n'); (P / n / 'class').write_text(k + '\n')
    ok('erkennen, Tonteil zaehlt nicht', m.gefunden(str(P)) == ['intel', 'nvidia'])
asyncio.run(los())
print(f'Hardware: {gut}/{alle} richtig'); sys.exit(gut != alle)
