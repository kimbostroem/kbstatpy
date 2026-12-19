#!/usr/bin/env python3
"""Tests for distribution = 'ordinal' (cumulative link models via ordinal::clmm / clm).

An outcome with ordered categories -- a 1-5 rating, "never / sometimes /
often" -- had no model of its own. The guarded failure mode: the choices
were a normal model on the codes (equal spacing assumed, predictions off the
scale), a binomial after splitting the scale in two (information thrown
away), or nothing, for text categories. Guarded here:

  * the ANOVA, the expected categories and the post-hoc z equal a direct
    ordinal::clmm fit with the same coding, and the post-hoc ratio is the
    odds ratio exp(latent contrast);
  * the per-observation category probabilities that the fitted values and
    the DHARMa simulation rest on equal clmm's own (the probability of the
    observed category), for intercepts, slopes and crossed grouping factors
    -- the first version read them from clmm's Zt/ranef slots, which did not
    line up for a slope plus a second factor and gave probabilities off by 0.47;
  * text categories are coded in the order of options.y_levels, Data.csv
    keeps the labels, and text without y_levels, an unknown label and fewer
    than three categories stop with a message instead of a wrong order; a
    listed category that never occurs is left out with a warning, since
    clmm drops it and renumbers the rest, shifting every label after it;
  * without random effects the model is ordinal::clm;
  * the SMD is the latent-scale d, |contrast| / sqrt(random variances + pi^2/3);
  * Probabilities.csv sums to one per cell, and the proportional-odds test
    equals ordinal::nominal_test;
  * the options an ordinal model cannot honour are refused, not ignored.

Needs R + ordinal, emmeans, DHARMa.

Run:  python3 tests/test_ordinal.py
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

OUT = '/tmp/kbstatpy_ordinal'
WINE = os.path.join(ROOT, 'demos', 'data', 'wine.csv')
LABELS = ['none', 'slight', 'moderate', 'strong', 'extreme']


def _opts(name, **kw):
    o = KbstatOptions()
    o.x_within = 'none'   # this test is about the (1 | id) structure of before 3.0
    o.in_file, o.out_dir, o.figure_display = WINE, os.path.join(OUT, name), 'save_only'
    o.y, o.x, o.id, o.distribution = 'rating', 'temp, contact', 'judge', 'ordinal'
    o.posthoc_compare = 'temp'
    for k, v in kw.items():
        setattr(o, k, v)
    return o


def _run(o, save=False):
    k = Kbstat(o)
    with warnings.catch_warnings():
        warnings.simplefilter('ignore')
        k.run_save() if save else k.run()
    return k


def _r_reference(formula, rhs_factors=('temp', 'contact')):
    """Fit clmm directly in R on wine.csv with contr.sum coding."""
    d = pd.read_csv(WINE)
    with localconverter(ro.default_converter + pandas2ri.converter):
        ro.globalenv['ref_d'] = pandas2ri.py2rpy(d)
    ro.r('suppressMessages({library(ordinal); library(emmeans)})')
    ro.r('ref_d$rating <- factor(ref_d$rating, levels = 1:5, ordered = TRUE)')
    for f in rhs_factors:
        ro.r(f'ref_d${f} <- as.factor(ref_d${f}); contrasts(ref_d${f}) <- contr.sum(2)')
    fn = 'clmm' if '|' in formula else 'clm'
    ro.r(f'ref_m <- {fn}({formula}, data = ref_d)')


def _rdf(expr):
    with localconverter(ro.default_converter + pandas2ri.converter):
        return ro.conversion.rpy2py(ro.r(f'as.data.frame({expr})'))


def setup_module():
    if os.path.isdir(OUT):
        shutil.rmtree(OUT)
    os.makedirs(OUT)


# --- agreement with ordinal::clmm -------------------------------------------

def test_anova_emm_posthoc_equal_clmm():
    k = _run(_opts('full'))
    _r_reference('rating ~ temp * contact + (1 | judge)')
    jt = _rdf('joint_tests(ref_m)')
    an = k.anova_table
    for term in ('temp', 'contact', 'temp:contact'):
        ours = float(an.loc[an['Term'] == term, 'Chisq'].iloc[0])
        ref = float(jt.loc[jt['model term'] == term, 'Chisq'].iloc[0])
        assert abs(ours - ref) < 1e-3, (term, ours, ref)
    emm = _rdf('emmeans(ref_m, ~ temp * contact, mode = "mean.class")')
    st = k.statistics_table
    for _, r in emm.iterrows():
        row = st[(st['temp'] == r['temp']) & (st['contact'] == r['contact'])]
        assert abs(float(row['emm'].iloc[0]) - r['mean.class']) < 1e-4, (r, row)
    ph = k.posthoc_table
    cmp = _rdf('pairs(emmeans(ref_m, ~ temp, at = list(contact = "no")))')
    row = ph[ph['contact'] == 'no'].iloc[0]
    assert abs(row['t'] - cmp['z.ratio'].iloc[0]) < 1e-4, (row['t'], cmp)
    assert abs(row['ratio'] - np.exp(cmp['estimate'].iloc[0])) < 1e-5, (row['ratio'], cmp)


def test_probabilities_equal_clmm_fitted_for_several_structures():
    from kbstatpy._clmm import Clmm
    d = pd.read_csv(WINE)
    d['temp'] = pd.Categorical(d['temp'])
    d['contact'] = pd.Categorical(d['contact'])
    for formula in ('rating ~ temp * contact + (1 | judge)',
                    'rating ~ temp + (1 + temp | judge)',
                    'rating ~ temp * contact + (1 + contact | judge) + (1 | bottle)',
                    'rating ~ temp + (1 | judge:contact)',
                    'rating ~ temp * contact'):
        m = Clmm(formula, d, n_levels=5)
        m._pending_contrasts = {'temp': 'contr.sum', 'contact': 'contr.sum'}
        with warnings.catch_warnings():
            warnings.simplefilter('ignore')
            m.fit()
        p_obs = m.probs[np.arange(len(d)), d['rating'].to_numpy() - 1]
        fitted = np.asarray(ro.r('fitted')(m.r_model), dtype=float)
        assert np.max(np.abs(p_obs - fitted)) < 1e-10, (formula, np.max(np.abs(p_obs - fitted)))
        assert np.allclose(m.probs.sum(axis=1), 1.0), formula


def test_without_random_effects_it_is_clm():
    o = _opts('clm')
    o.id = ''
    k = _run(o)
    _r_reference('rating ~ temp * contact')
    jt = _rdf('joint_tests(ref_m)')
    ours = float(k.anova_table.loc[k.anova_table['Term'] == 'temp', 'Chisq'].iloc[0])
    assert abs(ours - float(jt.loc[jt['model term'] == 'temp', 'Chisq'].iloc[0])) < 1e-3
    assert 'ordinal::clm)' in k._summary_text()


def test_smd_is_latent_d():
    k = _run(_opts('smd'))
    var_judge = next(v for g, _, v in k._variance_components() if g == 'judge')
    sd = np.sqrt(var_judge + np.pi ** 2 / 3)
    row = k.posthoc_table[k.posthoc_table['contact'] == 'no'].iloc[0]
    assert abs(row['SMD'] - abs(np.log(row['ratio'])) / sd) < 1e-6, (row['SMD'], sd)


# --- categories ---------------------------------------------------------------

def _text_csv():
    d = pd.read_csv(WINE)
    d['bitter'] = d['rating'].map(dict(enumerate(LABELS, 1)))
    path = os.path.join(OUT, 'wine_text.csv')
    os.makedirs(OUT, exist_ok=True)
    d.to_csv(path, index=False)
    return path


def test_text_categories_follow_y_levels():
    path = _text_csv()
    o = _opts('text', in_file=path, y='bitter', y_levels=', '.join(LABELS))
    k = _run(o, save=True)
    ref = _run(_opts('numeric'))
    assert np.allclose(k.anova_table['Chisq'], ref.anova_table['Chisq']), k.anova_table
    data = pd.read_csv(os.path.join(OUT, 'text', 'bitter', 'Data.csv'))
    assert set(data['bitter']) == set(LABELS), data.head()
    assert (data['bitter_code'] == data['bitter'].map({l: i for i, l in enumerate(LABELS, 1)})).all()
    pr = pd.read_csv(os.path.join(OUT, 'text', 'bitter', 'Probabilities.csv'))
    assert list(pr['category'][:5]) == LABELS, pr.head()
    assert np.allclose(pr.groupby(['temp', 'contact'])['prob'].sum(), 1.0), pr
    s = k._summary_text()
    assert '1 = none, 2 = slight' in s, s[:800]
    fig = k.fig_data['temp'] if isinstance(k.fig_data, dict) else k.fig_data
    assert [t.get_text() for t in fig.axes[0].get_yticklabels()] == LABELS


def test_reversed_y_levels_reverse_the_effect():
    path = _text_csv()
    k = _run(_opts('rev', in_file=path, y='bitter', y_levels=', '.join(LABELS[::-1])))
    ref = _run(_opts('fwd', in_file=path, y='bitter', y_levels=', '.join(LABELS)))
    r1 = k.posthoc_table[k.posthoc_table['contact'] == 'no']['ratio'].iloc[0]
    r2 = ref.posthoc_table[ref.posthoc_table['contact'] == 'no']['ratio'].iloc[0]
    assert abs(r1 * r2 - 1) < 1e-4, (r1, r2)


def test_a_category_that_never_occurs_is_left_out():
    # clmm drops an empty category and renumbers the rest; the labels after
    # the gap then named the wrong categories.
    path = _text_csv()
    levels = ['none', 'slight', 'unused', 'moderate', 'strong', 'extreme']
    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter('always')
        k = Kbstat(_opts('gap', in_file=path, y='bitter', y_levels=', '.join(levels)))
        k.run()
    assert any("['unused']" in str(x.message) for x in w), [str(x.message) for x in w]
    assert k._ordinal_levels == LABELS, k._ordinal_levels
    ref = _run(_opts('nogap'))
    assert np.allclose(k.anova_table['Chisq'], ref.anova_table['Chisq'])


def _raises(o, needle):
    try:
        _run(o)
    except ValueError as e:
        assert needle in str(e), str(e)
        return
    raise AssertionError(f'no error, expected one containing {needle!r}')


def test_text_without_y_levels_is_refused():
    _raises(_opts('nolevels', in_file=_text_csv(), y='bitter'), 'options.y_levels')


def test_unknown_category_is_refused():
    _raises(_opts('unknown', in_file=_text_csv(), y='bitter',
                  y_levels='none, slight, moderate, strong'), "['extreme']")


def test_two_categories_are_refused():
    _raises(_opts('two', constraints='rating in [2, 3]'), 'at least three categories')


def test_unsupported_options_are_refused():
    _raises(_opts('offset', offset='bottle'), 'options.offset')
    _raises(_opts('cmp', model_comparison=True), 'options.model_comparison')
    _raises(_opts('diag', slope='temp', slope_correlated=False), 'slope_correlated = False')
    _raises(_opts('icept', x=''), "needs a factor (x) or a covariate")
    _raises(_opts('link', link='log'), "not a link of the ordinal model")


# --- the rest of the output -------------------------------------------------------

def test_nominal_test_and_dharma():
    k = _run(_opts('po'))
    _r_reference('rating ~ temp * contact')
    nt = _rdf('nominal_test(ref_m)')
    ours = k.nominal_test_table.set_index('term')
    assert abs(ours.loc['temp', 'LRT'] - nt.loc['temp', 'LRT']) < 1e-4, (ours, nt)
    assert not np.isfinite(ours.loc['temp:contact', 'df'])
    s = k._summary_text()
    assert 'temp:contact         not tested (interaction)' in s, s
    assert 'DHARMa quantile residuals' in s, s[s.find('DIAGNOSTICS'):][:400]


def test_per_y_distribution_mixes_ordinal_and_normal():
    o = _opts('multi', y='rating, bottle', distribution='ordinal, normal')
    k = Kbstat(o)
    with warnings.catch_warnings():
        warnings.simplefilter('ignore')
        out = k.run()
    fams = [r.summary.split('Distribution           : ')[1].split('\n')[0] for r in out.results]
    assert fams == ['ordinal', 'normal'], fams
    assert out.results[0].probabilities is not None and out.results[1].probabilities is None


if __name__ == '__main__':
    setup_module()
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
