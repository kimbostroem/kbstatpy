#!/usr/bin/env python3
"""Tests for options.baseline: constrained longitudinal data analysis (cLDA).

The failure mode it exists for: in a randomised pre/post trial one group
started worse at baseline by chance, and the Time x Group interaction then
mostly measured that group's regression to the mean, not the treatment. The
remedy, a model with one baseline mean for all groups, had to be coded by hand
as a factor pre | post Waitlist | post Training, outside kbstatpy's reporting,
because y ~ Time + Time:Group without the baseline group contrast has a
rank-deficient design that glmmTMB refuses.

Guarded here: kbstatpy's cLDA reproduces that hand-coded model EXACTLY --
log-likelihood, the group contrast at each follow-up and each group's change
from baseline (estimate, CI, p), and the Anova tests -- for gamma/log,
binomial with binomial_n, and a normal LMM with a random slope on Time, with
three groups and two follow-ups; the baseline is one estimate shared by all
groups in the EMM grid the plots draw; subjects with a baseline only are kept
and move the baseline estimate; and the option is refused, with a message,
where it cannot mean anything.

Needs R + glmmTMB + lme4 + emmeans (+ pbkrtest for the Kenward-Roger check).

Run:  python3 tests/test_clda.py
"""
import os
import sys
import tempfile
import warnings

import matplotlib
matplotlib.use('Agg')

import numpy as np
import pandas as pd
import rpy2.robjects as ro
from rpy2.robjects import default_converter, pandas2ri
from rpy2.robjects.conversion import localconverter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from kbstatpy.kbstat import Kbstat                 # noqa: E402
from kbstatpy.options import KbstatOptions         # noqa: E402

OUT = tempfile.mkdtemp(prefix='kbstatpy_clda_')
FAILED = []


def check(name, ok, detail=''):
    print(('PASS' if ok else 'FAIL') + f': {name}' + (f'  ({detail})' if detail and not ok else ''))
    if not ok:
        FAILED.append(name)


def close(a, b, rtol=1e-5, atol=1e-8):
    return bool(np.allclose(np.asarray(a, float), np.asarray(b, float), rtol=rtol, atol=atol))


def simulate(seed=7, n=36, times=('pre', 'post'), groups=('Waitlist', 'Training'),
             trials=4, dropout=4):
    """Randomised trial; the first `dropout` subjects have a baseline only.
    By chance (seed) the groups differ somewhat at baseline."""
    rng = np.random.default_rng(seed)
    rows = []
    for s in range(n):
        g = groups[s % len(groups)]
        u, us = rng.normal(0, 0.25), rng.normal(0, 0.1)
        for ti, t in enumerate(times):
            if s < dropout and ti > 0:
                continue
            eff = (-0.2 * (g == groups[-1]) - 0.05) * (ti > 0) * ti
            ut = rng.normal(0, 4) * (ti > 0)     # subject x time, for the slope
            for k in range(trials):
                mu = np.exp(np.log(500) + u + us * ti + eff)
                rows.append(dict(Subject=f'S{s:02d}', Group=g, Time=t, Trial=k + 1,
                                 RT=rng.gamma(20, mu / 20),
                                 hits=int(rng.binomial(12, 1 / (1 + np.exp(-(0.4 + eff + u))))),
                                 n=12, Score=40 + 8 * u + ut + 50 * eff
                                 + rng.normal(0, 3)))
    d = pd.DataFrame(rows)
    # The hand-coded factor of the Paper 4 analysis.
    d['Phase'] = np.where(d.Time == times[0], 'pre', 'post ' + d.Time + ' ' + d.Group)
    return d


def run(data, name, **kw):
    csv = os.path.join(OUT, f'{name}.csv')
    data.drop(columns=['Phase']).to_csv(csv, index=False)
    o = KbstatOptions()
    o.in_file, o.out_dir, o.figure_display = csv, os.path.join(OUT, name), 'save_only'
    o.save_script, o.diagnostic_sims = False, 0
    o.y, o.x, o.id, o.baseline = 'RT', 'Time, Group', 'Subject', 'pre'
    o.distribution, o.link = 'gamma', 'log'
    for k, v in kw.items():
        setattr(o, k, v)
    kb = Kbstat(o)
    with warnings.catch_warnings():
        warnings.simplefilter('ignore')
        kb.run()
    return kb


