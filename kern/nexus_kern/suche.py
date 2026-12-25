"""Internetsuche: fragt den eigenen Suchdienst (SearXNG) und liest die besten Seiten. Nur wenn auf der Webseite eingeschaltet.

Hinaus gehen nur die Suchwoerter, nie Namen von Personen aus dem Zuhause. Was auf Internetseiten steht, sieht das Modell in einer
eigenen Anfrage OHNE Werkzeuge: Eine fremde Seite kann dadurch nichts schalten.
"""
from __future__ import annotations

import asyncio
import html
import ipaddress
import logging
import re
import socket
import time
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

import httpx

from .autokorrektur import _n

LOG = logging.getLogger('nexus_kern')
NAME = 'internet_suche'
WERKZEUG = {'type': 'function', 'function': {
    'name': NAME,
    'description': 'Sucht im INTERNET. Für Aktuelles (Nachrichten, Sport, Preise, Öffnungszeiten, Veranstaltungen, Wetter in anderen Orten) und für '
                   'Wissensfragen, bei denen du nicht ganz sicher bist. NICHT für Geräte, Räume, Personen oder Termine im Zuhause.',
    'parameters': {'type': 'object', 'required': ['suchbegriff'], 'properties': {
        'suchbegriff': {'type': 'string', 'description': 'Kurze Suchwörter wie in einer Suchmaschine, ohne Namen von Personen aus dem Zuhause'}}}}}
WEG = {'script', 'style', 'nav', 'footer', 'header', 'noscript', 'svg', 'form', 'aside', 'button', 'iframe', 'template'}
BLOCK = {'p', 'div', 'li', 'tr', 'h1', 'h2', 'h3', 'h4', 'br', 'section', 'article', 'table', 'td', 'th', 'dd', 'dt'}
KLEIN = {'der', 'die', 'das', 'und', 'ist', 'wie', 'was', 'wer', 'wann', 'wo', 'hat', 'im', 'in', 'am', 'ein', 'eine', 'von', 'den', 'dem', 'für', 'fuer', 'zu'}


