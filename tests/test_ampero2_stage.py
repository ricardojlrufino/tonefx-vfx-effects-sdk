# SPDX-License-Identifier: MIT
import json
import os
from pathlib import Path
import struct
import sys

import pytest
from tonefx_vfx import build as builds, cli, test as emulate, use_spec, workspace

TARGET = 'ampero2-stage'
pack = emulate._load(TARGET, 'pack')
# a stand-in for CCES, over selache: it checks the calls, the definitions, the linker file and the symbol list, not the real compiler
CC21K = r'''#!%s
import importlib.util, os, re, subprocess, sys
a = sys.argv[1:]
root, bin_ = os.environ['SELACHE'], os.environ.get('SELACHE_BIN') or os.path.join(os.environ['SELACHE'], 'target', 'release')
assert a[:5] == ['-proc', 'ADSP-SC589', '-si-revision', 'any', '-char-size-8'], a
base = ['-proc', 'ADSP-21573']
if '-c' in a:
    level = [x for x in a if x in ('-O', '-Os')]
    assert len(level) == 1 and '-c99' in a and '-no-fp-associative' in a
    open(os.environ['STAND_LDF'] + '.levels', 'a').write(level[0] + '\n')
    rest = [x for x in a[5:] if x not in ('-O', '-Os', '-c99', '-no-fp-associative')]
    sys.exit(subprocess.run([bin_ + '/selcc', *base, '-char-size-8', *rest, '-I', root + '/libsel/include'], env=dict(os.environ, SELCC_NO='inline_calls')).returncode)
ldf = open('slot.ldf').read()
assert 'libcc.dlb' in ldf and 'KEEP(slot_create., vfx_destroy., vfx_process.)' in ldf
at, end = re.search(r'START\((0x\w+)\) END\((0x\w+)\)', ldf).groups()
open('stand.ldf', 'w').write(open(os.environ['STAND_LDF']).read() %% ('ADSP-21573', int(at, 16), int(end, 16)))
objects = [x for x in a[5:] if x.endswith('.doj')]
spec = importlib.util.spec_from_file_location('pack', '%s')      # the run-time library, which the real one has of its own
pack = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pack)
objects += pack._runtime(pack.Selache(), '.', objects)
sys.exit(subprocess.run([bin_ + '/seld', *base, '-T', 'stand.ldf', '-o', 'slot.dxe', *objects]).returncode)
''' % (sys.executable, pack.__file__)
ELFSYMS = r'''#!%s
import struct, sys
e = open(sys.argv[1], 'rb').read()
at, (size, n, _) = struct.unpack_from('<I', e, 32)[0], struct.unpack_from('<3H', e, 46)
secs = [struct.unpack_from('<10I', e, at + i * size) for i in range(n)]
for s in secs:
    if s[1] == 2:
        for o in range(s[4], s[4] + s[5], 16):
            name, value = struct.unpack_from('<II', e, o)
            name += secs[s[6]][4]
            print('  %%s. = 0x%%08x;' %% (e[name:e.index(b'\0', name)].decode().rstrip('.'), value))
''' % sys.executable

compiler = pytest.mark.skipif(not os.environ.get('SELACHE'), reason='needs the selache compiler (SELACHE)')
SYNCED = [dict(name='Time', min=20, max=1000, step=1, default=400, unit='ms', sync='Sync', idx=0),
          dict(name='Sync', min=0, max=1, step=1, default=0, switch=True, options=['Off', 'On'], idx=1),
          dict(name='Wave', min=0, max=2, step=1, default=1, options=['Sine', 'Saw', 'Square'], idx=2)]


def built(tmp_path, template, **fields):
    work = workspace.Workspace.find(str(tmp_path))
    folder = workspace.new(work, 'a2-' + template, template)
    path = Path(folder) / 'manifest.json'
    path.write_text(json.dumps(dict(json.loads(path.read_text()), id='0x7F02A001', targets={TARGET: fields})))
    return builds.build(folder, work.dist, [TARGET])


