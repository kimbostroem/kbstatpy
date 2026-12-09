#!/usr/bin/env python3
"""Repeated-measures correlation: agreement with R's rmcorr, df per level, warnings.

The guarded failure mode: up to 1.x, correlate() ignored options.id. Rows that
were repeated measurements of a few people -- 12 participants, 6 measurements each,
~127 strides per measurement -- were correlated as if every row were an independent
person, with df = N - 2 in the thousands. The r then mixes between-person
differences with within-person covariation (they can have opposite signs), and
the p-value is wildly optimistic. Nothing flagged it: the numbers look like any
other correlation table, and the per-person change scores analysed that way
came out "significant".

With options.id set, correlate() now computes the repeated-measures
correlation (Bakdash & Marusich 2017). What is checked here:

* r, df, p and the 95 % CI agree with R's rmcorr package (0.7.0) on its own
  reference datasets. The reference values are stored below, so the test does
  not need rmcorr installed; when it is, they are recomputed live too.
* a nested id ('subject/measurement') gives each level its own df: between subjects
  n - 2 on subject means, within subject measurements - subjects - 1 on measurement means,
  within measurement rows - measurements - 1 on the rows; a categorical control costs one
  df per level beyond the first.
* the main within-subject r equals an independent dummy-regression rmcorr on
  the measurement means (the construction R's rmcorr uses).
* the summary carries the warnings: the within-measurement p is optimistic, a
  single-level id on repeated cells (detected through options.x) warns and
  suggests nesting, a large family suggests correlation_target.
* one row per id falls back to plain Pearson; Spearman with id is refused.
* Holm and FDR agree with R's p.adjust.

Run:  python3 tests/test_rmcorr.py
"""
import os
import sys
import tempfile
import warnings

import matplotlib
matplotlib.use('Agg')

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from kbstatpy.kbstat import Kbstat            # noqa: E402
from kbstatpy.options import KbstatOptions    # noqa: E402
from kbstatpy import _rmcorr as rc            # noqa: E402

DATA = os.path.join(ROOT, 'tests', 'data')

# rmcorr 0.7.0: rmcorr(participant, measure1, measure2, dataset), analytic CI.
# (file, participant, measure1, measure2): r, df, p, CI low, CI high
REFERENCE = {
    ('bland1995', 'Subject', 'pH', 'PaCO2'):
        (-0.506769742233059, 38, 0.000847108109129015,
         -0.706714636385943, -0.231863119756672),
    ('gilden2010', 'sub', 'rt', 'acc'):
        (-0.406097032147335, 32, 0.0171687138102666,
         -0.654395806140290, -0.078745271980745),
    ('raz2005', 'Participant', 'Age', 'Volume'):
        (-0.704407698491735, 71, 3.56100688170173e-12,
         -0.804153005730638, -0.566080004181607),
    ('marusich2016_exp2', 'Pair', 'HVT_capture', 'MARS'):
        (-0.589047111584906, 55, 1.4349287315252e-06,
         -0.736562305321385, -0.388038116216170),
}


def correlate(data, **opts):
    o = KbstatOptions()
    o.figure_display = 'save_only'
    for k, v in opts.items():
        setattr(o, k, v)
    kb = Kbstat(o)
    kb.data = data.copy()
    kb._normalize_options()
    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter('always')
        res = kb.correlate()
    import matplotlib.pyplot as plt
    plt.close('all')
    return res, [str(x.message) for x in w]


def nested_data(S=8, T=4, C=15, seed=3):
    """S subjects x T measurements x C cycles; measurement = condition (T levels)."""
    rng = np.random.default_rng(seed)
    rows = []
    for s in range(S):
        a = rng.normal()
        for t in range(T):
            u = rng.normal()
            for c in range(C):
                e = rng.normal()
                rows.append(dict(subject=f's{s}', measurement=t, side=('L', 'R', 'B')[t % 3],
                                 x=a + u + e, y=-a + 0.6 * u + 0.4 * e + rng.normal(),
                                 w=rng.normal() + 0.5 * u))
    return pd.DataFrame(rows)


def rmcorr_by_dummies(df, part, m1, m2):
    """rmcorr as R computes it: lm(m2 ~ Participant + m1), r = sign(b) *
    sqrt(SS_m1 / (SS_m1 + SS_res)). Independent of kbstatpy's demeaning."""
    D = pd.get_dummies(df[part].astype(str), dtype=float).to_numpy()
    y, x = df[m2].to_numpy(float), df[m1].to_numpy(float)
    full = np.column_stack([D, x])
    b, *_ = np.linalg.lstsq(full, y, rcond=None)
    rss_full = ((y - full @ b) ** 2).sum()
    b0, *_ = np.linalg.lstsq(D, y, rcond=None)
    rss_red = ((y - D @ b0) ** 2).sum()
    ss = rss_red - rss_full
    return np.sign(b[-1]) * np.sqrt(ss / (ss + rss_full)), len(y) - D.shape[1] - 1


# --- agreement with R's rmcorr ------------------------------------------------

