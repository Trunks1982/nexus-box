"""HTTP-Schnittstelle des Nexus-Kerns.

  /                       - Webseite mit Einstellungen und Stimmen
  /v1/health              - Lebenszeichen (braucht die Nexus-HA-Integration)
  /v1/models              - Modellliste
  /v1/chat/completions    - OpenAI-Chat-Format (z. B. HA-Integration local_openai), mit/ohne Streaming
  /v1/responses           - OpenAI-Responses-Format (Nexus-HA-Integration von FutureProofHomes)
Zusaetzlich meldet sich der Kern per mDNS als _nexus._tcp im Netz (automatisch gefunden).
"""
from __future__ import annotations

import asyncio
import hmac
import json
import logging
import os
import socket
import statistics
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, StreamingResponse

from . import protokoll, technik, umzug, verhoert
from .logik import Kern, Regeln, _text
from .einrichtung import Einrichtung, Problem, dienstname
from .einstellungen import PROMPT, LAENGEN, Einstellungen
from .hardware import Fehler, Hardware
from .lernen import Lernen
from .melden import Melder
from .modelle import Modelle, karte_lesen
from .musiknamen import Musiknamen
from .neuheiten import Neuheiten
from .satelliten import Satelliten
from .suche import Suche
from .hoeren import NAME as PARAKEET, Hoeren
from .updates import Updates, selbsttest
from .zuhause import Zuhause
from .stimmen import Stimmen, karten_erkennung, vermittler

logging.basicConfig(level=os.environ.get('NEXUS_LOG', 'INFO'), format='%(asctime)s %(levelname)s %(message)s')
LOG = logging.getLogger('nexus_kern')
logging.getLogger('httpx').setLevel(logging.WARNING)

LLM_URL = os.environ.get('NEXUS_LLM_URL', 'http://127.0.0.1:18080')
REGELN = os.environ.get('NEXUS_REGELN', os.path.join(os.path.dirname(__file__), '..', 'regeln.yaml'))
PORT = int(os.environ.get('NEXUS_PORT', '8090'))
MDNS = os.environ.get('NEXUS_MDNS', '1') == '1'
API_KEY = os.environ.get('NEXUS_API_KEY', '')
if not API_KEY and os.environ.get('NEXUS_OHNE_SCHLUESSEL') != '1':
    raise SystemExit('NEXUS_API_KEY fehlt, siehe compose.yaml.')

kern = Kern(Regeln.laden(REGELN), LLM_URL)
kern.sparsam = os.environ.get('NEXUS_PROZESSOR') == '1'
kern.ohne_modell = True
if os.environ.get('NEXUS_DATEN'):
    kern.merkdatei = Path(os.environ['NEXUS_DATEN']) / 'geraeteliste.json'

START = time.time()
melder: Melder | None = None
stimmen = None
STT_PORT = int(os.environ.get('NEXUS_STT_PORT', '0'))
STT_ZIEL = os.environ.get('NEXUS_STT_ZIEL', '127.0.0.1:10301')
STT_KARTE = os.environ.get('NEXUS_STT_ART', 'wyoming') == 'karte'  # whisper.cpp auf der Grafikkarte
TTS_PORT = int(os.environ.get('NEXUS_TTS_PORT', '0'))
hoeren = None
if STT_PORT:
    hoeren = Hoeren(Path(os.environ['NEXUS_DATEN']) / 'hoeren.json' if os.environ.get('NEXUS_DATEN') else None, Path(os.environ.get('NEXUS_MODELL_ORDNER', '/models')))
    hoeren.namen = lambda: [*kern.haus.bereiche, *(n for g in kern.haus.geraete for n in g.alle_namen())] if kern.haus else []
    hoeren.berichtigen = lambda text: verhoert.berichtigen(text, kern.haus, kern.lernen.bekannte() if kern.lernen and kern.e.werte['lernen'] else None)
    stimmen = kern.stimmen = Stimmen(os.environ.get('NEXUS_STIMM_MODELL', '/app/stimme.onnx'),
                                     Path(os.environ.get('NEXUS_DATEN', '/daten')) / 'stimmen.json')

kern.e = Einstellungen(Path(os.environ['NEXUS_DATEN']) / 'einstellungen.json' if os.environ.get('NEXUS_DATEN') else None,
                       {'verlauf': kern.r.verlauf_runden, 'mitschreiben': LOG.getEffectiveLevel() <= logging.DEBUG,
                        'schwelle': float(os.environ.get('NEXUS_STIMM_SCHWELLE', '0.53'))})


kern.modelle = Modelle(kern, os.environ.get('NEXUS_MODELL_ORDNER', '/models'), os.environ.get('NEXUS_LLM_MODELL', 'nexus'),
                       Path(os.environ['NEXUS_DATEN']) / 'modelle.json' if os.environ.get('NEXUS_DATEN') else None)


