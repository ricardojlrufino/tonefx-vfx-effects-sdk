# SPDX-License-Identifier: MIT
"""What the person listens to, and what a listing plays: the effect's own source, run on this computer at its default
knobs over a guitar clip (audio/, or a WAV of their own), written as MP3 the way fx-studio does."""
import json
import math
import os
import tempfile

from . import AUDIO, SdkError, build as builds, use_spec

RATE = 48000
TARGET = 'gp150'                                    # what the marketplace distributes today
MAX_SECONDS, TAIL_SECONDS = 30.0, 3.0               # a listing's preview; the studio asks for more with seconds=
LONGEST_SECONDS = 240.0                             # the most a preview may ask for, tail included
SPACE_CLIP, OTHER_CLIP = 'Lunar', 'Cream'           # default: delays and reverbs, and the rest


def clips():
    """{name in lower case: name as the marketplace knows it}"""
    return {f[:-5]: f[:-5].title() for f in sorted(os.listdir(AUDIO)) if f.endswith('.flac')}


def target_of(effect_dir):
    """the pedal a listing is about: gp150 when the manifest builds for it, else its first one"""
    wanted = list(builds.authoring(effect_dir).get('targets', {}))
    return TARGET if not wanted or TARGET in wanted else wanted[0]


def built(effect_dir, work, target=None):
    """the build of the effect for one pedal -> (.vfx path, resolved manifest, container)"""
    target = target or target_of(effect_dir)
    out = builds.build(effect_dir, work, [target])
    if not out['file']:
        raise SdkError('it does not build for the %s: %s' % (target, out['targets'][0]['message']))
    manifest, raw = builds.container(out['file'], target)
    return out['file'], manifest, raw


def _load(source, seconds):
    try:
        import numpy
        import soundfile
    except ImportError:
        raise SdkError('preview needs numpy and soundfile: pip install "tonefx-vfx-sdk[preview]"')
    known = clips()
    if source.lower() in known:
        name = known[source.lower()]
        path, alias, label = os.path.join(AUDIO, source.lower() + '.flac'), 'tone3000:guitar:' + name, name + ' · Guitarra (TONE3000)'
    elif os.path.isfile(source):
        label = os.path.splitext(os.path.basename(source))[0][:60]
        path, alias = source, 'own:' + label
    else:
        raise SdkError('no clip %r: one of %s, or the path of a WAV of yours' % (source, ', '.join(known)))
    x, rate = soundfile.read(path, dtype='float64', always_2d=True)
    if rate != RATE:
        raise SdkError('%s: %d Hz; the clip must be %d Hz' % (path, rate, RATE))
    x = x[:int((seconds - TAIL_SECONDS) * RATE), 0].tolist()
    return numpy, soundfile, x, {'alias': alias, 'name': label, 'seconds': round(len(x) / RATE, 3)}


def render(effect_dir, out_dir, clip=None, knobs=None, target=None, seconds=None):
    """-> {'mp3', 'info': the .json beside it}. seconds: how long the preview may be, tail included (default 30 s;
    at most LONGEST_SECONDS); the clip is cut there, so a longer clip is heard from its start up to that point"""
    seconds = MAX_SECONDS if seconds is None else float(seconds)
    if not 3.0 < seconds <= LONGEST_SECONDS:
        raise SdkError('seconds must be between %g and %g, not %g' % (TAIL_SECONDS, LONGEST_SECONDS, seconds))
    use_spec()
    import hashlib
    import vfxhost
    name = os.path.basename(os.path.abspath(effect_dir))
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        target = target or target_of(effect_dir)
        _, manifest, raw = built(effect_dir, tmp, target)
        source = builds.authoring(effect_dir)
        host = vfxhost.Host(vfxhost.build([os.path.join(effect_dir, s) for s in source['sources']], os.path.join(tmp, 'host')))
        index = {p.name.decode('latin1'): i for i, p in enumerate(host.params())}
        values = {p['name']: p['default'] for p in manifest['params']}
        for key, v in (knobs or {}).items():
            p = next((p for p in manifest['params'] if p['name'].lower() == key.lower()), None)
            if p is None or not p['min'] <= v <= p['max']:
                raise SdkError('no knob %r with the value %g (%s)' % (key, v, ', '.join(values)))
            values[p['name']] = v
        numpy, soundfile, x, di = _load(clip or (SPACE_CLIP if manifest['block'] in ('delay', 'reverb') else OTHER_CLIP), seconds)
        inst = host.instance(rate=RATE, knobs={index[k]: v for k, v in values.items()})
        if inst.status:
            raise SdkError('the effect refused to start (init returned %d)' % inst.status)
        dry, left, right = x + [0.0] * int(TAIL_SECONDS * RATE), [], []
        for at in range(0, len(dry), 64):
            y = inst.process([v for s in dry[at:at + 64] for v in (s, s)])
            left += y[0::2]
            right += y[1::2]
    if not all(map(math.isfinite, left + right)) or max(map(abs, left + right)) < 1e-3:
        raise SdkError('the preview is silent or not a number')
    channels = [left] if max(abs(a - b) for a, b in zip(left, right)) <= 1e-4 else [left, right]
    os.makedirs(out_dir, exist_ok=True)
    mp3 = os.path.join(out_dir, name + '.mp3')
    soundfile.write(mp3, numpy.clip(numpy.array(channels, dtype=numpy.float32).T, -1.0, 1.0), RATE, format='MP3',
                    subtype='MPEG_LAYER_III', compression_level=0.3, bitrate_mode='VARIABLE')
    info = {'sha256': hashlib.sha256(raw).hexdigest(), 'target': target, 'di': di,
            'preview': {'file': 'preview.mp3', 'format': 'mp3', 'channels': len(channels), 'rate': RATE,
                        'seconds': round(len(left) / RATE, 3), 'knobs': {k: round(v, 4) for k, v in values.items()}},
            'bufferBytes': host.d.buffer_size}
    with open(os.path.join(out_dir, name + '.json'), 'w', encoding='utf-8') as f:
        json.dump(info, f, indent=2)
    return {'mp3': mp3, 'info': info}
