"""Updates der mitgelieferten Programme: nachsehen, ob es neue gibt, und den Dienst auf dem Rechner anstossen (helfer/).

Der Kern selbst darf nichts installieren. Er legt nur eine Datei ab, auf die der Dienst wartet; ihr Inhalt wird nie ausgefuehrt.
Beim Nachsehen gehen nur die Namen der Programmpakete an deren Anbieter (GitHub und Docker Hub).
"""
from __future__ import annotations

import asyncio
import json
import logging
import platform
import re
import time
from datetime import datetime
from pathlib import Path

import httpx

LOG = logging.getLogger('nexus_kern')
NAMEN = {'llm': 'llama.cpp (Sprachmodell)', 'whisper': 'Whisper (Spracherkennung)', 'piper': 'Piper (Stimme der Box)', 'suche': 'SearXNG (Internetsuche)'}
ARTEN = ', '.join(('application/vnd.oci.image.index.v1+json', 'application/vnd.docker.distribution.manifest.list.v2+json',
                   'application/vnd.oci.image.manifest.v1+json', 'application/vnd.docker.distribution.manifest.v2+json'))
TAG = 86400
FRIST = 3600  # laenger dauert kein Update, danach gilt es als abgebrochen


def adresse(paket: str) -> tuple[str, str, str]:
    """'docker.io/searxng/searxng:latest' -> (Server, Name, Fassung)"""
    server, _, rest = paket.partition('/')
    if not rest or not ('.' in server or ':' in server):
        server, rest = 'docker.io', paket
    name, _, fassung = rest.partition(':')
    if server == 'docker.io':
        server = 'registry-1.docker.io'
        name = name if '/' in name else 'library/' + name
    return server, name, fassung or 'latest'


