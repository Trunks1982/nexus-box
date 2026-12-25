"""Strukturierte Antworten pruefen: python struktur_test.py http://127.0.0.1:8090 [Schluessel]"""
import json, sys, urllib.error, urllib.request

U, K = sys.argv[1], (sys.argv + [''])[2]


def ruf(**b):
    q = urllib.request.Request(U + '/v1/responses', json.dumps({'model': 'Nexus', **b}).encode(),
                               {'Content-Type': 'application/json', 'Authorization': 'Bearer ' + K})
    try:
        return 200, json.load(urllib.request.urlopen(q, timeout=90))['output'][0]['content'][0]['text']
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()


schema = {'type': 'object', 'additionalProperties': False, 'required': ['zimmer', 'anzahl', 'dringend'], 'properties': {
    'zimmer': {'type': 'array', 'items': {'type': 'string'}}, 'anzahl': {'type': 'integer'}, 'dringend': {'type': 'boolean'}}}
code, t = ruf(input='Im Bad und in der Küche sind zusammen 3 Lampen kaputt. Das muss sofort gemacht werden.',
              text={'format': {'type': 'json_schema', 'name': 'meldung', 'schema': schema, 'strict': True}})
d = json.loads(t)
ok1 = set(d) == set(schema['required']) and d['anzahl'] == 3 and d['dringend'] is True and len(d['zimmer']) == 2
print('ok ' if ok1 else 'XX ', 'JSON nach Vorgabe:', t)
code, t = ruf(input=[{'type': 'message', 'role': 'user', 'content': [{'type': 'input_text', 'text': 'Was ist zu sehen?'},
              {'type': 'input_image', 'image_url': 'data:image/png;base64,AA=='}]}])
ok2 = code == 400
print('ok ' if ok2 else 'XX ', 'Bild wird abgelehnt:', code, t[:120])
sys.exit(not (ok1 and ok2))
