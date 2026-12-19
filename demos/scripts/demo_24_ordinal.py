#!/usr/bin/env python3
"""Demo 24 — Ordered categories: the ordinal model (distribution = 'ordinal')

A rating from 1 to 5 has ordered categories and nothing more: the step from 1
to 2 need not equal the step from 4 to 5. `distribution = 'ordinal'` fits a
cumulative logit model (proportional odds) with ordinal::clmm, which uses the
order of the categories and not their spacing.

This demo uses `wine` (ordinal; Randall 1989): nine judges rated the bitterness
of white wines from 1 (least) to 5 (most bitter). The wines were made at two
temperatures (cold, warm), with or without skin contact:

    rating ~ temp * contact + (1 | judge) + (1 | judge:temp) + (1 | judge:contact) + (1 | judge:temp:contact)

What to look at:

  1. ANOVA: temp and contact both shift the ratings (chi-square 26.5 and 12.8),
     their interaction does not (p = .81).
  2. Posthoc_temp: emm_1, emm_2 are expected categories (cold 2.3, warm 3.5),
     the ratio is the odds ratio of a higher category, cold against warm
     (0.047: warm wine has about 21 times the odds of a higher rating).
  3. Probabilities.csv: the estimated probability of each rating per cell, and
     Proportions.png: the observed ones.
  4. Summary.txt, ORDINAL MODEL: proportional odds is not in doubt (temp
     p = .38, contact p = .88).

The second run labels the same ratings as text. `y_levels` gives their order,
lowest first; the results are identical, and the plots show the labels.
"""

import os

import pandas as pd

from kbstatpy import Kbstat, KbstatOptions


def base_options():
    o = KbstatOptions()
    o.in_file         = os.path.join(o.demo_dir, 'data/wine.csv')
    o.y               = 'rating'          # bitterness, 1 (least) to 5 (most)
    o.x               = 'temp, contact'
    o.id              = 'judge'           # random intercept per judge
    o.distribution    = 'ordinal'
    o.posthoc_compare = 'temp'
    return o


o = base_options()
o.out_dir = 'results/demo_24_ordinal/numbers'
Kbstat(o).run_save()

# The same ratings as words. Their order cannot be read from the text, so
# y_levels lists them, lowest first.
words = {1: 'none', 2: 'slight', 3: 'moderate', 4: 'strong', 5: 'extreme'}
d = pd.read_csv(os.path.join(KbstatOptions().demo_dir, 'data/wine.csv'))
d['bitterness'] = d['rating'].map(words)
os.makedirs('results/demo_24_ordinal', exist_ok=True)
d.to_csv('results/demo_24_ordinal/wine_words.csv', index=False)

o = base_options()
o.in_file  = 'results/demo_24_ordinal/wine_words.csv'
o.out_dir  = 'results/demo_24_ordinal/words'
o.y        = 'bitterness'
o.y_levels = 'none, slight, moderate, strong, extreme'
Kbstat(o).run_save()
