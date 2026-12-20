# SPDX-License-Identifier: MIT
"""Run a GP-50 module with its documented loader/call ABI, without firmware.

This checks effect code and metadata, not the pedal's USB/flash implementation.
"""
import struct
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB
from unicorn import arm_const as A

STOP, SCRATCH, STACK = 0x20000000, 0x20001000, 0x20010000


class Runner:
    rate = 44100
    cost = None

    def __init__(self, record, manifest, profile, work):
        fb, ao, alen, mo, mlen, do, dlen = struct.unpack_from('<B3x6I', record)
        block = profile['blocks'][manifest['block']]
        origin, capacity = block['link']['window']
        self.origin, self.capacity = int(origin, 16), capacity
        app, module = record[ao:ao + alen], record[mo:mo + mlen]
        co, cs, data, ds, self.init_fn, self.process_fn = struct.unpack_from('<6I', module)
        if (fb != block['index'] or co != 0x20 or ds or cs > capacity or co + cs > len(module)
                or any(not fn & 1 or not self.origin <= (fn & ~1) < self.origin + cs
                       for fn in (self.init_fn, self.process_fn))):
            raise ValueError('invalid GP-50 module')
        pool = 16 + 24 * app[8]
        def text(off):
            at = pool + off
            return app[at:app.index(b'\0', at)].decode('latin1')
        self.word, self.knobs = {}, [0.0] * 8
        params = []
        for i in range(app[8]):
            _, off, lo, hi, step, default, idx = struct.unpack_from('<HH4fB', app, 16 + 24 * i)
            name = text(off)
            self.word[name] = idx
            self.knobs[idx] = default
            params.append((name, idx, hi))
        self.says = (struct.unpack_from('<I', app)[0] == int(manifest['id'], 16)
                     and text(struct.unpack_from('<H', app, 12)[0]) == manifest['name']
                     and params == [(p['name'], p['idx'], p['max']) for p in manifest['params']])
        self.buffer_limit = None
        self.uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        self.uc.ctl_set_cpu_model(A.UC_CPU_ARM_CORTEX_M4)
        base = self.origin & ~0xFFF
        self.uc.mem_map(base, (self.origin + capacity - base + 4095) & ~4095)
        self.uc.mem_map(STOP, 0x10000)
        self.uc.mem_write(self.origin, module[co:co + cs])
        self.uc.mem_write(STOP, b'\xfe\xe7')
        self.uc.reg_write(A.UC_ARM_REG_C1_C0_2, 0xF << 20)
        self.uc.reg_write(A.UC_ARM_REG_FPEXC, 0x40000000)
        self._args()
        self._call(self.init_fn, (SCRATCH + 0x1000, SCRATCH + 0x1100))

    def _args(self):
        self.uc.mem_write(SCRATCH + 0x1000, struct.pack('<8f', *self.knobs))
        self.uc.mem_write(SCRATCH + 0x1100, struct.pack('<I', 500))

    def _call(self, fn, args, stack_args=()):
        sp = STACK - 0x100
        self.uc.mem_write(sp, struct.pack('<%dI' % len(stack_args), *stack_args))
        for reg, value in zip((A.UC_ARM_REG_R0, A.UC_ARM_REG_R1, A.UC_ARM_REG_R2, A.UC_ARM_REG_R3), args):
            self.uc.reg_write(reg, value)
        self.uc.reg_write(A.UC_ARM_REG_SP, sp)
        self.uc.reg_write(A.UC_ARM_REG_LR, STOP | 1)
        self.uc.emu_start(fn, STOP, count=2000000)
        if self.uc.reg_read(A.UC_ARM_REG_PC) != STOP:
            raise ValueError('GP-50 module did not return within the instruction budget')

    def set(self, name, value):
        self.knobs[self.word[name]] = value

    def block(self, samples, enabled):
        self._args()
        self.uc.mem_write(SCRATCH, struct.pack('<%df' % len(samples), *samples))
        self.uc.mem_write(SCRATCH + 0x1200, bytes([bool(enabled)]))
        self._call(self.process_fn, (SCRATCH, len(samples) // 2, SCRATCH + 0x1000, 0),
                   (SCRATCH + 0x1200, SCRATCH + 0x1100, 0))
        return list(struct.unpack('<%df' % len(samples), self.uc.mem_read(SCRATCH, 4 * len(samples))))
