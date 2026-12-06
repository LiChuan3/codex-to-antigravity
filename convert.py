# Codex rollout -> Antigravity native conversation (.db + annotations pbtxt) converter.
import sys, os, json, uuid, sqlite3, re, time, datetime, urllib.parse
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from pool import M, E
from codex_read import find_rollout, iter_events, norm_path, has_items
from google.protobuf import text_format

Step = M('gemini_coder.Step')
TrajMeta = M('exa.cortex_pb.CortexTrajectoryMetadata')
Ann = M('exa.jetski_cortex_pb.ConversationAnnotations')

_ST = E('exa.cortex_pb.CortexStepType').values_by_name
_SS = E('exa.cortex_pb.CortexStepStatus').values_by_name
_SRC = E('exa.cortex_pb.CortexStepSource').values_by_name
T_USER = _ST['CORTEX_STEP_TYPE_USER_INPUT'].number
T_PLAN = _ST['CORTEX_STEP_TYPE_PLANNER_RESPONSE'].number
T_GEN = _ST['CORTEX_STEP_TYPE_GENERIC'].number
S_DONE = _SS['CORTEX_STEP_STATUS_DONE'].number
SRC_USER = _SRC['CORTEX_STEP_SOURCE_USER_EXPLICIT'].number
SRC_MODEL = _SRC['CORTEX_STEP_SOURCE_MODEL'].number
_CS = E('exa.cortex_pb.CortexComponentSource').values_by_name
CS_BUILTIN = _CS['CORTEX_COMPONENT_SOURCE_BUILTIN'].number if 'CORTEX_COMPONENT_SOURCE_BUILTIN' in _CS else 0

NS = uuid.UUID('6f1c8f3e-2b1a-4c55-9a77-c0de0a9e1a11')

DB_SCHEMA = [
    "CREATE TABLE `trajectory_meta` (`trajectory_id` text,`cascade_id` text,`trajectory_type` integer,`source` integer,PRIMARY KEY (`trajectory_id`))",
    "CREATE TABLE `steps` (`idx` integer,`step_type` integer NOT NULL DEFAULT 0,`status` integer NOT NULL DEFAULT 0,`has_subtrajectory` numeric NOT NULL DEFAULT false,`metadata` blob,`error_details` blob,`permissions` blob,`task_details` blob,`render_info` blob,`step_payload` blob,`step_format` integer NOT NULL DEFAULT 0,PRIMARY KEY (`idx`))",
    "CREATE INDEX `idx_steps_status` ON `steps`(`status`)",
    "CREATE INDEX `idx_steps_step_type` ON `steps`(`step_type`)",
    "CREATE TABLE `gen_metadata` (`idx` integer,`data` blob,`size` integer NOT NULL DEFAULT 0,PRIMARY KEY (`idx`))",
    "CREATE TABLE `executor_metadata` (`idx` integer,`data` blob,PRIMARY KEY (`idx`))",
    "CREATE TABLE `parent_references` (`idx` integer,`data` blob,PRIMARY KEY (`idx`))",
    "CREATE TABLE `trajectory_metadata_blob` (`id` text DEFAULT \"main\",`data` blob,PRIMARY KEY (`id`))",
    "CREATE TABLE `battle_mode_infos` (`idx` integer,`data` blob,PRIMARY KEY (`idx`))",
]

# Limits
DB_RESULT_HEAD = 2500
DB_RESULT_TAIL = 1500
DB_TERM_HEAD = 2000
DB_TERM_TAIL = 1000
DB_ARG_MAX = 12000
DB_TEXT_MAX = 300000
MD_OUT_MAX = 20000


def clean(s):
    if s is None:
        return ''
    if not isinstance(s, str):
        s = json.dumps(s, ensure_ascii=False)
    s = s.replace('\x00', '')
    return s.encode('utf-8', 'replace').decode('utf-8')


def trunc(s, head, tail, note):
    s = clean(s)
    if len(s) <= head + tail + 200:
        return s
    return s[:head] + f'\n\n…[{note}：中间省略 {len(s) - head - tail} 字符]…\n\n' + s[-tail:]


def set_ts(ts, ms):
    ms = int(ms or 0)
    ts.seconds = ms // 1000
    ts.nanos = (ms % 1000) * 1000000


