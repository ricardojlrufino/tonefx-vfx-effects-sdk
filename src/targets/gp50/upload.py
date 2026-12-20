# SPDX-License-Identifier: MIT
"""GP-50 transport constraints measured with the V1.1.0 VFX patch.

Only an empty slot 1, MOD and a single erase sector have device evidence.
Refuse other writes until the firmware's erase hang is fixed and tested.
"""
import argparse
from pathlib import Path
import struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'spec' / 'tools'))
import transport
import upload
import vfxfile


class Link(upload.Link):
    def ask(self, msg, cmd):
        previous = transport.CHUNK
        transport.CHUNK = 16
        try:
            for attempt in range(3):
                try:
                    return super().ask(msg, cmd)
                except RuntimeError as e:
                    if 'did not acknowledge' not in str(e) or attempt == 2:
                        raise
        finally:
            transport.CHUNK = previous


def install(link, doc, slot):
    pedal = link.info()
    if pedal['target'] != 'gp50' or pedal['abi'] != 1:
        raise RuntimeError('expected GP-50 ABI 1')
    manifest, container = vfxfile.select(doc, 'gp50', 1)
    if slot != 1 or manifest['block'] != 'mod' or len(container) > 4096:
        raise RuntimeError('GP-50 currently permits only MOD in slot 1, at most 4096 bytes')
    where = next((s for s in pedal['slots'] if s['slot'] == slot), None)
    if where is None or not where['empty']:
        raise RuntimeError('GP-50 slot 1 must be empty: erasing an occupied slot hangs the pedal')
    if len(container) > where['max_bytes']:
        raise RuntimeError('effect exceeds the slot capacity')
    reply = link.ask(transport.write_request(slot, container), transport.CMD_WRITE)
    status, _ = transport.write_reply(reply)
    if status:
        detail = ''
        if len(reply) >= 8:
            phase, dsp = struct.unpack_from('<HH', reply, 4)
            detail = ' (phase %d, DSP status %d)' % (phase, dsp)
        raise RuntimeError('GP-50 refused the write: %s%s' % (
            transport.STATUS[status] if status < len(transport.STATUS) else status, detail))
    print('stored %s in slot 1; power the pedal off and on to list it' % manifest['name'])


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('file', nargs='?')
    ap.add_argument('--port', default='GP-50')
    ap.add_argument('--length-bytes', type=int, choices=[3], default=3)
    ap.add_argument('--slot', type=int)
    ap.add_argument('--list', action='store_true')
    a = ap.parse_args(argv)
    if not a.list and (not a.file or a.slot is None):
        ap.error('give --list, or a file with --slot')
    try:
        doc = None
        if not a.list:
            with open(a.file, 'rb') as f:
                doc = vfxfile.load(f.read(vfxfile.MAX_FILE + 1))
        link = Link(upload.open_port(a.port), timeout=20.0, length_bytes=3)
        if a.list:
            info = link.info()
            print('%s, ABI %d' % (info['target'], info['abi']))
            for s in info['slots']:
                print('%d: %s' % (s['slot'], 'empty' if s['empty'] else s['name'] or 'other data'))
        else:
            install(link, doc, a.slot)
    except (RuntimeError, ValueError, OSError, ImportError) as e:
        print('error: %s' % e, file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
