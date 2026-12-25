"""Meldet die Box im Heimnetz, damit Home Assistant sie von selbst findet ("Entdeckt").

  _nexus._tcp    - die Box selbst, braucht dort die Nexus-Integration
  _wyoming._tcp  - Spracherkennung und Stimme, das kann Home Assistant ab Werk
Der Name enthaelt den Rechnernamen: Zwei Boxen mit gleichem Namen wuerden sich gegenseitig verdraengen.
"""
from __future__ import annotations

import asyncio
import logging
import re
import socket

LOG = logging.getLogger('nexus_kern')
NEXUS, WYOMING = '_nexus._tcp.local.', '_wyoming._tcp.local.'
PAUSE = 5  # Sekunden zwischen zwei Blicken, ob ein Teil schon laeuft


def rechner() -> str:
    return re.sub(r'[^A-Za-z0-9-]+', '-', socket.gethostname().split('.')[0]).strip('-')[:30] or 'box'


class Melder:
    def __init__(self, ip: str, port: int, dienste: dict[str, tuple[int, str]], dienstname, **zc):
        """dienste: Titel -> (Port, 'asr' oder 'tts'); dienstname(port, art) -> Name, sobald der Dienst antwortet"""
        self.ip, self.port, self.dienste, self.dienstname, self._mehr = ip, port, dienste, dienstname, zc
        self.namen: dict[int, str] = {}  # Port -> gemeldeter Name
        self._zc = self._warten = None
        self._infos: list = []

    async def starten(self) -> None:
        try:
            from zeroconf.asyncio import AsyncZeroconf
            self._zc = AsyncZeroconf(**self._mehr)
            await self._melden(NEXUS, f'Nexus-Box {rechner()}', self.port, {'scheme': 'http', 'path': '/v1', 'version': '0.1'})
        except Exception as e:  # noqa: BLE001 - ohne Meldung geht alles andere weiter
            LOG.warning('mDNS nicht moeglich: %r', e)
        if self._zc and self.dienste:
            self._warten = asyncio.create_task(self._dienste())

    async def _melden(self, art: str, name: str, port: int, angaben: dict) -> None:
        from zeroconf import ServiceInfo
        info = ServiceInfo(art, f'{name}.{art}', addresses=[socket.inet_aton(self.ip)], port=port, properties=angaben,
                           server=f'nexus-box-{rechner()}.local.')
        await (await self._zc.async_register_service(info, allow_name_change=True))
        self._infos.append(info)
        self.namen[port] = info.name
        LOG.info('mDNS: %s auf %s:%s angemeldet', info.name.split('._')[0], self.ip, port)

    async def _dienste(self) -> None:
        """Erst melden, wenn der Teil antwortet: Home Assistant fragt sofort nach und versucht es sonst nicht noch einmal."""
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
        if self._warten:
            self._warten.cancel()
        if self._zc:
            try:
                for info in self._infos:
                    await (await self._zc.async_unregister_service(info))
            finally:
                await self._zc.async_close()
