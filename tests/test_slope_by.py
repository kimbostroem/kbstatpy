#!/usr/bin/env python3
"""Tests for options.slope_by (a random-slope variance per group) and for the
warning on uncorrelated slopes over a factor.

The failure modes they exist for: (1) a waitlist and an intervention group can
differ in how much children respond differently from one another, and one
shared slope variance could not express that, so the model had to be written
by hand with per-group dummies outside kbstatpy. (2) The hand-written attempt
`slope = 'Phase', slope_correlated = False` looked like that model but was
not: kbstatpy codes factors with effects contrasts, and a diagonal random
structure on a factor depends on the coding -- on one real data set 1.818,
p = .0064 under effects coding against 1.764, p = .020 under treatment
dummies, the model actually meant. Nothing said so.

Guarded here: slope_by reproduces the hand-built model with treatment dummies
(one 0/1 column per later slope level and group, change from the first level
or from options.baseline) exactly -- logLik and the post-hoc contrasts -- for
glmmTMB (gamma, with cLDA) and lme4 (normal, Time x Group, three time
levels); the dummies take the baseline as reference wherever it sits in the
level order; the coding warning fires for a diagonal factor slope and not for
the correlated structure or slope_by; and the option is refused where it
cannot apply.

Needs R + glmmTMB + lme4 + lmerTest + emmeans.

Run:  python3 tests/test_slope_by.py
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

OUT = tempfile.mkdtemp(prefix='kbstatpy_slope_by_')
FAILED = []


def check(name, ok, detail=''):
    print(('PASS' if ok else 'FAIL') + f': {name}' + (f'  ({detail})' if detail and not ok else ''))
    if not ok:
        FAILED.append(name)


def close(a, b, rtol=1e-5, atol=1e-8):
    return bool(np.allclose(np.asarray(a, float), np.asarray(b, float), rtol=rtol, atol=atol))


def simulate(seed=21, n=40, times=('pre', 'post'), groups=('Waitlist', 'Training'),
             slope_sd=(0.03, 0.15), trials=5, dropout=3):
    """The groups differ in how much the subjects' changes vary: SD of the
    subject-level change slope_sd[g] on the log scale."""
    rng = np.random.default_rng(seed)
    rows = []
    for s in range(n):
        gi = s % len(groups)
        g = groups[gi]
        u = rng.normal(0, 0.2)
        dev = {t: rng.normal(0, slope_sd[gi]) for t in times[1:]}
        for ti, t in enumerate(times):
            if s < dropout and ti > 0:
                continue
            eff = (-0.1 * gi - 0.03) * (ti > 0) + dev.get(t, 0.0)
            for k in range(trials):
                mu = np.exp(np.log(500) + u + eff)
                rows.append(dict(Subject=f'S{s:02d}', Group=g, Time=t, Trial=k + 1,
                                 RT=rng.gamma(25, mu / 25),
                                 Score=50 + 10 * u + 60 * eff + rng.normal(0, 2)))
    return pd.DataFrame(rows)


def run(data, name, **kw):
    csv = os.path.join(OUT, f'{name}.csv')
    data.to_csv(csv, index=False)
    o = KbstatOptions()
    o.in_file, o.out_dir, o.figure_display = csv, os.path.join(OUT, name), 'save_only'
    o.save_script, o.diagnostic_sims = False, 0
    o.y, o.x, o.id = 'RT', 'Time, Group', 'Subject'
    o.distribution, o.link = 'gamma', 'log'
    o.slope, o.slope_by = 'Time', 'Group'
    for k, v in kw.items():
        setattr(o, k, v)
    kb = Kbstat(o)
    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter('always')
        kb.run()
    kb._warnings = [str(x.message) for x in w]
    return kb


def push(data):
    with localconverter(default_converter + pandas2ri.converter):
        ro.globalenv['d_ref'] = ro.conversion.py2rpy(data)


def r_con(levels_expr, a, b):
    """Contrast a - b of the EMMs over `levels_expr` (a factor) in m_ref."""
    r = ro.r(f'''local({{
        e <- emmeans::emmeans(m_ref, ~ {levels_expr})
        lv <- as.character(summary(e)[[1]])
        w <- as.numeric(lv == "{a}") - as.numeric(lv == "{b}")
        s <- summary(emmeans::contrast(e, list(c = w)))
        c(s$estimate, s$p.value)
    }})''')
    return float(r[0]), float(r[1])


# --- 1. gamma + cLDA: the Paper 4 model, on simulated data ---------------------
D1 = simulate()
kb1 = run(D1, 'gamma_clda', baseline='pre')
push(D1)
ro.r('''
d_ref$Phase <- factor(ifelse(d_ref$Time == "pre", "pre", paste("post", d_ref$Group)),
                      levels = c("pre", "post Waitlist", "post Training"))
d_ref$pW <- as.numeric(d_ref$Time == "post" & d_ref$Group == "Waitlist")
d_ref$pT <- as.numeric(d_ref$Time == "post" & d_ref$Group == "Training")
m_ref <- glmmTMB::glmmTMB(RT ~ Phase + diag(1 + pW + pT | Subject), data = d_ref,
    family = Gamma(link = "log"),
    control = glmmTMB::glmmTMBControl(optCtrl = list(iter.max = 10000, eval.max = 10000)))
''')
ll = float(ro.r('as.numeric(logLik(m_ref))')[0])
check('gamma/cLDA: logLik equals the hand-built model with treatment dummies',
      close(kb1.logLik, ll, rtol=1e-7), f'{kb1.logLik} vs {ll}')
est, p = r_con('Phase', 'post Waitlist', 'post Training')
row = kb1.posthoc_by_var['Group | Time'].iloc[0]
check('gamma/cLDA: group contrast at post equals the hand-built model',
      close(row['ratio'], np.exp(est)) and close(row['p'], p, rtol=1e-4),
      f"{row['ratio']}, {row['p']} vs {np.exp(est)}, {p}")
check('gamma/cLDA: the formula has one intercept and diagonal per-group slopes',
      '(1 | Subject) + diag(0 + Time_post_Waitlist + Time_post_Training | Subject)'
      in kb1._build_formula(), kb1._build_formula())
check('gamma/cLDA: no coding warning under slope_by',
      not any('depends on how the factor' in w for w in kb1._warnings))
vc = kb1.random_effects_table
check('gamma/cLDA: the variance components list one slope term per group',
      vc is not None and {'Time_post_Waitlist', 'Time_post_Training'}
      <= set(vc.astype(str).stack().tolist()), str(vc))

# The effects-coded diagonal slope is a different model.
kb1d = run(D1, 'gamma_diag', baseline='pre', slope_by='', slope_correlated=False)
check('diagonal factor slope: a different model from slope_by',
      not close(kb1d.logLik, kb1.logLik, rtol=1e-6))
check('diagonal factor slope: warns that it depends on the coding',
      any('depends on how the factor' in w for w in kb1d._warnings), str(kb1d._warnings))
check('diagonal factor slope: Summary says so too',
      'depends on how the factor' in kb1d._summary_text().replace('\n  ', ' '))
kb1c = run(D1, 'gamma_corr', baseline='pre', slope_by='', slope_correlated=True)
check('correlated factor slope: no coding warning',
      not any('depends on how the factor' in w for w in kb1c._warnings), str(kb1c._warnings))

# --- 2. normal LMM, Time x Group, three time levels ------------------------------
D2 = simulate(seed=8, n=45, times=('pre', 't1', 't2'), groups=('A', 'B', 'C'),
              slope_sd=(0.02, 0.08, 0.16))
kb2 = run(D2, 'normal', y='Score', distribution='normal', link='auto')
push(D2)
ro.r('''
d_ref$Time <- factor(d_ref$Time, levels = c("pre", "t1", "t2"))
d_ref$Group <- factor(d_ref$Group, levels = c("A", "B", "C"))
for (t in c("t1", "t2")) for (g in c("A", "B", "C"))
  d_ref[[paste0("d_", t, g)]] <- as.numeric(d_ref$Time == t & d_ref$Group == g)
m_ref <- lmerTest::lmer(Score ~ Time * Group + (1 | Subject) + (0 + d_t1A | Subject)
    + (0 + d_t1B | Subject) + (0 + d_t1C | Subject) + (0 + d_t2A | Subject)
    + (0 + d_t2B | Subject) + (0 + d_t2C | Subject), data = d_ref)
''')
ll2 = float(ro.r('as.numeric(logLik(update(m_ref, REML = FALSE)))')[0])
check('normal: logLik (ML refit) equals the hand-built model', close(kb2.logLik, ll2, rtol=1e-6),
      f'{kb2.logLik} vs {ll2}')
ph = kb2.posthoc_by_var['Time']
ok, detail = True, ''
for _, r in ph[ph['Group'].astype(str) != 'any'].iterrows():
    ro.globalenv['g_cell'] = str(r['Group'])
    rr = ro.r(f'''local({{
        e <- emmeans::emmeans(m_ref, ~ Time, at = list(Group = g_cell),
                              lmer.df = "kenward-roger")
        lv <- as.character(summary(e)$Time)
        w <- as.numeric(lv == "{r['Time_1']}") - as.numeric(lv == "{r['Time_2']}")
        s <- summary(emmeans::contrast(e, list(c = w)))
        c(s$estimate, s$p.value, s$df)
    }})''')
    # A slope variance near zero puts the REML optimum on a flat boundary:
    # the two fits agree to the optimiser's tolerance (estimates ~1e-6), and
    # Kenward-Roger with ~15 df turns that into ~2e-3 in p.
    if not (close(r['diff'], rr[0], rtol=1e-4) and close(r['p'], rr[1], rtol=5e-3)
            and close(r['df'], rr[2], rtol=1e-3)):
        ok, detail = False, (f"{r['Group']} {r['Time_1']}-{r['Time_2']}: {r['diff']}, "
                             f"{r['p']}, df {r['df']} vs {list(rr)}")
        break
check('normal: change within each group equals the hand-built model', ok, detail)

# --- 3. the reference level is the baseline, wherever it is in the order -----------
kb3 = run(D1, 'order', baseline='pre', x_order='Time: post, pre')
c3 = kb3._slope_by
check('reference: the dummies measure change from the baseline, not the first level',
      c3['ref'] == 'pre' and list(c3['labels'].values()) == [('post', 'Waitlist'), ('post', 'Training')]
      and close(kb3.logLik, kb1.logLik, rtol=1e-7), f"{c3['ref']}, {c3['labels']}")
dd = kb3.data
check('reference: each dummy is 1 exactly in its time x group cell',
      all(((dd['Time'].astype(str) == lv) & (dd['Group'].astype(str) == g)).astype(float)
          .equals(dd[name]) for name, (lv, g) in c3['labels'].items()))

# --- 4. refused ---------------------------------------------------------------------
def refused(name, needle, **kw):
    try:
        run(D1, 'refused_' + name.replace(' ', '_'), **kw)
    except ValueError as e:
        check(f'refused: {name}', needle in str(e), str(e))
        return
    check(f'refused: {name}', False, 'no error raised')


refused('no slope', 'exactly one random slope', slope='')
refused('group not in x', 'must be one of the factors in x', slope_by='Trial')
refused('slope variable itself', 'is the slope variable itself', slope_by='Time')
refused('slope_correlated True', 'slope_correlated = True', slope_correlated=True)
refused('formula', 'options.formula', formula='RT ~ Time * Group + (1 | Subject)')

print()
print(f'{len(FAILED)} FAILED' if FAILED else 'All slope_by tests passed.')
sys.exit(1 if FAILED else 0)
