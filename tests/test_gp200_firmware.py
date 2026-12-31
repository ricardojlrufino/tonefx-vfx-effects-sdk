# SPDX-License-Identifier: MIT
"""For maintainers: the gp200 records in the firmware's own code. Needs the official images, which are not distributed
here ($GP200_FW: their paths, separated by os.pathsep; GP-200 V1.8.2, GP-200LT and GP-200JR V1.8.0); skipped without.

The app is set up as after its start-up and its functions are run: library init, search by identifier, load, texts and
knobs, Init and Process. The effect is added as a loader would: a longer list in RAM, the library untouched.
"""
import os
import struct

import pytest

from tonefx_vfx import build as builds, test as emulate
from test_gp200 import BLOCKS, built, effect

IMAGES = [p for p in os.environ.get('GP200_FW', '').split(os.pathsep) if p]
pytestmark = pytest.mark.skipif(not IMAGES, reason='needs $GP200_FW')
if IMAGES:
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, arm_const as A

LIBRARY, COPY, ROOM = 0x60500000, 0x813BA000, 0x200000      # flash; the app's copy in RAM and its size
SCRATCH, STACK, STOP = 0x20010000, 0x20008000, 0x0007F000
# offsets from the library init function: get, find, count, load, name, knob, Init, Process
GET, FIND, COUNT, LOAD, NAME, KNOB, INIT, PROCESS = (x - 0x3E28 for x in (
    0x3DFC, 0x3FDC, 0x4044, 0x4064, 0x40F8, 0x418C, 0x42D8, 0x42F8))


def unpack(src, at, size):
    """armlink's compressed data"""
    out = bytearray()
    while len(out) < size:
        head = src[at]; at += 1
        literals, run = head & 3, head >> 4
        if not literals:
            literals = src[at]; at += 1
        if not run:
            run = src[at]; at += 1
        out += src[at:at + literals - 1]; at += literals - 1
        if run:
            back = src[at]; at += 1
            if head & 0xC == 0xC:
                back += src[at] << 8; at += 1
            else:
                back += (head & 0xC) << 6
            for _ in range(run + 2):
                out.append(out[-back])
    return bytes(out[:size])


class Firmware:
    def __init__(self, path):
        with open(path, 'rb') as f:
            blob = f.read()
        app_at, app_size, lib_at, lib_size = struct.unpack_from('<4I', blob, 0x30)
        app, self.library = blob[0x30 + app_at:][:app_size], blob[0x30 + lib_at:][:lib_size]
        f0, s0, d0, f1, s1, d1 = struct.unpack_from('<6I', app, 0x10)
        assert (d0, d1) == (0, 0x80000000)
        itcm, sdram = app[f0 - 0x20000:][:s0], app[f1 - 0x20000:][:s1]
        uc = self.uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        uc.ctl_set_cpu_model(A.UC_CPU_ARM_MAX)
        for at, size in ((0, 0x80000), (0x20000000, 0x20000), (0x20200000, 0x80000), (0x60000000, 0x1000000),
                         (0x80000000, 0x4000000)):
            uc.mem_map(at, size)
        uc.mem_write(0, itcm)
        uc.mem_write(0x80000000, sdram)
        table = 12 + sdram[8] * 4
        first, last = struct.unpack_from('<ii', sdram, table)
        for at in range(table + first, table + last, 16):       # the start-up's copies, zeros and compressed data
            load, to, size, how = struct.unpack_from('<4I', sdram, at)
            if load == to and how == 0x80000016:
                continue
            data = (sdram[load - 0x80000000:][:size] if how == 0x800000A0 else
                    unpack(sdram, load - 0x80000000, size) if how == 0x8000003C else bytes(size))
            uc.mem_write(to, data)
        uc.mem_write(LIBRARY, self.library)
        uc.reg_write(A.UC_ARM_REG_C1_C0_2, uc.reg_read(A.UC_ARM_REG_C1_C0_2) | (0xF << 20))
        uc.reg_write(A.UC_ARM_REG_FPEXC, 0x40000000)
        # library init: push.w {r4-r10, lr}; ldr r5, [pc, #0x120]; mov r6, r2
        found = [i for i in range(0, len(itcm) - 8, 2) if itcm[i:i + 8] == bytes.fromhex('2de9f04748 4d1646'.replace(' ', ''))]
        assert len(found) == 1, found
        self.base = found[0]
        self.lists = self.u32(((self.base + 8) & ~3) + 0x120)   # RAM: the pointer to the library's copy
        assert self.call(0, COPY, ROOM, LIBRARY) == 0

    def u32(self, at):
        return struct.unpack('<I', self.uc.mem_read(at, 4))[0]

    def text(self, at):
        return bytes(self.uc.mem_read(at, 32)).split(b'\0')[0].decode('latin1')

    def call(self, what, *args):
        uc = self.uc
        for reg, v in zip((A.UC_ARM_REG_R0, A.UC_ARM_REG_R1, A.UC_ARM_REG_R2, A.UC_ARM_REG_R3), args):
            uc.reg_write(reg, v)
        uc.reg_write(A.UC_ARM_REG_SP, STACK - 0x100)
        uc.mem_write(STACK - 0x100, struct.pack('<%dI' % len(args[4:]), *args[4:]) or bytes(4))
        uc.reg_write(A.UC_ARM_REG_LR, STOP | 1)
        uc.emu_start((self.base + what) | 1, STOP, count=30_000_000)
        assert uc.reg_read(A.UC_ARM_REG_PC) == STOP
        return uc.reg_read(A.UC_ARM_REG_R0)

    def windows(self, profile):
        """the address of the app's window table, found by its first record; every block must be the profile's"""
        ram = bytes(self.uc.mem_read(0x2025E000, 0x400))
        pre = profile['blocks']['pre']
        at = ram.index(struct.pack('<4I', int(pre['link']['code'][0], 16), pre['link']['code'][1],
                                   int(pre['link']['fast'], 16), pre['memory']['fast']))
        for name, b in profile['blocks'].items():
            code, cap, fast, fast_size, large, large_size = struct.unpack_from('<6I', ram, at + 24 * b['index'])
            assert code == int(b['link']['code'][0], 16) and large_size == b['memory']['large'], name
            assert not large_size or large == int(b['link']['large'], 16), name
            if name == 'amp':                                   # its state lives in the code window, after the code
                assert not fast_size and int(b['link']['fast'], 16) == code + b['link']['code'][1]
                assert b['link']['code'][1] + b['memory']['fast'] == cap
            else:
                assert (cap, fast, fast_size) == (b['link']['code'][1], int(b['link']['fast'], 16), b['memory']['fast']), name
        return 0x2025E000 + at


