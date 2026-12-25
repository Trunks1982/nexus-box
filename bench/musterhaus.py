"""Erfundenes Haus fuer die Tests. Nichts hiervon spricht mit Home Assistant."""
import json

# (Name, Aliase, Typ, Bereich, Zustand, Attribute)
GERAETE = [
    ('Deckenlampe Wohnzimmer', ['Wohnzimmerlicht'], 'light', 'Wohnzimmer', 'on', {'brightness': '80'}),
    ('Leselampe', ['Lampe am Sofa'], 'light', 'Wohnzimmer', 'off', {}),
    ('Küchenlicht', ['Licht in der Küche'], 'light', 'Küche', 'off', {}),
    ('Unterschrank LED', [], 'light', 'Küche', 'on', {'brightness': '40'}),
    ('Schlafzimmerlampe', [], 'light', 'Schlafzimmer', 'off', {}),
    ('Badlicht', [], 'light', 'Badezimmer', 'on', {}),
    ('Bürolampe', [], 'light', 'Arbeitszimmer', 'off', {}),
    ('Flurlicht', [], 'light', 'Flur', 'off', {}),
    ('Rollo Wohnzimmer', ['Wohnzimmerrollo'], 'cover', 'Wohnzimmer', 'open', {'current_position': '100', 'device_class': 'shutter'}),
    ('Rollo Schlafzimmer', [], 'cover', 'Schlafzimmer', 'closed', {'current_position': '0', 'device_class': 'shutter'}),
    ('Garagentor', ['Tor der Garage'], 'cover', 'Garage', 'open', {'device_class': 'garage'}),
    ('Kaffeemaschine', [], 'switch', 'Küche', 'off', {}),
    ('Ventilator', [], 'fan', 'Schlafzimmer', 'off', {}),
    ('Fernseher', ['TV'], 'media_player', 'Wohnzimmer', 'playing', {'volume_level': '0.3', 'media_title': 'Nachrichten'}),
    ('Küchenradio', [], 'media_player', 'Küche', 'playing', {'volume_level': '0.5'}),
    ('Temperatur Wohnzimmer', [], 'sensor', 'Wohnzimmer', '21.4', {'unit_of_measurement': '°C', 'device_class': 'temperature'}),
    ('Temperatur Badezimmer', [], 'sensor', 'Badezimmer', '23.6', {'unit_of_measurement': '°C', 'device_class': 'temperature'}),
    ('Temperatur Schlafzimmer', [], 'sensor', 'Schlafzimmer', '17.9', {'unit_of_measurement': '°C', 'device_class': 'temperature'}),
    ('Luftfeuchtigkeit Badezimmer', [], 'sensor', 'Badezimmer', '68', {'unit_of_measurement': "'%'", 'device_class': 'humidity'}),
    ('Außentemperatur', ['Temperatur draußen'], 'sensor', '', '4.2', {'unit_of_measurement': '°C', 'device_class': 'temperature'}),
    ('Fenster Küche', [], 'binary_sensor', 'Küche', 'on', {'device_class': 'window'}),
    ('Fenster Badezimmer', [], 'binary_sensor', 'Badezimmer', 'off', {'device_class': 'window'}),
    ('Haustür', [], 'lock', 'Flur', 'locked', {}),
    ('Alex', [], 'person', '', 'home', {}),
    ('Kim', [], 'person', '', 'not_home', {}),
]
PROMPT = open(__file__.rsplit('/', 1)[0] + '/../kern/nexus_kern/prompt.txt').read()


def _yaml(zustand):
    out = []
    for n, al, typ, ber, zu, attr in GERAETE:
        out += [f"- names: {', '.join([n] + al)}", f'  domain: {typ}']
        if zustand:
            out.append(f"  state: '{zu}'")
        if ber:
            out.append(f'  areas: {ber}')
        if zustand and attr:
            out.append('  attributes:')
            out += [f'    {k}: {v}' for k, v in attr.items()]
    return out


def system_text(raum):
    return (PROMPT + '\nStatic Context: An overview of the areas and the devices in this smart home:\n'
            + '\n'.join(_yaml(False)) + '\nWhen controlling Home Assistant always call the intent tools. When controlling '
            'a device, prefer passing just name and domain. When controlling an area, prefer passing just area name and '
            f'domain.\nYou are in area {raum} and all generic commands should target this area.')


