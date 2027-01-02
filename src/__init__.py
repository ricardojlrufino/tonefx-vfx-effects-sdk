# SPDX-License-Identifier: MIT
"""ToneFX VFX Effects SDK: write a guitar effect once, build it for several pedals, publish it."""
import os
import sys

__version__ = '0.2.0'

ROOT = os.path.dirname(os.path.abspath(__file__))
SPEC = os.path.join(ROOT, 'spec')                  # the pinned copy of vfx-guitar-plugin-spec (SPEC_VERSION)
SPEC_TOOLS = os.path.join(SPEC, 'tools')
TARGETS = os.path.join(ROOT, 'targets')
TEMPLATES = os.path.join(ROOT, 'templates')
AUDIO = os.path.join(ROOT, 'audio')


class SdkError(Exception):
    """something the person can fix; the message says what"""


def zig():
    """the Zig 0.14 compiler: $ZIG, else the one of the `ziglang` package, else `zig` on PATH"""
    path = os.environ.get('ZIG')
    if not path:
        try:
            import ziglang
            path = os.path.join(os.path.dirname(ziglang.__file__), 'zig.exe' if os.name == 'nt' else 'zig')
        except ImportError:
            import shutil
            path = shutil.which('zig')
    if not path or not os.path.exists(path):
        raise SdkError('Zig 0.14 not found: pip install "ziglang==0.14.*", or set $ZIG')
    return path


def use_spec():
    """make the tools of the specification importable and point them at the compiler"""
    if SPEC_TOOLS not in sys.path:
        sys.path.insert(0, SPEC_TOOLS)
    os.environ['ZIG'] = zig()