@pytest.mark.parametrize('path', IMAGES, ids=lambda p: os.path.basename(p)[:8])
def test_the_firmware_lists_loads_and_runs_a_record(tmp_path, path):
    profile = builds.targets()['gp200']
    fw = Firmware(path)
    windows = fw.windows(profile)
    end = COPY + len(fw.library)
    for block in BLOCKS:
        folder, work = effect(tmp_path / block, block=block)
        manifest, raw = built(folder, work)
        menu, fxid = profile['blocks'][block]['index'], int(manifest['id'], 16)
        factory = fw.call(COUNT, menu)
        old = fw.u32(fw.u32(fw.lists) + 0x18 + 4 * menu)
        fw.uc.mem_write(end, raw)
        table = end + len(raw)
        fw.uc.mem_write(table, struct.pack('<I', factory + 1) + fw.uc.mem_read(old + 4, 4 * factory) + struct.pack('<I', end))
        fw.uc.mem_write(COPY + 0x18 + 4 * menu, struct.pack('<I', table))
        end = table + 4 * (factory + 2)

        assert fw.call(COUNT, menu) == factory + 1
        index = fw.call(FIND, menu, fxid)
        assert index == factory
        fw.call(NAME, menu, index, SCRATCH, 32)
        assert fw.text(SCRATCH) == '@' + manifest['name'].lstrip('@')
        knob = manifest['params'][0]
        fw.call(KNOB, menu, index, 0, SCRATCH)
        assert struct.unpack('<4fB', fw.uc.mem_read(SCRATCH, 17)) == pytest.approx(
            (knob['min'], knob['max'], knob['step'], knob['default'], knob['idx']))
        assert fw.call(LOAD, menu, index, windows + 24 * menu) == 0

        pedal = emulate._load('gp200', 'emulator').Runner(raw, manifest, profile, None)
        knobs, args, io, dry = SCRATCH + 0x100, SCRATCH + 0x200, SCRATCH + 0x400, SCRATCH + 0x800
        fw.uc.mem_write(knobs, struct.pack('<15f', *pedal.pedal.slots))
        fw.uc.mem_write(args, struct.pack('<II', knobs, 500))
        fw.call(INIT, menu, args)
        for n in range(30):
            on, x = n < 20, emulate.signal(n, 44100)
            fw.uc.mem_write(io, struct.pack('<128f', *x))
            fw.uc.mem_write(dry, struct.pack('<128f', *x))
            fw.uc.mem_write(args, struct.pack('<6IH', io, dry, 64, knobs, on, 500, 0))
            fw.call(PROCESS, menu, args)
            assert list(struct.unpack('<128f', fw.uc.mem_read(io, 512))) == pedal.block(x, on), (block, n)
