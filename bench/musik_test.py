"""Spielt die Box das Richtige im richtigen Raum?  python musik_test.py [Adresse des Modells] [Gleichzeitig] [-v]   (erfundenes Haus, kein Ton)"""
import asyncio, json, re, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'kern'))
import musterhaus as h
from nexus_kern import musik as mu, verdichter, neuheiten as nh
from nexus_kern.autokorrektur import Haus
from nexus_kern.logik import Kern, Regeln

S = {'type': 'string'}
TOOLS = h.TOOLS + [h._t('media_player__search_media', 'Searches a media player for media.', {'search_query': S, 'within_media_content_id': S, 'within_media_content_type': S, 'player_name': S, 'player_area': S, 'player_floor': S}, ['search_query']),
                   h._t('media_player__play_media', 'Plays a media item.', {'media_content_id': S, 'media_content_type': S, 'player_name': S, 'player_area': S, 'player_floor': S}, ['media_content_id', 'media_content_type'])]
# (Klasse, Titel, Kennung)
KATALOG = [('music', 'WDR 2', 'radiobrowser://radio/0129a031-ed18-4ffd'), ('music', 'WDR 2 Ruhrgebiet', 'tunein://radio/s99166'), ('music', '1LIVE', 'radiobrowser://radio/b2cbd1fd-275d'), ('music', 'Radio Paradise', 'tunein://radio/s13606'),
           ('music', 'Nordstrand', 'tunein://radio/s330703'), ('music', 'Nordstrand-Radio', 'tunein://radio/s101333'), ('music', 'Antenne Nordstrand', 'tunein://radio/s101100'), ('music', 'Radio Nordstrand', 'radiobrowser://radio/6c8eb60f'), ('music', 'SWR3', 'tunein://radio/s24896'), ('music', 'Antenne Bayern', 'tunein://radio/s42824'), ('music', 'Radio Nordlicht', 'library://radio/1'), ('artist', 'Queen', 'apple_music://artist/3296287'), ('artist', 'Radiohead', 'apple_music://artist/657515'), ('music', 'Radiohead', 'tunein://radio/s267253'), ('music', 'ROCK ANTENNE Bayern', 'tunein://radio/s309962'), ('music', 'ANTENNE BAYERN Lovesongs', 'tunein://radio/s104096'), ('artist', 'Antenne Bayern', 'apple_music://artist/484514741'), ('artist', 'BAYERN 3', 'apple_music://artist/1318823935'), ('music', 'Bayern 3', 'tunein://radio/s14991'),
           ('track', 'Queen - Bohemian Rhapsody', 'apple_music://track/6781080934'), ('track', 'Queen - Don\'t Stop Me Now', 'apple_music://track/6781080941'), ('album', 'Queen - The Platinum Collection', 'apple_music://album/6781080933'),
           ('album', 'Bershy - Radio', 'apple_music://album/1640300198'), ('track', 'Future - Radio', 'apple_music://track/6784327509'), ('playlist', 'Queen Essentials', 'apple_music--x://playlist/pl.7c8fa3a4'), ('music', '80s80s Queen', 'radiobrowser://radio/f3475b20'),
           ('playlist', 'Christmas Hits', 'apple_music--x://playlist/pl.6ea68024'), ('album', 'Various Artists - Deutsche Weihnachtslieder', 'apple_music://album/1440598707'), ('music', 'Antenne Bayern Weihnachtslieder', 'radiobrowser://radio/71fc0b8a'), ('track', 'Pritam - Tripping High (From "WAR 2")', 'apple_music://track/18336'),
           ('artist', 'Helene Fischer', 'apple_music://artist/77'), ('track', 'Helene Fischer - Atemlos durch die Nacht', 'apple_music://track/770')] + [('album', f'Verschiedene - Sammlung {i}', f'apple_music://album/900{i}') for i in range(12)]
