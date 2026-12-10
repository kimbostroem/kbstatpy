#!/usr/bin/env python3
"""kbstatpy analysis template.

Copy this file next to your data, fill in the five required options, uncomment
what you need and delete the rest.

Every commented-out line shows the value kbstatpy uses anyway, so an active line
is always a deliberate departure from the default and a commented one is a
reminder of what happens if you leave it alone.

Full reference: README.md for the option table, STATISTICAL_NOTES.md for the
reasoning behind the defaults.

Run:  python3 my_analysis.py
"""

from kbstatpy import Kbstat, KbstatOptions

options = KbstatOptions()

# Anchor in_file and out_dir to this file's folder, so they mean the same thing
# however the script was started. '' (the default) follows the working directory.
options.base_dir = 'script_dir'

# ---------------------------------------------------------------------------
# Data in, results out                                              [required]
# ---------------------------------------------------------------------------
options.in_file = 'data/my_data.csv'        # .csv or .xlsx, one row per observation, relative to base_dir
# options.in_file = 'https://uni-muenster.sciebo.de/s/<token>/download'   # or a URL / share link, no upload needed
# options.in_file = 'data/'                 # or a folder, a pattern ('data/s*.csv') or files separated by ';', stacked; source in column 'file'
# options.file_vars = 'subject_{Subject}'  # columns from the file names: subject_308.csv -> Subject = 308
options.out_dir = 'results/my_analysis'     # created if missing, relative to base_dir
# options.save_script = True                # DEFAULT: this code goes into out_dir with the results

# options.constraints = 'age > 18 & group != "pilot"'   # row filter, applied before everything else

# ---------------------------------------------------------------------------
# The model                                                         [required]
# ---------------------------------------------------------------------------
options.y  = 'my_outcome'                   # dependent variable, comma-separated for several
options.x  = 'group, condition'             # fixed factor(s), the first goes on the x-axis; '' = y ~ 1, the mean alone
options.id = 'subject'                      # random grouping factor, '' for no random effect

# options.interaction = 'auto'             # DEFAULT: every interaction the design supports
# options.interaction = ''                 # additive: main effects only, no interactions
# options.interaction = 'group, condition' # just these interact
# options.interaction = 'all'              # the full factorial; raises if not estimable
# options.interaction = 2                  # every factor in x, up to two-way
#
# 'auto' and 'all' differ only where a term is not estimable because cells
# are empty: 'auto' drops it and says so in Summary.txt, 'all' raises.

# options.covariate   = 'age'               # numeric covariates: in the model, out of the plots
# options.covariate   = 'age^2, log(dose)'  # curved: age + age^2 (centred), log of raw dose
# options.scale_covariates = False         # DEFAULT is True: centre/scale them (no test changes)
# options.slope       = 'condition'         # random slope(s) on options.id, not just an intercept
# options.slope_by    = 'group'             # that slope's variance per group (compare AIC)
# options.baseline    = 'pre'               # randomised pre/post, x = 'time, group': one baseline
#                                           # for all groups, differences only after (cLDA)

# Several grouping factors, comma-separated, are CROSSED. Use a slash to nest.
# An unsupported block term fits as a zero variance and a singular fit.
# options.id = 'subject, session'           # crossed: (1 | subject) + (1 | session)
# options.id = 'subject/repetition'         # nested:  (1 | subject) + (1 | subject:repetition)
# options.nested      = 'session'           # several trials per subject and session, session in x:
#                                           # (1 | subject/session), needed against
#                                           # pseudo-replication (see STATISTICAL_NOTES)

# A formula is a complete alternative to the fields above, not an addition to
# them: y, x and id can all be left out. Write 'y' (or 'Y') on the left as a
# placeholder and options.y fills it in, one model per entry; write a real
# column name and that one is fitted, which is handy for looking at a single
# outcome without editing options.y.
# options.formula     = 'y ~ group * condition + (1 | subject)'      # each options.y
# options.formula     = 'score ~ group * condition + (1 | subject)'  # just this one