kern.lernen = Lernen(Path(os.environ['NEXUS_DATEN']) / 'gelernt.json' if os.environ.get('NEXUS_DATEN') else None)


kern.zuhause = Zuhause(Path(os.environ['NEXUS_DATEN']) / 'zuhause.json' if os.environ.get('NEXUS_DATEN') else None)
if hoeren:
    hoeren.musik = kern.zuhause.musik = kern.musiknamen = kern.lernen.musik = Musiknamen(datei=Path(os.environ['NEXUS_DATEN']) / 'musiknamen.json' if os.environ.get('NEXUS_DATEN') else None)
    kern.musiknamen.an = lambda: kern.e.werte['lernen']


satelliten = Satelliten(Path(os.environ['NEXUS_DATEN']) / 'satelliten.json' if os.environ.get('NEXUS_DATEN') else None, kern.zuhause, stimmen, hoeren, STT_PORT)


if os.environ.get('NEXUS_SUCHE'):
    kern.suche = Suche(os.environ['NEXUS_SUCHE'])
    kern.neuheiten = Neuheiten(os.environ.get('NEXUS_LAND', 'DE'))


def anwenden() -> None:
    if not kern.e.werte['mitschreiben']:
        kern.protokoll.vergessen()
    LOG.setLevel(logging.DEBUG if kern.e.werte['mitschreiben'] else logging.INFO)
    if stimmen:
        stimmen.schwelle, stimmen.aktiv = kern.e.werte['schwelle'], kern.e.werte['stimmen']


anwenden()


def _eigene_ip() -> str:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(('192.0.2.1', 1))  # Dokumentationsadresse, es wird nichts gesendet
        return s.getsockname()[0]
    except OSError:
        return '127.0.0.1'
    finally:
        s.close()


@asynccontextmanager
async def lebenszyklus(_app):
    global melder
    if MDNS:
        dienste = {'Hören': (STT_PORT, 'asr'), 'Stimme': (TTS_PORT, 'tts')} if not hardware or hardware.karte else {}
        melder = einrichtung.melder = Melder(_eigene_ip(), PORT, {t: d for t, d in dienste.items() if d[0]}, dienstname)
        await melder.starten()
    if hardware:
        hardware.starten()

    async def vorbereiten():
        if hardware and not hardware.karte:
            return  # erst nach der Wahl gibt es ein Modell
        await kern.modelle.bereitstellen()
        if kern.merkdatei:
            await kern.aufwaermen()
    warm = asyncio.create_task(vorbereiten())
    kern.zuhause.starten()
    satelliten.starten()
    nachsehen = asyncio.create_task(updates.taeglich(lambda: kern.e.werte['update_suche']))
    stt = None
    if stimmen:
        stt = await (karten_erkennung(stimmen, STT_PORT, 'http://' + STT_ZIEL, hoeren=hoeren) if STT_KARTE
                     else vermittler(stimmen, STT_PORT, STT_ZIEL, hoeren))
        parakeet = asyncio.create_task(hoeren.bereitstellen() if not hardware or hardware.karte else asyncio.sleep(0))  # vor der Kartenwahl nichts laden
    yield
    await satelliten.stoppen()  # Sprachgeraete zurueck an Home Assistant, sonst waeren sie stumm
    if stt:
        stt.close()
        parakeet.cancel()
    warm.cancel()
    nachsehen.cancel()
    kern.zuhause.stoppen()
    if melder:
        await melder.stoppen()


app = FastAPI(title='Nexus-Kern', lifespan=lebenszyklus)


@app.middleware('http')
async def schluessel(request: Request, call_next):
    if API_KEY and request.url.path not in ('/v1/health', '/health', '/', '/favicon.ico'):
        if not hmac.compare_digest(request.headers.get('authorization', '').encode(), f'Bearer {API_KEY}'.encode()):
            LOG.warning('Anfrage mit falschem Schluessel abgelehnt (in Home Assistant denselben eintragen wie in compose.yaml: NEXUS_API_KEY)')
            return JSONResponse({'error': {'message': 'falscher API-Schluessel'}}, status_code=401)
    return await call_next(request)


@app.get('/health')
@app.get('/v1/health')
async def health():
    return {'status': 'ok'}


# ---------------- Einstellungen und Status ----------------
_einlesen: asyncio.Task | None = None


def _alles() -> dict:
    return {'werte': kern.e.werte, 'vorgabe': kern.e.vorgabe, 'laengen': list(LAENGEN),
            'faehigkeiten': kern.e.faehigkeiten(kern.angebot), 'prompt_standard': PROMPT}


