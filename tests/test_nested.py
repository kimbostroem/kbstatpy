#!/usr/bin/env python3
"""Tests for `options.nested`, a factor nested in the grouping factor of `id`.

Several trials per subject and condition need a random intercept per
subject-condition cell, (1 | subject/condition); with (1 | subject) alone the
condition is tested against the trial-to-trial scatter, the denominator df
grow with the number of trials, and the p-values come out too small. The
guarded failure modes: that design was reachable only through a slash in
options.id, which MATLAB kbstat users (options.trial, alias nested) did not
find; nested must mean exactly id = 'subject/condition' (same fit), be read
back from either spelling of a formula, refuse a second, different nesting
instead of picking one, and -- the trap the name invites -- stop with an
explanation when each cell has a single row, where the nested intercept IS
the residual. lme4 refused that with a bare R error ("number of levels of
each grouping factor must be < number of observations"), and glmmTMB fitted
it for gamma without a word, the term competing with the dispersion.

Needs R + lme4 + glmmTMB.

Run:  python3 tests/test_nested.py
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

from kbstatpy.kbstat import Kbstat, UnidentifiableRandomEffects   # noqa: E402
from kbstatpy.options import KbstatOptions                         # noqa: E402

OUT = '/tmp/kbstatpy_nested'
SLEEP = os.path.join(ROOT, 'demos', 'data', 'sleepstudy.csv')


def run(data=None, **kw):
    if os.path.isdir(OUT):
        shutil.rmtree(OUT)
    os.makedirs(OUT)
    csv = os.path.join(OUT, 'data.csv')
    (pd.read_csv(SLEEP) if data is None else data).to_csv(csv, index=False)
    o = KbstatOptions()
    o.x_within = 'none'   # this test is about the (1 | id) structure of before 3.0
    o.in_file, o.out_dir, o.figure_display = csv, OUT, 'save_only'
    o.save_script = False
    o.y, o.x, o.id = 'Reaction', 'Period', 'Subject'
    for k, v in kw.items():
        setattr(o, k, v)
    k = Kbstat(o)
    with warnings.catch_warnings():
        warnings.simplefilter('ignore')
        k.run()
    return k


def anova_row(k, term='Period'):
    at = k.anova_table
    at = at.to_pandas() if hasattr(at, 'to_pandas') else at
    return at[at['Term'] == term].iloc[0]


def test_nested_is_id_with_a_slash():
    a, b = run(nested='Period'), run(id='Subject/Period')
    assert '(1 | Subject/Period)' in a.output.results[0].formula, a.output.results[0].formula
    assert a.options.id == 'Subject/Period' and b.options.nested == 'Period'
    assert np.isclose(anova_row(a)['p'], anova_row(b)['p'], rtol=1e-10)


def test_nesting_tests_against_subjects_not_trials():
    """Five days per period and subject: without the cell intercept the
    period effect has the df of 180 rows, with it those of 18 subjects."""
    plain, nested = anova_row(run()), anova_row(run(nested='Period'))
    assert plain['DF2'] > 100, plain['DF2']
    assert nested['DF2'] < 25, nested['DF2']
    assert nested['p'] > plain['p'], (nested['p'], plain['p'])


def test_read_back_from_both_formula_spellings():
    for f in ('Reaction ~ Period + (1 | Subject/Period)',
              'Reaction ~ Period + (1 | Subject) + (1 | Subject:Period)'):
        k = run(x='', id='', formula=f)
        assert k.options.nested == 'Period', (f, k.options.nested)


def test_conflicts_and_misuse_are_errors():
    cases = ((dict(id='Subject/Days', nested='Period'), 'one place only'),
             (dict(id='', nested='Period'), 'options.id'),
             (dict(x='', id='', nested='Period',
                   formula='Reaction ~ Period + (1 | Subject)'), 'has no'),
             (dict(nested='Period, Days'), 'name one factor'),
             (dict(trial='Days'), 'options.nested'))
    for kw, word in cases:
        try:
            run(**kw)
        except ValueError as e:
            assert word in str(e), (kw, e)
        else:
            raise AssertionError(f'{kw} must be rejected')


def test_one_row_per_cell_is_explained():
    agg = pd.read_csv(SLEEP).groupby(['Subject', 'Period'], as_index=False)['Reaction'].mean()
    for dist in ('normal', 'gamma'):
        try:
            run(data=agg, nested='Period', distribution=dist)
        except UnidentifiableRandomEffects as e:
            assert 'is the residual itself' in str(e) and "id = 'Subject'" in str(e), e
        else:
            raise AssertionError(f'{dist}: one row per cell must be refused')
    # Poisson has no dispersion parameter of its own, so there the cell
    # intercept is identified and absorbs overdispersion: allowed.
    rng = np.random.default_rng(1)
    agg['count'] = rng.poisson(agg['Reaction'] / 10)
    k = run(data=agg, y='count', nested='Period', distribution='poisson')
    assert k.output.results[0].anova is not None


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
