"""Meldet die Box im Heimnetz, damit Home Assistant sie von selbst findet ("Entdeckt").

  _nexus._tcp    - die Box selbst, braucht dort die Nexus-Integration
  _wyoming._tcp  - Spracherkennung und Stimme, das kann Home Assistant ab Werk
Laesst der Rechner kein zweites Programm fuer solche Meldungen zu (Port 5353 belegt, z. B. TrueNAS), schickt die Box sie selbst regelmaessig hinaus.
Der Name enthaelt den Rechnernamen: Zwei Boxen mit gleichem Namen wuerden sich gegenseitig verdraengen.
"""
from __future__ import annotations

import asyncio
import logging
import re
import socket

LOG = logging.getLogger('nexus_kern')
NEXUS, WYOMING = '_nexus._tcp.local.', '_wyoming._tcp.local.'
WIEDERHOLEN = 60  # Sekunden zwischen zwei selbst verschickten Meldungen; Adressen gelten 120 Sekunden
PAUSE = 5  # Sekunden zwischen zwei Blicken, ob ein Teil schon laeuft


def rechner() -> str:
    return re.sub(r'[^A-Za-z0-9-]+', '-', socket.gethostname().split('.')[0]).strip('-')[:30] or 'box'


class Melder:
    def __init__(self, ip: str, port: int, dienste: dict[str, tuple[int, str]], dienstname, **zc):
        """dienste: Titel -> (Port, 'asr' oder 'tts'); dienstname(port, art) -> Name, sobald der Dienst antwortet"""
        self.ip, self.port, self.dienste, self.dienstname, self._mehr = ip, port, dienste, dienstname, zc
        self.namen: dict[int, str] = {}  # Port -> gemeldeter Name
        self._zc = self._warten = self._senden = None
        self._post: socket.socket | None = None
        self._infos: list = []

    async def starten(self) -> None:
        try:
            from zeroconf.asyncio import AsyncZeroconf
            try:
                self._zc = AsyncZeroconf(**self._mehr)
            except Exception as e:  # noqa: BLE001
                LOG.info('mDNS: ueblicher Weg geht hier nicht (%r), die Box meldet sich selbst', e)
                self._post = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                self._post.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 255)
                self._post.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(self.ip))
        except Exception as e:  # noqa: BLE001 - ohne Meldung geht alles andere weiter
            LOG.warning('mDNS nicht moeglich: %r', e)
            return
        if self._post:
            self._senden = asyncio.create_task(self._wiederholen())
        self._warten = asyncio.create_task(self._dienste())

    async def _antwortet(self) -> bool:
        """Nimmt die Box selbst schon Anfragen an? Beim Start tut sie das erst einen Augenblick spaeter."""
        try:
            _, w = await asyncio.wait_for(asyncio.open_connection('127.0.0.1', self.port), 2)
            w.close()
            return True
        except (OSError, asyncio.TimeoutError):
            return False

    def _verschicken(self, info, ende: bool = False) -> None:
        """Eine vollstaendige Meldung an alle im Netz; ende = abmelden."""
        from zeroconf import DNSOutgoing, const
        o, t = DNSOutgoing(const._FLAGS_QR_RESPONSE | const._FLAGS_AA), 0 if ende else None
        for eintrag in (info.dns_pointer(t), info.dns_service(t), info.dns_text(t), *info.dns_addresses(t)):
            o.add_answer_at_time(eintrag, 0)
        for paket in o.packets():
            self._post.sendto(paket, ('224.0.0.251', 5353))

    async def _wiederholen(self) -> None:
        while True:
            await asyncio.sleep(WIEDERHOLEN)
            for info in self._infos:
                try:
                    self._verschicken(info)
                except OSError as e:  # Netz kurz weg
                    LOG.debug('mDNS: nicht verschickt: %r', e)

    async def _melden(self, art: str, name: str, port: int, angaben: dict) -> None:
        from zeroconf import ServiceInfo
        info = ServiceInfo(art, f'{name}.{art}', addresses=[socket.inet_aton(self.ip)], port=port, properties=angaben,
                           server=f'nexus-box-{rechner()}.local.')
        if self._post:
            self._verschicken(info)
        else:
            await (await self._zc.async_register_service(info, allow_name_change=True))
        self._infos.append(info)
        self.namen[port] = info.name
        LOG.info('mDNS: %s auf %s:%s angemeldet', info.name.split('._')[0], self.ip, port)

    async def _dienste(self) -> None:
        """Erst melden, wenn der Teil antwortet: Home Assistant fragt sofort nach und versucht es sonst nicht noch einmal."""
        while not await self._antwortet():
            await asyncio.sleep(.5)
        try:
            await self._melden(NEXUS, f'Nexus-Box {rechner()}', self.port, {'scheme': 'http', 'path': '/v1', 'version': '0.1'})
        except Exception as e:  # noqa: BLE001
            LOG.warning('mDNS: Box nicht gemeldet: %r', e)
        offen = dict(self.dienste)
        while offen:
            for titel, (port, art) in list(offen.items()):
                try:
                    if await self.dienstname(port, art):
                        await self._melden(WYOMING, f'Nexus-Box {rechner()} {titel}', port, {})
                        del offen[titel]
                except Exception as e:  # noqa: BLE001
                    LOG.warning('mDNS: %s nicht gemeldet: %r', titel, e)
                    del offen[titel]
            if offen:
                await asyncio.sleep(PAUSE)

    async def stoppen(self) -> None:
        for a in (self._warten, self._senden):
            if a:
                a.cancel()
        if self._post:
            try:
                for info in self._infos:
                    self._verschicken(info, ende=True)
            except OSError:
                pass
            self._post.close()
        if self._zc:
            try:
                for info in self._infos:
                    await (await self._zc.async_unregister_service(info))
            finally:
                await self._zc.async_close()
