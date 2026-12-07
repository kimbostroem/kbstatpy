#!/usr/bin/env python3
"""FIXED EFFECTS in Summary.txt for every engine, with how to read it.

The guarded failure mode: up to 1.61.0 the coefficient table came only from
the glmmTMB wrapper, so a normal model -- lm without a grouping factor, lmer
with one -- had no FIXED EFFECTS block at all. Summary.txt then said through
the ANOVA's F and p that a covariate mattered, but not its slope, not even
its sign; in an analysis of a motor test score against EMG this went unnoticed
because the F table looked complete. Also guarded: the numbers matching R's
own summary (lm, and lmerTest with the same df method as the ANOVA, so that
t^2 = F for a one-df term), and the notes that keep them from being misread --
covariates per SD when scaled (with the SD to convert), effects coding of the
factors, and estimates on the link scale for a GLMM.

Needs R + lme4 + lmerTest + pbkrtest.

Run:  python3 tests/test_coefficient_table.py
"""
import os
import shutil
import sys
import warnings

import matplotlib
matplotlib.use('Agg')

import numpy as np
import pandas as pd
import rpy2.robjects as ro
from rpy2.robjects import pandas2ri
from rpy2.robjects.conversion import localconverter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from kbstatpy.kbstat import Kbstat                 # noqa: E402
from kbstatpy.options import KbstatOptions         # noqa: E402

OUT = '/tmp/kbstatpy_coefficient_table'
DATA = os.path.join(ROOT, 'demos', 'data', 'sleepstudy.csv')


def run(**kw):
    if os.path.isdir(OUT):
        shutil.rmtree(OUT)
    os.makedirs(OUT)
    o = KbstatOptions()
    o.in_file, o.out_dir, o.figure_display = DATA, OUT, 'save_only'
    o.save_script = False
    o.y, o.covariate = 'Reaction', 'Days'
    for k, v in kw.items():
        setattr(o, k, v)
    k = Kbstat(o)
    with warnings.catch_warnings():
        warnings.simplefilter('ignore')
        k.run()
    return k


def summary(k):
    return k.output.results[0].summary


def coefs(k):
    """FIXED EFFECTS as {term: (estimate, se, statistic, p)} read from the table
    the summary prints, so the test sees what a reader sees."""
    t = k._coefficient_table()
    stat = next(c for c in t.columns if c.endswith('value'))
    pcol = next(c for c in t.columns if c.startswith('Pr('))
    return {r['term']: (r['Estimate'], r['Std. Error'], r[stat], r[pcol])
            for _, r in t.iterrows()}


def r_coefs(code):
    with localconverter(ro.default_converter + pandas2ri.converter):
        ro.globalenv['kb_coef_data'] = pd.read_csv(DATA)
    m = ro.r(f'local({{ suppressMessages(library(lmerTest)); {code} }})')
    return {n: tuple(float(v) for v in row)
            for n, row in zip(ro.r('rownames')(m), np.asarray(m))}


def test_lm_has_the_block_and_matches_r():
    k = run(scale_covariates=False)
    s = summary(k)
    assert 'FIXED EFFECTS' in s and 'OLS (stats::lm)' in s, s
    ref = r_coefs('coef(summary(lm(Reaction ~ Days, data = kb_coef_data)))')
    got = coefs(k)
    for term in ('(Intercept)', 'Days'):
        assert np.allclose(got[term], [ref[term][i] for i in (0, 1, 2, 3)], rtol=1e-8), (term, got[term], ref[term])
    assert 't value' in s and 'Covariates in their own units: Days' in s
    # Rows numbered from 1, as in the glmmTMB table.
    assert list(k._coefficient_table().index) == [1, 2], list(k._coefficient_table().index)


def test_scaled_covariate_is_per_sd_and_says_so():
    raw, scaled = run(scale_covariates=False), run()
    sd = pd.read_csv(DATA)['Days'].std()
    assert np.isclose(coefs(scaled)['Days'][0], coefs(raw)['Days'][0] * sd, rtol=1e-8)
    assert np.isclose(coefs(scaled)['Days'][2], coefs(raw)['Days'][2], rtol=1e-8), 't must not change'
    s = summary(scaled)
    assert 'Covariates scaled to z-scores' in s and f'Days SD = {sd:.4g}' in s, s


def test_lmer_uses_the_anova_df_method():
    k = run(id='Subject', scale_covariates=False)
    assert 'FIXED EFFECTS' in summary(k)
    ref = r_coefs('coef(summary(lmer(Reaction ~ Days + (1 | Subject), data = kb_coef_data), '
                  'ddf = "Kenward-Roger"))')
    t = k._coefficient_table().set_index('term')
    assert np.isclose(t.loc['Days', 'Estimate'], ref['Days'][0], rtol=1e-6)
    assert np.isclose(t.loc['Days', 'df'], ref['Days'][2], rtol=1e-4), (t.loc['Days', 'df'], ref['Days'][2])
    # One-df term: the coefficient's t squared is the ANOVA's F.
    at = k.anova_table
    at = at.to_pandas() if hasattr(at, 'to_pandas') else at
    F = float(at.loc[at['Term'] == 'Days', 'F'].iloc[0])
    assert np.isclose(t.loc['Days', 't value'] ** 2, F, rtol=1e-3), (t.loc['Days', 't value'] ** 2, F)


def test_factor_coding_and_link_scale_are_stated():
    s = summary(run(x='Period', id='Subject'))
    assert 'effects-coded (contr.sum)' in s and 'Period1' in s, s
    g = summary(run(distribution='gamma', id='Subject'))
    assert 'FIXED EFFECTS' in g and 'Estimates are on the log scale' in g, g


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
