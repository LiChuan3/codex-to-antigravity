"""Step 3: offline check of a staging folder before installing it.

For every converted conversation: SQLite integrity, WAL header, step count and index range,
trajectory metadata, and that the first and last steps parse as protobuf.

usage: python validate.py STAGING
"""
import json
import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pool import M  # noqa: E402

if len(sys.argv) != 2:
    raise SystemExit(__doc__)
Step = M('gemini_coder.Step')
Meta = M('exa.cortex_pb.CortexTrajectoryMetadata')
root = sys.argv[1]
rep = {x['id']: x for x in json.load(open(os.path.join(root, 'report.json'), encoding='utf-8')) if x['status'] == 'ok'}
bad = []
n = 0
for tid, x in rep.items():
    p = os.path.join(root, 'conversations', tid + '.db').replace(chr(92), '/')
    try:
        con = sqlite3.connect('file:' + p + '?immutable=1', uri=True)
        qc = con.execute('pragma quick_check').fetchone()[0]
        cnt, mn, mx = con.execute('select count(*), min(idx), max(idx) from steps').fetchone()
        tm = con.execute('select trajectory_id, cascade_id, trajectory_type, source from trajectory_meta').fetchall()
        blob = con.execute("select data from trajectory_metadata_blob where id='main'").fetchone()
        m = Meta()
        m.ParseFromString(blob[0])
        for (pl,) in con.execute('select step_payload from steps where idx in (?, ?)', (0, cnt - 1)):
            s = Step()
            s.ParseFromString(pl)
        con.close()
        problems = []
        if qc != 'ok':
            problems.append('quick_check=' + qc)
        if cnt != x['steps'] or mn != 0 or mx != cnt - 1:
            problems.append(f'steps {cnt} {mn}-{mx} vs {x["steps"]}')
        if len(tm) != 1 or tm[0][1] != tid:
            problems.append(f'traj_meta {tm}')
        if open(p, 'rb').read(20)[18:20] != bytes([2, 2]):
            problems.append('not-wal-header')
        if problems:
            bad.append((tid, problems))
    except Exception as e:
        bad.append((tid, [repr(e)[:200]]))
    n += 1
    if n % 100 == 0:
        print(n, 'checked', flush=True)
print('checked', n, 'bad', len(bad))
for b in bad[:20]:
    print(b)
leftover = [f for f in os.listdir(os.path.join(root, 'conversations')) if not f.endswith('.db')]
if leftover:
    print('unexpected non-.db files in conversations/:', leftover[:5])
sys.exit(1 if bad else 0)
