"""Step 6a (optional): plan a Codex-like sidebar. Read-only; writes a plan file for regroup_apply.py.

Codex lets you file threads into sidebar projects and custom sections; Antigravity only groups
conversations by project. The plan therefore:
  * turns every Codex custom section into an Antigravity project, backed by a new folder
    SECTION_HOME/<section name> (Antigravity projects need a folder),
  * turns every saved Codex workspace folder that still exists into a project,
  * moves each migrated user thread that is still outside any project into the project of its
    section, else of the workspace folder containing its working directory; subagent threads
    follow their parent; threads already in a project stay where they are,
  * orders the sidebar like Codex: Codex projects first, then other existing projects, sections,
    workspace folders; sections collapsed in Codex start collapsed.

usage: python regroup_plan.py [--report PATH] [--out PATH] [--section-home DIR] [--names names.json] [--no-roots]
  names.json: {"folder basename": "display name", ...} to rename workspace-folder projects
"""
import argparse
import json
import os
import sys
import uuid
from collections import Counter, defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ag_projects as AP  # noqa: E402
import paths  # noqa: E402
from codex_state import CodexState  # noqa: E402

NS = uuid.UUID('6f1d1c6e-2b7a-4f0e-9c55-0d5a7c1e9a11')
BS = chr(92)

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument('--report', default=os.path.join(paths.MIGRATION_DIR, 'report.json'))
ap.add_argument('--out', default=os.path.join(paths.MIGRATION_DIR, 'regroup_plan.json'))
ap.add_argument('--section-home', default=os.path.join(paths.HOME, 'Documents', 'Antigravity'),
                help='parent folder for the folders that back section projects')
ap.add_argument('--names', default='', help='JSON file renaming workspace-folder projects by folder basename')
ap.add_argument('--no-roots', action='store_true', help='do not create projects for saved workspace folders')
args = ap.parse_args()

cs = CodexState()
rep = {x['id']: x for x in json.load(open(args.report, encoding='utf-8')) if x['status'] == 'ok'}
renames = json.load(open(args.names, encoding='utf-8')) if args.names else {}
all_existing = AP.load(folderless=True)
existing = AP.usable_for_matching(all_existing)
existing_ids = {p['id'] for p in all_existing}
taken_names = {p['name'] for p in all_existing}


def safe_dir(name):
    out = name.replace(' / ', '、').replace('/', '、')
    for ch in '<>:"|?*' + BS:
        out = out.replace(ch, '_')
    return out.strip().rstrip('.') or 'section'


def unique_name(name, path):
    if name not in taken_names:
        return name
    alt = f'{name} ({os.path.basename(os.path.dirname(path.rstrip(BS).rstrip("/")))})'
    k = 2
    while alt in taken_names:
        alt = f'{name} ({k})'
        k += 1
    return alt


new_projects, reused = [], []
# ---- Codex sections -> projects
for s in cs.sections:
    pid = str(uuid.uuid5(NS, 'section:' + s['id']))
    path = os.path.join(args.section_home, safe_dir(s['name']))
    p = {'id': pid, 'name': s['name'], 'path': path, 'kind': 'section', 'git': None, 'codex_section_id': s['id'],
         'collapsed': s['id'] in cs.collapsed_sections, 'create_dir': True}
    if pid in existing_ids:            # plan re-run after an apply
        reused.append(p)
        continue
    p['name'] = unique_name(s['name'], path)
    taken_names.add(p['name'])
    new_projects.append(p)

# ---- saved workspace folders -> projects
skipped_roots = []
existing_real = {AP.real(p['path']): p for p in all_existing if p['path']}
for r in ([] if args.no_roots else cs.roots):
    if not os.path.isdir(r):
        skipped_roots.append({'path': r, 'why': 'folder no longer exists'})
        continue
    if AP.real(r) in existing_real:
        skipped_roots.append({'path': r, 'why': 'already a project: ' + existing_real[AP.real(r)]['name']})
        continue
    base = os.path.basename(r.rstrip(BS).rstrip('/'))
    name = unique_name(renames.get(base, base), r)
    taken_names.add(name)
    pid = str(uuid.uuid5(NS, 'root:' + os.path.normcase(r)))
    new_projects.append({'id': pid, 'name': name, 'path': r, 'kind': 'root', 'git': AP.git_branch(r),
                         'collapsed': True, 'create_dir': False})
    existing_real[AP.real(r)] = new_projects[-1]

