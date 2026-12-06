"""Print the steps of one conversation as the running Antigravity serves them.
usage: python tools/show_steps.py CONVERSATION_ID [max_chars_per_step]
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from rpc import LS as L, call  # noqa: E402

cid = sys.argv[1]
lim = int(sys.argv[2]) if len(sys.argv) > 2 else 1200
st, d = call(L, 'GetCascadeTrajectorySteps', {'cascadeId': cid}, timeout=120)
steps = d.get('steps', [])
print('steps', len(steps))
for i, s in enumerate(steps):
    t = s.get('type', '').replace('CORTEX_STEP_TYPE_', '')
    st_ = s.get('status', '').replace('CORTEX_STEP_STATUS_', '')
    txt = ''
    if 'plannerResponse' in s:
        pr = s['plannerResponse']
        txt = (pr.get('response') or '')
        tcs = [tc.get('name') + ':' + (tc.get('argumentsJson') or '')[:300] for tc in pr.get('toolCalls', [])]
        if tcs:
            txt = txt[:300] + ' | tools: ' + ' ; '.join(tcs)
    elif 'userInput' in s:
        txt = (s['userInput'].get('userResponse') or '')[:80]
    elif 'runCommand' in s:
        rc = s['runCommand']
        out = (rc.get('combinedOutput') or {}).get('full') or ''
        txt = (rc.get('commandLine') or '')[:200] + f' exit={rc.get("exitCode")} out_len={len(out)} :: ' + out[:400]
    else:
        txt = ','.join(k for k in s.keys() if k not in ('type', 'status', 'metadata'))
    err = (s.get('error') or {}).get('shortError', '')
    print(i, f'[{t}/{st_}]', txt.replace('\n', ' ⏎ ')[:lim], ('ERROR ' + err[:300]) if err else '')
