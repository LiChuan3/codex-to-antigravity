"""Step 7 (optional): write INDEX.md, a Markdown table of every migrated thread grouped by project,
linking to the full transcripts. Reads report.json in the archive folder.

usage: python make_index.py [--archive-dir DIR]
"""
import argparse
import datetime
import json
import os
import sys
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import paths  # noqa: E402

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument('--archive-dir', default=paths.MIGRATION_DIR)
args = ap.parse_args()
BASE = args.archive_dir

rep = json.load(open(os.path.join(BASE, 'report.json'), encoding='utf-8'))
ok = [x for x in rep if x['status'] == 'ok']
main = [x for x in ok if x['cat'] == 'main']
subs = [x for x in ok if x['cat'] == 'subagent']
children = defaultdict(list)
for s in subs:
    if s.get('parent'):
        children[s['parent']].append(s)
try:
    from codex_state import CodexState, category
    n_guardian = sum(1 for t in CodexState().threads.values() if category(t) == 'guardian')
except BaseException:
    n_guardian = None


def d(ms):
    return datetime.datetime.fromtimestamp(ms / 1000).strftime('%Y-%m-%d') if ms else ''


def row(x):
    flags = ''.join(f for f, on in (('📌', x['pinned']), ('🗄', x['archived'])) if on)
    kids = len(children.get(x['id'], []))
    title = x['title'].replace('|', '／')
    return (f"| {flags} | [{title}](transcripts/{x['id']}.md) | {d(x['updated_ms'])} | {x['users']} | {x['steps']} | "
            f"{kids or ''} | `{x['id']}` |")


L = ['# Codex → Antigravity 会话迁移索引', '',
     f"生成时间：{datetime.datetime.now().strftime('%Y-%m-%d %H:%M')}。来源：`{paths.CODEX_HOME}`（只读，未改动）。", '',
     f"- 用户会话：{len(main)}（未归档 {sum(1 for x in main if not x['archived'])}，已归档 {sum(1 for x in main if x['archived'])}，"
     f"置顶 {sum(1 for x in main if x['pinned'])}）",
     f"- 子代理会话：{len(subs)}（在 Antigravity 中挂在父会话的 Subagents 面板下，不在侧边栏单列）",
     f"- 未迁移：{sum(1 for x in rep if x['status'] == 'empty')} 个空会话（无任何消息）"
     + (f"；{n_guardian} 个 guardian 审批子线程（Codex 内部自动审批，无用户内容）" if n_guardian else ''),
     '- 数据库内超长的工具输出做了截断，完整的逐条记录见下表链接的 Markdown 存档。',
     '- 📌 = Codex 置顶，🗄 = Codex 已归档（Antigravity 中同样归档）。', '']
groups = defaultdict(list)
for x in main:
    key = ('项目', x['project']) if x.get('project') else (('分组', x['section']) if x.get('section') else ('其他', '未归入项目'))
    groups[key].append(x)
for k in sorted(groups, key=lambda k: ({'项目': 0, '分组': 1, '其他': 2}[k[0]], k[1])):
    items = sorted(groups[k], key=lambda x: (not x['pinned'], x['archived'], -x['updated_ms']))
    L += [f'## {k[0]}：{k[1]}（{len(items)}）', '', '| | 标题 | 最后更新 | 用户消息 | 步骤 | 子代理 | 会话 ID |',
          '|---|---|---|---|---|---|---|']
    L += [row(x) for x in items]
    L.append('')
open(os.path.join(BASE, 'INDEX.md'), 'w', encoding='utf-8').write('\n'.join(L))
print('INDEX.md written:', len(main), 'threads in', len(groups), 'groups')