class Updates:
    def __init__(self, ordner: Path, http: httpx.AsyncClient | None = None, merkdatei: Path | None = None):
        self.ordner, self.merkdatei = ordner, merkdatei
        self.versionen: dict[str, str] = {}  # Kennung beim Anbieter -> Version, fuer Pakete, die sie nicht selbst nennen
        try:
            d = json.loads(merkdatei.read_text()) if merkdatei else {}
            self.versionen = {str(k): str(v) for k, v in d.items()}
        except (OSError, ValueError, AttributeError):
            pass
        self.http = http or httpx.AsyncClient(timeout=15, follow_redirects=True)
        self.neueste: dict[str, dict] = {}   # Paket -> {'digest', 'datum'} oder {'fehler'}
        self.geprueft: float | None = None
        self.sucht = False
        self._angestossen = 0.0

    # ---------- Was ist installiert? ----------
    def _version(self, p: dict) -> str | None:
        beim_anbieter = next((self.versionen[d] for d in sorted(p['digests']) if d in self.versionen), None)
        if p['version'] and beim_anbieter and p['version'] != beim_anbieter:
            return f"{p['version']} ({beim_anbieter})"
        return p['version'] or beim_anbieter

    def version(self, teil: str) -> str | None:
        return next((self._version(p) for p in self.pakete() if p['teil'] == teil), None)

    def pakete(self, vorher: bool = False) -> list[dict]:
        """Laufender Stand oder (vorher) der Stand vor dem letzten Update."""
        try:
            zeilen = (self.ordner / 'pakete').read_text().splitlines()
        except (OSError, UnicodeError):
            return []
        out = []
        for z in zeilen[:20]:
            t = z.split()
            if t and t[0].startswith('vorher:') != vorher:
                continue
            if t:
                t[0] = t[0].removeprefix('vorher:')
            if len(t) >= 4 and re.fullmatch(r'[a-z]+', t[0]) and t[2].isdigit():
                out.append({'teil': t[0], 'paket': t[1], 'datum': int(t[2]) or None,
                            'version': None if t[3] == '-' else t[3][:40], 'digests': {x.rsplit('@', 1)[-1] for x in t[4:]}})
        return out

    # ---------- Gibt es Neueres? ----------
    async def _holen(self, art: str, url: str, kopf: dict) -> httpx.Response:
        r = await self.http.request(art, url, headers=kopf)
        if r.status_code == 401 and 'Authorization' not in kopf:  # ohne Anmeldung, der Anbieter gibt jedem einen Lese-Ausweis
            felder = dict(re.findall(r'(\w+)="([^"]*)"', r.headers.get('www-authenticate', '')))
            if not felder.get('realm', '').startswith('https://'):
                raise ValueError('Anmeldung unbekannt')
            t = await self.http.get(felder['realm'], params={k: felder[k] for k in ('service', 'scope') if k in felder})
            t.raise_for_status()
            d = t.json()
            kopf['Authorization'] = 'Bearer ' + (d.get('token') or d['access_token'])
            r = await self.http.request(art, url, headers=kopf)
        r.raise_for_status()
        return r

    async def _nach_nummer(self, basis: str, kopf: dict, fassung: str, gesucht: set[str]) -> None:
        """Pakete ohne eigene Angabe: Welche nummerierte Fassung ist genau dasselbe Paket? Sonst bleibt die Version offen."""
        gesucht = {g for g in gesucht if g not in self.versionen}
        url, namen = f'{basis}/tags/list?n=1000', []
        for _ in range(10 if gesucht else 0):
            r = await self._holen('GET', url, kopf)
            namen += r.json().get('tags') or []
            weiter = re.search(r'<([^>]+)>;\s*rel="?next', r.headers.get('link', ''))
            if not weiter:
                break
            url = str(httpx.URL(url).join(weiter[1]))
            if not url.startswith(basis + '/'):
                break
        nummern = sorted((n for n in namen if re.fullmatch(r'v?\d+(\.\d+)+', n)), key=lambda n: [int(x) for x in re.findall(r'\d+', n)])
        staende = [n for n in namen if re.fullmatch(re.escape(fassung) + '-[0-9a-f]{40}', n)]  # die neuesten stehen hinten
        for n in reversed((nummern or staende)[-12:]):
            if not gesucht:
                break
            d = (await self._holen('HEAD', f'{basis}/manifests/{n}', kopf)).headers.get('docker-content-digest')
            if d in gesucht:
                self.versionen[d] = n if nummern else n[-40:][:7]
                gesucht.discard(d)

    def _merken(self) -> None:
        if not self.merkdatei:
            return
        try:
            neu = self.merkdatei.with_suffix('.neu')
            neu.write_text(json.dumps(dict(list(self.versionen.items())[-50:])))
            neu.replace(self.merkdatei)
        except OSError as e:
            LOG.warning('Versionen nicht gespeichert: %s', e)

    async def _neueste(self, paket: str, digests: set[str], offen: set[str]) -> dict:
        """offen: Kennungen installierter Pakete, deren Version noch unbekannt ist"""
        server, name, fassung = adresse(paket)
        basis, kopf = f'https://{server}/v2/{name}', {'Accept': ARTEN}
        try:
            digest = (await self._holen('HEAD', f'{basis}/manifests/{fassung}', kopf)).headers['docker-content-digest']
        except (httpx.HTTPError, KeyError, ValueError, TypeError) as e:
            LOG.warning('Updates: %s nicht abfragbar (%s)', paket, type(e).__name__)
            return {'fehler': True}
        datum = version = None
        if digest not in digests:
            try:  # das Datum ist nur Beiwerk
                m = (await self._holen('GET', f'{basis}/manifests/{digest}', kopf)).json()
                if 'manifests' in m:
                    art = {'x86_64': 'amd64', 'aarch64': 'arm64'}.get(platform.machine(), platform.machine())
                    d = next(x['digest'] for x in m['manifests'] if x.get('platform', {}).get('architecture') == art)
                    m = (await self._holen('GET', f'{basis}/manifests/{d}', kopf)).json()
                c = (await self._holen('GET', f"{basis}/blobs/{m['config']['digest']}", kopf)).json()
                datum = datetime.fromisoformat(re.sub(r'\.\d+', '', c['created'])).timestamp()
                schild = (c.get('config') or {}).get('Labels') or {}
                if schild.get('org.opencontainers.image.source'):  # sonst ist es die Version des Grundsystems
                    version = str(schild.get('org.opencontainers.image.version') or '')[:40] or None
            except (httpx.HTTPError, KeyError, ValueError, TypeError, StopIteration, AttributeError):
                pass
            if not version:
                offen = offen | {digest}
        try:
            await self._nach_nummer(basis, kopf, fassung, offen)
        except (httpx.HTTPError, KeyError, ValueError, TypeError, AttributeError) as e:
            LOG.info('Updates: Version von %s nicht feststellbar (%s)', paket, type(e).__name__)
        return {'digest': digest, 'datum': datum, 'version': version or self.versionen.get(digest)}

    async def suchen(self) -> None:
        if self.sucht:
            return
        self.sucht = True
        try:
            p = self.pakete()
            offen = {x['paket']: set() for x in p}
            for x in p + self.pakete(vorher=True):
                if not x['version'] or x['teil'] == 'whisper':  # dort aendert sich die Nummer selten, die Kennung immer
                    offen.setdefault(x['paket'], set()).update(x['digests'])
            erg = await asyncio.gather(*(self._neueste(x['paket'], x['digests'], offen[x['paket']]) for x in p))
            self._merken()
            self.neueste = {x['paket']: e for x, e in zip(p, erg)}
            self.geprueft = time.time()
            LOG.info('Updates: %d neu', sum(t['neu'] is True for t in self.stand()['teile']))
        finally:
            self.sucht = False

    async def taeglich(self, an) -> None:
        """Einmal am Tag nachsehen, aber nur, wenn es auf der Webseite eingeschaltet ist."""
        while True:
            await asyncio.sleep(60)
            if an() and time.time() - (self.geprueft or 0) > TAG:
                try:
                    await self.suchen()
                except Exception as e:  # noqa: BLE001 - morgen wieder
                    LOG.warning('Updates: Nachsehen fehlgeschlagen: %r', e)
                    self.geprueft = time.time()

    # ---------- Installieren ----------
    def _letztes(self) -> dict:
        try:
            d = json.loads((self.ordner / 'update.json').read_text())
            return {'zustand': str(d['zustand']), 'schritt': str(d['schritt']), 'zeit': float(d['zeit'])}
        except (OSError, ValueError, KeyError, TypeError):
            return {}

    def laeuft(self) -> bool:
        d, jetzt = self._letztes(), time.time()
        if d.get('zeit', 0) < self._angestossen:  # der Dienst hat sich noch nicht gemeldet
            return jetzt - self._angestossen < 20
        return d.get('zustand') == 'laeuft' and jetzt - d['zeit'] < FRIST

    def bereit(self) -> bool:
        return (self.ordner / 'update_bereit').exists()

    def anstossen(self) -> None:
        (self.ordner / 'update').write_text(str(time.time()))
        self._angestossen = float(int(time.time()))

    def stand(self) -> dict:
        teile, alt = [], {p['teil']: p for p in self.pakete(vorher=True)}
        for p in self.pakete():
            v = alt.get(p['teil'])
            if v and v['digests'] & p['digests']:  # zurueckgestellt, es laeuft wieder der alte Stand
                v = None
            n = self.neueste.get(p['paket'])
            teile.append({'name': NAMEN.get(p['teil'], p['teil']), 'paket': p['paket'], 'datum': p['datum'],
                          'neu': None if not n or n.get('fehler') else n['digest'] not in p['digests'],
                          'neu_datum': (n or {}).get('datum'), 'neu_version': (n or {}).get('version'),
                          'version': self._version(p), 'vorher': {'version': self._version(v), 'datum': v['datum']} if v else None, 'fehler': bool(n and n.get('fehler'))})
        letztes, laeuft = self._letztes(), self.laeuft()
        if self._angestossen and not laeuft and letztes.get('zeit', 0) < self._angestossen:
            letztes = {'zustand': 'fehler', 'schritt': 'dienst', 'zeit': self._angestossen}
        elif letztes.get('zustand') == 'laeuft' and not laeuft:
            letztes = {**letztes, 'zustand': 'fehler', 'schritt': 'abgebrochen'}
        return {'teile': teile, 'geprueft': self.geprueft, 'sucht': self.sucht, 'bereit': self.bereit(), 'laeuft': laeuft, 'letztes': letztes or None}