def test_core_matches_rmcorr_exactly():
    for (f, g, a, b), (r, df, p, lo, hi) in REFERENCE.items():
        d = pd.read_csv(os.path.join(DATA, f'rmcorr_{f}.csv')).dropna(subset=[a, b])
        o = rc.resid_corr(d[a], d[b], rc.group_codes(d, [g]))
        assert o['df'] == df, (f, o['df'], df)
        assert abs(o['r'] - r) < 1e-10, (f, o['r'], r)
        assert abs(o['p'] - p) < 1e-8 * max(p, 1e-12) + 1e-14, (f, o['p'], p)
        assert abs(o['CI_low'] - lo) < 1e-9 and abs(o['CI_high'] - hi) < 1e-9, (f, o)


def test_correlate_reports_rmcorr_values():
    for (f, g, a, b), (r, df, p, lo, hi) in REFERENCE.items():
        d = pd.read_csv(os.path.join(DATA, f'rmcorr_{f}.csv'))
        res, _ = correlate(d, correlation=[a, b], id=g)
        row = res.correlation_table.iloc[0]
        assert abs(row['r'] - r) < 1e-4 and int(row['df']) == df, (f, row)
        assert abs(row['p'] - p) < 1e-8 * p + 1e-14, (f, row['p'], p)
        assert abs(row['CI_low'] - lo) < 1e-4 and abs(row['CI_high'] - hi) < 1e-4, (f, row)
        assert 'r_between' in res.correlation_table.columns


def test_live_against_r_rmcorr_if_installed():
    import rpy2.robjects as ro
    # as.numeric: a bare logical from requireNamespace comes back as None here.
    if not float(ro.r('as.numeric(requireNamespace("rmcorr", quietly = TRUE))')[0]):
        print('      (rmcorr not installed in R; stored reference values only)')
        return
    for (f, g, a, b), _ in REFERENCE.items():
        path = os.path.join(DATA, f'rmcorr_{f}.csv').replace('\\', '/')
        out = ro.r(f'''local({{ d <- read.csv("{path}"); d${g} <- factor(d${g})
            x <- rmcorr::rmcorr("{g}", "{a}", "{b}", d)
            c(x$r, x$df, x$p, x$CI) }})''')
        d = pd.read_csv(path).dropna(subset=[a, b])
        o = rc.resid_corr(d[a], d[b], rc.group_codes(d, [g]))
        assert np.allclose([o['r'], o['df'], o['p'], o['CI_low'], o['CI_high']],
                           list(out), rtol=1e-8, atol=1e-12), (f, o, list(out))


# --- nested id: one r and one df per level -------------------------------------

def test_nested_levels_have_their_own_df():
    S, T, C = 8, 4, 15
    d = nested_data(S, T, C)
    res, _ = correlate(d, correlation='x, y', id='subject/measurement')
    row = res.correlation_table.iloc[0]
    assert int(row['df_between']) == S - 2, row['df_between']
    assert int(row['n_between']) == S
    assert int(row['df']) == S * T - S - 1, row['df']
    assert int(row['n']) == S * T
    assert int(row['df_within_measurement']) == S * T * C - S * T - 1, row['df_within_measurement']
    assert int(row['n_within_measurement']) == S * T * C


def test_main_level_is_rmcorr_on_measurement_means():
    d = nested_data()
    res, _ = correlate(d, correlation='x, y', id='subject/measurement')
    means = d.groupby(['subject', 'measurement'], as_index=False)[['x', 'y']].mean()
    r, df = rmcorr_by_dummies(means, 'subject', 'x', 'y')
    row = res.correlation_table.iloc[0]
    assert abs(row['r'] - r) < 1e-4 and int(row['df']) == df, (row['r'], r)
    sm = d.groupby('subject')[['x', 'y']].mean()
    assert abs(row['r_between'] - np.corrcoef(sm.x, sm.y)[0, 1]) < 1e-4
    rt, dft = rmcorr_by_dummies(d.assign(cell=d.subject + '_' + d.measurement.astype(str)),
                                'cell', 'x', 'y')
    assert abs(row['r_within_measurement'] - rt) < 1e-4 and int(row['df_within_measurement']) == dft


def test_categorical_control_costs_one_df_per_extra_level():
    S, T, C = 8, 4, 15
    d = nested_data(S, T, C)
    res, _ = correlate(d, correlation='x, y', id='subject/measurement',
                       correlation_control='side')
    row = res.correlation_table.iloc[0]
    # side has 3 levels -> 2 dummy columns. They vary within subject, so the
    # main level pays 2 df. Every subject has the same mix of sides, so the
    # subject means of the dummies are constant and the between level pays
    # nothing; within a measurement side is constant and costs nothing either.
    assert int(row['df']) == S * T - S - 1 - 2, row['df']
    assert int(row['df_between']) == S - 2, row['df_between']
    assert int(row['df_within_measurement']) == S * T * C - S * T - 1, row['df_within_measurement']
    means = d.groupby(['subject', 'measurement', 'side'], as_index=False)[['x', 'y']].mean()
    D = pd.get_dummies(means.side, drop_first=True, dtype=float)
    S_ = pd.get_dummies(means.subject, dtype=float)
    Z = np.column_stack([S_, D])
    ex = means.x - Z @ np.linalg.lstsq(Z, means.x, rcond=None)[0]
    ey = means.y - Z @ np.linalg.lstsq(Z, means.y, rcond=None)[0]
    assert abs(row['r'] - np.corrcoef(ex, ey)[0, 1]) < 1e-4


