"""Step 2: convert Codex threads into Antigravity conversations in a staging folder.

Nothing in Codex or Antigravity is modified. Output in --out:
  conversations/<thread id>.db     Antigravity conversation databases
  annotations/<thread id>.pbtxt    title, pinned / archived state, tags
  transcripts/<thread id>.md       full Markdown transcript (no truncation)
  report.json                      one entry per thread

Each thread is filed under the Antigravity project whose folder contains it: the Codex project
assignment first, then the thread's working directory. Subagent threads follow their parent.

usage: python migrate.py --out STAGING --all [--include-subagents]
       python migrate.py --out STAGING --ids 019a...,019b...      (id prefixes)
"""
import argparse
import json
import os
import sys
import time
import traceback
import uuid
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ag_projects as AP  # noqa: E402
import convert as C  # noqa: E402
import paths  # noqa: E402
from codex_read import all_segments, find_rollout, has_items, norm_path  # noqa: E402
from codex_state import CodexState, category, subagent_spawn  # noqa: E402

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument('--out', required=True, help='staging folder (created)')
ap.add_argument('--ids', default='', help='comma-separated thread id prefixes')
ap.add_argument('--all', action='store_true', help='every user thread')
ap.add_argument('--include-subagents', action='store_true', help='with --all: also subagent threads')
ap.add_argument('--projects-json', default='', help='[{id,name,path}] list to use instead of the live Antigravity projects')
ap.add_argument('--archive-dir', default=paths.MIGRATION_DIR,
                help='where install.py will put the Markdown transcripts; truncated outputs point there')
args = ap.parse_args()
if not args.ids and not args.all:
    ap.error('give --all or --ids')

out = args.out
for d in ('conversations', 'annotations', 'transcripts'):
    os.makedirs(os.path.join(out, d), exist_ok=True)
transcript_dir_final = os.path.join(args.archive_dir, 'transcripts')

cs = CodexState()
threads = cs.threads
if args.projects_json:
    ag_projects = json.load(open(args.projects_json, encoding='utf-8'))
else:
    ag_projects = AP.usable_for_matching(AP.load())
ag_by_path = sorted(((AP.real(p['path']), p) for p in ag_projects), key=lambda x: -len(x[0]))


def ag_project_for_path(path):
    if not path:
        return None
    n = AP.real(norm_path(path))
    for pp, p in ag_by_path:
        if n == pp or n.startswith(pp + os.sep):
            return p
    return None


def project_for_thread(t):
    cp = cs.codex_project_of(t['id'])
    if cp:
        for rp in cp.get('rootPaths', []):
            p = ag_project_for_path(rp)
            if p:
                return p, 'codex-assignment'
    if t.get('project_id') and t['project_id'] in cs.project_roots:
        p = ag_project_for_path(cs.project_roots[t['project_id']])
        if p:
            return p, 'codex-project'
    p = ag_project_for_path(t.get('cwd'))
    if p:
        return p, 'cwd'
    return None, 'none'


def title_for(t):
    name = (t.get('name') or '').strip()
    if name:
        return C.first_line(name, 100)
    tt = (t.get('title') or t.get('first_user_message') or t.get('preview') or '').strip()
    lines = [ln.strip() for ln in tt.splitlines() if ln.strip()]
    return C.first_line(lines[0] if lines else 'Codex 会话', 100)


sel = []
if args.ids:
    for w in [x.strip() for x in args.ids.split(',') if x.strip()]:
        sel += [t for tid, t in threads.items() if tid.startswith(w)]
else:
    for t in threads.values():
        cat = category(t)
        if cat == 'main' or (cat == 'subagent' and args.include_subagents):
            sel.append(t)