def _uebernehmen(neu: dict) -> None:
    """Einstellungen pruefen, speichern und sofort anwenden."""
    global _einlesen
    geaendert = kern.e.aendern(neu)
    anwenden()
    if geaendert:
        LOG.info('Einstellungen geaendert: %s', ', '.join(sorted(geaendert)))
    if geaendert & {'laenge', 'anweisung', 'aus', 'prompt', 'prompt_box'} and kern.merkdatei:  # Modell schon vorab neu einlesen lassen
        if _einlesen:
            _einlesen.cancel()
        _einlesen = asyncio.create_task(kern.aufwaermen(2))


@app.get('/einstellungen')
async def einstellungen_lesen():
    return _alles()


@app.put('/einstellungen')
async def einstellungen_aendern(request: Request):
    try:
        _uebernehmen(await request.json())
    except ValueError as e:  # auch kaputtes JSON
        text = 'Ungültige Einstellungen.' if isinstance(e, json.JSONDecodeError) else str(e)
        return JSONResponse({'error': {'message': text}}, status_code=400)
    except OSError as e:
        LOG.warning('Einstellungen nicht gespeichert: %s', e)
        return JSONResponse({'error': {'message': 'Speichern hat nicht geklappt.'}}, status_code=500)
    return _alles()


# ---------------- Sicherung und Umzug ----------------
@app.get('/umzug')
async def umzug_holen():
    return JSONResponse(umzug.packen(kern, stimmen), headers={'Cache-Control': 'no-store'})


@app.post('/umzug')
async def umzug_einspielen(request: Request):
    roh = bytearray()
    async for teil in request.stream():
        roh += teil
        if len(roh) > umzug.MAX_BYTES:
            return JSONResponse({'error': {'message': 'Die Datei ist zu groß.'}}, status_code=413)
    try:
        neu = umzug.pruefen(json.loads(roh), kern, stimmen)
    except (ValueError, RecursionError) as e:
        text = str(e) if type(e) is ValueError else 'Das ist keine Sicherung einer Nexus-Box.'
        return JSONResponse({'error': {'message': text}}, status_code=400)
    try:
        if neu['stimmen']:
            stimmen.einspielen(*neu['stimmen'])
        kern.lernen.einspielen(neu['gelernt'])
        _uebernehmen(neu['einstellungen'])
    except OSError as e:
        LOG.warning('Sicherung nicht vollstaendig gespeichert: %s', e)
        return JSONResponse({'error': {'message': 'Speichern hat nicht geklappt.'}}, status_code=500)
    LOG.info('Sicherung eingespielt')
    return {'personen': len(neu['stimmen'][0]) if neu['stimmen'] else 0, 'gelernt': len(neu['gelernt']), 'hinweis': neu['hinweis'], **_alles()}


async def _lebt_http(url: str) -> bool:
    try:
        return (await kern.http.get(url + '/health', timeout=2)).status_code == 200
    except httpx.HTTPError:
        return False


async def _lebt_port(ziel: str) -> bool:
    host, port = ziel.rsplit(':', 1)
    try:
        _, w = await asyncio.wait_for(asyncio.open_connection(host, int(port)), 2)
        w.close()
        return True
    except (OSError, asyncio.TimeoutError):
        return False


@app.get('/modelle')
async def modelle_lesen():
    return await kern.modelle.stand()


@app.post('/modelle')
async def modell_waehlen(request: Request):
    try:
        name = (await request.json()).get('id')
    except (ValueError, AttributeError):
        name = None
    stand = await kern.modelle.stand()
    if stand['laedt']:
        return JSONResponse({'error': {'message': 'Es wird gerade schon ein Modell geladen.'}}, status_code=409)
    if name not in [m['id'] for m in stand['liste']]:
        return JSONResponse({'error': {'message': 'Dieses Modell gibt es hier nicht.'}}, status_code=400)
    if name != stand['aktiv'] or not stand['geladen']:
        kern.modelle.wechseln(name)
        stand['laedt'] = name
    return stand


# ---------------- Spracherkennung waehlen ----------------
def hoert() -> tuple[str, bool]:
    """-> (Name, rechnet auf der Grafikkarte)"""
    return (PARAKEET, False) if hoeren and hoeren.aktiv else (technik.whisper_name(technik.HOEREN), STT_KARTE)


@app.get('/hoeren')
async def hoeren_lesen():
    return {**hoeren.stand(), 'whisper': technik.whisper_name(technik.HOEREN), 'karte': STT_KARTE} if hoeren else {'wahl': None}


@app.post('/hoeren')
async def hoeren_waehlen(request: Request):
    try:
        if not hoeren:
            raise Fehler('Hier läuft keine Spracherkennung.')
        hoeren.waehlen((await request.json()).get('wahl'))
    except (Fehler, ValueError, AttributeError) as e:
        return JSONResponse({'error': {'message': str(e) if isinstance(e, Fehler) else 'Ungültige Angaben.'}}, status_code=409)
    except OSError as e:
        LOG.warning('Wahl der Spracherkennung nicht gespeichert: %s', e)
        return JSONResponse({'error': {'message': 'Speichern hat nicht geklappt.'}}, status_code=500)
    return await hoeren_lesen()


