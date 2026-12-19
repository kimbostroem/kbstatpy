#!/usr/bin/env python3
"""Every tested effect has a confidence interval.

The guarded failure mode: the output gave intervals only for the estimated
marginal means and the pairwise differences. An ANOVA term had F, p and
partial eta-squared, and nothing else, so a non-significant interaction could
be read only as "no effect" -- the output did not say how large an effect the
data still allowed. That is the reading statistics teaching most wants to
prevent, and nothing flagged it, because every number shown was correct.

Two additions are checked here:

1. Anova.csv carries etaSqp_CI95_lower/upper, from the noncentral F with the
   test's own df1/df2. Checked against R's effectsize::F_to_eta2(...,
   alternative = "two.sided") at fixed values, and for a multi-df interaction.

2. Posthoc_interaction.csv gives the interaction contrasts (differences of
   differences) of every two-way interaction of factors. Checked against
   emmeans::contrast(interaction = c("pairwise", "revpairwise")) on the same model, against the
   difference of differences of the cell means worked out by hand on
   ToothGrowth, against the ANOVA row in a 2 x 2 design (t^2 = F, same p), and
   for the row order, which is rebuilt rather than parsed from labels: a wrong
   order would attach the right numbers to the wrong levels and still look
   plausible.

3. The sign: each row is (A_1 - A_2 at B_2) - (A_1 - A_2 at B_1), so a
   positive diff is an increase from B_1 to B_2. 2.6.0 had it the other way
   round (emmeans' plain "pairwise", B_1 - B_2), which read as a decrease
   where the difference grew over the days; every number was correct, so only
   a reader comparing with the plot noticed. The contrast column writes each
   row out.

If the session-6 cycling data of the M4 course is present on this machine, the
course's acceptance check runs too; elsewhere it is skipped.

Needs R with effectsize for the comparison in test 1 (skipped without it).

Run:  python3 tests/test_effect_cis.py
"""
import contextlib
import io
import os
import sys
import tempfile
import warnings

import matplotlib
matplotlib.use('Agg')

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from kbstatpy.kbstat import Kbstat, _eta_sq_p_ci   # noqa: E402
from kbstatpy.options import KbstatOptions          # noqa: E402
import rpy2.robjects as ro                          # noqa: E402

OUT = tempfile.mkdtemp(prefix='kbstatpy_effect_cis_')
DEMO = os.path.join(KbstatOptions().demo_dir, 'data')
FAILED = []


def check(name, cond, detail=''):
    print(('PASS' if cond else 'FAIL'), name, detail)
    if not cond:
        FAILED.append(name)


def run(in_file, y, x, id_='', distribution='normal', interaction='all',
        constraints='', save=False, sub='out', alpha=0.05):
    o = KbstatOptions()
    o.x_within = 'none'   # this test is about the (1 | id) structure of before 3.0
    o.in_file = in_file
    o.out_dir = os.path.join(OUT, sub)
    o.y, o.x, o.id = y, x, id_
    o.distribution = distribution
    o.interaction = interaction
    if constraints:
        o.constraints = constraints
    o.alpha = alpha
    o.figure_display = 'save_only'
    k = Kbstat(o)
    with warnings.catch_warnings(), contextlib.redirect_stdout(io.StringIO()):
        warnings.simplefilter('ignore')
        if save:
            k.run_save()
        else:
            k.fit()
            k.anova()
            k.posthoc()
    return k


def r_model(k):
    return getattr(k.model, 'r_model', getattr(k.model, 'model_obj', None))


