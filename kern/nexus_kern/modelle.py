"""Grafikkarte auslesen und das Sprachmodell im laufenden Betrieb wechseln (llama.cpp mit --models-dir)."""
from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import subprocess
import time
from pathlib import Path

import httpx

LOG = logging.getLogger('nexus_kern')

# Ergebnis eines Vergleichs mit deutschen Hausbefehlen
HINWEISE = {
    'Qwen3.5-4B-Q4_K_M': 'Empfohlen: im Vergleich am zuverlässigsten und schnell.',
    'Qwen3.5-2B-Q4_K_M': 'Klein und schnell, gedacht für Rechner ohne Grafikkarte. Versteht öfter etwas falsch.',
    'gemma-4-E4B-it-Q4_K_M': 'Im Vergleich etwas mehr Fehler als die Empfehlung.',
    'Qwen3-8B-Q4_K_M': 'Größer, im Vergleich aber nicht zuverlässiger.',
    'Ministral-3-8B-Instruct-2512-Q4_K_M': 'Größer, im Vergleich aber nicht zuverlässiger.',
}
EMPFOHLEN = 'Qwen3.5-4B-Q4_K_M'


def _zahl(p: Path) -> int | None:
    try:
        return int(p.read_text())
    except (OSError, ValueError):
        return None


_nv_zuletzt: tuple[float, dict | None] = (0.0, None)
NV_FELDER = 'name,memory.used,memory.total,utilization.gpu,power.draw,power.limit,temperature.gpu'


def nvidia_lesen(ausgabe: str) -> dict | None:
    """Ausgabe von nvidia-smi (CSV ohne Einheiten, Speicher in MiB) -> Werte der Karte mit dem meisten Speicher."""
    def zahl(x):
        try:
            return float(x)
        except ValueError:  # "[N/A]", "[Not Supported]": kann diese Karte nicht messen
            return None

    def rund(x):
        return None if x is None else round(x)
    karten = []
    for z in ausgabe.strip().splitlines():
        t = [x.strip() for x in z.rsplit(',', 6)]
        if len(t) != 7 or not zahl(t[2]):
            continue
        belegt, gesamt, last, watt, grenze, grad = map(zahl, t[1:])
        karten.append({'name': t[0], 'belegt': int((belegt or 0) * 2 ** 20), 'gesamt': int(gesamt * 2 ** 20), 'auslastung': rund(last),
                       'watt': rund(watt), 'watt_max': rund(grenze), 'grad': rund(grad)})
    return max(karten, key=lambda k: k['gesamt'], default=None)


def _nvidia() -> dict | None:
    """nvidia-smi legt der NVIDIA-Treiber in den Container ; sonst schreibt der Helfer ihre Ausgabe auf. Hoechstens alle 2 Sekunden fragen."""
    global _nv_zuletzt
    if not shutil.which('nvidia-smi'):
        p = Path(os.environ.get('NEXUS_STEUERUNG', '/steuerung')) / 'nvidia.csv'
        try:
            return nvidia_lesen(p.read_text()) if time.time() - p.stat().st_mtime < 60 else None
        except (OSError, UnicodeError):
            return None
    if time.monotonic() - _nv_zuletzt[0] > 2 or not _nv_zuletzt[0]:
        try:
            r = subprocess.run(['nvidia-smi', '--query-gpu=' + NV_FELDER, '--format=csv,noheader,nounits'],
                               capture_output=True, text=True, timeout=5)
            wert = nvidia_lesen(r.stdout) if r.returncode == 0 else None
        except (OSError, subprocess.SubprocessError):
            wert = None
        _nv_zuletzt = (time.monotonic(), wert)
    return _nv_zuletzt[1]


def karte(wurzel: str = '/sys/class/drm') -> dict | None:
    """Werte der Grafikkarte: NVIDIA, sonst die AMD-Karte mit dem meisten Speicher. None, wenn es keine Werte gibt."""
    return _nvidia() or _amd(wurzel)


async def karte_lesen(frisch: bool = False) -> dict | None:
    """Ohne die Box anzuhalten, nvidia-smi braucht manchmal einen Moment."""
    global _nv_zuletzt
    if frisch:
        _nv_zuletzt = (0.0, None)
    return await asyncio.to_thread(karte)


def _amd(wurzel: str) -> dict | None:
    beste = None
    for d in Path(wurzel).glob('card[0-9]*/device'):
        gesamt = _zahl(d / 'mem_info_vram_total')
        if gesamt and (not beste or gesamt > beste[0]):
            beste = (gesamt, d)
    if not beste:
        return None
    gesamt, d = beste
    watt = grad = grenze = None
    for h in d.glob('hwmon/hwmon*'):
        watt = _zahl(h / 'power1_average') or _zahl(h / 'power1_input')
        grenze, grad = _zahl(h / 'power1_cap'), _zahl(h / 'temp1_input')
    return {'name': 'AMD-Grafikkarte', 'belegt': _zahl(d / 'mem_info_vram_used') or 0, 'gesamt': gesamt, 'auslastung': _zahl(d / 'gpu_busy_percent'),
            'watt': round(watt / 1e6) if watt else None, 'watt_max': round(grenze / 1e6) if grenze else None,
            'grad': round(grad / 1000) if grad else None}