# ---------- Selbsttest ----------
SATZ = 'Bitte schalte das Licht in der Küche ein.'
PROBE = {'type': 'function', 'function': {'name': 'licht_an', 'description': 'Schaltet das Licht in einem Raum ein', 'parameters': {
    'type': 'object', 'required': ['raum'], 'properties': {'raum': {'type': 'string'}}}}}


async def _modell(kern) -> bool:
    """Versteht das Modell einen Satz und ruft das richtige Werkzeug auf? Es ist ein erfundenes, geschaltet wird nichts."""
    r = await kern.http.post(kern.llm_url + '/v1/chat/completions', timeout=60, json={
        'model': kern.llm_modell, 'temperature': 0, 'max_tokens': 80, 'tools': [PROBE], 'chat_template_kwargs': {'enable_thinking': False},
        'messages': [{'role': 'system', 'content': 'Du steuerst ein Haus mit Werkzeugen.'}, {'role': 'user', 'content': SATZ}]})
    r.raise_for_status()
    rufe = r.json()['choices'][0]['message'].get('tool_calls') or []
    return any(t['function']['name'] == 'licht_an' and 'che' in t['function']['arguments'] for t in rufe)


async def _sprechen(port: int) -> list:
    from wyoming.audio import AudioChunk, AudioStop
    from wyoming.client import AsyncTcpClient
    from wyoming.tts import Synthesize
    teile = []
    async with AsyncTcpClient('127.0.0.1', port) as c:
        await c.write_event(Synthesize(text=SATZ).event())
        while (ev := await c.read_event()) is not None and not AudioStop.is_type(ev.type):
            if AudioChunk.is_type(ev.type):
                teile.append(AudioChunk.from_event(ev))
    return teile


