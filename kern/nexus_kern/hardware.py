"""Erster Schritt der Einrichtung: Womit soll die Box rechnen? Laedt danach die passenden Modelle und laesst den Helfer
die uebrigen Teile starten. Der Kern selbst kann Docker nicht steuern, er legt nur ein festes Wort in /steuerung ab."""
from __future__ import annotations

import asyncio
import hashlib
import io
import json
import logging
import os
import platform
import re
import shutil
import time
import wave
from pathlib import Path

import httpx

from .modelle import karte as werte_der_karte

LOG = logging.getLogger('nexus_kern')
HF = 'https://huggingface.co/'
TREIBER, TREIBER_HOEREN = 570, 580  # fuer das Sprachmodell; fuer die Spracherkennung auf der Karte
TRUENAS = ' Bei TrueNAS geht das unter „Apps“, „Configuration“, „Settings“, „Install NVIDIA Drivers“. Danach hier noch einmal prüfen.'
BEFEHL = 'curl -fsSLO https://raw.githubusercontent.com/Trunks1982/nexus-box/main/treiber.sh && bash treiber.sh'
KARTEN = ('amd', 'nvidia', 'prozessor')
ALLE = KARTEN + ('nvidia570', 'nvidiacpu', 'amdcpu')  # diese Varianten waehlt die Box selbst
GB = 1e9
BEIDES, NUR_MODELL = 5.8 * GB, 3.9 * GB  # so viel Speicher braucht die Karte fuer Modell + Spracherkennung bzw. nur das Modell
FRIST = 3600  # laenger braucht der Helfer fuer keinen Schritt
HOEREN = [('ggml-large-v3-turbo-q8_0.bin', HF + 'ggerganov/whisper.cpp/resolve/main/ggml-large-v3-turbo-q8_0.bin', 874188075,
           '317eb69c11673c9de1e1f0d459b253999804ec71ac4c23c17ecf5fbe24e259a1', 'Spracherkennung'),
          ('ggml-silero-v6.2.0.bin', HF + 'ggml-org/whisper-vad/resolve/main/ggml-silero-v6.2.0.bin', 885098,
           '2aa269b785eeb53a82983a20501ddf7c1d9c48e33ab63a41391ac6c9f7fb6987', 'Sprachfilter')]
GROSS = ('Qwen3.5-4B-Q4_K_M.gguf', HF + 'unsloth/Qwen3.5-4B-GGUF/resolve/main/Qwen3.5-4B-Q4_K_M.gguf', 2740937888,
         '00fe7986ff5f6b463e62455821146049db6f9313603938a70800d1fb69ef11a4', 'Sprachmodell')
KLEIN = ('Qwen3.5-2B-Q4_K_M.gguf', HF + 'unsloth/Qwen3.5-2B-GGUF/resolve/main/Qwen3.5-2B-Q4_K_M.gguf', 1280835840,
         'aaf42c8b7c3cab2bf3d69c355048d4a0ee9973d48f16c731c0520ee914699223', 'Sprachmodell')
TEXTE = {
    'docker': 'Der Helfer erreicht Docker nicht. Bei Podman muss DOCKER_SOCK auf die Podman-Schnittstelle zeigen (siehe README).',
    'pakete': 'Die Programme ließen sich nicht herunterladen. Ist das Internet da und genug Platz auf der Festplatte?',
    'amd': 'Mit dieser Karte ließ sich die Box nicht starten. Steckt wirklich eine AMD- oder Intel-Karte im Rechner?',
    'nvidia': 'Mit der NVIDIA-Karte ließ sich die Box nicht starten. Meist fehlt der Treiber oder das NVIDIA Container Toolkit (siehe README).',
    'hoeren': 'Die Spracherkennung läuft auf dieser Karte nicht.',
    'toolkit': 'Der NVIDIA-Treiber ist da, aber Container kommen noch nicht an die Karte. Es fehlt das NVIDIA Container Toolkit, oder es ist nicht fertig eingerichtet.',
    'prozessor': 'Die Box ließ sich nicht starten. Mehr steht im Protokoll des Helfers.',
}


