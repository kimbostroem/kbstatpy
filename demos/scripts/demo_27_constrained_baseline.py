#!/usr/bin/env python3
"""Demo 27 — Constrained baseline (cLDA) for a randomised pre/post trial

In a randomised trial the groups are equal at baseline in the population, but
in a sample of 20 per group they rarely are. When one group happens to start
worse, part of its "improvement" afterwards is regression to the mean: its
baseline was low partly by chance, and chance does not repeat. The usual Time x
Group interaction compares the CHANGES, so it charges that chance difference to
the treatment. Constrained longitudinal data analysis (cLDA) instead fits one
baseline mean for all groups -- which randomisation justifies -- and lets the
groups differ only after the intervention. It is the mixed-model counterpart of
ANCOVA on the baseline, and it keeps children who dropped out after the
baseline.

The option is options.baseline, also accepted as options.clda (the method's
name): options.clda = 'pre' is the same model.

Data: `training_rct.csv`, SIMULATED (see export_datasets.R): 40 children
randomised 20/20 to training or waitlist, reaction time before and after, six
trials per session, four drop-outs after the baseline. Built in: training makes
children 10 % faster (ratio 0.90). By chance the waitlist group started about
13 % slower.

Several trials per child and session: nested = 'time' gives each session its
own random intercept, (1 | child/time), so the groups are compared against the
session-to-session variation, not the trial-to-trial scatter.

What to look at:

  1. Part 1, the Time x Group model (results/demo_27_constrained_baseline/
     interaction): the training effect is the interaction, a ratio of the
     two groups' changes, about 0.93 (Posthoc_time.csv: 1.094 against
     1.013), p = 0.097, n.s. It subtracts the whole baseline difference,
     chance included, and pays for estimating that difference in precision.
     Its group row (p = 0.002) is the chance baseline difference, which the
     randomisation says is not a property of the groups.
  2. Part 2, cLDA (options.baseline = 'pre'): Summary.txt shows the section
     CONSTRAINED BASELINE (cLDA), the formula rt ~ cLDA + (1 | child/time),
     and the Anova rows time (change from the common baseline) and time:group
     (the group difference after training, the treatment effect): p = 0.016.
  3. Posthoc_group_by_time.csv: Waitlist / Training at post = 1.12, CI 1.02
     to 1.22, so the trained children are about 0.90 times as slow -- the
     effect that was built in. Baseline is not compared: there is one
     baseline estimate.
  4. Posthoc_time_by_group.csv: each group's change from the shared baseline.
  5. DataPlots_group_by_time.png: at pre both groups show their own raw data
     but the same estimate (white dot) -- the shared baseline.

See STATISTICAL_NOTES.md, 'Randomised pre/post designs: constrained baseline
(cLDA) or Time x Group interaction'.
"""

import os

from kbstatpy import Kbstat, KbstatOptions


def options_for(out):
    options = KbstatOptions()
    options.in_file      = os.path.join(options.demo_dir, 'data/training_rct.csv')
    options.out_dir      = os.path.join('results/demo_27_constrained_baseline', out)
    options.y            = 'rt'
    options.y_units      = 'ms'
    options.x            = 'time, group'
    options.x_order      = 'time: pre, post; group: Waitlist, Training'
    options.id           = 'child'
    options.nested       = 'time'              # (1 | child/time): one intercept per session
    options.distribution = 'gamma'             # log link: effects are ratios
    return options


# --- Part 1: the Time x Group interaction ---------------------------------------
options = options_for('interaction')
Kbstat(options).run_save()

# --- Part 2: constrained baseline (cLDA) ------------------------------------------
options = options_for('clda')
options.baseline     = 'pre'                   # or 'time: pre'; or options.clda
Kbstat(options).run_save()