class Modelle:
    def __init__(self, kern, ordner: str, standard: str, datei: Path | None):
        self.kern, self.ordner, self.datei = kern, Path(ordner), datei
        self.standard = standard.removesuffix('.gguf')
        self.laedt: str | None = None
        self.fehler = ''
        self.braucht: dict[str, int] = {}  # gemessener Speicher je Modell
        self._aufgabe: asyncio.Task | None = None
        gewaehlt = ''
        try:
            d = json.loads(datei.read_text()) if datei else {}
            gewaehlt = str(d.get('aktiv') or '')
            self.braucht = {str(k): int(v) for k, v in (d.get('braucht') or {}).items()}
        except (OSError, ValueError, AttributeError, TypeError):
            pass
        kern.llm_modell = gewaehlt or self.standard

    def _speichern(self) -> None:
        if not self.datei:
            return
        try:
            neu = self.datei.with_suffix('.neu')
            neu.write_text(json.dumps({'aktiv': self.kern.llm_modell, 'braucht': self.braucht}))
            neu.replace(self.datei)
        except OSError as e:
            LOG.warning('Modellwahl nicht gespeichert: %s', e)

    def vergessen(self) -> None:
        self.braucht = {}
        self.kern.llm_modell = ''
        self._speichern()

    async def _server(self) -> dict[str, str] | None:
        """-> {Modell: Zustand}; None, wenn der Modell-Server nicht wechseln kann oder nicht antwortet."""
        try:
            d = (await self.kern.http.get(self.kern.llm_url + '/models', timeout=5)).json()['data']
            return {m['id']: ('failed' if m['status'].get('failed') else m['status']['value'])
                    for m in d if 'mmproj' not in m['id'].lower()}
        except (httpx.HTTPError, KeyError, ValueError, TypeError, AttributeError):
            return None

    async def _warten(self, name: str, ziel: str, sekunden: int) -> bool:
        ende = time.time() + sekunden
        while time.time() < ende:
            z = (await self._server() or {}).get(name)
            if z == ziel:
                return True
            if z == 'failed':
                return False
            await asyncio.sleep(0.4)
        return False

    async def _laden(self, name: str) -> bool:
        try:
            r = await self.kern.http.post(self.kern.llm_url + '/models/load', json={'model': name})
        except httpx.HTTPError:
            return False
        if r.status_code >= 400 and (await self._server() or {}).get(name) not in ('loaded', 'loading'):
            return False
        return await self._warten(name, 'loaded', 90)

    async def bereitstellen(self) -> None:
        """Beim Start: gewaehltes Modell laden. Fehlt es, das Standardmodell nehmen."""
        for _ in range(60):
            server = await self._server()
            if server is not None:
                break
            try:  # einfacher Modell-Server ohne Auswahl
                if (await self.kern.http.get(self.kern.llm_url + '/health', timeout=5)).status_code == 200:
                    return
            except httpx.HTTPError:
                pass
            await asyncio.sleep(1)
        else:
            return
        for name in dict.fromkeys([self.kern.llm_modell, self.standard, *server]):
            if name in server and await self._laden(name):
                self.kern.llm_modell = name
                return
            LOG.warning('Modell %s laesst sich nicht laden', name)

    def wechseln(self, name: str) -> None:
        self.laedt, self.fehler = name, ''
        self._aufgabe = asyncio.create_task(self._wechseln(name))

    async def _wechseln(self, name: str) -> None:
        alt = self.kern.llm_modell
        try:
            await self.kern.http.post(self.kern.llm_url + '/models/unload', json={'model': alt})
            await self._warten(alt, 'unloaded', 20)
            leer = await karte_lesen(frisch=True)
            if await self._laden(name):
                self.kern.llm_modell = name
                voll = await karte_lesen(frisch=True)
                if leer and voll and voll['belegt'] > leer['belegt']:
                    self.braucht[name] = voll['belegt'] - leer['belegt']
                LOG.info('Sprachmodell gewechselt: %s', name)
            else:
                self.fehler = 'Das Modell ließ sich nicht laden, vermutlich reicht der Speicher nicht oder die Datei ist beschädigt. Das vorherige ist wieder aktiv.'
                LOG.warning('Modell %s laesst sich nicht laden, zurueck zu %s', name, alt)
                await self._laden(alt)
            self._speichern()
            self.kern._passend.clear()  # jedes Modell zaehlt Tokens anders
            await self.kern.aufwaermen()
        except Exception as e:  # noqa: BLE001 - die Box muss danach auf jeden Fall wieder antworten
            LOG.warning('Modellwechsel fehlgeschlagen: %r', e)
            self.fehler = 'Der Wechsel hat nicht geklappt.'
        finally:
            self.laedt = None

    async def stand(self) -> dict:
        server, k = await asyncio.gather(self._server(), karte_lesen())
        aktiv = self.kern.llm_modell
        groessen = {p.stem: p.stat().st_size for p in self.ordner.glob('*.gguf')} if self.ordner.is_dir() else {}

        def bedarf(n):
            return self.braucht.get(n) or int(groessen.get(n, 0) * 1.17)
        rest = k['belegt'] - (bedarf(aktiv) if (server or {}).get(aktiv) == 'loaded' else 0) if k else 0
        liste = []
        for n in sorted(server or {}, key=lambda n: (n != EMPFOHLEN, n.lower())):
            anteil = (rest + bedarf(n)) / k['gesamt'] if k and bedarf(n) else 0
            liste.append({'id': n, 'bedarf': bedarf(n) or None, 'gemessen': n in self.braucht,
                          'passt': 'nein' if anteil > 1.0 else 'knapp' if anteil > 0.93 else 'ja',
                          'text': HINWEISE.get(n, 'Noch nicht getestet. Es muss Deutsch und Werkzeugaufrufe beherrschen.')})
        return {'aktiv': aktiv, 'laedt': self.laedt, 'fehler': self.fehler, 'waehlbar': server is not None, 'liste': liste,
                'geladen': server is None or server.get(aktiv) == 'loaded'}