def test_eta_ci_values():
    """Fixed values from effectsize 1.0.2, F_to_eta2(alternative='two.sided')."""
    F = [4.282, 10.0, 2.5, 0.0]
    df1 = [1, 3, 4, 2]
    df2 = [24, 40, 60, 30]
    lo, up = _eta_sq_p_ci(F, df1, df2)
    want_lo = [0.0, 0.1724540278, 0.0, 0.0]
    want_up = [0.4112208574, 0.5908760961, 0.2783586311, 0.0]
    check('eta CI: matches effectsize at fixed values',
          np.allclose(lo, want_lo, atol=1e-6) and np.allclose(up, want_up, atol=1e-6),
          f'{np.round(lo, 6)} {np.round(up, 6)}')
    lo, up = _eta_sq_p_ci([10.0], [3], [40], level=0.90)
    check('eta CI: 90 % level matches effectsize',
          abs(lo[0] - 0.2110050516) < 1e-6 and abs(up[0] - 0.5660014338) < 1e-6,
          f'({lo[0]:.6f}, {up[0]:.6f})')
    lo, up = _eta_sq_p_ci([5.0], [2], [np.inf], n_obs=100)
    lo2, up2 = _eta_sq_p_ci([5.0], [2], [100])
    check('eta CI: df2 = Inf uses n_obs, as the point estimate does',
          lo[0] == lo2[0] and up[0] == up2[0])
    lo, up = _eta_sq_p_ci([np.nan], [1], [10])
    check('eta CI: NaN F gives NaN bounds', np.isnan(lo[0]) and np.isnan(up[0]))


def _has_effectsize():
    return bool(ro.r('isTRUE(requireNamespace("effectsize", quietly = TRUE))')[0])


def oats():
    """oats.csv with Nitrogen as labels: its numbers would make it a covariate."""
    path = os.path.join(OUT, 'oats.csv')
    if not os.path.exists(path):
        d = pd.read_csv(os.path.join(DEMO, 'oats.csv'))
        d['Nitrogen'] = 'N' + d['Nitrogen'].astype(str)
        d.to_csv(path, index=False)
    return run(path, 'yield', 'Variety, Nitrogen', 'Block')


def test_eta_ci_in_anova():
    """Multi-df interaction (Variety 3 x Nitrogen 4: 6 df) in an LMM."""
    k = oats()
    at = k.anova_table
    check('anova: CI columns follow etaSqp',
          list(at.columns[at.columns.get_loc('etaSqp'):][:3])
          == ['etaSqp', 'etaSqp_CI95_lower', 'etaSqp_CI95_upper'], list(at.columns))
    row = at[at['Term'] == 'Variety:Nitrogen'].iloc[0]
    check('anova: interaction has 6 df', abs(float(row['DF1']) - 6) < 1e-9, row['DF1'])
    # Not lower <= etaSqp <= upper: with F below about 1 the interval lies
    # below the (upward-biased) point estimate, here F = 0.211 on (6, 55)
    # gives 0.0225 and [0, 0.0051], as effectsize does too.
    ok = all(0 <= r.etaSqp_CI95_lower <= r.etaSqp_CI95_upper <= 1 for r in at.itertuples())
    check('anova: every term has 0 <= lower <= upper <= 1', ok)
    k.options.out_dir = ''
    summ = k._summary_text()
    check('anova: Summary explains an interval below etaSqp',
          'can lie below etaSqp' in summ)
    if not _has_effectsize():
        print('SKIP anova: effectsize not installed')
        return
    for r in at.itertuples():
        es = ro.r('function(f, d1, d2) as.data.frame(effectsize::F_to_eta2('
                  'f, d1, d2, alternative = "two.sided"))')(float(r.F), float(r.DF1), float(r.DF2))
        want = (float(es.rx2('CI_low')[0]), float(es.rx2('CI_high')[0]))
        check(f'anova: {r.Term} CI equals effectsize',
              abs(r.etaSqp_CI95_lower - want[0]) < 1e-6 and abs(r.etaSqp_CI95_upper - want[1]) < 1e-6,
              f'({r.etaSqp_CI95_lower:.6f}, {r.etaSqp_CI95_upper:.6f}) vs ({want[0]:.6f}, {want[1]:.6f})')


