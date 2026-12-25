"""Stimmerkennung: sitzt zwischen Home Assistant (Wyoming-Protokoll) und Whisper und vergleicht die Stimme.

Whisper laeuft als whisper.cpp auf der Grafikkarte (HTTP) oder als Wyoming-Dienst auf dem Prozessor. Der Ton geht
unveraendert dorthin. Gespeichert werden nur Zahlenwerte je Person (Stimmprofil), nie Aufnahmen.
Faellt hier etwas aus, laeuft die Spracherkennung ohne Namen weiter.
"""
from __future__ import annotations

import asyncio
import io
import json
import logging
import re
import time
import wave
from collections import deque
from pathlib import Path

LOG = logging.getLogger('nexus_kern')
SAETZE = 6            # so viele Saetze zum Anlernen
MIN_SEKUNDEN = 1.0    # kuerzere Saetze taugen nicht zum Anlernen
UNBEKANNT = 'unbekannte Person'
MAX_DAZU = 30         # so viele bestaetigte Saetze je Geraet und Person
MERKEN = 600          # so lange laesst sich ein Satz noch zuordnen (Sekunden, nur im Speicher)
VERGLEICH = Path(__file__).parent / 'stimmen_vergleich.npz'  # Stimmabdruecke kuenstlicher Stimmen
KLAR = 3.5            # so viel mehr als die Vergleichsstimmen muss ein bestaetigter Klang passen (bei Vorgabe-Strenge)
MINDEST = 0.13        # hoechstens so weit darf die angelernte Stimme dafuer unter der Grenze liegen, sonst zaehlt nur noch der Raumklang
MAX_GERAETE = 4       # so viele verschieden klingende Geraete je Person


def _norm(s: str) -> str:
    return re.sub(r'\W+', ' ', s or '').strip().lower()


