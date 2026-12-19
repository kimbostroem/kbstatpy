import os
import warnings
from dataclasses import dataclass, field

# Absolute path to the bundled demo folder (a sibling of this package in the
# source tree). Convenience anchor for the demos; present when running from the
# repo, which is the only place the demos live.
_DEMO_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'demos')


@dataclass
class KbstatOptions:
    """Configuration for a kbstat analysis run.

    The list-valued options (x, slope, interaction, covariate, y_units, x_units,
    correlation, correlation_control, correlation_target) all accept either a Python list or a
    comma-separated string, and all default to '' rather than []. They used to be
    split between the two spellings for no reason anyone could name, which left
    the documented default depending on which one an option happened to carry.
    """

    # Data input / output
    # A file or URL, or several: a folder (its .csv/.xlsx/.xls files), a glob
    # pattern ('data/**/*.csv'), parts separated by ';', or a list. Several
    # files are stacked row by row, each row's source file in a column 'file'.
    in_file: object = ''
    # Columns taken from each file's name, by a template with {placeholders}:
    # 'subject_{Subject}' reads subject_308.csv as Subject = 308, and
    # '{Subject}_{Time}' reads S01_pre.csv as Subject = S01, Time = pre.
    # Text outside the braces must appear literally; '{*}' skips a part. With
    # '/' the template also covers folders: '{Subject}/{Time}' reads
    # S01/pre.csv. A name that does not match is an error. The columns follow
    # 'file'; numbers become numbers, as in a data file ('' = off).
    file_vars: str = ''
    out_dir: str = ''

    # Directory that a relative `in_file` / `out_dir` is resolved against.
    # '' (default) leaves them relative to the working directory, which is set
    # by whatever started the script: an IDE run button, a terminal, a cron
    # entry and a double-click each pick a different one, so the same relative
    # path can read or write somewhere unintended without saying so.
    #   'script_dir'  the calling script's own folder ('auto' is a synonym,
    #                 and Kbstat.script_dir() returns the same folder as a path)
    #   <path>    that folder, absolute or itself relative to the working dir
    # These are keywords, so a directory of the same name has to be spelled in
    # a way that cannot be one: './auto', or an absolute path. Assigning a
    # keyword while such a directory exists warns rather than choosing
    # silently. Neither word is one people name folders: 'scripts' is the
    # common name, and it is not a character away from either keyword.
    # The keyword is resolved the moment it is assigned, so `options.base_dir`
    # afterwards holds the real path rather than the word -- print it and you
    # see where the analysis will read and write. Absolute in_file/out_dir are
    # unaffected.
    #
    # Unlike Kbstat.chdir() this moves nothing: the process keeps its
    # working directory, and only kbstatpy's own paths are anchored. Use the
    # chdir when the whole script should be anchored, base_dir when just the
    # analysis should, or when one script writes several analyses under
    # different roots.
    base_dir: str = ''

    #: Values of `base_dir` that mean "the calling script's folder".
    #: 'script_dir' says what it resolves to and matches the method of the same
    #: name; 'auto' is the spelling the other keyword-taking options use.
    #: Deliberately not 'script' or 'local': `scripts/` and `local/` are real
    #: folder names, and the first differs from the keyword by one character.
    _BASE_DIR_KEYWORDS = ('script_dir', 'auto')

    def __post_init__(self):
        # Not a field: it is captured, not configured, and stays out of the
        # option table, repr and equality.
        from ._scriptdir import _caller_source
        object.__setattr__(self, '_source', _caller_source())

    def __setattr__(self, name, value):
        """Resolve a `base_dir` keyword as it is assigned.

        At assignment the caller is the script, which is what the keyword
        names; resolving later, inside a run, would answer with whichever
        module happened to call in. Resolving here also means the attribute
        holds a path from then on, so printing it shows where the analysis
        will read and write rather than the word that was typed.
        """
        if (name == 'base_dir' and isinstance(value, str)
                and value.strip().lower() in self._BASE_DIR_KEYWORDS):
            from ._scriptdir import script_dir
            if os.path.isdir(value.strip()):
                warnings.warn(
                    f"options.base_dir={value!r} is a keyword meaning the "
                    f"script's folder, and a directory of that name also "
                    f"exists here. Taking the keyword; write "
                    f"'./{value.strip()}' or an absolute path to mean the "
                    f"directory.", stacklevel=2)
            resolved = script_dir()
            if resolved is None:
                warnings.warn(
                    f"options.base_dir={value!r} needs a script to locate, and "
                    f"there is none here (interactive session, notebook, or "
                    f"exec()); falling back to the working directory.",
                    stacklevel=2)
                resolved = os.getcwd()
            value = resolved
        if not name.startswith('_') and name not in _field_names():
            # A dataclass takes any attribute, so options.interations = 2 was
            # kept without a word and the analysis ran with the default: a
            # typo became a different model. A warning, not an error, so that
            # an older script with a since-renamed option still runs.
            import difflib
            close = ([_MEANT[name]] if name in _MEANT else
                     difflib.get_close_matches(name, sorted(_field_names()), n=1, cutoff=0.6))
            warnings.warn(
                f"options.{name} is not a kbstatpy option and has no effect"
                + (f"; did you mean options.{close[0]}?" if close else '.'),
                stacklevel=2)
        object.__setattr__(self, name, value)

    # Absolute path to the bundled demo folder, for example inputs, e.g.
    #   os.path.join(options.demo_dir, 'data/sleep.csv')
    # (Outputs need no such anchor: a relative out_dir resolves against the
    # current working directory, so out_dir='results/my_run' already lands there.)
    demo_dir: str = field(default_factory=lambda: _DEMO_DIR)

    # constraints: a pandas query string applied to every y, or a list with
    # one per y (matched by position, like y_units; '' = no filter)
    constraints: object = ''

    # Model specification
    formula: str = ''
    y: object = ''            # str for a single dependent variable, or list[str] to iterate
    # Unit labels, matched to y / x BY POSITION, so an entry's place is what ties
    # it to a variable. An empty entry means that variable has no unit ('1' does
    # the same, and is what the MATLAB kbstat used); ', mg' labels the second
    # factor only. A spec that is empty throughout means no units at all.
    y_units: object = ''      # e.g. 'ms', or 'kg, N, m' for multi-y
    x_units: object = ''      # e.g. ', mg' or '1, mg'
    correlation: object = ''  # variables for pairwise correlation analysis (list or comma-separated)
    correlation_method: str = 'pearson'  # 'pearson' | 'spearman' — for the raw and partial correlations
    correlation_control: object = ''  # variable(s) to partial out of every correlation, e.g. 'Age' (list or comma-separated); adjusts both the raw and partial tables and is not shown in the matrix
    # Correlate only these variables with the others, instead of every pair
    # (list or comma-separated). '' (default) = all pairs. Not tied to y or x.
    correlation_target: object = ''
    # Correction of the correlations' p across the reported pairs (one family
    # per level with a nested id): 'holm' (default) | 'fdr' (Benjamini-
    # Hochberg) | 'none'. Significance stars and colours use the adjusted p.
    correlation_correction: str = 'holm'
    # Partial correlation of each pair on all the other correlated variables.
    # 'auto' (default): on without options.id, off with it, where conditioning
    # every pair on all the rest is rarely what is meant and nearly degenerate
    # with many variables. True / False force it.
    correlation_partial: object = 'auto'
    # optional transform expression using 'y' as placeholder, e.g. 'log(y)'; one
    # per y as a list, like constraints ('' = none). Plots stay in original units.
    y_transform: object = ''
    x: object = ''           # fixed-effect factor(s) (list or comma-separated)
    x_order: object = None   # dict {var: [level, ...]} or list (applied to x[0]) to reorder factor levels
    rename: object = None    # str 'var: old -> new, old -> new; var2: ...' or dict {var: {old: new}} — applies to any column
    # Wide data to long, right after reading: 'time = (pre, post)' stacks the
    # columns pre and post into one column named after options.y ('value' if
    # options.y is empty, which the log mentions), and a new
    # factor time whose levels are the column names. Every other column is
    # repeated on each new row. Several within-unit factors, separated by ';',
    # list their LEVELS: 'side = (L, R); time = (pre, post)' stacks the columns
    # L_pre, L_post, R_pre, R_post, the levels joined by '_' in entry order
    # (with one factor, the levels are the column names). A missing
    # combination warns. Levels are ordered as listed unless x_order says
    # otherwise. Runs before everything else, so rename,
    # x_order, constraints and split all see the long data. Each wide row is
    # one unit, so when options.id is empty it becomes 'wide_row', created as
    # the row number of the wide file; a set options.id missing from the data
    # is created the same way under its own name.
    # One per y as a list, like constraints ('' = off).
    wide2long: object = ''
    # Curves (SPM1D-style): the model is fitted at every point of a curve and
    # each term gets an F curve, each pairwise comparison a t curve, tested
    # against one threshold for the whole curve from random field theory.
    #   'Time'                    long data: the column of curve points
    #   'KA_0 : KA_100'           wide data: a range of columns, first : last
    #   'Time = (KA_0 : KA_100)'  the same, naming the column it creates
    # In wide data the points are the numbers the column names end with, else
    # 0 to 100 %. Points must be equally spaced and every curve complete.
    # Normal models only (LM, LMM). '' (default) = off.
    curve: str = ''
    # Random grouping factor(s). One name, or several separated by commas, in
    # which case each gets its own random intercept and they are CROSSED:
    # 'subject, session' -> (1 | subject) + (1 | session). lme4's nesting
    # operators are accepted inside a name and mean what they do in lme4:
    #   'subject/trial'  -> (1 | subject) + (1 | subject:trial)   [trial nested]
    #   'subject:trial'  -> (1 | subject:trial)                   [that pair only]
    # Use the nested form when the second factor's labels are reused inside each
    # level of the first (a replicate index 1, 2, 3 ... per subject). Read as
    # crossed, such a factor would pool replicate 1 across all subjects, which is
    # not a thing; kbstatpy inspects the data and warns when it sees that shape.
    # The nested reading is not automatically the right one either: a block term
    # the data do not support fits as a zero variance component and a singular
    # fit, and one grouping factor is then the better model.
    # Random slopes (options.slope) attach to the FIRST grouping factor; the rest
    # get intercepts only.
    id: str = ''
    # A factor nested in the (first) grouping factor of id: nested = 'session'
    # with id = 'subject' fits (1 | subject/session), i.e. (1 | subject) +
    # (1 | subject:session), one intercept per subject and per subject-session
    # cell. It is what several trials per subject and condition need: without
    # it the condition is tested against trial-to-trial scatter, and the
    # p-values are too small (pseudo-replication; see STATISTICAL_NOTES.md).
    # Name the condition, not the trial number. The same as writing
    # id = 'subject/session', which sets it too. '' (default) = none.
    nested: str = ''
    # Which factors of x are WITHIN factors (vary inside each unit of id). Each
    # gets a random intercept per unit and level, (1 | subject:A), and each
    # combination of within factors one per unit and cell, (1 | subject:A:B):
    # the error strata of a repeated-measures ANOVA, Error(subject/(A*B)), so
    # every within effect is tested against how that effect varies between
    # units. Without them, repeated values per cell count as independent units
    # (pseudo-replication) and p comes out too small.
    #   'auto' (default) — the factors of x whose level changes within at least
    #           one unit of id.
    #   'A, B' (or a list) — these factors; each must vary within units.
    #   '' or 'none' — off: (1 | subject) only, as before 2.10.
    # A term is added only where its cells hold more than one row; with one row
    # per cell it would be the residual itself and is left out (Summary.txt
    # says so). Needs options.id; ignored when options.formula is given, which
    # writes the random part itself.
    x_within: object = 'auto'
    slope: object = ''       # random slope(s) on id (list or comma-separated)
    # Constrained longitudinal data analysis (cLDA) for randomised pre/post
    # designs: 'Time: pre' (or just 'pre', if only one factor of x has that
    # level) names the baseline. With x = 'Time, Group' the model is then
    # y ~ Time + Time:Group with ONE baseline mean shared by all groups, so
    # they differ only at the follow-ups -- the mixed-model analogue of
    # ANCOVA on the baseline, which keeps subjects measured at baseline only.
    # Anova: Time (change from the common baseline) and Time:Group (group
    # differences at follow-up); post-hoc: each group contrast at each
    # follow-up and each group's change from baseline. A further factor in x
    # (x = 'Time, Group, Joint') is a stratum: a common baseline within each
    # of its levels. The group is the factor that does not vary within
    # subjects; name it if that is ambiguous: 'Time: pre; group: Group'.
    # See STATISTICAL_NOTES.md for when it is the right model.
    # '' (default) = off, the ordinary Time x Group model.
    baseline: str = ''
    # Random-effect correlation structure for the slopes. Accepts True, False, or
    # 'auto' (the default).
    #   True   fits the full covariance among the random intercept and slopes,
    #          (1 + s | id). If that fit is singular a warning suggests 'auto'/False.
    #   False  fits an uncorrelated (diagonal) structure — glmmTMB diag(1 + s | id)
    #          for the non-gaussian families, lme4's (1 + s || id) for gaussian
    #          LMMs — which drops the correlation parameters and avoids the
    #          near-singular fits a many-level factor slope can otherwise produce.
    #   'auto' fits the correlated structure first and, only if it comes back
    #          singular (non-positive-definite Hessian / boundary correlation /
    #          non-finite likelihood), refits with the uncorrelated (diagonal)
    #          structure. The fallback is reported in Summary.txt and the
    #          diagnostics footer. Ignored when an explicit `formula` is supplied.
    slope_correlated: object = 'auto'
    # A random-slope variance of its own for each level of a group factor:
    # slope = 'Time', slope_by = 'Group' fits (1 | id) + uncorrelated slope
    # terms, one per later level of Time and group, coded as change from the
    # first level of Time (with options.baseline, the baseline). The analogue
    # of dispersion = 'Group' for the slope. Opt-in, more parameters: compare
    # the AIC with the shared variance before relying on it. '' = off.
    slope_by: str = ''
    # Which factors are allowed to interact. Either name the terms, or describe
    # the structure and let kbstatpy write them out:
    #   'auto'          every interaction the DESIGN can support (default)
    #   ''              additive, main effects only
    #   'A, B'          just those factors interact  -> A * B
    #   [['A','B'], ['C','D']]   separate interaction terms
    #   2, 3, ...       every factor in x, up to that order (R's (A+B+C)^n)
    #   'all'           the full factorial, every order
    # The default was '' up to 1.21.0. An additive model asserts that each
    # factor's effect is the same at every level of the others, which makes the
    # post-hoc contrast identical in every cell by construction; an untested
    # assumption of no interaction is still an assumption, and it is better made
    # deliberately than by omission. Set interaction='' to ask for it.
    # 'auto' and 'all' fit the same structure whenever the design is complete.
    # They differ only when a term is not estimable because the design has empty
    # cells: 'auto' leaves that term out and reports it in Summary.txt, while
    # 'all' (and an explicit order or term list) raises, naming the term and the
    # missing cells. Use 'all' when the structure is pre-specified and you want
    # to be told the data cannot carry it.
    # Estimability is judged on the model matrix alone -- which cells were
    # observed -- and never on the response, so this is not model selection: a
    # term whose cells are missing cannot be estimated whatever the data say.
    # (options.model_comparison is the other case, where the likelihood IS
    # consulted, and which therefore reports rather than chooses.) A term that is
    # only PARTIALLY estimable is kept: R drops the redundant column and the
    # remaining contrasts are real, so removing the whole term would discard
    # estimable information that nothing requires us to lose.
    # An order at or above the number of factors is the full factorial; 1 is the
    # additive model. 'auto' and 'all' are reserved -- a factor may not be named
    # either.
    interaction: object = 'auto'

    # GLM settings
    # distribution and link apply to every y, or take one entry per y, matched
    # by position like y_units: a list or a comma-separated string, e.g.
    # 'poisson, binomial, normal'. An empty entry means the default.
    distribution: object = 'normal'
    # 'auto' is the link kbstatpy recommends, not R's canonical one: identity
    # for normal, logit for binomial, log for the rest. The two differ only for
    # gamma and inverse Gaussian, where R's canonical links (inverse and
    # 1/mu^2) decrease in the mean, so every coefficient reads backwards.
    # Kbstat._DEFAULT_LINKS holds the departures; name a link to override.
    link: object = 'auto'
    # Offset: an expression added to the linear predictor with its coefficient
    # fixed at 1, in R's sense (glmmTMB's offset()). For counts observed over
    # different exposures -- trials of different length, areas of different
    # size -- 'log(duration)' makes the model one of the rate, count/duration.
    # It is on the link scale, so under a log link the exposure needs its log.
    # '' (default) = none. One per y as a list, like constraints. An
    # offset(...) term in options.formula is read into this option.
    offset: object = ''
    # Number of trials for an outcome of k successes out of n: a column name
    # (n varies by row) or a number (the same n everywhere). y is then the
    # count of successes, the model is binomial or beta_binomial of y out of
    # n -- R's cbind(y, n - y) -- and tables and plots show the proportion
    # y/n. '' (default) = y is binary 0/1. One per y as a list, like offset.
    # Not called 'trials': MATLAB kbstat's options.trial nests a trial
    # variable in the subject (here options.id = 'subject/trial'), and
    # options.trial, nested and trials are refused with that hint.
    binomial_n: object = ''
    # The categories of an ordinal y (distribution = 'ordinal'), lowest first:
    # a list or a comma-separated string, e.g. 'never, sometimes, often'. Needed
    # when y holds text; numbers are ordered by value without it. Every value
    # of y must be one of them. '' (default) = the values of y in numeric order.
    y_levels: object = ''
    # Dispersion model for the glmmTMB families (Gamma, inverse Gaussian, etc.):
    # the right-hand side of glmmTMB's dispformula. '' (default) = constant
    # dispersion (~1). Give a factor name, e.g. 'JointGroup', to let the
    # dispersion vary by that factor (dispformula = ~ JointGroup), which is useful
    # when pooled groups differ widely in scale/scatter. Ignored for gaussian
    # (LM/LMM) models.
    dispersion: str = ''
    fit_method: str = 'MPL'
    # Maximum optimizer iterations / function evaluations for the glmmTMB fit
    # (non-Gaussian GLMMs). Large fixed-effect models — e.g. a factor*factor
    # interaction with many levels — can hit the optimizer's default cap and emit
    # a benign "iteration limit reached" convergence warning even when the fit is
    # already at the optimum; raising this lets them converge cleanly. Only
    # affects glmmTMB fits (gamma, binomial, Poisson, ...).
    max_iterations: int = 10000

    # Denominator-df method for the fixed-effect tests (ANOVA F and post-hoc
    # contrasts), used identically for both so the two strata stay consistent:
    #   'auto'          (default) Kenward-Roger for Gaussian LMMs when the R
    #                   package pbkrtest is installed, else Satterthwaite; exact
    #                   residual df for plain LMs; asymptotic (Wald z, df=Inf)
    #                   for GLMMs.
    #   'kenward-roger' force Kenward-Roger (Gaussian LMM + pbkrtest only).
    #   'satterthwaite' force Satterthwaite (Gaussian LMM).
    #   'asymptotic'    force asymptotic Wald z (df=Inf).
    # A request unavailable for the fitted model/dataset warns and falls back
    # (see Kbstat._validate_df_method). Aliases: 'kr', 'satt', 'wald'.
    df_method: str = 'auto'

    # Observation count above which df_method='auto' stops using Kenward-Roger
    # and uses Satterthwaite instead. A cost threshold, not a statistical one:
    # KR's cost grows as roughly n^2.5 (80 s at n = 18000 against a flat ~0.06 s
    # for Satterthwaite) while the two methods stop differing meaningfully above
    # roughly a thousand observations, so the default sits at the knee of the
    # cost curve with a wide margin above the convergence point. An explicit
    # df_method='kenward-roger' is still honoured at any n (with a warning about
    # the cost); set kr_max_obs=0 to lift the cap for 'auto' as well.
    # STATISTICAL_NOTES.md carries the measured timings and df comparisons.
    kr_max_obs: int = 5000

    # Report ML information criteria for a ladder of fixed-effect structures
    # (additive, all two-way, full factorial) alongside the fitted model, so what
    # the chosen structure costs is visible instead of implicit. Off by default.
    #
    # It is a REPORT, never a selection. Choosing a structure by AIC and then
    # quoting the winner's p-values as if it had been fixed in advance inflates
    # them: over 300 simulated datasets containing no interaction at all, a
    # search of this same ladder kept one 30.7% of the time and called it
    # significant in 13.0% of runs, against the 5.0% a pre-specified test gives.
    # The model that is fitted, tested and reported stays the one you asked for.
    # The table is followed by a reading of it: structures within 2 AIC of the best
    # are called indistinguishable and parsimony breaks the tie, so a gap of a
    # fraction of a unit is not presented as a result.
    #
    # Costs one extra fit per rung, with the random-effect structure held fixed;
    # that is about a second per variable on 18 000 rows with a random intercept,
    # more with random slopes, which dominate the cost far more than row count.
    model_comparison: bool = False

    # Likelihood-ratio test of random terms: does a grouping factor vary
    # beyond what the other terms already explain? Each named term is dropped
    # and the model refitted without it (lmer by REML, since the fixed part is
    # the same in both; glmmTMB by ML). 'subject:condition' tests one term;
    # 'subject:condition, trial' (or a list) tests each separately;
    # 'subject:condition + subject:condition:speed' drops both jointly; 'all'
    # tests every term on its own. A variance tested at 0 is on the edge of
    # its range, so p uses the chi-bar-square mixture (for one variance: half
    # the naive p); the naive p is reported beside it. Written to
    # RandomTest.csv and Summary.txt. '' (default) = off.
    random_test: object = ''

    # Per-group estimates of random terms (conditional modes, BLUPs), with
    # their conditional SD and a 1 - alpha interval: 'subject:condition', a
    # list, or 'all'. For a term that crosses the grouping factor with fixed
    # factors (subject:condition), each subject's own contrasts are added: the
    # fixed contrast plus the difference of that subject's modes, with
    # prediction-error intervals, and a forest plot. Modes are shrunk towards
    # 0, and an interval that excludes 0 is not a per-subject significance
    # test (STATISTICAL_NOTES.md). Written to RandomEstimates_<term>.csv and
    # RandomContrasts_<term>.csv/.png. '' (default) = off.
    random_estimates: object = ''

    # Do individual responses replicate? Name the factor whose two levels are
    # repeat measurements of the same conditions (e.g. 'date' with d1, d2: the
    # same insoles recorded two weeks apart). For each unit (the first
    # grouping factor of id) and each pair of levels of the first other
    # factor in x, the contrast of the measurement means is formed separately
    # in each repeat, and repeat 1 is plotted against repeat 2, one panel per
    # pair and level of the remaining factors. Ratios under a log link (or a
    # log y_transform), differences otherwise. Pearson r across units with
    # its p and significance stars: real individual responses come back in
    # the second repeat (r > 0); pure noise does not (r near 0). Only pairs
    # measured in both repeats are used. Replication.csv/.png. '' = off.
    replication: str = ''

    # The value the mean is tested against in an intercept-only model
    # (`y ~ 1`, `y ~ 1 + (1 | id)`: no x and no covariate), in the units of y.
    # Without a random effect this is the one-sample t-test. None (default)
    # tests against 0 on the scale the model is fitted on -- 0 for a normal
    # outcome, which is what a column of differences is tested against -- and
    # draws no reference line, since 0 is often far outside the data. A number
    # is tested on the response scale (passed through y_transform or the link)
    # and drawn as a dashed line in the data plot. Ignored when x or a
    # covariate is set.
    # Significance level: it decides what is significant -- 'n.s.', the plot
    # brackets, the trend lines, the curve thresholds (options.curve) -- and
    # the confidence level, 1 - alpha (90 % at 0.10), of every interval.
    alpha: float = 0.05
    # What the stars mean when alpha is not .05:
    #   'cut'   usual levels (*** .001, ** .01, * .05), a p at or above alpha
    #           is n.s.; above .05 a p between .05 and alpha is '+' (default)
    #   'scale' levels follow alpha: * alpha, ** alpha/5, *** alpha/50
    #   'keep'  usual levels whatever alpha (a '*' may then not be significant)
    alpha_stars: str = 'cut'
    test_value: object = None

    # Write the code that created these options into out_dir beside the
    # results, so a results folder always carries the analysis that produced
    # it: a script is copied under its own name, a notebook cell is written as
    # analysis.py with the run call appended. Nothing is written where no
    # source is recoverable (a REPL line, exec() of a string).
    save_script: bool = True

    # Format of the result tables (Anova, Posthoc_<x>, Statistics, ...):
    # 'csv' (default), 'xlsx', or both ('csv, xlsx'). csv opens everywhere,
    # also in JupyterLab, which cannot open .xlsx. A table with several sheets
    # is one workbook as .xlsx and one <stem>_<sheet>.csv per sheet as csv.
    table_out: object = 'csv'

    remove_outliers_prefit: bool = False   # IQR-based outlier removal per group before fitting
    remove_outliers_postfit: bool = False  # Pearson-residual outlier removal after fitting (refits model)

    # Covariates: included in model and ANOVA, excluded from plots and post-hoc
    covariate: object = ''   # numeric covariates (list or comma-separated)
    # Centre and scale the numeric covariates to z-scores before fitting.
    # On by default, because it conditions the optimisation better and costs
    # nothing: a covariate that is not in an interaction has its coefficient and
    # its standard error divided by the same number, so every t, F and p is
    # identical either way. It does not make the fit better in any statistical
    # sense -- the likelihood is the same -- it makes it better behaved
    # numerically, which shows only where an ill-scaled model would otherwise
    # struggle to converge.
    # Data.csv keeps the covariates in their own units and adds the fitted
    # z-scores beside them as <name>_scaled, so nothing is lost and the
    # transform is visible. Summary.txt names the scaled covariates.
    # Categorical and constant covariates are left alone. Only covariates are
    # affected: options.x is cast to factors, so a numeric variable there is a
    # grouping factor, not a continuous predictor to rescale.
    scale_covariates: bool = True

    # Plot settings
    # Data-plot title prefix. When set, the title becomes '<title> (<DV>)',
    # e.g. title='Static' -> 'Static (Torque Amplitude)'. In a multi-y run each
    # variable still gets its own display name in the parentheses. Empty (default)
    # keeps the plain dependent-variable name as the title. title='none' (case-
    # insensitive) suppresses the title entirely -- no text and no vertical space
    # reserved for it -- while leaving the y-axis label untouched (the y-axis
    # label and title both otherwise derive from the same variable display name,
    # so this is the only way to drop the title alone).
    title: str = ''
    # Font family for plot titles (suptitles), distinct from the body font.
    # Empty (default) derives the title font from the body font (see `font`):
    # a condensed/narrow variant when one is installed (e.g. 'Arial' ->
    # 'Arial Narrow', 'DejaVu Sans' -> 'DejaVu Sans Condensed'), otherwise the
    # body font itself. So titles match the body font, using a condensed face
    # only where that exact variant exists. Set a family name (or list of
    # names) to override.
    title_font: object = ''
    color_scheme: str = 'Set1'
    color_sat: float = 0.9
    color_alpha: float = 0.5
    # Matplotlib font family (or ordered fallback chain) for body text on all
    # plots. The default is Helvetica: the real font on macOS/Windows, and the
    # bundled TeX Gyre Heros clone on Linux/Colab, so it renders as Helvetica on
    # every platform with no system font install. kbstatpy also bundles Latin
    # Modern Sans (LaTeX's Computer Modern sans) and TeX Gyre Termes (a Times
    # clone), all registered on import. Override with any family name or
    # comma-separated chain; a request for Helvetica/Arial or Times falls back to
    # its bundled clone where the real font is absent, rather than dropping to the
    # visibly-different DejaVu Sans. Convenient case-insensitive aliases:
    # 'Sans'/'Modern' -> Latin Modern Sans (the LaTeX look), 'Times' -> Times New
    # Roman; any family name is also matched case-insensitively. matplotlib tries
    # each family in order, so a missing one never warns. '' or 'auto' uses
    # matplotlib's own default (DejaVu Sans). The title font derives from this (see
    # title_font). To match this style in a hand-built matplotlib figure that
    # bypasses Kbstat.run_save() entirely, call the public Kbstat.apply_font()
    # before building it.
    font: str = 'Helvetica, DejaVu Sans'
    # Previous default (matplotlib's own, DejaVu Sans) — restore this line to
    # roll back the Helvetica-first chain above:
    # font: str = ''
    plot_style: str = 'auto'   # 'auto' | 'violin' | 'bar'
    # Annotate each plotted group with its observation count ('n=12'), placed
    # just above the group's violin (or its CI bar in bar style). Off by default
    # in both styles; before this option existed the counts were drawn
    # unconditionally in bar style, so bar plots lose them unless this is set.
    # The significance brackets are stacked above the labels and keep a visible
    # gap from them, so switching the labels on pushes the brackets up rather
    # than colliding with them. 'true'/'false', 'on'/'off', 'yes'/'no' and 'none'
    # (= off) are accepted alongside True/False.
    show_group_size: object = False
    # Draw a horizontal reference line across the whole panel at the height of
    # every plotted group's EMM (the marginal mean already marked by the white
    # dot), in that group's own colour. It lets a group's level be read off
    # directly against the other groups' distributions, instead of comparing dot
    # heights by eye across the panel. Applies to the data plots (violin and bar style alike); each panel
    # uses its own EMMs, and where none is available the line follows the same
    # median fallback as the dot.
    #   False (default)  no lines
    #   True             lines in the default style, dotted — it recedes furthest
    #                    behind the violins and brackets, so a line crossing a
    #                    violin cannot be mistaken for plotted data
    #   '-' | '--' | ':' | '-.'  or the matplotlib names 'solid' | 'dashed' |
    #                    'dotted' | 'dashdot' — lines in that style. Solid reads
    #                    calmest and makes the group colours easiest to attribute,
    #                    at the cost of looking more like plotted content.
    # 'true'/'false', 'on'/'off' and 'yes'/'no' are accepted alongside True/False,
    # and 'none' means off (not matplotlib's invisible 'none' style).
    show_emm_lines: object = False
    # How the x-axis of the data plot labels the first factor's levels:
    #   'variable_below_levels' (default) level names as tick labels, with the
    #                           variable name as the axis label below them
    #   'variable_equals_level' each tick reads '<variable> = <level>'
    #                           (e.g. 'State = normal'); no separate axis label
    #   'levels'                only the level names; the variable name is hidden
    #   'none'                  no x-axis labelling at all (neither level ticks
    #                           nor variable name)
    x_label: str = 'variable_below_levels'
    # How the y-axis of the data plot is labelled:
    #   'variable_with_units' (default) variable name plus '[units]' when units are set
    #   'variable_only'                 variable name only, no units
    #   'none'                          no y-axis label at all
    y_label: str = 'variable_with_units'
    # How data outliers (flagged by remove_outliers_prefit/postfit) appear in the
    # data plot. With 'text'/'hide' the outlier points are not drawn, so the
    # y-axis autoscales to the non-outlier data — useful when extreme outliers
    # otherwise squash the plot.
    #   'plot'   draw each outlier as a red X marker
    #   'text'   (default) omit the points but annotate the count and percentage
    #            of outliers as text at the bottom (south) of each panel
    #   'hide'   omit outliers entirely, no annotation
    # 'plot' marks them with red X markers, 'text' (default) annotates the count
    # and percentage, 'none' hides them silently ('off' / 'hide' also accepted).
    data_outliers: str = 'text'
    # Number of simulated datasets behind the DHARMa quantile residuals used by
    # the diagnostic distribution panels. 'auto' (the default) scales it with the
    # data; give an integer to pin it.
    #
    # The count sets the RESOLUTION of those residuals, which is why it is worth
    # a knob. A quantile residual is the observation's position in the empirical
    # CDF of the simulations, so it can only take the values k/n_sim: the most
    # extreme value expressible is qnorm(1/n_sim), and every observation beyond
    # it lands either on that value or in the capped pile. DHARMa's own default
    # of 250 puts that limit at z = +/-2.65, which on a few thousand rows shows
    # up as horizontal rows of points at the ends of the Q-Q plot -- not ties in
    # the data, just the grid running out. It also inflates the capped count:
    # the same fit reported 1.67% capped at 250 simulations and 0.91% at 1000.
    #
    # 'auto' asks for 2 x n_obs, which is what it takes to resolve the most
    # extreme order statistic of an n_obs sample (its tail probability is about
    # 1/(2 n_obs)), bounded to [1000, 5000] and then held under a memory budget:
    # DHARMa keeps an n_obs x n_sim matrix, which at 18 000 rows and 5000
    # simulations would be some 750 MB. The budget caps the product instead, and
    # never drops below DHARMa's own 250, so a very large fit degrades to
    # today's behaviour rather than exhausting memory.
    diagnostic_sims: object = 'auto'

    # Deprecated alias for data_outliers (the option name up to 1.10.0). None
    # means unset; if given, it overrides data_outliers with a DeprecationWarning.
    show_outliers: object = None
    # y-axis scale for the DATA plots and the profile plot (options.profile_across):
    #   'linear' (default)
    #   'log'    logarithmic y-axis, useful when panels of one figure span orders of
    #            magnitude (e.g. joint torque at ankle vs upper body) and a shared
    #            linear axis flattens the small-valued panels into slivers. It also
    #            suits gamma/log-link models, where a constant ratio becomes a
    #            constant distance. Significance brackets and the y-limit padding
    #            are computed in log space so the spacing stays even.
    #            Requires strictly positive plotted values; if any are <= 0 the
    #            scale falls back to 'linear' with a warning. Diagnostic and
    #            correlation figures are never rescaled.
    y_scale: str = 'linear'
    # Verbal effect-size labels (effectSize columns). 'cohen' (default): Cohen's
    # small / medium / large values (d 0.2/0.5/0.8, partial eta^2 0.01/0.06/0.14,
    # r 0.1/0.3/0.5) are lower thresholds -> negligible, small, medium, large.
    # 'centred': seven bins centred on those values (very small ... very large),
    # the MATLAB kbstat effprint scheme and kbstatpy's default up to 1.48.
    effect_labels: str = 'cohen'
    figure_display: str = 'show_close'   # 'save_only' | 'show_close' | 'show_keep'; all save files.
    #                                      In notebooks show_close/show_keep both render inline once.

    # Post-hoc settings
    posthoc_method: str = 'emm'
    posthoc_correction: str = 'holm'
    # Scope of the family that posthoc_correction is applied over, when the
    # comparison is conditional (one block of contrasts per cell of the
    # conditioning factors — see posthoc_compare).
    #   'cell' (default) — each cell is its own family, corrected independently.
    #           Matches the emmeans default (`pairs(..., by = )` adjusts within
    #           each by-group). With a two-level factor each family holds a
    #           single contrast, so the correction is the identity and pCorr
    #           equals p; the cells are then not corrected for one another.
    #   'pooled' — every conditional contrast forms ONE family, corrected
    #           together in a single pass. Appropriate when the same question is
    #           asked in each cell and the cells are read jointly. Requires a
    #           poolable posthoc_correction (an R p.adjust method).
    #   'cross' — two-stage: corrected within each cell, then Bonferroni across
    #           the cells. Each cell is thereby held to alpha / n_cells, so the
    #           union is controlled at alpha. Use when posthoc_correction is an
    #           exact within-family method ('tukey', 'mvt', 'dunnettx') that has
    #           no pooled form.
    # With one contrast per cell 'pooled' is uniformly at least as powerful as
    # 'cross'; with two or more, neither dominates ('cross' is stronger when the
    # effects concentrate in one cell, 'pooled' when they spread across cells).
    # The marginal ('any') block of Posthoc_<var>.xlsx is excluded from every
    # family: it is the ANOVA term for that factor, not an additional test.
    posthoc_family: str = 'cell'
    # Which fixed-effect factor(s) to run pairwise level comparisons on. Each
    # listed factor is plotted as if it were the first x-variable — its levels on
    # the x-axis, the others as facet panels — with significance brackets between
    # its violins. Comparisons are CONDITIONAL (per cell): a factor's levels are
    # compared within each combination of the other factors, so every facet panel
    # gets its own brackets (and its own block of rows in Posthoc_<var>.xlsx, with
    # the conditioning factors as leading columns). Per-cell p-values are corrected
    # within the cell. Posthoc_<var>.xlsx additionally carries a marginal block —
    # every conditioning column set to 'any' — with the comparison averaged over the
    # conditioning factors (table only, not the plot). Comma-separated factor names;
    # '' or 'none' turns comparisons
    # off (violin plots only, no brackets); 'auto' (default) compares the first
    # x-variable. Output files are suffixed with the (original) variable name, e.g.
    # DataPlots_condition.* and Posthoc_condition.xlsx. 'auto' and 'none' are
    # reserved — a factor may not be named either.
    # 'group | limb' (emmeans' `~ group | limb`) compares group within each level
    # of limb only, averaged over the other factors, and plots it that way, with
    # the data of the averaged factors pooled in each panel; several factors after
    # '|' are joined by '*'. Files: Posthoc_group_by_limb.xlsx, DataPlots_group_by_limb.*.
    posthoc_compare: str = 'auto'
    # Which contrasts the pairwise post-hoc tables show, and in which direction
    # (emmeans' contrast methods). One method per run, so a table never holds
    # both A - B and B - A: that would double the family and distort the
    # correction.
    #   'pairwise' (default) — every pair, earlier level minus later level in
    #           level order (A - B), as emmeans' pairs().
    #   'revpairwise' — every pair, later minus earlier (B - A), e.g. post - pre.
    #   'trt.vs.ctrl' — each level minus one reference level (k - 1 contrasts,
    #           a smaller family than all pairs); see posthoc_reference.
    # The contrast column of Posthoc_<var>.csv writes each row out.
    posthoc_contrasts: str = 'pairwise'
    # Reference level for posthoc_contrasts = 'trt.vs.ctrl'. A level name
    # ('control'), used for every compared factor that has it, or one per
    # factor ('group = control, time = pre'). '' (default): the first level.
    posthoc_reference: str = ''

    # Level-wise profile analysis across an ordered factor. Set to the name of one
    # categorical fixed factor B (must be in x). In addition to the normal
    # analyses, kbstat then profiles how the OTHER factor(s) that interact with B
    # behave across B's ordered levels:
    #   Layer 1 (per-level): each interacting factor A's pairwise contrast computed
    #            within every level of B (marginal over any further factors) — the
    #            level-by-level profile, with per-level estimate, CI, and p.
    #   Layer 2 (trend): the A x B interaction as a 1-df linear trend across B's
    #            ordered positions (emmeans polynomial interaction contrast on the
    #            fitted model), reported alongside the factor-omnibus A:B already in
    #            the ANOVA. Leads with the focused linear trend.
    # Level order = x_order[B] if set, else B's existing (first-appearance) order.
    # The trend uses B's numeric positions: the level labels' numeric values when
    # all parse as numbers (so unequal spacing, e.g. dose 1/2/10, is honoured), else
    # equal-spaced ranks. The trend estimate is the per-unit slope of the profiled
    # contrast across B, and its test reduces to the equal-spaced polynomial trend
    # when spacing is equal. Meaningful only when B interacts with
    # the profiled factor and has >=3 ordered levels (warns otherwise). Writes
    # LevelProfile.xlsx and a profile plot. '' (default) = off.
    profile_across: str = ''

    # Categorical variables whose levels are ordered: dose steps, sets of a
    # fatigue protocol, age bands. Nothing about the model changes -- the
    # variable stays a factor with its post-hoc comparisons and plots, or a
    # categorical covariate -- but its k-1 degrees of freedom are also split
    # into polynomial trend components: linear, quadratic and cubic, each a
    # focused 1-df test, plus one joint test for anything beyond the cubic.
    # Level positions are the labels' numeric values when they all parse as
    # numbers (so dose 1 / 2 / 10 keeps its spacing), otherwise the order given
    # by x_order, which is then required. When the variable interacts with
    # other factors, the trend is also reported within each of their cells.
    # Writes Trend_<variable>.xlsx. '' (default) = off; comma-separated list.
    ordered: object = ''

    # Fit the same model separately for each level of one column, e.g. one model per
    # task when each task is its own set of trials. The analysis runs once per level
    # on that level's rows only; results are written to <out_dir>/<y>/<level>/.
    # '' (default) = off. Level order follows x_order[split] if given, else the
    # order of first appearance.
    split: str = ''
    # Correction of each post-hoc contrast ACROSS the levels of `split`: the same
    # contrast (same compared levels, same conditioning cell) in every split level
    # forms one family, adjusted together. Applied to pCorr, i.e. after the
    # within-model posthoc_correction; set posthoc_correction = 'none' to correct
    # across the split levels only. The result is the column pSplit of the
    # post-hoc tables, which then also drives the significance column and the
    # brackets of the data plots. Written per dependent variable to
    # <out_dir>/<y>/SplitCorrection.xlsx, together with the ANOVA terms corrected
    # the same way. 'none' (default) | 'bonferroni' | 'holm' | 'FDR'
    # | 'FDR_correlated'. Case-insensitive.
    split_correction: str = 'none'

    # Multiple-comparison correction applied ACROSS the dependent variables of a
    # multi-y run (one family per model term). Distinct from posthoc_correction,
    # which corrects pairwise comparisons within a single model. Results are
    # written to MultipleComparisons.xlsx. Only acts when y has >1 component.
    #   'none' (default) | 'bonferroni' | 'holm' | 'FDR' (Benjamini-Hochberg)
    #   | 'FDR_correlated' (Benjamini-Yekutieli, valid under dependence)
    # Case-insensitive.
    y_correction: str = 'none'

    # --- Alternative spellings -------------------------------------------------
    # Synonyms, not deprecations: both spellings are equally valid and neither
    # warns. They exist because the singular/plural and noun/verb forms are what
    # people type from memory, and being silently ignored (a dataclass accepts
    # any attribute assignment) is worse than either name winning. None means
    # unset, which is why it is the default rather than '': '' is a legitimate
    # value for both canonical options, meaning "off".
    correlate: object = None     # synonym for `correlation`
    constraint: object = None    # synonym for `constraints`
    clda: object = None          # synonym for `baseline` (the method's name)


#: Unknown names whose nearest spelling is the wrong suggestion ('trial' is
#: one letter from 'title'): what they are meant as instead.
_MEANT = {'trial': 'nested', 'trials': 'binomial_n'}


def _field_names():
    """Names of the options, for the unknown-name warning in __setattr__."""
    import dataclasses
    return {f.name for f in dataclasses.fields(KbstatOptions)}
