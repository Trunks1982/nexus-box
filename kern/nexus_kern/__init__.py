"""Uebersetzt die Angaben aus compose.yaml, bevor die anderen Teile sie lesen. Welche Karte gewaehlt ist, steht in /daten/hardware.json."""
import json
import os
from pathlib import Path


def umgebung(e) -> None:
    if 'KERN_PORT' not in e:  # Tests und eigene Aufbauten setzen NEXUS_... selbst
        return
    try:
        d = json.loads((Path(e.get('NEXUS_DATEN', '/daten')) / 'hardware.json').read_text())
        karte, klein = d['karte'] or '', bool(d.get('klein'))
    except (OSError, ValueError, KeyError, TypeError):
        karte, klein = '', False
    klein, hoeren_cpu = klein or karte == 'prozessor', karte == 'prozessor' or karte.endswith('cpu')
    for k, v in {
        'NEXUS_HELFER': '1',
        'NEXUS_PORT': e['KERN_PORT'],
        'NEXUS_LLM_URL': f"http://127.0.0.1:{e.get('LLM_PORT', '18080')}",
        'NEXUS_LLM_MODELL': 'Qwen3.5-2B-Q4_K_M.gguf' if klein else 'Qwen3.5-4B-Q4_K_M.gguf',
        'NEXUS_PROZESSOR': '1' if karte == 'prozessor' else '0',
        'NEXUS_MDNS': e.get('MDNS', '1'),
        'NEXUS_STT_PORT': e.get('WHISPER_PORT', '10300'),
        'NEXUS_STT_ZIEL': f"127.0.0.1:{e.get('WHISPER_INTERN', '10301')}",
        'NEXUS_STT_ART': 'wyoming' if hoeren_cpu else 'karte',
        'NEXUS_STT_MODELL': 'medium-int8' if hoeren_cpu else 'ggml-large-v3-turbo-q8_0.bin',
        'NEXUS_TTS_STIMME': e.get('PIPER_STIMME', ''),
        'NEXUS_TTS_PORT': e.get('PIPER_PORT', '10200'),
        'NEXUS_SUCHE': f"http://127.0.0.1:{e.get('SUCHE_PORT', '18888')}",
        'NEXUS_BOX_ADRESSE': e.get('BOX_ADRESSE', ''),
    }.items():
        e.setdefault(k, v)


umgebung(os.environ)
