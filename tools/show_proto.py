"""Print the fields of Antigravity protobuf messages.
usage: python tools/show_proto.py gemini_coder.Step exa.cortex_pb.CortexTrajectoryMetadata
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pool import pool  # noqa: E402


def show(full, depth=0):
    d = pool.FindMessageTypeByName(full)
    for f in d.fields:
        t = f.message_type.full_name if f.message_type else (f.enum_type.full_name if f.enum_type else f.type)
        lab = 'rep ' if f.is_repeated else ''
        oo = f' [oneof {f.containing_oneof.name}]' if f.containing_oneof else ''
        print('  '*depth + f'{f.number:4d} {f.name}: {lab}{t}{oo}')
for n in sys.argv[1:]:
    print('==', n); show(n)