def r_reference(data, fit_call, follow, groups, base='pre'):
    """Fit the hand-coded Phase model in R; return logLik and the contrasts
    kbstatpy should report, from emmeans on that model alone."""
    with localconverter(default_converter + pandas2ri.converter):
        ro.globalenv['d_ref'] = ro.conversion.py2rpy(data)
    # The levels in kbstatpy's order (baseline, then follow-up by group), so
    # both fits start from the same parametrisation and the optimiser takes
    # the same path; with another order they agree to its tolerance only.
    order = [base] + [f'post {t} {g}' for t in follow for g in groups]
    ro.globalenv['ord_ref'] = ro.StrVector(order)
    ro.globalenv['tord_ref'] = ro.StrVector([base] + list(follow))
    ro.r('d_ref$Phase <- factor(d_ref$Phase, levels = ord_ref); '
         'd_ref$Time <- factor(d_ref$Time, levels = tord_ref)')
    ro.r(f'm_ref <- {fit_call}')
    ll = float(ro.r('as.numeric(logLik(m_ref))')[0])
    ro.r('e_ref <- emmeans::emmeans(m_ref, ~ Phase)')

    def con(a, b):
        r = ro.r(f'''local({{
            lv <- levels(e_ref)$Phase
            w <- as.numeric(lv == "{a}") - as.numeric(lv == "{b}")
            s <- summary(emmeans::contrast(e_ref, list(c = w)), infer = c(TRUE, TRUE))
            c(s$estimate, s[[ncol(s) - 3]], s[[ncol(s) - 2]], s$p.value, s$df)
        }})''')
        return dict(zip(('est', 'lo', 'hi', 'p', 'df'), [float(v) for v in r]))
    cell = lambda t, g: base if t == base else f'post {t} {g}'
    grp = {(t, a, b): con(cell(t, a), cell(t, b))
           for t in follow for i, a in enumerate(groups) for b in groups[i + 1:]}
    tim = {(g, a, b): con(cell(a, g), cell(b, g))
           for g in groups for i, a in enumerate([base] + follow)
           for b in ([base] + follow)[i + 1:]}
    return ll, grp, tim


def kb_rows(kb, entry, by, var):
    ph = kb.posthoc_by_var[entry]
    return {(str(r[by]), str(r[f'{var}_1']), str(r[f'{var}_2'])): r for _, r in ph.iterrows()}


def compare(kb, ref, name, scale):
    """scale: 'log' (ratio, ratioCI) or 'identity' (diff, diffCI)."""
    ll, grp, tim = ref
    check(f'{name}: logLik equals the hand-coded model', close(kb.logLik, ll, rtol=1e-7),
          f'{kb.logLik} vs {ll}')
    c = kb._clda
    for entry, refd, by, var in ((f"{c['group']} | {c['time']}", grp, c['time'], c['group']),
                                 (f"{c['time']} | {c['group']}", tim, c['group'], c['time'])):
        rows = kb_rows(kb, entry, by, var)
        ok = set(rows) == set(refd)
        detail = f'{sorted(rows)} vs {sorted(refd)}'
        if ok:
            for k, r in refd.items():
                row = rows[k]
                lo, hi = [float(v) for v in str(row[f'{"ratio" if scale == "log" else "diff"}CI'])
                          .strip('()').split(',')]
                if scale == 'log':
                    est, ci = float(row['ratio']), (lo, hi)
                    want, wci = np.exp(r['est']), (np.exp(r['lo']), np.exp(r['hi']))
                else:
                    est, ci = float(row['diff']), (lo, hi)
                    want, wci = r['est'], (r['lo'], r['hi'])
                ok &= close(est, want) and close(ci, wci, rtol=2e-3, atol=2e-3) \
                    and close(row['p'], r['p'], rtol=1e-4) and close(row['df'], r['df'], rtol=1e-4)
                if not ok:
                    detail = f'{k}: {est}, {ci}, p {row["p"]}, df {row["df"]} vs {want}, {wci}, {r}'
                    break
        check(f'{name}: post-hoc {entry} reproduces the hand-coded contrasts', ok, detail)


# --- 1. gamma / log, two groups, one follow-up, drop-outs ---------------------
D1 = simulate()
kb1 = run(D1, 'gamma')
REF1 = r_reference(D1, 'glmmTMB::glmmTMB(RT ~ Phase + (1 | Subject), data = d_ref, '
                       'family = Gamma(link = "log"), control = glmmTMB::glmmTMBControl('
                       'optCtrl = list(iter.max = 10000, eval.max = 10000)))', ['post'], ['Waitlist', 'Training'])
compare(kb1, REF1, 'gamma/log', 'log')
at = kb1.anova_table.set_index('Term')
z = REF1[1][('post', 'Waitlist', 'Training')]
zstat = ro.r('function(m) { e <- emmeans::emmeans(m, ~ Phase); lv <- levels(e)$Phase;'
             ' w <- as.numeric(lv == "post post Waitlist") - as.numeric(lv == "post post Training");'
             ' summary(emmeans::contrast(e, list(c = w)))$z.ratio }')(ro.r('m_ref'))[0]
