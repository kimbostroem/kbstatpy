#!/usr/bin/env python3
"""Tests that a Data.csv kbstatpy exported can be analysed again.

The guarded failure mode: the exported Data.csv carries derived columns
beside the originals -- `<covariate>_scaled` for a scaled covariate,
`<y>_proportion` (and `<y>_n`) for a binomial count. Read back in as input,
the same run wanted to add those columns again, and pandas refused the
duplicate ("cannot insert AgePre_scaled, already exists"). It went unnoticed
because the error came at export, after the fit, and every test started from
a raw file; it surfaced in a real analysis that keeps working from its own
exported Data.csv.

Guarded here: a re-run on the exported file succeeds and writes exactly one
of each derived column, with the values this run fitted and the same model;
and an input column that only happens to have such a name, with other
values, is replaced in the export with a warning rather than silently.

Needs R + lme4 + glmmTMB.

Run:  python3 tests/test_reimport_export.py
"""
import glob
import os
import sys
import tempfile
import warnings

import matplotlib
matplotlib.use('Agg')

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from kbstatpy.kbstat import Kbstat            # noqa: E402
from kbstatpy.options import KbstatOptions    # noqa: E402

OUT = tempfile.mkdtemp(prefix='kbstatpy_reimport_')
FAILED = []


def check(name, ok, detail=''):
    print(('PASS' if ok else 'FAIL') + f': {name}' + (f'  ({detail})' if detail and not ok else ''))
    if not ok:
        FAILED.append(name)


def toy(seed=3, n=24):
    rng = np.random.default_rng(seed)
    rows = []
    for s in range(n):
        age = rng.normal(10, 1.5)
        u = rng.normal(0, 0.5)
        for g in ('a', 'b'):
            for _ in range(4):
                rows.append(dict(subj=f's{s}', cond=g, age=age,
                                 y=5 + u + 0.3 * age + (g == 'b') + rng.normal(0, 1),
                                 k=int(rng.binomial(10, 0.4 + 0.1 * (g == 'b'))),
                                 n=10))
    return pd.DataFrame(rows)


def run(df, name, **kw):
    d = os.path.join(OUT, name)
    os.makedirs(d, exist_ok=True)
    csv = os.path.join(d, 'in.csv')
    df.to_csv(csv, index=False)
    o = KbstatOptions()
    o.in_file, o.out_dir, o.figure_display = csv, d, 'save_only'
    o.save_script, o.diagnostic_sims = False, 0
    o.y, o.x, o.id, o.covariate = 'y', 'cond', 'subj', 'age'
    for k_, v in kw.items():
        setattr(o, k_, v)
    kb = Kbstat(o)
    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter('always')
        err = None
        try:
            kb.run()
            kb.save()
        except Exception as e:      # noqa: BLE001 -- reported as a failure
            err = e
    files = glob.glob(os.path.join(d, '**', 'Data.csv'), recursive=True)
    out = pd.read_csv(files[0]) if files else None
    return kb, err, out, [str(x.message) for x in w]


def rerun(name, **kw):
    """Run on the toy data, then again on the Data.csv the first run wrote."""
    kb1, err1, out1, _ = run(toy(), name + '_1', **kw)
    if err1 is not None or out1 is None:
        return kb1, err1, None, None, None, []
    kb2, err2, out2, w2 = run(out1, name + '_2', **kw)
    return kb1, err2, out1, kb2, out2, w2


# --- scaled covariate ------------------------------------------------------------
kb1, err, out1, kb2, out2, w = rerun('scaled')
check('scaled covariate: a re-run on the exported Data.csv succeeds', err is None, repr(err))
if err is None:
    check('scaled covariate: exactly one age_scaled column',
          list(out2.columns).count('age_scaled') == 1, list(out2.columns))
    check('scaled covariate: its values are the ones fitted',
          np.allclose(out2['age_scaled'], out1['age_scaled']))
    check('scaled covariate: the same model', np.isclose(kb2.logLik, kb1.logLik, rtol=1e-8),
          f'{kb2.logLik} vs {kb1.logLik}')
    check('scaled covariate: no warning about a foreign column',
          not any('not what this run fitted' in m for m in w), str(w))

# --- binomial count: y_proportion and y_n ------------------------------------------
kb1, err, out1, kb2, out2, w = rerun('binom', y='k', binomial_n=10, distribution='binomial')
check('binomial count: a re-run on the exported Data.csv succeeds', err is None, repr(err))
if err is None:
    cols = list(out2.columns)
    check('binomial count: one k_proportion and one k_n',
          cols.count('k_proportion') == 1 and cols.count('k_n') == 1, cols)
    check('binomial count: the same model', np.isclose(kb2.logLik, kb1.logLik, rtol=1e-8),
          f'{kb2.logLik} vs {kb1.logLik}')

# --- a column that only shares the name ----------------------------------------------
df = toy()
df['age_scaled'] = 99.0
kb, err, out, w = run(df, 'foreign')
check('foreign column: the run succeeds', err is None, repr(err))
if err is None:
    check('foreign column: replaced by the fitted values',
          list(out.columns).count('age_scaled') == 1 and not (out['age_scaled'] == 99).any())
    check('foreign column: with a warning', any('not what this run fitted' in m for m in w), str(w))

print()
print(f'{len(FAILED)} FAILED' if FAILED else 'All re-import tests passed.')
sys.exit(1 if FAILED else 0)
