"""Welche Spracherkennung? Whisper laeuft als eigenes Programm (Karte oder Prozessor), Parakeet rechnet hier in der Box auf dem Prozessor.

Parakeet ist voreingestellt und wird beim ersten Start im Hintergrund geladen. Bis dahin, und falls etwas nicht klappt, hoert Whisper, das immer bereitsteht.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import tempfile
import threading
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

import httpx

from .hardware import Fehler, Hardware

LOG = logging.getLogger('nexus_kern')
ORDNER = 'parakeet-tdt-0.6b-ultra-int8'
QUELLE = 'https://huggingface.co/csukuangfj/sherpa-onnx-nemo-parakeet-tdt-0.6b-ultra-int8/resolve/4b0343cafa24552cee726dedd0c36d7aaf97d87d/'
DATEIEN = [(n, QUELLE + n, g, s, 'Parakeet') for n, g, s in (
    ('tokens.txt', 93939, 'd58544679ea4bc6ac563d1f545eb7d474bd6cfa467f0a6e2c1dc1c7d37e3c35d'),
    ('joiner.int8.onnx', 6355277, '8a71aaccfdba3d451775507a889afd2257d2e754463fd81095a8c8f290f924c2'),
    ('decoder.int8.onnx', 11845274, '1fab98fe6c12aded87d2da66272cc9e148d0a0044ce3850a12fe56302ec4a922'),
    ('encoder.int8.onnx', 653312951, '11c856ea0e80397aeff33bdb14ff80e7adf67d331da1797626a9c57b16aa1250'))]
EINER = ['', 'ein', 'zwei', 'drei', 'vier', 'fünf', 'sechs', 'sieben', 'acht', 'neun']
KLEINE = {**{w: i for i, w in enumerate(EINER) if w}, 'eins': 1, 'zehn': 10, 'elf': 11, 'zwölf': 12, 'dreizehn': 13, 'vierzehn': 14, 'fünfzehn': 15, 'sechzehn': 16, 'siebzehn': 17, 'achtzehn': 18, 'neunzehn': 19,
          **{(e and e + 'und') + z: 10 * (n + 2) + i for n, z in enumerate(('zwanzig', 'dreißig', 'vierzig', 'fünfzig', 'sechzig', 'siebzig', 'achtzig', 'neunzig')) for i, e in enumerate(EINER)}}


def _klein(w: str) -> int | None:
    return (int(w) if len(w) <= 2 else None) if w.isdigit() else KLEINE.get(w)


def _zahl(w: str) -> int | None:
    """„dreizehnhundertvier“ -> 1304, „tausendreihundert“ (verschlucktes d) -> 1300; None = keine Zahl ab hundert"""
    vorn, da, rest = w.partition('tausend')
    if da:
        a = _klein(vorn) if vorn else 1
        rest = rest.removeprefix('und')
        for r in (rest, 'd' + rest):
            b = 0 if not r else _klein(r) if _klein(r) is not None else _zahl(r)
            if a and b is not None and b < 1000:
                return a * 1000 + b
        return None
    vorn, da, rest = w.partition('hundert')
    a, b = _klein(vorn) if vorn else 1, _klein(rest.removeprefix('und')) if rest else 0
    return a * 100 + b if da and a and b is not None else None


def zahlen(text: str) -> str:
    """Parakeet schreibt grosse Zahlen oft aus: „tausend dreihundertvier“ oder „13hundertvier“ -> „1304“. Musikfolgen findet man nur mit Ziffern."""
    text = re.sub(r'\b(\d{1,3})\.(\d{3})\b(?![.\d])', r'\1\2', text)
    teile, out, i = re.split(r'(\W+)', text), [], 0  # Woerter auf geraden Stellen, dazwischen die Trennzeichen
    while i < len(teile):
        for n in (4, 3, 2, 1) if i % 2 == 0 else ():
            worte = [w.lower() for w in teile[i:i + 2 * n:2]]
            if len(worte) < n or any(x != ' ' for x in teile[i + 1:i + 2 * n - 1:2]) or worte == ['tausend'] or not all(_klein(w) or _zahl(w) for w in worte if w != 'und') or 'und' in (worte[0], worte[-1]):
                continue
            if (z := _zahl(''.join(worte))) is not None:
                out.append(str(z))
                i += 2 * n - 1
                break
        else:
            out.append(teile[i])
            i += 1
    return ''.join(out)


GESAMT = sum(d[2] for d in DATEIEN)
NAME = 'Parakeet Ultra'
SPEICHER = 1.5e9  # so viel muss frei sein, damit die Box von selbst Parakeet startet


# Uebliche Befehlswoerter: zusammen mit den Namen aus dem Haus hoert Parakeet sie eher und rutscht seltener ins Englische
UHR = ['wie viel Uhr', 'viel Uhr', 'Uhr']  # sonst wird daraus leicht ein kurzer Raumname wie „Flur“
BEFEHLE = ('Schalte Mach Öffne Schließe Stell Spiel Welche Wieviel Wie Was Wo Ist Wird Wetter Timer Minuten Prozent Grad einschalten ausschalten anmachen ausmachen öffnen schließen '
           'runter hoch heller dunkler lauter leiser wieder bitte alle Licht Lichter Lampe Lampen Rollo Heizung Temperatur Fenster Musik Radio morgen heute danke').split()
MUSIKWOERTER = ['Spiel', 'Spiele', 'was von', 'abspielen', 'Radio', 'Kannst du']
MAX_WOERTER = 400


def woerter(namen) -> list[str]:
    """Befehlswoerter und die einzelnen Woerter aus Raum- und Geraetenamen, nur Buchstaben"""
    aus = dict.fromkeys(BEFEHLE)
    for name in namen:
        aus.update(dict.fromkeys(w for w in re.findall(r'[A-Za-zÄÖÜäöüß]+', name or '') if 3 <= len(w) <= 30 and not w.isupper()))
    return list(aus)[:MAX_WOERTER]


def uhrzeit(text: str) -> str:
    """„Wie Flur haben wir?“ ergibt nie Sinn: schnell gesprochenes „viel Uhr“"""
    text = re.sub(r'^(wie),? (?:für|führ|fuhr|vier) (?=haben wir(?: (?:gerade|jetzt|denn|es))*\W*$)', r'\1 viel Uhr ', text, flags=re.I)
    return re.sub(r'\b(wie),? (?:viel )?flur (?=(haben|hatten|ist|war)\b)', r'\1 viel Uhr ', text, flags=re.I)


# Verhoerer, die als Satz an die Box nie Sinn ergeben. Nur so eng, dass kein normaler Satz getroffen wird.
VERHOERT = [(re.compile(a, re.I), b) for a, b in (
    (r'^schaut? (ihn|sie|es|das|die|den)((?: \w+){0,4} (?:aus|ein))(?=[.!?]*$)', r'Schalt \1\2'),
    (r'^erzählen wir (?=(?:bitte )?(?:eine?n?|was|etwas)\b)', 'Erzähl mir '),
    (r'^wie lang ist es (?=(?:im|in der|in)\b)', 'Wie warm ist es '),
    (r'^((?:schließe?|öffne|mach) (?:bitte )?)das (?:fall|voll)\b', r'\1das Rollo'),
    (r'\b(?:stell?|stehl) ?(?:am|lamp) ?(?:höhe|pö) (?=auf\b)', 'Stehlampe '))]


def verhoert(text: str) -> str:
    for muster, richtig in VERHOERT:
        text = muster.sub(richtig, text)
    return text


def lauter(x):
    """Sprachgeraete liefern oft sehr leisen Ton. Auf gleiche Lautstaerke gebracht, versteht Parakeet ihn besser; Stille bleibt Stille."""
    spitze = float(abs(x).max()) if len(x) else 0.0
    return x * (0.5 / spitze) if 0.005 < spitze < 0.5 else x


def _frei() -> int | None:
    """Verfuegbarer Arbeitsspeicher in Byte"""
    try:
        return next(int(z.split()[1]) * 1024 for z in Path('/proc/meminfo').read_text().splitlines() if z.startswith('MemAvailable:'))
    except (OSError, StopIteration, ValueError, IndexError):
        return None


def _starten(ordner: Path):
    import sherpa_onnx
    kerne = max(1, min(6, (os.cpu_count() or 2) // 2))
    teile = [z.rsplit(' ', 1)[0] for z in (ordner / 'tokens.txt').read_text(encoding='utf-8').split('\n') if z]
    vokabeln = Path(tempfile.mkdtemp()) / 'bpe.vocab'  # die Reihenfolge der Wortteile ist zugleich ihre Haeufigkeit
    vokabeln.write_text(''.join(f'{t}\t{-i}\n' for i, t in enumerate(teile)), encoding='utf-8')
    return sherpa_onnx.OfflineRecognizer.from_transducer(
        decoding_method='modified_beam_search', hotwords_score=3.0, modeling_unit='bpe', bpe_vocab=str(vokabeln),
        encoder=str(ordner / 'encoder.int8.onnx'), decoder=str(ordner / 'decoder.int8.onnx'), joiner=str(ordner / 'joiner.int8.onnx'),
        tokens=str(ordner / 'tokens.txt'), num_threads=kerne, model_type='nemo_transducer')


class Hoeren:
    def __init__(self, datei: Path | None, modelle: Path, http: httpx.AsyncClient | None = None, starten=_starten, speicher=_frei):
        self.datei, self.modelle, self.starten, self.speicher = datei, Path(modelle) / ORDNER, starten, speicher
        self.namen = lambda: ()  # Raum- und Geraetenamen, setzt server.py
        self.musik = None  # musiknamen.Musiknamen, setzt server.py
        self.berichtigen = lambda text: text  # Autokorrektur mit den Namen aus dem Haus, setzt server.py
        self.http = http or httpx.AsyncClient(timeout=60, follow_redirects=True)
        self.wahl, self.programm, self._sperre = 'parakeet', None, threading.Lock()
        self.laedt, self.geladen, self.text, self.fehler = False, 0, '', ''
        self._aufgabe: asyncio.Task | None = None
        try:
            if datei and json.loads(datei.read_text()).get('wahl') == 'whisper':
                self.wahl = 'whisper'
        except (OSError, ValueError, AttributeError):
            pass

    @property
    def aktiv(self) -> bool:
        """Hoert gerade Parakeet zu?"""
        return self.wahl == 'parakeet' and self.programm is not None

    def _da(self) -> bool:
        return all(Hardware._da(self, d) for d in DATEIEN)

    def _speichern(self) -> None:
        if self.datei:
            neu = self.datei.with_suffix('.neu')
            neu.write_text(json.dumps({'wahl': self.wahl}))
            neu.replace(self.datei)

    async def bereitstellen(self) -> None:
        """Beim Start der Box: gewaehltes Parakeet laden. Bis dahin und bei Fehlern hoert Whisper."""
        if self.wahl != 'parakeet' or self.laedt or self.aktiv:
            return
        if (frei := self.speicher()) is not None and frei < SPEICHER:
            self.fehler = 'Für Parakeet ist gerade zu wenig Arbeitsspeicher frei. Es hört Whisper zu.'
            LOG.warning('Parakeet nicht gestartet: nur %.1f GB Arbeitsspeicher frei', frei / 1e9)
            return
        await self._los()

    def waehlen(self, wahl) -> None:
        if wahl not in ('whisper', 'parakeet'):
            raise Fehler('Diese Spracherkennung gibt es hier nicht.')
        if self.laedt:
            raise Fehler('Es wird gerade schon geladen.')
        self.fehler = ''
        if wahl == 'whisper':
            self.wahl, self.programm = 'whisper', None
            self._speichern()
        elif not self.aktiv:
            self.laedt = True
            self._aufgabe = asyncio.create_task(self._los())

    async def _los(self) -> None:
        self.laedt, self.geladen = True, 0
        try:
            self.modelle.mkdir(parents=True, exist_ok=True)
            for d in DATEIEN:
                if not Hardware._da(self, d):
                    self.text = 'Lädt Parakeet herunter …'
                    await Hardware._laden(self, d)
                else:
                    self.geladen += d[2]
            self.text = 'Startet Parakeet …'
            programm = await asyncio.to_thread(self.starten, self.modelle)
            await asyncio.to_thread(self._rechnen, programm, bytes(32000), 16000, 2, 1)  # eine Sekunde Stille: laeuft es wirklich?
            self.programm, self.wahl = programm, 'parakeet'
            self._speichern()
            LOG.info('Spracherkennung: Parakeet')
        except Fehler as e:
            self.fehler = str(e)
        except httpx.HTTPError as e:
            LOG.warning('Parakeet: %r', e)
            self.fehler = 'Das Herunterladen wurde unterbrochen. Noch einmal versuchen macht an derselben Stelle weiter.'
        except Exception as e:  # noqa: BLE001 - ohne Parakeet hoert eben Whisper
            LOG.warning('Parakeet laeuft nicht: %r', e)
            self.fehler = 'Parakeet ließ sich nicht starten. Reichen Festplatte und Arbeitsspeicher? Es hört weiter Whisper zu.'
        finally:
            self.laedt, self.text = False, ''

    def _rechnen(self, programm, ton: bytes, rate: int, breite: int, kanaele: int) -> str:
        import numpy as np
        if breite != 2:
            raise ValueError(f'Ton mit {breite * 8} Bit wird nicht unterstuetzt')
        x = np.frombuffer(ton[:len(ton) // (2 * kanaele) * 2 * kanaele], np.int16).astype(np.float32) / 32768
        if kanaele > 1:
            x = x.reshape(-1, kanaele).mean(axis=1)
        with self._sperre:  # zwei Sprachgeraete zugleich: nacheinander, das geht schneller
            s = programm.create_stream(hotwords='/'.join(woerter(self.namen()) + UHR))
            s.accept_waveform(rate, lauter(x))
            programm.decode_stream(s)
            text = verhoert(uhrzeit(zahlen(' '.join(s.result.text.split()))))
            if self.musik and self.musik.gemeint(text):  # dasselbe Modell hoert noch einmal zu, jetzt mit Musiknamen als Hilfe
                s = programm.create_stream(hotwords='/'.join([*self.musik.hilfe, *MUSIKWOERTER]))
                s.accept_waveform(rate, lauter(x))
                programm.decode_stream(s)
                return self.musik.richtig(text, zahlen(' '.join(s.result.text.split())))
        try:
            return self.berichtigen(text)
        except Exception as e:  # noqa: BLE001 - lieber unberichtigt als gar nicht gehoert
            LOG.warning('Autokorrektur: %r', e)
            return text

    async def erkennen(self, ton: bytes, form: list[int]) -> str:
        return await asyncio.to_thread(self._rechnen, self.programm, ton, *form)

    @staticmethod
    def version() -> str:
        try:
            return 'Ultra 0.6B, sherpa-onnx ' + version('sherpa-onnx')
        except PackageNotFoundError:
            return 'Ultra 0.6B'

    def stand(self) -> dict:
        return {'wahl': 'parakeet' if self.aktiv else 'whisper', 'laedt': self.laedt, 'text': self.text, 'fehler': self.fehler,
                'geladen': self.geladen, 'gesamt': GESAMT, 'da': self._da()}
