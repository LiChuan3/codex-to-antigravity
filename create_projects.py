"""Step 1 (optional but recommended): create an Antigravity project for every Codex sidebar project,
so that migrate.py can file each thread under the project it belonged to in Codex.

A Codex project whose folder already has an Antigravity project is skipped, as is one whose folder
no longer exists. Project files are only written while Antigravity is closed (it reads them at startup).

usage: python create_projects.py [--dry-run]
"""
import argparse
import os
import sys
import uuid

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ag_projects as AP  # noqa: E402
import paths  # noqa: E402
from codex_state import CodexState  # noqa: E402

NS = uuid.UUID('6f1d1c6e-2b7a-4f0e-9c55-0d5a7c1e9a11')

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument('--dry-run', action='store_true', help='only print what would be created')
args = ap.parse_args()
if not args.dry_run:
    paths.require_closed()

cs = CodexState()
existing = AP.load()
by_real = {AP.real(p['path']): p for p in existing}
names = {p['name'] for p in existing}
made = 0
for p in cs.ordered_local_projects():
    roots = [r for r in (p.get('rootPaths') or []) if os.path.isdir(r)]
    if not roots:
        print(f"skip  {p['name']}: folder no longer exists {p.get('rootPaths')}")
        continue
    root = roots[0]
    if AP.real(root) in by_real:
        print(f"keep  {p['name']}: already an Antigravity project ({by_real[AP.real(root)]['name']})")
        continue
    name = p['name'] if p['name'] not in names else p['name'] + ' (Codex)'
    doc = AP.project_doc(str(uuid.uuid5(NS, 'codex-project:' + p['id'])), name, root, AP.git_branch(root))
    if args.dry_run:
        print(f'would create  {name}  ->  {root}')
        continue
    fp = AP.write(doc)
    if fp:
        made += 1
        names.add(name)
        by_real[AP.real(root)] = {'name': name}
        print(f'created  {name}  ->  {root}')
print('project files written:', made)