def test_toothgrowth_known():
    """supp (OJ, VC) x dose (low, medium, high), lm, 10 per cell: the
    contrast is the difference of differences of the raw cell means, and its
    SE is sqrt(4 MSE / 10)."""
    path = os.path.join(DEMO, 'toothgrowth.csv')
    k = run(path, 'len', 'supp, dose', save=True, sub='tooth')
    tbl = k.posthoc_interaction
    check('tooth: 1 x 3 contrasts', tbl is not None and len(tbl) == 3,
          None if tbl is None else len(tbl))
    d = pd.read_csv(path)
    m = d.groupby(['supp', 'dose'])['len'].mean()
    resid = d['len'] - d.groupby(['supp', 'dose'])['len'].transform('mean')
    mse = float((resid ** 2).sum() / (len(d) - 6))
    se = np.sqrt(4 * mse / 10)
    ok_est = ok_se = True
    for r in tbl.itertuples():
        s1, s2, d1, d2 = r.supp_1, r.supp_2, r.dose_1, r.dose_2
        want = (m[s1, d2] - m[s2, d2]) - (m[s1, d1] - m[s2, d1])
        ok_est &= abs(r.diff - want) < 1e-6
        ok_se &= abs(r.SE - se) < 1e-6
    check('tooth: diff is the difference of differences of the cell means', ok_est,
          tbl[['supp_1', 'supp_2', 'dose_1', 'dose_2', 'diff']].to_string())
    check('tooth: SE = sqrt(4 MSE / n), unrounded after saving', ok_se, f'{se:.4f}')
    check('tooth: df = N - cells', (tbl['df'] == 54).all())
    # A known number: OJ - VC shrinks from 5.25 at low dose to -0.08 at high,
    # a decrease of 5.33.
    lh = tbl[(tbl.dose_1 == 'low') & (tbl.dose_2 == 'high')]
    sign = 1 if lh.iloc[0].supp_1 == 'OJ' else -1
    check('tooth: (OJ - VC | high) - (OJ - VC | low) = -5.33',
          abs(sign * float(lh.iloc[0]['diff']) + 5.33) < 1e-9, lh.iloc[0]['diff'])
    r = lh.iloc[0]
    check('tooth: contrast column writes the row out',
          r['contrast'] == f'({r.supp_1} - {r.supp_2})@high - ({r.supp_1} - {r.supp_2})@low',
          r['contrast'])
    lo, hi = (float(v) for v in tbl.iloc[0]['diffCI'].strip('()').split(','))
    check('tooth: diffCI brackets diff', lo < tbl.iloc[0]['diff'] < hi)
    files = os.listdir(os.path.join(OUT, 'tooth', 'len'))
    check('tooth: Posthoc_interaction.csv written', 'Posthoc_interaction.csv' in files, files)
    summ = open(os.path.join(OUT, 'tooth', 'len', 'Summary.txt')).read()
    check('tooth: Summary has the interaction block',
          'INTERACTION CONTRASTS (differences of differences)' in summ)
    check('tooth: Summary ANOVA shows the CI', 'etaSqp_CI95_upper' in summ)


def test_against_emmeans():
    """Variety (3) x Nitrogen (4) in an LMM: 3 x 6 = 18 contrasts, every
    estimate, SE, df, CI and Holm-corrected p as emmeans gives them, and each
    attached to the right levels."""
    k = oats()
    tbl = k.posthoc_interaction
    check('oats: 18 contrasts', tbl is not None and len(tbl) == 18,
          None if tbl is None else len(tbl))
    ro.globalenv['m_tst'] = r_model(k)
    ref = ro.r('''local({
        e <- emmeans::emmeans(m_tst, ~ Variety * Nitrogen)
        ia <- c("pairwise", "revpairwise")
        c0 <- emmeans::contrast(e, interaction = ia, adjust = "none")
        s <- as.data.frame(summary(c0, infer = c(TRUE, TRUE)))
        s$padj <- as.data.frame(emmeans::contrast(e, interaction = ia,
                                                  adjust = "holm"))$p.value
        s$lab1 <- as.character(s[[1]]); s$lab2 <- as.character(s[[2]])
        s[, c("lab1", "lab2", "estimate", "SE", "df", "lower.CL", "upper.CL", "p.value", "padj")]
    })''')
    import rpy2.robjects.pandas2ri as p2ri
    ref = p2ri.rpy2py(ref).reset_index(drop=True)
    labels = [f'{a} - {b}' for a, b in zip(tbl['Variety_1'], tbl['Variety_2'])]
    labels2 = [f'{b} - {a}' for a, b in zip(tbl['Nitrogen_1'], tbl['Nitrogen_2'])]
    check('oats: level labels in emmeans order',
          labels == list(ref['lab1']) and labels2 == list(ref['lab2']),
          f'{labels[:3]} vs {list(ref["lab1"])[:3]}')
    ci = tbl['diffCI'].str.strip('()').str.split(',', expand=True).astype(float)
    close = (np.allclose(tbl['diff'], ref['estimate'], atol=1e-8)
             and np.allclose(tbl['SE'], ref['SE'], atol=1e-8)
             and np.allclose(tbl['df'], ref['df'], atol=1e-6)
             and np.allclose(ci[0], ref['lower.CL'], atol=1e-3)
             and np.allclose(ci[1], ref['upper.CL'], atol=1e-3)
             and np.allclose(tbl['p'], ref['p.value'], atol=1e-10)
             and np.allclose(tbl['pCorr'], ref['padj'], atol=1e-10))
    check('oats: estimate, SE, df, CI, p, pCorr equal emmeans', close)
    # The rows are rebuilt, not parsed; check that each estimate belongs to
    # its levels by recomputing it from the EMM grid.
    emm = p2ri.rpy2py(ro.r('function(m) { d <- as.data.frame(emmeans::emmeans(m, ~ Variety * Nitrogen)); '
                           'd$Variety <- as.character(d$Variety); d$Nitrogen <- as.character(d$Nitrogen); d }')(
        r_model(k)))
    g = emm.set_index(['Variety', 'Nitrogen'])['emmean']
    ok = all(abs(r.diff - ((g[r.Variety_1, r.Nitrogen_2] - g[r.Variety_2, r.Nitrogen_2])
                           - (g[r.Variety_1, r.Nitrogen_1] - g[r.Variety_2, r.Nitrogen_1]))) < 1e-8
             for r in tbl.itertuples())
    check('oats: each diff belongs to its levels', ok)


