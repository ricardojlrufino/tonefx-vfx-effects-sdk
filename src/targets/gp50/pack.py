# SPDX-License-Identifier: MIT
"""GP-50 ABI 1: app record, query description and DSP module in a v5 record.

Only the code window is used; the patch refuses module data. Code, state and
buffer share that window, which the firmware clears before copying the code.
The Pocket Master's binding uses the same linker layout and app metadata.
"""
import importlib.util
from pathlib import Path
import struct

_spec = importlib.util.spec_from_file_location('gp50_shared_binding', Path(__file__).parent.parent / 'pocketmaster' / 'pack.py')
_shared = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_shared)
_shared.NAME_LEN = 23


def record(job):
    import transport
    fxid = int(job.manifest['id'], 16)
    if not 0x10000000 <= fxid < 0xFFFFFF00:
        raise ValueError('GP-50 identifiers must be in 0x10000000..0xFFFFFEFF')
    if not 1 <= len(job.manifest['params']) <= 8:
        raise ValueError('GP-50 requires 1..8 visible parameters')
    app = _shared.metadata(job.manifest)
    desc = transport.query_reply(job.block, 0, 1, job.manifest, installed=True)[8:]
    desc += bytes(-len(desc) % 4)
    if len(app) > 0x1E0 or len(desc) > 0x1F0:
        raise ValueError('GP-50 metadata exceeds the app (480) or description (496) byte limit')
    code, init, process = _shared.link(job)
    code += bytes(-len(code) % 4)
    module = struct.pack('<6I', 0x20, len(code), 0x20 + len(code), 0, init, process) + bytes(8) + code
    ao, do = 0x20, 0x20 + len(app)
    mo = do + len(desc)
    header = struct.pack('<B3x6I', job.profile['blocks'][job.block]['index'], ao, len(app), mo, len(module), do, len(desc))
    return header + bytes(0x20 - len(header)) + app + desc + module
