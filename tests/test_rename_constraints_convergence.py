#!/usr/bin/env python3
"""Tests for three silent failures, fixed in 1.59.2.

- `rename` with the same variable twice ('g: 0 -> Young; g: 1 -> Old') kept
  only the last entry, so level 0 stayed unrenamed.
- `constraints` on a numeric factor ('code != 2') saw the codes as text and
  dropped nothing; a literal of the wrong kind now stops the run.
- A glmmTMB fit that did not converge was reported on the console only;
  Summary.txt read like any other.

Needs R + glmmTMB/emmeans.

Run:  python3 tests/test_rename_constraints_convergence.py
"""
import os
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

OUT = '/tmp/kbstatpy_rename_constraints_convergence'


def toy(seed=3):
    """Gamma-like outcome, numeric condition codes 1-3 within subjects, a
    numeric between-subject group 0/1."""
    rng = np.random.default_rng(seed)
    rows = []
    for s in range(16):
        u = rng.normal(0, 0.2)
        for c in (1, 2, 3):
            rows.append({'subject': s, 'code': c, 'group': s % 2,
                         'y': np.exp(-4 + 0.3 * c + u) * rng.gamma(20, 1 / 20)})
    return pd.DataFrame(rows)


def run(record=None, **kw):
    if os.path.isdir(OUT):
        shutil.rmtree(OUT)
    os.makedirs(OUT)
    csv = os.path.join(OUT, 'toy.csv')
    toy().to_csv(csv, index=False)
    o = KbstatOptions()
    o.in_file, o.out_dir, o.figure_display = csv, OUT, 'save_only'
    o.y, o.x, o.id, o.distribution = 'y', 'code, group', 'subject', 'gamma'
    for k, v in kw.items():
        setattr(o, k, v)
    k = Kbstat(o)
    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter('always')
        k.run()
    if record is not None:
        record.extend(str(x.message) for x in w)
    return k


def raises(exc, fn):
    try:
        fn()
    except exc as e:
        return str(e)
    raise AssertionError(f'{exc.__name__} not raised')


# --- rename ---

def test_rename_repeated_variable_merges_levels():
    k = run(rename='group: 0 -> Young; group: 1 -> Old')
    levels = set(k.output.results[0].data['group'].astype(str))
    assert levels == {'Young', 'Old'}, levels


def test_rename_one_entry_still_works():
    k = run(rename='group: 0 -> Young, 1 -> Old')
    levels = set(k.output.results[0].data['group'].astype(str))
    assert levels == {'Young', 'Old'}, levels


# --- constraints ---

def test_constraint_on_numeric_factor_filters():
    k = run(constraints='code != 2')
    d = k.output.results[0].data
    assert set(d['code'].astype(str)) == {'1', '3'}, set(d['code'].astype(str))
    assert len(d) == 32, len(d)


def test_constraint_range_on_numeric_factor():
    k = run(constraints='code >= 2')
    assert set(k.output.results[0].data['code'].astype(str)) == {'2', '3'}


def test_quoted_number_on_numeric_factor_stops():
    msg = raises(ValueError, lambda: run(constraints='code != "2"'))
    assert 'code' in msg and 'unquoted' in msg, msg


def test_unquoted_number_on_renamed_factor_stops():
    msg = raises(ValueError, lambda: run(rename='group: 0 -> Young, 1 -> Old',
                                         constraints='group == 1'))
    assert 'group' in msg and 'Quote' in msg, msg


def test_constraint_on_renamed_level_filters():
    k = run(x='code', rename='group: 0 -> Young, 1 -> Old', constraints='group == "Old"')
    assert set(k.output.results[0].data['group'].astype(str)) == {'Old'}


# --- convergence ---

def test_non_convergence_heads_the_summary():
    msgs = []
    k = run(record=msgs, max_iterations=1)
    s = k.output.results[0].summary
    assert 'WARNING: THE MODEL DID NOT CONVERGE' in s, s[:600]
    assert s.index('WARNING: THE MODEL DID NOT CONVERGE') < s.index('MODEL INFORMATION')
    assert any('glmmTMB' in m and 'unreliable' in m for m in msgs), msgs


def test_converged_fit_has_no_warning():
    k = run()
    assert 'DID NOT CONVERGE' not in k.output.results[0].summary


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
