"""Default locations of Codex desktop and Antigravity data. Every value can be overridden with an
environment variable of the same name, and most scripts also take command-line flags."""
import glob
import os
import subprocess
import sys

HOME = os.path.expanduser('~')


def _env(name, default):
    return os.path.expanduser(os.environ.get(name) or default)


# Codex desktop / CLI home (sessions, archived_sessions, state_*.sqlite, .codex-global-state.sqlite)
CODEX_HOME = _env('CODEX_HOME', os.path.join(HOME, '.codex'))
# Antigravity data (conversations/, annotations/, conversation_summaries.db, daemon/hub_*.json ...)
AG_HOME = _env('AG_HOME', os.path.join(HOME, '.gemini', 'antigravity'))
# Antigravity config (projects/, config.json, plugins/ ...)
AG_CONFIG = _env('AG_CONFIG', os.path.join(HOME, '.gemini', 'config'))
# Where this toolkit keeps report.json, INDEX.md, full Markdown transcripts and plans
MIGRATION_DIR = _env('MIGRATION_DIR', os.path.join(HOME, '.gemini', 'codex_migration'))


def _default_app_storage():
    if sys.platform == 'win32':
        base = os.environ.get('APPDATA') or os.path.join(HOME, 'AppData', 'Roaming')
    elif sys.platform == 'darwin':
        base = os.path.join(HOME, 'Library', 'Application Support')
    else:
        base = os.environ.get('XDG_CONFIG_HOME') or os.path.join(HOME, '.config')
    return os.path.join(base, 'Antigravity', 'app_storage.json')


# Electron UI preferences (sidebar grouping, project order, collapsed sections)
AG_APP_STORAGE = _env('AG_APP_STORAGE', _default_app_storage())


def language_server_candidates():
    pats = []
    if sys.platform == 'win32':
        la = os.environ.get('LOCALAPPDATA') or os.path.join(HOME, 'AppData', 'Local')
        pats += [os.path.join(la, 'Programs', 'antigravity', 'resources', 'bin', 'language_server*.exe'),
                 os.path.join(os.environ.get('ProgramFiles', 'C:/Program Files'), 'Antigravity', 'resources', 'bin', 'language_server*.exe')]
    elif sys.platform == 'darwin':
        pats += ['/Applications/Antigravity.app/Contents/Resources/bin/language_server*',
                 '/Applications/Antigravity.app/Contents/Resources/app/bin/language_server*']
    else:
        pats += ['/usr/share/antigravity/resources/bin/language_server*', '/opt/Antigravity/resources/bin/language_server*']
    pats.append(os.path.join(AG_HOME, 'bin', 'language_server*'))
    out = []
    for p in pats:
        out += sorted(glob.glob(p))
    return out


def codex_state_db():
    """Newest Codex thread database (state_5.sqlite at the time of writing)."""
    c = sorted(glob.glob(os.path.join(CODEX_HOME, 'state_*.sqlite')),
               key=lambda p: int(''.join(ch for ch in os.path.basename(p) if ch.isdigit()) or 0))
    if not c:
        raise SystemExit(f'No state_*.sqlite in {CODEX_HOME}. Set CODEX_HOME to your Codex home directory.')
    return c[-1]


def codex_global_state_db():
    p = os.path.join(CODEX_HOME, '.codex-global-state.sqlite')
    if not os.path.exists(p):
        raise SystemExit(f'{p} not found. Set CODEX_HOME to your Codex home directory.')
    return p


def ro_uri(path):
    return 'file:' + path.replace(os.sep, '/') + '?mode=ro'


def antigravity_running():
    """True if the Antigravity app or its language server is alive. Data files may only be
    written while both are gone: the language server keeps caches in memory and rewrites them."""
    try:
        if sys.platform == 'win32':
            out = subprocess.run(['tasklist'], capture_output=True, text=True, errors='replace').stdout.lower()
            return 'antigravity.exe' in out or 'language_server' in out
        out = subprocess.run(['ps', '-A', '-o', 'comm='], capture_output=True, text=True, errors='replace').stdout.lower()
        return any(('antigravity' in ln or 'language_server' in ln) for ln in out.splitlines())
    except Exception:
        return True


def require_closed():
    if antigravity_running():
        raise SystemExit('Antigravity (or its language_server) is still running. Quit it completely first: '
                         'close the window, then wait until no antigravity / language_server process is left.')