def iso_ms(s):
    if not s:
        return None
    try:
        s2 = s.replace('Z', '+00:00')
        return int(datetime.datetime.fromisoformat(s2).timestamp() * 1000)
    except Exception:
        try:
            return int(datetime.datetime.strptime(s[:23], '%Y-%m-%dT%H:%M:%S.%f').replace(tzinfo=datetime.timezone.utc).timestamp() * 1000)
        except Exception:
            return None


def win_to_uri(path, encode_colon):
    p = norm_path(path).replace('\\', '/')
    m = re.match(r'^([A-Za-z]):/(.*)$', p)
    if not m:
        return 'file:///' + urllib.parse.quote(p.lstrip('/'))
    drive, rest = m.group(1).lower(), m.group(2)
    rest_q = urllib.parse.quote(rest, safe='/-._~')
    return f'file:///{drive}%3A/{rest_q}' if encode_colon else f'file:///{drive}:/{rest_q}'


def uri_to_path(u):
    if not u:
        return ''
    if u.startswith('file:///'):
        p = urllib.parse.unquote(u[8:])
        return p.replace('/', '\\')
    return u


def shell_cmd_text(cmd):
    if isinstance(cmd, list):
        if len(cmd) >= 3 and cmd[-2] in ('-Command', '-c', '/c', '-lc'):
            return cmd[-1]
        return ' '.join(cmd)
    return clean(cmd)


def first_line(s, n=90):
    s = clean(s).strip()
    line = s.splitlines()[0] if s else ''
    return (line[:n] + '…') if len(line) > n else line


_DIRECTIVE_RE = re.compile(r'(?<![\w`]):{1,2}codex-([a-z-]+)\{([^{}\n]*)\}')
_ATTR_RE = re.compile(r'(\w+)="([^"]*)"')


def _directive_sub(m):
    kind, attrs = m.group(1), dict(_ATTR_RE.findall(m.group(2)))
    path = attrs.get('path') or attrs.get('file') or ''
    if path:
        name = path.replace(chr(92), '/').rstrip('/').split('/')[-1] or path
        lr = attrs.get('line_range') or attrs.get('lines') or ''
        target = path.replace(chr(92), '/')
        if ' ' in target or '(' in target or ')' in target:
            target = '<' + target + '>'
        label = name + (f' (L{lr})' if lr else '')
        return f'[{label}]({target})'
    return ' '.join(f'{k}={v}' for k, v in attrs.items()) or ''


def fix_directives(text):
    if 'codex-' not in text:
        return text
    return _DIRECTIVE_RE.sub(_directive_sub, text)


_HB_RE = re.compile(r'<heartbeat>\s*(.*?)\s*</heartbeat>', re.S)
_HB_TAG_RE = re.compile(r'<([a-z_]+)>\s*(.*?)\s*</\1>', re.S)


def _hb_sub(m):
    f = {k: v.strip() for k, v in _HB_TAG_RE.findall(m.group(1))}
    aid = f.get('automation_id', '')
    if 'instructions' in f:
        when = f.get('current_time_iso', '')
        head = '⏱ 定时任务触发：`' + aid + '`' + ('（' + when + '）' if when else '')
        extra = ''.join('\n- ' + k + '：' + f[k] for k in ('job', 'phase') if f.get(k))
        return head + extra + '\n\n' + f['instructions']
    dec = f.get('decision', '')
    icon = '🔔' if dec.upper() == 'NOTIFY' else '⏱'
    head = icon + ' 定时任务 `' + aid + '`' + (' · ' + dec if dec else '')
    body = f.get('message') or f.get('summary') or ''
    return head + ('\n\n' + body if body else '')


def fix_heartbeat(text):
    if '<heartbeat>' not in text:
        return text
    return _HB_RE.sub(_hb_sub, text)


