"""Step 4: copy converted conversations from a staging folder into Antigravity.

Run only while Antigravity is fully closed; on the next start its language server indexes the new
conversations by itself. Existing conversations with the same id are left alone unless --overwrite
is given; anything overwritten is first copied to --backup-dir.

Also copies the Markdown transcripts and merges report.json into --archive-dir.

usage: python install.py STAGING --backup-dir D:/ag_backup_YYYYMMDD [--overwrite] [--dry-run]
"""
import argparse
import json
import os
import shutil
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import paths  # noqa: E402

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument('staging')
ap.add_argument('--backup-dir', required=True, help='new folder for backups of everything that is replaced')
ap.add_argument('--ag-home', default=paths.AG_HOME)
ap.add_argument('--archive-dir', default=paths.MIGRATION_DIR)
ap.add_argument('--overwrite', action='store_true', help='replace conversations that already exist')
ap.add_argument('--dry-run', action='store_true')
args = ap.parse_args()
if not args.dry_run and args.ag_home == paths.AG_HOME:
    paths.require_closed()

report = json.load(open(os.path.join(args.staging, 'report.json'), encoding='utf-8'))
ok = [x for x in report if x['status'] == 'ok']
conv_dir = os.path.join(args.ag_home, 'conversations')
ann_dir = os.path.join(args.ag_home, 'annotations')
tr_dir = os.path.join(args.archive_dir, 'transcripts')
if not os.path.isdir(conv_dir):
    raise SystemExit(f'{conv_dir} does not exist: start Antigravity once, then quit it and retry.')

todo, skipped = [], []
for x in ok:
    tid = x['id']
    if os.path.exists(os.path.join(conv_dir, tid + '.db')) and not args.overwrite:
        skipped.append(tid)
    else:
        todo.append(tid)
print(f'{len(ok)} converted, {len(todo)} to install, {len(skipped)} already present (skipped; --overwrite to replace)')
if args.dry_run:
    raise SystemExit(0)

os.makedirs(args.backup_dir, exist_ok=True)
for d in ('conversations', 'annotations'):
    os.makedirs(os.path.join(args.backup_dir, d), exist_ok=True)
for d in (ann_dir, tr_dir):
    os.makedirs(d, exist_ok=True)
t0 = time.time()
backed = 0
for i, tid in enumerate(todo):
    dst_db = os.path.join(conv_dir, tid + '.db')
    dst_ann = os.path.join(ann_dir, tid + '.pbtxt')
    for f in (dst_db, dst_db + '-wal', dst_db + '-shm'):
        if os.path.exists(f):
            shutil.copy2(f, os.path.join(args.backup_dir, 'conversations', os.path.basename(f)))
            backed += 1
    if os.path.exists(dst_ann):
        shutil.copy2(dst_ann, os.path.join(args.backup_dir, 'annotations', os.path.basename(dst_ann)))
        backed += 1
    for f in (dst_db + '-wal', dst_db + '-shm'):   # stale journal files of a replaced DB would corrupt it
        if os.path.exists(f):
            os.remove(f)
    shutil.copy2(os.path.join(args.staging, 'conversations', tid + '.db'), dst_db)
    shutil.copy2(os.path.join(args.staging, 'annotations', tid + '.pbtxt'), dst_ann)
    md = os.path.join(args.staging, 'transcripts', tid + '.md')
    if os.path.exists(md):
        shutil.copy2(md, os.path.join(tr_dir, tid + '.md'))
    if (i + 1) % 100 == 0:
        print(f'{i + 1}/{len(todo)} installed', flush=True)

# merge report.json into the archive (newer entries replace older ones with the same id)
rp = os.path.join(args.archive_dir, 'report.json')
merged = {}
if os.path.exists(rp):
    shutil.copy2(rp, os.path.join(args.backup_dir, 'report.json'))
    merged = {x['id']: x for x in json.load(open(rp, encoding='utf-8'))}
for x in report:
    if x['id'] in todo or x['id'] not in merged:
        merged[x['id']] = x
json.dump(list(merged.values()), open(rp, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
print(f'installed {len(todo)} conversations in {time.time() - t0:.0f}s; {backed} existing files backed up to {args.backup_dir}')
print(f'report: {rp}. Start Antigravity, then run verify.py.')
