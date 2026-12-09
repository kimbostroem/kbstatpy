#!/usr/bin/env python3
"""Demo 26 — Random effects: variance components, testing them, per-subject estimates

Do subjects respond differently to a treatment, or does every recording just
differ from the next? With many strides per recording, a per-subject t-test of
one recording against another is "significant" for almost any two recordings,
including two recordings of the same insole: the strides measure the
recording, and the recording differs from day to day. The question is whether
the variance of individual responses (subject:condition) exceeds the
recording-to-recording variance (measurement), and that is a question about random
effects.

Data: `insoles.csv`, SIMULATED (see export_datasets.R): 12 participants, three
insoles (ws, ps, bs) at two speeds; ws and ps recorded twice, two weeks apart,
bs once. A measurement is one continuous recording of one participant in one
insole x speed x day; it holds 40 strides of peak plantar pressure. Built in: a
subject's own insole response of SD 0.03 on the log scale (about 3 %), and a
measurement effect of SD 0.035.

What to look at:

  1. Part 1, the per-subject t-tests on strides: ps against ws is
     "significant" in 18 of 24 subject x speed cells -- and ws against ws, the
     same insole recorded twice, in 13, ps against ps in 17. Counting
     significant subjects measures recording noise, not responders.
  2. VARIANCE COMPONENTS (Summary.txt, RandomEffects.csv): each term's
     variance and SD on the log scale, SD % = how many per cent one SD is.
     subject:condition (SD 0.037, 3.7 %) and measurement (SD 0.037) are of the same
     size; the stride residual is the variance of log y, trigamma(1/sigma^2).
  3. TEST OF RANDOM TERMS (RandomTest.csv): dropping the two individual-
     response terms jointly gives LR = 20.5 on 2 df, p = 1.2e-5 with the
     boundary correction (naive 3.6e-5). The subjects do respond differently,
     beyond what the recordings explain; the speed-dependent part of the
     response (subject:condition:speed) is estimated at 0, p = 1.
  4. RandomContrasts_subject_condition.png: each subject's own insole
     contrast (fixed contrast + that subject's modes) with a 95 % prediction
     interval, as a ratio. The spread is real (point 3), but the modes are
     shrunk towards the population line, and an interval excluding 1 is not a
     per-subject test: do not count them.
  5. Replication.png (replication = 'date'): each subject's ws / ps ratio on
     day 1 against day 2. Real individual responses come back two weeks
     later: r = 0.60, p = 0.04 (*) at fast speed; r = 0.46, p = 0.13 (n.s.)
     at slow speed, with 12 subjects. This is a valid test with stars, across
     subjects, where the per-subject stride tests of part 1 were not.

See STATISTICAL_NOTES.md, 'Random effects: variance components, tests and
per-group estimates'.
"""

import os

import pandas as pd
from scipy import stats

from kbstatpy import Kbstat, KbstatOptions

# --- Part 1: what per-subject tests on strides say -----------------------------
# Each recording's strides against another recording's, one t-test per
# subject and speed: the analysis the question is usually answered with.
data = pd.read_csv(os.path.join(KbstatOptions().demo_dir, 'data/insoles.csv'))


def n_significant(a, b):
    """How many of the 24 subject x speed comparisons of recording a against
    recording b (each 'condition_date') give p < 0.05."""
    hits = 0
    for _, d in data.groupby(['subject', 'speed']):
        x = d.loc[d['condition'] + '_' + d['date'] == a, 'pressure']
        y = d.loc[d['condition'] + '_' + d['date'] == b, 'pressure']
        hits += stats.ttest_ind(x, y).pvalue < 0.05
    return hits


print('Per-subject t-tests on strides, p < 0.05 out of 24 subject x speed cells:')
print(f'  ps against ws (different insoles, day 1): {n_significant("ps_d1", "ws_d1")}')
print(f'  ws against ws (the same insole, two days): {n_significant("ws_d1", "ws_d2")}')
print(f'  ps against ps (the same insole, two days): {n_significant("ps_d1", "ps_d2")}')

# --- Part 2: the mixed model ---------------------------------------------------
options = KbstatOptions()
options.in_file      = os.path.join(options.demo_dir, 'data/insoles.csv')
options.out_dir      = 'results/demo_26_random_effects'
options.y            = 'pressure'
options.y_units      = 'kPa'
options.distribution = 'gamma'                   # log link
# Fixed: insole, speed and their interaction, and the day of recording.
# Random: subject, subject x speed, subject x day, the subject's own insole
# response (subject:condition, and its dependence on speed), and the
# recording itself (measurement).
options.formula = ('y ~ condition * speed + date + (1 | subject) + (1 | subject:speed) '
                   '+ (1 | subject:date) + (1 | subject:condition) '
                   '+ (1 | subject:condition:speed) + (1 | measurement)')
# Do subjects respond differently to the insoles, beyond recording noise?
# The two individual-response terms jointly, and each on its own.
options.random_test = ('subject:condition + subject:condition:speed, '
                       'subject:condition, subject:condition:speed, measurement')
# Each subject's own insole contrasts, with a forest plot.
options.random_estimates = 'subject:condition'
# Does each subject's response come back two weeks later? The insole
# contrast on day 1 against day 2 (ws and ps were recorded on both days).
options.replication = 'date'
Kbstat(options).run_save()
