"""Step 5: with Antigravity running again, check that the migrated conversations are visible.

Lists every top-level conversation through the local API and compares it with report.json:
missing user threads, project placement, and (with --steps N) the step count of N conversations
read back from the server.

usage: python verify.py [--report PATH] [--steps 5] [--ids 019a...,019b...]
"""
import argparse
import json
import os
import random
import sys
import time
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import paths  # noqa: E402
from rpc import LS, call, list_conversations  # noqa: E402

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument('--report', default=os.path.join(paths.MIGRATION_DIR, 'report.json'))
ap.add_argument('--steps', type=int, default=3, help='how many random conversations to read back fully')
ap.add_argument('--ids', default='', help='comma-separated id prefixes to read back instead of random ones')
args = ap.parse_args()

rep = {x['id']: x for x in json.load(open(args.report, encoding='utf-8')) if x['status'] == 'ok'}
main = [x for x in rep.values() if x['cat'] == 'main']
listed = {c['id']: c for c in list_conversations(include_archived=True)}
print(f'server lists {len(listed)} top-level conversations (incl. archived); report has {len(main)} user threads, '
      f'{len(rep) - len(main)} subagent threads (shown under their parent, not listed)')
missing = [x for x in main if x['id'] not in listed]
print('user threads missing from the list:', len(missing), [m['id'] for m in missing[:5]])
wrong = []
for x in main:
    c = listed.get(x['id'])
    got = ((c or {}).get('metadata') or {}).get('projectId')
    if c and got != x['project_id']:
        wrong.append((x['id'], x.get('project'), got))
print('in a different project than the report says:', len(wrong), wrong[:5])
print('archived flag differs:', sum(1 for x in main if x['id'] in listed
                                    and bool((listed[x['id']].get('annotations') or {}).get('archived')) != bool(x['archived'])))
print('per project:', dict(Counter(x.get('project') or '(outside of project)' for x in main)))

if args.ids:
    pick = [k for pre in args.ids.split(',') for k in rep if k.startswith(pre.strip())]
else:
    pick = random.sample(main, min(args.steps, len(main)))
    pick = [x['id'] for x in pick]
for cid in pick:
    exp = rep[cid]['steps']
    off = max(exp - 3, 0)
    t0 = time.time()
    st, d = call(LS, 'GetCascadeTrajectorySteps', {'cascadeId': cid, 'stepOffset': off}, timeout=300)
    if st != 200:
        print(cid[:8], 'HTTP', st, str(d)[:200])
        continue
    got = off + len(d.get('steps', []))
    print(f"{cid[:8]} steps expected {exp}, server has {got} ({time.time() - t0:.1f}s)", 'OK' if got >= exp else 'MISMATCH')
