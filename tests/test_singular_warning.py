#!/usr/bin/env python3
"""Tests for the singular-fit warning (SINGULAR FIT in Summary.txt).

A model such as y ~ type + (1|subject) + (1|subject:type) on repeated trials
per cell becomes singular when the subject:type variance is estimated as 0.
lme4 says so only in an R message, and Summary.txt showed nothing but a 0 in
VARIANCE COMPONENTS, so the fit went unnoticed. The fixed-effect DF2 then
depend on the df method: Satterthwaite falls back to the model without the
term (trials counted as independent units, DF2 near the number of rows, p far
too small), Kenward-Roger keeps the design's df. The guarded failure modes:
no warning on a singular fit; a warning on a regular one; a warning that
does not name the zero term, does not give DF2 with its method, or does not
recommend averaging over the cells.

Needs R + lme4 (+ pbkrtest for Kenward-Roger).

Run:  python3 tests/test_singular_warning.py
"""
import os
import shutil
import sys
import warnings

import matplotlib
matplotlib.use('Agg')

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from kbstatpy.kbstat import Kbstat                 # noqa: E402
from kbstatpy.options import KbstatOptions         # noqa: E402

OUT = '/tmp/kbstatpy_singular_warning'


def jumps(cell_sd, seed=3, n=16):
    """n subjects x 2 types x 3 trials; cell_sd is the subject:type SD."""
    rng = np.random.default_rng(seed)
    rows = []
    for s in range(n):
        lvl = rng.normal(35, 5)
        for t, eff in (('CMJ', 3.0), ('SJ', 0.0)):
            cell = rng.normal(0, cell_sd) if cell_sd else 0.0
            for k in range(3):
                rows.append(dict(subject=f's{s}', type=t, trial=k + 1,
                                 jump_cm=lvl + eff + cell + rng.normal(0, 2)))
    return pd.DataFrame(rows)


def run(data, df_method='auto'):
    if os.path.isdir(OUT):
        shutil.rmtree(OUT)
    os.makedirs(OUT)
    csv = os.path.join(OUT, 'jump.csv')
    data.to_csv(csv, index=False)
    o = KbstatOptions()
    o.in_file, o.out_dir, o.figure_display = csv, OUT, 'save_only'
    o.save_script = False
    o.formula = 'jump_cm ~ type + (1|subject) + (1|subject:type)'
    o.df_method = df_method
    k = Kbstat(o)
    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter('always')
        k.run()
    return k, [str(x.message) for x in w]


def test_singular_fit_is_reported():
    k, msgs = run(jumps(cell_sd=0))
    assert k._singular_info, 'singular fit not detected'
    assert any('Singular fit' in m for m in msgs), msgs
    s = k._summary_text()
    assert 'WARNING: SINGULAR FIT' in s, s
    sec = ' '.join(s[s.index('WARNING: SINGULAR FIT'):s.index('\nVARIANCE COMPONENTS\n')].split())
    assert 'subject:type' in sec, sec
    assert 'DF2 =' in sec and 'df method:' in sec, sec
    assert 'average the repeated' in sec, sec


def test_satterthwaite_df_shown_are_the_inflated_ones():
    # The warning must show the DF2 actually used, so the reader sees the
    # fallback: with Satterthwaite they are far above subjects - 1.
    k, _ = run(jumps(cell_sd=0), df_method='satterthwaite')
    info = k._singular_info
    assert info and info['method'] == 'Satterthwaite', info
    df2 = dict(info['df2'])['type']
    assert df2 > 40, df2


def test_regular_fit_has_no_warning():
    k, msgs = run(jumps(cell_sd=3))
    assert not k._singular_info, k._singular_info
    assert not any('Singular fit' in m for m in msgs), msgs
    assert 'SINGULAR FIT' not in k._summary_text()


def _cell_text(k):
    s = k._summary_text()
    i = s.index('\nVARIANCE COMPONENTS\n')
    return ' '.join(s[i:s.index('POST-HOC', i)].split())


def test_cell_icc_zero_says_average():
    k, _ = run(jumps(cell_sd=0))
    sec = _cell_text(k)
    assert 'Cell ICC (subject:type) : 0.000' in sec, sec
    assert 'cannot be estimated' in sec and 'Average per subject and type' in sec, sec


def test_cell_icc_positive_says_raw_values_justified():
    k, _ = run(jumps(cell_sd=3))
    sec = _cell_text(k)
    icc = float(sec.split('Cell ICC (subject:type) : ')[1].split()[0])
    assert icc > 0.3, sec
    assert 'are justified' in sec and 'same test as the cell means' in sec, sec


if __name__ == '__main__':
    failures = 0
    for name, fn in sorted(globals().items()):
        if name.startswith('test_') and callable(fn):
            try:
                fn()
                print(f'PASS  {name}')
            except AssertionError as e:
                failures += 1
                print(f'FAIL  {name}\n      {str(e)[:600]}')
            except Exception as e:                      # noqa: BLE001
                failures += 1
                print(f'ERROR {name}\n      {type(e).__name__}: {e}')
    if failures:
        print(f'\n{failures} test(s) FAILED')
        sys.exit(1)
    print('\nall tests passed')
