#!/usr/bin/env python3
"""Demo 23 — Successes out of n trials: binomial and beta-binomial (binomial_n)

Many scores count successes out of a number of trials: steps walked of ten,
balls caught of eight, animals ill out of a herd. `options.binomial_n` names the
number of trials n, a column or a constant, and `y` is the count of successes;
the model is then a binomial of y out of n, R's `cbind(y, n - y)`. The estimated
means are proportions, the post-hoc ratios odds ratios, and the statistics table
and data plots show the proportion y/n.

This demo uses `cbpp` (lme4): contagious bovine pleuropneumonia in 15 Ethiopian
herds, observed in four periods. `incidence` is the number of new cases among
the `size` animals of a herd in that period, so n differs from row to row:

    cbind(incidence, size - incidence) ~ period + (1 | herd)

The model is fitted twice:

  1. distribution = 'binomial'. Summary.txt reports the Pearson dispersion,
     1.24, and suggests the beta-binomial: the proportions vary between herds
     and periods more than the binomial allows.
  2. distribution = 'beta_binomial', which lets the probability itself vary.
     AIC drops by 6, Summary.txt reports the dispersion phi (about 11), and the
     comparison of period 1 with period 2, significant under the binomial
     (corrected p = .005), is not (p = .07): the binomial's standard errors
     were too small.
"""

import os

from kbstatpy import Kbstat, KbstatOptions


def base_options():
    o = KbstatOptions()
    o.in_file  = os.path.join(o.demo_dir, 'data/cbpp.csv')
    o.y        = 'incidence'                    # number of new cases ...
    o.binomial_n   = 'size'                         # ... out of this many animals
    o.x        = 'period'
    o.id       = 'herd'                         # random intercept per herd
    o.rename   = 'incidence -> Incidence; period -> Period'
    return o


o = base_options()
o.out_dir      = 'results/demo_23_beta_binomial/binomial'
o.distribution = 'binomial'
binom = Kbstat(o)
binom.run_save()

o = base_options()
o.out_dir      = 'results/demo_23_beta_binomial/beta_binomial'
o.distribution = 'beta_binomial'
# The same model written as R writes it; options.binomial_n is read from it:
#   o.formula = 'cbind(incidence, size - incidence) ~ period + (1 | herd)'
bb = Kbstat(o)
bb.run_save()

print(f'\nAIC binomial      : {binom.AIC:.1f}')
print(f'AIC beta-binomial : {bb.AIC:.1f}')
