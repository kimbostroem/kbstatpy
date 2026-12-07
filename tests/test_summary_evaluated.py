#!/usr/bin/env python3
"""Tests for the `Evaluated` line in Summary.txt: the date and time the script
ran, under MODEL INFORMATION, the same for every dependent variable of a run.

Needs R + glmmTMB/emmeans.

Run:  python3 tests/test_summary_evaluated.py
"""
import datetime
import os
import re
import shutil
import sys
import warnings

import matplotlib
matplotlib.use('Agg')

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from kbstatpy.kbstat import Kbstat                 # noqa: E402
from kbstatpy.options import KbstatOptions         # noqa: E402

OUT = '/tmp/kbstatpy_summary_evaluated'
STAMP = re.compile(r'^  Evaluated {14}: (\d{4}-\d\d-\d\d \d\d:\d\d)$', re.M)


def run(**kw):
    if os.path.isdir(OUT):
        shutil.rmtree(OUT)
    os.makedirs(OUT)
    rng = np.random.default_rng(1)
    d = pd.DataFrame({'grp': np.repeat(['A', 'B', 'C'], 10),
                      'y1': rng.normal(size=30), 'y2': rng.normal(size=30),
                      'y3': rng.gamma(4, size=30)})
    csv = os.path.join(OUT, 'toy.csv')
    d.to_csv(csv, index=False)
    o = KbstatOptions()
    o.in_file, o.out_dir, o.figure_display = csv, OUT, 'save_only'
    o.y, o.x = 'y1', 'grp'
    for k, v in kw.items():
        setattr(o, k, v)
    k = Kbstat(o)
    with warnings.catch_warnings():
        warnings.simplefilter('ignore')
        k.run()
    return k


def test_evaluated_line_follows_software():
    before = datetime.datetime.now().replace(second=0, microsecond=0)
    s = run().output.results[0].summary
    m = STAMP.search(s)
    assert m, s[:800]
    when = datetime.datetime.strptime(m.group(1), '%Y-%m-%d %H:%M')
    assert before <= when <= datetime.datetime.now(), (before, when)
    assert s.index('  Software') < m.start() < s.index('  Number of observations')


def test_every_y_shows_the_same_moment():
    k = run(y='y1, y2')
    stamps = {STAMP.search(r.summary).group(1) for r in k.output.results}
    assert len(k.output.results) == 2 and len(stamps) == 1, stamps


def line(summary, label):
    m = re.search(rf'^  {re.escape(label)} *: (.*)$', summary, re.M)
    return m.group(1) if m else None


def test_provenance_lines():
    s = run(constraints='y1 > -1', dispersion='grp', distribution='gamma',
            y='y3').output.results[0].summary
    csv = os.path.join(OUT, 'toy.csv')
    changed = datetime.datetime.fromtimestamp(os.path.getmtime(csv)).strftime('%Y-%m-%d %H:%M')
    assert line(s, 'Input file') == f'toy.csv (changed {changed})', line(s, 'Input file')
    from kbstatpy import __version__, __release_date__
    assert line(s, 'Software') == f'kbstatpy {__version__} (released {__release_date__})', line(s, 'Software')
    assert re.fullmatch(r'y1 > -1 \(\d+ of 30 rows excluded\)', line(s, 'Constraints') or ''), s[:1200]
    assert line(s, 'Dispersion formula') == '~ grp', s[:1500]
    assert re.match(r'R \d+\.\d+\.\d+; glmmTMB [\d.-]+, emmeans [\d.-]+, lme4 [\d.-]+(, ordinal [\d.-]+)?$',
                    line(s, 'R and packages') or ''), line(s, 'R and packages')
    assert line(s, 'Script') == 'test_summary_evaluated.py', line(s, 'Script')
    order = [s.index(f'  {k}') for k in ('Software', 'R and packages', 'Evaluated', 'Script',
                                         'Input file', 'Constraints', 'Number of observations')]
    assert order == sorted(order), order


def test_no_dispersion_or_constraints_lines_by_default():
    s = run().output.results[0].summary
    assert line(s, 'Constraints') is None and line(s, 'Dispersion formula') is None, s[:1200]


def test_multi_file_change_span():
    run()                                           # fresh OUT
    rng = np.random.default_rng(2)
    folder = os.path.join(OUT, 'files')
    os.makedirs(folder)
    for i, stamp in enumerate(('2026-01-02 03:04', '2026-05-06 07:08')):
        p = os.path.join(folder, f'part{i}.csv')
        pd.DataFrame({'grp': np.repeat(['A', 'B'], 8),
                      'y1': rng.normal(size=16)}).to_csv(p, index=False)
        t = datetime.datetime.strptime(stamp, '%Y-%m-%d %H:%M').timestamp()
        os.utime(p, (t, t))
    o = KbstatOptions()
    o.in_file, o.out_dir, o.figure_display = folder, os.path.join(OUT, 'res'), 'save_only'
    o.y, o.x = 'y1', 'grp'
    k = Kbstat(o)
    with warnings.catch_warnings():
        warnings.simplefilter('ignore')
        k.run()
    s = k.output.results[0].summary
    assert line(s, 'Input files changed') == '2026-01-02 03:04 to 2026-05-06 07:08', s[:1200]
    assert line(s, 'Input file') is None


def test_constraints_count_empty_rows_apart():
    run()                                           # fresh OUT
    rng = np.random.default_rng(3)
    d = pd.DataFrame({'grp': np.repeat(['A', 'B', 'C'], 10), 'y1': rng.normal(size=30)})
    d.loc[[0, 11, 22], 'y1'] = np.nan               # 3 empty cells
    d.loc[5, 'y1'] = 50.0                           # 1 outlier
    csv = os.path.join(OUT, 'gaps.csv')
    d.to_csv(csv, index=False)
    o = KbstatOptions()
    o.in_file, o.out_dir, o.figure_display = csv, os.path.join(OUT, 'gaps'), 'save_only'
    o.y, o.x, o.constraints = 'y1', 'grp', 'y1 < 10'
    k = Kbstat(o)
    with warnings.catch_warnings():
        warnings.simplefilter('ignore')
        k.run()
    s = k.output.results[0].summary
    assert line(s, 'Constraints') == 'y1 < 10 (1 of 27 rows excluded; 3 more with no value for y1)', \
        line(s, 'Constraints')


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
