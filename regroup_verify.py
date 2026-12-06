"""Step 6c: after regroup_apply.py and a restart of Antigravity, check the result via the local API:
all planned projects exist and every moved user thread reports its new project.

usage: python regroup_verify.py [--plan PATH]
"""
import argparse
import json
import os
import sys
import time
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import paths  # noqa: E402
from rpc import LS, call, list_conversations  # noqa: E402

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument('--plan', default=os.path.join(paths.MIGRATION_DIR, 'regroup_plan.json'))
args = ap.parse_args()
plan = json.load(open(args.plan, encoding='utf-8'))

d = {}
for _ in range(20):                      # the language server may still be starting
    try:
        st, d = call(LS, 'ListProjects', {})
        if st == 200:
            break
    except SystemExit:
        pass
    except Exception:
        pass
    time.sleep(3)
ids = d.get('projectIds', [])
st, d = call(LS, 'ReadProjects', {'ids': ids})
names = {p['id']: p.get('name') for p in d.get('projects', [])}
print('projects live', len(ids))
print('planned projects missing:', [p['name'] for p in plan['new_projects'] if p['id'] not in names])

convs = list_conversations(include_archived=True)
byid = {c['id']: c for c in convs}
bad = []
for cid, a in plan['assign'].items():
    if a['cat'] != 'main':
        continue
    got = ((byid.get(cid) or {}).get('metadata') or {}).get('projectId')
    if got != a['project_id']:
        bad.append((cid, a['project'], got))
print('top-level conversations', len(convs), '| moved threads not in their planned project:', len(bad), bad[:5])
cnt, act = Counter(), Counter()
for c in convs:
    pid = (c.get('metadata') or {}).get('projectId')
    cnt[pid] += 1
    if not (c.get('annotations') or {}).get('archived'):
        act[pid] += 1
for pid in plan['order'] + ['outside-of-project']:
    if cnt.get(pid):
        print(f"  {str(names.get(pid, pid))[:44]:46s} {cnt[pid]:4d} conversations, {act.get(pid, 0):4d} not archived")
