# SPDX-License-Identifier: MIT
"""The packer of the vfx-x86_64 target: record(job) -> the record of the effect, ABI 1.

The record is that of vfx-arm64 (see ../vfx-arm64/pack.py), with an x86-64 image: its only relocations are R_X86_64_RELATIVE.
The image follows the System V calling convention and uses no red zone, so one record runs on Linux and on Windows (the
loader calls it with that convention).
"""
import importlib.util
import os

_spec = importlib.util.spec_from_file_location(
    'vfx_record64', os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'vfx-arm64', 'pack.py'))
_base = importlib.util.module_from_spec(_spec)            # a module of its own: what is changed here stays here
_spec.loader.exec_module(_base)
_base.R_RELATIVE = 8                                      # R_X86_64_RELATIVE

record, parse, metadata, link, read_elf = _base.record, _base.parse, _base.metadata, _base.link, _base.read_elf