class _Text(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tief, self.teile = 0, []

    def handle_starttag(self, tag, attrs):
        if tag in WEG:
            self.tief += 1
        elif tag in BLOCK:
            self.teile.append(' | ' if tag in ('td', 'th') else '\n')

    def handle_endtag(self, tag):
        if tag in WEG:
            self.tief = max(0, self.tief - 1)
        elif tag in BLOCK and tag not in ('td', 'th'):
            self.teile.append('\n')

    def handle_data(self, data):
        if not self.tief:
            self.teile.append(data)


def seitentext(quelle: str) -> str:
    p = _Text()
    p.feed(quelle)
    zeilen = (re.sub(r'\s+', ' ', z).strip(' |') for z in ''.join(p.teile).split('\n'))
    return '\n'.join(z for z in zeilen if len(z) > 2)


def _woerter(text: str) -> set[str]:
    return {w for w in _n(text).split() if len(w) > 2 and w not in KLEIN}


def beste_stellen(text: str, frage: str, platz: int) -> str:
    """Die Abschnitte, in denen die Suchwoerter am dichtesten stehen, in der Reihenfolge der Seite."""
    stuecke, akt = [], ''
    for z in text.split('\n'):
        if len(akt) + len(z) > 350 and akt:
            stuecke.append(akt)
            akt = ''
        akt = (akt + ' / ' + z[:350]) if akt else z[:350]
    stuecke = (stuecke + [akt])[:400]
    w = _woerter(frage)
    wert = [len(w & _woerter(s)) + 0.5 * bool(re.search(r'\d', s)) - i / 400 for i, s in enumerate(stuecke)]
    wahl, laenge = [], 0
    for i in sorted(range(len(stuecke)), key=lambda i: -wert[i]):
        if laenge + len(stuecke[i]) > platz:
            break
        wahl.append(i)
        laenge += len(stuecke[i])
    return '\n'.join(stuecke[i] for i in sorted(wahl))


async def _oeffentlich(url: str) -> bool:
    """Nur echte Internetadressen, nie Geraete im Heimnetz."""
    u = urlsplit(url)
    if u.scheme not in ('http', 'https') or not u.hostname or u.port not in (None, 80, 443):
        return False
    try:
        adr = await asyncio.get_running_loop().getaddrinfo(u.hostname, None, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError):
        return False
    return bool(adr) and all(ipaddress.ip_address(a[4][0].split('%')[0]).is_global for a in adr)


def ohne_personen(suchbegriff: str, haus, nutzer: str = '') -> str:
    """Namen der Personen aus Home Assistant und des erkannten Sprechers verlassen das Haus nicht."""
    namen = {nutzer, *(x for g in haus.geraete if g.domain == 'person' for x in g.alle_namen())}
    for n in sorted((n for n in namen if len(n) > 1), key=len, reverse=True):
        suchbegriff = re.sub(rf'\b{re.escape(n)}s?\b', ' ', suchbegriff, flags=re.I)
    return re.sub(r'\s+', ' ', suchbegriff).strip()[:150]


class Suche:
    def __init__(self, adresse: str):
        self.adresse = adresse.rstrip('/')
        self.http = httpx.AsyncClient(timeout=6, headers={'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0 Safari/537.36',
                                                          'Accept-Language': 'de'})

    async def lebt(self) -> bool:
        try:
            return (await self.http.get(self.adresse + '/healthz', timeout=2)).status_code == 200
        except httpx.HTTPError:
            return False

    async def _seite(self, url: str) -> str:
        try:
            for _ in range(4):
                if not await _oeffentlich(url):
                    return ''
                async with self.http.stream('GET', url, follow_redirects=False) as r:
                    if r.is_redirect:
                        url = urljoin(url, r.headers.get('location', ''))
                        continue
                    if r.status_code != 200 or 'html' not in r.headers.get('content-type', ''):
                        return ''
                    roh = b''
                    async for teil in r.aiter_bytes():
                        roh += teil
                        if len(roh) > 1_500_000:
                            break
                    return await asyncio.to_thread(seitentext, roh.decode(r.encoding or 'utf-8', 'replace'))
        except (httpx.HTTPError, httpx.InvalidURL, ValueError, LookupError):
            pass
        return ''

    async def suchen(self, suchbegriff: str, platz: int = 5500) -> str:
        """-> Treffer als Text, '' = nichts gefunden"""
        t = time.time()
        try:
            r = await self.http.get(self.adresse + '/search', params={'q': suchbegriff, 'format': 'json', 'language': 'de'})
            r.raise_for_status()
            d = r.json()
        except (httpx.HTTPError, ValueError) as e:
            LOG.warning('Internetsuche nicht moeglich: %s', type(e).__name__)
            return ''
        treffer = [x for x in d.get('results') or [] if urlsplit(x.get('url') or '').hostname and (x.get('content') or '').strip()][:6]
        if not treffer:
            return ''

        async def lesen(x):
            try:
                return await asyncio.wait_for(self._seite(x['url']), 2.5)
            except TimeoutError:
                return ''
        seiten = await asyncio.gather(*map(lesen, treffer[:3]))
        kurz = [f"[{urlsplit(x['url']).hostname}] {html.unescape(x.get('title') or '')}"
                f"{' (' + x['publishedDate'][:10] + ')' if x.get('publishedDate') else ''}: {html.unescape(x['content'])[:300]}" for x in treffer]
        text = 'Treffer:\n' + '\n'.join(kurz)
        voll = [(x, s) for x, s in zip(treffer, seiten) if len(s) > 200][:2]
        for x, s in voll:
            text += f"\n\nAus der Seite {urlsplit(x['url']).hostname}:\n" + beste_stellen(s, suchbegriff, (platz - len('\n'.join(kurz))) // len(voll))
        LOG.info('Internetsuche: %d Treffer, %d Seiten gelesen, %.1fs', len(treffer), len(voll), time.time() - t)
        return text[:platz + 300]
