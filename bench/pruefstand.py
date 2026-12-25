"""Prueft den Kern mit erfundenem Haus, mehrere Saetze gleichzeitig.
  python pruefstand.py [--llm http://127.0.0.1:18081] [--kontrolle] [--setze feste_listen=false]
Braucht einen llama.cpp-Server mit mindestens so vielen Plaetzen (-np), je 8192 Tokens Kontext."""
import argparse, json, os, re, statistics, subprocess, sys, tempfile, time, urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import yaml
import faelle
from musterhaus import TOOLS, ausfuehren, system_text

KERN = Path(__file__).resolve().parent.parent / 'kern'
ap = argparse.ArgumentParser()
ap.add_argument('--llm', default='http://127.0.0.1:18081')
ap.add_argument('--parallel', type=int, default=3)
ap.add_argument('--port', type=int, default=18095)
ap.add_argument('--kontrolle', action='store_true', help='Kontrollsaetze (nicht zum Verbessern benutzen)')
ap.add_argument('--frisch', action='store_true', help='nur zum Vergleichen, nie zum Verbessern')
ap.add_argument('--alltag', action='store_true', help='Stellen, an denen das kleine Modell gescheitert ist')
ap.add_argument('--prozessor', action='store_true', help='mit den Regeln fuer Rechner ohne Grafikkarte')
ap.add_argument('--setze', nargs='*', default=[], help='Regeln fuer diesen Lauf, z. B. feste_listen=false')
A = ap.parse_args()
FAELLE = faelle.FRISCH if A.frisch else faelle.ALLTAG if A.alltag else faelle.KONTROLLE if A.kontrolle else faelle.FAELLE


def frage(msgs):
    b = json.dumps({'messages': msgs, 'tools': TOOLS}).encode()
    q = urllib.request.Request(f'http://127.0.0.1:{A.port}/v1/chat/completions', b, {'Content-Type': 'application/json'})
    return json.load(urllib.request.urlopen(q, timeout=90))


def lauf(f):
    satz, raum, soll, muster = f
    msgs = [{'role': 'system', 'content': system_text(raum)}, {'role': 'user', 'content': satz}]
    getan, rufe, antwort, tok, t = [], [], '', 0, time.time()
    for _ in range(6):
        r = frage(msgs)
        tok = max(tok, r['usage']['prompt_tokens'])
        m = r['choices'][0]['message']
        if not m.get('tool_calls'):
            antwort = m.get('content') or ''
            break
        msgs.append(m)
        for tc in m['tool_calls']:
            a = json.loads(tc['function']['arguments'])
            erg, g = ausfuehren(tc['function']['name'], a)
            rufe.append((tc['function']['name'].split('__')[-1], a))
            getan += g
            msgs.append({'role': 'tool', 'tool_call_id': tc['id'], 'content': erg})
    norm = lambda l: sorted({(k, g, str(w) if w is not None else '') for k, g, w in l})
    ok = norm(getan) == norm(soll) and bool(antwort) and (not muster or bool(re.search(muster, antwort, re.I)))
    return ok, satz, time.time() - t, tok, rufe, antwort


def variante(name, aenderung):
    regeln = {**yaml.safe_load((KERN / 'regeln.yaml').read_text()), **aenderung}
    with tempfile.NamedTemporaryFile('w', suffix='.yaml') as tf:
        yaml.safe_dump(regeln, tf, allow_unicode=True); tf.flush()
        env = dict(os.environ, NEXUS_LLM_URL=A.llm, NEXUS_PORT=str(A.port), NEXUS_MDNS='0', NEXUS_REGELN=tf.name,
                   NEXUS_OHNE_SCHLUESSEL='1', NEXUS_LOG='WARNING', NEXUS_PROZESSOR='1' if A.prozessor else '0')
        p = subprocess.Popen([sys.executable, '-m', 'nexus_kern.server'], cwd=KERN, env=env)
        try:
            for _ in range(40):
                try:
                    urllib.request.urlopen(f'http://127.0.0.1:{A.port}/v1/health', timeout=1); break
                except OSError:
                    time.sleep(.25)
            t = time.time()
            with ThreadPoolExecutor(A.parallel) as ex:
                res = list(ex.map(lauf, FAELLE))
        finally:
            p.terminate(); p.wait()
    print(f'== {name}: {sum(r[0] for r in res)}/{len(res)} richtig | Median {statistics.median(r[2] for r in res):.1f}s '
          f'| groesste Anfrage {max(r[3] for r in res)} Tokens | gesamt {time.time() - t:.0f}s', flush=True)
    for ok, satz, _, _, rufe, antwort in res:
        if not ok:
            print('  FALSCH', satz, '|', rufe, '|', antwort[:110])


variante(' '.join(A.setze) or 'Standard', {k: yaml.safe_load(v) for k, v in (x.split('=', 1) for x in A.setze)})