class StepSink:
    """Writes steps straight into a fresh Antigravity conversation DB (constant memory)."""
    def __init__(self, db_path):
        self.path = db_path
        for ext in ('', '-wal', '-shm', '-journal'):
            if os.path.exists(db_path + ext):
                os.remove(db_path + ext)
        self.con = sqlite3.connect(db_path)
        self.con.execute('PRAGMA page_size=32768')
        self.con.execute('PRAGMA auto_vacuum=2')
        for sql in DB_SCHEMA:
            self.con.execute(sql)
        self.con.execute('PRAGMA user_version=1')
        self.n = 0
        self.buf = []
        self.bytes = 0

    def __len__(self):
        return self.n

    def append(self, item):
        typ, status, s = item
        s.metadata.source_trajectory_step_info.step_index = self.n
        payload = s.SerializeToString()
        self.buf.append((self.n, typ, status, 0, s.metadata.SerializeToString(), None, None, None, None, payload, 0))
        self.bytes += len(payload)
        self.n += 1
        if len(self.buf) >= 500:
            self._flush()

    def _flush(self):
        if self.buf:
            self.con.executemany('INSERT INTO steps VALUES (?,?,?,?,?,?,?,?,?,?,?)', self.buf)
            self.buf = []

    def close(self, traj_id, cid, meta_msg):
        self._flush()
        self.con.execute('INSERT INTO trajectory_meta VALUES (?,?,?,?)', (traj_id, cid, 4, 1))
        self.con.execute('INSERT INTO trajectory_metadata_blob VALUES (?,?)', ('main', meta_msg.SerializeToString()))
        self.con.commit()
        self.con.execute('PRAGMA journal_mode=WAL')
        self.con.execute('PRAGMA wal_checkpoint(TRUNCATE)')
        self.con.close()

    def abort(self):
        try:
            self.con.close()
        except Exception:
            pass


class Conv:
    def __init__(self, cid, traj_id, db_path, md_path, transcript_hint):
        self.cid = cid
        self.traj_id = traj_id
        self.steps = StepSink(db_path)
        self.md_f = open(md_path, 'w', encoding='utf-8', newline='\n')
        self.md_path = md_path
        self.hint = transcript_hint
        self.pending = None      # current planner block: dict(text, id, ts, end, exec, tools=[...])
        self.last_user_idx = -1
        self.last_user_ms = 0
        self.first_ms = None
        self.last_ms = 0
        self.n_user = 0
        self.n_agent = 0
        self.n_tool = 0
        self.preview = ''

    # ---------- markdown ----------
    def mdw(self, s):
        self.md_f.write(s)
        self.md_f.write('\n')

    # ---------- step creation ----------
    def _base(self, typ, ts, end, source, exec_id):
        s = Step()
        s.type = typ
        s.status = S_DONE
        md = s.metadata
        set_ts(md.created_at, ts)
        set_ts(md.completed_at, end)
        md.source = source
        if exec_id:
            md.execution_id = exec_id
        info = md.source_trajectory_step_info
        info.trajectory_id = self.traj_id
        info.step_index = len(self.steps)
        info.cascade_id = self.cid
        tr = md.internal_metadata.status_transitions.add()
        tr.updated_status = S_DONE
        set_ts(tr.timestamp, end)
        return s

    def _touch(self, ts, end):
        if ts:
            if self.first_ms is None or ts < self.first_ms:
                self.first_ms = ts
        self.last_ms = max(self.last_ms, end or ts or 0)

    def add_user(self, text, ts, exec_id):
        self.flush()
        text = fix_heartbeat(clean(text))
        if len(text) > DB_TEXT_MAX:
            text = trunc(text, DB_TEXT_MAX - 20000, 15000, '用户消息过长')
        s = self._base(T_USER, ts, ts, SRC_USER, exec_id)
        s.user_input.user_response = text
        s.user_input.items.add().text = text
        s.user_input.active_user_state.SetInParent()
        self.last_user_idx = len(self.steps)
        self.last_user_ms = ts
        self.steps.append((T_USER, S_DONE, s))
        self.n_user += 1
        if not self.preview:
            self.preview = first_line(text, 120)
        self._touch(ts, ts)
        self.mdw(f'\n## 🧑 用户 · {fmt_ms(ts)}\n\n{text}\n')

    def add_agent(self, text, ts, end, exec_id, msg_id, phase=None):
        self.flush()
        text = fix_heartbeat(fix_directives(clean(text)))
        self.pending = {'text': text, 'ts': ts, 'end': end or ts, 'exec': exec_id, 'id': msg_id or '', 'tools': []}
        self.n_agent += 1
        self._touch(ts, end)
        label = 'Codex' + ('（过程说明）' if phase == 'commentary' else '')
        self.mdw(f'\n## 🤖 {label} · {fmt_ms(ts)}\n\n{clean(text)}\n')

    def add_tool(self, tool):
        """tool: dict(name, args(dict str->str), result(str), render(fn(ri)), ts, end, exec, call_id, md(str))"""
        if self.pending is None:
            self.pending = {'text': '', 'ts': tool['ts'], 'end': tool['ts'], 'exec': tool['exec'], 'id': '', 'tools': []}
        self.pending['tools'].append(tool)
        self.n_tool += 1
        self._touch(tool['ts'], tool['end'])
        self.mdw(tool['md'])

    def flush(self):
        p = self.pending
        if p is None:
            return
        self.pending = None
        ts = p['ts'] or (p['tools'][0]['ts'] if p['tools'] else 0)
        s = self._base(T_PLAN, ts, p['end'] or ts, SRC_MODEL, p['exec'])
        set_ts(s.metadata.viewable_at, ts)
        set_ts(s.metadata.finished_generating_at, p['end'] or ts)
        set_ts(s.metadata.started_at, ts)
        pr = s.planner_response
        if p['text']:
            txt = p['text']
            if len(txt) > DB_TEXT_MAX:
                txt = trunc(txt, DB_TEXT_MAX - 20000, 15000, '回复过长')
            pr.response = txt
        if p['id']:
            pr.message_id = p['id']
        for t in p['tools']:
            tc = pr.tool_calls.add()
            tc.id = t['call_id']
            tc.name = t['name']
            tc.arguments_json = json.dumps(t['args'], ensure_ascii=False)
        self.steps.append((T_PLAN, S_DONE, s))
        for t in p['tools']:
            g = self._base(T_GEN, t['ts'], t['end'], SRC_MODEL, t['exec'] or p['exec'])
            set_ts(g.metadata.started_at, t['ts'])
            tc = g.metadata.tool_call
            tc.id = t['call_id']
            tc.name = t['name']
            tc.arguments_json = json.dumps(t['args'], ensure_ascii=False)
            if t.get('builtin'):
                g.metadata.tool_source = CS_BUILTIN
            for k, v in t['args'].items():
                g.generic.args[k] = v
            g.generic.result.result = t['result']
            t['render'](g.generic.result.step_render_info)
            self.steps.append((T_GEN, S_DONE, g))

    def finish(self, meta_msg=None):
        self.flush()
        self.md_f.close()
        if meta_msg is not None:
            self.steps.close(self.traj_id, self.cid, meta_msg)
        else:
            self.steps.abort()


