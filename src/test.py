# SPDX-License-Identifier: MIT
"""Each target's emulator against the same source on this computer: the built record must give the same output, sample
for sample, with knobs moving and a stretch in bypass.

An effect may say which knobs move and when in its test.json: {"changes": {"100": {"Level": 9}}, "blocks": 900}.
"""
import importlib.util
import json
import math
import os
import platform
import shutil
import struct
import subprocess
import tempfile

from . import TARGETS, SdkError, build as builds, use_spec

N, BLOCKS, BYPASS = 64, 900, (500, 600)
EMULATED = ('gp50', 'gp150', 'gp200', 'matribox2pro', 'vfx-arm64', 'vfx-x86_64')


def _load(target, name):
    spec = importlib.util.spec_from_file_location('vfx_%s_%s' % (target, name), os.path.join(TARGETS, target, name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def signal(block, rate):
    """two tones at levels that change, with silences; rounded to float32, the same numbers for both runs"""
    level = (0.5, 0.05, 0.8, 0.0)[(block // 60) % 4]
    out = []
    for i in range(block * N, (block + 1) * N):
        for f in (220.0, 330.0):
            out.append(struct.unpack('<f', struct.pack('<f', level * math.sin(2 * math.pi * f * i / rate)))[0])
    return out


def automatic_changes(params):
    """every knob near the top, then near the bottom, then at the top, on its own steps"""
    def at(p, share):
        step = p.get('step') or 0
        v = p['min'] + (p['max'] - p['min']) * share
        return min(p['max'], p['min'] + round((v - p['min']) / step) * step) if step else v
    return {block: {p['name']: at(p, share) for p in params} for block, share in ((100, 0.8), (250, 0.2), (400, 1.0))}


class _Gp150:
    rate = 48000

    def __init__(self, record, manifest, profile, work):
        emu = _load('gp150', 'emulator')
        entry = emu.Entry(record)
        block = next(b for b in profile['blocks'].values() if b['menu'] == manifest['menu'])
        window = emu.Window(block)
        self.pedal = emu.ModuleEmu(entry, window, measure=False)
        self.buffer_limit = window.sram_size // 8 * 8
        self.cost = emu.estimate_cost(entry, window)[1]
        self.says = (entry.id == int(manifest['id'], 16) and entry.name == '@' + manifest['name']
                     and entry.cost == manifest['cost'] and [(p.name, p.idx, round(p.max, 4)) for p in entry.params]
                     == [(p['name'], p['idx'], p['max']) for p in manifest['params']])
        self.pedal.init()

    def set(self, name, value):
        self.pedal.set(name, value)

    def block(self, samples, enabled):
        left, right = self.pedal.process(samples[0::2], samples[1::2], enabled=enabled)
        return [v for pair in zip(left, right) for v in pair]


class _Matribox:
    rate = 44100
    cost = says = None

    def __init__(self, record, manifest, profile, work):
        pack, emu = _load('matribox2pro', 'pack'), _load('matribox2pro', 'wvfx_emu')
        path = os.path.join(work, 'module.elf')
        with open(path, 'wb') as f:
            f.write(pack.elf_of(record))
        self.pedal = emu.Runner(path)
        self.word = {p['name']: p['idx'] for p in manifest['params']}
        self.knobs = [0.0] * emu.KNOBS
        for idx, v in self.pedal.defaults:
            self.knobs[idx] = v
        self.buffer_limit = None
        if self.pedal.start(self.knobs) != 0:
            raise ValueError('the block refused to start')

    def set(self, name, value):
        self.knobs[self.word[name]] = value

    def block(self, samples, enabled):
        return self.pedal.block(samples, self.knobs, enabled=enabled)[0]


class _Arm64:
    """the record loaded by the target's reference loader, in a small aarch64 program: run by qemu on other computers"""
    rate = 48000
    cost = buffer_limit = None
    target = 'vfx-arm64'

    def __init__(self, record, manifest, profile, work):
        pack, folder = _load(self.target, 'pack'), os.path.join(TARGETS, 'vfx-arm64', 'loader')
        info = pack.parse(record)
        self.says = (info['id'] == int(manifest['id'], 16) and info['name'] == manifest['name']
                     and [(k['name'], k['idx'], k['max']) for k in info['knobs']]
                     == [(p['name'], p['idx'], p['max']) for p in manifest['params']])
        run = self.harness(folder, work)
        self.word = {p['name']: p['idx'] for p in manifest['params']}
        self.knobs = [0.0] * 15
        for p in manifest['params']:
            self.knobs[p['idx']] = p['default']
        self.proc = subprocess.Popen(run, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.proc.stdin.write(struct.pack('<I', len(record)) + record)
        self.proc.stdin.flush()
        if self.proc.stdout.read(1) != b'\0':
            raise ValueError('the loader refused the record: ' + self.proc.stdout.read(200).split(b'\0')[0].decode())

    def set(self, name, value):
        self.knobs[self.word[name]] = value

    def block(self, samples, enabled):
        self.proc.stdin.write(bytes([1 if enabled else 0]) + struct.pack('<15f', *self.knobs) + struct.pack('<128f', *samples))
        self.proc.stdin.flush()
        return list(struct.unpack('<128f', self.proc.stdout.read(512)))

    def harness(self, folder, work):
        """-> the command that runs the harness"""
        exe = os.path.join(work, 'a64harness')
        _zig_exe('aarch64-linux-musl', folder, exe, ['-static'])
        if platform.machine() in ('aarch64', 'arm64'):
            return [exe]
        qemu = shutil.which('qemu-aarch64-static') or shutil.which('qemu-aarch64')
        if not qemu:
            raise SdkError('testing vfx-arm64 on this computer needs qemu-user (qemu-aarch64-static)')
        return [qemu, exe]

    def __del__(self):
        try:
            self.proc.stdin.close()
            self.proc.wait(5)
        except Exception:
            pass


def _zig_exe(triple, folder, exe, extra=()):
    import vfxhost
    r = subprocess.run([vfxhost.find_zig(), 'cc', '-target', triple, '-O2', *extra, '-I', folder,
                        os.path.join(folder, 'harness.c'), os.path.join(folder, 'a64load.c'), '-o', exe],
                       capture_output=True, text=True)
    if r.returncode:
        raise ValueError('the harness did not build:\n' + r.stderr)


class _X86_64(_Arm64):
    """the same record and loader for x86-64: a program of this computer, or the Windows one under wine (VFX_WINE=1)"""
    target = 'vfx-x86_64'

    def harness(self, folder, work):
        if platform.machine().lower() not in ('x86_64', 'amd64'):
            raise SdkError('testing vfx-x86_64 needs an x86-64 computer')
        windows = os.name == 'nt' or bool(os.environ.get('VFX_WINE'))
        exe = os.path.join(work, 'x86harness' + ('.exe' if windows else ''))
        _zig_exe('x86_64-windows-gnu' if windows else 'x86_64-linux-musl', folder, exe, () if windows else ['-static'])
        if windows and os.name != 'nt':
            wine = shutil.which('wine')
            if not wine:
                raise SdkError('VFX_WINE needs wine')
            return [wine, exe]
        return [exe]


RUNNERS = {'gp50': lambda *args: _load('gp50', 'emulator').Runner(*args),
           'gp200': lambda *args: _load('gp200', 'emulator').Runner(*args),
           'gp150': _Gp150, 'matribox2pro': _Matribox, 'vfx-arm64': _Arm64, 'vfx-x86_64': _X86_64}


def run_target(effect_dir, target, work, check=True):
    """-> [{'name', 'ok', 'detail'}] of one target"""
    use_spec()
    import vfxfile
    import vfxhost
    results = []

    def add(name, ok, detail=''):
        results.append({'name': name, 'ok': bool(ok), 'detail': detail})
        return ok

    out = builds.build(effect_dir, os.path.join(work, 'dist'), [target], check, os.path.join(work, 'build'))
    report = out['targets'][0]
    if not add('builds', report['ok'], report['message']):
        return results
    manifest, raw = builds.container(out['file'], target)
    record = vfxfile.parse_container(raw)['record']
    profile = builds.targets()[target]
    try:
        pedal = RUNNERS[target](record, manifest, profile, work)
    except ImportError:
        raise SdkError('the emulators need unicorn: pip install "tonefx-vfx-sdk[emu]"')
    if pedal.says is not None:
        add('the record says what the manifest says', pedal.says)
    if pedal.cost is not None:
        add('the declared cost covers the estimate', manifest['cost'] >= pedal.cost,
            'declared %d, estimate %d' % (manifest['cost'], pedal.cost))

    source = builds.authoring(effect_dir)
    host = vfxhost.Host(vfxhost.build([os.path.join(effect_dir, s) for s in source['sources']], os.path.join(work, 'host')))
    index = {p.name.decode('latin1'): i for i, p in enumerate(host.params())}
    granted = host.d.buffer_size
    if target in ('gp50', 'gp200'):
        descriptor = builds.builder().descriptor_reader.describe(
            [os.path.join(effect_dir, s) for s in source['sources']], os.path.join(work, 'grant'), source.get('cflags', []))
        _, memory, _ = builds.builder().resolve_target(source, descriptor, profile)
        granted = memory['buffer_bytes']
    if granted and pedal.buffer_limit is not None:
        granted = min(granted, pedal.buffer_limit)
    here = host.instance(rate=pedal.rate, buffer_bytes=granted or None,
                         knobs={index[p['name']]: p['default'] for p in manifest['params']})

    plan = {}
    path = os.path.join(effect_dir, 'test.json')
    if os.path.isfile(path):
        with open(path, encoding='utf-8') as f:
            plan = json.load(f)
    changes = {int(k): v for k, v in plan['changes'].items()} if 'changes' in plan else automatic_changes(manifest['params'])
    blocks = plan.get('blocks', BLOCKS)
    shown = {p['name'] for p in manifest['params']}
    differs, moved, finite = None, False, True
    for b in range(blocks):
        for knob, value in changes.get(b, {}).items():
            if knob in shown:                       # a knob this target hides stays at its default
                pedal.set(knob, value)
                here.set({index[knob]: value})
        x, on = signal(b, pedal.rate), not BYPASS[0] <= b < BYPASS[1]
        got, ref = pedal.block(x, on), here.process(x, enabled=on)
        moved |= any(abs(a - c) > 1e-3 for a, c in zip(got, x))
        finite &= all(map(math.isfinite, got))
        if differs is None and struct.pack('<%df' % len(got), *got) != struct.pack('<%df' % len(ref), *ref):
            differs = (b, max(abs(a - c) for a, c in zip(got, ref)))
    add('emulated pedal = this computer, bit for bit', differs is None,
        '%d blocks' % blocks if differs is None else 'first difference at block %d (%g)' % differs)
    add('the output is finite', finite)
    if not moved:
        results.append({'name': 'the effect changed the signal', 'ok': True,
                        'detail': 'WARNING: the output equals the input; is that intended?'})
    return results


def test(effect_dir, only=None, check=True):
    """-> {'effect', 'ok', 'targets': {id: results}}; targets with no emulator are listed as skipped"""
    listed = only or list(builds.authoring(effect_dir).get('targets', {}))
    out = {'effect': os.path.basename(os.path.abspath(effect_dir)), 'targets': {}, 'skipped': []}
    for target in listed:
        if target not in EMULATED:
            out['skipped'].append({'target': target, 'why': 'no emulator for this target in the SDK'})
            continue
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as work:
            try:
                out['targets'][target] = run_target(os.path.abspath(effect_dir), target, work, check)
            except (RuntimeError, ValueError, OSError, KeyError) as e:
                out['targets'][target] = [{'name': 'runs in the emulator', 'ok': False, 'detail': str(e)}]
    out['ok'] = bool(out['targets']) and all(r['ok'] for rs in out['targets'].values() for r in rs)
    return out