@app.get('/status')
async def status():
    async def aus(wert=None):
        return wert
    name, auf_karte = hoert()
    modelle, da, sprechen, suche = await asyncio.gather(
        kern.modelle.stand(),
        aus(True) if hoeren and hoeren.aktiv else (_lebt_http('http://' + STT_ZIEL) if STT_KARTE else _lebt_port(STT_ZIEL)) if STT_PORT else aus(),
        _lebt_port(f'127.0.0.1:{TTS_PORT}') if TTS_PORT else aus(),
        kern.suche.lebt() if kern.suche and kern.e.werte['internet'] else aus())

    def mitte(werte):
        return round(statistics.median(werte), 2) if werte else None
    modell = modelle['geladen'] and await _lebt_http(kern.llm_url)
    return {'modell': modell, 'modell_name': modelle['aktiv'], 'laedt': modelle['laedt'], 'gpu': await karte_lesen(), 'hoeren': da, 'sprechen': sprechen, 'suche': suche, 'karte': auf_karte,
            'hoeren_name': name, 'sprechen_name': technik.STIMME,
            'stimmen': bool(stimmen and stimmen.modell and stimmen.aktiv), 'personen': len(stimmen.profile) if stimmen else 0,
            'zuhause': kern.zuhause.uebersicht(), 'geraete': kern.geraete, 'faehigkeiten': len(kern.angebot),
            'dauer_hoeren': mitte(stimmen.dauer) if stimmen else None, 'dauer_modell': mitte(kern.dauer),
            'letzte': round(time.time() - kern.letzte) if kern.letzte else None, 'laeuft': round(time.time() - START), 'start': START}


@app.get('/technik')
async def technik_lesen():
    return await technik.stand(kern, stimmen, STT_KARTE, bool(STT_PORT), f'127.0.0.1:{TTS_PORT}' if TTS_PORT else None,
                               Path(os.environ['NEXUS_DATEN']) if os.environ.get('NEXUS_DATEN') else None, updates.version('whisper'), hoeren)


# ---------------- Protokoll ----------------
def _prozessor() -> bool:
    return bool(STT_PORT) and not hoert()[1] and not hoeren.aktiv  # bei Parakeet braeuchte es keine Karte


@app.get('/protokoll')
async def protokoll_lesen():
    return {**kern.protokoll.stand(kern.geraete, _prozessor()), 'texte': kern.e.werte['mitschreiben']}


@app.delete('/protokoll')
async def protokoll_leeren():
    kern.protokoll.liste.clear()
    return await protokoll_lesen()


@app.get('/protokoll/bericht')
async def protokoll_bericht():
    """Zum Weitergeben, ohne Saetze und Namen."""
    karte = await karte_lesen() or {}
    return JSONResponse(kern.protokoll.bericht(kern.geraete, _prozessor(), {
        **protokoll.rechner(), 'karte': karte.get('name'), 'karte_speicher': karte.get('gesamt'), 'karte_belegt': karte.get('belegt'), 'karte_auslastung': karte.get('auslastung'),
        'aufteilung': hardware.karte if hardware else None, 'sprachmodell': kern.llm_modell, 'hoeren': hoert()[0], 'hoeren_auf_karte': hoert()[1]}),
        headers={'Cache-Control': 'no-store'})


# ---------------- Live-Verbindung zu Home Assistant ----------------
@app.get('/zuhause')
async def zuhause_lesen():
    return kern.zuhause.uebersicht()  # der Zugangsschluessel wird nie herausgegeben


@app.put('/zuhause')
async def zuhause_einrichten(request: Request):
    try:
        d = await request.json()
        kern.zuhause.einrichten(str(d.get('adresse') or ''), str(d.get('schluessel') or ''))
    except (ValueError, AttributeError) as e:
        text = str(e) if type(e) is ValueError else 'Ungültige Angaben.'
        return JSONResponse({'error': {'message': text}}, status_code=400)
    except OSError as e:
        LOG.warning('Zugang nicht gespeichert: %s', e)
        return JSONResponse({'error': {'message': 'Speichern hat nicht geklappt.'}}, status_code=500)
    return kern.zuhause.uebersicht()


@app.delete('/zuhause')
async def zuhause_trennen():
    kern.zuhause.trennen()
    return kern.zuhause.uebersicht()


@app.get('/geraete')
async def geraete_lesen():
    return {'verbunden': kern.zuhause.bereit, 'liste': kern.zuhause.geraete(kern.haus)}


# ---------------- Sprachgeraete direkt verbinden ----------------
@app.get('/satelliten')
async def satelliten_lesen():
    return await satelliten.liste()