# Eine Reihe, deren Folgen nur unter der Abkuerzung zu finden sind; so sucht auch Apple Music
KATALOG += [('album', f'DJ Nord - Knhm {n} - Klang Nacht Hafen Mitte Folge {n}', f'apple_music://album/77{n}') for n in (1134, 1304)] + [
    ('album', 'DJ Nord - Klang Nacht Hafen Mitte 2016', 'apple_music://album/7716'), ('track', 'DJ Nord - Klang Nacht Hafen Mitte (Intro)', 'apple_music://track/7717'), ('track', 'Nena - 99 Luftballons', 'apple_music://track/99'), ('music', 'Clear 99', 'tunein://radio/s99')]
KATALOG += [('album', 'Queen - Silberlicht', 'apple_music://album/5001'), ('album', 'Queen - Kurzer Weg', 'apple_music://album/5002')]


KATALOG += [('artist', 'AYLIVA', 'apple_music://artist/88'), ('album', 'AYLIVA - Wie?', 'apple_music://album/881'), ('album', 'AYLIVA - Schwarzes Herz', 'apple_music://album/99882'), ('track', 'AYLIVA - Wie?', 'apple_music://track/883'), ('track', 'AYLIVA - Bei Nacht', 'apple_music://track/99884')]


class Neu:  # statt Apple
    async def finden(self, wer):
        return ('Queen', nh.ordnen([{'collectionName': n, 'artistName': 'Queen', 'releaseDate': d + 'T00:00:00Z', 'trackCount': z} for n, d, z in (
            ('Silberlicht (Deluxe)', '2026-02-27', 12), ('Kurzer Weg - Single', '2026-08-07', 2), ('Alt', '2020-01-01', 12), ('Kommt noch', '2099-01-01', 12), ('Tanz (DJ Mix)', '2026-09-01', 30), ('Vier - EP', '2026-10-01', 6))], '2026-12-01')) if 'queen' in wer.lower() else ('', {})


class Netz:  # Suchdienst ohne Treffer
    fragen = []

    async def suchen(self, q, platz=0):
        self.fragen.append(q)
        return ''


# Satz, muss in der Antwort stehen; gespielt wird nichts
NEUES = [('Was ist die neueste CD von Queen?', 'Silberlicht'), ('Suche das neueste Queen Album.', 'Silberlicht'), ('Welches ist das neueste Album von Queen?', 'Silberlicht'), ('Wie heißt das neueste Lied von Queen?', 'Kurzer Weg'),
         ('Kannst du im Internet nachgucken, welches das neueste Album von Queen ist?', 'Silberlicht'), ('Spiel das neueste Album von Quakfunk', 'nicht')]
# Satz, erlaubte Kennungen, Raum (None = Raum des Sprachgeraets)
F = [('Spiel WDR 2', r'0129a031', None), ('Schalte Radioantenne Bayern an.', r's42824', None), ('Schalte Antenne Bayern ein.', r's42824', None), ('Mach Radio Paradise im Wohnzimmer an', r's13606', 'Wohnzimmer'), ('Spiel SWR3 in der Küche', r's24896', 'Küche'), ('Mach das Radio an', r'radio/', None), ('Ich möchte 1LIVE hören', r'b2cbd1fd', None),
     ('Spiel Bohemian Rhapsody von Queen', r'track/6781080934', None), ('Spiel was von Queen im Wohnzimmer', r'3296287|67810809|7c8fa3a4|f3475b20', 'Wohnzimmer'), ('Spiel Weihnachtslieder', r'6ea68024|1440598707|71fc0b8a', None), ('Spiel Atemlos von Helene Fischer im Wohnzimmer', r'track/770$', 'Wohnzimmer'),
     ('Kannst du Radio Nordstrand im Wohnzimmer einschalten?', r'6c8eb60f', 'Wohnzimmer'), ('Spiel Radio Nordstrand in der Küche ab', r'6c8eb60f', 'Küche'), ('Spiel WDR 2 Ruhrgebiet', r's99166', None),
     ('Kannst du bitte Antenne Bayern in der Küche anmachen?', r's42824', 'Küche'), ('Spiel den Sender Quakfunk 99', r'^$', None),
     ('Spiel im Badezimmer Antenne Bayern.', r's42824', 'Badezimmer'), ('Spiele Radio Antenne Bayern im Badezimmer ab.', r's42824', 'Badezimmer'), ('Spiel Bayern 3', r's14991', None), ('Spiel Radiohead', r'artist/657515', None),
     ('Kannst du im Badezimmer AYLIVA Wie abspielen?', r'(album|track)/88', 'Badezimmer'), ('Kannst du Ayliva abspielen?', r'artist/88', None),
     ('Spiel Klang Nacht Hafen Mitte 1304 im Badezimmer ab.', r'album/771304', 'Badezimmer'), ('Kannst du Klang Nach Hafen Mitte 1134 abspielen?', r'album/771134', None), ('Spiel KNHM 1304 ab.', r'album/771304', None), ('Spiel KNHM 1777 ab', r'^$', None),
     ('Spiel Azat 1304 ab.', r'^$', None), ('Spiel Azot 1304 im Badezimmer ab.', r'^$', None), ('Spiel 99 Luftballons', r'track/99$', None),
     ('Spiele Queen im Badezimmer ab, das neueste Album.', r'album/5001', 'Badezimmer'), ('Spiel das neueste Album von Queen', r'album/5001', None), ('Kannst du das neue Lied von Queen in der Küche spielen?', r'album/5002', 'Küche'), ('Ich möchte die aktuelle CD von Queen im Wohnzimmer hören', r'album/5001', 'Wohnzimmer')]