# ---- thread -> project
sec_target = {p['codex_section_id']: p for p in new_projects + reused if p['kind'] == 'section'}
sec_by_name = {s['name']: sec_target[s['id']] for s in cs.sections if s['id'] in sec_target}
root_table = sorted(((AP.real(p['path']), p) for p in new_projects if p['kind'] == 'root'), key=lambda x: -len(x[0]))
existing_table = sorted(((AP.real(p['path']), p) for p in existing), key=lambda x: -len(x[0]))


def by_path(cwd, table):
    if not cwd:
        return None
    n = AP.real(cwd)
    for pp, p in table:
        if n == pp or n.startswith(pp + os.sep):
            return p
    return None


assign, stats, loose_active = {}, Counter(), []
for tid, x in rep.items():
    if x['cat'] != 'main':
        continue
    t = cs.threads.get(tid) or {}
    if x['project_id'] != 'outside-of-project':
        stats['keep-existing-project'] += 1
        continue
    target, how = None, None
    sec = cs.thread_section.get(tid)
    if sec and sec in sec_by_name:
        target, how = sec_by_name[sec], 'codex-section'
    else:
        target = by_path(t.get('cwd'), root_table)
        how = 'workspace-root'
        if not target:
            target, how = by_path(t.get('cwd'), existing_table), 'cwd-in-project'
    if not target:
        stats['stays-outside-archived' if t.get('archived') else 'stays-outside'] += 1
        if not t.get('archived'):
            loose_active.append(x['title'])
        continue
    stats[how] += 1
    assign[tid] = {'project_id': target['id'], 'project': target['name'], 'ws': target['path'], 'how': how, 'cat': 'main'}

children = defaultdict(list)
for x in rep.values():
    if x['cat'] == 'subagent' and x.get('parent'):
        children[x['parent']].append(x['id'])
for root_id in list(assign):
    a = assign[root_id]
    stack = list(children.get(root_id, []))
    while stack:
        c = stack.pop()
        if rep[c]['project_id'] != a['project_id']:
            assign[c] = dict(a, how='parent', cat='subagent')
            stats['subagent-follows-parent'] += 1
        stack += children.get(c, [])

# ---- sidebar order
order = []
for cp in cs.ordered_local_projects():
    for rp in cp.get('rootPaths') or []:
        p = existing_real.get(AP.real(rp))
        if p and p['id'] not in order and p['id'] in existing_ids:
            order.append(p['id'])
            break
try:
    cur = json.loads(json.load(open(paths.AG_APP_STORAGE, encoding='utf-8')).get('projectsOrder') or '[]')
except Exception:
    cur = []
order += [i for i in cur if i in existing_ids and i not in order]
order += [p['id'] for p in sorted(all_existing, key=lambda p: p['name']) if not p['workspace_only'] and p['id'] not in order]
order += [p['id'] for p in new_projects + reused if p['kind'] == 'section' and p['id'] not in order]
order += [p['id'] for p in new_projects if p['kind'] == 'root']
collapsed = [p['id'] for p in new_projects + reused if p['collapsed']]

plan = {'new_projects': new_projects, 'reused_projects': reused, 'skipped_roots': skipped_roots, 'assign': assign,
        'order': order, 'collapsed': collapsed}
os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
json.dump(plan, open(args.out, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)

print('new projects:', dict(Counter(p['kind'] for p in new_projects)), '| reused from an earlier apply:', len(reused))
for p in new_projects + reused:
    n_main = sum(1 for a in assign.values() if a['project_id'] == p['id'] and a['cat'] == 'main')
    n_act = sum(1 for t, a in assign.items() if a['project_id'] == p['id'] and a['cat'] == 'main'
                and not (cs.threads.get(t) or {}).get('archived'))
    print(f"  [{p['kind']}] {p['name']} | {n_main} threads ({n_act} not archived) | {p['path']}"
          + (f" | git:{p['git']}" if p['git'] else '') + (' | collapsed' if p['collapsed'] else ''))
print('skipped workspace folders:', skipped_roots)
print('threads:', dict(stats))
print('moves planned:', len(assign), dict(Counter(a['cat'] for a in assign.values())))
print(f'{len(loose_active)} non-archived threads stay outside any project')
print('plan written to', args.out)
