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
rufe = []
def netz(kaputt=False):
    def antwort(q):
        ab = int(q.headers.get('range', 'bytes=0-')[6:-1]); rufe.append((q.url.path[1:], ab))
        return httpx.Response(206 if ab else 200, content=(b'Falsch' * 500_000 if kaputt else INHALT)[ab:])
    return httpx.AsyncClient(transport=httpx.MockTransport(antwort))


async def helfer(ort, zustand='fertig', schritt='start'):
    while True:
        p = ort / 'karte'
        if p.exists():
            k, s = p.read_text().split(); p.unlink()
            (ort / 'hardware.json').write_text(json.dumps({'zustand': 'geladen' if s == 'laden' else zustand, 'schritt': schritt, 'karte': k, 'zeit': int(time.time())}))
        await asyncio.sleep(.05)


async def fall(karte, vorher=None, kaputt=False, **h):
    T = Path(tempfile.mkdtemp()); (T / 'm').mkdir(); (T / 's').mkdir(); (T / 's/bereit').touch(); rufe.clear()
    for n, b in (vorher or {}).items(): (T / 'm' / n).write_bytes(b)
    neu = []; x = m.Hardware(T / 'h.json', T / 's', T / 'm', lambda: neu.append(1), netz(kaputt))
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