async def _hoeren(port: int, ton: list) -> str:
    from wyoming.asr import Transcribe, Transcript
    from wyoming.audio import AudioStart, AudioStop
    from wyoming.client import AsyncTcpClient
    form = {'rate': ton[0].rate, 'width': ton[0].width, 'channels': ton[0].channels}
    async with AsyncTcpClient('127.0.0.1', port) as c:
        await c.write_event(Transcribe(language='de').event())
        await c.write_event(AudioStart(**form).event())
        for t in ton:
            await c.write_event(t.event())
        await c.write_event(AudioStop().event())
        while (ev := await c.read_event()) is not None:
            if Transcript.is_type(ev.type):
                return Transcript.from_event(ev).text
    return ''


async def selbsttest(kern, stt_port: int, tts_port: int) -> dict[str, bool]:
    """Geht jeder Teil wirklich? Die Box spricht einen Satz und hoert sich selbst zu (ohne Lautsprecher)."""
    erg = {}

    async def probe(name, aufgabe):
        try:
            erg[name] = bool(await asyncio.wait_for(aufgabe, 60))
        except Exception as e:  # noqa: BLE001 - genau das soll der Test herausfinden
            LOG.warning('Selbsttest: %s geht nicht (%s)', name, type(e).__name__)
            erg[name] = False

    async def ton():
        if not tts_port:
            return
        stuecke = []

        async def sprechen():
            stuecke.extend(await _sprechen(tts_port))
            return sum(len(s.audio) for s in stuecke) > 20000
        await probe('sprechen', sprechen())
        st = kern.stimmen
        if stt_port and erg['sprechen'] and not (st and st.anlernen):  # ohne Ton nicht pruefbar; beim Anlernen kaeme die Box ins Profil
            async def hoeren():
                nr = st._nr if st else 0
                text = (await _hoeren(stt_port, stuecke)).lower()
                if st:  # die Stimme der Box gehoert nicht unter "Wer war das?"
                    from .stimmen import _norm
                    st.frisch = [x for x in st.frisch if x['nr'] <= nr or x.get('kennung') != hash(_norm(text))]
                return 'licht' in text
            await probe('hoeren', hoeren())
    await asyncio.gather(probe('modell', _modell(kern)), ton(), *([probe('suche', kern.suche.lebt())] if kern.suche else []))
    return erg