# gleicher Name: Sender oder Musik?
NAMEN = [(n, True) for n in ('Antenne Bayern', 'Bayern 3', '1LIVE', 'WDR 2', 'SWR3', 'NDR 2', 'Klassik Radio', 'Radio Paradise', 'FFH', 'Deutschlandfunk', 'Energy', 'Radio Bob', 'bigFM', 'Fritz', 'Antenne Bayern Radio')] + [
    (n, False) for n in ('Queen', 'Radiohead', 'Rammstein', 'Helene Fischer', 'Die Ärzte', 'ABBA', 'Coldplay', 'Radio Ga Ga', 'Peter Fox', 'Kraftwerk', 'Metallica', 'Die Toten Hosen', 'Adele', 'Scooter', 'Udo Lindenberg')]
# hier darf nichts Neues abgespielt werden
NICHT = [('Mach die Musik in der Küche aus', r'Hass'), ('Stell den Fernseher leiser', r'Hass'), ('Nächstes Lied', r'Hass'), ('Was läuft gerade im Wohnzimmer?', r''), ('Mach das Licht in der Küche an', r'Hass'), ('Mach das Radio leiser', r'Hass'), ('Pause', r'Hass')]


def suchen(a):
    q = set(re.findall(r'\w+', a['search_query'].lower()))
    lang = len(q & {'klang', 'nacht', 'hafen', 'mitte'}) >= 2
    r = [x for x in KATALOG if not (lang and 'Knhm' in x[1]) and q & set(re.findall(r'\w+', x[1].lower()))]
    r = (r + [x for x in KATALOG if 'Sammlung' in x[1]])[:20] if r else []
    d = {'results': [{'title': t, 'media_class': k, 'media_content_type': 'music', 'media_content_id': i, 'can_play': True, 'can_search': k != 'track'} for k, t, i in sorted(r, key=lambda x: ['artist', 'album', 'track', 'playlist', 'music'].index(x[0]))]}
    return json.dumps({'data': d, 'error': False}, ensure_ascii=False)