async def _satelliten(tun):
    try:
        x = tun()
        if asyncio.iscoroutine(x):
            await x
    except Fehler as e:
        return JSONResponse({'error': {'message': str(e)}}, status_code=409)
    except Exception as e:  # noqa: BLE001
        LOG.warning('Sprachgeraete: %r', e)
        return JSONResponse({'error': {'message': 'Das hat nicht geklappt. Ist Home Assistant erreichbar?'}}, status_code=502)
    return await satelliten.liste()


async def _angaben(request: Request) -> dict:
    try:
        d = await request.json()
    except ValueError:
        d = {}
    return d if isinstance(d, dict) else {}


@app.post('/satelliten')
async def satellit_verbinden(request: Request):
    d = await _angaben(request)
    return await _satelliten(lambda: satelliten.verbinden(d.get('eintrag'), d.get('adresse'), d.get('schluessel')))


@app.put('/satelliten')
async def satelliten_pause(request: Request):
    d = await _angaben(request)
    return await _satelliten(lambda: satelliten.pause(d.get('pause')))


@app.delete('/satelliten/gelernt')
async def satelliten_vergessen():
    return await _satelliten(satelliten.vergessen)


@app.delete('/satelliten/{eintrag}')
async def satellit_trennen(eintrag: str):
    return await _satelliten(lambda: satelliten.trennen(eintrag))


# ---------------- Neustart ----------------
STEUERUNG = Path(os.environ.get('NEXUS_STEUERUNG', '/steuerung'))
_neustart: asyncio.Task | None = None
updates = Updates(STEUERUNG, merkdatei=Path(os.environ['NEXUS_DATEN']) / 'versionen.json' if os.environ.get('NEXUS_DATEN') else None)


async def _neu_starten(warten: float = 25) -> None:
    try:  # ein Dienst auf dem Rechner wartet auf diese Datei und startet alle Teile neu (helfer/)
        if not (STEUERUNG / 'bereit').exists():
            raise OSError('ohne Dienst eingerichtet')
        (STEUERUNG / 'neustart').write_text(str(time.time()))
        await asyncio.sleep(warten)
        LOG.warning('Der Neustart-Dienst antwortet nicht, nur Kern und Modell werden neu gestartet')
    except OSError as e:
        LOG.warning('Neustart-Signal nicht moeglich (%s), nur Kern und Modell werden neu gestartet', e)
    try:
        await kern.http.post(kern.llm_url + '/models/unload', json={'model': kern.llm_modell}, timeout=10)
    except httpx.HTTPError:
        pass
    os._exit(0)  # Docker bzw. Podman startet den Kern sofort wieder (restart: unless-stopped)


@app.post('/neustart')
async def neustart():
    global _neustart
    if _neustart and not _neustart.done():
        return JSONResponse({'error': {'message': 'Die Box startet gerade schon neu.'}}, status_code=409)
    if updates.laeuft():
        return JSONResponse({'error': {'message': 'Gerade läuft ein Update, danach startet die Box von selbst neu.'}}, status_code=409)
    if time.time() - START < 15:
        return JSONResponse({'error': {'message': 'Die Box ist gerade erst gestartet. Bitte kurz warten.'}}, status_code=409)
    LOG.info('Neustart ueber die Webseite')
    _neustart = asyncio.create_task(_neu_starten())
    return {'neustart': True, 'start': START}


# ---------------- Womit rechnet die Box? ----------------
def _kern_neu() -> None:
    kern.modelle.vergessen()  # zur neuen Karte gehoert ihr eigenes Startmodell
    asyncio.get_running_loop().call_later(2, os._exit, 0)  # Docker startet den Kern wieder, dann passend zur Karte


hardware = Hardware(Path(os.environ.get('NEXUS_DATEN', '/daten')) / 'hardware.json', STEUERUNG, kern.modelle.ordner,
                    _kern_neu, hoeren='http://' + STT_ZIEL) if os.environ.get('NEXUS_HELFER') == '1' else None


@app.get('/hardware')
async def hardware_lesen():
    return {**hardware.stand(), 'start': START} if hardware else {'noetig': False, 'laeuft': False}


@app.post('/hardware')
async def hardware_waehlen(request: Request):
    try:
        if not hardware or updates.laeuft() or (_neustart and not _neustart.done()):
            raise Fehler('Das geht gerade nicht.')
        hardware.waehlen((await request.json()).get('karte'))
    except (Fehler, ValueError, AttributeError) as e:
        return JSONResponse({'error': {'message': str(e) if isinstance(e, Fehler) else 'Ungültige Angaben.'}}, status_code=409)
    return {**hardware.stand(), 'start': START}


# ---------------- Einrichtungs-Assistent ----------------
einrichtung = Einrichtung(kern, Path(os.environ['NEXUS_DATEN']) / 'einrichtung.json' if os.environ.get('NEXUS_DATEN') else None,
                          {'kern': PORT, 'stt': STT_PORT, 'tts': TTS_PORT}, API_KEY, technik.STIMME)


