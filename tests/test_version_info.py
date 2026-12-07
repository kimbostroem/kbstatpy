#!/usr/bin/env python3
"""Tests for kbstatpy.version, kbstatpy.info(), and that reports keep the true version.

`kbstatpy.version` and `kbstatpy.__version__` are plain names that user code can
assign to. Summary.txt states the version that ran, so it must not follow such
an assignment: it reads a private copy taken at import. info() prints the
version and what it runs on, and says when update() has installed a newer
version that the session has not loaded yet.

Needs R + glmmTMB/emmeans.

Run:  python3 tests/test_version_info.py
"""
import io
import os
import re
import shutil
import sys
import warnings
from contextlib import redirect_stdout

import matplotlib
matplotlib.use('Agg')

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import kbstatpy                                    # noqa: E402
from kbstatpy.kbstat import Kbstat                 # noqa: E402
from kbstatpy.options import KbstatOptions         # noqa: E402

OUT = '/tmp/kbstatpy_version_info'
SOURCE = re.search(r'^__version__\s*=\s*"([^"]+)"',
                   open(os.path.join(ROOT, 'kbstatpy', '__init__.py')).read(), re.M).group(1)


def _summary():
    if os.path.isdir(OUT):
        shutil.rmtree(OUT)
    os.makedirs(OUT)
    rng = np.random.default_rng(1)
    csv = os.path.join(OUT, 'toy.csv')
    pd.DataFrame({'grp': np.repeat(['A', 'B'], 10), 'y': rng.normal(size=20)}).to_csv(csv, index=False)
    o = KbstatOptions()
    o.in_file, o.out_dir, o.figure_display, o.y, o.x = csv, OUT, 'save_only', 'y', 'grp'
    k = Kbstat(o)
    with warnings.catch_warnings():
        warnings.simplefilter('ignore')
        k.run()
    return k.output.results[0].summary


def _info():
    out = io.StringIO()
    with redirect_stdout(out):
        kbstatpy.info()
    return out.getvalue()


def test_version_is_the_running_version():
    assert kbstatpy.version == kbstatpy.__version__ == SOURCE, (kbstatpy.version, SOURCE)


def test_reports_ignore_an_overwritten_version():
    saved = kbstatpy.version, kbstatpy.__version__
    try:
        kbstatpy.version = kbstatpy.__version__ = '9.9.9'
        s = _summary()
    finally:
        kbstatpy.version, kbstatpy.__version__ = saved
    assert '9.9.9' not in s, s[:600]
    assert f'kbstatpy {SOURCE} — Analysis Summary' in s, s[:300]
    assert re.search(rf'^  Software\s+: kbstatpy {re.escape(SOURCE)} \(released ', s, re.M), s[:900]


def test_info_names_version_install_and_r():
    out = _info()
    assert out.startswith(f'kbstatpy {SOURCE} (released {kbstatpy.__release_date__})'), out
    for label in ('Installed as', 'Python', 'R and packages', 'R home', 'Platform'):
        assert re.search(rf'^  {label}\s+: \S', out, re.M), (label, out)
    assert 'glmmTMB' in out and 'not loaded yet' not in out, out


def test_info_says_when_a_newer_version_waits_for_a_restart():
    import kbstatpy._update as upd
    saved = upd._read_version
    upd._read_version = lambda pkg_dir: '99.0.0'
    try:
        out = _info()
    finally:
        upd._read_version = saved
    assert 'Installed      : 99.0.0, not loaded yet: restart the kernel' in out, out


if __name__ == '__main__':
    failures = 0
    for name, fn in sorted(globals().items()):
        if name.startswith('test_') and callable(fn):
            try:
                fn()
                print(f'PASS  {name}')
            except AssertionError as e:
                failures += 1
                print(f'FAIL  {name}\n      {e}')
            except Exception as e:                      # noqa: BLE001
                failures += 1
                print(f'ERROR {name}\n      {type(e).__name__}: {e}')
    if failures:
        print(f'\n{failures} test(s) FAILED')
        sys.exit(1)
    print('\nall tests passed')