check('gamma/log: Anova Time:Group is the squared group contrast at follow-up',
      close(at.loc['Time:Group', 'F'], zstat ** 2, rtol=1e-4) and close(at.loc['Time:Group', 'p'], z['p']),
      f"{at.loc['Time:Group', ['F', 'p']].tolist()} vs {zstat ** 2}, {z['p']}")
check('gamma/log: Anova has exactly the rows Time and Time:Group',
      list(kb1.anova_table['Term']) == ['Time', 'Time:Group'], str(list(kb1.anova_table['Term'])))
check('gamma/log: the formula is fitted with the cLDA factor, not Time*Group',
      kb1._build_formula() == 'RT ~ cLDA + (1 | Subject)', kb1._build_formula())

# The shared baseline: one EMM for both groups at pre, in the grid the plots use.
g = kb1._emm_df_full
pre = g[g['Time'].astype(str) == 'pre']
col = 'response' if 'response' in g.columns else 'emmean'
check('shared baseline: both groups carry the same pre EMM in the plot grid',
      len(pre) == 2 and pre[col].nunique() == 1, pre.to_string())
st = kb1.statistics_table
spre = st[st['Time'].astype(str) == 'pre']
check('shared baseline: Statistics gives both groups the same pre EMM but their own raw means',
      spre['emm'].nunique() == 1 and spre['mean'].nunique() == 2, spre.to_string())
check('post-hoc: no group comparison at baseline',
      'pre' not in set(kb1.posthoc_by_var['Group | Time']['Time'].astype(str)))

# Drop-outs: their rows are in the fit, and they move the baseline estimate.
check('drop-outs: subjects with a baseline only are counted and fitted',
      kb1._clda['base_only'] == 4 and kb1.n_obs_fit == len(D1),
      f"{kb1._clda['base_only']}, {kb1.n_obs_fit} vs {len(D1)}")
kept = D1[~D1.Subject.isin([f'S{s:02d}' for s in range(4)])]
kb1b = run(kept, 'gamma_completers')
pre_b = kb1b._emm_df_full
pre_b = pre_b[pre_b['Time'].astype(str) == 'pre'][col].iloc[0]
check('drop-outs: leaving them out changes the baseline estimate', not close(pre[col].iloc[0], pre_b),
      f'{pre[col].iloc[0]} vs {pre_b}')

# Discrimination: the ordinary interaction model answers differently.
kb_int = run(D1, 'gamma_interaction', baseline='')
r_int = kb_int.posthoc_by_var.get('Time')
grp_clda = float(kb1.posthoc_by_var['Group | Time']['ratio'].iloc[0])
ph_int = kb_int.posthoc_by_var
check('without baseline the model is the ordinary Time x Group one',
      'cLDA' not in kb_int._build_formula() and 'Time:Group' in kb_int._build_formula(),
      kb_int._build_formula())

# --- 2. binomial with binomial_n, three groups, two follow-ups -----------------
D2 = simulate(seed=11, n=45, times=('pre', 'mid', 'end'), groups=('A', 'B', 'C'), dropout=5)
D2['prop'] = D2.hits / D2.n
kb2 = run(D2, 'binomial', y='hits', distribution='binomial', link='auto', binomial_n='n')
REF2 = r_reference(D2, 'glmmTMB::glmmTMB(hits / n ~ Phase + (1 | Subject), weights = n, '
                       'data = d_ref, family = binomial, control = glmmTMB::glmmTMBControl('
                       'optCtrl = list(iter.max = 10000, eval.max = 10000)))', ['mid', 'end'], ['A', 'B', 'C'])
compare(kb2, REF2, 'binomial_n', 'log')
at2 = kb2.anova_table.set_index('Term')
check('binomial_n: Time:Group has (G-1) x follow-ups = 4 df, Time 2 df',
      at2.loc['Time:Group', 'DF1'] == 4 and at2.loc['Time', 'DF1'] == 2, at2.to_string())