# --- the summary's warnings ----------------------------------------------------

def test_within_measurement_level_is_flagged_optimistic():
    res, _ = correlate(nested_data(), correlation='x, y', id='subject/measurement')
    assert 'within-measurement level is optimistic' in res.summary, res.summary
    assert 'autocorrelated' in res.summary
    assert '(1 + x | subject)' in res.summary


def test_single_level_id_with_repeated_cells_warns():
    d = nested_data()
    res, w = correlate(d, correlation='x, y', id='subject', x='measurement')
    assert any('Rows repeat within subject x measurement' in m for m in w), w
    assert "id = 'subject/measurement'" in res.summary, res.summary


def test_single_level_id_without_x_states_rows_and_suggests_nesting():
    d = nested_data()
    res, w = correlate(d, correlation='x, y', id='subject')
    assert 'Rows used: 480 of 480, from 8 subjects' in res.summary, res.summary
    assert 'use a nested id' in res.summary
    assert not any('Rows repeat' in m for m in w)


def test_large_family_suggests_target():
    rng = np.random.default_rng(0)
    d = pd.DataFrame(rng.normal(size=(40, 12)), columns=[f'v{i}' for i in range(12)])
    res, _ = correlate(d, correlation=list(d.columns))
    assert 'across 66 pair(s)' in res.summary, res.summary
    assert 'correlation_target' in res.summary
    res, _ = correlate(d, correlation=list(d.columns), correlation_target='v0')
    assert len(res.correlation_table) == 11
    assert set(res.correlation_table.var_1.where(res.correlation_table.var_1 == 'v0',
                                                 res.correlation_table.var_2)) == {'v0'}


# --- fallback and refusal ------------------------------------------------------

def test_one_row_per_id_falls_back_to_pearson():
    from scipy.stats import pearsonr
    rng = np.random.default_rng(1)
    d = pd.DataFrame({'pid': range(30), 'a': rng.normal(size=30)})
    d['b'] = d.a + rng.normal(size=30)
    res, _ = correlate(d, correlation='a, b', id='pid')
    t = res.correlation_table
    r, p = pearsonr(d.a, d.b)
    assert abs(t.r.iloc[0] - r) < 1e-4 and abs(t.p.iloc[0] - p) < 1e-10
    assert int(t.df.iloc[0]) == 28
    assert 'r_between' not in t.columns
    assert 'one row' in res.summary and 'plain Pearson' in res.summary


def test_spearman_with_id_is_refused():
    try:
        correlate(nested_data(), correlation='x, y', id='subject',
                  correlation_method='spearman')
    except ValueError as e:
        assert 'mixed model' in str(e), e
    else:
        raise AssertionError('Spearman with options.id must raise')


# --- partial default, correction ----------------------------------------------

def test_partial_is_off_with_id_and_on_without():
    d = nested_data()
    res, _ = correlate(d, correlation='x, y, w', id='subject/measurement')
    assert res.partial_table is None
    res, _ = correlate(d, correlation='x, y, w', id='subject/measurement',
                       correlation_partial=True)
    assert res.partial_table is not None
    res, _ = correlate(d, correlation='x, y, w')
    assert res.partial_table is not None


def test_corrections_match_r_p_adjust():
    import rpy2.robjects as ro
    p = np.array([0.001, 0.04, 0.03, np.nan, 0.2, 0.012])
    ok = ~np.isnan(p)
    for ours, theirs in (('holm', 'holm'), ('fdr', 'BH')):
        ref = np.array(ro.r['p.adjust'](ro.FloatVector(p[ok]), method=theirs))
        got = rc.p_adjust(p, ours)
        assert np.isnan(got[3]) and np.allclose(got[ok], ref), (ours, got, ref)
    assert np.allclose(rc.p_adjust(p, 'none')[ok], p[ok])


def test_holm_is_the_default_and_drives_the_stars():
    rng = np.random.default_rng(5)
    d = pd.DataFrame(rng.normal(size=(25, 5)), columns=list('abcde'))
    d['b'] = d.a * 0.45 + rng.normal(size=25)
    res, _ = correlate(d, correlation=list('abcde'))
    t = res.correlation_table
    assert np.allclose(t.p_adj, rc.p_adjust(t.p, 'holm'))
    for _, row in t.iterrows():
        assert (row.significance == 'n.s.') == (row.p_adj >= 0.05), row


def run():
    tests = [(n, f) for n, f in globals().items() if n.startswith('test_') and callable(f)]
    failed = 0
    for name, fn in tests:
        try:
            fn()
            print(f'PASS  {name}')
        except Exception as e:     # noqa: BLE001
            failed += 1
            print(f'FAIL  {name}\n      {type(e).__name__}: {e}')
    print(f'\n{len(tests) - failed} passed, {failed} failed')
    return failed


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='kbstatpy_rmcorr_'):
        sys.exit(1 if run() else 0)