def test_2x2_equals_anova():
    """In a 2 x 2 design the one contrast is the interaction's F test."""
    k = run(os.path.join(DEMO, 'npk.csv'), 'yield', 'N, P, K', 'block')
    tbl = k.posthoc_interaction
    terms = sorted(tbl['Term'].unique()) if tbl is not None else []
    check('npk: one table row per two-way term, no three-way',
          terms == ['N:K', 'N:P', 'P:K'] and len(tbl) == 3, terms)
    at = k.anova_table.set_index('Term')
    for r in tbl.itertuples():
        a = at.loc[r.Term]
        check(f'npk: {r.Term} t^2 = F and p equal',
              abs(r.t ** 2 - float(a['F'])) < 1e-3   # F is stored to 3 decimals
              and abs(r.p - float(a['p'])) < 1e-8,
              f't^2={r.t ** 2:.5f} F={float(a["F"]):.5f} p={r.p:.6f}/{float(a["p"]):.6f}')
    blank = tbl.loc[tbl['Term'] == 'N:P', ['K_1', 'K_2']]
    check('npk: factor columns outside the term are blank', (blank == '').all().all())


def test_alpha():
    """Like every interval, the etaSqp CI is at 1 - alpha and named by it."""
    k = run(os.path.join(DEMO, 'toothgrowth.csv'), 'len', 'supp, dose', alpha=0.10)
    at = k.anova_table
    check('alpha 0.10: etaSqp_CI90_* columns',
          {'etaSqp_CI90_lower', 'etaSqp_CI90_upper'} <= set(at.columns), list(at.columns))
    r = at.iloc[0]
    lo, up = _eta_sq_p_ci([r['F']], [r['DF1']], [r['DF2']], level=0.90)
    check('alpha 0.10: values at 90 %', abs(r['etaSqp_CI90_upper'] - up[0]) < 1e-12)
    ci = k.posthoc_interaction.iloc[1]
    lo, hi = (float(v) for v in ci['diffCI'].strip('()').split(','))
    from scipy import stats
    half = stats.t.ppf(0.95, ci['df']) * ci['SE']
    check('alpha 0.10: diffCI is 90 %', abs((hi - lo) / 2 - half) < 2e-3, f'{(hi - lo) / 2} vs {half}')


def test_no_interaction():
    k = run(os.path.join(DEMO, 'toothgrowth.csv'), 'len', 'supp, dose', interaction=1)
    check('no interaction term: no interaction contrasts', k.posthoc_interaction is None)


