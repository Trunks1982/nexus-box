"""Seite „Technik“: welche Modelle und Programme laufen, was gespeichert ist und was den Rechner verlaesst.

Alles wird von den laufenden Diensten und aus den Modelldateien gelesen. Was sich nicht feststellen laesst, bleibt leer (None).
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import struct
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

import httpx

HOEREN = os.environ.get('NEXUS_STT_MODELL', '')
STIMME = os.environ.get('NEXUS_TTS_STIMME', '')
FILTER = 'ggml-silero-v6.2.0.bin'   # steht so in compose.yaml

# Datei in /daten -> (Titel, Erklaerung)
DATEIEN = {
    'geraeteliste.json': ('Geräteliste', 'Namen und Räume der freigegebenen Geräte, damit die erste Frage nach dem Start schnell ist'),
    'stimmen.json': ('Stimmprofile', 'Namen und Zahlenwerte je Person, keine Aufnahmen'),
    'gelernt.json': ('Gelerntes', 'Falsch verstandene Sätze und was gemeint war'),
    'zuhause.json': ('Zugang zu Home Assistant', 'Adresse und Zugangsschlüssel der Live-Verbindung'),
    'satelliten.json': ('Sprachgeräte', 'Adresse und Schlüssel direkt verbundener Geräte, dazu die Länge der Sprechpausen, kein Ton'),
    'einstellungen.json': ('Einstellungen', 'Was auf dieser Webseite geändert wurde'),
    'versionen.json': ('Versionsnummern', 'Welche Version zu welchem Programmpaket gehört'),
    'hoeren.json': ('Spracherkennung', 'Whisper oder Parakeet'),
    'modelle.json': ('Modellwahl', 'Gewähltes Sprachmodell und gemessener Speicherbedarf'),
}


def bits(name: str) -> int | None:
    """'Qwen3.5-4B-Q4_K_M' -> 4, 'medium-int8' -> 8"""
    m = re.search(r'(?:^|[-_.])(?:I?Q|int|BF|F|fp)(\d+)(?=[-_.]|$)', name, re.I)
    return int(m[1]) if m else None


def whisper_name(datei: str) -> str:
    n = re.sub(r'^ggml-|\.bin$', '', datei)
    return 'Whisper ' + re.sub(r'[-_](q\d\w*|int8|fp16)$', '', n, flags=re.I) if n else 'Whisper'


# ---------- Angaben in der Modelldatei ----------
_FORMEN = {0: 'B', 1: 'b', 2: 'H', 3: 'h', 4: 'I', 5: 'i', 6: 'f', 7: '?', 10: 'Q', 11: 'q', 12: 'd'}
_gelesen: dict[tuple, dict] = {}


def gguf_lesen(datei: Path) -> dict[str, str]:
    """Die Angaben „general.*“ am Anfang einer GGUF-Datei. {} bei unbekanntem Aufbau."""
    try:
        s = datei.stat()
        kennung = (str(datei), s.st_mtime, s.st_size)
        if kennung not in _gelesen:
            _gelesen[kennung] = _gguf(datei)
        return _gelesen[kennung]
    except OSError:
        return {}


def _gguf(datei: Path) -> dict[str, str]:
    out = {}
    with datei.open('rb') as f:
        def zahl(form):
            return struct.unpack('<' + form, f.read(struct.calcsize('<' + form)))[0]

        def text():
            n = zahl('Q')
            if n > 1_000_000:
                raise ValueError
            return f.read(n).decode('utf-8', 'replace')
        try:
            if f.read(4) != b'GGUF' or zahl('I') < 2:
                return {}
            zahl('Q')
            for _ in range(min(zahl('Q'), 200)):
                name, art = text(), zahl('I')
                if art == 9:
                    art, n = zahl('I'), zahl('Q')
                    if not name.startswith('general.') or n > 1000:
                        break  # ab hier kommt das Woerterbuch, das ist riesig
                    for _ in range(n):
                        text() if art == 8 else zahl(_FORMEN[art])
                    continue
                wert = text() if art == 8 else zahl(_FORMEN[art])
                if name.startswith('general.') and isinstance(wert, str):
                    out[name[8:]] = wert[:200]
        except (struct.error, KeyError, ValueError):
            pass
    return out


# ---------- Dienste fragen ----------
async def _json(http, url: str) -> dict:
    try:
        d = (await http.get(url, timeout=3)).json()
        return d if isinstance(d, dict) else {}
    except (httpx.HTTPError, ValueError):
        return {}


async def wyoming_version(ziel: str) -> str | None:
    """Version des Sprach-Dienstes (Piper)."""
    async def fragen():
        host, port = ziel.rsplit(':', 1)
        lesen, schreiben = await asyncio.open_connection(host, int(port), limit=2 ** 20)
        try:
            schreiben.write(b'{"type":"describe"}\n')
            await schreiben.drain()
            kopf = json.loads(await lesen.readline())
            daten = kopf.get('data') or {}
            if kopf.get('data_length'):
                daten = json.loads(await lesen.readexactly(min(kopf['data_length'], 5_000_000)))
            return str(daten['tts'][0]['version'])
        finally:
            schreiben.close()
    try:
        return await asyncio.wait_for(fragen(), 3)
    except (OSError, asyncio.TimeoutError, asyncio.IncompleteReadError, ValueError, KeyError, IndexError, TypeError, AttributeError):
        return None


def _paket(name: str) -> str | None:
    try:
        return version(name)
    except PackageNotFoundError:
        return None


def gespeichert(ordner: Path | None) -> list[dict]:
    out = []
    for datei, (titel, text) in DATEIEN.items():
        try:
            s = (ordner / datei).stat() if ordner else None
        except OSError:
            continue
        if s:
            out.append({'titel': titel, 'text': text, 'groesse': s.st_size, 'zeit': s.st_mtime})
    return out


async def stand(kern, stimmen, stt_karte: bool, stt_an: bool, tts_ziel: str | None, ordner: Path | None, whisper_version: str | None = None, hoeren=None) -> dict:
    name, modelle = kern.llm_modell, kern.modelle.ordner
    liste, props, suchdienst, piper = await asyncio.gather(
        _json(kern.http, kern.llm_url + '/v1/models'), _json(kern.http, kern.llm_url + '/props'),
        _json(kern.http, kern.suche.adresse + '/config') if kern.suche else asyncio.sleep(0, {}),
        wyoming_version(tts_ziel) if tts_ziel else asyncio.sleep(0, None))
    datei = modelle / f'{name}.gguf'
    angaben = await asyncio.to_thread(gguf_lesen, datei)
    meta = next((m.get('meta') or {} for m in liste.get('data') or [] if m.get('id') == name), {})

    def groesse(p: Path) -> int | None:
        try:
            return p.stat().st_size
        except OSError:
            return None
    maschinen = sorted(e['name'] for e in suchdienst.get('engines') or [] if e.get('enabled') and e.get('name'))
    return {
        'denken': {'name': name, 'hersteller': angaben.get('base_model.0.organization'), 'verkleinert_von': angaben.get('quantized_by'),
                   'lizenz': angaben.get('license'), 'parameter': meta.get('n_params'), 'bits': bits(name), 'groesse': groesse(datei),
                   'kontext': meta.get('n_ctx'), 'belegt': kern.kontext_belegt, 'tempo': round(sum(kern.tempo) / len(kern.tempo)) if kern.tempo else None},
        'hoeren': {'name': 'Parakeet Ultra 0.6B', 'hersteller': 'Moondream (auf Grundlage von NVIDIA)', 'lizenz': 'cc-by-4.0', 'bits': 8, 'groesse': 671607441, 'karte': False, 'filter': False} if hoeren and hoeren.aktiv else {'name': whisper_name(HOEREN), 'bits': bits(HOEREN.removesuffix('.bin')), 'groesse': groesse(modelle / HOEREN) if HOEREN and stt_karte else None,
                   'karte': stt_karte, 'filter': stt_karte and (modelle / FILTER).exists()} if stt_an else None,
        'stimme': {'an': stimmen.aktiv, 'personen': len(stimmen.profile)} if stimmen and stimmen.modell else None,
        'sprechen': {'name': STIMME or None} if tts_ziel else None,
        'programme': [{'name': n, 'version': v, 'zweck': z} for n, v, z, da in (
            ('llama.cpp', props.get('build_info'), 'führt das Sprachmodell aus', True),
            ('whisper.cpp' if stt_karte else 'wyoming-whisper', whisper_version, 'führt die Spracherkennung aus', stt_an),
            ('sherpa-onnx', _paket('sherpa-onnx'), 'erkennt Sprache (Parakeet) und vergleicht Stimmen' if hoeren and hoeren.aktiv else 'vergleicht Stimmen', bool(stimmen and stimmen.modell)),
            ('Piper', piper, 'erzeugt die Stimme der Box', bool(tts_ziel)),
            ('SearXNG', suchdienst.get('version'), 'fragt Suchmaschinen', bool(kern.suche))) if da],
        'internet': {'an': bool(kern.suche and kern.e.werte['internet']), 'maschinen': maschinen},
        'updates': kern.e.werte['update_suche'],
        'mitschreiben': kern.e.werte['mitschreiben'],
        'gespeichert': gespeichert(ordner),
    }
