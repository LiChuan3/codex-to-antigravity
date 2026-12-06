"""Build fds.bin (a protobuf FileDescriptorSet) by scanning the Antigravity language server binary
for embedded .proto file descriptors. The result describes Antigravity's internal storage formats and
is only used locally by pool.py; it is not part of this repository.

usage: python extract_fds.py [--binary PATH_TO_language_server] [--out fds.bin]
"""
import argparse, os, re, sys
from google.protobuf import descriptor_pb2

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import paths  # noqa: E402

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument('--binary', help='language_server executable (default: auto-detect)')
ap.add_argument('--out', default=os.path.join(HERE, 'fds.bin'))
args = ap.parse_args()
binary = args.binary or next(iter(paths.language_server_candidates()), None)
if not binary or not os.path.exists(binary):
    raise SystemExit('Antigravity language server binary not found; pass --binary. Looked in: '
                     + '; '.join(paths.language_server_candidates() or ['(no candidates)']))
print('reading', binary, flush=True)
data = open(binary, 'rb').read()
out = {}
ALLOWED = {1:{2},2:{2},3:{2},4:{2},5:{2},6:{2},7:{2},8:{2},9:{2},10:{0,2},11:{0,2},12:{2},14:{0},15:{2}}
def rv(b, i):
    r = 0; s = 0
    while True:
        c = b[i]; i += 1
        r |= (c & 0x7f) << s; s += 7
        if not c & 0x80: return r, i
        if s > 63: raise ValueError
def ok(fd):
    nd = len(fd.dependency)
    if any(p >= nd for p in fd.public_dependency): return False
    if any(p >= nd for p in fd.weak_dependency): return False
    if fd.syntax not in ('', 'proto2', 'proto3', 'editions'): return False
    if fd.edition not in (0, 998, 999, 1000, 1001): return False
    if fd.syntax == 'editions' and fd.edition == 0: return False
    return True
for m in re.finditer(rb'[\x20-\x7e]{1,200}\.proto', data):
    start = m.start(); name = m.group(0)
    for k in range(0, len(name)):
        nm = name[k:]; p = start + k; L = len(nm)
        if L < 128:
            if not (data[p-2] == 0x0a and data[p-1] == L): continue
            hs = p-2
        else:
            if not (data[p-3] == 0x0a and data[p-2] == (L & 0x7f) | 0x80 and data[p-1] == L >> 7): continue
            hs = p-3
        nmstr = nm.decode()
        if nmstr in out: break
        i = hs; ends = []
        try:
            while i < len(data):
                tag, j = rv(data, i)
                fn, wt = tag >> 3, tag & 7
                if fn not in ALLOWED or wt not in ALLOWED[fn]: break
                if wt == 2:
                    ln, j = rv(data, j); j += ln
                else:
                    _, j = rv(data, j)
                if j > len(data): break
                i = j; ends.append(i)
        except Exception: pass
        best = None
        for e in reversed(ends):
            try:
                fd = descriptor_pb2.FileDescriptorProto.FromString(data[hs:e])
            except Exception: continue
            if fd.name == nmstr and ok(fd): best = fd; break
        if best: out[nmstr] = best
        break
fds = descriptor_pb2.FileDescriptorSet()
for n, fd in out.items(): fds.file.append(fd)
open(args.out, 'wb').write(fds.SerializeToString())
print(f'{len(out)} proto files -> {args.out}')
have = {f.package + '.' + m.name for f in fds.file for m in f.message_type}
REQUIRED = ('gemini_coder.Step', 'exa.cortex_pb.CortexTrajectoryMetadata', 'exa.jetski_cortex_pb.ConversationAnnotations',
            'exa.jetski_cortex_pb.CascadeTrajectorySummary', 'jetbox_summaries_pb.SummariesState')
missing = [m for m in REQUIRED if m not in have]
if missing:
    print('WARNING: message types not found, this Antigravity version may not be supported:', missing)
else:
    print('all required message types found')
