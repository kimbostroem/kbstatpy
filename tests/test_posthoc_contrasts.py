#!/usr/bin/env python3
"""Tests for `posthoc_contrasts` / `posthoc_reference` and the `contrast` column.

The pairwise post-hoc tables always subtracted in level order (A - B), and
nothing in a row said so: a "+1.9 min (normal - extended)" was read the wrong
way round on lecture slides, because the reader expected extended - normal.
The guarded failure modes: the direction not written out in each row (the
`contrast` column), no way to choose it (revpairwise, trt.vs.ctrl with a
reference level), the default changing silently (existing results would flip
sign), a reversed table not being the exact mirror of the default (same p,
opposite diff and t), trt.vs.ctrl giving anything but the k - 1 comparisons
against the reference, and a bad method or reference level being swallowed by
the broad try in _pairwise_for instead of raising. One method per run, so a
table never holds both A - B and B - A: that would double the Holm family.

Needs R + lme4 + emmeans.

Run:  python3 tests/test_posthoc_contrasts.py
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

OUT = '/tmp/kbstatpy_posthoc_contrasts'
LEVELS = ('normal', 'extended', 'restricted')


def data(seed=1):
    rng = np.random.default_rng(seed)
    rows = []
    for s in range(12):
        re_ = rng.normal(0, 1)
        g = 'ctrl' if s % 2 else 'exp'
        for c, e in zip(LEVELS, (0.0, 1.9, -1.0)):
            rows.append(dict(subject=f's{s}', group=g, cond=c,
                             y=10 + e + re_ + rng.normal(0, 1)))
    return pd.DataFrame(rows)


DF = data()


def run(**kw):
    if os.path.isdir(OUT):
        shutil.rmtree(OUT)
    os.makedirs(OUT)
    csv = os.path.join(OUT, 'd.csv')
    DF.to_csv(csv, index=False)
    o = KbstatOptions()
    o.in_file, o.out_dir, o.figure_display = csv, OUT, 'save_only'
    o.save_script = False
    o.y, o.x, o.id = 'y', 'cond, group', 'subject'
    for k, v in kw.items():
        setattr(o, k, v)
    k = Kbstat(o)
    with warnings.catch_warnings(), contextlib.redirect_stdout(io.StringIO()):
        warnings.simplefilter('ignore')
        k.run()
    ph = k.posthoc_table
    ph = ph.to_pandas() if hasattr(ph, 'to_pandas') else ph
    return k, ph[ph['group'] == 'any'].reset_index(drop=True)


def test_default_is_pairwise_in_level_order_with_contrast_column():
    k, ph = run()
    assert list(ph['contrast']) == ['normal - extended', 'normal - restricted',
                                    'extended - restricted'], list(ph['contrast'])
    assert (ph['contrast'] == ph['cond_1'] + ' - ' + ph['cond_2']).all()
    assert 'Contrasts: pairwise' in k._summary_text()


def test_revpairwise_mirrors_the_default():
    _, a = run()
    _, b = run(posthoc_contrasts='revpairwise')
    key = lambda r: frozenset((r['cond_1'], r['cond_2']))
    a = {key(r): r for _, r in a.iterrows()}
    b = {key(r): r for _, r in b.iterrows()}
    assert a.keys() == b.keys() and len(b) == 3
    for pair, rb in b.items():
        ra = a[pair]
        assert rb['contrast'] == f"{ra['cond_2']} - {ra['cond_1']}", (ra, rb)
        assert np.isclose(rb['diff'], -ra['diff']) and np.isclose(rb['t'], -ra['t'])
        assert np.isclose(rb['p'], ra['p']) and np.isclose(rb['pCorr'], ra['pCorr'])


def test_trt_vs_ctrl_uses_the_reference():
    k, ph = run(posthoc_contrasts='trt.vs.ctrl', posthoc_reference='extended')
    assert sorted(ph['contrast']) == ['normal - extended', 'restricted - extended'], \
        list(ph['contrast'])
    assert 'reference: extended' in k._summary_text()
    # without a reference: the first level
    _, ph = run(posthoc_contrasts='trt.vs.ctrl')
    assert sorted(ph['contrast']) == ['extended - normal', 'restricted - normal'], \
        list(ph['contrast'])


def test_never_both_directions():
    for m in ('pairwise', 'revpairwise', 'trt.vs.ctrl'):
        _, ph = run(posthoc_contrasts=m)
        pairs = [frozenset((a, b)) for a, b in zip(ph['cond_1'], ph['cond_2'])]
        assert len(pairs) == len(set(pairs)), (m, list(ph['contrast']))


def test_bad_values_raise():
    for kw, word in (({'posthoc_contrasts': 'reverse'}, 'posthoc_contrasts'),
                     ({'posthoc_contrasts': 'trt.vs.ctrl', 'posthoc_reference': 'cond = xyz'},
                      'xyz')):
        try:
            run(**kw)
        except ValueError as e:
            assert word in str(e), e
        else:
            raise AssertionError(f'no ValueError for {kw}')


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
