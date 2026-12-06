"""Minimal client for the running Antigravity language server (local Connect/JSON API).
The port and CSRF token come from AG_HOME/daemon/hub_*.json; the token is never printed.

usage: python rpc.py <service> <method> ['<json body>'] [max_chars]
  e.g. python rpc.py exa.language_server_pb.LanguageServerService ListProjects
"""
import glob
import json
import os
import sys
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import paths  # noqa: E402


def hub():
    files = sorted(glob.glob(os.path.join(paths.AG_HOME, 'daemon', 'hub_*.json')), key=os.path.getmtime)
    if not files:
        raise SystemExit('Antigravity does not seem to be running (no daemon/hub_*.json).')
    return json.load(open(files[-1], encoding='utf-8'))


def call(service, method, body, timeout=60):
    h = hub()
    url = f"http://127.0.0.1:{h['httpPort']}/{service}/{method}"
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method='POST')
    req.add_header('Content-Type', 'application/json')
    req.add_header('Connect-Protocol-Version', '1')
    req.add_header('x-antigravity-csrf-token', h['csrfToken'])
    req.add_header('x-codeium-csrf-token', h['csrfToken'])
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(req, timeout=timeout) as r:
            raw = r.read().decode('utf-8', 'replace')
            try:
                return r.status, json.loads(raw or '{}')
            except Exception:
                return r.status, 'NONJSON: ' + raw[:500]
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode('utf-8', 'replace')[:2000]


CONV = 'product.v1.ConversationService'
LS = 'exa.language_server_pb.LanguageServerService'


def list_conversations(include_archived=True, **flt):
    """All top-level conversations (subagent conversations are not listed by the server)."""
    out, tok = [], None
    while True:
        body = dict(pageSize=100, **flt)
        if include_archived:
            body['includeArchived'] = True
        if tok:
            body['pageToken'] = tok
        st, d = call(CONV, 'ListConversations', body)
        if st != 200:
            raise SystemExit(f'ListConversations HTTP {st}: {str(d)[:300]}')
        out += d.get('conversations', [])
        tok = d.get('nextPageToken')
        if not tok:
            return out


if __name__ == '__main__':
    if len(sys.argv) < 3:
        raise SystemExit(__doc__)
    svc, meth = sys.argv[1], sys.argv[2]
    body = json.loads(sys.argv[3]) if len(sys.argv) > 3 else {}
    st, res = call(svc, meth, body)
    print(st)
    s = json.dumps(res, ensure_ascii=False, indent=1) if not isinstance(res, str) else res
    lim = int(sys.argv[4]) if len(sys.argv) > 4 else 6000
    print(s[:lim])
