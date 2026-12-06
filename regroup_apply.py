"""Step 6b (optional): apply a plan from regroup_plan.py while Antigravity is closed.

  backup    copy everything below that is about to change into --backup-dir
  projects  write the new project files; create section folders with a short README.md
  dbs       set project and workspace in each moved conversation's database
  caches    same in the summary cache (conversation_summaries.db), its search index and
            agyhub_summaries_proto.pb, so the sidebar is right on the next start
  appstore  sidebar preferences: group by project, Codex order, collapsed sections

Antigravity 2.x ignores project changes sent through its API for existing conversations, so the
move is done offline in all four places at once. Use --test-dir on a copy first if you like
(a folder holding antigravity/, config/ and app_storage.json).

usage: python regroup_apply.py --backup-dir D:/ag_backup_regroup [--plan PATH] [--steps ...]
"""
import argparse, json, os, shutil, sqlite3, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import paths  # noqa: E402
from ag_projects import project_doc, win_to_uri  # noqa: E402
from pool import M  # noqa: E402

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument('--plan', default=os.path.join(paths.MIGRATION_DIR, 'regroup_plan.json'))
ap.add_argument('--test-dir', default='', help='operate on a copy instead of the real Antigravity data')
ap.add_argument('--backup-dir', default='', help='new folder; required by the backup step')
ap.add_argument('--steps', default='backup,projects,dbs,caches,appstore')
args = ap.parse_args()
steps = set(args.steps.split(','))

if args.test_dir:
    AG = os.path.join(args.test_dir, 'antigravity')
    CFG = os.path.join(args.test_dir, 'config')
    APPSTORE = os.path.join(args.test_dir, 'app_storage.json')
else:
    AG, CFG, APPSTORE = paths.AG_HOME, paths.AG_CONFIG, paths.AG_APP_STORAGE
    paths.require_closed()

plan = json.load(open(args.plan, encoding='utf-8'))
assign = plan['assign']
TrajMeta = M('exa.cortex_pb.CortexTrajectoryMetadata')
Summary = M('exa.jetski_cortex_pb.CascadeTrajectorySummary')
State = M('jetbox_summaries_pb.SummariesState')
BS = chr(92)
log = []


def say(*a):
    s = ' '.join(str(x) for x in a)
    print(s, flush=True)
    log.append(s)


def set_ws(meta, pid, ws):
    meta.project_id = pid
    del meta.workspaces[:]
    w = meta.workspaces.add()
    w.workspace_folder_absolute_uri = win_to_uri(ws, encode_colon=False)
    w.repository.SetInParent()
    del meta.workspace_uris[:]
    meta.workspace_uris.append(win_to_uri(ws, encode_colon=True))


# ---------------------------------------------------------------- backup
if 'backup' in steps:
    assert args.backup_dir, 'need --backup-dir'
    t0 = time.time()
    os.makedirs(args.backup_dir, exist_ok=False)
    shutil.copytree(os.path.join(AG, 'conversations'), os.path.join(args.backup_dir, 'conversations'))
    shutil.copytree(os.path.join(AG, 'annotations'), os.path.join(args.backup_dir, 'annotations'))
    for fn in os.listdir(AG):
        if fn.startswith('conversation_summaries.db') or fn.startswith('agyhub_summaries_proto') or fn == 'antigravity_state.pbtxt':
            shutil.copy2(os.path.join(AG, fn), os.path.join(args.backup_dir, fn))
    shutil.copytree(os.path.join(CFG, 'projects'), os.path.join(args.backup_dir, 'config_projects'))
    shutil.copy2(os.path.join(CFG, 'config.json'), os.path.join(args.backup_dir, 'config.json'))
    shutil.copy2(APPSTORE, os.path.join(args.backup_dir, 'app_storage.json'))
    n = sum(len(fs) for _, _, fs in os.walk(args.backup_dir))
    say(f'backup done: {n} files -> {args.backup_dir} ({time.time() - t0:.0f}s)')

# ---------------------------------------------------------------- projects
if 'projects' in steps:
    pdir = os.path.join(CFG, 'projects')
    os.makedirs(pdir, exist_ok=True)
    made = 0
    for p in plan['new_projects']:
        if p.get('create_dir') and not args.test_dir:
            os.makedirs(p['path'], exist_ok=True)
            readme = os.path.join(p['path'], 'README.md')
            if not os.path.exists(readme):
                with open(readme, 'w', encoding='utf-8') as f:
                    f.write(f"# {p['name']}\n\nWorking folder of the Antigravity project \"{p['name']}\", made from the "
                            "Codex sidebar section of the same name. Conversations migrated from that section live in "
                            "this project; new conversations started in it work in this folder.\n\n"
                            f"这是 Antigravity 项目「{p['name']}」的工作目录，对应原 Codex 侧边栏里的同名分组。"
                            "从 Codex 迁移过来的对话已归入这个项目；在这个项目里新开的对话默认在此目录下工作。\n")
        doc = project_doc(p['id'], p['name'], p['path'], p.get('git'))
        fp = os.path.join(pdir, p['id'] + '.json')
        if os.path.exists(fp):
            say('project file exists, keeping', p['name'])
            continue
        with open(fp, 'w', encoding='utf-8', newline='\n') as f:
            json.dump(doc, f, ensure_ascii=False, indent=2)
        made += 1
    say('project files written', made)