# ---------------------------------------------------------------------------
# Distribution, only when the outcome is not roughly normal
# ---------------------------------------------------------------------------
# options.distribution = 'normal'           # normal | gamma | binomial | beta_binomial | poisson | negative_binomial | inverse_gaussian | tweedie | ordinal
# options.binomial_n   = 'n'                # y successes out of n trials (column or number): binomial / beta_binomial
# options.link         = 'auto'             # DEFAULT: identity for normal, logit for binomial, log for the rest
# options.y_transform  = 'log(y)'           # transform instead of a GLMM; EMMs are back-transformed
# options.dispersion   = 'group'            # per-group dispersion for the glmmTMB families

# ---------------------------------------------------------------------------
# Inference
# ---------------------------------------------------------------------------
# options.df_method        = 'auto'         # auto | kenward-roger | satterthwaite | asymptotic
# options.model_comparison = False          # AIC/BIC for additive vs two-way vs factorial
# options.random_test      = 'subject:condition'  # LR test of a random term ('a + b' jointly, 'all')
# options.random_estimates = 'subject:condition'  # per-subject modes and own contrasts, forest plot
# options.replication      = 'date'         # does each subject's contrast replicate across two sessions?
# options.test_value       = 175            # x = '': test the mean against this value (default 0)

# ---------------------------------------------------------------------------
# Post-hoc comparisons
# ---------------------------------------------------------------------------
# options.posthoc_compare    = 'auto'       # factor(s) to compare pairwise, '' or 'none' = off
# options.posthoc_correction = 'holm'       # holm | bonferroni | fdr | tukey | none
# options.alpha            = 0.05           # significance level; alpha_stars = 'cut' | 'scale' | 'keep'
# options.posthoc_family     = 'cell'       # what the correction spans: cell | pooled | cross
# options.y_correction       = 'none'       # correction ACROSS several dependent variables
# options.split              = 'task'       # one model per level of this column (e.g. per task)
# options.split_correction   = 'FDR'        # each contrast corrected ACROSS the split levels

# A two-level factor gives one comparison per cell, and correcting one value does
# nothing, so pCorr equals p. Set posthoc_family='pooled' if the cells should be
# corrected against each other. Summary.txt states which family was used.

# ---------------------------------------------------------------------------
# Outliers
# ---------------------------------------------------------------------------
# options.remove_outliers_prefit  = False   # drop IQR outliers (1.5 x IQR per group) before fitting
# options.remove_outliers_postfit = False   # drop residual outliers (z > 3) and refit
# options.data_outliers = 'text'            # how excluded rows show in the plot: text | plot | none

# ---------------------------------------------------------------------------
# Labels and appearance
# ---------------------------------------------------------------------------
# options.title   = 'Study A'               # title prefix, 'none' suppresses it entirely
# options.y_units = 'Nm'                    # y-axis unit(s), comma-separated for multi-y
# options.x_units = ', mg'                  # unit(s) per x factor, by position; empty = no unit
# options.wide2long = 'time = (pre, post)'               # wide columns pre, post -> factor time, values in y
# options.curve     = 'Time = (KA_0 : KA_100)'           # curves, SPM1D-style: the model at every point
# options.rename  = 'grp -> Group; grp: c1 -> Control'   # display names for variables and levels
# options.x_order = 'dose: low, medium, high'            # level order on the axis and in the tables

# options.plot_style      = 'auto'          # violin | bar | auto (bar for binary outcomes)
# options.y_scale         = 'linear'        # linear | log
# options.show_group_size = False           # annotate each group with its n
# options.show_emm_lines  = False           # reference line at each group's marginal mean
# options.color_scheme    = 'Set1'          # any matplotlib/seaborn palette name
# options.figure_display  = 'show_close'    # save_only | show_close | show_keep (all of them save)

# ---------------------------------------------------------------------------
# Optional extra analyses
# ---------------------------------------------------------------------------
# options.correlation         = 'a, b, c'   # pairwise correlations between numeric variables
# options.correlation_method  = 'pearson'   # pearson | spearman
# options.correlation_control = 'age'       # partial this out of every correlation
# options.correlation_target  = 'a'         # only these against the others (default: all pairs)
# options.correlation_correction = 'holm'   # holm | fdr | none, across the pairs
#   With options.id set the correlation is within-person (rmcorr), e.g. id = 'subject/trial'
# options.profile_across      = 'dose'      # profile across one ordered factor (>= 3 levels)
# options.ordered             = 'dose'      # trend components (linear, quadratic, cubic) of ordered factors

# ---------------------------------------------------------------------------
Kbstat(options).run_save()                  # fit, test, plot, and write everything to out_dir
