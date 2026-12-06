"""Read-only view of Codex desktop's thread list and sidebar organisation.

Sources (both opened read-only):
  CODEX_HOME/state_*.sqlite            threads table (one row per thread, incl. subagents)
  CODEX_HOME/.codex-global-state.sqlite  sidebar settings: projects, custom sections, pins, workspace roots
"""
import json
import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import paths  # noqa: E402

BS = chr(92)


def category(t):
    """'main' (a user thread), 'subagent' or 'guardian' (Codex's internal auto-approval threads)."""
    s = t.get('source') or ''
    if 'guardian' in s:
        return 'guardian'
    if s.startswith('{"subagent'):
        return 'subagent'
    return 'main'


def subagent_spawn(t):
    try:
        return json.loads(t['source'])['subagent'].get('thread_spawn') or {}
    except Exception:
        return {}


def normp(p):
    """Windows-style path without the \\\\?\\ prefix or a trailing separator."""
    p = (p or '').replace('/', BS) if os.sep == BS else (p or '')
    if p.startswith(BS * 2 + '?' + BS):
        p = p[4:]
    return p.rstrip(BS).rstrip('/') if len(p) > 3 else p


class CodexState:
    def __init__(self):
        st = sqlite3.connect(paths.ro_uri(paths.codex_state_db()), uri=True)
        st.row_factory = sqlite3.Row
        self.threads = {r['id']: dict(r) for r in st.execute('select * from threads')}
        self.project_roots = {}
        try:
            for r in st.execute('select project_id, path from project_roots order by position'):
                self.project_roots.setdefault(r['project_id'], r['path'])
        except sqlite3.Error:
            pass
        st.close()

        self._gs = sqlite3.connect(paths.ro_uri(paths.codex_global_state_db()), uri=True)
        g = self.get
        self.local_projects = g('local-projects', {}) or {}          # id -> {id, name, rootPaths, ...}
        self.project_order = g('project-order', []) or []
        self.pinned_projects = g('pinned-project-ids', []) or []
        self.assign = g('thread-project-assignments', {}) or {}      # thread id -> {projectId, projectKind}
        self.pinned_threads = set(g('pinned-thread-ids', []) or [])
        self.projectless = set(g('projectless-thread-ids', []) or [])

        # Custom sidebar sections are stored per account; use the account that has any.
        self.sections, self.section_meta = [], {}
        for _acct, v in (g('sidebar-custom-sections-v3', {}) or {}).items():
            if isinstance(v, dict) and v.get('sections'):
                order = [x.split(':')[-1] for x in (v.get('sectionOrder') or [])]
                self.sections = sorted(v['sections'], key=lambda s: order.index(s['id']) if s['id'] in order else 999)
                self.section_meta = {k: v[k] for k in v if k != 'sections'}
                break
        self.thread_section = {}
        for s in self.sections:
            for k in s.get('itemKeys', []):
                self.thread_section[k.split(':')[-1]] = s['name']
        self.collapsed_sections = set(self.section_meta.get('collapsedSectionIds', []) or [])

        # Workspace folders the user opened in Codex ("saved workspace roots").
        self.roots = []
        for _k, v in self.prefix('electron-owner-value:electron-saved-workspace-roots').items():
            vv = v.get('value', v) if isinstance(v, dict) else v
            if isinstance(vv, list):
                self.roots += [r for r in vv if isinstance(r, str) and r not in self.roots]
        self._gs.close()

    def get(self, key, default=None):
        r = self._gs.execute('select value from settings where key=?', (key,)).fetchone()
        return json.loads(r[0]) if r else default

    def prefix(self, prefix):
        out = {}
        for k, v in self._gs.execute('select key, value from settings where key like ?', (prefix + '%',)):
            try:
                out[k] = json.loads(v)
            except Exception:
                pass
        return out

    def codex_project_of(self, tid):
        """The Codex sidebar project a thread was assigned to, or None."""
        a = self.assign.get(tid)
        if a and a.get('projectId') in self.local_projects:
            return self.local_projects[a['projectId']]
        return None

    def ordered_local_projects(self):
        order = [p for p in self.project_order if p in self.local_projects]
        order += [p for p in self.local_projects if p not in order]
        return [self.local_projects[p] for p in order]


if __name__ == '__main__':
    from collections import Counter
    cs = CodexState()
    print('threads by kind:', dict(Counter(category(t) for t in cs.threads.values())))
    print('archived main threads:', sum(1 for t in cs.threads.values() if category(t) == 'main' and t['archived']))
    print('Codex projects:', len(cs.local_projects), '| custom sections:', len(cs.sections),
          '| saved workspace roots:', len(cs.roots), '| pinned threads:', len(cs.pinned_threads))
    for p in cs.ordered_local_projects():
        n = sum(1 for a in cs.assign.values() if a.get('projectId') == p['id'])
        print(f"  project  {p['name']}  ({n} threads)  {p.get('rootPaths')}")
    for s in cs.sections:
        print(f"  section  {s['name']}  ({len(s.get('itemKeys', []))} threads)" + ('  [collapsed]' if s['id'] in cs.collapsed_sections else ''))
    for r in cs.roots:
        print('  root    ', r, '' if os.path.isdir(r) else '(missing)')