S, I = {'type': 'string'}, {'type': 'integer'}
ZIEL = {'name': S, 'area': S, 'floor': S, 'domain': {'type': 'array', 'items': S}}
MP = {**ZIEL, 'domain': {'type': 'array', 'items': {'type': 'string', 'enum': ['media_player']}}}


def _t(name, text, props, req=()):
    return {'type': 'function', 'function': {'name': name, 'description': text, 'parameters': {
        'type': 'object', 'properties': props, 'required': list(req)}}}


TOOLS = [
    _t('homeassistant__GetLiveContext', 'Provides real-time information about the CURRENT state, value, or mode of '
       'devices, sensors, entities, or areas.', {'name': S, 'area': S, 'domain': {'anyOf': [S, {'type': 'array', 'items': S}]}}),
    _t('intent__HassTurnOn', 'Turns on/opens/presses a device or entity. For locks, this performs a lock action.', ZIEL),
    _t('intent__HassTurnOff', 'Turns off/closes a device or entity. For locks, this performs an unlock action.', ZIEL),
    _t('intent__HassSetPosition', 'Sets the position of a device or entity', {**ZIEL, 'position': I}, ['position']),
    _t('intent__HassStopMoving', 'Stops a moving device or entity', ZIEL),
    _t('light__HassLightSet', 'Sets the brightness percentage or color of a light',
       {**ZIEL, 'color': S, 'temperature': I, 'brightness': I}),
    _t('llm__GetDateTime', 'Provides the current date and time.', {}),
    _t('media_player__HassMediaPause', 'Pauses a media player', MP),
    _t('media_player__HassMediaUnpause', 'Resumes a media player', MP),
    _t('media_player__HassMediaNext', 'Skips a media player to the next item', MP),
    _t('media_player__HassMediaPrevious', 'Replays the previous item for a media player', MP),
    _t('media_player__HassSetVolume', 'Sets the volume percentage of a media player', {**MP, 'volume_level': I}, ['volume_level']),
]


def ziele(a):
    dom = a.get('domain') or []
    dom = [dom] if isinstance(dom, str) else dom
    n, b = (a.get('name') or '').lower(), (a.get('area') or '').lower()
    return [g for g in GERAETE if (not n or n in [x.lower() for x in [g[0]] + g[1]])
            and (not b or g[3].lower() == b) and (not dom or g[2] in dom) and not a.get('floor')]  # Stockwerke gibt es hier nicht; Home Assistant findet dann nichts


def ausfuehren(name, a):
    """-> (Antwort im Format von HA, [(Werkzeug, Geraet, Wert)])"""
    k = name.split('__')[-1]
    if k == 'GetDateTime':
        return json.dumps({'data': {'date': '2030-05-14', 'time': '14:05:00', 'weekday': 'Tuesday'}, 'error': False}), []
    if k == 'GetLiveContext':
        n = (a.get('name') or '').lower()
        z = ziele(a) or (ziele({**a, 'name': ''}) if n else [])
        if n and not ziele(a):
            z = [g for g in z if any(n in x.lower() for x in [g[0]] + g[1])]
        if not z:
            return json.dumps({'error': 'MatchFailedError', 'error_text': 'No entities matched the filter'}), []
        namen = {g[0] for g in z}
        bl = '\n'.join(_yaml(True)).split('\n- ')
        bl = [('- ' + x.removeprefix('- ')) for x in bl if x.removeprefix('- ').split('\n')[0][7:].split(',')[0] in namen]
        return json.dumps({'data': {'result': 'Live Context: An overview of the areas and the devices in this smart home:\n'
                                    + '\n'.join(bl) + '\n'}, 'error': False}, ensure_ascii=False), []
    z = [g for g in ziele(a) if g[2] not in ('sensor', 'binary_sensor', 'person')] if a.get('name') or a.get('area') or a.get('domain') else []
    if 'Media' in k or 'Volume' in k:
        z = [g for g in z if g[2] == 'media_player']
    if k == 'HassLightSet':
        z = [g for g in z if g[2] == 'light']
    if k in ('HassSetPosition', 'HassStopMoving'):
        z = [g for g in z if g[2] == 'cover']
    if not z:
        return json.dumps({'error': 'MatchFailedError', 'error_text': 'No entities matched'}), []
    wert = next((a[f] for f in ('brightness', 'color', 'position', 'volume_level') if a.get(f) is not None), None)
    return (json.dumps({'data': {'success': [g[0] for g in z], 'failed': []}, 'error': False}, ensure_ascii=False),
            [(k, g[0], wert) for g in z])
