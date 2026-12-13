#!/usr/bin/env python3
"""Tests for options.baseline (cLDA) with a further factor besides Time and
Group -- a stratum such as the joint a torque was measured at.

The failure mode: cLDA took exactly two factors in x, so a design with a
within-subject factor crossed with Time and Group (every child measured at
three joints at each time point) could not use it, and had to be fitted with
a hand-built Phase factor outside kbstatpy. That route also forced the random
slope onto the hand-built factor, under a coding-dependent diagonal structure.

Guarded here, on simulated data: with x = 'Time, Group, Joint' and
baseline = 'pre', kbstatpy fits the constrained model with a common baseline
within each joint -- y ~ Time*Joint + Time:Group + Time:Group:Joint -- and
reproduces a hand-coded cell factor exactly: the likelihood, the group
contrast at follow-up within each joint, and every Anova row, the latter
against contrasts written independently in R by cell name. The group factor
is inferred as the one that never varies within subjects, can be named, and
is refused as ambiguous when two factors are constant within subjects. A
random slope on Time and the stratum works, and the baseline EMMs are shared
by the groups within each joint but not across joints.

Needs R + glmmTMB + emmeans.

Run:  python3 tests/test_clda_strata.py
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

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from kbstatpy.kbstat import Kbstat                 # noqa: E402
from kbstatpy.options import KbstatOptions         # noqa: E402

OUT = tempfile.mkdtemp(prefix='kbstatpy_clda_strata_')
FAILED = []
JOINTS = ('ankle', 'hip', 'upper')


def check(name, ok, detail=''):
    print(('PASS' if ok else 'FAIL') + f': {name}' + (f'  ({detail})' if detail and not ok else ''))
    if not ok:
        FAILED.append(name)


def close(a, b, rtol=1e-5, atol=1e-8):
    return bool(np.allclose(np.asarray(a, float), np.asarray(b, float), rtol=rtol, atol=atol))


def simulate(seed=5, n=36, dropout=3):
    """Torque-like gamma data: joints differ in level, the training effect at
    post differs by joint (none at the ankle), and every child is measured at
    every joint. Sex is a second between-subject factor, for the ambiguity."""
    rng = np.random.default_rng(seed)
    level = {'ankle': 0.0, 'hip': 0.4, 'upper': -0.3}
    effect = {'ankle': 0.0, 'hip': -0.25, 'upper': -0.12}
    rows = []
    for s in range(n):
        g = ('Control', 'Training')[s % 2]
        sex = ('f', 'm')[(s // 2) % 2]
        u = rng.normal(0, 0.25)
        uj = {j: rng.normal(0, 0.1) for j in JOINTS}
        ut = rng.normal(0, 0.1)
        for t in ('pre', 'post'):
            if s < dropout and t == 'post':
                continue
            for j in JOINTS:
                eta = (np.log(20) + level[j] + u + uj[j] + (t == 'post') * (0.05 + ut)
                       + (t == 'post') * (g == 'Training') * effect[j])
                for _ in range(3):
                    rows.append(dict(Subject=f'S{s:02d}', Group=g, Sex=sex, Time=t,
                                     Joint=j, Age=10 + s % 5,
                                     Torque=rng.gamma(20, np.exp(eta) / 20)))
    return pd.DataFrame(rows)


def run(data, name, **kw):
    csv = os.path.join(OUT, f'{name}.csv')
    data.to_csv(csv, index=False)
    o = KbstatOptions()
    o.in_file, o.out_dir, o.figure_display = csv, os.path.join(OUT, name), 'save_only'
    o.save_script, o.diagnostic_sims = False, 0
    o.y, o.x, o.id, o.baseline = 'Torque', 'Time, Group, Joint', 'Subject', 'pre'
    o.x_order = 'Time: pre, post'
    o.distribution, o.link = 'gamma', 'log'
    for k, v in kw.items():
        setattr(o, k, v)
    kb = Kbstat(o)
    with warnings.catch_warnings():
        warnings.simplefilter('ignore')
        kb.run()
    return kb


D = simulate()
kb = run(D, 'main')
c = kb._clda

# --- the model ------------------------------------------------------------------
check('group factor inferred as the between-subject one',
      c['group'] == 'Group' and c['strata'] == ['Joint'], f"{c['group']}, {c['strata']}")
check('one baseline cell per joint, follow-up cells per group and joint',
      c['cells'] == ['pre:ankle', 'pre:hip', 'pre:upper',
                     'post:Control:ankle', 'post:Control:hip', 'post:Control:upper',
                     'post:Training:ankle', 'post:Training:hip', 'post:Training:upper'],
      str(c['cells']))

with localconverter(default_converter + pandas2ri.converter):
    ro.globalenv['d_ref'] = ro.conversion.py2rpy(D)
ro.globalenv['ord_ref'] = ro.StrVector(c['cells'])
ro.r('''
d_ref$Cell <- factor(ifelse(d_ref$Time == "pre", paste("pre", d_ref$Joint, sep = ":"),
                            paste("post", d_ref$Group, d_ref$Joint, sep = ":")),
                     levels = ord_ref)
m_ref <- glmmTMB::glmmTMB(Torque ~ Cell + (1 | Subject), data = d_ref,
    family = Gamma(link = "log"),
    control = glmmTMB::glmmTMBControl(optCtrl = list(iter.max = 10000, eval.max = 10000)))
e_ref <- emmeans::emmeans(m_ref, ~ Cell)
lv <- as.character(summary(e_ref)$Cell)
cell <- function(nm) as.numeric(lv == nm)
J <- c("ankle", "hip", "upper"); G <- c("Control", "Training")
gpost <- function(j) (cell(paste("post:Control", j, sep = ":")) +
                      cell(paste("post:Training", j, sep = ":"))) / 2
gdiff <- function(j) cell(paste("post:Training", j, sep = ":")) -
                     cell(paste("post:Control", j, sep = ":"))
chg <- function(j) gpost(j) - cell(paste("pre", j, sep = ":"))
lvl <- function(j) (cell(paste("pre", j, sep = ":")) + gpost(j)) / 2
H <- list(
  Time = list(Reduce(`+`, lapply(J, chg)) / 3),
  Joint = list(lvl("hip") - lvl("ankle"), lvl("upper") - lvl("ankle")),
  `Time:Joint` = list(chg("hip") - chg("ankle"), chg("upper") - chg("ankle")),
  `Time:Group` = list(Reduce(`+`, lapply(J, gdiff)) / 3),
  `Time:Group:Joint` = list(gdiff("hip") - gdiff("ankle"), gdiff("upper") - gdiff("ankle")))
ref_anova <- do.call(rbind, lapply(names(H), function(h) {
  L <- H[[h]]; names(L) <- paste0("c", seq_along(L))
  r <- as.data.frame(emmeans::test(emmeans::contrast(e_ref, L), joint = TRUE))
  data.frame(Term = h, DF1 = r$df1, F = r$F.ratio)
}))
ref_post <- do.call(rbind, lapply(J, function(j) {
  s <- summary(emmeans::contrast(e_ref, list(c = -gdiff(j))))
  data.frame(Joint = j, est = s$estimate, p = s$p.value)
}))
''')
with localconverter(default_converter + pandas2ri.converter):
    ref_anova = ro.conversion.rpy2py(ro.r('ref_anova'))
    ref_post = ro.conversion.rpy2py(ro.r('ref_post'))
ll = float(ro.r('as.numeric(logLik(m_ref))')[0])
check('logLik equals the hand-coded cell model', close(kb.logLik, ll, rtol=1e-7),
      f'{kb.logLik} vs {ll}')

a = kb.anova_table
a = (a.to_pandas() if hasattr(a, 'to_pandas') else a).set_index('Term')
check('Anova has Time, Joint, Time:Joint, Time:Group, Time:Group:Joint and no Group term',
      list(a.index) == ['Time', 'Joint', 'Time:Joint', 'Time:Group', 'Time:Group:Joint'],
      list(a.index))
for _, r in ref_anova.iterrows():
    t = r['Term']
    ok = t in a.index and close(a.loc[t, 'DF1'], r['DF1']) and close(a.loc[t, 'F'], r['F'], rtol=1e-4)
    check(f'Anova {t}: DF and F equal the hypothesis written in R', ok,
          f"{a.loc[t, ['DF1', 'F']].tolist() if t in a.index else 'missing'} vs {r['DF1']}, {r['F']}")

entry = 'Group | Time * Joint'
ph = kb.posthoc_by_var.get(entry)
check('post-hoc entry for the group contrast within each joint', ph is not None,
      list(kb.posthoc_by_var))
if ph is not None:
    ok, detail = len(ph) == 3, f'{len(ph)} rows'
    for _, r in ref_post.iterrows():
        row = ph[ph['Joint'].astype(str) == r['Joint']]
        if len(row) != 1 or not (close(np.log(row['ratio'].iloc[0]), r['est'])
                                 and close(row['p'].iloc[0], r['p'], rtol=1e-4)):
            ok, detail = False, f"{r['Joint']}: {row[['ratio', 'p']].values} vs {r['est']}, {r['p']}"
    check('group contrast at post in each joint equals the hand-coded model', ok, detail)
check('change-from-baseline table per group and joint',
      'Time | Group * Joint' in kb.posthoc_by_var
      and len(kb.posthoc_by_var['Time | Group * Joint']) == 6)

g = kb._emm_df
pre = g[g['Time'].astype(str) == 'pre']
col = next(cc for cc in ('response', 'emmean', 'rate') if cc in g.columns)
shared = all(pre[pre['Joint'].astype(str) == j][col].nunique() == 1 for j in JOINTS)
check('baseline EMM shared by the groups within each joint, not across joints',
      shared and pre.groupby('Joint', observed=True)[col].first().nunique() == 3, str(pre))
check('Summary names the strata',
      'Strata' in kb._summary_text() and 'Joint (ankle, hip, upper)' in kb._summary_text())

# --- group factor: named, ambiguous ------------------------------------------------
kbn = run(D, 'named', x='Time, Group, Joint', baseline='Time: pre; group: Group')
check("'Time: pre; group: Group' fits the same model",
      kbn._clda['group'] == 'Group' and close(kbn.logLik, kb.logLik, rtol=1e-9))
try:
    run(D, 'ambiguous', x='Time, Group, Sex')
    check('two between-subject factors: refused as ambiguous', False, 'no error')
except ValueError as e:
    check('two between-subject factors: refused as ambiguous',
          'ambiguous' in str(e) and 'group: <factor>' in str(e), str(e))
kbs = run(D, 'sex_named', x='Time, Group, Sex', baseline='pre; group: Group')
check('ambiguity resolved by naming the group: Sex becomes a stratum',
      kbs._clda['group'] == 'Group' and kbs._clda['strata'] == ['Sex'])
try:
    run(D, 'bad_group', baseline='pre; group: Age')
    check('a group factor not in x: refused', False, 'no error')
except ValueError as e:
    check('a group factor not in x: refused', 'not one of the factors' in str(e), str(e))

# --- random slope on Time and the stratum, covariate -------------------------------
kbr = run(D, 'slope', slope='Time, Joint', covariate='Age')
f = kbr._build_formula()
check('random slope on Time and Joint with a covariate: fitted',
      'cLDA + Age' in f and 'Time' in f.split('cLDA + Age', 1)[1]
      and 'Joint' in f.split('cLDA + Age', 1)[1] and np.isfinite(kbr.logLik), f)

print()
print(f'{len(FAILED)} FAILED' if FAILED else 'All cLDA strata tests passed.')
sys.exit(1 if FAILED else 0)
