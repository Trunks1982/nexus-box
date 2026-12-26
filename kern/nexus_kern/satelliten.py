"""Sprachgeraete (ESPHome) direkt mit der Box verbinden: Die Box hoert selbst zu und merkt, wann ein Satz zu Ende ist.

Denken, Schalten und Stimme laufen weiter ueber den Sprachassistenten, der in Home Assistant fuer das Geraet gewaehlt ist.
Ein Geraet spricht nur mit einem Partner, dem ersten. Deshalb wird sein Eintrag in Home Assistant beim Verbinden kurz aus-
und gleich wieder eingeschaltet; Musik, Schalter und Sensoren bleiben dort. Ton wird nie gespeichert.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
from pathlib import Path

from .hardware import Fehler

LOG = logging.getLogger('nexus_kern')
PROBE, KURZ, UNFERTIG = 0.2, 0.3, 1.6   # Pause bis zum ersten Erkennen / Ende bei klarem Befehl / bei offensichtlich halbem Satz
LEISE = 0.15                            # so viel leiser als der Sprecher: jemand anders oder der Fernseher
OHNE_WORT, HOECHSTENS = 6, 20
PAUSEN = {'lernen': None, 'kurz': 0.45, 'normal': 0.7, 'lang': 1.0}
FERTIG = re.compile(r'\b(an|aus|hoch|runter|heller|dunkler|leiser|lauter|prozent|grad|stopp?|weiter|uhr|\w*schalten|\w+machen|geöffnet|offen|geschlossen|'
                    r'rot|grün|blau|gelb|orange|lila|violett|rosa|pink|türkis|weiß)$', re.I)
OFFEN = re.compile(r'\b(und|oder|der|die|das|den|dem|im|in|vom|von|mit|bitte|ein|eine|einen|für)$|^stell.*\bauf$', re.I)
HOST = re.compile(r'[A-Za-z0-9]([A-Za-z0-9.-]{0,251}[A-Za-z0-9])?')


class Sprechweise:
    """Lernt, wie lange die Pausen mitten im Satz sind; danach richtet sich das Warten am Ende.
    Pausen nahe an der Grenze verlaengern sie wieder, sie kann sich also nicht immer weiter verkuerzen."""
    ANFANG, MIN, MAX, GENUG = 0.6, 0.45, 1.0, 8

    def __init__(self, pausen=(), art: str = 'lernen'):
        self.pausen, self.art = [float(p) for p in pausen][-60:], art if art in PAUSEN else 'lernen'

    @property
    def warten(self) -> float:
        import numpy as np
        if PAUSEN[self.art]:
            return PAUSEN[self.art]
        if len(self.pausen) < self.GENUG:
            return round(max(self.ANFANG, min(self.MAX, max(self.pausen, default=0) * 1.4)), 2)
        return round(min(self.MAX, max(self.MIN, float(np.percentile(self.pausen, 95)) * 1.4)), 2)

    def merken(self, pausen) -> bool:
        if self.art == 'lernen' and pausen:
            self.pausen = (self.pausen + [round(p, 2) for p in pausen])[-60:]
            return True
        return False


class Zuhoerer:
    """Entscheidet, wann der Satz zu Ende ist. erkennen(ton) -> (Text, ...)"""
    def __init__(self, modell: str, weise: Sprechweise, erkennen):
        import sherpa_onnx
        self.weise, self.erkennen = weise, erkennen
        c = sherpa_onnx.VadModelConfig()
        c.silero_vad.model = modell
        c.silero_vad.threshold, c.silero_vad.min_silence_duration, c.silero_vad.min_speech_duration = 0.5, 0.1, 0.1
        c.silero_vad.max_speech_duration, c.sample_rate = 60, 16000
        self.vad = sherpa_onnx.VoiceActivityDetector(c, buffer_size_in_seconds=60)
        self.ton, self.rest, self.sekunden, self.zuletzt = bytearray(), bytearray(), 0.0, None
        self.pegel, self.stimme, self.pausen, self.ab = [], [], [], 0.0
        self.versuch, self.versuch_bei = None, None

    def dazu(self, daten: bytes) -> None:
        import numpy as np
        self.ton += daten
        self.rest += daten
        while len(self.rest) >= 1024:
            x = np.frombuffer(bytes(self.rest[:1024]), np.int16).astype(np.float32) / 32768
            del self.rest[:1024]
            self.vad.accept_waveform(x)
            self.pegel = (self.pegel + [float(np.sqrt(np.mean(x * x)))])[-4:]
            self.sekunden += 0.032
            if self.vad.is_speech_detected() and self._sprecher():
                jetzt = self.sekunden - 0.1  # so lange meldet der Filter nach dem letzten Wort noch Sprache
                if self.zuletzt is not None and jetzt - self.zuletzt >= 0.15:
                    self.pausen.append(jetzt - self.zuletzt)
                self.zuletzt = jetzt

    def _sprecher(self) -> bool:
        """Ist das der Lautstaerke nach noch dieselbe Stimme?"""
        import numpy as np
        jetzt = max(self.pegel)
        if self.stimme and max(self.stimme) < LEISE * jetzt:  # bisher war es nur der Fernseher, jetzt spricht jemand am Geraet
            self.stimme, self.pausen, self.zuletzt, self.ab = [], [], None, max(0.0, self.sekunden - 0.4)
        if len(self.stimme) >= 10 and jetzt < LEISE * float(np.percentile(self.stimme, 80)):
            return False
        self.stimme.append(jetzt)
        return True

    def ausschnitt(self) -> bytes:
        """Nur der Satz selbst, ohne das, was davor und danach im Hintergrund lief"""
        return bytes(self.ton[int(self.ab * 16000) * 2:int(((self.zuletzt or self.sekunden) + 0.25) * 16000) * 2])

    @property
    def pause(self) -> float:
        return self.sekunden - self.zuletzt if self.zuletzt is not None else 0.0

    async def fertig(self) -> tuple | None:
        """Ergebnis von erkennen, wenn der Satz zu Ende ist; ('',) wenn niemand spricht; sonst None"""
        if self.zuletzt is None:
            return ('',) if self.sekunden > OHNE_WORT else None
        zu_lang = self.sekunden > HOECHSTENS
        if self.pause >= PROBE and self.versuch_bei != self.zuletzt:
            self.schluss()
            self.versuch, self.versuch_bei = asyncio.create_task(self.erkennen(self.ausschnitt())), self.zuletzt
        if self.versuch_bei != self.zuletzt:
            return await self.erkennen(self.ausschnitt()) if zu_lang else None
        if self.pause >= self.weise.warten or zu_lang:
            erg = await self.versuch
            return erg if zu_lang or self.pause >= UNFERTIG or not OFFEN.search(erg[0].rstrip(' .!?')) else None
        if self.pause >= KURZ and self.versuch.done() and not self.versuch.cancelled() and not self.versuch.exception():
            if FERTIG.search(self.versuch.result()[0].rstrip(' .!?')):
                return self.versuch.result()
        return None

    def schluss(self) -> None:
        if self.versuch and not self.versuch.done():
            self.versuch.cancel()


class HomeAssistant:
    """Einzelne Fragen an Home Assistant, mit dem Zugang der Live-Verbindung"""
    def __init__(self, zuhause):
        self.zuhause = zuhause

    async def verbinden(self):
        from websockets.asyncio.client import connect
        if not self.zuhause.adresse:
            raise Fehler('Dafür braucht es die Live-Verbindung zu Home Assistant, siehe „System“.')
        ws = await connect('ws' + self.zuhause.adresse.removeprefix('http') + '/api/websocket', max_size=2 ** 25, open_timeout=10, close_timeout=2, proxy=None)
        try:
            await asyncio.wait_for(ws.recv(), 10)
            await ws.send(json.dumps({'type': 'auth', 'access_token': self.zuhause.schluessel}))
            if json.loads(await asyncio.wait_for(ws.recv(), 10)).get('type') != 'auth_ok':
                raise Fehler('Home Assistant nimmt den Zugangsschlüssel nicht an.')
        except BaseException:
            await ws.close()
            raise
        return ws

    async def fragen(self, *fragen: tuple[str, dict]) -> list:
        ws, out = await self.verbinden(), []
        try:
            for nr, (art, mehr) in enumerate(fragen, 1):
                await ws.send(json.dumps({'id': nr, 'type': art, **mehr}))
                while (r := json.loads(await asyncio.wait_for(ws.recv(), 30))).get('id') != nr:
                    pass
                if not r.get('success'):
                    raise RuntimeError(f"{art}: {(r.get('error') or {}).get('message')}")
                out.append(r.get('result'))
        finally:
            await ws.close()
        return out

    async def eintrag(self, kennung: str, aus: bool) -> None:
        await self.fragen(('config_entries/disable', {'entry_id': kennung, 'disabled_by': 'user' if aus else None}))

    async def geraete(self) -> list[dict]:
        """Alle Sprachgeraete mit ESPHome"""
        ents, devs, raeume = await self.fragen(('config/entity_registry/list', {}), ('config/device_registry/list', {}), ('config/area_registry/list', {}))
        devs, raeume = {d['id']: d for d in devs}, {r['area_id']: r['name'] for r in raeume}
        out = []
        for e in ents:
            if e['entity_id'].startswith('assist_satellite.') and e.get('platform') == 'esphome' and not e.get('disabled_by') and (d := devs.get(e.get('device_id'))):
                out.append({'eintrag': e['config_entry_id'], 'geraet': d['id'], 'name': d.get('name_by_user') or d.get('name') or 'Sprachgerät', 'raum': raeume.get(e.get('area_id') or d.get('area_id'), '')})
        return sorted(out, key=lambda x: x['name'].lower())

    async def assistent(self, geraet: str) -> str:
        """Der Sprachassistent, der in Home Assistant fuer dieses Geraet gewaehlt ist"""
        ents, zust, p = await self.fragen(('config/entity_registry/list', {}), ('get_states', {}), ('assist_pipeline/pipeline/list', {}))
        wahl = next((e['entity_id'] for e in ents if e.get('device_id') == geraet and e.get('translation_key') == 'pipeline' and e['entity_id'].startswith('select.')), None)
        name = next((z['state'] for z in zust if z['entity_id'] == wahl), 'preferred')
        return next((x['id'] for x in p['pipelines'] if x['name'] == name), p['preferred_pipeline'])

    async def antworten(self, ws, text: str, geraet: str, assistent: str, gespraech: str | None):
        await ws.send(json.dumps({'id': 1, 'type': 'assist_pipeline/run', 'start_stage': 'intent', 'end_stage': 'tts', 'pipeline': assistent,
                                  'input': {'text': text}, 'device_id': geraet, 'conversation_id': gespraech, 'timeout': 60}))
        while True:
            r = json.loads(await asyncio.wait_for(ws.recv(), 60))
            if r.get('type') == 'result' and not r.get('success'):
                raise RuntimeError(str(r.get('error')))
            if r.get('type') == 'event':
                yield r['event']['type'], r['event'].get('data') or {}
                if r['event']['type'] in ('run-end', 'error'):
                    return


class Satellit:
    """Ein direkt verbundenes Geraet"""
    def __init__(self, daten: dict, alle: Satelliten):
        self.d, self.alle, self.ha = daten, alle, alle.ha
        self.stand, self.c, self.lauf, self.ton, self.abmelden = 'verbindet', None, None, asyncio.Queue(), None
        self.gespraech, self.gespraech_zeit, self.letzter = None, 0.0, None
        self.weg = asyncio.Event()
        self.aufgabe = asyncio.create_task(self._dauernd())

    # ---------- Verbindung halten ----------
    async def _dauernd(self) -> None:
        from aioesphomeapi import InvalidEncryptionKeyAPIError, RequiresEncryptionAPIError
        while True:
            try:
                await self._verbinden()
                self.stand = 'verbunden'
                LOG.info('Sprachgeraet direkt verbunden')
                await self.weg.wait()
                self.stand = 'weg'
            except asyncio.CancelledError:
                raise
            except (InvalidEncryptionKeyAPIError, RequiresEncryptionAPIError):
                self.stand = 'schluessel'
                return  # erst nach einer neuen Eingabe wieder versuchen
            except Exception as e:  # noqa: BLE001
                self.stand = 'weg'
                LOG.warning('Sprachgeraet nicht erreichbar: %s', type(e).__name__)
            await self._auflegen()
            await asyncio.sleep(15)

    async def _verbinden(self) -> None:
        from aioesphomeapi import APIClient
        self.weg.clear()
        self.c = self.alle.client(self.d) if self.alle.client else APIClient(self.d['host'], 6053, None, noise_psk=self.d['schluessel'] or None, client_info='nexus-box')

        async def getrennt(_erwartet):
            self.weg.set()
        await asyncio.wait_for(self.c.connect(on_stop=getrennt, login=True), 30)
        await self.alle.eintrag_aus(self.d['eintrag'])
        try:
            await asyncio.sleep(self.alle.ruhe)
            self.abmelden = self.c.subscribe_voice_assistant(handle_start=self._start, handle_stop=self._stopp, handle_audio=self._hoeren)
            await asyncio.sleep(self.alle.ruhe / 2)
        finally:
            await self.alle.eintrag_an(self.d['eintrag'])

    async def _auflegen(self) -> None:
        await self._abbrechen()
        try:
            if self.abmelden and not self.weg.is_set():
                self.abmelden()
                await asyncio.sleep(0.2)
            if self.c:
                await asyncio.wait_for(self.c.disconnect(), 5)
        except Exception as e:  # noqa: BLE001 - die Gegenseite ist vielleicht schon weg
            LOG.debug('Auflegen: %r', e)
        self.abmelden = self.c = None

    async def beenden(self) -> None:
        """Geraet zurueck an Home Assistant"""
        hatte = self.abmelden is not None
        self.aufgabe.cancel()
        await asyncio.gather(self.aufgabe, return_exceptions=True)
        await self._auflegen()
        if hatte:
            await self.ha.fragen(('call_service', {'domain': 'homeassistant', 'service': 'reload_config_entry', 'service_data': {'entry_id': self.d['eintrag']}}))

    # ---------- Ein Satz ----------
    async def _start(self, _gespraech, _flags, _ton, wort) -> int:
        await self._abbrechen()
        self.ton = asyncio.Queue()
        self.lauf = asyncio.create_task(self._satz())
        return 0  # der Ton kommt ueber dieselbe Verbindung

    async def _abbrechen(self) -> None:
        if self.lauf and not self.lauf.done():
            self.lauf.cancel()
            await asyncio.gather(self.lauf, return_exceptions=True)

    async def _stopp(self, abbruch) -> None:
        if abbruch:
            await self._abbrechen()
        else:
            self.ton.put_nowait(None)

    async def _hoeren(self, daten, _zweiter=None) -> None:
        self.ton.put_nowait(daten)

    async def _satz(self) -> None:
        from aioesphomeapi import VoiceAssistantEventType as E
        ws, z, c = None, None, self.c

        def melden(art, daten=None):
            if not self.weg.is_set():
                c.send_voice_assistant_event(art, daten)
        verbinden = asyncio.create_task(self.ha.verbinden())
        try:
            await asyncio.sleep(0)  # erst die Zusage ans Geraet, dann die Ereignisse
            melden(E.VOICE_ASSISTANT_RUN_START)
            melden(E.VOICE_ASSISTANT_STT_START)
            z, erg, gemeldet = self.alle.zuhoerer(), None, False
            while erg is None:
                daten = await asyncio.wait_for(self.ton.get(), 10)
                if daten is None:
                    erg = await self.alle.erkennen(z.ausschnitt())
                    break
                z.dazu(daten)
                if z.zuletzt is not None and not gemeldet:
                    gemeldet = True
                    melden(E.VOICE_ASSISTANT_STT_VAD_START)
                erg = await z.fertig()
            t0 = time.monotonic()
            text = erg[0]
            melden(E.VOICE_ASSISTANT_STT_VAD_END)
            ws = await verbinden
            if not text:
                melden(E.VOICE_ASSISTANT_ERROR, {'code': 'stt-no-text-recognized', 'message': 'Nichts verstanden'})
                return
            self.alle.gehoert(erg)
            self.alle.lernen(z.pausen)
            melden(E.VOICE_ASSISTANT_STT_END, {'text': text})
            assistent = await self.alle.assistent(self.d['geraet'])
            basis, t_ton = self.alle.zuhause.adresse, None
            async for art, d in self.ha.antworten(ws, text, self.d['geraet'], assistent, self.gespraech if time.monotonic() - self.gespraech_zeit < 300 else None):
                if art == 'run-start' and (url := (d.get('tts_output') or {}).get('url')):
                    melden(E.VOICE_ASSISTANT_RUN_START, {'url': basis + url})
                elif art == 'intent-start':
                    melden(E.VOICE_ASSISTANT_INTENT_START)
                elif art == 'intent-progress' and d.get('tts_start_streaming'):
                    t_ton = t_ton or time.monotonic()
                    melden(E.VOICE_ASSISTANT_INTENT_PROGRESS, {'tts_start_streaming': '1'})
                elif art == 'intent-end':
                    aus = d['intent_output']
                    self.gespraech, self.gespraech_zeit = aus.get('conversation_id'), time.monotonic()
                    melden(E.VOICE_ASSISTANT_INTENT_END, {'conversation_id': self.gespraech or '', 'continue_conversation': '1' if aus.get('continue_conversation') else '0'})
                elif art == 'tts-start':
                    melden(E.VOICE_ASSISTANT_TTS_START, {'text': d.get('tts_input') or ''})
                elif art == 'tts-end':
                    t_ton = t_ton or time.monotonic()
                    melden(E.VOICE_ASSISTANT_TTS_END, {'url': basis + d['tts_output']['url']})
                elif art == 'error':
                    LOG.warning('Sprachgeraet: Home Assistant meldet %s', d.get('code'))
                    melden(E.VOICE_ASSISTANT_ERROR, {'code': str(d.get('code')), 'message': str(d.get('message'))})
            self.letzter = {'zeit': time.time(), 'gewartet': round(z.pause, 2), 'gesamt': round(z.pause + (t_ton or time.monotonic()) - t0, 2), 'pausen': [round(p, 2) for p in z.pausen]}
            LOG.info('Sprachgeraet: %.2f s gewartet, %.2f s bis zur Antwort, Pausen im Satz %s, wartet jetzt %.2f s', self.letzter['gewartet'], self.letzter['gesamt'], self.letzter['pausen'], self.alle.weise.warten)
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001 - das Geraet soll nie haengen bleiben
            LOG.warning('Sprachgeraet: %r', e)
            melden(E.VOICE_ASSISTANT_ERROR, {'code': 'nexus-box', 'message': 'Fehler in der Box'})
        finally:
            melden(E.VOICE_ASSISTANT_RUN_END)
            if z:
                z.schluss()
            if ws:
                await ws.close()
            else:
                verbinden.cancel()
                if (await asyncio.gather(verbinden, return_exceptions=True)) and not verbinden.cancelled() and not verbinden.exception():
                    await verbinden.result().close()


class Satelliten:
    def __init__(self, datei: Path | None, zuhause, stimmen=None, hoeren=None, stt_port: int = 0, vad: str | None = None):
        self.datei, self.zuhause, self.stimmen, self.hoeren, self.stt_port = datei, zuhause, stimmen, hoeren, stt_port
        self.vad = vad or os.environ.get('NEXUS_VAD_MODELL', '/app/silero_vad.onnx')
        self.ha, self.client, self.ruhe = HomeAssistant(zuhause), None, 2.0
        self.geraete: dict[str, dict] = {}
        self.aktiv: dict[str, Satellit] = {}
        self.gesperrt: list[str] = []            # Eintraege, die gerade ausgeschaltet sind; ueberlebt einen Absturz
        self.weise = Sprechweise()
        self._liste, self._liste_zeit, self._assistent, self._sperre = [], 0.0, {}, asyncio.Lock()
        self._start: asyncio.Task | None = None
        try:
            d = json.loads(datei.read_text()) if datei else {}
            self.geraete = {g['eintrag']: {k: str(g.get(k) or '') for k in ('eintrag', 'geraet', 'name', 'raum', 'host', 'schluessel')} for g in d.get('geraete') or []}
            self.gesperrt = [str(x) for x in d.get('gesperrt') or []]
            self.weise = Sprechweise(d.get('pausen') or [], d.get('pause') or 'lernen')
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            pass

    def _speichern(self) -> None:
        if self.datei:
            neu = self.datei.with_suffix('.neu')
            neu.touch(mode=0o600)
            neu.write_text(json.dumps({'geraete': list(self.geraete.values()), 'gesperrt': self.gesperrt, 'pause': self.weise.art, 'pausen': self.weise.pausen}, ensure_ascii=False))
            neu.replace(self.datei)

    # ---------- Starten und Beenden ----------
    def starten(self) -> None:
        if self.geraete or self.gesperrt:
            self._start = asyncio.create_task(self._los())

    async def _los(self) -> None:
        while not self.zuhause.bereit:  # Home Assistant startet vielleicht noch
            await asyncio.sleep(1)
        for k in list(self.gesperrt):  # die Box ist beim Verbinden abgestuerzt
            try:
                await self.eintrag_an(k)
            except Exception as e:  # noqa: BLE001
                LOG.warning('Eintrag in Home Assistant nicht wieder eingeschaltet: %r', e)
        for k, d in self.geraete.items():
            if k not in self.aktiv:
                self.aktiv[k] = Satellit(d, self)

    async def stoppen(self) -> None:
        if self._start:
            self._start.cancel()
        alle, self.aktiv = list(self.aktiv.values()), {}
        for r in await asyncio.gather(*(asyncio.wait_for(s.beenden(), 7) for s in alle), return_exceptions=True):
            if isinstance(r, Exception):
                LOG.warning('Sprachgeraet nicht sauber zurueckgegeben: %r', r)

    async def eintrag_aus(self, k: str) -> None:
        self.gesperrt = [*{*self.gesperrt, k}]
        self._speichern()
        await self.ha.eintrag(k, True)

    async def eintrag_an(self, k: str) -> None:
        for versuch in range(5):
            try:
                await asyncio.shield(self.ha.eintrag(k, False))
                break
            except Exception:  # noqa: BLE001
                if versuch == 4:
                    raise
                await asyncio.sleep(2)
        self.gesperrt = [x for x in self.gesperrt if x != k]
        self._speichern()

    # ---------- Zuhoeren ----------
    def zuhoerer(self) -> Zuhoerer:
        return Zuhoerer(self.vad, self.weise, self.erkennen)

    async def erkennen(self, ton: bytes) -> tuple:
        """-> (Text, Stimmabdruck, Sekunden, Dauer); ohne Parakeet ueber den Hoer-Dienst der Box, der vergleicht die Stimme selbst"""
        if not ton:
            return ('',)
        form, t = [16000, 2, 1], time.time()
        if self.hoeren and self.hoeren.aktiv:
            text, abdruck = await asyncio.gather(self.hoeren.erkennen(ton, form), asyncio.to_thread(self.stimmen.abdruck, ton[:960000], *form), return_exceptions=True)
            if isinstance(text, BaseException):
                raise text
            return (text, *(abdruck if not isinstance(abdruck, BaseException) else (None, 0.0)), time.time() - t)
        from wyoming.asr import Transcript
        from wyoming.audio import AudioChunk, AudioStart, AudioStop
        from wyoming.client import AsyncTcpClient
        async with AsyncTcpClient('127.0.0.1', self.stt_port) as c:
            await c.write_event(AudioStart(16000, 2, 1).event())
            for i in range(0, len(ton), 32000):
                await c.write_event(AudioChunk(16000, 2, 1, ton[i:i + 32000]).event())
            await c.write_event(AudioStop().event())
            while ev := await asyncio.wait_for(c.read_event(), 30):
                if Transcript.is_type(ev.type):
                    return (Transcript.from_event(ev).text.strip(),)
        raise RuntimeError('Spracherkennung hat aufgelegt')

    def gehoert(self, erg: tuple) -> None:
        if len(erg) == 4 and self.stimmen:
            self.stimmen.dauer.append(erg[3])
            self.stimmen.gehoert(erg[0], erg[1], erg[2])

    def lernen(self, pausen) -> None:
        if self.weise.merken(pausen):
            try:
                self._speichern()
            except OSError as e:
                LOG.warning('Pausen nicht gespeichert: %s', e)

    async def assistent(self, geraet: str) -> str:
        """In Home Assistant gewaehlter Assistent; hoechstens eine Minute alt, erneuert wird nebenbei"""
        wert, zeit = self._assistent.get(geraet, (None, 0.0))

        async def holen():
            self._assistent[geraet] = (await self.ha.assistent(geraet), time.monotonic())
        if wert is None:
            await holen()
        elif time.monotonic() - zeit > 60:
            self._assistent[geraet] = (wert, time.monotonic())
            self._neben = asyncio.create_task(holen())
            self._neben.add_done_callback(lambda t: t.cancelled() or t.exception())
        return self._assistent[geraet][0]

    # ---------- Webseite ----------
    async def liste(self) -> dict:
        moeglich = bool(self.stimmen) and Path(self.vad).exists()
        if moeglich and self.zuhause.bereit and time.monotonic() - self._liste_zeit > 30 or not self._liste_zeit and self.zuhause.bereit:
            self._liste_zeit = time.monotonic()
            try:
                self._liste = await self.ha.geraete()
            except Exception as e:  # noqa: BLE001
                LOG.warning('Sprachgeraete nicht lesbar: %r', e)
        return {'moeglich': moeglich, 'live': self.zuhause.bereit, 'frei': [{k: g[k] for k in ('eintrag', 'name', 'raum')} for g in self._liste if g['eintrag'] not in self.geraete],
                'verbunden': [{**{k: g[k] for k in ('eintrag', 'name', 'raum', 'host')}, 'stand': self.aktiv[e].stand if e in self.aktiv else 'verbindet', 'letzter': self.aktiv[e].letzter if e in self.aktiv else None} for e, g in self.geraete.items()],
                'pause': {'art': self.weise.art, 'warten': self.weise.warten, 'gemessen': len(self.weise.pausen), 'genug': Sprechweise.GENUG}}  # Schluessel werden nie herausgegeben

    async def verbinden(self, eintrag, host, schluessel) -> None:
        import base64
        import binascii
        host, schluessel = str(host or '').strip(), ''.join(str(schluessel or '').split())
        if not HOST.fullmatch(host):
            raise Fehler('Bitte die Adresse des Sprachgeräts eingeben, zum Beispiel 192.168.1.60.')
        try:
            if schluessel and len(base64.b64decode(schluessel, validate=True)) != 32:
                raise ValueError
        except (binascii.Error, ValueError):
            raise Fehler('Der Schlüssel des Geräts stimmt nicht. Er hat 44 Zeichen und endet mit „=“.') from None
        async with self._sperre:
            g = next((x for x in await self.ha.geraete() if x['eintrag'] == eintrag), None)
            if not g:
                raise Fehler('Dieses Sprachgerät kennt Home Assistant nicht.')
            if alt := self.aktiv.pop(eintrag, None):
                await alt.beenden()
            self.geraete[eintrag] = {**g, 'host': host, 'schluessel': schluessel}
            self._speichern()
            self.aktiv[eintrag] = Satellit(self.geraete[eintrag], self)

    async def trennen(self, eintrag: str) -> None:
        async with self._sperre:
            if self.geraete.pop(eintrag, None):
                self._speichern()
            if s := self.aktiv.pop(eintrag, None):
                await s.beenden()

    def pause(self, art) -> None:
        if art not in PAUSEN:
            raise Fehler('Diese Wartezeit gibt es nicht.')
        self.weise.art = art
        self._speichern()

    def vergessen(self) -> None:
        self.weise.pausen = []
        self._speichern()