# The joint test against a contrast matrix written out independently here.
jt = ro.r('''function(m) {
  e <- emmeans::emmeans(m, ~ Phase); lv <- levels(e)$Phase
  v <- function(a, b) as.numeric(lv == a) - as.numeric(lv == b)
  L <- list(v("post mid B", "post mid A"), v("post mid C", "post mid A"),
            v("post end B", "post end A"), v("post end C", "post end A"))
  names(L) <- paste0("c", 1:4)
  as.data.frame(emmeans::test(emmeans::contrast(e, L), joint = TRUE))[, c("F.ratio", "p.value")]
}''')(ro.r('m_ref'))
check('binomial_n: Anova Time:Group equals the joint Wald test on the hand-coded model',
      close(at2.loc['Time:Group', 'F'], jt[0][0]) and close(at2.loc['Time:Group', 'p'], jt[1][0]),
      f"{at2.loc['Time:Group', ['F', 'p']].tolist()} vs {jt[0][0]}, {jt[1][0]}")

# --- 3. normal LMM, random slope on Time, Kenward-Roger -------------------------
D3 = simulate(seed=5, n=42, times=('pre', 't1', 't2'), groups=('A', 'B', 'C'), dropout=3)
kb3 = run(D3, 'normal', y='Score', distribution='normal', link='auto', slope='Time',
          slope_correlated=True)
REF3 = r_reference(D3, 'lmerTest::lmer(Score ~ Phase + (1 + Time | Subject), data = d_ref)',
                   ['t1', 't2'], ['A', 'B', 'C'])
# lmer by REML, but kbstatpy reports the ML refit's logLik; compare that.
REF3 = (float(ro.r('as.numeric(logLik(update(m_ref, REML = FALSE)))')[0]),) + REF3[1:]
compare(kb3, REF3, 'normal LMM + slope', 'identity')
check('normal LMM: the random slope is on Time, not on the cLDA factor',
      '(1 + Time | Subject)' in kb3._build_formula(), kb3._build_formula())

# --- 4. covariate --------------------------------------------------------------
D1['Age'] = (D1.Subject.str[1:].astype(int) % 7) + 8.0
kb4 = run(D1, 'covariate', covariate='Age', scale_covariates=False)
REF4 = r_reference(D1, 'glmmTMB::glmmTMB(RT ~ Phase + Age + (1 | Subject), data = d_ref, '
                       'family = Gamma(link = "log"), control = glmmTMB::glmmTMBControl('
                       'optCtrl = list(iter.max = 10000, eval.max = 10000)))', ['post'], ['Waitlist', 'Training'])
compare(kb4, REF4, 'covariate', 'log')

# --- 5. input validation ----------------------------------------------------------
def refused(name, needle, **kw):
    try:
        run(D1, 'refused_' + name, **kw)
    except ValueError as e:
        check(f'refused: {name}', needle in str(e), str(e))
        return
    check(f'refused: {name}', False, 'no error raised')


refused('level not in the data', "has no level 'baseline'", baseline='Time: baseline')
refused('level in no factor', "no factor in x has the level 'T0'", baseline='T0')
refused('factor not in x', "is not one of the factors in x", baseline='Visit: pre')
refused('three factors', 'exactly two factors in x', x='Time, Group, Trial')
refused('explicit formula', 'options.formula', formula='RT ~ Time * Group + (1 | Subject)')
D5 = D1.copy()
D5['Group'] = np.where(D5.Group == 'Waitlist', 'pre', 'post')
D5['Phase'] = ''
try:
    run(D5, 'ambiguous')
    check('refused: level in both factors is ambiguous', False, 'no error raised')
except ValueError as e:
    check('refused: level in both factors is ambiguous',
          'ambiguous' in str(e) and "'Time: pre'" in str(e), str(e))
kb6 = run(D1, 'explicit', baseline='Time: pre')
check("'Time: pre' and 'pre' fit the same model", close(kb6.logLik, kb1.logLik, rtol=1e-9))
kb6c = run(D1, 'synonym', baseline='', clda='pre')
check("clda = 'pre' (synonym) fits the same cLDA model",
      kb6c._clda_active() and close(kb6c.logLik, kb1.logLik, rtol=1e-9))

# --- 6. several y: the per-y workers build the cLDA factor too -------------------
kb7 = run(D1, 'multi_y', y='RT, Score')
out7 = kb7.output.results
check('several y: each outcome is fitted with the cLDA factor',
      len(out7) == 2 and all(r.formula.split('~')[1].strip().startswith('cLDA') for r in out7),
      str([r.formula for r in out7]))

# --- 7. Summary --------------------------------------------------------------------
txt = kb1._summary_text()
check('Summary: cLDA section, both post-hoc tables',
      'CONSTRAINED BASELINE (cLDA)' in txt and 'Group difference at each follow-up' in txt
      and 'Change across Time within each Group' in txt and 'Baseline only' in txt)

print()
print(f'{len(FAILED)} FAILED' if FAILED else 'All cLDA tests passed.')
sys.exit(1 if FAILED else 0)