def fmt_ms(ms):
    if not ms:
        return ''
    return datetime.datetime.fromtimestamp(ms / 1000).strftime('%Y-%m-%d %H:%M:%S')


# ---------------- Codex item -> tool dicts ----------------

def md_block(title, body, lang=''):
    body = clean(body)
    if len(body) > MD_OUT_MAX:
        body = trunc(body, MD_OUT_MAX - 8000, 7000, '存档截断')
    fence = '````' if '```' in body else '```'
    return f'\n<details><summary>{title}</summary>\n\n{fence}{lang}\n{body}\n{fence}\n\n</details>\n'


def tool_from_item(conv, it, ts, end, exec_id):
    t = it.get('type')
    iid = it.get('id') or str(uuid.uuid4())
    call_id = 'codex_' + re.sub(r'[^A-Za-z0-9_-]', '_', iid)[:60]
    hint = conv.hint
    if t == 'CommandExecution':
        cmd = shell_cmd_text(it.get('command'))
        cwd = uri_to_path(it.get('cwd') or '')
        out = it.get('aggregated_output')
        if out is None:
            out = (it.get('stdout') or '') + (it.get('stderr') or '')
        out = clean(out)
        code = it.get('exit_code')
        status = it.get('status') or ''
        args = {'CommandLine': trunc(cmd, DB_ARG_MAX, 2000, '命令过长'), 'Cwd': cwd}
        res_head = f'Command exited with code {code}.' if code is not None else f'Command status: {status}.'
        res = res_head + '\n\nCommand output:\n' + trunc(out, DB_RESULT_HEAD, DB_RESULT_TAIL, '输出已截断，完整输出见迁移存档 ' + hint)
        term_out = trunc(out, DB_TERM_HEAD, DB_TERM_TAIL, '已截断')

        def render(ri, cmd=cmd, cwd=cwd, code=code, term_out=term_out):
            ri.title_prefix = 'Ran'
            ri.icon = 'terminal'
            ri.aggregation_key = 'terminal'
            ri.title_parts.add().text = first_line(cmd, 80)
            tb = ri.content_blocks.add().terminal
            tb.command = trunc(cmd, 6000, 1000, '命令过长')
            if cwd:
                tb.cwd = cwd
            if isinstance(code, int):
                tb.exit_code = code
            tb.output = term_out
        md = md_block(f'💻 运行命令（exit {code}）：<code>{first_line(cmd, 80).replace("<", "&lt;")}</code>', f'# cwd: {cwd}\n{cmd}\n\n# output:\n{out}', '')
        return [dict(name='run_command', args=args, result=res, render=render, ts=ts, end=end, exec=exec_id, call_id=call_id, md=md, builtin=True)]
    if t == 'FileChange':
        tools = []
        changes = it.get('changes') or {}
        if isinstance(changes, list):
            changes = {c.get('path', f'file{i}'): c for i, c in enumerate(changes)}
        for k, (path, ch) in enumerate(changes.items()):
            ch = ch if isinstance(ch, dict) else {'type': 'update', 'unified_diff': str(ch)}
            kind = ch.get('type') or ch.get('kind') or 'update'
            if isinstance(kind, dict):
                kind = kind.get('type', 'update')
            diff = ch.get('unified_diff') or ch.get('diff') or ch.get('content') or ''
            diff = clean(diff)
            adds = sum(1 for ln in diff.splitlines() if ln.startswith('+') and not ln.startswith('+++'))
            dels = sum(1 for ln in diff.splitlines() if ln.startswith('-') and not ln.startswith('---'))
            if kind == 'add':
                adds = adds or len(diff.splitlines())
            prefix = {'add': 'Created', 'delete': 'Deleted'}.get(kind, 'Edited')
            uri = win_to_uri(path, encode_colon=False)
            args = {'Path': clean(path), 'ChangeType': kind, 'Patch': trunc(diff, DB_ARG_MAX // 2, 3000, '补丁已截断，完整内容见迁移存档 ' + hint)}
            res = f'{prefix} {path} (+{adds} -{dels}). Status: {it.get("status", "completed")}.'

            def render(ri, prefix=prefix, uri=uri, adds=adds, dels=dels, diff=diff):
                ri.title_prefix = prefix
                ri.icon = 'edit'
                ri.aggregation_key = 'edits'
                ri.title_parts.add().file.uri = uri
                fd = ri.title_parts.add().file_diff
                fd.uri = uri
                fd.diff_stats.additions = adds
                fd.diff_stats.deletions = dels
                ri.content_blocks.add().markdown = '```diff\n' + trunc(diff, 5000, 2000, '已截断') + '\n```'
            md = md_block(f'📝 {prefix}：<code>{clean(path)}</code>（+{adds} −{dels}）', diff, 'diff')
            tools.append(dict(name='apply_patch', args=args, result=res, render=render, ts=ts, end=end, exec=exec_id, call_id=f'{call_id}_{k}', md=md))
        return tools
    if t == 'McpToolCall':
        server, tool = it.get('server', ''), it.get('tool', '')
        a = it.get('arguments')
        a_s = clean(json.dumps(a, ensure_ascii=False, indent=1) if not isinstance(a, str) else a)
        r = it.get('result') or {}
        parts = []
        if isinstance(r, dict):
            for c in r.get('content') or []:
                if isinstance(c, dict) and c.get('type') == 'text':
                    parts.append(c.get('text', ''))
                elif isinstance(c, dict):
                    parts.append(f'[{c.get("type")}]')
            if not parts and r:
                parts.append(json.dumps(r, ensure_ascii=False)[:20000])
        else:
            parts.append(clean(r))
        r_s = clean('\n'.join(parts))
        if it.get('error'):
            r_s += '\nERROR: ' + clean(it.get('error'))
        nm = re.sub(r'[^A-Za-z0-9_]', '_', f'mcp_{server}_{tool}')[:64]
        args = {'arguments': trunc(a_s, DB_ARG_MAX // 2, 2000, '参数已截断')}
        res = trunc(r_s, DB_RESULT_HEAD, DB_RESULT_TAIL, '输出已截断，完整输出见迁移存档 ' + hint)

        def render(ri, server=server, tool=tool, a_s=a_s, r_s=r_s):
            ri.title_prefix = 'Called'
            ri.icon = 'extension'
            ri.aggregation_key = 'mcp'
            ri.title_parts.add().text = f'{server} · {tool}'
            ri.content_blocks.add().markdown = '**Arguments**\n```json\n' + trunc(a_s, 3000, 1000, '已截断') + '\n```\n**Result**\n```\n' + trunc(r_s, 3000, 1000, '已截断') + '\n```'
        md = md_block(f'🔌 MCP {server}.{tool}（{it.get("status", "")}）', f'# arguments\n{a_s}\n\n# result\n{r_s}')
        return [dict(name=nm, args=args, result=res, render=render, ts=ts, end=end, exec=exec_id, call_id=call_id, md=md)]
    if t in ('WebSearch', 'Extension'):
        q = it.get('query') or ''
        act = it.get('action') or {}
        if not q and isinstance(act, dict):
            q = act.get('query') or act.get('url') or ''
        kind = it.get('kind') or 'web.search'
        res_lines = []
        for r in it.get('results') or []:
            if isinstance(r, dict):
                res_lines.append(f"- {r.get('title', '')} {r.get('url', '')}\n  {r.get('snippet', '')}")
        res = f'{kind}: {q}\n' + '\n'.join(res_lines)
        res = trunc(res, DB_RESULT_HEAD, DB_RESULT_TAIL, '已截断')
        q = clean(q)

        def render(ri, q=q, kind=kind):
            ri.title_prefix = 'Searched' if 'search' in kind else 'Opened'
            ri.icon = 'search' if 'search' in kind else 'language'
            ri.aggregation_key = 'web'
            ri.title_parts.add().text = first_line(q, 120) or kind
        md = md_block(f'🔎 {kind}：{first_line(q, 80)}', res)
        return [dict(name='search_web', args={'query': q}, result=res, render=render, ts=ts, end=end, exec=exec_id, call_id=call_id, md=md, builtin=True)]
    if t == 'CollabAgentToolCall':
        tool = it.get('tool', 'agent')
        prompt = clean(it.get('prompt') or '')
        recv = it.get('receiver_agents') or [{'thread_id': x} for x in (it.get('receiver_thread_ids') or [])]
        states = it.get('agents_states')
        st_s = clean(json.dumps(states, ensure_ascii=False, indent=1)) if states else ''
        names = ', '.join((r.get('agent_nickname') or r.get('thread_id', ''))[:40] for r in recv)
        args = {'tool': tool, 'prompt': trunc(prompt, DB_ARG_MAX // 2, 2000, '已截断'), 'receivers': json.dumps([r.get('thread_id') for r in recv])}
        res = f'{tool} → {names}\n' + trunc(st_s, DB_RESULT_HEAD, DB_RESULT_TAIL, '已截断')

        def render(ri, tool=tool, names=names, recv=recv, prompt=prompt):
            ri.title_prefix = {'spawn_agent': 'Spawned agent', 'send_input': 'Messaged agent', 'wait': 'Waited for agent', 'close_agent': 'Closed agent'}.get(tool, tool)
            ri.icon = 'smart_toy'
            ri.aggregation_key = 'agents'
            ri.title_parts.add().text = names or tool
            for r in recv:
                tid = r.get('thread_id')
                if tid:
                    ar = ri.content_blocks.add().agent
                    ar.conversation_id = tid
                    ar.title = r.get('agent_nickname') or tid
            if prompt:
                ri.content_blocks.add().markdown = trunc(prompt, 3000, 1000, '已截断')
        md = md_block(f'🤝 子代理 {tool} → {names}', f'{prompt}\n\n{st_s}')
        return [dict(name='codex_' + re.sub(r'[^A-Za-z0-9_]', '_', tool), args=args, result=res, render=render, ts=ts, end=end, exec=exec_id, call_id=call_id, md=md)]
    if t in ('Reasoning', 'ContextCompaction', 'UserMessage', 'AgentMessage', None):
        return []
    # unknown item type -> generic display
    body = clean(json.dumps(it, ensure_ascii=False, indent=1))
    res = trunc(body, DB_RESULT_HEAD, DB_RESULT_TAIL, '已截断')

    def render(ri, t=t, body=body):
        ri.title_prefix = 'Codex'
        ri.icon = 'build'
        ri.title_parts.add().text = str(t)
        ri.content_blocks.add().markdown = '```json\n' + trunc(body, 3000, 1000, '已截断') + '\n```'
    md = md_block(f'⚙️ {t}', body, 'json')
    return [dict(name='codex_' + re.sub(r'[^A-Za-z0-9_]', '_', str(t)), args={'item': trunc(body, 4000, 1000, '已截断')}, result=res, render=render, ts=ts, end=end, exec=exec_id, call_id=call_id, md=md)]


def user_text_from_content(content):
    parts = []
    for c in content or []:
        if not isinstance(c, dict):
            parts.append(clean(c))
            continue
        ct = c.get('type')
        if ct in ('text', 'input_text', 'Text'):
            parts.append(clean(c.get('text', '')))
        elif ct in ('image', 'input_image'):
            parts.append('[图片附件]')
        elif ct in ('localImage', 'local_image'):
            parts.append(f'[图片附件: {clean(c.get("path", ""))}]')
        elif ct in ('mention', 'skill'):
            parts.append(f'[{ct}: {clean(c.get("name") or c.get("path") or "")}]')
        else:
            parts.append(f'[{ct}]')
    return '\n'.join(p for p in parts if p is not None)


# ---------------- legacy (pre item_completed) parsing ----------------
INJECTED_PREFIXES = ('<environment_context>', '<user_instructions>', '# AGENTS.md instructions', '<permissions instructions>',
                     '<turn_aborted>', '<user_shell_command>', '<skills_instructions>', '<collaboration_mode>', '<apps_instructions>')


def convert_legacy(conv, path):
    calls = {}
    for o in iter_events(path):
        ts = iso_ms(o.get('timestamp')) or conv.last_ms
        typ = o.get('type'); pl = o.get('payload') or {}
        pt = pl.get('type')
        if typ == 'event_msg' and pt == 'user_message':
            txt = clean(pl.get('message', ''))
            imgs = (pl.get('images') or []) + (pl.get('local_images') or [])
            if imgs:
                txt += '\n' + '\n'.join('[图片附件]' if str(i).startswith('data:') else f'[图片附件: {i}]' for i in imgs)
            conv.add_user(txt, ts, None)
        elif typ == 'event_msg' and pt == 'agent_message':
            conv.add_agent(pl.get('message', ''), ts, ts, None, None, pl.get('phase'))
        elif typ == 'response_item' and pt in ('function_call', 'custom_tool_call', 'local_shell_call'):
            calls[pl.get('call_id') or pl.get('id')] = (pl, ts)
        elif typ == 'response_item' and pt in ('function_call_output', 'custom_tool_call_output'):
            cid = pl.get('call_id')
            call, cts = calls.pop(cid, (None, ts))
            out = pl.get('output')
            if isinstance(out, list):
                out = '\n'.join(clean(x.get('text', '')) if isinstance(x, dict) else clean(x) for x in out)
            elif isinstance(out, dict):
                out = clean(out.get('content') or json.dumps(out, ensure_ascii=False))
            out = clean(out)
            name = (call or {}).get('name') or 'tool'
            raw_args = (call or {}).get('arguments') or (call or {}).get('input') or ''
            cmd = None
            try:
                ja = json.loads(raw_args) if isinstance(raw_args, str) and raw_args.strip().startswith('{') else None
            except Exception:
                ja = None
            if ja and ('command' in ja or 'cmd' in ja):
                cmd = shell_cmd_text(ja.get('command') or ja.get('cmd'))
            if cmd is not None or name in ('shell', 'shell_command', 'exec_command', 'local_shell'):
                it = {'type': 'CommandExecution', 'id': cid or str(uuid.uuid4()), 'command': cmd if cmd is not None else clean(raw_args),
                      'cwd': (ja or {}).get('workdir', ''), 'aggregated_output': out, 'exit_code': None, 'status': 'completed'}
                m = re.search(r'Exit code: (-?\d+)', out[:400]) or re.search(r'"exit_code":\s*(-?\d+)', out[:400])
                if m:
                    it['exit_code'] = int(m.group(1))
            elif name == 'apply_patch':
                it = {'type': 'FileChange', 'id': cid or str(uuid.uuid4()), 'changes': parse_apply_patch(clean(raw_args)), 'status': 'completed'}
            else:
                body = f'{name}({clean(raw_args)})\n\n{out}'
                it = {'type': 'CodexTool', 'id': cid or str(uuid.uuid4()), 'name': name, 'arguments': clean(raw_args)[:20000], 'output': out[:50000]}
            for tool in tool_from_item(conv, it, cts, ts, None):
                conv.add_tool(tool)
        elif typ == 'response_item' and pt == 'web_search_call':
            act = pl.get('action') or {}
            it = {'type': 'WebSearch', 'id': pl.get('id'), 'query': act.get('query', ''), 'action': act}
            for tool in tool_from_item(conv, it, ts, ts, None):
                conv.add_tool(tool)


def parse_apply_patch(s):
    changes = {}
    cur = None
    for ln in s.splitlines():
        m = re.match(r'^\*\*\* (Add|Update|Delete) File: (.+)$', ln)
        if m:
            cur = m.group(2).strip()
            changes[cur] = {'type': m.group(1).lower(), 'unified_diff': ''}
            continue
        if cur and not ln.startswith('*** End Patch'):
            changes[cur]['unified_diff'] += ln + '\n'
    if not changes:
        changes['(patch)'] = {'type': 'update', 'unified_diff': s}
    return changes


def convert_items(conv, path):
    for o in iter_events(path, only_items=True):
        if o.get('type') != 'event_msg':
            continue
        pl = o.get('payload') or {}
        if pl.get('type') != 'item_completed':
            continue
        it = pl.get('item') or {}
        ts = pl.get('started_at_ms') or iso_ms(o.get('timestamp')) or conv.last_ms
        end = pl.get('completed_at_ms') or iso_ms(o.get('timestamp')) or ts
        exec_id = pl.get('turn_id')
        t = it.get('type')
        if t == 'UserMessage':
            conv.add_user(user_text_from_content(it.get('content')), iso_ms(o.get('timestamp')) or ts, exec_id)
        elif t == 'AgentMessage':
            txt = '\n'.join(clean(c.get('text', '')) for c in (it.get('content') or []) if isinstance(c, dict))
            conv.add_agent(txt, ts, end, exec_id, it.get('id'), it.get('phase'))
        else:
            for tool in tool_from_item(conv, it, ts, end, exec_id):
                conv.add_tool(tool)




# ---------------- writers ----------------

def write_db(path, conv, meta_msg):
    if os.path.exists(path):
        os.remove(path)
    for ext in ('-wal', '-shm'):
        if os.path.exists(path + ext):
            os.remove(path + ext)
    con = sqlite3.connect(path)
    con.execute('PRAGMA page_size=32768')
    con.execute('PRAGMA auto_vacuum=2')
    for sql in DB_SCHEMA:
        con.execute(sql)
    con.execute('PRAGMA user_version=1')
    con.execute('INSERT INTO trajectory_meta VALUES (?,?,?,?)', (conv.traj_id, conv.cid, 4, 1))
    con.execute('INSERT INTO trajectory_metadata_blob VALUES (?,?)', ('main', meta_msg.SerializeToString()))
    rows = []
    for idx, (typ, status, s) in enumerate(conv.steps):
        s.metadata.source_trajectory_step_info.step_index = idx
        rows.append((idx, typ, status, 0, s.metadata.SerializeToString(), None, None, None, None, s.SerializeToString(), 0))
    con.executemany('INSERT INTO steps VALUES (?,?,?,?,?,?,?,?,?,?,?)', rows)
    con.commit()
    con.execute('PRAGMA journal_mode=WAL')
    con.execute('PRAGMA wal_checkpoint(TRUNCATE)')
    con.close()
    for ext in ('-wal', '-shm'):
        if os.path.exists(path + ext) and os.path.getsize(path + ext) == 0 and ext == '-wal':
            pass


def build_meta(conv, created_ms, project_id, ws_path, parent_id=None, depth=0, tags=None):
    m = TrajMeta()
    if ws_path:
        w = m.workspaces.add()
        w.workspace_folder_absolute_uri = win_to_uri(ws_path, encode_colon=False)
        w.repository.SetInParent()
        m.workspace_uris.append(win_to_uri(ws_path, encode_colon=True))
    set_ts(m.created_at, created_ms)
    m.initialization_state_id = str(uuid.uuid5(NS, 'init:' + conv.cid))
    m.root_conversation_id = conv.cid if not parent_id else parent_id
    if parent_id:
        m.parent_conversation_id = parent_id
        m.nesting_depth = depth
    m.project_id = project_id
    m.interaction_mode = E('exa.cortex_pb.InteractionMode').values_by_name['INTERACTION_MODE_INTERACTIVE'].number
    return m


def annotations_text(title, last_view_ms, pinned=False, archived=False, tags=()):
    a = Ann()
    if title:
        a.title = title
    if tags:
        a.tags.extend(tags)
    if archived:
        a.archived = True
    if pinned:
        a.pinned = True
    set_ts(a.last_user_view_time, last_view_ms)
    a.permission_preset = E('exa.codeium_common_pb.AgentPermissionPreset').values_by_name['AGENT_PERMISSION_PRESET_TURBO'].number
    return text_format.MessageToString(a, as_utf8=True, as_one_line=True)