class Stimmen:
    def __init__(self, modell: str, datei: Path, schwelle: float = 0.53, abstand: float = 0.06):
        self.datei, self.schwelle, self.abstand = datei, schwelle, abstand
        self.profile: dict[str, list[list[list[float]]]] = {}  # Name -> je Geraet eine Gruppe von Saetzen
        self.dazu: dict[str, list[list[list[float]]]] = {}     # wie profile: bestaetigte Saetze ("Das war ich")
        self.frisch: list[dict] = []           # letzte Saetze zum Zuordnen: Zahlenwerte und Uhrzeit, kein Text, kein Ton
        self._nr = 0
        self._kohorte = self._mitte = None
        self._stand: dict = {}                 # ausgerechnete Vergleichswerte je Person und Geraet
        self.anlernen: dict | None = None      # {'name', 'werte', 'seit'}
        self.zuletzt: list[dict] = []          # letzte Saetze mit Sprecher (nur im Speicher)
        self.aktiv = True                      # Schalter auf der Webseite
        self.dauer: deque[float] = deque(maxlen=20)  # Sekunden je Spracherkennung
        self.modell = None
        try:
            import sherpa_onnx
            self.modell = sherpa_onnx.SpeakerEmbeddingExtractor(
                sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=modell, num_threads=2))
        except Exception as e:  # noqa: BLE001
            LOG.warning('Stimmerkennung aus: %s', e)
        try:
            d = json.loads(datei.read_text())
            if d.get('modell') == self.kennung():
                self.profile = {n: g if isinstance(g[0][0], list) else [g] for n, g in d['personen'].items() if g}
                self.dazu = {n: g for n, g in (d.get('dazu') or {}).items() if n in self.profile and len(g) == len(self.profile[n])}
            elif d:
                LOG.warning('Stimmprofile passen nicht zum Stimm-Modell, bitte neu anlernen')
        except (OSError, ValueError, KeyError):
            pass
        self._kohorte_laden()

    def _kohorte_laden(self) -> None:
        try:
            import numpy as np
            with np.load(VERGLEICH) as d:
                if str(d['modell']) == self.kennung():
                    c = d['werte'].astype(np.float32)
                    c /= np.linalg.norm(c, axis=1, keepdims=True)
                    self._mitte = c.mean(0)
                    c = c - self._mitte
                    self._kohorte = c / np.linalg.norm(c, axis=1, keepdims=True)
        except (ImportError, OSError, ValueError, KeyError) as e:
            LOG.warning('Vergleichsstimmen fehlen, Bestaetigtes wird nicht benutzt: %s', type(e).__name__)

    def kennung(self) -> str:
        return f'titanet-{self.modell.dim}' if self.modell else ''

    # ---------- Stimme -> Zahlen ----------
    def abdruck(self, ton: bytes, rate: int, breite: int, kanaele: int) -> tuple[list[float] | None, float]:
        """-> (Stimmabdruck, Sekunden Sprache ohne Stille)"""
        import numpy as np
        if not self.modell or breite != 2 or not ton or not (self.aktiv or self.anlernen):
            return None, 0.0
        x = np.frombuffer(ton[:len(ton) // (2 * kanaele) * 2 * kanaele], np.int16).astype(np.float32) / 32768
        if kanaele > 1:
            x = x.reshape(-1, kanaele)[:, 0].copy()
        n = rate * 30 // 1000
        if len(x) < 10 * n:
            return None, 0.0
        bloecke = x[:len(x) // n * n].reshape(-1, n)
        laut = np.sqrt((bloecke ** 2).mean(1))
        sekunden = float((laut > 0.12 * np.percentile(laut, 95)).sum() * n / rate)
        spitze = float(np.abs(x).max())
        if sekunden < 0.3 or spitze < 0.002:
            return None, 0.0
        x = x / spitze * 0.7  # Sprachgeraete liefern oft sehr leisen Ton, das Modell braucht ihn lauter
        s = self.modell.create_stream()
        s.accept_waveform(rate, x)
        s.input_finished()
        e = np.array(self.modell.compute(s))
        return (e / (np.linalg.norm(e) or 1)).tolist(), sekunden

    def vergleichen(self, e: list[float]) -> tuple[str | None, dict[str, float]]:
        import numpy as np
        werte = {}
        for name, gruppen in self.profile.items():  # das am besten passende Geraet zaehlt
            mitten = [np.mean(g, 0) for g in gruppen]
            werte[name] = max(float(np.dot(p / (np.linalg.norm(p) or 1), e)) for p in mitten)
        if not werte:
            return None, {}
        rang = sorted(werte.values(), reverse=True)
        bester = max(werte, key=werte.get)
        if rang[0] >= self.schwelle and (len(rang) < 2 or rang[0] - rang[1] >= self.abstand):
            return bester, werte
        klar = {n: w for n, w in self._klar(e).items() if werte[n] >= self.schwelle - MINDEST}  # nicht sicher: passt es zu Bestaetigtem?
        noetig = KLAR + (self.schwelle - 0.53) * 20
        rang = sorted(klar.values(), reverse=True)
        if not rang or rang[0] < noetig or (len(rang) > 1 and rang[0] - rang[1] < 1):
            return UNBEKANNT, werte
        bester = max(klar, key=klar.get)
        werte[bester] = max(werte[bester], min(0.95, self.schwelle + (rang[0] - noetig) * 0.02))
        return bester, werte

    def _oben(self, v) -> tuple[float, float]:
        import numpy as np
        x = np.sort(self._kohorte @ v)[-60:]
        return float(x.mean()), float(x.std()) or 1.0

    def _klar(self, e: list[float]) -> dict[str, float]:
        """Wie viel besser passt die Stimme zu den bestaetigten Saetzen als zu fremden Stimmen im gleichen Klang?

        Nur aehnlich zu sein reicht dabei nicht: Bestaetigte Saetze enthalten auch Hall und Rauschen des Raums, und so klingt dort jeder.
        """
        import numpy as np
        if self._kohorte is None or not any(any(g) for g in self.dazu.values()):
            return {}

        def rein(x):
            x = np.asarray(x) - self._mitte
            return x / (np.linalg.norm(x, axis=-1, keepdims=True) + 1e-9)

        def eins(x):
            return x / (np.linalg.norm(x) or 1)
        f = rein(e)
        m, s = self._oben(f)
        out = {}
        for name, gruppen in self.dazu.items():
            for i, neu in enumerate(gruppen):
                if not neu:
                    continue
                k = (name, i, len(neu), hash(neu[-1][0]))
                if k not in self._stand:
                    v = eins(0.4 * eins(rein(self.profile[name][i]).mean(0)) + 0.6 * eins(rein(neu).mean(0)))
                    self._stand[k] = (v, *self._oben(v))
                v, vm, vs = self._stand[k]
                r = float(v @ f)
                out[name] = max(out.get(name, -99.0), 0.5 * ((r - vm) / vs + (r - m) / s))
        return out

    # ---------- "Das war ich" ----------
    def _wegnehmen(self, x: dict) -> None:
        for gruppen in self.dazu.values():
            for g in gruppen:
                if x['e'] in g:
                    g.remove(x['e'])
        x['zugeordnet'] = None

    def zuordnen(self, nr: int, name: str | None) -> None:
        """Ein Satz wird einer Person zugeordnet (None: Zuordnung zuruecknehmen). ValueError mit Text fuer die Webseite."""
        import numpy as np
        x = next((x for x in self.frische() if x['nr'] == nr), None)
        if not x:
            raise ValueError('Dieser Satz ist nicht mehr gespeichert. Bitte einen neuen sprechen.')
        if name is not None and name not in self.profile:
            raise ValueError('Diese Person ist nicht angelernt.')
        if name is not None:
            roh = {n: [float(np.dot(np.mean(g, 0), x['e']) / (np.linalg.norm(np.mean(g, 0)) or 1)) for g in gr] for n, gr in self.profile.items()}
            anderer = max(roh, key=lambda n: max(roh[n]))
            if anderer != name and max(roh[anderer]) >= self.schwelle + 0.07 and max(roh[anderer]) - max(roh[name]) > 0.25:
                raise ValueError(f'Dieser Satz klingt eindeutig nach {anderer}. Er wurde nicht gelernt.')
        self._wegnehmen(x)
        if name is not None:
            gruppen = self.dazu.setdefault(name, [[] for _ in self.profile[name]])
            i = int(np.argmax(roh[name]))  # beim aehnlichsten Geraet, Handy und Sprachgeraet klingen verschieden
            gruppen[i] = (gruppen[i] + [x['e']])[-MAX_DAZU:]
            x['zugeordnet'] = name
        self._stand = {}
        self.speichern()

    def frische(self) -> list[dict]:
        self.frisch = [x for x in self.frisch if time.time() - x['zeit'] < MERKEN][-8:]
        return self.frisch

    def dazu_vergessen(self, name: str) -> None:
        if self.dazu.pop(name, None) is not None:
            for x in self.frisch:
                if x['zugeordnet'] == name:
                    x['zugeordnet'] = None
            self._stand = {}
            self.speichern()

    def loeschen(self, name: str) -> None:
        if self.profile.pop(name, None) is not None:
            self.dazu_vergessen(name)
            self.speichern()

    def einspielen(self, personen: dict, dazu: dict) -> None:
        """Geprueftes aus einer Sicherung (umzug.py). Gleiche Namen werden ersetzt, andere Personen bleiben."""
        alt = self.profile, self.dazu
        self.profile = {**self.profile, **personen}
        self.dazu = {**{n: g for n, g in self.dazu.items() if n not in personen}, **dazu}
        self._stand = {}
        for x in self.frisch:
            if x['zugeordnet'] in personen:
                x['zugeordnet'] = None
        try:
            self.speichern()
        except OSError:
            self.profile, self.dazu = alt
            raise

    # ---------- Ergebnis eines Satzes ----------
    def gehoert(self, text: str, e: list[float] | None, sekunden: float) -> None:
        eintrag = {'text': _norm(text), 'zeit': time.time(), 'name': None, 'werte': {}, 'anlernen': None,
                   'dauer': self.dauer[-1] if self.dauer else None}  # so lange dauerte das Verstehen, fuers Protokoll
        a = self.anlernen
        if a and time.time() - a['seit'] > 300:
            a = self.anlernen = None
        if a:
            if e is None or sekunden < MIN_SEKUNDEN or not eintrag['text']:
                eintrag['anlernen'] = 'Das war zu kurz oder zu leise. Sag bitte einen längeren Satz.'
            else:
                a['werte'].append(e)
                a['seit'] = time.time()
                rest = SAETZE - len(a['werte'])
                if rest > 0:
                    eintrag['anlernen'] = f'Gemerkt. Noch {rest} {"Satz" if rest == 1 else "Sätze"}.'
                else:
                    alt = self.profile.get(a['name'], [])
                    if a['name'] in self.dazu:
                        self.dazu[a['name']] = (self.dazu[a['name']] + [[]])[-MAX_GERAETE:]
                    self.profile[a['name']] = (alt + [a['werte']])[-MAX_GERAETE:]
                    self._stand = {}
                    self.anlernen = None
                    eintrag['anlernen'] = f'Fertig. Ich erkenne jetzt die Stimme von {a["name"]}.'
                    self.speichern()
        elif e is not None:
            eintrag['name'], eintrag['werte'] = self.vergleichen(e)
            if self.profile and eintrag['text'] and sekunden >= 0.6:
                self._nr += 1
                self.frisch = self.frische()[-7:] + [{'nr': self._nr, 'zeit': time.time(), 'sekunden': sekunden, 'e': e, 'name': eintrag['name'], 'zugeordnet': None,
                                                    'kennung': hash(eintrag['text'])}]  # nur um den Selbsttest wiederzufinden
            if self.profile:
                LOG.info('Stimme: %s (%s)', 'erkannt' if eintrag['name'] != UNBEKANNT else 'unbekannt',
                         ', '.join(f'{w:.2f}' for w in sorted(eintrag['werte'].values(), reverse=True)[:3]))
        elif self.profile and self.aktiv:  # zu kurz oder zu leise: nicht das Modell raten lassen
            eintrag['name'] = UNBEKANNT
        self.zuletzt = [z for z in self.zuletzt if time.time() - z['zeit'] < 90][-9:] + [eintrag]

    def zu_satz(self, satz: str) -> dict | None:
        """Welcher eben gehoerte Ton gehoert zu diesem Satz?"""
        s = _norm(satz)
        return next((z for z in reversed(self.zuletzt) if s and z['text'] == s and time.time() - z['zeit'] < 90), None)

    def speichern(self) -> None:
        neu = self.datei.with_suffix('.neu')
        neu.touch(mode=0o600)
        neu.write_text(json.dumps({'modell': self.kennung(), 'personen': self.profile, 'dazu': self.dazu}, ensure_ascii=False))
        neu.replace(self.datei)

    def stand(self) -> dict:
        a = self.anlernen
        z = self.zuletzt[-1] if self.zuletzt else None
        return {'bereit': self.modell is not None, 'aktiv': self.aktiv, 'personen': sorted(self.profile), 'saetze': SAETZE,
                'geraete': {n: len(g) for n, g in self.profile.items()}, 'dazu': {n: sum(map(len, g)) for n, g in self.dazu.items()},
                'frisch': [{'nr': x['nr'], 'zeit': x['zeit'], 'sekunden': round(x['sekunden'], 1), 'zugeordnet': x['zugeordnet'],
                            'name': None if x['name'] == UNBEKANNT else x['name']} for x in reversed(self.frische())],
                'anlernen': {'name': a['name'], 'anzahl': len(a['werte'])} if a else None,
                'zuletzt': {'name': z['name'], 'vor': round(time.time() - z['zeit']), 'hinweis': z['anlernen'],
                            'werte': {k: round(v, 2) for k, v in z['werte'].items()}} if z else None}


# ---------- Spracherkennung (whisper.cpp auf der Grafikkarte, Parakeet) ----------
MAX_SEKUNDEN = 60


def _wav(ton: bytes, rate: int, breite: int, kanaele: int) -> bytes:
    puffer = io.BytesIO()
    with wave.open(puffer, 'wb') as w:
        w.setnchannels(kanaele)
        w.setsampwidth(breite)
        w.setframerate(rate)
        w.writeframes(ton)
    return puffer.getvalue()


def erkennung(stimmen: Stimmen, erkennen, sprache: str = 'de'):
    """Spricht mit Home Assistant Wyoming, den Text liefert erkennen(ton, form). -> Bedienung fuer eine Verbindung"""
    from wyoming.asr import Transcript
    from wyoming.audio import AudioChunk, AudioStart, AudioStop
    from wyoming.event import async_read_event, async_write_event
    from wyoming.info import AsrModel, AsrProgram, Attribution, Describe, Info
    von = Attribution(name='ggml-org', url='https://github.com/ggml-org/whisper.cpp')
    info = Info(asr=[AsrProgram(name='nexus-whisper', description='Spracherkennung der Nexus-Box', attribution=von,
                                installed=True, version='1', models=[
                                    AsrModel(name='whisper', description='Whisper', attribution=von, installed=True,
                                             version='1', languages=[sprache])])]).event()

    async def kunde(lesen, schreiben):
        ton, form = bytearray(), [16000, 2, 1]
        try:
            while (ev := await async_read_event(lesen)) is not None:
                if Describe.is_type(ev.type):
                    await async_write_event(info, schreiben)
                elif AudioStart.is_type(ev.type):
                    ton.clear()
                elif AudioChunk.is_type(ev.type):
                    k = AudioChunk.from_event(ev)
                    form = [k.rate, k.width, k.channels]
                    if len(ton) < k.rate * k.width * k.channels * MAX_SEKUNDEN:
                        ton.extend(k.audio)
                elif AudioStop.is_type(ev.type):
                    t0, daten = time.time(), bytes(ton)
                    kurz = daten[:form[0] * form[1] * form[2] * 30]
                    # beides gleichzeitig: Text erkennen und Stimme vergleichen
                    text, abdruck = await asyncio.gather(
                        erkennen(daten, form) if daten else asyncio.sleep(0, ''),
                        asyncio.wait_for(asyncio.to_thread(stimmen.abdruck, kurz, *form), 3), return_exceptions=True)
                    if isinstance(text, BaseException):
                        LOG.warning('Spracherkennung fehlgeschlagen: %r', text)
                        break  # Home Assistant meldet dann einen Fehler
                    stimmen.dauer.append(time.time() - t0)
                    try:
                        if isinstance(abdruck, BaseException):
                            raise abdruck
                        stimmen.gehoert(text, *abdruck)
                    except Exception as f:  # noqa: BLE001 - Spracherkennung darf daran nie scheitern
                        LOG.warning('Stimmvergleich fehlgeschlagen: %r', f)
                    await async_write_event(Transcript(text=text).event(), schreiben)
        except (OSError, asyncio.IncompleteReadError):
            pass  # Gegenseite hat aufgelegt
        finally:
            schreiben.close()
    return kunde


async def _lauschen(kunde, port: int, hoeren):
    """Je Verbindung entscheiden, wer zuhoert: Parakeet, wenn es gewaehlt ist und laeuft, sonst Whisper"""
    async def verteilen(lesen, schreiben):
        await (hoeren[1] if hoeren and hoeren[0].aktiv else kunde)(lesen, schreiben)
    return await asyncio.start_server(verteilen, '0.0.0.0', port, limit=2 ** 20)


async def karten_erkennung(stimmen: Stimmen, port: int, url: str, sprache: str = 'de', hoeren=None):
    """Whisper auf der Grafikkarte: fragt whisper.cpp per HTTP."""
    import httpx
    http = httpx.AsyncClient(timeout=30)

    async def erkennen(ton: bytes, form: list[int]) -> str:
        r = await http.post(url.rstrip('/') + '/inference', files={'file': ('ton.wav', _wav(ton, *form), 'audio/wav')},
                            data={'response_format': 'json', 'language': sprache, 'temperature': '0'})
        r.raise_for_status()
        d = r.json()
        if 'text' not in d:
            raise ValueError(d.get('error') or 'keine Antwort')
        return ' '.join(d['text'].split())
    return await _lauschen(erkennung(stimmen, erkennen, sprache), port, hoeren and (hoeren, erkennung(stimmen, hoeren.erkennen, sprache)))


# ---------- Wyoming-Vermittler ----------
async def vermittler(stimmen: Stimmen, port: int, ziel: str, hoeren=None):
    """Reicht alles an einen Wyoming-Dienst weiter (Whisper auf dem Prozessor)."""
    from wyoming.asr import Transcript
    from wyoming.audio import AudioChunk, AudioStart, AudioStop
    from wyoming.event import async_read_event, async_write_event
    host, zport = ziel.rsplit(':', 1)

    async def kunde(lesen, schreiben):
        try:
            z_lesen, z_schreiben = await asyncio.open_connection(host, int(zport))
        except OSError:
            LOG.warning('Spracherkennung (Whisper) noch nicht erreichbar')
            schreiben.close()
            return
        ton, form, rechnung, ende = bytearray(), [16000, 2, 1], None, 0.0

        async def hin():
            nonlocal rechnung, form, ende
            while (ev := await async_read_event(lesen)) is not None:
                if AudioStart.is_type(ev.type):
                    ton.clear()
                    rechnung = None
                elif AudioChunk.is_type(ev.type):
                    k = AudioChunk.from_event(ev)
                    form = [k.rate, k.width, k.channels]
                    if len(ton) < k.rate * k.width * k.channels * 30:
                        ton.extend(k.audio)
                elif AudioStop.is_type(ev.type):  # rechnet, waehrend Whisper schon arbeitet
                    ende = time.time()
                    rechnung = asyncio.create_task(asyncio.to_thread(stimmen.abdruck, bytes(ton), *form))
                await async_write_event(ev, z_schreiben)

        async def her():
            while (ev := await async_read_event(z_lesen)) is not None:
                if Transcript.is_type(ev.type):
                    stimmen.dauer.append(time.time() - ende)
                    try:
                        e, sek = await asyncio.wait_for(rechnung, 3) if rechnung else (None, 0.0)
                        stimmen.gehoert(Transcript.from_event(ev).text, e, sek)
                    except Exception as f:  # noqa: BLE001 - Spracherkennung darf daran nie scheitern
                        LOG.warning('Stimmvergleich fehlgeschlagen: %r', f)
                await async_write_event(ev, schreiben)

        aufgaben = [asyncio.create_task(hin()), asyncio.create_task(her())]
        try:
            await asyncio.wait(aufgaben, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for a in aufgaben:
                a.cancel()
            await asyncio.gather(*aufgaben, return_exceptions=True)
            for s in (schreiben, z_schreiben):
                s.close()
    return await _lauschen(kunde, port, hoeren and (hoeren, erkennung(stimmen, hoeren.erkennen)))
