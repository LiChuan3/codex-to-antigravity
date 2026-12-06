"""Antigravity projects: read the project files in AG_CONFIG/projects and write new ones.
Antigravity reads these files at startup, so write them only while it is closed."""
import glob
import json
import os
import re
import subprocess
import sys
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import paths  # noqa: E402

BS = chr(92)


def win_to_uri(path, encode_colon=True):
    """C:\\a b\\c -> file:///c%3A/a%20b/c (Antigravity project files use the %3A form)."""
    p = (path or '').replace(BS, '/')
    if p.startswith('//?/'):
        p = p[4:]
    m = re.match(r'^([A-Za-z]):/(.*)$', p)
    if not m:
        return 'file:///' + urllib.parse.quote(p.lstrip('/'))
    drive, rest = m.group(1).lower(), m.group(2)
    rest_q = urllib.parse.quote(rest, safe='/-._~')
    return f'file:///{drive}%3A/{rest_q}' if encode_colon else f'file:///{drive}:/{rest_q}'


def uri_to_path(u):
    if not u or not u.startswith('file:///'):
        return u or ''
    p = urllib.parse.unquote(u[8:])
    if re.match(r'^[A-Za-z]:/', p):
        return p.replace('/', BS)
    return '/' + p


def real(p):
    p = p or ''
    if p.startswith(BS * 2 + '?' + BS) or p.startswith('//?/'):
        p = p[4:]
    try:
        return os.path.normcase(os.path.realpath(p)).rstrip(BS).rstrip('/')
    except Exception:
        return os.path.normcase(p).rstrip(BS).rstrip('/')


def load(config_dir=None, folderless=False):
    """[{id, name, path, git, workspace_only, file}] for every project file with a folder
    (with folderless=True also those without one, e.g. automation projects; their path is '')."""
    out = []
    for fp in sorted(glob.glob(os.path.join(config_dir or paths.AG_CONFIG, 'projects', '*.json'))):
        try:
            d = json.load(open(fp, encoding='utf-8'))
        except Exception:
            continue
        for r in (d.get('projectResources') or {}).get('resources') or []:
            uri = r.get('folderUri') or (r.get('gitFolder') or {}).get('folderUri')
            if uri:
                out.append({'id': d.get('id'), 'name': d.get('name') or '', 'path': uri_to_path(uri),
                            'git': bool(r.get('gitFolder')), 'workspace_only': bool(d.get('isWorkspaceOnly')), 'file': fp})
                break
        else:
            if folderless and d.get('id'):
                out.append({'id': d['id'], 'name': d.get('name') or '', 'path': '', 'git': False,
                            'workspace_only': bool(d.get('isWorkspaceOnly')), 'file': fp})
    return out


def usable_for_matching(projects):
    """Projects whose folder can own conversations by path. Drops folders that are the home
    directory, one of its parents or a drive root, which would swallow everything."""
    home = real(paths.HOME)
    keep = []
    for p in projects:
        rp = real(p['path']) if p['path'] else ''
        if p['workspace_only'] or not rp or len(rp) <= 3 or home == rp or home.startswith(rp + os.sep):
            continue
        keep.append(p)
    return keep


def git_branch(path):
    if not os.path.isdir(os.path.join(path, '.git')):
        return None
    try:
        b = subprocess.run(['git', '-C', path, 'symbolic-ref', '--short', 'HEAD'],
                           capture_output=True, text=True, timeout=15).stdout.strip()
        return b or 'main'
    except Exception:
        return 'main'


def project_doc(pid, name, path, git=None):
    uri = win_to_uri(path, encode_colon=True)
    res = {'gitFolder': {'folderUri': uri, 'defaultBranch': git}} if git else {'folderUri': uri}
    return {'id': pid, 'name': name, 'projectResources': {'resources': [res]},
            'permissionGrants': {'v2Migrated': True}, 'settings': {}, 'isWorkspaceOnly': False}


def write(doc, config_dir=None):
    """Write one project file; never overwrites. Returns the path or None if it existed."""
    pdir = os.path.join(config_dir or paths.AG_CONFIG, 'projects')
    os.makedirs(pdir, exist_ok=True)
    fp = os.path.join(pdir, doc['id'] + '.json')
    if os.path.exists(fp):
        return None
    with open(fp, 'w', encoding='utf-8', newline='\n') as f:
        json.dump(doc, f, ensure_ascii=False, indent=2)
    return fp


if __name__ == '__main__':
    for p in load():
        print(('[workspace-only] ' if p['workspace_only'] else '') + p['name'], '|', p['path'], '|', p['id'])