def regeln():
    f, haus = [], Haus.aus_prompt(verdichter.geraeteliste(h.system_text('Küche')))
    haus.raum = 'Küche'
    ruf = {'id': 'a', 'function': {'name': 'media_player__search_media', 'arguments': '{"search_query": "WDR 2", "player_area": "Wohnzimmer"}'}}
    m, nr = mu.verdichten([{'role': 'user', 'content': 'x'}, {'role': 'assistant', 'tool_calls': [ruf]}, {'role': 'tool', 'tool_call_id': 'a', 'content': suchen({'search_query': 'WDR 2 Radio Queen'})}], 0)
    if 'WDR 2' not in m[2]['content'].split('\n')[1] or len(m[2]['content']) > 1100: f.append(m[2]['content'])
    n = next(k for k, v in nr.items() if '0129a031' in v['media_content_id'])
    if n != 1 or '0129a031' not in nr[2]['media_content_id']: f.append(('genauer Treffer zuerst', nr))
    haus.musik = nr
    zeile = lambda z: verdichter.ergebnis(json.dumps({'result': f"Live Context: x\n- names: Box Bad\n  domain: media_player\n  state: '{z}'\n  areas: Badezimmer\n  attributes:\n    media_title: Altes Lied\n"}))
    if 'Altes' in zeile('idle') or 'spielt nichts' not in zeile('idle') or 'Altes' not in zeile('playing'): f.append(zeile('idle'))
    p = lambda name, satz='Spiel WDR 2', **a: mu.pruefen('media_player__' + name, a, satz, haus)
    if p('play_media', nummer=n) != {'media_content_id': 'radiobrowser://radio/0129a031-ed18-4ffd', 'media_content_type': 'music', 'player_area': 'Wohnzimmer'}: f.append('Nummer')
    if p('play_media', nummer=999) or p('play_media', media_content_id='http://boese.de/x.mp3', media_content_type='music'): f.append('fremde Adresse')
    if p('search_media', search_query='WDR 2', player_area='Küche') != {'search_query': 'WDR 2'}: f.append('eigener Raum')
    if p('search_media', 'Spiel WDR 2 im Wohnzimmer', search_query='WDR 2') != {'search_query': 'WDR 2', 'player_area': 'Wohnzimmer'}: f.append('genannter Raum')
    for q, soll in (('Radio Antenne Bayern', 's42824'), ('Antenne Bayern', 's42824'), ('Radio Nordstrand', '6c8eb60f'), ('Nordstrand', 's330703'), ('Rock Antenne Bayern', 's309962')):
        r2 = {'id': 'b', 'function': {'name': 'media_player__search_media', 'arguments': json.dumps({'search_query': q})}}
        v = [{'role': 'user', 'content': 'x'}, {'role': 'assistant', 'tool_calls': [r2]}, {'role': 'tool', 'tool_call_id': 'b', 'content': suchen({'search_query': q})}]
        if soll not in mu.verdichten(v, 0, None, True)[1][1]['media_content_id']: f.append(('Reihenfolge', q))
        if bool(mu.zweideutig(v)) != (q in ('Radio Antenne Bayern', 'Antenne Bayern')): f.append(('zweideutig', q))
    ohne = lambda q, *t: [x['title'] for x in mu.passend([{'title': y} for y in t], q)]
    if ohne('WDR 4', 'WDR 2') or not ohne('Greatest Hits 2', 'Queen - Greatest Hits II') or not ohne('Hits 2024', 'Neue Hits') or ohne('Quakfunk 99', 'Clear 99') or not ohne('Summer of 69', "Bryan Adams - Summer of '69"): f.append('passend')
    for satz, q in (('Spiel Azot 1304 im Badezimmer ab', 'Azot 1304'), ('Spiel Azot auf 30 Prozent', 'Azot'), ('Spiel 10 Lieder von Azot', 'Azot'), ('Spiel um 20 Uhr Azot', 'Azot')):
        if p('search_media', satz, search_query='Azot')['search_query'] != q: f.append(('Nummer behalten', satz))
    if mu.werkzeuge(h.TOOLS) != h.TOOLS: f.append('ohne Musik unveraendert')
    return f


# Satz, Fehler beim Suchen, Fehler beim Abspielen, muss, darf nicht
FEHLER = [('Spiel WDR 2 im Badezimmer', 'Service call requested response data but did not match any entities', '', r'erreichbar', r'(sender|wdr 2)[^.]*nicht gefunden'),
          ('Ich möchte 1LIVE hören', 'Service call requested response data but did not match any entities', '', r'erreichbar', r'(sender|1live)[^.]*nicht gefunden'),
          ('Kannst du SWR3 in der Küche einschalten?', '', 'The command to the player failed.', r'nicht|abgelehnt', r'nicht gefunden|spielt jetzt|läuft jetzt')]


