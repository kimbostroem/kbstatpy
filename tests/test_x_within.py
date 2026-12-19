#!/usr/bin/env python3
"""Tests for `x_within`, the random terms of the within factors.

With repeated values per subject and condition, (1 | subject) alone counts
every value as an independent unit: the condition is tested against trial-to-
trial scatter, DF2 runs up to the number of rows, and p is far too small
(pseudo-replication; the jump-data trap of the M4 seminar). The cure is the
error strata of a repeated-measures ANOVA, (1 | subject:A) per within factor
and per combination of them. The guarded failure modes: the terms not added
by default ('auto'); a within combination with one row per cell added anyway
(it is the residual, and lme4 stops); a between factor accepted as within; a
factor with a random slope modelled twice; a term already in id (nested)
added twice; no warning when x_within is switched off although the cells hold
repeats; and the two-way within design not reproducing the repeated-measures
ANOVA's DF2 = (n - 1)(a - 1) etc.

Needs R + lme4.

Run:  python3 tests/test_x_within.py
"""
import contextlib
import io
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

OUT = '/tmp/kbstatpy_x_within'


def jumps(n=16, seed=3):
    """n subjects in two groups x 2 jump types x 3 trials."""
    rng = np.random.default_rng(seed)
    rows = []
    for s in range(n):
        lvl, g = rng.normal(35, 5), ('a' if s % 2 else 'b')
        for t, e in (('CMJ', 3.0), ('SJ', 0.0)):
            cell = rng.normal(0, 2)
            for _ in range(3):
                rows.append(dict(subject=f's{s}', group=g, type=t,
                                 y=lvl + e + cell + rng.normal(0, 2)))
    return pd.DataFrame(rows)


def twoway(n=12, seed=4):
    """n subjects x A (2) x B (3), one value per cell."""
    rng = np.random.default_rng(seed)
    rows = []
    for s in range(n):
        lvl = rng.normal(0, 1)
        for a in ('A1', 'A2'):
            for b in ('B1', 'B2', 'B3'):
                rows.append(dict(subject=f's{s}', A=a, B=b,
                                 y=lvl + (a == 'A2') + rng.normal(0, 1)))
    return pd.DataFrame(rows)


def run(df, x, **kw):
    if os.path.isdir(OUT):
        shutil.rmtree(OUT)
    os.makedirs(OUT)
    csv = os.path.join(OUT, 'd.csv')
    df.to_csv(csv, index=False)
    o = KbstatOptions()
    o.in_file, o.out_dir, o.figure_display = csv, OUT, 'save_only'
    o.save_script = False
    o.y, o.x, o.id = 'y', x, 'subject'
    for k, v in kw.items():
        setattr(o, k, v)
    k = Kbstat(o)
    with warnings.catch_warnings(record=True) as w, contextlib.redirect_stdout(io.StringIO()):
        warnings.simplefilter('always')
        k.run()
    return k, [str(m.message) for m in w]


def df2(k, term):
    at = k.anova_table
    at = at.to_pandas() if hasattr(at, 'to_pandas') else at
    return float(at[at['Term'] == term]['DF2'].iloc[0])


def test_auto_is_the_default_and_adds_the_cell_term():
    assert KbstatOptions().x_within == 'auto'
    k, _ = run(jumps(), 'type, group')
    f = k._build_formula()
    assert '(1 | subject:type)' in f and 'subject:group' not in f, f
    # 16 subjects in 2 groups: the type test has subjects - groups = 14 df
    assert abs(df2(k, 'type') - 14) < 0.5, df2(k, 'type')
    s = k._summary_text()
    assert "Within factors         : type (x_within = 'auto')" in s, s


def test_off_warns_about_pseudo_replication():
    k, msgs = run(jumps(), 'type, group', x_within='none')
    assert 'subject:type' not in k._build_formula()
    assert df2(k, 'type') > 40, df2(k, 'type')
    assert any('rows per subject and type cell' in m for m in msgs), msgs
    assert 'x_within is off' in k._summary_text()


def test_two_way_within_is_the_rm_anova():
    k, _ = run(twoway(), 'A, B')
    f = k._build_formula()
    assert '(1 | subject:A)' in f and '(1 | subject:B)' in f, f
    assert 'subject:A:B' not in f, f                    # one value per cell: residual
    assert 'subject:A:B (one row per cell' in k._summary_text()
    n = 12
    for term, want in (('A', (n - 1) * 1), ('B', (n - 1) * 2), ('A:B', (n - 1) * 2)):
        assert abs(df2(k, term) - want) < 0.5, (term, df2(k, term), want)


def test_one_value_per_cell_single_factor_adds_nothing():
    df = twoway()
    df = df[df['B'] == 'B1']                            # A only, one value per cell
    k, _ = run(df, 'A')
    assert 'subject:A' not in k._build_formula()


def test_explicit_list_and_bad_names():
    k, _ = run(jumps(), 'type, group', x_within='type')
    assert '(1 | subject:type)' in k._build_formula()
    for bad, word in (('group', 'between factor'), ('zzz', 'not in options.x')):
        try:
            run(jumps(), 'type, group', x_within=bad)
        except ValueError as e:
            assert word in str(e), e
        else:
            raise AssertionError(f'no ValueError for x_within={bad!r}')


def test_slope_and_nested_are_not_doubled():
    k, _ = run(jumps(), 'type, group', slope='type')
    assert 'subject:type' not in k._build_formula(), k._build_formula()
    k, _ = run(jumps(), 'type, group', nested='type')
    f = k._build_formula()
    assert f.count('subject:type') + f.count('subject/type') == 1, f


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