async def _einrichten(aufgabe):
    try:
        return await aufgabe
    except Problem as e:
        text = str(e)
    except Exception as e:  # noqa: BLE001 - Verbindung weg, Zeit abgelaufen, unerwartete Antwort
        LOG.warning('Einrichtung: %r', e)
        text = 'Home Assistant antwortet gerade nicht. Bitte noch einmal versuchen.'
    return JSONResponse({'error': {'message': text}}, status_code=409)


@app.get('/einrichtung')
async def einrichtung_lesen():
    return {**await einrichtung.stand(), 'adresse': einrichtung.erlaubt or _eigene_ip()}


@app.get('/einrichtung/geraete')
async def einrichtung_geraete():
    return await _einrichten(einrichtung.geraete())


@app.post('/einrichtung/test')
async def einrichtung_test():
    return await selbsttest(kern, STT_PORT, TTS_PORT)


@app.post('/einrichtung/anlegen')
async def einrichtung_anlegen(request: Request):
    async def los():
        d = await request.json()
        einrichtung.anlegen(str(d.get('adresse') or ''), d.get('standard') is True)
        return {'laeuft': True}
    return await _einrichten(los())


@app.post('/einrichtung/probe')
async def einrichtung_probe():
    async def los():
        return {'antwort': await einrichtung.probe()}
    return await _einrichten(los())


@app.post('/einrichtung/fertig')
async def einrichtung_fertig():
    einrichtung.fertig()
    return {'noetig': einrichtung.noetig()}


# ---------------- Updates ----------------
def updates_stand() -> dict:
    """Dazu, was in der Box selbst steckt und nur mit ihr neu wird: Parakeet"""
    fest = [{'name': 'Parakeet (Spracherkennung)', 'version': hoeren.version(), 'aktiv': hoeren.aktiv}] if hoeren and (hoeren.aktiv or hoeren.stand()['da']) else []
    return {**updates.stand(), 'fest': fest}


@app.get('/updates')
async def updates_lesen():
    return updates_stand()


@app.post('/updates/suchen')
async def updates_suchen():
    if not updates.pakete():
        return JSONResponse({'error': {'message': 'Der installierte Stand ist nicht bekannt. Läuft der Helfer der Box?'}}, status_code=409)
    await updates.suchen()
    return updates_stand()


@app.post('/updates/installieren')
async def updates_installieren():
    if updates.laeuft() or (_neustart and not _neustart.done()):
        return JSONResponse({'error': {'message': 'Es läuft schon ein Update oder ein Neustart.'}}, status_code=409)
    if not updates.bereit():
        return JSONResponse({'error': {'message': 'Der Update-Dienst fehlt. Läuft der Helfer der Box?'}}, status_code=409)
    try:
        updates.anstossen()
    except OSError as e:
        LOG.warning('Update-Signal nicht moeglich: %s', e)
        return JSONResponse({'error': {'message': 'Das Update ließ sich nicht starten.'}}, status_code=500)
    LOG.info('Update ueber die Webseite')
    return updates_stand()


@app.post('/selbsttest')
async def selbsttest_machen():
    erg = await selbsttest(kern, STT_PORT, TTS_PORT)
    return PlainTextResponse(''.join(f"{n} {'ok' if gut else 'fehler'}\n" for n, gut in sorted(erg.items())))


# ---------------- Stimmen anlernen ----------------
@app.get('/')
async def seite():
    return FileResponse(Path(__file__).parent / 'seite.html', headers={'Cache-Control': 'no-store'})


@app.get('/stimmen')
async def stimmen_stand():
    return stimmen.stand() if stimmen else {'bereit': False, 'aktiv': False, 'personen': [], 'geraete': {}, 'dazu': {}, 'frisch': [], 'saetze': 0, 'anlernen': None, 'zuletzt': None}


@app.post('/stimmen/anlernen')
async def stimmen_anlernen(request: Request):
    name = ' '.join(str((await request.json()).get('name') or '').split())[:40]
    if not stimmen or not stimmen.modell:
        return JSONResponse({'error': {'message': 'Die Stimmerkennung ist nicht verfügbar.'}}, status_code=503)
    if not name or not all(z.isalnum() or z in " -'." for z in name):
        return JSONResponse({'error': {'message': 'Bitte einen Namen aus Buchstaben eingeben.'}}, status_code=400)
    stimmen.anlernen = {'name': name, 'werte': [], 'seit': time.time()}
    return stimmen.stand()


@app.post('/stimmen/abbrechen')
async def stimmen_abbrechen():
    if stimmen:
        stimmen.anlernen = None
    return await stimmen_stand()


@app.delete('/stimmen/{name}')
async def stimmen_loeschen(name: str):
    if stimmen:
        stimmen.loeschen(name)
    return await stimmen_stand()


