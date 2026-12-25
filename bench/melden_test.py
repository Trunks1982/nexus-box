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


async def main():
    da, laeuft = set(), {'tts': False}
    def sehen(zeroconf, service_type, name, state_change):
        (da.discard if state_change == ServiceStateChange.Removed else da.add)(name)
    z = AsyncZeroconf(); b = AsyncServiceBrowser(z.zeroconf, [m.NEXUS, m.WYOMING], handlers=[sehen])

    async def dienstname(port, art): return 'x' if laeuft.get(art, True) else None
    ip, r = socket.gethostbyname(socket.gethostname()), m.rechner()
    def box(p): return m.Melder(ip, p, {'Hören': (p + 1, 'asr'), 'Stimme': (p + 2, 'tts')}, dienstname)
    a = box(1000); await a.starten(); await asyncio.sleep(2)
    ok('Box und Spracherkennung gemeldet', da == {f'Nexus-Box {r}.{m.NEXUS}', f'Nexus-Box {r} Hören.{m.WYOMING}'})
    laeuft['tts'] = True; await asyncio.sleep(2)
    ok('Stimme erst, wenn sie laeuft', a.namen.get(1002) == f'Nexus-Box {r} Stimme.{m.WYOMING}' and a.namen[1002] in da)
    i = await z.async_get_service_info(m.WYOMING, a.namen[1001])
    ok('Adresse und Port stimmen', i and i.port == 1001 and i.parsed_addresses() == [ip])
    c = box(2000); await c.starten(); await asyncio.sleep(3)
    ok('zweite Box mit gleichem Namen wird auch gemeldet', len(da) == 6 and set(c.namen.values()) <= da and not set(c.namen.values()) & set(a.namen.values()))
    await a.stoppen(); await asyncio.sleep(2)
    ok('abgemeldet, die andere bleibt', da == set(c.namen.values()))
    await c.stoppen(); await b.async_cancel(); await z.async_close()
    m.socket.gethostname = lambda: 'mein_nas.fritz.box'
    ok('Rechnername', m.rechner() == 'mein-nas')
    print(f'Melden: {gut}/{alle} richtig'); sys.exit(gut != alle)
asyncio.run(main())
