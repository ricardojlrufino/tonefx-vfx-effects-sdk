# SPDX-License-Identifier: MIT
"""The version and the changelog agree, so a release can be made from them (RELEASING.md)."""
import importlib.util
import os

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_spec = importlib.util.spec_from_file_location('release_notes', os.path.join(ROOT, 'tools', 'release_notes.py'))
release = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(release)


def test_the_current_version_has_notes():
    package, module = release.versions()
    assert package == module
    text = release.notes(package)
    assert '## [' not in text and '](docs/' not in text


def test_a_version_that_is_not_ready_is_refused():
    with pytest.raises(ValueError):
        release.notes('99.0.0')