def test_profile():
    profile = builds.targets()[TARGET]
    assert list(profile['blocks']) == [b for b in pack.BLOCKS if b != 'amp']
    assert all(v == 'build' for v in profile['firmware'][0]['proof'].values())      # 'device' only after it was heard on one
    assert TARGET in cli.NO_RESTART


def test_description():
    raw = pack.describe(dict(params=SYNCED, cost=7, category='Echo', tail=True))
    magic, size, count, zero, total = struct.unpack_from('<4sHBBI', raw)
    assert (magic, count, zero) == (b'KNB1', 3, 0)
    check = 0
    for c in raw[12:size]:
        check = (check * 31 + c) & 0xFFFFFFFF
    assert check == total and raw[size - 1] == 0
    knobs = [struct.unpack_from('<16s4f8sBBH', raw, 12 + 44 * i) for i in range(3)]
    assert [(k[0].rstrip(b'\0'), k[6], k[7]) for k in knobs] == [(b'Time', pack.TIME, 1), (b'Sync', pack.ON_OFF, 0), (b'Wave', pack.LIST, 0)]
    assert raw[knobs[2][8]:].startswith(b'Sine\0Saw\0Square\0')
    extra = raw[size:]
    assert extra[:8] == b'DSC1' + bytes([1, 7, 3, 0]) and extra[8:12] == b'Echo'
    assert extra[20:26] == bytes([3, pack.TEMPO, 0, pack.SWITCH | pack.NAMED, 0, 0])


@pytest.mark.parametrize('params, why', [
    ([], 'at least one knob'),
    ([dict(SYNCED[2], min=1)], 'start at 0'),
    ([dict(SYNCED[2], max=20, options=['a long name for an option %02d, and more' % i for i in range(21)])], 'shorten'),
])
def test_description_refuses(params, why):
    with pytest.raises(ValueError, match=why):
        pack.describe(dict(params=params, cost=1))


def test_relocations_are_what_the_linker_changes():
    at, step = pack.LINK_AT, pack.STEP

    def image(base):                    # a code word (high half first), a byte address and a short-word address in data
        sw = pack._word(base)
        return struct.pack('<HHHH', 0x063E, sw >> 16, sw & 0xFFFF, 1) + struct.pack('<II', base + 8, sw + 4)
    relocations = pack._relocations(image(at), image(at + step), [(0, 8)])
    assert relocations == [1, 4 | 0x2000 | 0x4000, 6 | 0x2000]
    assert pack.relocate(image(at), relocations, at + 0x24000) == image(at + 0x24000)
    with pytest.raises(ValueError, match='relocation'):
        pack._relocations(image(at), image(at + 2 * step), [(0, 8)])


def test_says_what_is_missing(tmp_path, monkeypatch):
    monkeypatch.delenv('SELACHE', raising=False)
    monkeypatch.delenv('SELACHE_BIN', raising=False)
    out = built(tmp_path, 'gain')
    assert not out['targets'][0]['ok'] and 'selache' in out['targets'][0]['message']