# ---------------------------------------------------------------- conversation DBs
if 'dbs' in steps:
    ok = miss = 0
    for cid, a in assign.items():
        dbp = os.path.join(AG, 'conversations', cid + '.db')
        if not os.path.exists(dbp):
            miss += 1
            continue
        con = sqlite3.connect(dbp, timeout=30)
        try:
            row = con.execute("select data from trajectory_metadata_blob where id='main'").fetchone()
            m = TrajMeta.FromString(row[0])
            set_ws(m, a['project_id'], a['ws'])
            con.execute("update trajectory_metadata_blob set data=? where id='main'", (m.SerializeToString(),))
            con.commit()
            con.execute('pragma wal_checkpoint(TRUNCATE)')
            ok += 1
        finally:
            con.close()
    say('conversation DBs patched', ok, 'missing', miss)

# ---------------------------------------------------------------- summary caches + search index
if 'caches' in steps:
    sp = os.path.join(AG, 'conversation_summaries.db')
    con = sqlite3.connect(sp, timeout=30)
    upd = 0
    for cid, a in assign.items():
        row = con.execute('select raw_summary from conversation_summaries where conversation_id=?', (cid,)).fetchone()
        if not row:
            continue
        s = Summary.FromString(row[0])
        set_ws(s.trajectory_metadata, a['project_id'], a['ws'])
        del s.workspaces[:]
        w = s.workspaces.add()
        w.workspace_folder_absolute_uri = win_to_uri(a['ws'], encode_colon=False)
        w.repository.SetInParent()
        con.execute('update conversation_summaries set project_id=?, workspace_uris=?, raw_summary=? where conversation_id=?',
                    (a['project_id'], json.dumps([win_to_uri(a['ws'], encode_colon=True)], ensure_ascii=False, separators=(',', ':')), s.SerializeToString(), cid))
        upd += 1
    fts = 0
    heads = con.execute('select rowid, conversation_id from conversations_fts where chunk_index = -1').fetchall()
    for rowid, cid in heads:
        a = assign.get(cid)
        if a:
            con.execute('update conversations_fts set workspace=?, project=? where rowid=?',
                        (win_to_uri(a['ws'], encode_colon=True).rstrip('/').rsplit('/', 1)[-1], a['project'], rowid))  # encoded, as the server writes it
            fts += 1
    con.commit()
    con.execute('pragma wal_checkpoint(TRUNCATE)')
    chk = con.execute('pragma quick_check').fetchone()[0]
    con.close()
    say('summary rows patched', upd, 'search headers patched', fts, 'quick_check', chk)

    pbp = os.path.join(AG, 'agyhub_summaries_proto.pb')
    st = State.FromString(open(pbp, 'rb').read())
    n = 0
    for cid, a in assign.items():
        if cid in st.summaries:
            s = st.summaries[cid]
            set_ws(s.trajectory_metadata, a['project_id'], a['ws'])
            del s.workspaces[:]
            w = s.workspaces.add()
            w.workspace_folder_absolute_uri = win_to_uri(a['ws'], encode_colon=False)
            w.repository.SetInParent()
            n += 1
    tmp = pbp + '.tmp'
    with open(tmp, 'wb') as f:
        f.write(st.SerializeToString())
    os.replace(tmp, pbp)
    say('hub summaries patched', n, 'of', len(st.summaries))

# ---------------------------------------------------------------- sidebar prefs
if 'appstore' in steps:
    d = json.load(open(APPSTORE, encoding='utf-8'))
    before = {k: d.get(k) for k in ('projectsGroupBy', 'projectsOrder', 'sidebar_collapsed_sections', 'projectsFolderSortBy')}
    d['projectsGroupBy'] = 'project'
    d['projectsOrder'] = json.dumps(plan['order'])
    d['projectsFolderSortBy'] = 'custom'
    try:
        prev = json.loads(d.get('sidebar_collapsed_sections') or '[]')
    except Exception:
        prev = []
    d['sidebar_collapsed_sections'] = json.dumps(prev + [i for i in plan['collapsed'] if i not in prev])
    tmp = APPSTORE + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(d, f, ensure_ascii=False, indent=2)
    os.replace(tmp, APPSTORE)
    say('app_storage updated; before =', json.dumps(before, ensure_ascii=False)[:400])

with open(os.path.splitext(args.plan)[0] + '.apply.log', 'a', encoding='utf-8') as f:
    f.write(time.strftime('%Y-%m-%d %H:%M:%S') + (' TEST ' if args.test_dir else ' REAL ') + ' | '.join(log) + '\n')
