#!/usr/bin/env python3
"""Tests for the random-effect outputs: variance components for every engine,
options.random_test and options.random_estimates. Each number is checked
against R computing it directly.

The failure modes guarded:

* A GLMM's Summary.txt listed its grouping factors and no variances, so the
  one question a repeated-measures design with individual-response terms is
  about -- is subject:condition larger than recording-to-recording noise? --
  could not be answered from the output at all. The variances must be
  glmmTMB's own VarCorr, and the gamma residual the variance of log y
  (trigamma(1 / sigma^2)), not sigma^2, which is on another scale.
* A random term tested at its boundary with the naive chi2(df) has a p twice
  too large; the 50:50 mixture must halve it, and a joint test of k variances
  must use the binomial chi-bar-square weights, not chi2(k). The LR itself
  must equal anova(m0, m1): a reduced model fitted on other rows, by ML
  where the full one was REML, or with different contrasts would give a
  plausible-looking but wrong statistic (for REML the contrast coding enters
  the likelihood).
* A reduced model that failed to fit (NaN logLik, or a glmmTMB fit that
  did not converge) went through max(0, NaN) as LR = 0, p = 1: a failed
  refit published as "no evidence for this term", with only a numpy
  RuntimeWarning to show for it. It must be left out and named instead.
* Under a log link the per-subject contrasts are plotted as ratios, but were
  labelled "ws - ps" in the forest plot, the CSV and Summary.txt.
* The per-subject contrasts are fixed effect + modes; their SEs must be
  prediction-error SEs (glmmTMB: equal to predict(se.fit = TRUE)), not the
  modes' condsd alone, which leaves out the uncertainty of the fixed part.

Needs R + lme4 + lmerTest + glmmTMB.

Run:  python3 tests/test_random_effects.py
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
import rpy2.robjects as ro

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from kbstatpy import _ranef                     # noqa: E402
from kbstatpy.kbstat import Kbstat              # noqa: E402
from kbstatpy.options import KbstatOptions      # noqa: E402

OUT = tempfile.mkdtemp(prefix='kbstatpy_random_effects_')
FAILED = []


def check(name, ok, detail=''):
    print(('PASS' if ok else 'FAIL') + f': {name}' + (f'  ({detail})' if detail and not ok else ''))
    if not ok:
        FAILED.append(name)


def simulate(seed=3):
    """Subjects x condition x speed, two recordings each, strides within.
    Individual condition responses (subject:condition) and recording noise
    (measurement) on the log scale, gamma strides."""
    rng = np.random.default_rng(seed)
    rows = []
    subj = {f'S{i:02d}': rng.normal(0, 0.15) for i in range(1, 11)}
    for s, us in subj.items():
        sc = {c: rng.normal(0, 0.06) for c in ('ws', 'ps')}
        for c in ('ws', 'ps'):
            for v in ('slow', 'fast'):
                for r in (1, 2):
                    ut = rng.normal(0, 0.03)
                    mu = np.exp(np.log(100) + 0.05 * (c == 'ps') + 0.1 * (v == 'fast')
                                + us + sc[c] + ut)
                    for _ in range(15):
                        rows.append(dict(subject=s, condition=c, speed=v,
                                         measurement=f'{s}_{c}_{v}_{r}',
                                         y=rng.gamma(100, mu / 100)))
    d = pd.DataFrame(rows)
    d['ly'] = np.log(d['y'])
    return d


DATA = simulate()
CSV = os.path.join(OUT, 'data.csv')
DATA.to_csv(CSV, index=False)


def run(**kw):
    o = KbstatOptions()
    o.x_within = 'none'   # this test is about the (1 | id) structure of before 3.0
    o.in_file, o.out_dir, o.figure_display = CSV, os.path.join(OUT, 'out'), 'save_only'
    o.save_script, o.diagnostic_sims = False, 0
    for k, v in kw.items():
        setattr(o, k, v)
    k = Kbstat(o)
    with warnings.catch_warnings():
        warnings.simplefilter('ignore')
        k.run_save()
    return k


def r_fit(code):
    """Fit in R on the same data, effects-coded as kbstatpy does."""
    import rpy2.robjects.pandas2ri as p2ri
    from rpy2.robjects import default_converter
    from rpy2.robjects.conversion import localconverter
    with localconverter(default_converter + p2ri.converter):
        ro.globalenv['.t_d'] = DATA
    ro.r('suppressMessages({library(glmmTMB); library(lme4)}); '
         'options(contrasts = c("contr.sum", "contr.poly"))')
    return ro.r(code)


GAMMA_F = 'y ~ condition * speed + (1 | subject) + (1 | subject:condition) + (1 | measurement)'

# --- glmmTMB (gamma, log) --------------------------------------------------------
kg = run(formula=GAMMA_F, distribution='gamma',
         random_test='subject:condition, measurement, subject:condition + measurement',
         random_estimates='subject:condition')
m1 = r_fit(f'.t_m1 <- glmmTMB({GAMMA_F}, data = .t_d, family = Gamma(link = "log"))')
re = kg.random_effects_table
vc_r = {g: float(ro.r(f'VarCorr(.t_m1)$cond[["{g}"]][1, 1]')[0])
        for g in ('subject', 'subject:condition', 'measurement')}
for g, v in vc_r.items():
    got = float(re.loc[re['group'] == g, 'variance'].iloc[0])
    check(f'gamma: variance of {g} = VarCorr', np.isclose(got, v, rtol=1e-4), f'{got} vs {v}')
sig = float(ro.r('sigma(.t_m1)')[0])
res = float(re.loc[re['group'] == 'Residual', 'variance'].iloc[0])
check('gamma: residual = trigamma(1 / sigma^2), the variance of log y',
      np.isclose(res, float(ro.r(f'trigamma(1 / {sig}^2)')[0]), rtol=1e-4), f'{res}')
check('gamma: residual close to the simulated stride CV^2 (0.01)', abs(res - 0.01) < 0.002, f'{res}')
check('gamma: SD_percent = 100 (exp(SD) - 1)',
      np.allclose(re['SD_percent'], 100 * (np.exp(re['SD']) - 1)))
check('gamma: shares sum to 1', np.isclose(re['share'].sum(), 1.0))
summary = kg.output.results[0].summary
check('gamma: Summary.txt has VARIANCE COMPONENTS', 'VARIANCE COMPONENTS' in summary)
check('gamma: RandomEffects.csv written',
      os.path.isfile(os.path.join(OUT, 'out', 'y', 'RandomEffects.csv')))

rt = kg.random_test_table.set_index('terms')
for drop in ('subject:condition', 'measurement'):
    keep = {'subject:condition': '(1 | subject) + (1 | measurement)',
            'measurement': '(1 | subject) + (1 | subject:condition)'}[drop]
    r_fit(f'.t_m0 <- glmmTMB(y ~ condition * speed + {keep}, data = .t_d, family = Gamma(link = "log"))')
    a = ro.r('as.data.frame(anova(.t_m0, .t_m1))')
    lr, p = float(a.rx2('Chisq')[1]), float(a.rx2('Pr(>Chisq)')[1])
    check(f'gamma: LR of {drop} = anova(m0, m1)', np.isclose(rt.loc[drop, 'LR'], lr, rtol=1e-5),
          f"{rt.loc[drop, 'LR']} vs {lr}")
    check(f'gamma: naive p of {drop} = anova p', np.isclose(rt.loc[drop, 'p_naive'], p, rtol=1e-4, atol=0))
    check(f'gamma: boundary p of {drop} = naive / 2',
          np.isclose(rt.loc[drop, 'p'], p / 2, rtol=1e-4, atol=0))
r_fit('.t_m0 <- glmmTMB(y ~ condition * speed + (1 | subject), data = .t_d, family = Gamma(link = "log"))')
a = ro.r('as.data.frame(anova(.t_m0, .t_m1))')
lr = float(a.rx2('Chisq')[1])
j = rt.loc['subject:condition + measurement']
check('gamma: joint LR = anova(m0, m1), df 2', np.isclose(j['LR'], lr, rtol=1e-5) and j['df'] == 2)
from scipy.stats import chi2                      # noqa: E402
check('gamma: joint p = 1/4 chi2_0 + 1/2 chi2_1 + 1/4 chi2_2',
      np.isclose(j['p'], 0.5 * chi2.sf(lr, 1) + 0.25 * chi2.sf(lr, 2), rtol=1e-6, atol=0))

# Modes against ranef(condVar = TRUE).
est = kg.random_estimates['subject:condition']
modes = est['modes']
r_modes = ro.r('as.data.frame(ranef(.t_m1, condVar = TRUE))')
r_modes = pd.DataFrame({'grp': list(ro.r('as.character')(r_modes.rx2('grp'))),
                        'grpvar': list(r_modes.rx2('grpvar')),
                        'condval': list(r_modes.rx2('condval')),
                        'condsd': list(r_modes.rx2('condsd'))})
r_modes = r_modes[r_modes['grpvar'] == 'subject:condition'].set_index('grp')
key = modes['subject'] + ':' + modes['condition']
check('gamma: modes = ranef condval',
      np.allclose(modes['estimate'].values, r_modes.loc[key, 'condval'].values, atol=1e-5))
check('gamma: SD = ranef condsd',
      np.allclose(modes['SD'].values, r_modes.loc[key, 'condsd'].values, rtol=1e-3))
check('gamma: 95% interval = estimate -/+ 1.96 SD',
      np.allclose(modes['CI_high'] - modes['estimate'], 1.959964 * modes['SD'], rtol=1e-5))

# Each subject's own contrast: estimate and SE against predict(se.fit = TRUE).
ct = est['contrasts']
# The same computation on a model without measurement, whose cells glmmTMB's own
# predict() can give (it takes no partial re.form).
r_fit('.t_m2 <- glmmTMB(y ~ condition * speed + (1 | subject) + (1 | subject:condition), '
      'data = .t_d, family = Gamma(link = "log"))')
cells, _ = _ranef.combined(ro.r('.t_m2'), 'glmmTMB', 'subject:condition', ['subject'],
                           ['condition', 'speed'])
ro.globalenv['.t_nd'] = ro.DataFrame({k: ro.StrVector(cells[k]) for k in
                                      ('subject', 'condition', 'speed')})
pr = ro.r('as.data.frame(predict(.t_m2, newdata = .t_nd, se.fit = TRUE))')
fit_r, se_r = np.array(pr.rx2('fit')), np.array(pr.rx2('se.fit'))
check('gamma: cell estimate = predict()', np.allclose(cells['estimate'], fit_r, atol=1e-6),
      f"{np.max(np.abs(cells['estimate'] - fit_r))}")
check('gamma: cell SE = predict(se.fit = TRUE)', np.allclose(cells['SE'], se_r, rtol=1e-3),
      f"{np.max(np.abs(cells['SE'] / se_r - 1))}")
_, ct2 = _ranef.combined(ro.r('.t_m1'), 'glmmTMB', 'subject:condition', ['subject'],
                        ['condition', 'speed'])
# Matched by subject, speed and pair: kbstatpy keeps the levels in the order
# of the data (ws, ps), R sorts them, so a contrast may come out reversed.
def _signed(df):
    out = {}
    for r in df.itertuples():
        a, b = r.contrast.replace(' / ', ' - ').split(' - ')
        sign = 1 if a < b else -1
        out[(r.subject, r.by, min(a, b), max(a, b))] = (sign * r.estimate, r.SE)
    return out
_k, _d = _signed(ct), _signed(ct2)
check('gamma: kbstatpy contrasts = the direct computation',
      _k.keys() == _d.keys() and all(np.isclose(_k[x][0], _d[x][0], atol=1e-5)
                                     and np.isclose(_k[x][1], _d[x][1], rtol=1e-3) for x in _k))
cells1, _ = _ranef.combined(ro.r('.t_m1'), 'glmmTMB', 'subject:condition', ['subject'],
                            ['condition', 'speed'])
c = cells1.set_index(['subject', 'condition', 'speed'])['estimate']
row = ct[(ct['subject'] == 'S03') & (ct['by'] == 'speed = fast')].iloc[0]
check('gamma (log link): contrasts labelled as ratios, a / b',
      ct['contrast'].str.contains(' / ').all() and not ct['contrast'].str.contains(' - ').any(),
      ct['contrast'].unique())
check('gamma: Summary.txt gives the per-subject contrasts as ratios',
      ' / ' in summary.split('PER-GROUP ESTIMATES')[1].split('\n\n')[0])
a_, b_ = row['contrast'].split(' / ')
check('gamma: contrast = difference of the cells',
      np.isclose(row['estimate'], c[('S03', a_, 'fast')] - c[('S03', b_, 'fast')], atol=1e-8))
mode = modes.set_index(['subject', 'condition'])['estimate']
check('gamma: contrast = fixed + difference of the subject:condition modes',
      np.isclose(row['estimate'], row['fixed'] + mode[('S03', a_)] - mode[('S03', b_)], atol=1e-5))
check('gamma: forest plot written',
      os.path.isfile(os.path.join(OUT, 'out', 'y', 'RandomContrasts_subject_condition.png')))

# --- lmer (normal) ----------------------------------------------------------------
kl = run(y='ly', x='condition, speed', id='subject, subject:condition, measurement',
         random_test='all', random_estimates='subject:condition')
LMER_F = 'ly ~ condition * speed + (1 | subject) + (1 | subject:condition) + (1 | measurement)'
r_fit(f'.t_l1 <- lmer({LMER_F}, data = .t_d)')
re = kl.random_effects_table.set_index('group')
for g in ('subject', 'subject:condition', 'measurement'):
    v = float(ro.r(f'as.data.frame(VarCorr(.t_l1))$vcov[as.data.frame(VarCorr(.t_l1))$grp == "{g}"]')[0])
    check(f'lmer: variance of {g} = VarCorr', np.isclose(re.loc[g, 'variance'], v, rtol=1e-4))
rt = kl.random_test_table.set_index('terms')
r_fit('.t_l0 <- lmer(ly ~ condition * speed + (1 | subject) + (1 | measurement), data = .t_d)')
lr = float(ro.r('as.data.frame(anova(.t_l0, .t_l1, refit = FALSE))$Chisq[2]')[0])
check('lmer: REML LR of subject:condition = anova(refit = FALSE)',
      np.isclose(rt.loc['subject:condition', 'LR'], lr, rtol=1e-5),
      f"{rt.loc['subject:condition', 'LR']} vs {lr}")
rv = ro.r('as.data.frame(lmerTest::ranova(lmerTest::lmer(%s, data = .t_d)))' % LMER_F)
rv_lr = dict(zip(list(ro.r('rownames')(rv)), list(rv.rx2('LRT'))))
for g in ('subject', 'subject:condition', 'measurement'):
    lab = next(k for k in rv_lr if k.startswith('(1 | ') and k.endswith(f'| {g})'))
    check(f'lmer: LR of {g} = lmerTest::ranova', np.isclose(rt.loc[g, 'LR'], rv_lr[lab], rtol=1e-5),
          f"{rt.loc[g, 'LR']} vs {rv_lr[lab]}")
kl1 = run(y='ly', x='condition', id='subject', random_test='subject')
rv = ro.r('as.data.frame(lmerTest::ranova(lmerTest::lmer(ly ~ condition + (1 | subject), '
          'data = .t_d)))')
check('lmer: last random term dropped -> lm, LR = lmerTest::ranova',
      np.isclose(kl1.random_test_table['LR'].iloc[0], float(rv.rx2('LRT')[1]), rtol=1e-5))
modes = kl.random_estimates['subject:condition']['modes']
r_m = ro.r('as.data.frame(ranef(.t_l1, condVar = TRUE))')
r_m = pd.DataFrame({'grp': list(ro.r('as.character')(r_m.rx2('grp'))),
                    'grpvar': list(r_m.rx2('grpvar')), 'condval': list(r_m.rx2('condval')),
                    'condsd': list(r_m.rx2('condsd'))})
r_m = r_m[r_m['grpvar'] == 'subject:condition'].set_index('grp')
key = modes['subject'] + ':' + modes['condition']
check('lmer: modes = ranef condval',
      np.allclose(modes['estimate'].values, r_m.loc[key, 'condval'].values, atol=1e-6))
check('lmer: SD = ranef condsd',
      np.allclose(modes['SD'].values, r_m.loc[key, 'condsd'].values, rtol=1e-4))
LMER2 = 'ly ~ condition * speed + (1 | subject) + (1 | subject:condition)'
r_fit(f'.t_l2 <- lmer({LMER2}, data = .t_d)')
cells, _ = _ranef.combined(ro.r('.t_l2'), 'lmer', 'subject:condition', ['subject'],
                           ['condition', 'speed'])
ro.globalenv['.t_nd'] = ro.DataFrame({k: ro.StrVector(cells[k]) for k in
                                      ('subject', 'condition', 'speed')})
p_l = np.array(ro.r('predict(.t_l2, newdata = .t_nd)'))
check('lmer: cell estimate = predict()', np.allclose(cells['estimate'], p_l, atol=1e-8))
# Henderson's prediction-error SE against glmmTMB's REML fit of the same model,
# whose predict(se.fit) also counts the variance parameters' uncertainty: close.
se_g = np.array(r_fit(f'{{ g <- glmmTMB({LMER2}, data = .t_d, REML = TRUE); '
                      f'predict(g, newdata = .t_nd, se.fit = TRUE)$se.fit }}'))
check('lmer: cell SE within 3% of glmmTMB REML predict(se.fit)',
      np.allclose(cells['SE'], se_g, rtol=0.03), f"{np.max(np.abs(cells['SE'] / se_g - 1))}")

# --- the mixture, and refusing an unknown term ----------------------------------
check('chibar_p(k = 1) is half the naive p', np.isclose(_ranef.chibar_p(3.0, 1), chi2.sf(3.0, 1) / 2))
check('chibar_p at LR = 0 is 1', _ranef.chibar_p(0.0, 2) == 1.0)
try:
    run(y='ly', x='condition', id='subject', random_test='subject:speed')
    check('unknown random term raises', False)
except ValueError as e:
    check('unknown random term raises, naming the terms', 'subject' in str(e) and 'random terms' in str(e))
check('nested term expanded: (1 | a/b) -> (1 | a) + (1 | a:b)',
      [t['group'] for t in _ranef.split_random('y ~ x + (1 | a/b)')[2]] == ['a', 'a:b'])

# --- a reduced fit that fails is not reported as LR = 0, p = 1 ------------------
# Intercept the reduced glmmTMB fit and hand back (a) an object whose logLik
# is NaN, (b) the full model with a non-zero convergence code.
ro.r('logLik.kbfail <- function(object, ...) structure(NA_real_, df = 5, nobs = %d); '
     'nobs.kbfail <- function(object, ...) %d' % (len(DATA), len(DATA)))
_orig_r = ro.r.__class__.__call__
for case, fake in (('NaN logLik', 'structure(list(), class = "kbfail")'),
                   ('non-converged', '{ .f <- .kbstat_full; .f$fit$convergence <- 1L; .f }')):
    def _patched(self, code, *a, _fake=fake, **kw):
        if isinstance(code, str) and code.startswith('suppressWarnings(glmmTMB::glmmTMB('):
            return _orig_r(self, _fake)
        return _orig_r(self, code, *a, **kw)
    o = KbstatOptions()
    o.x_within = 'none'   # this test is about the (1 | id) structure of before 3.0
    o.in_file, o.out_dir, o.figure_display = CSV, os.path.join(OUT, 'fail'), 'save_only'
    o.save_script, o.diagnostic_sims = False, 0
    o.formula, o.distribution, o.random_test = GAMMA_F, 'gamma', 'measurement'
    k = Kbstat(o)
    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter('always')
        k.run()
        ro.globalenv['.kbstat_full'] = k.model.r_model
        k.random_test_table = None
        ro.r.__class__.__call__ = _patched
        try:
            k.random_test_table = k._random_test()
        finally:
            ro.r.__class__.__call__ = _orig_r
    rt = k.random_test_table
    check(f'{case}: failed reduced fit not reported (no LR = 0, p = 1 row)',
          rt is None or 'measurement' not in set(rt['terms']), None if rt is None else rt.to_dict())
    check(f'{case}: a warning names the term',
          any('measurement' in str(x.message) and 'converge' in str(x.message) for x in w))
    check(f'{case}: Summary.txt says it was not tested',
          'measurement: the model without it did not converge; not tested.'
          in '\n'.join(k._random_test_lines()))

shutil.rmtree(OUT, ignore_errors=True)
sys.exit(1 if FAILED else 0)
