#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Print the release notes of a version, its section of CHANGELOG.md, and refuse a version that is not ready.

    python tools/release_notes.py 0.2.0 > notes.md
"""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LINKS = 'https://github.com/tonefx-hub/tonefx-vfx-effects-sdk/blob/v%s/'


def _read(*path):
    with open(os.path.join(ROOT, *path), encoding='utf-8') as f:
        return f.read()


def versions():
    """the version as pyproject.toml and as the package say it"""
    return (re.search(r'^version = "(.+)"$', _read('pyproject.toml'), re.M)[1],
            re.search(r"^__version__ = '(.+)'$", _read('src', '__init__.py'), re.M)[1])


def notes(version):
    if versions() != (version, version):
        raise ValueError('pyproject.toml and src/__init__.py say %s and %s, not %s' % (*versions(), version))
    found = re.search(r'^## \[%s\] - \d{4}-\d\d-\d\d\n(.*?)(?=^## |^\[|\Z)' % re.escape(version), _read('CHANGELOG.md'), re.M | re.S)
    if not found or not found[1].strip():
        raise ValueError('CHANGELOG.md has no dated section with text for %s' % version)
    # a link to a file of the repository does not work from the release page
    return re.sub(r'\]\((?!https?://|#)', '](' + LINKS % version, found[1]).strip() + '\n'


if __name__ == '__main__':
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    try:
        sys.stdout.write(notes(sys.argv[1]))
    except ValueError as e:
        sys.exit(str(e))