class Fehler(Exception):
    """Mit einem Text, der so auf der Webseite stehen darf. hilfe: das Skript fuer den NVIDIA-Treiber kann es beheben."""
    def __init__(self, text: str, hilfe: bool = False):
        super().__init__(text)
        self.hilfe = hilfe


def gefunden(pci: str = '/sys/bus/pci/devices') -> list[str]:
    """Welche Hersteller von Grafikkarten stecken im Rechner?"""
    out = set()
    for d in Path(pci).glob('*'):
        try:
            if (d / 'class').read_text().startswith('0x03'):
                out.add({'0x10de': 'nvidia', '0x1002': 'amd', '0x8086': 'intel'}.get((d / 'vendor').read_text().strip(), ''))
        except OSError:
            pass
    return sorted(out - {''})


def plan(karte: str, speicher: int | None) -> tuple[list[str], bool]:
    """-> (Varianten, die beste zuerst; kleines Modell?). Ob eine Variante wirklich laeuft, zeigt danach die Probe."""
    if karte == 'prozessor':
        return ['prozessor'], True
    cpu = 'amdcpu' if karte == 'amd' else 'nvidiacpu'
    if speicher and speicher < BEIDES:
        return [cpu], speicher < NUR_MODELL
    return ([karte, 'nvidia570', cpu] if karte == 'nvidia' else [karte, cpu]), False


def truenas() -> bool:
    return 'truenas' in platform.release().lower()


def pruefen(karte: str, sys: str = '/sys') -> str:
    """-> passende Variante. Fehlt etwas, das man vor dem Herunterladen merken kann? Treiber gehoeren zum Rechner, die Box installiert sie nicht."""
    if karte == 'amd' and not list(Path(sys).glob('class/drm/renderD*')):
        raise Fehler('Es ist keine Grafikkarte mit laufendem Treiber zu sehen. Ohne Karte geht es mit „nur der Prozessor“.')
    if karte == 'nvidia':
        if 'nvidia' not in gefunden(sys + '/bus/pci/devices'):
            raise Fehler('In diesem Rechner steckt keine NVIDIA-Karte.')
        try:
            version = (Path(sys) / 'module/nvidia/version').read_text().strip()
        except OSError:
            raise Fehler('Der NVIDIA-Treiber fehlt oder läuft nicht.' + (TRUENAS if truenas() else ''), not truenas()) from None
        nummer = re.match(r'\d+', version)
        if not nummer or int(nummer[0]) < TREIBER:
            raise Fehler(f'Der NVIDIA-Treiber ist zu alt: Version {version[:20]}, gebraucht wird {TREIBER} oder neuer.' + (' Neuere bringt ein Update von TrueNAS mit.' if truenas() else ''), not truenas())
        return 'nvidia' if int(nummer[0]) >= TREIBER_HOEREN else 'nvidia570'
    return karte


