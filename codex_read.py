"""Reading Codex rollout files (JSONL, optionally zstd-compressed)."""
import glob, io, json, os, sys

import zstandard

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import paths  # noqa: E402

BS = chr(92)


def norm_path(path):
    path = (path or '').replace(BS, '/')
    if path.startswith('//?/'):
        path = path[4:]
    return path


def iter_lines(p):
    """Stream lines of a (possibly zstd-compressed) JSONL file without loading it fully."""
    if p.endswith('.zst'):
        with open(p, 'rb') as f:
            reader = zstandard.ZstdDecompressor().stream_reader(f, read_size=1 << 20)
            text = io.TextIOWrapper(reader, encoding='utf-8', errors='replace', newline='\n')
            for ln in text:
                yield ln
    else:
        with open(p, 'r', encoding='utf-8', errors='replace', newline='\n') as f:
            for ln in f:
                yield ln


def read_lines(p):
    return [ln.rstrip('\n') for ln in iter_lines(p)]


_index = None


def _bases():
    return [os.path.join(paths.CODEX_HOME, d).replace(BS, '/') for d in ('sessions', 'archived_sessions')]


def _build_index():
    global _index
    _index = {}
    for base in _bases():
        for p in glob.glob(base + '/**/rollout-*', recursive=True):
            name = os.path.basename(p)
            stem = name.split('.jsonl')[0]
            tid = stem[-36:]
            if tid in _index and _index[tid].endswith('.jsonl') and p.endswith('.zst'):
                continue
            _index[tid] = p.replace(BS, '/')


def find_rollout(tid, hint=None):
    if hint:
        h = norm_path(hint)
        for c in (h, h + '.zst', h[:-4] if h.endswith('.zst') else None):
            if c and os.path.exists(c):
                return c
    if _index is None:
        _build_index()
    return _index.get(tid)


def _head_type(ln):
    """Cheap detection of the top-level event type and payload type from the line head."""
    head = ln[:400]
    return head


SKIP_MARKERS = ('"type": "compacted"', '"type":"compacted"', '"type": "token_count"', '"type":"token_count"',
                '"type": "token_usage_record"', '"type":"token_usage_record"', '"type": "world_state"', '"type":"world_state"',
                '"type": "turn_context"', '"type":"turn_context"', '"type": "thread_settings_applied"', '"type":"thread_settings_applied"')


def iter_events(p, only_items=False):
    for ln in iter_lines(p):
        if not ln.strip():
            continue
        head = ln[:300]
        if any(m in head for m in SKIP_MARKERS):
            continue
        if only_items and 'item_completed' not in head:
            continue
        try:
            yield json.loads(ln)
        except Exception:
            continue


def has_items(p):
    for ln in iter_lines(p):
        if 'item_completed' in ln[:300]:
            return True
    return False


def all_segments(tid, primary=None):
    """All rollout files for a thread (Codex may paginate long threads), oldest first."""
    found = {}
    for base in _bases():
        for p in glob.glob(base + '/**/rollout-*' + tid + '*', recursive=True):
            p = p.replace(BS, '/')
            key = os.path.basename(p).split('.jsonl')[0]
            if key in found and found[key].endswith('.jsonl'):
                continue
            found[key] = p
    segs = [found[k] for k in sorted(found)]
    if primary and primary not in segs:
        segs.append(primary)
    return segs
