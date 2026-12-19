#!/usr/bin/env python3
"""Tests for `options.binomial_n` and `distribution = 'beta_binomial'`.

An outcome of k successes out of n trials -- steps walked of ten, attempts
that succeeded -- is a binomial with n trials, R's cbind(k, n - k). The
guarded failure mode: there was no way to say so. 'binomial' fitted only a
binary 0/1 y, and the workarounds (a Poisson count with offset(log n), a
normal model of k/n) break down exactly where such scores bunch up, at the
ceiling n, with nothing in the output to say the model was the wrong one.
Also guarded: n reaching the model as the binomial weights (estimates, logLik
and the beta-binomial phi must equal a direct glmmTMB fit of cbind(k, n - k),
and differ from a fit that ignores n), the formula spelling cbind(k, n - k)
meaning the same model, a constant n meaning the same as a column of it,
per-y trials reaching only their own y, the impossible inputs (k > n, a
fractional count, a missing n) stopping the run instead of being fitted, the
exported data keeping the counts, options.trial (MATLAB kbstat's nesting
option, here options.nested) and the near miss options.trials being refused
rather than silently ignored, and the binomial's overdispersion being
pointed out in Summary.txt, since nothing else shows it -- computed from the
fit's own Pearson residuals, not the simulated ones the diagnostics leave
behind, which made it vary between runs.

Needs R + glmmTMB.

Run:  python3 tests/test_binomial_n.py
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

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from kbstatpy.kbstat import Kbstat                 # noqa: E402
from kbstatpy.options import KbstatOptions         # noqa: E402

OUT = '/tmp/kbstatpy_binomial_n'


def toy(seed=3):
    """Successes out of 5..15 trials, the probability varying between rows
    (beta-distributed) on top of a subject effect, so the binomial is
    overdispersed and the beta-binomial is the right model. Group B succeeds
    more often, many of its rows at the ceiling n."""
    rng = np.random.default_rng(seed)
    rows = []
    for s in range(20):
        u = rng.normal(scale=0.5)
        for grp, b in (('A', 0.3), ('B', 1.1)):
            for _ in range(3):
                n = int(rng.integers(5, 16))
                p = 1 / (1 + np.exp(-(b + u)))
                p = rng.beta(p * 6, (1 - p) * 6)
                rows.append({'subject': f's{s}', 'grp': grp, 'n': n,
                             'hits': rng.binomial(n, p),
                             'hits10': rng.binomial(10, p),
                             'ten': 10})
    return pd.DataFrame(rows)


def run(data=None, **kw):
    if os.path.isdir(OUT):
        shutil.rmtree(OUT)
    os.makedirs(OUT)
    csv = os.path.join(OUT, 'toy.csv')
    (toy() if data is None else data).to_csv(csv, index=False)
    o = KbstatOptions()
    o.x_within = 'none'   # this test is about the (1 | id) structure of before 3.0
    o.in_file, o.out_dir, o.figure_display = csv, OUT, 'save_only'
    o.save_script = False
    o.y, o.x, o.id, o.binomial_n = 'hits', 'grp', 'subject', 'n'
    o.distribution = 'binomial'
    for k, v in kw.items():
        setattr(o, k, v)
    k = Kbstat(o)
    with warnings.catch_warnings():
        warnings.simplefilter('ignore')
        k.run()
    return k


def result(k, y='hits'):
    return next(r for r in k.output.results if r.y == y)


def odds_ratio(k, y='hits'):
    return float(result(k, y).posthoc['grp']['ratio'].iloc[0])


def direct(family):
    """A / B odds ratio, logLik and sigma from glmmTMB on cbind(k, n - k)."""
    with localconverter(ro.default_converter + pandas2ri.converter):
        ro.globalenv['kb_trials_toy'] = toy()
    out = ro.r(f"""
        local({{
          m <- glmmTMB::glmmTMB(cbind(hits, n - hits) ~ grp + (1 | subject),
                                family = {family}, data = kb_trials_toy)
          c(summary(pairs(emmeans::emmeans(m, ~ grp, type = 'response')))$odds.ratio,
            as.numeric(logLik(m)), sigma(m))
        }})""")
    return [float(v) for v in out]


def test_binomial_matches_direct_glmmtmb():
    k = run()
    ref_or, ref_ll, _ = direct('binomial')
    assert abs(odds_ratio(k) - ref_or) < 1e-4, (odds_ratio(k), ref_or)
    assert abs(k.logLik - ref_ll) < 1e-4, (k.logLik, ref_ll)


def test_beta_binomial_matches_direct_glmmtmb():
    k = run(distribution='beta_binomial')
    ref_or, ref_ll, ref_phi = direct('betabinomial')
    assert abs(odds_ratio(k) - ref_or) < 1e-4, (odds_ratio(k), ref_or)
    assert abs(k.logLik - ref_ll) < 1e-4, (k.logLik, ref_ll)
    assert abs(k._betabinomial_phi() - ref_phi) < 1e-3 * ref_phi, (k._betabinomial_phi(), ref_phi)
    assert 'Beta-binomial phi' in result(k).summary


def test_trials_change_the_model():
    """Without the weights, the proportions would be fitted as if each were a
    single trial: same odds ratio near enough, but a different likelihood."""
    k = run()
    _, ref_ll, _ = direct('binomial')
    assert np.isfinite(k.logLik) and abs(k.logLik - ref_ll) < 1e-4
    # A proportion fitted as one trial has a logLik several times smaller in
    # magnitude; this is what the test would see if n were dropped.
    assert k.logLik < -150, k.logLik


def test_synonym_and_formula_spelling():
    k1 = run(distribution='betabinomial')
    assert k1.options.distribution == 'beta_binomial', k1.options.distribution
    k2 = run(x='', id='', binomial_n='', distribution='beta_binomial',
             formula='cbind(hits, n - hits) ~ grp + (1 | subject)')
    assert k2.options.binomial_n == 'n', k2.options.binomial_n
    assert abs(odds_ratio(k2) - odds_ratio(k1)) < 1e-6
    assert 'cbind(hits, n - hits)' in result(k2).summary


def test_constant_trials_equal_a_column():
    a = run(y='hits10', binomial_n=10)
    b = run(y='hits10', binomial_n='ten')
    assert abs(a.logLik - b.logLik) < 1e-8 and abs(odds_ratio(a, 'hits10') - odds_ratio(b, 'hits10')) < 1e-8


def test_per_y_trials_reach_only_their_y():
    k = run(y='hits, hits10', binomial_n=['n', 10])
    single = run(y='hits10', binomial_n=10)
    assert abs(odds_ratio(k, 'hits10') - odds_ratio(single, 'hits10')) < 1e-8
    assert abs(odds_ratio(k, 'hits') - odds_ratio(run(), 'hits')) < 1e-8


def test_tables_show_proportions_and_export_keeps_counts():
    k = run()
    stats = result(k).statistics
    stats = stats.to_pandas() if hasattr(stats, 'to_pandas') else stats
    d = toy()
    obs = (d['hits'] / d['n']).groupby(d['grp']).mean()
    for _, row in stats.iterrows():
        assert abs(row['mean'] - obs[row['grp']]) < 1e-9, (row['mean'], obs[row['grp']])
    data = result(k).data
    assert (data['hits'].values == d['hits'].values).all(), 'exported y must be the counts'
    assert np.allclose(data['hits_proportion'], d['hits'] / d['n'])
    assert not any(c.startswith('.kbstat') for c in data.columns), list(data.columns)


def test_overdispersion_is_pointed_out():
    binom = result(run()).summary
    bb = result(run(distribution='beta_binomial')).summary
    assert "Consider\n  distribution = 'beta_binomial'" in binom, binom
    # Pinned on the data the threshold was set from (lme4's cbpp, Demo 23).
    cb = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                      'demos', 'data', 'cbpp.csv')
    k = run(data=pd.read_csv(cb), y='incidence', binomial_n='size', x='period', id='herd')
    summary = result(k, 'incidence').summary
    # The ratio must come from the fit's Pearson residuals. It was first read
    # from self.model.residuals, which the diagnostics replace with simulated
    # DHARMa residuals, and so gave 1.21 or 1.41 depending on what ran before;
    # this test runs after other fits, which is when that showed.
    assert 'Pearson chi^2/df): 1.24;' in summary, summary
    assert "distribution = 'beta_binomial'" in summary
    assert 'Binomial dispersion' not in bb


def test_diagnostic_axis_names_the_residuals_drawn():
    """glmmTMB has no deviance residuals for betabinomial; the panels fall
    back to Pearson, and the axis said 'Deviance residuals' regardless."""
    for dist, label in (('binomial', 'Deviance residuals'),
                        ('beta_binomial', 'Pearson residuals')):
        fig = result(run(distribution=dist)).fig_diagnostics
        got = fig.axes[2].get_ylabel()
        assert got == label, (dist, got)


def test_impossible_inputs_are_errors():
    d = toy()
    over = d.copy()
    over.loc[0, 'hits'] = over.loc[0, 'n'] + 1
    frac = d.copy()
    frac['hits'] = frac['hits'].astype(float)
    frac.loc[0, 'hits'] = 2.5
    gap = d.copy()
    gap['n'] = gap['n'].astype(float)
    gap.loc[0, 'n'] = np.nan
    cases = ((dict(data=over), 'more successes than trials'),
             (dict(data=frac), 'whole number of successes'),
             (dict(data=gap), 'no number of trials'),
             (dict(binomial_n='nn'), 'neither a column'),
             (dict(binomial_n=0), 'at least 1'),
             (dict(distribution='poisson'), "Use 'binomial' or 'beta_binomial'"),
             (dict(binomial_n='', distribution='beta_binomial'), 'needs options.binomial_n'),
             (dict(y_transform='log(y)'), 'cannot be combined'),
             (dict(x='', id='', binomial_n='', formula='cbind(hits, misses) ~ grp'), 'cbind(y, n - y)'),
             (dict(x='', id='', binomial_n='ten',
                   formula='cbind(hits, n - hits) ~ grp + (1 | subject)'), 'one place only'),
             # MATLAB kbstat's nesting option, and the near miss of binomial_n:
             # an unknown name is otherwise kept without a word.
             (dict(trial='rep'), 'options.nested'),
             (dict(binomial_n='', trials='n'), 'options.binomial_n'))
    for kw, word in cases:
        try:
            run(**kw)
        except ValueError as e:
            assert word in str(e), (kw.keys(), e)
        else:
            raise AssertionError(f'{ {k: v for k, v in kw.items() if k != "data"} } must be rejected')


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
