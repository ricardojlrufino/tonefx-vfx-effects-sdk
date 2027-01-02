# SPDX-License-Identifier: MIT
"""VFX_RATE(): a constant in every pedal's build, the rate given to init on this computer."""
import json
import os

import pytest

from tonefx_vfx import build as builds, test as emulate, workspace

SOURCE = '''#include "vfx_effect.h"
#include "vfx_math.h"
#define RATE(r) %s
static const struct vfx_param params[] = {{ .name = "Mix", .max = 100.0f, .step = 1.0f, .def = 50.0f, .unit = VFX_PERCENT }};
struct state { float rate, mix, low[2]; };
static int init(void *state, void *buffer, const struct vfx_env *env, const float *knobs)
{
    struct state *s = state;
    s->rate = env->rate;
    s->mix = s->low[0] = s->low[1] = 0.0f;
    return 0;
}
static void process(void *state, const struct vfx_io *io)
{
    struct state *s = state;
    const float c = vfx_pole(0.2f, RATE(s->rate));
    const float mix = io->enabled ? io->knobs[0] * 0.01f : 0.0f, step = (mix - s->mix) / (float)io->frames;
    for (uint32_t i = 0; i < io->frames; i++) {
        s->mix += step;
        for (int k = 0; k < 2; k++) {
            float x = io->io[2 * i + k];
            s->low[k] = x + (s->low[k] - x) * c;
            io->io[2 * i + k] = x + s->mix * (s->low[k] - x);
        }
    }
    s->mix = mix;
}
VFX_EFFECT = { VFX_HEADER, .name = "Rate", .category = "Test", .block = VFX_MOD, .params = params, .nparams = 1,
    .state_size = sizeof(struct state), .init = init, .process = process };
'''


@pytest.fixture(scope='module')
def built(tmp_path_factory):
    """{'constant': (folder, {target: bytes of the record}), 'given': ...}"""
    root = str(tmp_path_factory.mktemp('rate'))
    workspace.init(root)
    work, out = workspace.Workspace.find(root), {}
    for name, rate in (('constant', 'VFX_RATE(r)'), ('given', '(r)')):
        folder = workspace.new(work, name)
        with open(os.path.join(folder, 'effect.c'), 'w', encoding='utf-8') as f:
            f.write(SOURCE % rate)
        path = os.path.join(folder, 'manifest.json')
        with open(path, encoding='utf-8') as f:
            manifest = json.load(f)
        manifest.update(id='0x7F0A0B0C', targets={t: {} for t in builds.targets()})
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(manifest, f)
        made = builds.build(folder, work.dist)                  # with the conformance check, at both rates
        assert made['file'] and all(t['ok'] for t in made['targets']), made
        out[name] = folder, {t: len(builds.container(made['file'], t)[1]) for t in builds.targets()}
    return out


def test_every_target_computes_it_in_the_compiler(built):
    constant, given = built['constant'][1], built['given'][1]
    assert constant and {t for t in constant if constant[t] >= given[t]} == set(), (constant, given)


def test_pedals_sound_as_this_computer(built):
    result = emulate.test(built['constant'][0])
    assert result['ok'], result