@app.delete('/stimmen/{name}/dazu')
async def stimmen_dazu_vergessen(name: str):
    if stimmen:
        stimmen.dazu_vergessen(name)
    return await stimmen_stand()


@app.post('/stimmen/zuordnen')
async def stimmen_zuordnen(request: Request):
    try:
        d = await request.json()
        if not stimmen:
            raise ValueError('Die Stimmerkennung ist nicht verfügbar.')
        stimmen.zuordnen(int(d['nr']), None if d.get('name') is None else str(d['name']))
    except (ValueError, KeyError, TypeError) as e:
        text = str(e) if type(e) is ValueError and 'int()' not in str(e) else 'Ungültige Angaben.'
        return JSONResponse({'error': {'message': text}}, status_code=400)
    return await stimmen_stand()


@app.get('/gelernt')
async def gelernt_lesen():
    return {'an': kern.e.werte['lernen'], 'liste': kern.lernen.liste()}


@app.delete('/gelernt')
async def gelernt_leeren():
    kern.lernen.loeschen()
    return await gelernt_lesen()


@app.delete('/gelernt/{kennung}')
async def gelernt_loeschen(kennung: str):
    kern.lernen.loeschen(kennung)
    return await gelernt_lesen()


@app.get('/v1/models')
async def models():
    return {'object': 'list', 'data': [{'id': 'nexus', 'object': 'model', 'created': 0, 'owned_by': 'nexus-box'}]}


# ---------------- Chat Completions ----------------
@app.post('/v1/chat/completions')
async def chat_completions(request: Request):
    body = await request.json()
    erg = await kern.verarbeiten(body)
    if not body.get('stream'):
        return erg
    return StreamingResponse(_chat_stream(erg), media_type='text/event-stream')


async def _chat_stream(erg: dict):
    msg = erg['choices'][0]['message']
    basis = {'id': erg['id'], 'object': 'chat.completion.chunk', 'created': erg['created'], 'model': erg['model']}

    def chunk(delta, finish=None):
        return 'data: ' + json.dumps({**basis, 'choices': [{'index': 0, 'delta': delta, 'finish_reason': finish}]},
                                     ensure_ascii=False) + '\n\n'
    yield chunk({'role': 'assistant', 'content': ''})
    if msg.get('tool_calls'):
        yield chunk({'tool_calls': [{'index': i, **tc} for i, tc in enumerate(msg['tool_calls'])]})
    if msg.get('content'):
        yield chunk({'content': msg['content']})
    yield chunk({}, erg['choices'][0]['finish_reason'])
    yield 'data: [DONE]\n\n'


# ---------------- Responses API ----------------
def _responses_zu_chat(body: dict) -> dict:
    msgs = []
    if body.get('instructions'):
        msgs.append({'role': 'system', 'content': body['instructions']})
    eingabe = body.get('input') or []
    if isinstance(eingabe, str):
        eingabe = [{'type': 'message', 'role': 'user', 'content': eingabe}]
    for it in eingabe:
        typ = it.get('type', 'message')
        if typ == 'message':
            rolle = it.get('role', 'user')
            msgs.append({'role': 'system' if rolle == 'developer' else rolle, 'content': _text(it.get('content'))})
        elif typ == 'function_call':
            tc = {'id': it.get('call_id'), 'type': 'function',
                  'function': {'name': it.get('name'), 'arguments': it.get('arguments') or '{}'}}
            if msgs and msgs[-1]['role'] == 'assistant' and msgs[-1].get('tool_calls') is not None and not msgs[-1].get('content'):
                msgs[-1]['tool_calls'].append(tc)
            else:
                msgs.append({'role': 'assistant', 'content': None, 'tool_calls': [tc]})
        elif typ == 'function_call_output':
            out = it.get('output')
            msgs.append({'role': 'tool', 'tool_call_id': it.get('call_id'),
                         'content': out if isinstance(out, str) else json.dumps(out, ensure_ascii=False)})
    tools = [{'type': 'function', 'function': {'name': t['name'], 'description': t.get('description', ''),
                                                'parameters': t.get('parameters') or {'type': 'object', 'properties': {}}}}
             for t in body.get('tools') or [] if t.get('type') == 'function']
    return {'messages': msgs, 'tools': tools, 'temperature': body.get('temperature'),
            'max_tokens': body.get('max_output_tokens'), 'response_format': _struktur(body)}


def _struktur(body: dict) -> dict | None:
    """Feste Antwortstruktur (Responses: text.format) in das Chat-Format uebersetzen."""
    f = (body.get('text') or {}).get('format') or {}
    if f.get('type') == 'json_schema':
        return {'type': 'json_schema', 'json_schema': {'name': f.get('name') or 'antwort', 'strict': True,
                                                       'schema': f.get('schema') or {}}}
    return {'type': 'json_object'} if f.get('type') == 'json_object' else None


