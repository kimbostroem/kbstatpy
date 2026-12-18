#!/usr/bin/env python3
"""A constant shift of the outcome on the left: `(y - 40) ~ ...`.

The guarded failure mode: `(y - 40) ~ 1` is the textbook way to write the
one-sample t-test against 40 as a linear model, and R fitted it correctly --
t and p were right. But kbstatpy reads the data, the plots and the labels from
the column y, so the shift reached the model and nothing else: the data plot
showed the raw values (around 42) on an axis labelled y beside a model mean on
the shifted scale (around 2). Nothing failed, which is why it went unnoticed.

`(y + d)` now means the outcome y + d everywhere: the column itself is shifted,
so model, data, plots and labels agree. test_value keeps its meaning and refers
to the shifted outcome. Under a link the shift is part of the model, so a Gamma
fitted to `(y - 40)` must equal a Gamma fitted to a precomputed column y - 40.
A bare number on the right, `y ~ 40`, is refused with a pointer to both forms.

Needs R.

Run:  python3 tests/test_formula_shift.py
"""
import contextlib
import io
import os
import sys
import warnings

import matplotlib
matplotlib.use('Agg')

import numpy as np
import pandas as pd
from scipy import stats

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from kbstatpy.kbstat import Kbstat            # noqa: E402
from kbstatpy.options import KbstatOptions    # noqa: E402

OUT = '/tmp/kbstatpy_formula_shift'
os.makedirs(OUT, exist_ok=True)
FAILED = []


def check(name, cond, detail=''):
    print(('PASS' if cond else 'FAIL'), name, detail)
    if not cond:
        FAILED.append(name)


rng = np.random.default_rng(7)
df = pd.DataFrame({'jump': 42 + rng.normal(scale=3, size=24),
                   'group': ['a', 'b'] * 12,
                   'subject': [f's{i // 3}' for i in range(24)]})
PATH = os.path.join(OUT, 'data.csv')
df.to_csv(PATH, index=False)


def fit(**kw):
    o = KbstatOptions()
    o.in_file = PATH
    o.figure_display = 'save_only'
    for k, v in kw.items():
        setattr(o, k, v)
    kb = Kbstat(o)
    with contextlib.redirect_stdout(io.StringIO()), warnings.catch_warnings(record=True) as w:
        warnings.simplefilter('always')
        kb.run()
    return kb, w


ref = stats.ttest_1samp(df['jump'], 40.0)
shifted_mean = df['jump'].mean() - 40

# --- every spelling is the one-sample t-test against 40, on the shifted outcome ---
for f in ('(jump - 40) ~ 1', 'jump - 40 ~ 1', 'I(jump - 40) ~ 1', 'jump-40~1'):
    kb, _ = fit(formula=f)
    it = kb.intercept_test
    check(f'{f}: t and p of the one-sample t-test',
          np.isclose(it['t'], ref.statistic) and np.isclose(it['p'], ref.pvalue),
          f"t={it['t']:.4f} vs {ref.statistic:.4f}")
    # The guard proper: before the fix the model mean was shifted but the data
    # (and so the plots) were not.
    check(f'{f}: model mean and data on the same shifted scale',
          np.isclose(it['mean'], shifted_mean)
          and np.isclose(kb.data['jump'].mean(), shifted_mean),
          f"model {it['mean']:.4f}, data {kb.data['jump'].mean():.4f}, want {shifted_mean:.4f}")
    check(f'{f}: test_value untouched', kb.options.test_value is None)
    check(f'{f}: labelled as shifted', kb._disp('jump') == 'jump - 40', kb._disp('jump'))

# --- the placeholder y, and a + shift ---
kb, _ = fit(formula='(y - 40) ~ 1', y='jump')
check('placeholder (y - 40) ~ 1', np.isclose(kb.intercept_test['mean'], shifted_mean))
kb, _ = fit(formula='(jump + 2.5) ~ 1')
check('a + shift', np.isclose(kb.intercept_test['mean'], df['jump'].mean() + 2.5)
      and kb._disp('jump') == 'jump + 2.5', kb._disp('jump'))

# --- test_value refers to the shifted outcome ---
kb, _ = fit(formula='(jump - 40) ~ 1', test_value=2)
ref2 = stats.ttest_1samp(df['jump'], 42.0)
check('test_value with a shift tests the shifted mean',
      np.isclose(kb.intercept_test['t'], ref2.statistic), f"t={kb.intercept_test['t']:.4f}")

# --- with a random intercept ---
kb, _ = fit(formula='(jump - 40) ~ 1 + (1 | subject)')
check('random intercept on the shifted outcome',
      np.isclose(kb.intercept_test['mean'], shifted_mean, atol=1e-3))

# --- running twice does not shift twice ---
o = KbstatOptions()
o.in_file, o.figure_display, o.formula = PATH, 'save_only', '(jump - 40) ~ 1'
kb = Kbstat(o)
with contextlib.redirect_stdout(io.StringIO()), warnings.catch_warnings():
    warnings.simplefilter('ignore')
    kb.run()
    kb.run()
check('second run: same mean, same label',
      np.isclose(kb.intercept_test['mean'], shifted_mean) and kb._disp('jump') == 'jump - 40',
      f"{kb.intercept_test['mean']:.4f}, {kb._disp('jump')!r}")

# --- normal outcome with a predictor: only the location moves ---
kb_s, _ = fit(formula='(jump - 40) ~ group')
kb_p, _ = fit(formula='jump ~ group')
check('normal with a predictor: ANOVA unchanged',
      np.allclose(kb_s.anova_table['F'].astype(float), kb_p.anova_table['F'].astype(float)))

# --- Gamma: the shift is part of the model ---
g = pd.DataFrame({'height': 40 + rng.gamma(2.0, 1.0, size=40) * np.repeat([1, 2], 20),
                  'group': np.repeat(['a', 'b'], 20)})
g['h40'] = g['height'] - 40
GPATH = os.path.join(OUT, 'gamma.csv')
g.to_csv(GPATH, index=False)
kb_s, _ = fit(in_file=GPATH, formula='(height - 40) ~ group', distribution='gamma')
kb_p, _ = fit(in_file=GPATH, formula='h40 ~ group', distribution='gamma')
num_s = kb_s.anova_table.select_dtypes('number').to_numpy(dtype=float)
num_p = kb_p.anova_table.select_dtypes('number').to_numpy(dtype=float)
check('Gamma on (height - 40) equals Gamma on a column height - 40',
      num_s.shape == num_p.shape and np.allclose(num_s, num_p),
      f'{num_s.ravel()[:3]} vs {num_p.ravel()[:3]}')

# --- a bare number on the right is refused ---
for f in ('jump ~ 40', 'jump ~ 1 + 40', 'jump ~ group + 2.5'):
    try:
        fit(formula=f)
        check(f'{f} raises', False)
    except ValueError as e:
        check(f'{f} raises', 'not a model term' in str(e), str(e)[:90])

# --- what is not a constant shift is left to R ---
kb, _ = fit(formula='log(jump) ~ 1')
check('log(jump) ~ 1 is not read as a shift',
      getattr(kb.options, '_y_shift', None) is None
      and np.isclose(kb.data['jump'].mean(), df['jump'].mean()))

if FAILED:
    print(f'\n{len(FAILED)} FAILED: {FAILED}')
    sys.exit(1)
print('\nAll passed.')