@compiler
@pytest.mark.parametrize('template', [t for t in workspace.templates() if t not in ('amp', 'ringmod')])
def test_record(tmp_path, template):
    out = built(tmp_path, template)
    assert out['targets'][0]['ok'], out
    use_spec()
    import vfxfile
    manifest, raw = builds.container(out['file'], TARGET)
    record = vfxfile.parse_container(raw)['record']
    eid, block, at, size, count, *entries = struct.unpack_from('<8I', record)
    assert (eid, pack.BLOCKS[block], at) == (int(manifest['id'], 16), manifest['block'], pack.LINK_AT)
    assert size % 4 == 0 and len(raw) <= 8704 and all(0 <= e < size // 2 for e in entries) and len(set(entries)) == 3
    words = struct.unpack_from('<%dH' % count, record, 32 + size)
    assert all(2 * (w & 0x1FFF) + 4 <= size for w in words)
    assert record[(32 + size + 2 * count + 3) & ~3:] == pack.describe(manifest)
    assert 1 <= manifest['cost'] <= 100


@compiler
def test_too_large_is_refused(tmp_path):
    out = built(tmp_path, 'ringmod')
    assert not out['targets'][0]['ok'] and '8704' in out['targets'][0]['message']


# ---------------------------------------------------------------- CCES or selache

@pytest.fixture(autouse=True)
def no_cces(monkeypatch, tmp_path):
    """the tests do not depend on what this computer has: $CCES names a folder without it"""
    monkeypatch.setenv('CCES', str(tmp_path / 'no-cces'))
    monkeypatch.delenv('AMPERO2_COMPILER', raising=False)
    sys._ampero2_said.clear()


def stand_in(monkeypatch, tmp_path, cc21k=CC21K):
    folder = tmp_path / 'cces'
    folder.mkdir()
    for name, text in (('cc21k', cc21k), ('elfsyms', ELFSYMS)):
        (folder / name).write_text(text)
        (folder / name).chmod(0o755)
    (tmp_path / 'stand.ldf').write_text(pack.LINKER)
    monkeypatch.setenv('CCES', str(folder))
    monkeypatch.setenv('STAND_LDF', str(tmp_path / 'stand.ldf'))


stands = pytest.mark.skipif(os.name == 'nt', reason='the stand-in for CCES is a script')


@compiler
def test_without_cces_warns_once_and_uses_selache(tmp_path, capfd):
    for name in ('one', 'two'):
        (tmp_path / name).mkdir()
        assert built(tmp_path / name, 'gain')['targets'][0]['ok']
    out, err = capfd.readouterr()
    assert err.count('CCES was not found') == 1 and 'selache' in err and 'CCES' not in out


@compiler
@stands
@pytest.mark.parametrize('template', ['gain', 'delay'])
def test_cces_is_used_when_there(tmp_path, monkeypatch, capfd, template):
    monkeypatch.setenv('SELCC_NO', 'inline_calls')
    (tmp_path / 'a').mkdir()
    (tmp_path / 'b').mkdir()
    plain = built(tmp_path / 'a', template)
    capfd.readouterr()
    stand_in(monkeypatch, tmp_path)
    out = built(tmp_path / 'b', template)
    assert out['targets'][0]['ok'], out
    assert 'warning' not in capfd.readouterr().err
    assert builds.container(out['file'], TARGET) == builds.container(plain['file'], TARGET)     # the same compiler underneath


@compiler
@stands
@pytest.mark.parametrize('template, levels', [('gain', ['-O']), ('ringmod', ['-O', '-Os'])])
def test_cces_builds_for_size_only_when_speed_does_not_fit(tmp_path, monkeypatch, template, levels):
    stand_in(monkeypatch, tmp_path)
    monkeypatch.setenv('AMPERO2_COMPILER', 'cces')
    assert built(tmp_path, template)['targets'][0]['ok'] == (template == 'gain')
    assert list(dict.fromkeys((tmp_path / 'stand.ldf.levels').read_text().split())) == levels


@compiler
@stands
def test_cces_that_fails_warns_and_falls_back(tmp_path, monkeypatch, capfd):
    stand_in(monkeypatch, tmp_path, '#!/bin/sh\necho "licence expired" >&2\nexit 1\n')
    assert built(tmp_path, 'gain')['targets'][0]['ok']
    err = capfd.readouterr().err
    assert 'CCES failed' in err and 'licence expired' in err


@stands
def test_cces_alone_needs_the_cost(tmp_path, monkeypatch):
    stand_in(monkeypatch, tmp_path)
    monkeypatch.delenv('SELACHE', raising=False)
    monkeypatch.delenv('SELACHE_BIN', raising=False)
    assert [t.name for t in pack.compilers()] == ['CCES']

    class Job:
        manifest = {}
    with pytest.raises(ValueError, match='cost'):
        pack._cost(Job)


def test_a_compiler_can_be_demanded(monkeypatch):
    monkeypatch.setenv('AMPERO2_COMPILER', 'cces')
    with pytest.raises(ValueError, match='CCES was not found'):
        pack.compilers()
    monkeypatch.setenv('AMPERO2_COMPILER', 'gcc')
    with pytest.raises(ValueError, match='AMPERO2_COMPILER'):
        pack.compilers()


# ---------------------------------------------------------------- the Dubshift service, without calling it

dubshift = emulate._load(TARGET, 'dubshift')
SFX = Path(__file__).parent / 'data' / 'ampero2_gain.stomp.sfx'        # what the service returned for the template `gain`


class Service:
    """stands in for https://dubshift.dev; `sent` holds the sources"""

    def __init__(self, blob):
        self.blob, self.sent, self.asked = blob, [], 0

    def __call__(self, request, timeout):
        import hashlib, io
        assert request.full_url.startswith(dubshift.SERVICE) and request.get_header('User-agent') == 'vfx-sdk'
        if request.data:
            self.sent.append(request.data.decode())
            return self.answer(202, dict(id='abc', status='queued'))
        if request.full_url.endswith('.sfx'):
            return self.answer(200, self.blob)
        self.asked += 1
        mine = dict(ok=True, sha256=hashlib.sha256(self.blob).hexdigest())
        return self.answer(200, dict(id='abc', status='done', report=dict(targets=dict(stomp=mine))))

    @staticmethod
    def answer(status, body):
        import io
        out = io.BytesIO(body if isinstance(body, bytes) else json.dumps(body).encode())
        out.status = status
        return out


@pytest.fixture
def service(monkeypatch):
    out = Service(SFX.read_bytes())
    monkeypatch.setattr('urllib.request.urlopen', out)
    monkeypatch.setattr('time.sleep', lambda s: None)
    return out


@pytest.fixture
def no_compiler(monkeypatch):
    for name in ('CCES', 'SELACHE', 'SELACHE_BIN'):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr('shutil.which', lambda name, *a, _which=__import__('shutil').which, **k: None if name == 'cc21k' else _which(name, *a, **k))
    monkeypatch.setattr('glob.glob', lambda *a, **k: [])


def test_without_compilers_the_service_builds(tmp_path, service, no_compiler, capfd):
    out = built(tmp_path, 'gain')
    assert out['targets'][0]['ok'], out
    assert 'dubshift.dev' in capfd.readouterr().err                     # said before anything is sent
    source, = service.sent
    assert str(tmp_path) not in source and 'Gain' not in source         # no path, no name
    use_spec()
    import vfxfile
    manifest, raw = builds.container(out['file'], TARGET)
    record = vfxfile.parse_container(raw)['record']
    _, _, at, size, count, *entries = struct.unpack_from('<8I', record)
    assert at == pack.LINK_AT and all(0 <= e < size // 2 for e in entries) and len(set(entries)) == 3
    assert record[(32 + size + 2 * count + 3) & ~3:] == pack.describe(manifest) and 1 <= manifest['cost'] <= 100


@pytest.mark.parametrize('name', ['SELACHE', 'CCES'])
def test_a_compiler_asked_for_and_missing_sends_nothing(tmp_path, service, no_compiler, monkeypatch, name):
    monkeypatch.setenv(name, str(tmp_path / 'nothing'))
    assert not built(tmp_path, 'gain')['targets'][0]['ok'] and not service.sent


@stands
def test_cces_that_fails_sends_nothing(tmp_path, service, monkeypatch):
    stand_in(monkeypatch, tmp_path, '#!/bin/sh\nexit 1\n')
    monkeypatch.delenv('SELACHE', raising=False)
    assert not built(tmp_path, 'gain')['targets'][0]['ok'] and not service.sent


def test_a_refusal_says_why(tmp_path, service, no_compiler, monkeypatch):
    bad = dict(id='abc', status='done', report=dict(targets=dict(stomp=dict(ok=False, why='test failed')), steps=[dict(step='test', ok=False, log='not finite')]))
    monkeypatch.setattr('urllib.request.urlopen', lambda r, timeout: service.answer(200, bad))
    message = built(tmp_path, 'gain')['targets'][0]['message']
    assert 'test failed' in message and 'not finite' in message


def test_damaged_modules_are_refused():
    blob = SFX.read_bytes()
    assert dubshift.read_sfx(blob)['params'] == 4                       # the knob, and the three the SDK adds
    for bad in (blob[:-1], blob[:200] + bytes([blob[200] ^ 1]) + blob[201:], b'PNG' + blob[3:]):
        with pytest.raises(ValueError):
            dubshift.read_sfx(bad)


def test_a_module_without_the_known_guard_is_refused():
    """service_adapter.c clears the last word of the data after each call: it must be what the code of the module uses"""
    class Job:
        manifest = dict(params=[dict(name='Level', min=-24, max=12, default=-6, idx=0)])
        descriptor = dict(params=[dict(name='Level', default=-6, max=12)])
        memory = dict(buffer_bytes=0)
    module = dubshift.read_sfx(SFX.read_bytes())
    dubshift.link(pack, module, Job)
    for data in (module['data'] + bytes(4), module['data'][:-4] + b'\1\0\0\0'):
        with pytest.raises(ValueError, match='changed'):
            dubshift.link(pack, dict(module, data=data), Job)


def test_only_the_creation_loses_its_deadline():
    limit, never = struct.pack('<2H', dubshift.DEADLINE >> 16, dubshift.DEADLINE & 0xFFFF), struct.pack('<2H', 0x7FFF, 0xFFFF)

    def load(at):                       # an entry: a 48-bit instruction with the address of its function
        return struct.pack('<3H', 0x0F0C, at >> 17, at >> 1 & 0xFFFF)
    at = 0x240300
    code = b'\1\1' + limit + b'\1\1' + limit + load(at) + load(at + 6)
    module = dict(code=code, code_at=at, init=12, process=18, relocations=[(0, 2, 6), (0, 2, 9)])
    assert dubshift.patient_init(module) == code.replace(limit, never, 1)
    with pytest.raises(ValueError, match='changed'):
        dubshift.patient_init(dict(module, init=18, process=12))


def test_adapter_is_the_one_of_its_source():
    assert dubshift._adapter()['source'] == dubshift.source_sum()       # else: python src/targets/ampero2-stage/dubshift.py


@compiler
def test_adapter_compiles_to_the_same():
    assert dubshift.compiled_adapter(pack) == dubshift._adapter()


@pytest.mark.parametrize('before, after', [
    ('x = a * b / c ;', 'x = VFX_DIV ( a * b , c ) ;'),
    ('x = a - b / c / d ;', 'x = a - VFX_DIV ( VFX_DIV ( b , c ) , d ) ;'),
    ('x = 2.5f - b / s -> y [ i / 2 ] ;', 'x = 2.5f - VFX_DIV ( b , s -> y [ VFX_DIV ( i , 2 ) ] ) ;'),
    ('return - ( float ) a / f ( b ) ;', 'return VFX_DIV ( - ( float ) a , f ( b ) ) ;'),
    ('x = 1.0f / 3.0f ;', 'x = 1.0f / 3.0f ;'),
    ('s -> a [ i ] /= b + c ;', 's -> a [ i ] = VFX_DIV ( s -> a [ i ] , ( b + c ) ) ;'),
])
def test_divisions(before, after):
    assert ' '.join(dubshift.divisions(before.split())) == after


def test_a_divide_with_a_side_effect_is_refused():
    with pytest.raises(ValueError, match='/='):
        dubshift.divisions('* p ++ /= b ;'.split())
