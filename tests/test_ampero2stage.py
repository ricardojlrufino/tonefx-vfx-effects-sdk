# SPDX-License-Identifier: MIT
"""The ampero2stage target without its compiler: the profile, the packer's checks and record, and the clear failure
when CrossCore Embedded Studio is not installed. Nothing here runs SHARC code."""
import importlib.util
import json
import os
import struct

import pytest

from tonefx_vfx import TARGETS, build as builds, workspace

HERE = os.path.join(TARGETS, 'ampero2stage')


def _pack():
    builds.builder()                                    # makes the specification's tools (vfxhost) importable
    spec = importlib.util.spec_from_file_location('ampero2stage_pack', os.path.join(HERE, 'pack.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _profile():
    with open(os.path.join(HERE, 'target.json'), encoding='utf-8') as f:
        return json.load(f)


def elf(defined=(), undefined=()):
    """a minimal ELF32 relocatable object with only a symbol table"""
    strtab = bytearray(b'\0')
    syms = [bytes(16)]
    for names, shndx in ((defined, 3), (undefined, 0)):
        for n in names:
            syms.append(struct.pack('<IIIBBH', len(strtab), 0, 0, 0x10, 0, shndx))
            strtab += n.encode() + b'\0'
    symtab = b''.join(syms)
    shoff = 52 + len(strtab) + len(symtab)
    head = (b'\x7fELF\x01\x01\x01' + bytes(9)
            + struct.pack('<HHIIIIIHHHHHH', 1, 0, 1, 0, 0, shoff, 0, 52, 0, 0, 40, 4, 1))
    sections = [bytes(40),
                struct.pack('<10I', 0, 3, 0, 0, 52, len(strtab), 0, 0, 1, 0),
                struct.pack('<10I', 0, 2, 0, 0, 52 + len(strtab), len(symtab), 1, 1, 4, 16),
                struct.pack('<10I', 0, 1, 6, 0, 0, 0, 0, 0, 4, 0)]
    return head + bytes(strtab) + symtab + b''.join(sections)


MANIFEST = {'id': '0x7F001234', 'name': 'Test', 'category': 'Drive',
            'params': [{'name': 'Drive', 'idx': 0, 'min': 0, 'max': 100, 'step': 1, 'default': 50, 'unit': 'percent'},
                       {'name': 'Mode', 'idx': 1, 'min': 0, 'max': 1, 'step': 1, 'default': 0,
                        'options': ['Soft', 'Hard']}]}


def test_profile_is_a_target_of_the_specification():
    p = _profile()
    with open(os.path.join(TARGETS, '..', 'spec', 'schema', 'target.schema.json'), encoding='utf-8') as f:
        schema = json.load(f)
    assert set(schema['required']) <= set(p) and p['id'] == 'ampero2stage'
    assert set(p['blocks']) <= set(schema['properties']['blocks']['propertyNames']['enum'])
    assert p['audio']['rate'] in (44100, 48000) and p['params']['max'] <= 15
    assert all(v == 'none' for f in p['firmware'] for v in f['proof'].values())     # no claim without proof


def test_no_compiler_is_a_clear_failure(tmp_path):
    with pytest.raises(ValueError, match='CrossCore'):
        _pack().compiler(_profile(), {'PATH': str(tmp_path)})


def test_compiler_from_cces_root(tmp_path):
    exe = tmp_path / ('cc21k.exe' if os.name == 'nt' else 'cc21k')
    exe.write_bytes(b'')
    assert _pack().compiler(_profile(), {'CCES_ROOT': str(tmp_path), 'PATH': ''}) == str(exe)


def test_record_layout():
    pack = _pack()
    objects = [elf(['_Init', '_Process'], ['_vfx_plugin']), elf(['_vfx_plugin'])]
    rec = pack.pack(objects, MANIFEST)
    assert rec[:4] == b'AMPX'
    version, count, meta = struct.unpack_from('<HHI', rec, 4)
    assert (version, count) == (1, 2)
    at = 12
    for o in objects:
        size, = struct.unpack_from('<I', rec, at)
        assert rec[at + 4:at + 4 + size] == o
        at += 4 + size + (-size % 4)
    assert at == meta
    ident, knobs = struct.unpack_from('<IB', rec, meta)
    assert (ident, knobs) == (0x7F001234, 2)
    kinds = [struct.unpack_from('<HBB', rec, meta + 12 + 24 * i)[2] for i in range(2)]
    assert kinds == [pack.KIND_NUMBER, pack.KIND_OPTIONS]
    assert b'Soft\0Hard\0\0' in rec


def test_a_call_outside_the_module_is_refused():
    pack = _pack()
    with pytest.raises(ValueError, match='___float_divide'):
        pack.pack([elf(['_Init', '_Process'], ['___float_divide'])], MANIFEST)
    with pytest.raises(ValueError, match='no Process'):
        pack.pack([elf(['_Init'])], MANIFEST)


def test_build_reports_the_missing_compiler(tmp_path_factory, monkeypatch):
    for v in ('CCES_ROOT', 'CCES_CC21K'):
        monkeypatch.delenv(v, raising=False)
    try:
        _pack().compiler(_profile())
        pytest.skip('CCES is installed here')
    except ValueError:
        pass
    root = tmp_path_factory.mktemp('ws')
    workspace.init(str(root))
    work = workspace.Workspace.find(str(root))
    folder = workspace.new(work, 'fx-gain', 'gain')
    path = os.path.join(folder, 'manifest.json')
    with open(path, encoding='utf-8') as f:
        m = json.load(f)
    m['targets']['ampero2stage'] = {}
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(m, f)
    out = builds.build(folder, work.dist, ['ampero2stage'])
    (only,) = out['targets']
    assert not only['ok'] and 'CrossCore' in only['message'] and out['file'] is None
