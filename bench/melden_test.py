"""Meldet sich die Box im Netz, auch wenn schon eine zweite da ist? Nicht im Heimnetz starten, sonst zeigt Home Assistant Test-Boxen.  python melden_test.py"""
import asyncio, socket, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'kern'))
from zeroconf import ServiceStateChange
from zeroconf.asyncio import AsyncServiceBrowser, AsyncZeroconf
from nexus_kern import melden as m

gut = alle = 0
m.PAUSE = .2


def ok(was, stimmt):
    global gut, alle
    alle += 1; gut += bool(stimmt)
    if not stimmt: print('FEHLER:', was)


async def bis(stimmt, sekunden=15):
    for _ in range(sekunden * 10):
        if stimmt(): return
        await asyncio.sleep(.1)


async def main():
    da, laeuft = set(), {'tts': False}
    wach = [False]
    async def antwortet(self): return wach[0]
    echt_antwortet, m.Melder._antwortet = m.Melder._antwortet, antwortet
    def sehen(zeroconf, service_type, name, state_change):
        (da.discard if state_change == ServiceStateChange.Removed else da.add)(name)
    z = AsyncZeroconf(); b = AsyncServiceBrowser(z.zeroconf, [m.NEXUS, m.WYOMING], handlers=[sehen])

    async def dienstname(port, art): return 'x' if laeuft.get(art, True) else None
    echter_name = m.rechner
    ip, r = socket.gethostbyname(socket.gethostname()), m.rechner()
    def box(p): return m.Melder(ip, p, {'Hören': (p + 1, 'asr'), 'Stimme': (p + 2, 'tts')}, dienstname)
    a = box(1000); await a.starten(); await asyncio.sleep(3)
    ok('erst melden, wenn die Box antwortet', not da and not a.namen); wach[0] = True; await bis(lambda: len(da) == 2 and len(a.namen) == 2)
    ok('Box und Spracherkennung gemeldet', da == {f'Nexus-Box {r}.{m.NEXUS}', f'Nexus-Box {r} Hören.{m.WYOMING}'})
    laeuft['tts'] = True; await bis(lambda: len(da) == 3 and len(a.namen) == 3)
    ok('Stimme erst, wenn sie laeuft', a.namen.get(1002) == f'Nexus-Box {r} Stimme.{m.WYOMING}' and a.namen[1002] in da)
    i = await z.async_get_service_info(m.WYOMING, a.namen[1001])
    ok('Adresse und Port stimmen', i and i.port == 1001 and i.parsed_addresses() == [ip])
    m.rechner = lambda: 'zweiter-rechner'  # gleicher Name auf demselben Rechner laesst sich hier nicht verlaesslich pruefen (geteilter Port)
    c = box(2000); await c.starten(); await bis(lambda: len(da) == 6 and len(c.namen) == 3)
    ok('zweite Box auf anderem Rechner wird auch gemeldet', len(da) == 6 and set(c.namen.values()) <= da and not set(c.namen.values()) & set(a.namen.values()))
    await a.stoppen(); await bis(lambda: len(da) == 3)
    ok('abgemeldet, die andere bleibt', da == set(c.namen.values()))
    await c.stoppen(); await bis(lambda: not da)
    # Rechner wie TrueNAS: Port 5353 ist fest vergeben, die Box muss sich selbst melden
    import zeroconf.asyncio as za
    echt, za.AsyncZeroconf, m.WIEDERHOLEN = za.AsyncZeroconf, lambda **x: (_ for _ in ()).throw(OSError(98, 'belegt')), 2
    d = box(3000); await d.starten(); za.AsyncZeroconf = echt; await bis(lambda: len(da) == 3)
    ok('Port belegt: trotzdem gefunden', len(d.namen) == 3 and da == set(d.namen.values()))
    i = await z.async_get_service_info(m.NEXUS, d.namen[3000])
    ok('Port belegt: Angaben vollstaendig', i and i.port == 3000 and i.parsed_addresses() == [ip] and i.properties.get(b'path') == b'/v1')
    spaet = set(); z2 = AsyncZeroconf(); b2 = AsyncServiceBrowser(z2.zeroconf, [m.NEXUS], handlers=[lambda zeroconf, service_type, name, state_change: spaet.add(name)])
    await bis(lambda: spaet)
    ok('Port belegt: wird auch spaeter noch gefunden', spaet == {d.namen[3000]})
    await b2.async_cancel(); await z2.async_close(); await d.stoppen(); await bis(lambda: not da)
    ok('Port belegt: abgemeldet', not da)
    await b.async_cancel(); await z.async_close()
    m.socket.gethostname, m.rechner = lambda: 'mein_nas.fritz.box', echter_name
    ok('Rechnername', m.rechner() == 'mein-nas')
    x = m.Melder(ip, 45678, {}, dienstname); x._antwortet = lambda: echt_antwortet(x)
    vorher = await x._antwortet(); s = await asyncio.start_server(lambda r, w: w.close(), '0.0.0.0', 45678)
    ok('merkt, ob sie antwortet', not vorher and await x._antwortet()); s.close()
    print(f'Melden: {gut}/{alle} richtig'); sys.exit(gut != alle)
asyncio.run(main())
