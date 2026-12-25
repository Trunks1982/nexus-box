"""Einrichtungs-Assistent: traegt die Box auf Knopfdruck in Home Assistant ein (Wyoming, Nexus, Sprachassistent).

Erst wird nur gelesen und gezeigt, was fehlt. Angelegt wird ausschliesslich nach dem Klick auf der Webseite, und nur,
was es noch nicht gibt; Vorhandenes wird nicht veraendert. Als Adresse ist nur die der Box selbst erlaubt: Sonst koennte
jemand im Netz Home Assistant dazu bringen, Gesprochenes woandershin zu schicken.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import socket
from pathlib import Path
from urllib.parse import urlsplit

import httpx

LOG = logging.getLogger('nexus_kern')
NEXUS = 'nexus_conversation'
NAME = 'Nexus-Box'
TEILE = ('hoeren', 'sprechen', 'nexus', 'assistent')
SCHALTBAR = {'light', 'switch', 'cover', 'climate', 'media_player', 'fan', 'lock', 'vacuum'}
FEHLER = {'cannot_connect': 'Home Assistant erreicht die Box unter dieser Adresse nicht. Stimmt die Adresse, und lässt eine Firewall die Verbindung zu?',
          'invalid_auth': 'Der Schlüssel der Box wurde nicht angenommen.', 'no_services': 'Der Dienst der Box hat sich nicht richtig gemeldet. Bitte kurz warten und noch einmal versuchen.'}
PROBESATZ = 'Wie spät ist es?'  # fest: hierueber soll niemand etwas schalten koennen


class Problem(Exception):
    """Mit einem Text, der so auf der Webseite stehen darf."""


def eigene_adresse(text: str, erlaubt: str = '') -> str:
    """Nur Adressen, die wirklich zu diesem Rechner gehoeren (oder als BOX_ADRESSE in compose.yaml stehen)."""
    host = (text or '').strip().strip('[]')
    if not host or any(z in host for z in ' /@?#') or host == 'localhost':
        raise Problem('Bitte die Adresse dieses Rechners eingeben, zum Beispiel 192.168.1.50.')
    if erlaubt and host == erlaubt:
        return host
    try:
        ziele = {(a[0], a[4][0]) for a in socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)}
    except (OSError, UnicodeError):
        ziele = set()
    for art, ip in ziele:
        if ip.startswith('127.') or ip == '::1':
            continue
        try:  # nur eigene Adressen lassen sich belegen
            with socket.socket(art, socket.SOCK_STREAM) as s:
                s.bind((ip, 0))
                if ip not in ('0.0.0.0', '::'):
                    return host
        except OSError:
            pass
    raise Problem('Diese Adresse gehört nicht zu diesem Rechner. Ist sie trotzdem richtig, trag sie in compose.yaml als BOX_ADRESSE ein.')


async def dienstname(port: int, art: str) -> str | None:
    """Wie nennt sich unser Dienst? So heisst dann auch der Eintrag in Home Assistant."""
    from wyoming.client import AsyncTcpClient
    from wyoming.info import Describe, Info

    async def fragen():
        async with AsyncTcpClient('127.0.0.1', port) as c:
            await c.write_event(Describe().event())
            while (ev := await c.read_event()) is not None:
                if Info.is_type(ev.type):
                    return next((d.name for d in getattr(Info.from_event(ev), art) if d.installed), None)
    try:
        return await asyncio.wait_for(fragen(), 5)
    except Exception:  # noqa: BLE001 - Dienst startet noch
        return None


class Einrichtung:
    def __init__(self, kern, datei: Path | None, ports: dict[str, int], schluessel: str, stimme: str = ''):
        self.kern, self.datei, self.ports, self.schluessel, self.stimme = kern, datei, ports, schluessel, stimme
        self.erlaubt = os.environ.get('NEXUS_BOX_ADRESSE', '')
        self.ergebnis: dict[str, dict] = {}
        self._aufgabe: asyncio.Task | None = None
        self.melder = None  # siehe melden.py

    # ---------- Soll der Assistent von selbst aufgehen? ----------
    def noetig(self) -> bool:
        """Nur bei einer ganz neuen Box: nie benutzt und nicht weggeklickt."""
        k = self.kern
        return not ((self.datei and self.datei.exists()) or k.letzte or (k.merkdatei and k.merkdatei.exists()))

    def fertig(self) -> None:
        if self.datei:
            self.datei.write_text('{"fertig": true}')

    @property
    def laeuft(self) -> bool:
        return bool(self._aufgabe and not self._aufgabe.done())

    # ---------- Lesen ----------
    async def _frage(self, art: str, **mehr):
        if self.kern.zuhause.stand != 'verbunden':
            raise Problem('Die Verbindung zu Home Assistant steht gerade nicht.')
        return await self.kern.zuhause._frage(art, **mehr)

    async def _gibt_es(self, integration: str) -> bool:
        try:
            await self._frage('manifest/get', integration=integration)
            return True
        except RuntimeError:
            return False

    async def lage(self) -> dict:
        """Was ist in Home Assistant schon da?"""
        eintraege, einheiten, assistenten, hacs, nexus, hoert, spricht = await asyncio.gather(
            self._frage('config_entries/get'), self._frage('config/entity_registry/list'), self._frage('assist_pipeline/pipeline/list'),
            self._gibt_es('hacs'), self._gibt_es(NEXUS), dienstname(self.ports['stt'], 'asr'), dienstname(self.ports['tts'], 'tts'))

        def eintrag(domain, titel=None):
            return next((e for e in eintraege if e['domain'] == domain and not e.get('disabled_by') and (titel is None or e['title'] == titel)), None)

        def einheit(e, art):
            return next((x['entity_id'] for x in einheiten if e and x.get('config_entry_id') == e['entry_id'] and not x.get('disabled_by')
                         and x['entity_id'].startswith(art + '.')), None)
        w, p, n = eintrag('wyoming', hoert) if hoert else None, eintrag('wyoming', spricht) if spricht else None, eintrag(NEXUS)
        gehirne = {x['entity_id'] for x in einheiten if x.get('platform') == NEXUS}
        a = next((x for x in assistenten['pipelines'] if x['conversation_engine'] in gehirne), None)

        def benutzt(feld):
            """Hat der Assistent mit der Box schon einen Dienst, der nur anders heisst? Dann keinen zweiten anlegen."""
            x = next((x for x in einheiten if a and x['entity_id'] == a.get(feld)), None)
            return x and next((e for e in eintraege if e['entry_id'] == x.get('config_entry_id')), None)
        w, p = w or benutzt('stt_engine'), p or benutzt('tts_engine')
        return {'hacs': hacs, 'nexus_installiert': nexus, 'dienste': {'hoeren': hoert, 'sprechen': spricht},
                'da': {'hoeren': w and w['title'], 'sprechen': p and p['title'], 'nexus': n and n['title'], 'assistent': a and a['name']},
                'einheiten': {'hoeren': einheit(w, 'stt'), 'sprechen': einheit(p, 'tts'), 'nexus': einheit(n, 'conversation')},
                'standard': bool(a and a['id'] == assistenten.get('preferred_pipeline')), 'assistent_id': a and a['id'],
                'gehirn': a and a['conversation_engine']}

    async def stand(self) -> dict:
        d = {'noetig': self.noetig(), 'laeuft': self.laeuft, 'ergebnis': self.ergebnis, 'ports': self.ports, 'lage': None, 'fehler': None}
        if self.kern.zuhause.stand == 'verbunden':
            try:
                d['lage'] = await self.lage()
            except Problem as e:
                d['fehler'] = str(e)
            except Exception as e:  # noqa: BLE001 - die Seite fragt gleich noch einmal
                LOG.info('Einrichtung: Lage nicht lesbar (%s)', type(e).__name__)
                d['fehler'] = 'Home Assistant antwortet gerade nicht vollständig.'
        return d

    async def geraete(self) -> dict:
        """Freigegebene Geraete, und welche keinen Raum haben."""
        frei, einheiten, geraete, raeume = await asyncio.gather(
            self._frage('homeassistant/expose_entity/list'), self._frage('config/entity_registry/list'),
            self._frage('config/device_registry/list'), self._frage('config/area_registry/list'))
        ids = {e for e, wer in frei['exposed_entities'].items() if wer.get('conversation')}
        geraet = {g['id']: g.get('area_id') for g in geraete}
        reg = {x['entity_id']: x for x in einheiten}
        namen = {r['area_id']: r['name'] for r in raeume}
        ohne, genutzt = [], set()
        for i in sorted(ids):
            x = reg.get(i) or {}
            raum = x.get('area_id') or geraet.get(x.get('device_id'))
            if raum in namen:
                genutzt.add(raum)
            elif i.split('.')[0] in SCHALTBAR:
                z = self.kern.zuhause.zustaende.get(i) or {}
                ohne.append((z.get('a') or {}).get('friendly_name') or x.get('name') or x.get('original_name') or i)
        return {'anzahl': len(ids), 'raeume': sorted(namen[r] for r in genutzt), 'ohne_raum': ohne[:12], 'ohne_raum_mehr': max(0, len(ohne) - 12),
                'schloesser': sum(i.startswith('lock.') for i in ids)}

    # ---------- Anlegen ----------
    async def _rest(self, art: str, pfad: str, daten: dict | None = None) -> dict:
        z = self.kern.zuhause
        async with httpx.AsyncClient(timeout=240, trust_env=False) as c:  # Home Assistant laedt beim ersten Mal evtl. noch Pakete
            r = await c.request(art, z.adresse + '/api/config/config_entries/flow' + pfad, json=daten, headers={'Authorization': 'Bearer ' + z.schluessel})
        if r.status_code >= 400:
            LOG.warning('Einrichtung: Home Assistant antwortet %d', r.status_code)
            raise Problem('Home Assistant hat das nicht angenommen.' if r.status_code != 401 else 'Der Zugangsschlüssel wurde abgelehnt.')
        return r.json()

    async def _eintrag(self, integration: str, daten: dict, vorhandener_ablauf: str | None = None) -> None:
        if vorhandener_ablauf:
            a = await self._rest('POST', '/' + vorhandener_ablauf, {})
        else:
            a = await self._rest('POST', '', {'handler': integration, 'show_advanced_options': False})
            if a.get('type') == 'form' and a.get('step_id') == 'user':
                a = await self._rest('POST', '/' + a['flow_id'], daten)
        if a.get('type') == 'create_entry':
            return
        if a.get('type') == 'form':  # nicht halb offen liegen lassen
            try:
                await self._rest('DELETE', '/' + a['flow_id'])
            except (Problem, httpx.HTTPError, ValueError):
                pass
        grund = a.get('reason') or next(iter((a.get('errors') or {}).values()), '')
        LOG.warning('Einrichtung: %s nicht angelegt (%s)', integration, grund or a.get('type'))
        raise Problem(FEHLER.get(grund, 'Home Assistant hat das nicht angenommen.'))

    async def _warten(self, teil: str) -> str:
        for _ in range(40):  # die Einheit erscheint kurz nach dem Eintrag
            e = (await self.lage())['einheiten'][teil]
            if e:
                return e
            await asyncio.sleep(0.5)
        raise Problem('Der Eintrag ist da, aber Home Assistant hat ihn noch nicht geladen. Bitte gleich noch einmal versuchen.')

    async def _gefunden(self, host: str) -> str | None:
        """Hat Home Assistant genau diese Box schon selbst gefunden? Dann den Fund bestaetigen, sonst bleibt er doppelt stehen."""
        if self.schluessel != 'sk-1':  # beim Bestaetigen traegt die Integration immer diesen ein
            return None
        for f in await self._frage('config_entries/flow/progress'):
            if f.get('handler') == NEXUS and f.get('step_id') == 'discovery_confirm' and \
                    ((f.get('context') or {}).get('title_placeholders') or {}).get('host') == host:
                return f['flow_id']
        return None

    async def _sprache(self, art: str, einheit: str) -> str:
        for a in (await self._frage(f'{art}/engine/list', language='de'))['providers']:
            if a['engine_id'] == einheit and a.get('supported_languages'):
                s = a['supported_languages']
                return 'de' if 'de' in s else next((x for x in ('de-DE', 'de_DE') if x in s), s[0])
        raise Problem('Der Dienst kann kein Deutsch.')

    async def _assistent(self) -> None:
        hoeren, sprechen, nexus = [await self._warten(t) for t in ('hoeren', 'sprechen', 'nexus')]
        s_hoeren, s_sprechen = await self._sprache('stt', hoeren), await self._sprache('tts', sprechen)
        stimmen = (await self._frage('tts/engine/voices', engine_id=sprechen, language=s_sprechen)).get('voices') or []
        await self._frage('assist_pipeline/pipeline/create', name=NAME, language='de', conversation_engine=nexus, conversation_language='de',
                          stt_engine=hoeren, stt_language=s_hoeren, tts_engine=sprechen, tts_language=s_sprechen,
                          tts_voice=next((v['voice_id'] for v in stimmen if v['voice_id'] == self.stimme), None),
                          wake_word_entity=None, wake_word_id=None, prefer_local_intents=False)

    def anlegen(self, adresse: str, standard: bool) -> None:
        if self.laeuft:
            raise Problem('Es wird gerade schon eingetragen.')
        host = eigene_adresse(adresse, self.erlaubt)
        if self.kern.zuhause.stand != 'verbunden':
            raise Problem('Die Verbindung zu Home Assistant steht gerade nicht.')
        self.ergebnis = {}
        self._aufgabe = asyncio.create_task(self._anlegen(host, standard))

    async def _anlegen(self, host: str, standard: bool) -> None:
        netz = f'[{host}]' if ':' in host else host
        schritte = {
            'hoeren': lambda: self._wyoming(host, self.ports['stt']),
            'sprechen': lambda: self._wyoming(host, self.ports['tts']),
            'nexus': lambda: self._nexus(host, f"http://{netz}:{self.ports['kern']}/v1"),
            'assistent': self._assistent}
        teil = ''
        try:
            for teil in TEILE:
                lage = await self.lage()
                if lage['da'][teil]:
                    self.ergebnis[teil] = {'stand': 'da'}
                    continue
                if teil in lage['dienste'] and not lage['dienste'][teil]:
                    raise Problem('Dieser Teil der Box läuft noch nicht. Beim ersten Start lädt er noch, bitte kurz warten.')
                if teil == 'nexus' and not lage['nexus_installiert']:
                    raise Problem('Die Nexus-Integration fehlt noch in Home Assistant.')
                self.ergebnis[teil] = {'stand': 'laeuft'}
                await schritte[teil]()
                self.ergebnis[teil] = {'stand': 'neu'}
                LOG.info('Einrichtung: %s in Home Assistant angelegt', teil)
            if standard and not (lage := await self.lage())['standard'] and lage['assistent_id']:
                teil = 'standard'
                await self._frage('assist_pipeline/pipeline/set_preferred', pipeline_id=lage['assistent_id'])
                self.ergebnis[teil] = {'stand': 'neu'}
        except Problem as e:
            self.ergebnis[teil] = {'stand': 'fehler', 'text': str(e)}
        except Exception as e:  # noqa: BLE001
            LOG.warning('Einrichtung: %s fehlgeschlagen: %r', teil, e)
            self.ergebnis[teil] = {'stand': 'fehler', 'text': 'Home Assistant hat nicht wie erwartet geantwortet. Bitte noch einmal versuchen.'}

    async def _wyoming(self, host: str, port: int) -> None:
        """Steht der Dienst dort schon als "Entdeckt", dann diesen Fund bestaetigen, sonst bliebe er doppelt stehen."""
        name = self.melder.namen.get(port) if self.melder else None
        fund = next((f['flow_id'] for f in await self._frage('config_entries/flow/progress') if name and f.get('handler') == 'wyoming'
                     and f.get('step_id') == 'zeroconf_confirm' and str((f.get('context') or {}).get('unique_id') or '').startswith(name + '_')), None)
        await self._eintrag('wyoming', {'host': host, 'port': port}, fund)

    async def _nexus(self, host: str, url: str) -> None:
        await self._eintrag(NEXUS, {'base_url': url, 'api_key': self.schluessel}, await self._gefunden(host))

    # ---------- Ausprobieren ----------
    async def probe(self) -> str:
        """Eine feste, harmlose Frage den ganzen Weg: Box -> Home Assistant -> Box."""
        gehirn = (await self.lage())['gehirn']
        if not gehirn:
            raise Problem('Es gibt noch keinen Assistenten mit der Box.')
        r = await self._frage('conversation/process', text=PROBESATZ, agent_id=gehirn, language='de')
        antwort = r['response']
        if antwort.get('response_type') == 'error':
            raise Problem('Home Assistant konnte die Box nicht fragen. Stimmt der Schlüssel der Box im Eintrag „Nexus“?')
        return antwort['speech']['plain']['speech']
