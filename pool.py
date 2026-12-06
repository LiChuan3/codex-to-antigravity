"""Protobuf message classes for Antigravity's internal formats, built from fds.bin.
fds.bin is not shipped: run extract_fds.py once to build it from your own Antigravity install."""
import os

from google.protobuf import descriptor_pb2, descriptor_pool, message_factory

_here = os.path.dirname(os.path.abspath(__file__))
_fds_path = os.environ.get('AG_FDS') or os.path.join(_here, 'fds.bin')
if not os.path.exists(_fds_path):
    raise SystemExit(f'{_fds_path} not found. Run "python extract_fds.py" first: it reads the protobuf '
                     'descriptors out of your local Antigravity language server binary.')
fds = descriptor_pb2.FileDescriptorSet.FromString(open(_fds_path, 'rb').read())
pool = descriptor_pool.DescriptorPool()
for f in fds.file:
    if f.edition == 1001:
        f.edition = 1000
byname = {f.name: f for f in fds.file}
added = set()
failed = {}


def add(n, stack=()):
    if n in added or n in failed:
        return n in added
    f = byname.get(n)
    if f is None:
        failed[n] = 'missing'
        return False
    for d in f.dependency:
        if d in stack:
            continue
        add(d, stack + (n,))
    try:
        pool.Add(f)
        added.add(n)
        return True
    except Exception as e:
        failed[n] = str(e)[:200]
        return False


for n in byname:
    add(n)


def M(full):
    d = pool.FindMessageTypeByName(full)
    try:
        return message_factory.GetMessageClass(d)
    except AttributeError:
        return message_factory.MessageFactory(pool).GetPrototype(d)


def E(full):
    return pool.FindEnumTypeByName(full)
