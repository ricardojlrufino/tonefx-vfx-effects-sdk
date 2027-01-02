# SPDX-License-Identifier: MIT
"""Effect folders -> .vfx files, with the builder of the specification and the targets of this SDK."""
import importlib.util
import json
import os
import subprocess
import sys

from . import SPEC_TOOLS, TARGETS, SdkError, use_spec


def builder():
    """spec/tools/build.py, under a name that does not clash with this module"""
    use_spec()
    name = 'vfx_spec_build'
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, os.path.join(SPEC_TOOLS, 'build.py'))
        sys.modules[name] = module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    return sys.modules[name]


def targets():
    """{id: profile} of the pedals this SDK builds for"""
    out = {}
    for name in sorted(os.listdir(TARGETS)):
        path = os.path.join(TARGETS, name, 'target.json')
        if os.path.isfile(path):
            with open(path, encoding='utf-8') as f:
                out[name] = json.load(f)
    return out


def compilers():
    """[(name, found, detail)] of the compilers that only some targets use"""
    spec = importlib.util.spec_from_file_location('vfx_ampero2_pack', os.path.join(TARGETS, 'ampero2-stage', 'pack.py'))
    pack = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pack)
    out = []
    for kind, use in ((pack.Cces, 'optional, smaller code'), (pack.Selache, 'without CCES, and to measure the cost')):
        try:
            out.append((kind.name, True, 'ampero2-stage: ' + kind().root))
        except ValueError as e:
            out.append((kind.name, False, 'ampero2-stage (%s): %s' % (use, e)))
    if not any(found for _, found, _ in out):
        out.append(('Dubshift service', True, 'ampero2-stage: used without CCES and selache; it SENDS the source to dubshift.dev'))
    return out


def authoring(effect_dir):
    path = os.path.join(effect_dir, 'manifest.json')
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    except FileNotFoundError:
        raise SdkError('%s is not an effect folder: no manifest.json' % effect_dir)
    except ValueError as e:
        raise SdkError('%s: %s' % (path, e))


def prebuild(workspace):
    """the workspace's own preparation step (vfx-sdk.json, "prebuild"): a Python script, run before building"""
    if workspace and workspace.prebuild:
        r = subprocess.run([sys.executable, workspace.prebuild], cwd=workspace.root, capture_output=True, text=True)
        if r.returncode:
            raise SdkError('prebuild failed:\n' + r.stdout + r.stderr)


def build(effect_dir, out, only=None, check=True, work=None):
    """-> {'effect', 'file' (None when no target worked), 'targets': [{'target', 'ok', 'message'}]}"""
    spec = builder()
    wanted = only or list(authoring(effect_dir).get('targets', {}))
    unknown = [t for t in wanted if t not in targets()]
    if unknown:
        raise SdkError('unknown target: %s (this SDK has %s)' % (', '.join(unknown), ', '.join(targets())))
    try:
        path, report = spec.build(effect_dir, TARGETS, out, only, check, work)
    except (spec.BadFile, RuntimeError, ValueError, OSError, KeyError) as e:
        raise SdkError('%s: %s' % (os.path.basename(effect_dir), e))
    return {'effect': os.path.basename(os.path.abspath(effect_dir)), 'file': path,
            'targets': [{'target': t, 'ok': ok, 'message': m} for t, ok, m in report]}


def left_out(report):
    """the targets of this SDK a build() of the whole manifest did not make -> [{'target', 'why'}]"""
    tried = {t['target']: t for t in report['targets']}
    return [{'target': t, 'why': tried[t]['message'] if t in tried else 'not in "targets" of manifest.json'}
            for t in targets() if not (t in tried and tried[t]['ok'])]


def container(vfx_path, target):
    """(manifest, container bytes) of one target of a .vfx file"""
    use_spec()
    import vfxfile
    with open(vfx_path, 'rb') as f:
        doc = vfxfile.load(f.read())
    return vfxfile.select(doc, target, targets()[target]['abi'])
