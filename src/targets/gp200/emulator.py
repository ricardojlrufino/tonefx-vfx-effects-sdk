# SPDX-License-Identifier: MIT
"""The gp200 record in an emulator (unicorn), run the way the pedal's loader and audio loop do, without its firmware.

The call shape and the processor are the gp150's, so its module emulator is used, at 44.1 kHz and with this family's
metadata. It checks the effect and its record, not the pedal's menus, USB, flash or timing.
"""
import importlib.util
from pathlib import Path
import struct

_spec = importlib.util.spec_from_file_location('gp200_shared_emulator', Path(__file__).parent.parent / 'gp150' / 'emulator.py')
_shared = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_shared)
_shared.RATE = 44100
Window = _shared.Window


class Entry:
    """the record, as far as running it needs"""

    def __init__(self, raw):
        total, code_at, code_size, meta = struct.unpack_from('<4I', raw, 4)
        self.hid, _, self.init, self.process, magic = struct.unpack_from('<5I', raw, 0x14)
        if magic != 0xFFAA55AA or total != len(raw) or meta != 0x34 or code_at + code_size > total:
            raise ValueError('not a gp200 record')
        self.id, name, category, _, count, at = struct.unpack_from('<IIIiII', raw, meta)

        def text(o):
            return raw[o:raw.index(b'\0', o)].decode('latin1')
        self.name, self.category, self.params = text(name), text(category), []
        for i in range(count):
            label, lo, hi, step, default, idx = struct.unpack_from('<I4fB', raw, at + 24 * i)
            self.params.append(_shared.Param(text(label), lo, hi, step, default, idx))
        self.code, self.const = raw[code_at:code_at + code_size], raw[code_at + code_size:]


class Runner:
    rate = 44100
    cost = buffer_limit = None                          # the family's records declare no cost

    def __init__(self, record, manifest, profile, work):
        block, entry = profile['blocks'][manifest['block']], Entry(record)
        self.window = Window(block)
        first, end = self.window.code, self.window.code + len(entry.code)
        if len(entry.code) > block['link']['code'][1] or any(
                not fn & 1 or not first <= fn & ~1 < end for fn in (entry.init, entry.process)):
            raise ValueError('the code or its entry points leave the block\'s window')
        self.says = (entry.id == entry.hid == int(manifest['id'], 16) and entry.name.lstrip('@') == manifest['name'].lstrip('@')
                     and [(p.name, p.idx, round(p.max, 4)) for p in entry.params]
                     == [(p['name'], p['idx'], round(p['max'], 4)) for p in manifest['params']])
        self.pedal = _shared.ModuleEmu(entry, self.window, measure=False)
        for at, size in ((self.window.iram, self.window.iram_size), (self.window.sram, self.window.sram_size)):
            if size:                                    # the loader clears nothing: an effect must not count on zeros
                self.pedal.uc.mem_write(at, b'\xA5' * size)
        self.pedal.init()

    def set(self, name, value):
        self.pedal.set(name, value)

    def block(self, samples, enabled):
        left, right = self.pedal.process(samples[0::2], samples[1::2], enabled=enabled)
        return [v for pair in zip(left, right) for v in pair]
