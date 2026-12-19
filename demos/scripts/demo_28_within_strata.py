#!/usr/bin/env python3
"""Demo 28 — Within factors and their error strata (`x_within`)

Six workers each operate three machines, three times per machine (`Machines`,
nlme; Milliken & Johnson 1992). The question: do the machines differ in the
productivity score?

The same data, two models:

    score ~ Machine + (1 | Worker)                         x_within = 'none'
    score ~ Machine + (1 | Worker) + (1 | Worker:Machine)  x_within = 'auto' (default)

With a random intercept per worker only, the three repeats per worker and
machine count as independent units: Machine is tested against the
repeat-to-repeat scatter, F(2, 46) = 87.8, p = 2e-16. But the workers respond
very differently to the machines (cell ICC 0.94), and that is the variation the
machine effect has to be tested against. `x_within = 'auto'` sees that Machine
varies within each worker and adds (1 | Worker:Machine), the error stratum of
the repeated-measures ANOVA: F(2, 10) = 20.6, p = 0.0003, with 2 x (6 - 1) = 10
df from the six workers. The machines still differ, but the evidence is that of
six workers, not of 54 rows; B - C drops from p = 1e-6 to p = 0.02.

With x_within = 'none', kbstatpy warns that the cells hold repeats but no
random term separates them.
"""

import os

from kbstatpy import Kbstat, KbstatOptions

for x_within in ('none', 'auto'):
    options = KbstatOptions()
    options.in_file   = os.path.join(options.demo_dir, 'data/machines.csv')   # input data file
    options.out_dir   = f'results/demo_28_within_strata/{x_within}'           # output folder
    options.y         = 'score'      # dependent variable
    options.x         = 'Machine'    # fixed-effect factor (within the workers)
    options.id        = 'Worker'     # random-effect grouping variable
    options.x_within  = x_within     # 'auto' (default): (1 | Worker:Machine) is added
    Kbstat(options).run_save()