class Hardware:
    def __init__(self, datei: Path, steuerung: Path, modelle: Path, neustart, http: httpx.AsyncClient | None = None, sys: str = '/sys', hoeren: str = '', speicher=None):
        self.hoeren, self.speicher = hoeren, speicher or (lambda: (werte_der_karte() or {}).get('gesamt'))
        self.klein = False
        self.sys, self.hilfe = sys, False
        self.datei, self.steuerung, self.modelle, self.neustart = datei, steuerung, modelle, neustart
        self.http = http or httpx.AsyncClient(timeout=60, follow_redirects=True)
        self.karte: str | None = None    # fertig eingerichtet
        self.wunsch: str | None = None   # wird gerade eingerichtet
        self.fehler = self.text = ''
        self.geladen = self.gesamt = 0
        self._aufgabe: asyncio.Task | None = None
        try:
            d = json.loads(datei.read_text())
            self.klein = d.get('klein') is True
            self.karte, self.wunsch = (d.get(k) if d.get(k) in ALLE else None for k in ('karte', 'wunsch'))
        except (OSError, ValueError, AttributeError):
            pass

    def _speichern(self) -> None:
        neu = self.datei.with_suffix('.neu')
        neu.write_text(json.dumps({'karte': self.karte, 'wunsch': self.wunsch, 'klein': self.klein}))
        neu.replace(self.datei)

    @property
    def laeuft(self) -> bool:
        return bool(self._aufgabe and not self._aufgabe.done())

    def starten(self) -> None:
        """Beim Start des Kerns: eine unterbrochene Einrichtung weitermachen."""
        if self.wunsch:
            self._los()

    def waehlen(self, karte) -> None:
        if karte not in KARTEN:
            raise Fehler('Diese Auswahl gibt es nicht.')
        if self.laeuft:
            raise Fehler('Die Einrichtung läuft gerade schon.')
        self.wunsch = karte
        self._speichern()
        self._los()

    def _los(self) -> None:
        self.fehler, self.hilfe, self.text, self.geladen, self.gesamt = '', False, 'Einen Moment …', 0, 0
        self._aufgabe = asyncio.create_task(self._einrichten())

    async def _einrichten(self) -> None:
        karte = self.wunsch
        try:
            karte = pruefen(karte, self.sys)
            if not (self.steuerung / 'bereit').exists():
                for _ in range(20):  # beim allerersten Start ist der Helfer manchmal etwas spaeter fertig
                    await asyncio.sleep(1)
                    if (self.steuerung / 'bereit').exists():
                        break
                else:
                    raise Fehler(TEXTE['docker'])
            if karte.startswith('nvidia'):
                self.text = 'Prüfe die NVIDIA-Karte und lade dafür ein Programm. Das kann einige Minuten dauern …'
                ab = int(time.time())
                self._signal(f'{karte} pruefen')
                await self._warten(karte, ab, 'geprueft')
            varianten, klein = plan(karte, await asyncio.to_thread(self.speicher))
            LOG.info('Hardware: %s, kleines Modell: %s', varianten, klein)
            self._signal(f'{varianten[0]} laden')  # die Programme laedt der Helfer gleichzeitig
            dateien = [KLEIN if klein else GROSS] + ([] if varianten[0].endswith('cpu') or karte == 'prozessor' else HOEREN)
            offen = [d for d in dateien if not self._da(d)]
            self.gesamt = sum(d[2] for d in offen)
            if self.gesamt > shutil.disk_usage(self.modelle).free:
                raise Fehler(f'Der Platz auf der Festplatte reicht nicht. Die Modelle brauchen noch {self.gesamt / 1e9:.0f} GB.')
            for d in offen:
                self.text = f'Lade: {d[4]}'
                await self._laden(d)
            for v in varianten:
                self.text = 'Lade die Programme und starte sie. Das dauert beim ersten Mal einige Minuten …'
                ab = int(time.time())
                self._signal(f'{v} start')
                try:
                    await self._warten(v, ab)
                    if v.endswith('cpu') or v == 'prozessor' or await self._hoert():
                        karte = v
                        break
                    raise Fehler(TEXTE['hoeren'])
                except Fehler as e:
                    if v == varianten[-1] or str(e) == TEXTE['pakete']:
                        raise
                    LOG.warning('%s: %s Naechster Versuch.', v, e)
        except Fehler as e:
            self.fehler, self.hilfe = str(e), e.hilfe
        except (httpx.HTTPError, OSError) as e:
            LOG.warning('Einrichtung der Hardware: %r', e)
            self.fehler = 'Das Herunterladen wurde unterbrochen. Noch einmal versuchen macht an derselben Stelle weiter.'
        else:
            self.klein = klein
            self.karte, self.wunsch, self.text = karte, None, 'Fertig, die Box startet neu …'
            self._speichern()
            LOG.info('Eingerichtet fuer %s', karte)
            self.neustart()
            return
        self.text = ''
        self.wunsch = None  # nach einem Neustart nicht von selbst in denselben Fehler laufen
        self._speichern()

    def _signal(self, wort: str) -> None:
        neu = self.steuerung / 'karte.neu'
        neu.write_text(wort)
        neu.replace(self.steuerung / 'karte')

    async def _warten(self, karte: str, ab: int, ziel: str = 'fertig') -> None:
        ende = time.time() + FRIST
        while time.time() < ende:
            await asyncio.sleep(1)
            try:
                d = json.loads((self.steuerung / 'hardware.json').read_text())
            except (OSError, ValueError):
                continue
            if d.get('karte') != karte or d.get('zeit', 0) < ab or (self.steuerung / 'karte').exists():
                continue  # noch die Antwort auf das vorige Signal
            if d['zustand'] == ziel:
                return
            if d['zustand'] == 'fehler':
                raise Fehler(TEXTE.get(d['schritt'] if d['schritt'] != 'start' else re.sub(r'(570|cpu)$', '', karte), TEXTE['prozessor']), d['schritt'] == 'toolkit' and not truenas())
        raise Fehler('Der Helfer antwortet nicht.')

    def auf_karte(self) -> str:
        if not self.karte or self.karte == 'prozessor':
            return 'Alles läuft auf dem Prozessor.' if self.karte else ''
        return ('Das kleinere Sprachmodell' if self.klein else 'Sprachmodell') + (' läuft auf der Karte, die Spracherkennung auf dem Prozessor.' if self.karte.endswith('cpu') else ' und Spracherkennung laufen auf der Karte.')

    async def _hoert(self) -> bool:
        """Rechnet die Spracherkennung wirklich auf der Karte? Eine Sekunde Stille, ohne den Filter, der sie sonst aussortiert."""
        self.text = 'Prüfe die Spracherkennung auf der Karte …'
        b = io.BytesIO()
        with wave.open(b, 'wb') as w:
            w.setnchannels(1), w.setsampwidth(2), w.setframerate(16000), w.writeframes(bytes(32000))
        ende = time.time() + 60
        while time.time() < ende:
            try:
                r = await self.http.post(self.hoeren + '/inference', files={'file': ('ton.wav', b.getvalue(), 'audio/wav')}, data={'vad': 'false'}, timeout=30)
                if r.status_code == 200 and 'text' in r.json():
                    return True
            except (httpx.HTTPError, ValueError, AttributeError):
                pass
            await asyncio.sleep(2)
        return False

    # ---------- Modelle laden ----------
    def _da(self, d) -> bool:
        p = self.modelle / d[0]
        return p.exists() and p.stat().st_size == d[2]

    async def _laden(self, d) -> None:
        name, url, groesse, summe, _ = d
        teil = self.modelle / (name + '.teil')
        ab = teil.stat().st_size if teil.exists() else 0
        if ab > groesse:
            teil.unlink()
            ab = 0
        if ab < groesse:
            async with self.http.stream('GET', url, headers={'Range': f'bytes={ab}-'} if ab else {}) as r:
                r.raise_for_status()
                if ab and r.status_code != 206:  # der Anbieter faengt von vorn an
                    ab = 0
                vorher = self.geladen
                self.geladen = vorher + ab
                with teil.open('ab' if ab else 'wb') as f:
                    async for stueck in r.aiter_bytes(1 << 20):
                        f.write(stueck)
                        self.geladen += len(stueck)
        else:
            self.geladen += ab

        def pruefen() -> bool:
            with teil.open('rb') as f:
                return hashlib.file_digest(f, 'sha256').hexdigest() == summe
        self.text = f'Prüfe: {d[4]}'
        if not await asyncio.to_thread(pruefen):
            teil.unlink()
            raise Fehler('Eine Datei kam beschädigt an. Bitte noch einmal versuchen.')
        os.replace(teil, self.modelle / name)

    def stand(self) -> dict:
        da = gefunden(self.sys + '/bus/pci/devices')
        vorschlag = 'nvidia' if 'nvidia' in da else 'amd' if da else 'prozessor'
        return {'noetig': not self.karte, 'karte': self.karte and re.sub(r'(570|cpu)$', '', self.karte), 'auf_karte': self.auf_karte(), 'wunsch': self.wunsch, 'laeuft': self.laeuft, 'gefunden': da, 'vorschlag': vorschlag,
                'text': self.text, 'fehler': self.fehler, 'befehl': BEFEHL if self.hilfe else None, 'geladen': self.geladen, 'gesamt': self.gesamt}