def test_log_link():
    rng = np.random.default_rng(7)
    df = pd.DataFrame({'a': np.tile(np.repeat(['p', 'q'], 2), 30),
                       'b': np.tile(['u', 'v'], 60),
                       'id': np.repeat([f's{i}' for i in range(30)], 4)})
    mu = np.exp(1.2 + 0.3 * (df.a == 'q') + 0.2 * (df.b == 'v') + 0.4 * (df.a == 'q') * (df.b == 'v'))
    df['y'] = rng.poisson(mu)
    path = os.path.join(OUT, 'pois.csv')
    df.to_csv(path, index=False)
    k = run(path, 'y', 'a, b', 'id', distribution='poisson')
    r = k.posthoc_interaction.iloc[0]
    check('log link: ratio = exp(estimate)', abs(r['ratio'] - np.exp(r['estimate'])) < 1e-9)
    lo, hi = (float(v) for v in r['ratioCI'].strip('()').split(','))
    check('log link: ratioCI brackets the ratio', lo < r['ratio'] < hi, r['ratioCI'])
    check('log link: no diffCI', 'diffCI' not in k.posthoc_interaction.columns)
    a = k.anova_table.set_index('Term').loc['a:b']
    check('log link: z^2 = Chisq-based F, same p', abs(r['p'] - float(a['p'])) < 1e-8,
          f'{r["p"]} vs {float(a["p"])}')


COURSE = ('/Users/kbostroem/sciebo/WagnerLab_Lehre/MSc/M4 Analysis of Complex Datasets/'
          '2026_2/Sessions/')
CYCLING = {
    # The M4 session-6 example: not significant, yet an effect of up to
    # 8.7 min is compatible with the data.
    'real': (COURSE + '06 Repeated measures/Hands-on/cycling_real.csv',
             4.063, (-0.557, 8.683), 0.0820),
    'sim': (COURSE + '04 Several levels/Hands-on/cycling.csv',
            4.099, (0.626, 7.572), None),
}


def test_cycling_acceptance():
    """restricted - normal grows from D1 to D4: a positive contrast."""
    for name, (path, est, (lo, hi), p) in CYCLING.items():
        if not os.path.exists(path):
            print(f'SKIP cycling {name}: course data not on this machine')
            continue
        k = run(path, 'time', 'condition, day', 'subject',
                constraints='condition != "extended" & day in ["D1", "D4"]',
                save=True, sub=f'cycling_{name}')   # constraints are applied by run()
        r = k.posthoc_interaction.iloc[0]
        a = k.anova_table.set_index('Term').loc['condition:day']
        clo, chi = (float(v) for v in r['diffCI'].strip('()').split(','))
        check(f'cycling {name}: contrast reads as the increase D1 -> D4',
              r['contrast'] == '(restricted - normal)@D4 - (restricted - normal)@D1',
              r['contrast'])
        check(f'cycling {name}: diff = +{est}, CI ({lo}, {hi})',
              abs(r['diff'] - est) < 1e-3 and abs(clo - lo) < 1e-3 and abs(chi - hi) < 1e-3,
              f"{r['diff']:.4f} {r['diffCI']}")
        check(f'cycling {name}: t > 0, df 24, p = ANOVA p',
              r['t'] > 0 and abs(r['df'] - 24) < 1e-9 and abs(r['p'] - float(a['p'])) < 1e-8
              and (p is None or abs(r['p'] - p) < 1e-3), f"t={r['t']:.3f} p={r['p']:.4f}")
        if name == 'real':
            check('cycling real: etaSqp CI reaches 0', float(a['etaSqp_CI95_lower']) == 0.0
                  and 0.3 < float(a['etaSqp_CI95_upper']) < 0.45, a['etaSqp_CI95_upper'])


if __name__ == '__main__':
    for t in (test_eta_ci_values, test_eta_ci_in_anova, test_toothgrowth_known,
              test_against_emmeans, test_2x2_equals_anova, test_alpha, test_no_interaction,
              test_log_link, test_cycling_acceptance):
        try:
            t()
        except Exception as exc:
            import traceback
            traceback.print_exc()
            check(f'{t.__name__} raised', False, f'{type(exc).__name__}: {exc}')
    print(f'\n{len(FAILED)} failed' if FAILED else '\nall passed')
    sys.exit(1 if FAILED else 0)