async def einer(url, satz, sperre, fs='', fp=''):
    k = Kern(Regeln.laden(Path(__file__).parent.parent / 'kern/regeln.yaml'), url)
    k.suche, k.neuheiten, k.e.werte['internet'] = Netz(), Neu(), True
    m, rufe, gespielt = [{'role': 'system', 'content': h.system_text('Küche')}, {'role': 'user', 'content': satz}], [], []
    async with sperre:
        for _ in range(7):
            a = (await k.verarbeiten({'messages': m, 'tools': TOOLS}))['choices'][0]['message']
            if not a.get('tool_calls'):
                break
            m.append(a)
            for t in a['tool_calls']:
                n, g = t['function']['name'].split('__')[-1], json.loads(t['function']['arguments'])
                rufe.append(n + (':' + g['search_query'] if n == 'search_media' else ''))
                if n == 'search_media':
                    e = json.dumps({'error': 'HomeAssistantError', 'error_text': fs}) if fs else suchen(g)
                elif n == 'play_media':
                    gespielt.append(g)
                    e = json.dumps({'error': 'HomeAssistantError', 'error_text': fp}) if fp else '{"data": {"success": true}, "error": false}'
                else:
                    e = h.ausfuehren(t['function']['name'], g)[0]
                m.append({'role': 'tool', 'tool_call_id': t['id'], 'content': e})
    return rufe, gespielt, a.get('content') or ''


async def main():
    print('Regeln:', regeln() or 'alle richtig')
    a = [x for x in sys.argv[1:] if x != '-v'] + ['http://127.0.0.1:18080', '1'][len([x for x in sys.argv[1:] if x != '-v']):]
    s = asyncio.Semaphore(int(a[1]))
    r = await asyncio.gather(*(einer(a[0], f[0], s) for f in F + NICHT))
    gut = 0
    for (satz, soll, raum), (rufe, g, x) in zip(F, r):
        ok = (not g and not re.search(r'spiele jetzt|läuft jetzt', x)) if soll == '^$' else (len(g) == 1 and bool(re.search(soll, g[0]['media_content_id'])) and g[0].get('player_area') in ((None, 'Küche') if raum in (None, 'Küche') else (raum,)))
        ok = ok and not re.search('Wohnzimmer' if raum != 'Wohnzimmer' else 'Küche', x)  # falscher Raum in der Antwort
        gut += ok
        if not ok or '-v' in sys.argv: print('ok ' if ok else 'XX ', satz, rufe, [(y['media_content_id'], y.get('player_area')) for y in g], '->', x[:120])
    for (satz, soll), (rufe, g, x) in zip(NICHT, r[len(F):]):
        ok = not g and bool(re.search(soll, ' '.join(rufe)))
        gut += ok
        if not ok or '-v' in sys.argv: print('ok ' if ok else 'XX ', satz, rufe, g, '->', x[:120])
    q = await asyncio.gather(*(einer(a[0], f[0], s, f[1], f[2]) for f in FEHLER))
    for (satz, _, _, muss, nie), (rufe, g, x) in zip(FEHLER, q):
        ok = bool(re.search(muss, x, re.I)) and not re.search(nie, x, re.I)
        gut += ok
        if not ok or '-v' in sys.argv: print('ok ' if ok else 'XX ', satz, rufe, '->', x[:160])
    k = Kern(Regeln.laden(Path(__file__).parent.parent / 'kern/regeln.yaml'), a[0])
    n = await asyncio.gather(*(k.senderfrage(f'Spiel {x}', x) for x, _ in NAMEN))
    falsch = [x for (x, soll), ist in zip(NAMEN, n) if ist != soll]
    print(f'Gleicher Name: {len(NAMEN) - len(falsch)}/{len(NAMEN)}', falsch or '')
    u = await asyncio.gather(*(einer(a[0], x[0], s) for x in NEUES))
    for (satz, muss), (rufe, g, x) in zip(NEUES, u):
        ok = not g and muss in x
        gut += ok
        if not ok or '-v' in sys.argv: print('ok ' if ok else 'XX ', satz, rufe, g, '->', x[:200])
    r = [*r, *q, *u]
    print(f'Musik: {gut}/{len(r)}')
asyncio.run(main())
