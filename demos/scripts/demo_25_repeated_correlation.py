#!/usr/bin/env python3
"""Demo 25 — Repeated-measures correlation (options.id in a correlation)

Rows that are repeated measurements of the same people are not independent.
Correlated as if they were, the r mixes two different things -- how people
differ from each other, and how a person's own measurements move together --
and the df count every row as a new person, so the p-value is far too small.
With options.id set, kbstatpy computes the repeated-measures correlation
(rmcorr; Bakdash & Marusich 2017): one intercept per person, one common
within-person slope, df = N - persons - 1. The between-person correlation, on
the person means, is reported beside it.

Part 1 uses `bland1995` (rmcorr; Bland & Altman 1995): intramural pH and PaCO2,
measured 3 to 9 times in each of 8 subjects. Within subjects the two are
clearly negatively related (r = -0.51, df = 38, p < .001, the values R's rmcorr
gives); between subjects there is nothing (r = 0.08, n = 8).

Part 2 uses `gait.csv`, SIMULATED (see export_datasets.R): 12 participants,
three orthoses x two speeds, so 6 measurements each. A measurement is one
continuous recording of one participant in one orthosis x speed combination,
here 20 gait cycles. ("Trial" is kept for a repetition of the same condition
on the same participant, of which this design has none.) The id is nested,
id = 'subject/measurement', and the correlation is computed at three levels:

  r_between       subject means, n = 12, df = 10
  r               measurement means with one intercept per subject: the main result,
                  df = 72 - 12 - 1 = 59 (58 with speed partialled out)
  r_within_measurement
                  the cycles, with one intercept per measurement, df = 1367; its
                  p is optimistic, since consecutive cycles are autocorrelated

What to look at:

  1. The naive analysis (no id) reports knee flexion and KCF as weakly
     NEGATIVELY correlated, r = -0.11 on df = 1438, "significant". Both parts
     of that are wrong: within a participant the relation is strongly positive
     (r = 0.84), between participants strongly negative (r = -0.92); pooled,
     they cancel to a small number with a tiny, meaningless p.
  2. correlation_target = 'KCF, HCF' correlates only the two contact forces
     with the other variables (5 pairs instead of 6 here; with many variables
     the saving is large, and so is the gain in power after the correction).
  3. correlation_control = 'speed': walking fast lengthens the stride AND
     raises the forces. Without the control stride length and KCF correlate at
     r = 0.79 within participants; with speed partialled out, r = -0.18, n.s.
     The association was speed.
  4. p_adj is Holm-corrected across the pairs (the default), per level.
  5. The scatter plot gives each participant a colour, and the parallel lines
     are the rmcorr model: one slope, one intercept per participant.
  6. CorrelationSummary.txt says which rows, participants and measurements were used,
     what each column is, and which mixed model to fit instead if individual
     slopes or a non-normal outcome are of interest.

See STATISTICAL_NOTES.md, 'Repeated-measures correlation', for the full
treatment.
"""

import os

from kbstatpy import Kbstat, KbstatOptions

# --- Part 1: bland1995, one level of repetition -------------------------------
options = KbstatOptions()
options.in_file     = os.path.join(options.demo_dir, 'data/bland1995.csv')
options.out_dir     = 'results/demo_25_repeated_correlation/bland1995'
options.correlation = 'pH, PaCO2'
options.id          = 'Subject'          # rows are repeated measurements of a subject
Kbstat(options).run_save()

# --- Part 2: gait, cycles in measurements in participants ---------------------
def gait(**kw):
    o = KbstatOptions()
    o.in_file     = os.path.join(o.demo_dir, 'data/gait.csv')
    o.correlation = 'knee_flexion, stride_length, KCF, HCF'
    for k, v in kw.items():
        setattr(o, k, v)
    return o

# What not to do: every cycle treated as an independent person.
Kbstat(gait(out_dir='results/demo_25_repeated_correlation/gait_naive')).run_save()

# Participants, measurements and cycles; only the contact forces against the rest;
# speed partialled out of every correlation.
Kbstat(gait(out_dir='results/demo_25_repeated_correlation/gait',
            id='subject/measurement',
            correlation_target='KCF, HCF',
            correlation_control='speed')).run_save()