def _hat_anhang(eingabe) -> bool:
    return isinstance(eingabe, list) and any(
        isinstance(p, dict) and p.get('type') in ('input_image', 'input_file', 'image_url')
        for it in eingabe if isinstance(it, dict) and isinstance(it.get('content'), list) for p in it['content'])


def _chat_zu_output(erg: dict) -> list[dict]:
    msg = erg['choices'][0]['message']
    out = []
    for tc in msg.get('tool_calls') or []:
        out.append({'type': 'function_call', 'id': 'fc_' + uuid.uuid4().hex[:16], 'call_id': tc['id'],
                    'name': tc['function']['name'], 'arguments': tc['function']['arguments'], 'status': 'completed'})
    if msg.get('content') or not out:
        out.append({'type': 'message', 'id': 'msg_' + uuid.uuid4().hex[:16], 'role': 'assistant', 'status': 'completed',
                    'content': [{'type': 'output_text', 'text': msg.get('content') or '', 'annotations': []}]})
    return out


def _response_obj(rid: str, body: dict, output: list, status: str, usage: dict | None = None) -> dict:
    u = usage or {}
    ein, aus = int(u.get('prompt_tokens') or 1), int(u.get('completion_tokens') or 1)
    return {'id': rid, 'object': 'response', 'created_at': int(time.time()), 'status': status, 'model': 'nexus',
            'output': output, 'parallel_tool_calls': True, 'tool_choice': 'auto', 'tools': body.get('tools') or [],
            'metadata': body.get('metadata') or {}, 'error': None, 'incomplete_details': None,
            'usage': {'input_tokens': ein, 'output_tokens': aus, 'total_tokens': ein + aus,
                      'input_tokens_details': {'cached_tokens': 0}, 'output_tokens_details': {'reasoning_tokens': 0}}}


@app.post('/v1/responses')
async def responses(request: Request):
    body = await request.json()
    if _hat_anhang(body.get('input')):
        LOG.warning('Bild oder Datei abgelehnt: das Sprachmodell versteht nur Text')
        return JSONResponse({'error': {'message': 'Dieses Modell kann keine Bilder oder Dateien lesen.',
                                       'type': 'invalid_request_error'}}, status_code=400)
    meta = body.get('metadata') or {}
    chat = _responses_zu_chat(body)
    if meta.get('area_name') and chat['messages'] and chat['messages'][0]['role'] == 'system':
        chat['messages'][0]['content'] += f"\nDer Nutzer spricht im Bereich {meta['area_name']}."
    erg = await kern.verarbeiten(chat)
    rid = 'resp_' + uuid.uuid4().hex[:24]
    output = _chat_zu_output(erg)
    if not body.get('stream'):
        return _response_obj(rid, body, output, 'completed', erg.get('usage'))
    return StreamingResponse(_responses_stream(rid, body, output, erg.get('usage')), media_type='text/event-stream')


async def _responses_stream(rid: str, body: dict, output: list, usage: dict | None = None):
    n = 0

    def ev(typ, **daten):
        nonlocal n
        n += 1
        return f'event: {typ}\ndata: ' + json.dumps({'type': typ, 'sequence_number': n, **daten}, ensure_ascii=False) + '\n\n'
    yield ev('response.created', response=_response_obj(rid, body, [], 'in_progress'))
    for i, it in enumerate(output):
        if it['type'] == 'function_call':
            yield ev('response.output_item.added', output_index=i, item={**it, 'arguments': '', 'status': 'in_progress'})
            yield ev('response.function_call_arguments.delta', output_index=i, item_id=it['id'], delta=it['arguments'])
            yield ev('response.function_call_arguments.done', output_index=i, item_id=it['id'], arguments=it['arguments'])
            yield ev('response.output_item.done', output_index=i, item=it)
        else:
            text = it['content'][0]['text']
            yield ev('response.output_item.added', output_index=i,
                     item={**it, 'status': 'in_progress', 'content': []})
            yield ev('response.content_part.added', output_index=i, item_id=it['id'], content_index=0,
                     part={'type': 'output_text', 'text': '', 'annotations': []})
            if text:
                yield ev('response.output_text.delta', output_index=i, item_id=it['id'], content_index=0, delta=text,
                         logprobs=[])
            yield ev('response.output_text.done', output_index=i, item_id=it['id'], content_index=0, text=text,
                     logprobs=[])
            yield ev('response.content_part.done', output_index=i, item_id=it['id'], content_index=0,
                     part=it['content'][0])
            yield ev('response.output_item.done', output_index=i, item=it)
    yield ev('response.completed', response=_response_obj(rid, body, output, 'completed', usage))


def main():
    import uvicorn
    uvicorn.run(app, host='0.0.0.0', port=PORT, log_level='warning')


if __name__ == '__main__':
    main()
