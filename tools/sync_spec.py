#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Refresh src/spec/ from a checkout of vfx-guitar-plugin-spec and record the commit in SPEC_VERSION.

    python tools/sync_spec.py ../vfx-guitar-plugin-spec

The copy is never edited here: a change to the contract goes to the specification first. After syncing, run the tests,
and check that effects already published still build to the same binaries.
"""
import os
import shutil
import subprocess
import sys

DEST = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'src', 'spec')
FOLDERS = ('include', 'runtime', 'schema', 'tools', 'targets/host', 'examples/portable', 'tests')


def main(source):
    dirty = subprocess.run(['git', '-C', source, 'status', '--porcelain'], capture_output=True, text=True, check=True).stdout
    if dirty.strip():
        sys.exit('the specification checkout has uncommitted changes')
    commit = subprocess.run(['git', '-C', source, 'rev-parse', 'HEAD'], capture_output=True, text=True, check=True).stdout
    for folder in FOLDERS:
        shutil.rmtree(os.path.join(DEST, folder), ignore_errors=True)
        shutil.copytree(os.path.join(source, folder), os.path.join(DEST, folder), ignore=shutil.ignore_patterns('__pycache__', 'test_neutral.py'))    # that one is about the specification's own texts
    shutil.copy(os.path.join(source, 'LICENSE'), os.path.join(DEST, 'LICENSE'))
    with open(os.path.join(DEST, 'SPEC_VERSION'), 'w') as f:
        f.write(commit)
    print('src/spec is now', commit.strip())


if __name__ == '__main__':
    main(sys.argv[1]) if len(sys.argv) == 2 else sys.exit(__doc__)