installable = set(tid for tid, t in threads.items() if category(t) in ('main', 'subagent'))
report = []
t0 = time.time()
NL = chr(10)
for n, t in enumerate(sorted(sel, key=lambda x: x['updated_at'])):
    tid = t['id']
    cat = category(t)
    sp = subagent_spawn(t) if cat == 'subagent' else None
    conv = None
    try:
        p = find_rollout(tid, t['rollout_path'])
        if not p:
            report.append({'id': tid, 'status': 'missing-rollout'})
            continue
        traj_id = str(uuid.uuid5(C.NS, 'traj:' + tid))
        db_path = os.path.join(out, 'conversations', tid + '.db')
        md_path = os.path.join(out, 'transcripts', tid + '.md')
        conv = C.Conv(tid, traj_id, db_path, md_path, os.path.join(transcript_dir_final, tid + '.md'))
        title = title_for(t)
        if cat == 'subagent':
            nick = t.get('agent_nickname') or (sp or {}).get('agent_nickname') or 'subagent'
            role = t.get('agent_role') or (sp or {}).get('agent_role')
            title = C.first_line(f'{nick}' + (f'（{role}）' if role else '') + f' · {title}', 100)
        parent = (sp or {}).get('parent_thread_id') if cat == 'subagent' else None
        if parent and parent not in installable:
            parent = None
        proj, how = project_for_thread(t)
        if parent:
            proj, how = project_for_thread(threads[parent])
        conv.mdw(f'# {title}' + NL + NL + f'- Codex 线程 ID：`{tid}`' + NL + f'- 原始记录：`{norm_path(p)}`' + NL
                 + f'- 工作目录：`{norm_path(t.get("cwd") or "")}`' + NL
                 + f'- 创建：{C.fmt_ms(t.get("created_at_ms") or t["created_at"] * 1000)}　最后更新：{C.fmt_ms(t.get("updated_at_ms") or t["updated_at"] * 1000)}' + NL
                 + f'- 模型：{t.get("model") or ""}　来源：{t["source"][:60]}' + NL)
        segs = all_segments(tid, p)
        modes = []
        for seg in segs:
            seg_mode = 'items' if has_items(seg) else 'legacy'
            modes.append(seg_mode)
            if seg_mode == 'items':
                C.convert_items(conv, seg)
            else:
                C.convert_legacy(conv, seg)
        mode = '+'.join(modes)
        conv.flush()
        if len(conv.steps) == 0:
            conv.finish(None)
            for fp in (db_path, md_path):
                if os.path.exists(fp):
                    os.remove(fp)
            report.append({'id': tid, 'status': 'empty', 'mode': mode, 'title': title})
            continue
        created_ms = t.get('created_at_ms') or t['created_at'] * 1000
        updated_ms = max(conv.last_ms or 0, t.get('updated_at_ms') or t['updated_at'] * 1000)
        project_id = proj['id'] if proj else 'outside-of-project'
        ws = proj['path'] if proj else None
        meta = C.build_meta(conv, created_ms, project_id, ws, parent_id=parent, depth=(sp or {}).get('depth', 1) if parent else 0)
        conv.finish(meta)
        tags = ['codex-migrated']
        section = cs.thread_section.get(tid)
        if section:
            tags.append(section)
        pinned = tid in cs.pinned_threads
        ann = C.annotations_text(title, updated_ms, pinned=pinned, archived=bool(t['archived']), tags=tags)
        with open(os.path.join(out, 'annotations', tid + '.pbtxt'), 'w', encoding='utf-8', newline='') as f:
            f.write(ann)
        report.append({'id': tid, 'status': 'ok', 'cat': cat, 'mode': mode, 'title': title, 'project_id': project_id,
                       'project': proj['name'] if proj else None, 'how': how, 'steps': len(conv.steps), 'users': conv.n_user,
                       'agents': conv.n_agent, 'tools': conv.n_tool, 'archived': t['archived'], 'pinned': pinned,
                       'section': section, 'parent': parent, 'created_ms': created_ms, 'updated_ms': updated_ms,
                       'last_user_idx': conv.last_user_idx, 'last_user_ms': conv.last_user_ms, 'preview': conv.preview,
                       'workspace': ws, 'traj_id': traj_id, 'segments': len(segs),
                       'db_bytes': os.path.getsize(db_path), 'md_bytes': os.path.getsize(md_path)})
    except Exception as e:
        try:
            if conv is not None:
                conv.finish(None)
        except Exception:
            pass
        report.append({'id': tid, 'status': 'error', 'error': repr(e), 'tb': traceback.format_exc()[-2000:]})
    if (n + 1) % 5 == 0:
        print(f'{n + 1}/{len(sel)} done, {time.time() - t0:.0f}s', flush=True)

json.dump(report, open(os.path.join(out, 'report.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
print(dict(Counter(r['status'] for r in report)), dict(Counter(r.get('mode') for r in report)), f'{time.time() - t0:.0f}s')
print('by project:', dict(Counter(r.get('project') or '(outside of project)' for r in report if r['status'] == 'ok')))
for r in report:
    if r['status'] not in ('ok', 'empty'):
        print(r)
