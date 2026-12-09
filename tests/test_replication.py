#!/usr/bin/env python3
"""Tests for options.replication: each unit's contrast in one repeat against
the same contrast in the other, with the Pearson r across units.

The failure mode it exists for: individual responses were judged by
per-subject tests on strides, which call two measurements of the SAME
condition "significantly different" about as often as two conditions, so
the stars said nothing about the subjects. Whether a subject's response is
real shows in whether it comes back in a second measurement, and the test
of that is across subjects. Guarded here: the values are ratios of the
measurement means within each repeat (not pooled over the repeats, which
would make both axes the same number); r and p are scipy's Pearson r on the
log ratios with n = number of subjects; the stars follow p; a pair measured
in one repeat only is left out rather than plotted against nothing; and a
repeat factor with other than two levels is refused.

Needs R + glmmTMB + lme4.

Run:  python3 tests/test_replication.py
"""
import os
import shutil
import sys
import tempfile
import warnings

import matplotlib
matplotlib.use('Agg')

import numpy as np
import pandas as pd
from scipy import stats

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from kbstatpy.kbstat import Kbstat, _sig_stars     # noqa: E402
from kbstatpy.options import KbstatOptions         # noqa: E402

OUT = tempfile.mkdtemp(prefix='kbstatpy_replication_')
FAILED = []


def check(name, ok, detail=''):
    print(('PASS' if ok else 'FAIL') + f': {name}' + (f'  ({detail})' if detail and not ok else ''))
    if not ok:
        FAILED.append(name)


def simulate(seed=11):
    """10 subjects; insoles a, b on days d1, d2, insole c on d1 only; two
    speeds; 20 strides per measurement. Real individual responses (SD 0.06
    on the log scale) so that the days agree."""
    rng = np.random.default_rng(seed)
    rows = []
    for s in range(1, 11):
        us = rng.normal(0, 0.1)
        resp = {'a': 0.0, 'b': rng.normal(0, 0.06), 'c': rng.normal(0, 0.06)}
        for c in ('a', 'b', 'c'):
            for v in ('slow', 'fast'):
                for day in (('d1',) if c == 'c' else ('d1', 'd2')):
                    mu = np.exp(np.log(50) + us + resp[c] + 0.1 * (v == 'fast')
                                + rng.normal(0, 0.02))
                    for _ in range(20):
                        rows.append(dict(subject=f'S{s:02d}', insole=c, speed=v, day=day,
                                         measurement=f'S{s}_{c}_{v}_{day}',
                                         y=rng.gamma(200, mu / 200)))
    return pd.DataFrame(rows)


DATA = simulate()
CSV = os.path.join(OUT, 'data.csv')
DATA.to_csv(CSV, index=False)


def run(**kw):
    o = KbstatOptions()
    o.in_file, o.out_dir, o.figure_display = CSV, os.path.join(OUT, 'out'), 'save_only'
    o.save_script, o.diagnostic_sims = False, 0
    o.y, o.x, o.id = 'y', 'insole, speed, day', 'subject, measurement'
    o.distribution = 'gamma'
    for k, v in kw.items():
        setattr(o, k, v)
    k = Kbstat(o)
    with warnings.catch_warnings():
        warnings.simplefilter('ignore')
        k.run_save()
    return k


k = run(replication='day')
rep = k.replication
tab, tests = rep['table'], rep['tests']

check('only pairs measured on both days (a / b), not c',
      set(tab['contrast']) == {'a / b'}, set(tab['contrast']))
check('one row per subject and speed', len(tab) == 20, len(tab))

m = DATA.groupby(['subject', 'insole', 'speed', 'day'])['y'].mean()
row = tab[(tab['subject'] == 'S04') & (tab['by'] == 'speed = fast')].iloc[0]
for day in ('d1', 'd2'):
    want = m[('S04', 'a', 'fast', day)] / m[('S04', 'b', 'fast', day)]
    check(f'value on {day} = ratio of that day\'s measurement means',
          np.isclose(row[f'day={day}'], want, rtol=1e-10), f"{row[f'day={day}']} vs {want}")

for sp in ('slow', 'fast'):
    d = tab[tab['by'] == f'speed = {sp}']
    r, p = stats.pearsonr(np.log(d['day=d1']), np.log(d['day=d2']))
    t = tests[tests['by'] == f'speed = {sp}'].iloc[0]
    check(f'{sp}: r = Pearson r of the log ratios', np.isclose(t['r'], r, atol=1e-12))
    check(f'{sp}: p = its p, n = subjects', np.isclose(t['p'], p, rtol=1e-10) and t['n'] == 10)
    check(f'{sp}: stars follow p', t['significance'] == _sig_stars(p, 0.05, 'cut'))
check('real individual responses replicate (r > 0.5 at both speeds)',
      (tests['r'] > 0.5).all(), tests['r'].tolist())

out = os.path.join(OUT, 'out', 'y')
check('Replication files written',
      all(os.path.isfile(os.path.join(out, f)) for f in
          ('Replication.png', 'Replication_values.csv', 'Replication_r.csv')))
check('Summary.txt reports it',
      'REPLICATION OF INDIVIDUAL RESPONSES' in k.output.results[0].summary)

# Normal outcome: differences, not ratios.
kn = run(distribution='normal', replication='day')
row = kn.replication['table']
row = row[(row['subject'] == 'S04') & (row['by'] == 'speed = fast')].iloc[0]
check('normal: differences of the measurement means',
      row['contrast'] == 'a - b' and np.isclose(
          row['day=d1'], m[('S04', 'a', 'fast', 'd1')] - m[('S04', 'b', 'fast', 'd1')]))

# A repeat factor with three levels is refused.
try:
    run(replication='insole', x='speed, insole')
    check('a three-level repeat factor is refused', False)
except ValueError as e:
    check('a three-level repeat factor is refused', 'exactly two' in str(e), str(e))

shutil.rmtree(OUT, ignore_errors=True)
sys.exit(1 if FAILED else 0)
