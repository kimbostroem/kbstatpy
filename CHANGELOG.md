# Changes

## [3.0.0] - 2026-12-19

### Features

- **Within factors get their error strata:** the new option `x_within` adds `(1 | subject:A)` per within factor and `(1 | subject:A:B)` per within interaction in the model, as the repeated-measures ANOVA does, so each within effect is tested against its own variation between subjects.
- With `x_within = 'none'`, kbstatpy warns when cells hold several rows (trials) but no random term separates them. New demo 28 (`Machines`) shows both models side by side.

### Changes

- **`x_within = 'auto'` is the new default, and it changes results** where a within factor has repeats per cell or there are two or more within factors: DF2 shrink to the subjects' df and p usually grows (Machines: 2e-16 becomes 0.0003). **Rerun such analyses**, or set `x_within = 'none'` for the earlier model.
- One within factor with one value per cell, between factors, and models given by `formula` are unchanged.

## [2.9.0] - 2026-12-18

### Features

- **A constant shift on the formula's left is the outcome:** `(y - 40) ~ ...` now shifts y itself, so the model, data, plots and labels all show `y - 40`, in any model. `test_value` keeps its meaning and refers to the shifted outcome.
- **A bare number on the right is refused:** `y ~ 40` stops with a message pointing to `y ~ 1` with `test_value = 40`, or to `(y - 40) ~ 1`.

### Bugs

- **`(y - 40) ~ ...` was half applied:** t and p were correct, but the data plot showed raw values beside a mean on the shifted scale, and `Summary.txt` reported the test as against 0. Regenerate plots and summaries from such formulas.

### Changes

- Under a link or `y_transform`, `(y - 40) ~ 1` is a different model from `y ~ 1` with `test_value = 40`: a Gamma for y - 40 is not a Gamma for y. To test a mean against a value, use `test_value`.

## [2.8.0] - 2026-12-15

### Features

- **Choose the direction of the pairwise post-hoc contrasts:** `posthoc_contrasts = 'pairwise'` (default, unchanged: earlier minus later level), `'revpairwise'` (later minus earlier, e.g. post − pre) or `'trt.vs.ctrl'` (each level minus a reference, set by `posthoc_reference`). One direction per table, so the correction family is not doubled.
- `Posthoc_<var>.csv` has a `contrast` column that writes each row out, e.g. `extended - normal`, and `Summary.txt` states the direction.

### Changes

- The new `contrast` column comes after the cell columns in `Posthoc_<var>.csv`, so the later columns move one place to the right. Scripts that read the table by column name are unaffected.

## [2.7.0] - 2026-12-15

### Features

- **Singular fits are now reported:** a `WARNING: SINGULAR FIT` block in `Summary.txt`, and a console warning, names the random term with variance 0 and lists each DF2 with its df method.
- **Read such DF2 and p with care:** with Satterthwaite, repeated values in a subject x condition cell count as independent units (p too small); Kenward-Roger keeps the design df, but its p is too large. The warning recommends averaging per cell and fitting without the term.
- **Cell ICC** in `VARIANCE COMPONENTS` for subject x condition terms with repeated values per cell, with the reliability of a cell mean. Above 0, the raw values with the term work; at 0 the term cannot be estimated and averaging is recommended.

## [2.6.1] - 2026-12-13

### Bugs

- **The interaction contrasts of 2.6.0 had the opposite sign:** each row was the first factor's difference at B_1 minus that at B_2, so a growing difference read as negative. **Regenerate any 2.6.0 `Posthoc_interaction.csv`:** `diff`, `diffCI` and `t` change sign (a ratio becomes its reciprocal); p, pCorr and the ANOVA are unaffected.

### Changes

- Each row of `Posthoc_interaction.csv` is now (A_1 - A_2 at B_2) - (A_1 - A_2 at B_1): a positive `diff` is an increase from B_1 to B_2. A new `contrast` column writes each row out, e.g. `(restricted - normal)@D4 - (restricted - normal)@D1`.

## [2.6.0] - 2026-12-13

### Features

- `Anova.csv` and `Summary.txt` give the 95 % CI of partial eta squared for every term (`etaSqp_CI95_lower`, `etaSqp_CI95_upper`), any number of df. Its upper bound says how large an effect a non-significant term still allows.
- `Posthoc_interaction.csv` and a block in `Summary.txt`: the interaction contrasts (differences of differences) of every two-way interaction of factors, with SE, df, CI, t, p and corrected p. Three-way interactions are not broken down.

### Bugs

- After saving, the post-hoc tables held in memory (`posthoc_table`, `ModelResult.posthoc`) were rounded to 3 decimals. The written files were unaffected.

### Changes

- The eta-squared CI is two-sided, so it excludes 0 only when p < .025: a term with .025 <= p < .05 is significant while its interval reaches 0. With F near 1 or below, the interval can lie below the point estimate, which is biased upwards.
- In a 2 x 2 design the interaction contrast is the ANOVA's interaction test (same p), and its CI is the CI of the interaction effect in the units of y.

## [2.5.0] - 2026-12-13

### Features

- `baseline` (cLDA) takes further factors besides Time and Group, e.g. `x = 'Time, Group, Joint'`: a common baseline within each joint, the treatment effect allowed to differ between joints. The ANOVA adds the joint terms and `Time:Group:Joint`; post-hoc comparisons are given per joint. Random slopes may then include the extra factor.
- The group factor is inferred as the one that never varies within subjects; if that is ambiguous, name it: `baseline = 'Time: pre; group: Group'`.

## [2.4.1] - 2026-12-10

### Bugs

- A `Data.csv` that kbstatpy exported can be analysed again: with a scaled covariate or a binomial count, the run failed at export because the file already had `<name>_scaled` or `<y>_proportion`. Results were never affected. An input column that merely shares such a name is replaced in the export, with a warning.

### Changes

- `clda` is accepted as another name for `baseline`.

## [2.4.0] - 2026-12-10

### Features

- `slope_by = 'Group'` with `slope = 'Time'` estimates the random-slope variance separately for each group: how much subjects differ in their change may differ between, say, an intervention and a waitlist. Slopes are coded as change from the first level of Time (with `baseline`, the baseline). Opt-in; compare its AIC with the shared variance.

### Changes

- An uncorrelated (diagonal) random slope on a factor depends on how the factor is coded, so its tests rest on an arbitrary choice; this affects `slope_correlated = False` and the `'auto'` fallback. kbstatpy now warns and notes it in `Summary.txt`. **Results from such fits may shift under another coding: prefer the correlated structure, or `slope_by`.**

## [2.3.0] - 2026-12-10

### Features

- `baseline = 'Time: pre'` (or just `'pre'`) fits a constrained longitudinal data analysis (cLDA) for randomised pre/post designs: with `x = 'Time, Group'`, one baseline mean for all groups and group differences only at the follow-ups. Works with every family, covariates, `slope = 'Time'`, `split` and several `y`.
- The ANOVA reports `Time` and `Time:Group`; the post-hoc tables give each group contrast at each follow-up and each group's change from the shared baseline, as ratios under a log or logit link. The plots show the one baseline estimate in both groups.
- Demo 27 and a section in STATISTICAL_NOTES on when to use cLDA rather than the Time × Group interaction.

### Changes

- With randomisation, cLDA is the model for the treatment effect: the interaction counts a chance baseline difference, and its regression to the mean, as an effect of the groups. Without randomisation the baseline difference is real, and the interaction remains the right model.
- Subjects measured at baseline only are kept and inform the baseline; this assumes the missing follow-ups are missing at random.

## [2.2.1] - 2026-12-09

### Bugs

- `random_test` reported a reduced model that failed to fit as LR = 0, p = 1, though nothing had been tested. Such a term is now left out, with a warning and a line in `Summary.txt`. **Rerun any 2.1.0–2.2.0 `random_test` with a row showing LR = 0 and an empty `logLik_reduced`.**
- Under a log link, the per-subject contrasts of `random_estimates` were labelled `ws - ps` in the forest plot, `RandomContrasts_*.csv` and `Summary.txt` although they are ratios; they now read `ws / ps`, and `Summary.txt` gives the ratios. The numbers were right.

## [2.2.0] - 2026-12-09

### Features

- `replication = 'date'` asks whether individual responses replicate: each subject's contrast in one session is plotted against the same contrast in the other, with the Pearson r across subjects, its p and significance stars. `Replication.png`, `Replication_values.csv`, `Replication_r.csv`; demo 26 shows it.

### Changes

- The stars here test whether responses come back in a second measurement, across subjects (n = subjects). They are the valid replacement for per-subject stars from tests on strides, which count measurement noise as responses.

## [2.1.0] - 2026-12-09

### Features

- Every mixed model now reports its variance components in `Summary.txt` and `RandomEffects.csv`, GLMMs included: variance and SD per random term on the link scale, with a log link also as a percentage. Shares and ICC are given where the family has a residual on that scale (normal, gamma with log link, binomial).
- `random_test` runs a likelihood-ratio test of random terms, singly or jointly (`'subject:condition + subject:condition:speed'`), or `'all'`: does a grouping factor vary beyond what the other terms explain? The p is boundary-corrected; the naive p is reported beside it. `RandomTest.csv`.
- `random_estimates` exports each group's conditional mode with an interval and, for a term like `subject:condition`, each subject's own contrast (fixed contrast + modes) with prediction intervals and a forest plot.
- Demo 26 and a section in STATISTICAL_NOTES on testing random effects, shrinkage, and why counting significant subjects on repeated strides misleads.

### Changes

- A variance tested at 0 has half the naive p for one term; the corrected p is the one to report. Per-group intervals are shrunk predictions, not per-subject tests: an interval excluding 0 does not make a subject a responder.
- Docs, demos 25 and 26 and their data say **measurement** for one continuous recording (a subject in one combination of the conditions, several cycles), `id = 'subject/measurement'`; **trial** now means only a repetition of a condition. Output columns are unchanged: they are named after the id's level.
- Summary.txt no longer gives an ICC for terms that cross the grouping factor with a fixed factor (e.g. `subject/session` with session fixed), where its rater wording did not apply.

## [2.0.0] - 2026-12-09

### Features

- With `options.id` set, `correlation` computes the repeated-measures correlation (rmcorr, Bakdash & Marusich 2017): within-person r, 95 % CI, df = N − persons − 1, p. Results agree with R's `rmcorr` package. The between-person r, on person means, is reported beside it.
- A nested id (`'subject/measurement'`) gives one r per level, each with its own df: between subjects, within subject on measurement means (the main result), within measurement on the cycles.
- `correlation_target` correlates only the named variables with the others. `correlation_control` accepts categorical variables.
- `correlation_correction` corrects the correlations' p across the reported pairs: `'holm'` (default), `'fdr'` or `'none'`. `Correlation.csv` gains `CI_low`, `CI_high`, `n`, `df` and `p_adj`.
- `CorrelationSummary.txt` states the rows and persons used, the correction and its family size, and the caveats. In repeated-measures mode the scatter plot colours each person and draws the common slope.

### Changes

- **Behaviour change: `id` now changes correlations.** With `id` set and repeated rows per id, correlations are within-person r with far fewer df, not pooled Pearson r. Correlations published from earlier versions with `id` set treated repeated rows as independent: their p-values were too small, and their r mixed between- and within-person association. Rerun them.
- **Behaviour change: Holm is the default correction.** Stars and colours now use the Holm-adjusted p, so fewer pairs come out significant. `correlation_correction = 'none'` restores the old reading.
- With `id`, partial correlations are off by default (`correlation_partial = True` turns them on), and Spearman is refused in favour of the mixed model. Without `id` both are unchanged.
- With `correlation_control`, each pair now uses its own complete rows rather than the rows complete in every variable.

## [1.64.0] - 2026-12-07

### Features

- `distribution = 'ordinal'` fits ordered categories (ratings, pain or effort scales) with a cumulative logit model, `ordinal::clmm`, or `clm` without random effects. Post-hoc ratios are odds ratios of a higher category; means are expected categories; `Probabilities.csv` gives each category's probability per cell.
- `options.y_levels` gives the order of text categories, lowest first. The plots label the axis with them, and `Data.csv` keeps them beside the codes.
- An ordinal model reports the proportional-odds test per term, the latent-scale ICC and d, and draws the observed category proportions per cell (`Proportions.png`).

### Changes

- The installers add the R package `ordinal`. Existing installations get it with `kbstatpy.update()`.

## [1.63.0] - 2026-12-07

### Features

- `kbstatpy.update()` updates kbstatpy from a notebook cell or a script: `git pull` on a checkout of master, a reinstall where pip installed it. It reruns the installer if the new release needs a missing or newer R package. Offline, or already current, it changes nothing. Restart the kernel afterwards.
- The installers also update R packages older than kbstatpy needs (`kbstatpy/r_requirements.txt`), so running one again brings R up to date.
- `kbstatpy.version` gives the running version. `kbstatpy.info()` prints it with its release date, how kbstatpy is installed, and the Python, R and R packages in use, for pasting into a request for help.

## [1.62.1] - 2026-12-07

### Bugs

- The residuals-vs-fitted panel of `Diagnostics` was labelled "Deviance residuals" for beta-binomial and tweedie fits, which have none; it showed Pearson residuals, as `Summary.txt` said. The axis now names them. R's "deviance residuals not defined" warning no longer appears.
- The FIXED EFFECTS rows of normal models were numbered from 0, those of GLMMs from 1. Both start at 1.

### Changes

- A misspelt option name (`options.distributon`) warns and suggests the option probably meant, instead of being ignored without a word.

## [1.62.0] - 2026-12-07

### Features

- `nested` names a factor nested in the subject: `nested = 'session'` with `id = 'subject'` fits `(1 | subject/session)`, the same as `id = 'subject/session'`. With several trials per subject and condition, this term is what keeps the condition from being tested against trial-to-trial scatter, with too small p-values.

### Changes

- A nested term with one row per subject and condition now stops with an explanation (it would be the residual; `id = 'subject'` is the model) instead of an R error, and for gamma and similar families instead of a fit that could not estimate it. Poisson and binomial with `binomial_n` are unaffected.
- `options.trial` points to `nested`.

## [1.61.1] - 2026-12-07

### Bugs

- `Summary.txt` had no FIXED EFFECTS block for normal models (lm, and lmer with `id`), so a covariate's slope and its sign appeared nowhere. The block is now there for every model, with t and df for normal models; for lmer the df method is the ANOVA's.

### Changes

- Notes under FIXED EFFECTS say how to read it: covariates per SD when `scale_covariates` is on (with the SD to convert to per unit), factors effects-coded (deviation from the mean over levels, not from a reference level), and GLMM estimates on the link scale.

## [1.61.0] - 2026-12-07

### Features

- `binomial_n` models y as successes out of n trials (a column, or a number when n is fixed), R's `cbind(y, n - y)`, which `formula` may also say. Means are proportions, ratios odds ratios; tables and plots show y/n. Impossible inputs (y > n, fractional counts, missing n) stop the run.
- `distribution = 'beta_binomial'` for successes out of n that vary more than the binomial allows. `Summary.txt` reports its dispersion phi.
- A binomial fit with `binomial_n` reports its Pearson chi²/df in `Summary.txt` and suggests the beta-binomial above 1.2. Where the proportions are overdispersed, binomial standard errors and p-values are too small: on Demo 23's data a corrected p of .005 becomes .07 under the beta-binomial.
- Demo 23: binomial against beta-binomial on lme4's `cbpp` data.

### Changes

- `options.trial` and `options.nested` (the MATLAB kbstat's nesting option) and `options.trials` stop the run instead of being ignored, pointing to `id = 'subject/trial'` and to `binomial_n`.

## [1.60.1] - 2026-12-04

### Bugs

- The `Constraints` line in `Summary.txt` counted rows with no value in a constrained column as excluded by the constraint. They are now counted apart: `variance < 0.08 (1 of 120 rows excluded; 56 more with no value for variance)`. Results are unchanged.

## [1.60.0] - 2026-12-04

### Features

- `Summary.txt` says where a result came from: the kbstatpy release date, R and package versions, when the script ran, the script's name, the input file's name with its change date (or the span for several files), the rows `constraints` excluded, and the dispersion formula.

## [1.59.2] - 2026-12-03

### Bugs

- `constraints` on a factor coded by numbers (`code != 2`) dropped no rows, silently. It now filters as written. A literal of the wrong kind (`code != "2"` on numbers, `group == 1` on text) stops the run instead of filtering nothing. Rerun analyses that filtered numeric factor codes.
- `rename` with the same variable twice (`'g: 0 -> Young; g: 1 -> Old'`) applied only the last entry. Both are now applied.
- A glmmTMB fit that did not converge, or whose Hessian is not positive definite, was reported only on the console. `Summary.txt` now opens with a warning after the formula.
- `install_jupyterhub.sh` failed its TMB check on the hub ("Empty package name"). The check now reads R correctly and skips with a note if it cannot.

### Changes

- `Summary.txt` is back in its original order: model information and fit statistics first, then the ANOVA and the post-hoc comparisons.

## [1.59.1] - 2026-12-01

### Changes

- `Summary.txt` starts with the results: the ANOVA and the post-hoc table follow the formula directly; model information, fit statistics and variance components come after them. No numbers change.

## [1.59.0] - 2026-12-01

### Features

- New option `table_out`: result tables as `'csv'`, `'xlsx'` or both (`'csv, xlsx'`). A table with several sheets (`LevelProfile`, `Curve`) gives one `<table>_<sheet>.csv` per sheet.

### Changes

- Result tables (`Anova`, `Posthoc_<x>`, `Statistics`, …) are now written as .csv by default, so they open in JupyterLab, which cannot open .xlsx. Scripts that read the .xlsx files need updating, or set `table_out = 'xlsx'` (or `'csv, xlsx'`) to keep them.

## [1.58.2] - 2026-11-27

### Changes

- New demo 22, `demo_22_model_comparison.py` (also as a Colab notebook): `model_comparison` on ToothGrowth and npk, with formulas matched to the structures by likelihood ("same fit", "your formula") and a verdict that does not choose within 2 AIC.

## [1.58.1] - 2026-11-27

### Bugs

- Formulas with bracketed crossings failed or lost factors: `(a + b + c)^2` stopped with '"^2" not found', and `(a + b)*c` did not treat `a` and `b` as factors (no factor coding, post-hoc or plots for them). Both now work as in R. Rerun analyses with such terms.

## [1.58.0] - 2026-11-27

### Features

- `model_comparison` now works with `formula`. Your model is refitted beside the additive, two-way and full-factorial structures and matched to them by likelihood: marked "same fit" when written differently (`a + a:b` is `a * b`), or listed as its own row.

### Bugs

- A row with no value for a factor or the grouping column stopped the run ("Categorical categories cannot be null"). Such rows are now left out, with a warning and "Rows left out" in `Summary.txt`. Results are otherwise unchanged: R excluded them from the fit before too.
- `model_comparison` fitted the compared structures without the model's offset, so their AIC did not compare with the fitted model. Rerun comparisons of models with an offset.

## [1.57.1] - 2026-11-26

### Changes

- `CurveMeans`: each comparison's cluster bar is drawn in the colours of its two levels, so it is matched to its curves at a glance.

## [1.57.0] - 2026-11-26

### Changes

- Confidence intervals follow `alpha`: every interval is at 1 − `alpha` (90 % at 0.10), so an unadjusted CI excludes the null exactly when the test is significant. `Statistics.xlsx` names its CI columns by the level; at the default nothing changes.

## [1.56.0] - 2026-11-26

### Features

- New option `curve`: SPM1D-style analysis of curves. The model is fitted at every point; each term gets an F curve, each pairwise comparison a t curve, tested against one random-field threshold. Long or wide data; mixed models allowed. Matches spm1d.
- New option `alpha` sets the significance level for `n.s.`, plot brackets, trend lines and curve thresholds.
- New option `alpha_stars` sets what the stars mean when `alpha` is not 0.05: `'cut'` (default), `'scale'` or `'keep'`.

### Changes

- New demo 21, `demo_21_curves.py`: daily temperature curves of 35 Canadian weather stations, compared across four regions with `curve`.

## [1.55.5] - 2026-11-25

### Changes

- The test scripts, `run_demos.py`, `demos/make_template_notebook.py` and `export_datasets.R` are executable too, so every script runs as `./name`. They already had the shebang line.

## [1.55.4] - 2026-11-25

### Changes

- The demo scripts and `analysis_template.py` start with `#!/usr/bin/env python3` and are executable, so `./demo_01_unpaired.py` runs them. `python3 file.py` works as before.

## [1.55.3] - 2026-11-25

### Bugs

- `Posthoc_<var>.xlsx` rounded p and pCorr to 4 decimals, so a small p read `0.0000`. They now keep full precision.

## [1.55.2] - 2026-11-25

### Bugs

- Summary.txt printed a post-hoc p below 5e-7 as `0.0`; it now shows it in scientific notation.

### Changes

- Summary.txt explains the post-hoc `any` row: the main effect, the same test as in the ANOVA table, kept outside the correction family.

## [1.55.1] - 2026-11-24

### Bugs

- Summary.txt now applies `rename` in the fixed effects, the variance components (`Period1` → `Day1`) and the post-hoc column headers (`Period_1` → `Day_1`), as the ANOVA table already did.

## [1.55.0] - 2026-11-24

### Features

- New option `file_vars` reads columns from file names by a template: `'subject_{Subject}'` turns `subject_308.csv` into `Subject = 308`. `'{*}'` skips a part, `/` covers folder levels. A name that does not match stops the run.

### Changes

- Demo 20 reads the subject from the file names with `file_vars`, so its model and Summary match demo 6.

## [1.54.1] - 2026-11-24

### Changes

- New demo 20, `demo_20_several_files.py`: `in_file` reads a folder of 18 files, one per subject, and the source column `file` serves as subject ID. It reproduces demo 6.

## [1.54.0] - 2026-11-24

### Features

- `in_file` reads several files: a folder, a pattern (`'data/s*.csv'`) or a `;`-separated list. They are stacked row by row, with each row's source in a new column `file`, usable as `id`, factor or `split`. Missing columns are reported. A single path works as before.

## [1.53.0] - 2026-11-24

### Features

- `wide2long` no longer requires `y`: without it, the stacked values go into a column `value`, and the log says that `y` sets the name. A correlation-only run (`correlation` set, no `y`) still fits no model and stops instead.

## [1.52.4] - 2026-11-24

### Changes

- Demo 19 corrects its six per-dose comparisons as one family (`posthoc_family = 'pooled'`), with the reason given. MDL now differs from placebo at 25 and 50 µg only; the uncorrected differences at 6.25 and 100 µg are no longer significant.

## [1.52.3] - 2026-11-24

### Changes

- Demo 19 fits a gamma GLMM (log link) instead of a normal model, since the scatter of the blood pressure rises grows with the dose. The treatment effect is now reported as a ratio.

## [1.52.2] - 2026-11-24

### Bugs

- With `rename`, an interaction term in the ANOVA table kept the original variable name (`Treatment:dose`) while the main effect showed the new one (`Dose`). Both now use the new name.

### Changes

- New demo 19, `demo_19_wide2long.py`: `wide2long` with two within-subject factors on nlme's PBG data (rabbits × treatment × dose), stored wide.

## [1.52.1] - 2026-11-24

### Bugs

- `wide2long`: a factor's levels now follow the order listed in the spec. With a missing combination they could come out in data order instead. `x_order` still overrides.

## [1.52.0] - 2026-11-24

### Features

- `wide2long` takes several within-unit factors: `'side = (L, R); time = (pre, post)'` lists each factor's levels and stacks the columns `L_pre`, `L_post`, `R_pre`, `R_post`. A missing combination is reported. With one factor, nothing changes.

## [1.51.0] - 2026-11-24

### Features

- New option `wide2long` reshapes wide data on reading: `'time = (pre, post)'` stacks the columns pre and post into `y`, with a new factor `time`. `rename`, `x_order` and `constraints` then apply to the long data. Without `id`, a column `wide_row` (the wide row number) is created and used as `id`.

## [1.50.1] - 2026-11-12

### Bugs

- **`figure_display = 'show_keep'` showed nothing in a script.** The windows were never drawn and closed when the script ended. They now appear at once and stay open; the script finishes when you close them.
- On some Macs, importing kbstatpy printed rpy2's "Error importing in API mode ... Trying to import in ABI mode." The fallback works, so the message is now hidden.

## [1.50.0] - 2026-11-12

### Bugs

- **`Statistics.xlsx` paired the EMM with the wrong CI.** `CI95_lower`/`CI95_upper`, placed after `emm`, were the raw mean's CI (mean ± 1.96·SE), not the EMM's. An EMM reported with them can lie outside its interval. Regenerate any table built from these columns.

### Changes

- `Statistics.xlsx` columns: each estimate is followed by its own CI, `mean`, `mean_CI95_lower`, `mean_CI95_upper` and `emm`, `emm_CI95_lower`, `emm_CI95_upper`. `CI95_lower`/`CI95_upper` are gone, so scripts reading them must be updated.

## [1.49.1] - 2026-11-06

### Changes

- For contributors: `python3 run_tests.py` runs the test files in parallel, a full run in about 5 minutes instead of 30. `run_tests.py offset` runs only the matching files.

## [1.49.0] - 2026-11-06

### Features

- New option `effect_labels`. `'cohen'` uses Cohen's values as lower thresholds (negligible, small, medium, large), as most readers expect; `'centred'` keeps the seven bins centred on them.

### Changes

- **The default is now `'cohen'`, so the `effectSize` labels in all tables change on rerun**: d = 0.45 was "medium", now "small". Numbers are unchanged. Set `effect_labels = 'centred'` for the previous labels.

## [1.48.0] - 2026-11-06

### Changes

- `Summary.txt` lists the ranges of the effect size labels (`very small` to `very large`) for the measures it uses, and STATISTICAL_NOTES tabulates them for partial η², Cohen's d and r. The labels are bins centred on Cohen's values, not cutoffs at them: d = 0.45 is already "medium".

## [1.47.3] - 2026-11-03

### Bugs

- With a nested random term such as `(1|subject/rater)`, `Summary.txt` called the subjects' ICC the agreement ICC(2,1), which holds only for crossed factors. It now names nested models as such and adds the test-retest ICC (incl. subject). Values were already correct.

## [1.47.2] - 2026-11-03

### Changes

- `Summary.txt` and the docs call the one-way ICC ICC(1,1), as ICC(2,1) and ICC(3,1). It was ICC(1), the shorthand for the same form. Values unchanged.

## [1.47.1] - 2026-11-03

### Bugs

- `Summary.txt` called every ICC "ICC(1)". It now names the form the model fits: ICC(1) one-way, ICC(2,1) agreement with a random rater, ICC(3,1) consistency with a fixed rater. Values were already correct. See STATISTICAL_NOTES for the three models.

## [1.47.0] - 2026-10-23

### Features

- `y_transform` takes one entry per dependent variable as a list, like `constraints`. `Summary.txt` names the transform.

### Bugs

- With `y_transform`, data plots showed rows excluded by `constraints`, each excluded level with its own marker, and ignored `x_order` and `rename`. Statistics were unaffected; plots made with `y_transform` and any of these options must be regenerated.
- An `x_order` naming only some levels dropped the others from the analysis without a word, or failed with an R error under a constraint. Unnamed levels now follow the named ones. Results from such runs must be recomputed.

## [1.46.0] - 2026-10-22

### Features

- New distribution `'negative_binomial'` (glmmTMB's `nbinom2`) for counts that vary more than Poisson allows. Poisson understates the standard errors of such counts. `Summary.txt` reports the estimated θ; a large θ means Poisson would do.

## [1.45.0] - 2026-10-21

### Changes

- A numeric variable in `x` with more than ten values, most of them distinct, now stops with `ContinuousFactor`, a plain message pointing to `covariate`. As a factor it cost one parameter per value; three such variables crossed could exhaust memory and kill a Jupyter kernel without explanation.
- `interaction = 'all'` and an order such as `2` now cross the covariates too; before, covariates stayed additive without a word. **Analyses with covariates and one of these settings fit a different model from this version on.** `'auto'`, the default, still leaves covariates additive.

## [1.44.1] - 2026-10-21

### Bugs

- On a JupyterHub, glmmTMB warned on every non-Gaussian fit that it was built with a different TMB version, because conda-forge installs the newest TMB. The installer now installs the matching TMB. Existing installations: run the install line again, then restart the kernel. Results are usually unaffected, but were not guaranteed.

## [1.44.0] - 2026-10-21

### Features

- `posthoc_compare` takes emmeans' `factor | by` form: `'group | limb'` compares group within each level of limb, averaged over the other factors, in the same model. The plot has one panel per limb. Files are named `Posthoc_group_by_limb.xlsx` and `DataPlots_group_by_limb.*`.

## [1.43.0] - 2026-10-21

### Features

- New option `offset`, R's `offset()` term. With `offset = 'log(duration)'` a Poisson model compares rates, counts per unit of duration, so trials of unequal length can be analysed together. `Summary.txt` states the exposure the estimated means refer to. One per `y` as a list.

### Bugs

- An `offset(...)` term in `formula` failed with an unrelated R error. It now works, as the same model as `options.offset`.

## [1.42.0] - 2026-10-21

### Features

- `distribution`, `link` and `constraints` take one entry per dependent variable, matched by position like `y_units`, so a count, a binary and a continuous outcome can share one multi-y run, each on its own rows. A single value still applies to all.

## [1.41.1] - 2026-10-13

### Changes

- A random slope that the data cannot carry, such as one value per subject and condition, now stops with a plain message saying what is missing, instead of a raw R error. kbstatpy no longer tries the uncorrelated fallback first, which cannot help there.

## [1.41.0] - 2026-10-09

### Features

- The post-hoc table gives the 95% CI of the difference (`diffCI`), or, under a log or logit link, the ratio of the two means (the odds ratio for logit) with its CI. The interval is unadjusted, so it goes with `p`, not `pCorr`.

### Bugs

- The post-hoc SMD was far too large for within-subject comparisons: 2.71 ("very large") on the paired sleep data, where Cohen's d is 0.83. It is now Cohen's d against the total SD of y, so pairing changes the CI, not d. SMDs from mixed models reported with earlier versions must be recomputed.
- Between-group SMDs were slightly too large as well (0.88 instead of 0.83 on the unpaired sleep data). Effect-size labels in the post-hoc table now come from d and can change.

### Changes

- The ANOVA table no longer has an SMD column; a term with several levels is not one difference. Partial η² and its label are unchanged. GLMM SMDs keep the earlier, flagged approximation.

## [1.40.0] - 2026-10-07

### Features

- In a notebook, kbstatpy says when a newer version has been released, and how to update (on a JupyterHub: the install line). It looks this up while R starts, without delaying the import, and stays silent without network. `KBSTATPY_NO_UPDATE_CHECK=1` switches it off.

## [1.39.1] - 2026-10-07

### Bugs

- On Windows, a `~` path (1.38.0) came back with mixed separators, such as `C:\Users\me/sciebo/data.csv`. It is now normalised. The test for `~` paths failed on Windows because of how it faked the home folder; it is fixed too.

## [1.39.0] - 2026-10-07

### Features

- In a notebook, `import kbstatpy` says that R is starting and when it is ready. The first import in a session can take up to a minute on a cloud share, and it no longer looks like a hang. Scripts print nothing extra; `KBSTATPY_QUIET=1` silences it.

## [1.38.2] - 2026-10-07

### Bugs

- The JupyterHub installer filled the terminal with hundreds of lines of progress bars, which looked like an error. It now shows a short "still working" line every 20 seconds instead.

## [1.38.1] - 2026-10-07

### Bugs

- The JupyterHub installer ran for minutes without any sign of progress. It now shows numbered steps and the download progress, and ends with a framed message saying whether kbstatpy loads.
- Running it again after an interrupted installation now completes the environment instead of skipping it.

## [1.38.0] - 2026-10-07

### Features

- kbstatpy runs on a JupyterHub, such as a university's, as an alternative to Colab that needs no Google account. One command installs it once into the home folder, as a Jupyter kernel `kbstatpy`; INSTALL.md describes it.
- The template notebook works on a JupyterHub too: its setup cell installs kbstatpy there, and the upload and download steps say what to do on a hub.
- `in_file` and `out_dir` accept a leading `~` for the home folder, for example `'~/sciebo/data.csv'`.

### Changes

- The installers are named after their platform: `install_mac_linux.sh` (macOS and Linux) and `install_windows.ps1` (formerly `install.sh` and `install.ps1`), next to the new `install_jupyterhub.sh`.
- Installation has its own file, [INSTALL.md](INSTALL.md): own computer, Colab, and a step-by-step guide for JupyterHub with its common errors. The README keeps the short version.

## [1.37.2] - 2026-10-06

### Changes

- Colab start page, template notebook and README describe reading the data straight from a URL (1.37.0), including sciebo/Nextcloud share links, at every point where the data come in. The start page now counts 19 demos.
- They name downloading the results as the first way to keep them: the zip holds all tables and figures and the script that reruns the analysis. Mounting Google Drive stays the alternative.

## [1.37.1] - 2026-10-05

### Changes

- Test suite only, no change to the library: two tests that failed on CI since 1.33.0 (Ubuntu, Python 3.12) and 1.35.0 (Windows) are fixed, so CI passes again on all platforms. Failing tests now show their cause in the log.

## [1.37.0] - 2026-10-04

### Features

- `in_file` may be a URL. A share link without file extension, such as a sciebo/Nextcloud link ending in `/download`, is recognised as CSV or Excel by its content, so data can be read straight from a link without uploading it. A link to the share's web page is rejected with a hint.

### Bugs

- A `.CSV` file with an upper-case extension was read as Excel and failed.

## [1.36.2] - 2026-10-04

### Changes

- The intercept-only demo is now demo 0 (`demo_00_intercept_only`), first in every list, since `y ~ 1` is the most basic model. The other demos keep their numbers and links; the `demo_19` links of 1.36.1 no longer work.

## [1.36.1] - 2026-10-04

### Features

- Demo 19: intercept-only models on the `sleepstudy` baseline days. `Reaction ~ 1` against 250 ms, then with a random intercept per subject: same mean, t(35) becomes t(17), and the ICC gives the test-retest reliability. Script and Colab notebook.

### Bugs

- The diagnostics of an intercept-only model without random effect no longer warn "Polyfit may be poorly conditioned"; with one fitted value there is no trend to draw.

## [1.36.0] - 2026-10-04

### Features

- Intercept-only models: `x = ''` or `formula = 'y ~ 1'` fits the mean alone. `y ~ 1` is the one-sample t-test; `y ~ 1 + (1 | id)` counts units, not rows. `Summary.txt` reports the mean, its CI, Cohen's d and the test against the new `test_value` (default 0).
- `Summary.txt` lists the variance components of normal mixed models, and the ICC where the random part is intercepts only (labelled adjusted when there are fixed effects).

### Bugs

- The `1` of an explicit formula was read as a factor, so `y ~ 1` crashed and `y ~ 1 + group` failed in the post-hoc.

## [1.35.0] - 2026-10-01

### Features

- `ordered` names categorical variables with ordered levels. They keep their post-hoc comparisons and plots, and their k−1 df are also split into linear, quadratic and cubic trend components plus a joint test beyond, marginal and per cell of an interacting factor. Numeric labels set the spacing. Writes `Trend_<variable>.xlsx`.

## [1.34.0] - 2026-10-01

### Features

- Curved covariates: an entry of `covariate`, or a formula term, may be a power or function of one column. `z^2` fits the polynomial z + z² from centred z, `log(w)`, `sqrt(t)` and `z^0.5` transform the raw values, `I(z^2)` is exactly z². Each term is labelled as written in the ANOVA.
- In a formula, `^` on a single numeric variable now means a power, unlike R, and kbstatpy warns when it reads one. `Summary.txt` shows the formula as written and as passed to R.

### Bugs

- A squared covariate was silently lost. `covariate = 'z^2'` fitted a straight line, since R reads `z^2` as `z`; `I(z^2)` in a formula was fitted but missing from the ANOVA table, which then reported only the linear term. Results from either spelling should be regenerated.
- `poly()` in a formula, and a power inside an interaction, now raise with an explanation instead of crashing.

## [1.33.0] - 2026-10-01

### Features

- `save()` writes the analysis code into `out_dir` beside the results: a script is copied under its own name, a notebook cell is saved as `analysis.py` with the run call appended. On by default; `save_script = False` switches it off.

## [1.32.1] - 2026-10-01

### Changes

- The template notebook saves the analysis as `analysis.py` in `out_dir`, so the results zip holds the script that reruns it.
- The Colab playground opens with *Run your own analysis*, which needs no demo setup first; the demo cells follow together.

## [1.32.0] - 2026-09-30

### Features

- Template notebook `analysis_template.ipynb` for your own data, with an Open-in-Colab link: setup, upload the data file and see its columns, fill in the options, run, download the results as a zip. The Colab playground and the README link to it.

## [1.31.3] - 2026-09-30

### Changes

- The Colab playground notebook has a new section, *Run your own analysis*: how to upload your own data to the Colab runtime and run it with the analysis template.

## [1.31.2] - 2026-09-25

### Bugs

- A y unit of `'1'` no longer appears as `[1]` on the data-plot axis. As documented, and as the x axes already did, it now means no unit.

## [1.31.1] - 2026-09-25

### Bugs

- The R session's emmeans options are restored after each analysis. kbstatpy set the Kenward-Roger and Satterthwaite observation limits to its own model's size and left them there, so a later emmeans call on more rows, outside kbstatpy, fell back silently to asymptotic df. kbstatpy's own results were not affected.

## [1.31.0] - 2026-09-25

### Features

- `split` fits the same model separately for each level of a column, e.g. one model per task, and writes each to `<out_dir>/<y>/<level>/`.
- `split_correction` corrects each post-hoc contrast and each ANOVA term across the levels of `split` (Bonferroni, Holm, FDR, FDR_correlated). The adjusted `pSplit` drives the significance column and the plot brackets, and all values are collected in `SplitCorrection.xlsx`.

## [1.30.3] - 2026-09-25

### Bugs

- `x_order` is applied when the model is given as `options.formula`. It used to be ignored there, so factor levels, data plots and their colours came out in data order, for example Post before Pre. Estimates and tests were not affected.

## [1.30.2] - 2026-09-24

### Changes

- Documentation only. New section on several trials per subject and condition: `id = 'subject/session'` is required there, otherwise the condition effect is tested against the trial-to-trial scatter and its p-values are too small (pseudo-replication). The `id` entry in the options reference and the analysis template point to it.
- The same section compares the nested term with a random slope over the condition (`slope = 'session'`), which does the same job with an unstructured covariance, and says when to prefer which.

## [1.30.1] - 2026-09-24

### Bugs

- A nested random term in `options.formula`, such as `(1 | subject/session)`, is accepted. It used to be rejected as inconsistent with the options.
- With several random terms in `options.formula`, all grouping factors are recognised, not only the last one. The fit always used the full formula, but the other factors skipped the missing-value drop and the cast to categorical, so a numeric grouping column could reach R as a covariate.

## [1.30.0] - 2026-09-23

### Changes

- **`Kbstat.chdir_to_script()` is now `Kbstat.chdir()`**, which takes the same vocabulary as `base_dir`: `'script_dir'` (the default, `'auto'` synonymous), or any path. The old name is gone; it existed for one release. A plain path resolves against the working directory, as `os.chdir` does, not against the script.

### Bugs

- `options.formula` on its own now fits the model it describes. Before, an unset `options.y` meant nothing was fitted at all: no model, no tables, no files, and no warning.
- `options.formula` works with several outcomes. Write `y` (or `Y`) on the left and `options.y` fills it in, one model per entry; a real column name there fits that one, which is the quick way to look at a single outcome. The two used to be mutually exclusive and raised.
- The template said `link = 'auto'` gives the canonical link. Since 1.29.0 it gives the link kbstatpy recommends, which for gamma and inverse Gaussian is deliberately not the canonical one.

## [1.29.2] - 2026-09-22

### Changes

- CI fixes only; the library is unchanged. The version-reporting step can no longer fail a build.
- Tests that spawn a subprocess give it a clean dynamic-loader path, which R would otherwise point at its own lib directory.

## [1.29.1] - 2026-09-22

### Bugs

- A family or link the installed glmmTMB does not implement now raises a message naming it and the glmmTMB version, instead of an opaque error from inside TMB. Which families glmmTMB implements varies by version.

### Changes

- Tests skip a family the local glmmTMB does not implement. CI records the installed R package versions.
- A test now enforces the changelog style on the newest entry, so it cannot drift into essays again.

## [1.29.0] - 2026-09-22

### Changes

- **`distribution = 'gamma'` now uses a log link** instead of R's canonical inverse. **This moves every existing gamma result**: coefficients, standard errors, p-values and marginal means. Under the inverse link a positive coefficient meant a smaller mean, so gamma coefficients read backwards. `link = 'inverse'` restores the old behaviour.
- `distribution = 'inverse_gaussian'` now declares a log link. No result changes: glmmTMB was already fitting one and reporting otherwise.

### Features

- `Summary.txt` states which scale each post-hoc column is on when the link is not the identity. `emm_1`, `emm_2` and `diff` are on the response scale, `t` and `p` on the link scale, so `t` is not `diff` over its standard error. No number changed.

## [1.28.0] - 2026-09-22

### Features

- The Residuals vs Fitted panel and `Summary.txt` report a residual spread ratio, the mean absolute residual in the top third of fitted values over the bottom third. Descriptive, with no p-value, and comparable only between fits of the same family.

## [1.27.0] - 2026-09-22

### Features

- New option `base_dir`, the directory a relative `in_file` or `out_dir` resolves against. `'script_dir'` (or `'auto'`) is the calling script's folder; the default `''` is unchanged.
- `Kbstat.chdir_to_script()` and `Kbstat.script_dir()` locate the running script.
- A tweedie fit whose variance power settles at the edge of its interval now says so and names the family to use instead.

### Bugs

- The summary reported the link as `default` whenever `link` was `'auto'`, and now names the link fitted. **This revealed that gamma used R's inverse link**, so those coefficients were on the inverse scale; fitting was unchanged, but results may have been read wrongly. Changed in 1.29.0.
- A fit statistic the family does not define printed as `nan`. It is now omitted.
- A tweedie fit at the upper bound of its power made the diagnostics take unbounded time. The residual simulation is now priced first and declined when prohibitive, with Pearson residuals instead.
- On Windows, importing kbstatpy printed a shell error about a missing `sh`. Silenced.

## [1.26.0] - 2026-09-22

### Features

- New distribution `'tweedie'`, which estimates the variance power instead of fixing it. `Summary.txt` reports the estimate.

### Bugs

- A family without deviance residuals left the diagnostic structure panels empty and then failed with an `IndexError`. Pearson residuals are used instead and named in `Summary.txt`.
- `y_transform` accepts `^` for exponentiation, as R does.

## [1.25.0] - 2026-09-21

### Features

- New option `scale_covariates`, on by default, centres and scales the numeric covariates. It changes no result, only the conditioning of the fit.

### Changes

- `Data.csv` adds a `<name>_scaled` column beside each numeric covariate. **The file gains columns**, which matters to anything reading it by position rather than by name.
- The documentation no longer says VIF covers numeric variables in `x`. It has only ever covered the covariates.

## [1.24.0] - 2026-09-21

### Bugs

- VIF was computed only when `correlation` was set, so collinearity went unreported otherwise. **It is silent: the fit looks healthy while standard errors are inflated, so earlier models are worth re-checking.** It is now computed for every fit with two or more numeric predictors, and a severe case warns.

### Features

- `Summary.txt` and `VIF.xlsx` report every numeric predictor's VIF, worst first, with its standard-error factor and sample size.
- The diagnostics figure names the flagged terms in its footer.

### Changes

- The diagnostics footer wraps over as many lines as it needs.

## [1.23.2] - 2026-09-18

### Changes

- Two code comments still described the additive model as the default, which it stopped being in 1.22.0. Comments only; no behaviour changes.

## [1.23.1] - 2026-09-18

### Bugs

- Demo 11 fitted an interaction its own description did not mention, having been written when the additive model was the default. It asks for the additive model explicitly now. No library code is affected; only the demo and its notebook.

## [1.23.0] - 2026-09-18

### Bugs

- A mistyped `distribution` fitted a Gaussian model and said nothing, because the family lookup fell back rather than complaining. **Any fit whose `distribution` was misspelled was a normal LMM, whatever was intended**; it is refused now.

- `plot_style = 'Bar'` drew violins, since only the lower-case spelling was recognised.

### Changes

- The options that take a fixed set of values accept any capitalisation and refuse anything outside the set, instead of some doing that and others quietly falling back. A value that was previously ignored now raises. `posthoc_correction` keeps its case, because its value reaches R, where `BH` and `BY` are not `bh` and `by`.

## [1.22.2] - 2026-09-18

### Bugs

- `y_units` and `x_units` are matched to their variables by position, but an empty entry in the comma-separated form was discarded, which shifted every later unit onto the wrong variable. `x_units = ', mg'` labelled the first factor rather than the second, silently. An empty entry now holds its place, so the string form behaves as the list form always did, and `'1'` keeps working as the placeholder it was.

## [1.22.1] - 2026-09-18

### Changes

- The README option table is readable again. Its `Default` column was as wide as the option names, because a column is sized by its longest unbreakable token and two defaults are long string literals, which left the descriptions a fifth of the page and the table scrolling sideways. Defaults are stated in the description instead and the column is gone. Descriptions are cut to a line or two, with the longer explanations moved to a new "Notes on particular options" section or to `STATISTICAL_NOTES.md`.

- `dispersion`, `correlation_method` and `correlation_control` have rows in the option table, having been documented nowhere before.

## [1.22.0] - 2026-09-17

### Changes

- `interaction` defaults to `'auto'` instead of `''`, so a model includes every interaction its design can support rather than none. **This changes what is estimated: ANOVA terms, p-values, marginal means and post-hoc contrasts all differ from earlier versions, and results produced with them should be regenerated.** An additive model does not decline to model an interaction, it asserts there is none, and that is better asserted deliberately than by omission. `interaction = ''` still fits it, and `Summary.txt` states which structure was used.

## [1.21.0] - 2026-09-17

### Features

- `interaction` also takes a structure instead of a list of terms: an integer for the highest interaction order, `'all'` for the full factorial, `'auto'` for every interaction the design can support.

- An interaction over empty cells cannot be estimated. `'auto'` leaves such terms out and `Summary.txt` reports which went and which cells were empty; the other spellings raise instead. Partially estimable terms are kept. Estimability is read off the design, never the response, so no p-value depends on it.

- `Summary.txt` explains the `e` marker and the `(confounded)` row that an incomplete design produces in the ANOVA table, and reports the interaction structure alongside the model information.

### Bugs

- A model whose interaction was not estimable fitted and then failed during the ANOVA, with an error from R naming neither the term nor the cells responsible. Such a run now completes, or says what is wrong.

## [1.20.0] - 2026-09-16

### Features

- New option `posthoc_family` sets what the post-hoc correction is applied over: each cell separately (default, unchanged), every cell as one family, or within each cell and then across them.

- `options.id` takes several random grouping factors, comma-separated and read as crossed, and lme4's nesting operators work inside a name. kbstatpy warns when a factor read as crossed has the shape of a nested one, and when a crossed factor has too few levels to estimate. A comma-separated `id` previously produced an invalid formula.

- `analysis_template.py` in the repository root: a file to copy, with the required options filled in and the rest commented out at their defaults.

- The list-valued options all default to `''`, where four defaulted to `[]` before and so documented a different default from options that behave identically. Both spellings still work.

- `correlation_method` and `correlation_control` are documented in the README, and `correlation_control` is normalised like the other list-valued options.

- `correlation` and `constraints` also answer to `correlate` and `constraint`. The unrecognised spelling was previously accepted and then ignored, so the option appeared not to work.

### Bugs

- Values were missing from the `significance` and `effectSize` columns of the post-hoc table in `Summary.txt` while the exported table and the plot showed them. Rows are now blanked as repeats only when the whole test repeats, and the note about a missing interaction no longer appears under a model that has one.

### Changes

- `Summary.txt` states the post-hoc family and how many comparisons it held. **A two-level factor compared per cell gives each family one comparison, so the correction is the identity and the corrected p-values equal the uncorrected ones**, which was indistinguishable from a correction that was not running. The cells are not corrected against one another unless asked.

- With more than one dependent variable, `Summary.txt` says whether anything is corrected across them.

## [1.19.0] - 2026-09-11

### Features

- `model_comparison` reads its own table: structures too close to the best to separate are reported as indistinguishable and the most parsimonious of them named, with the caveat that p-values from a structure chosen this way are optimistic and the choice should be disclosed.

## [1.18.0] - 2026-09-11

### Bugs

- AIC, BIC and logLik for Gaussian LMMs came from the REML fit, and REML likelihoods do not compare between models with different fixed effects. They now come from a maximum-likelihood refit, while every estimate, standard error and test stays REML. **Any AIC or BIC from an earlier Gaussian LMM, and any model choice made from one, is worth revisiting.**

### Changes

- Where the model has no interaction between the compared factor and the factors the post-hoc table is split by, the contrast is identical in every cell by construction. `Summary.txt` shows it once and says why; the exported table keeps every number.

- MODEL INFORMATION names the fixed-effect structure, so the additive default is stated rather than assumed.

### Features

- New `model_comparison` (default off) reports maximum-likelihood AIC and BIC for a ladder of fixed-effect structures, random effects held fixed. A report, not a selection: picking a structure by AIC and then quoting its p-values inflates them.

## [1.17.0] - 2026-09-11

### Bugs

- The histogram and Q-Q panels drew horizontal rows of points at their extremes, which look like a truncated distribution but are an artefact of the simulation resolution. They are now drawn from within their interval, the exact value under the null. **Only the diagnostic figures were affected**, but a "% capped" figure from an older run reflected the simulation budget more than misfit.

### Changes

- Residuals of observations falling outside the simulated range are no longer plotted, their position being a placeholder for an undefined value rather than a measurement; `Summary.txt` reports how many there were. The `diagnostic_outliers` option is removed.

- New `diagnostic_sims` (default `'auto'`) scales the number of simulated datasets with the size of the data, within a memory budget.

- Corrected the 1.16.0 claim that Kenward-Roger and Satterthwaite agree to five significant digits; with random slopes it is three.

## [1.16.0] - 2026-09-11

### Bugs

- Gaussian LMMs fitted on more than 3000 observations were tested asymptotically (`df = Inf`) while `Summary.txt` reported Kenward-Roger or Satterthwaite. **Those results should be regenerated:** the p-values change little on designs well replicated within subjects, but the confidence intervals were too narrow, and an effect resting on few subjects could have been tested far too liberally. GLMMs are unaffected.

- Post-hoc SMD and partial eta-squared came back `NaN` on those same fits. They are populated again, now from the test's own finite df rather than the liberal `n - p` fallback.

- p-values too small to represent as a double printed as `0`, now as `<1e-308`.

- `Summary.txt` reported `Fit method: MPL`, which neither engine uses; it now names the estimator that ran. The note explaining `df = Inf` no longer blames GLMMs unconditionally.

### Features

- New option `kr_max_obs` (default 5000): the fit size above which `df_method='auto'` uses Satterthwaite rather than Kenward-Roger, which costs about a minute on 18 000 rows for df that agree to five digits. An explicit `df_method='kenward-roger'` is still honoured; `0` removes the cap.

## [1.15.7] - 2026-09-10

### Bugs

- Windows: on a machine where R's library folder is not on the `PATH`, R started but every analysis then failed at its first `library()` call with `unable to load shared object ... stats.dll`, naming a file that is present rather than the R DLL beside it that is not. Importing kbstatpy now puts that folder on the search path, so no `PATH` setting is needed by hand.

### Changes

- The Windows installer's verification step now imports kbstatpy the way a script does, instead of testing `rpy2` on its own, and its failure message names the two causes actually seen in the wild: R's DLLs not being findable, and a non-English R whose accented characters `rpy2` cannot decode.

## [1.15.6] - 2026-09-09

### Changes

- Rewrote the changelog entries from 1.9.0 onward, and the GitHub releases taken from them, in the brief style used before 1.9.0: what was added, fixed or changed, without the implementation detail. Entries that carry statistical consequences say more, since those affect how results should be read. `CLAUDE.md` records the style.

## [1.15.5] - 2026-09-09

### Changes

- First shortening of the 1.9.0-onward changelog entries. Superseded by 1.15.6.

## [1.15.4] - 2026-09-09

### Changes

- Corrected a claim in the 1.15.3 changelog about the CI package cache.

## [1.15.3] - 2026-09-09

### Bugs

- The Linux installer failed to install the R package `DHARMa`, and stopped. The cause was missing system libraries, which the installer now names, per distribution.
- Both installers now install R packages from whatever repositories R is configured with, instead of forcing CRAN. On Linux this means prebuilt binaries where they are available, so the install no longer compiles everything from source.

## [1.15.2] - 2026-09-09

### Bugs

- The test suite could not run on a clean checkout: it needs PyYAML, which is not a dependency of kbstatpy. It is now declared as a `test` extra.

## [1.15.1] - 2026-09-09

### Bugs

- The Windows installer stopped with an error instead of finding Python, on machines where the Microsoft Store placeholder `python.exe` comes first on the `PATH`.

### Features

- The Windows installer installs into an activated conda environment or venv, and accepts a `-Python` argument naming an interpreter directly. It reports which interpreter it is installing into before it starts.

## [1.15.0] - 2026-08-26

### Features

- Native Windows is supported, with an `install.ps1` installer. Nothing needs to be compiled and Rtools is not required. WSL remains documented as a fallback.
- Both installers check the Python and R version minimums, report which R packages failed to install, and say where to get what is missing.
- A CI workflow runs the installers, the test suite and all demos on Windows, Linux and macOS.

### Bugs

- Variable names and factor levels are sanitised before they are used in output paths. Levels such as `5 mg/kg`, `50%` or `pre:post` previously produced a results tree that differed from the one requested, and differed between operating systems. Names that were already safe are unchanged, so no existing output path moves.

## [1.14.2] - 2026-08-25

### Changes

- Removed the references to the MATLAB library kbstatpy descends from where they only recorded provenance. The references that explain a statistical choice are kept; see `STATISTICAL_NOTES.md`.

## [1.14.1] - 2026-08-25

### Features

- New demo 18, `demo_18_plot_annotations.py`, for the two plot-annotation options added in 1.14.0.

### Changes

- `demo_11_glmm_binomial.py` sets `show_group_size = True`, restoring the group counts it lost when 1.14.0 made them opt-in.

## [1.14.0] - 2026-08-25

### Features

- New option `show_emm_lines` draws a horizontal reference line at each group's estimated marginal mean, across the whole panel in that group's colour, so one group's level can be read against the others directly instead of by comparing dot heights. The option doubles as the line style. Default `False`.
- New option `show_group_size` labels each plotted group with its observation count. **This changes existing output:** the counts were previously drawn unconditionally in bar style and are now off by default.

### Bugs

- `remove_outliers_prefit='off'` switched outlier removal **on**, and `slope_correlated='false'` fitted the correlated random-effect structure. Any string spelling of "off" meant its opposite, silently, so affected runs excluded outliers that should have been kept and fitted a structure that was not asked for. All on/off options now accept `true`/`false`, `on`/`off`, `yes`/`no` and `none` in either case, and reject anything else instead of reading it as true. Results produced with a string-valued flag should be rechecked.
- A significance bracket could be drawn through the group-size label beneath it in violin plots.

## [1.13.6] - 2026-07-31

### Bugs

- `CITATION.cff` was six minor versions stale and not valid CFF 1.2.0, so GitHub's "Cite this repository" panel had nothing valid to render. It is now valid and current, and a test keeps it in step with the released version.

## [1.13.5] - 2026-07-31

### Bugs

- `Summary.txt` reported the number of rows in the input table as the number of observations, rather than the number the model was fitted on. Rows removed as outliers or dropped as incomplete were counted in, so a fit on 6635 observations could be reported as 7100. The count now comes from the fitted model, and what was excluded is named. The `etaSqp` and `SMD` columns, which use that count, were affected in the same way and are corrected with it.

## [1.13.4] - 2026-07-30

### Bugs

- The title of a correlation figure was cut off in the PDF when the matrix was small. The PNG was unaffected.

### Changes

- The subtitle of a correlation figure is set smaller than the title, and the frame marking a significant cell is lighter than in 1.13.3.
- `STATISTICAL_NOTES.md` and the demo 5 description explain how to read the raw and partial correlation tables together: it is the difference between them that carries the message, and what conditioning can and cannot support. Partial correlation removes what is linearly predictable from the conditioning set and has no notion of cause, so it removes a spurious association for a confounder, creates one for a collider, and erases a real effect for a mediator. Confounder and mediator give the same signature with opposite meanings, so with the conditioning set being all remaining variables the partials are best read as a statement about redundancy rather than about mechanism.

## [1.13.3] - 2026-07-30

### Changes

- Cells whose correlation coefficient is significant now carry a heavier frame, coloured red for a positive and blue for a negative correlation, so the significant pairs and the block structure of a large matrix are legible at a glance.

## [1.13.2] - 2026-07-30

### Changes

- Correlation figures with many variables use larger type in a smaller cell, so the numbers stay readable past roughly twelve variables. Twelve or fewer is unchanged.

## [1.13.1] - 2026-07-30

### Changes

- `LevelProfileContrast` draws the fitted trend line for every significant trend. 1.13.0 suppressed it where the level estimates were far from collinear, which hid real results: a contrast with a significant trend could end up with no line at all. The estimates and their confidence intervals are plotted regardless, so a departure from the line remains visible as points sitting off it. `STATISTICAL_NOTES.md` records why joining the estimates instead was rejected, and why no departure-from-linearity statistic is reported.

## [1.13.0] - 2026-07-30

### Features

- A second figure for `profile_across`, `LevelProfileContrast`. `LevelProfile` plots the absolute estimated marginal means per level, but the tested quantity is the linear trend of the contrast *between* levels, which absolute means do not display and which is easily invisible when levels differ greatly in magnitude. The new figure plots that contrast with 95 % confidence intervals: ratios on a logarithmic axis for a log link, otherwise differences on a linear axis.

### Bugs

- Trend rows in `LevelProfile.xlsx` carried unlabelled integer codes for factors with three or more levels, so they could not be matched to the contrasts they describe.

## [1.12.1] - 2026-07-30

### Changes

- With `y_scale = 'log'`, the y-axis label carries a `(log scale)` note. The tick labels show untransformed values, so nothing but the tick spacing previously revealed that the axis was logarithmic.

## [1.12.0] - 2026-07-30

### Features

- New option `y_scale` (`'linear'` or `'log'`) for the data plots and the profile plot. A log axis suits panels spanning orders of magnitude, and gamma/log-link models, where the gaps between profile lines then are the group ratios. Significance brackets are placed in log space so their spacing stays even. Non-positive values fall back to a linear axis with a warning rather than being dropped from the figure. Diagnostic and correlation figures are never rescaled.

### Changes

- The profile plot no longer draws an x-axis label, which only repeated the factor name.

## [1.11.4] - 2026-07-30

### Bugs

- **Partial correlations from `correlate()` had inverted signs.** Each variable was residualised with its eventual partner still in the predictor set, which yields exactly the negative of the partial correlation. Magnitudes were correct, so the error was easy to miss: near-duplicate measures appeared strongly negatively correlated. Both members of a pair are now residualised on the same conditioning set, excluding the pair itself. The partial scatter grid had the same cause and is corrected with it.
- **Any `PartialCorrelation` output produced by 1.10.0 through 1.11.3 has inverted signs and should be regenerated.** Raw and covariate-adjusted correlations are unaffected.

## [1.11.3] - 2026-07-29

### Changes

- The correlation effect-size label uses the same seven-bin scheme as the eta-squared and d labels, so all of kbstatpy's effect-size labels now describe equivalent magnitudes with the same words.

## [1.11.2] - 2026-07-29

### Changes

- Effect-size labels use a single seven-bin scheme for both partial eta-squared and Cohen's d. Previously the two used different bins and thresholds, so the ANOVA and post-hoc tables could describe the same magnitude with different words.
- The post-hoc effect-size label is taken from the contrast's partial eta-squared rather than the standardised mean difference. Both remain in the table as numeric columns.

## [1.11.1] - 2026-07-29

### Bugs

- Post-hoc effect sizes were degenerate for GLMMs: every standardised mean difference came out exactly 0, because the non-Gaussian families are tested asymptotically. They are now computed from the contrast statistic with the residual degrees of freedom, and a partial eta-squared column is reported alongside. `Summary.txt` notes that these effect sizes treat repeated within-subject observations as independent and are therefore liberal, approximate upper bounds. The p-values and estimated marginal means were never affected.
- The post-hoc `diff` column was empty whenever a factor level name contained a special character, such as the hyphen in `Med-ADHD`.

## [1.11.0] - 2026-07-25

### Features

- New option `diagnostic_outliers` controls how residual outliers are shown in the diagnostic panels: annotated as a count (default), plotted in a distinct colour, or hidden. These are a model-misfit flag and are deliberately kept separate from the pre-fit data outliers.

### Changes

- `show_outliers` is renamed `data_outliers` and takes the same values as `diagnostic_outliers`. The old name still works as a deprecated alias.

## [1.10.0] - 2026-07-25

### Features

- New option `correlation_method` selects Pearson (default) or Spearman for both the raw and the partial correlations.
- New option `correlation_control` partials named covariates out of every correlation before it is computed. The control variables are kept out of the matrix and the figure titles note the adjustment.
- New option `dispersion` lets the dispersion of the glmmTMB families vary by a factor instead of being constant, which is worth using when pooled groups differ widely in scatter. Ignored for gaussian models.
- New option `slope_correlated` chooses the random-slope covariance structure: correlated, diagonal, or `'auto'` (the default), which fits the correlated structure and refits diagonally only if that fit is singular. The structure actually used is reported in `Summary.txt`, so a fallback is never silent.

### Bugs

- Partial-correlation p-values used the wrong degrees of freedom, ignoring the conditioning variables, so they were too small. The coefficients were unaffected.
- `Summary.txt` listed the fit statistics twice for glmmTMB models.
- The formula parser mistook the intercept controls `0` and `1` in a random-effects term for random-slope variables and rejected the formula.

### Changes

- `show_outliers` now defaults to annotating outliers as a count rather than plotting them, so the y-axis scales to the bulk of the data instead of being squashed by extreme points.
- Redesigned the correlation figures as a compact lower-triangle matrix, with the scatter grid mirroring the table.
- Tuned the default plot font sizes, and made titles and axis labels bold throughout.
- Added demo 17 for `dispersion`.

### Known limitations

- With `slope_correlated` diagonal or `'auto'`, a **categorical** random slope in a gaussian model is not fully uncorrelated: lme4 keeps the correlations among the levels within that slope. The non-gaussian families, fitted with glmmTMB, are unaffected.

## [1.9.0] - 2026-07-17

### Features

- New option `profile_across` names an ordered categorical factor and profiles how the factors interacting with it behave across its levels: pairwise contrasts per level, and the interaction as both a factor omnibus and a focused linear trend across the ordered positions, weighted by their real spacing. Writes `LevelProfile.xlsx` and a profile plot. Demo 16.
- kbstatpy ships and registers Latin Modern Sans, TeX Gyre Heros and TeX Gyre Termes, so plots render identically on every platform with no system font install. A request for Helvetica, Arial or Times falls back to the bundled clone where the real font is absent, instead of dropping to a visibly different family.
- The demos run on Google Colab, with a one-click playground notebook and per-demo links.

### Bugs

- Fixed a matplotlib font warning for plot titles on platforms without Helvetica.
- `Output`, `ModelResult` and `CorrelationResult` no longer print their entire contents when displayed.

### Changes

- Enlarged the label, title and tick sizes of the data, diagnostics and profile plots.
- The descriptive-statistics table reports only the factor-level combinations that occur, rather than the full cartesian product padded with empty cells.

## [1.8.1] - 2026-07-16

### Features

- Added `Kbstat.apply_font()`, a public static method that applies kbstat's house font-resolution (the Helvetica-first fallback chain and its macOS Helvetica.ttc bold-subface fix) to matplotlib's rcParams without needing a `Kbstat`/`KbstatOptions` instance. Lets a hand-built matplotlib figure that bypasses `run_save()` entirely still match kbstat's own `DataPlots` visually — call it once before building the figure, then use `fontweight='bold'` on the labels/ticks that should match. `Kbstat._apply_font()` (the internal, `options.font`-driven instance method) now delegates to it, unchanged in behavior.

## [1.8.0] - 2026-07-15

### Features

- `options.title` accepts `'none'` (case-insensitive) to suppress the data-plot title entirely: no text, and no vertical space reserved for it (the panel keeps the same size as with a title, closing the gap). The y-axis label is untouched, since it and the title otherwise both derive from the same variable display name (`options.rename`) and previously could not be controlled independently. The diagnostics page keeps its own "Diagnostics of <DV>" label regardless, since `'none'` only targets the reader-facing data plot.

## [1.7.1] - 2026-06-30

### Bugs

- The diagnostics footer no longer lists the residual types used in each panel. With both a distribution and a structure residual named, the line could overflow the figure width. The residual types remain documented in the README, STATISTICAL_NOTES, and `Summary.txt`; the footer now shows only the formula and fit statistics.

## [1.7.0] - 2026-06-30

### Features

- The data-plot scatter points are now **density-adaptive**: marker size and opacity taper with 1/√n (size from 7 down to a 1.5 floor, alpha from 0.4 down to a 0.08 floor) so dense violins stay legible instead of saturating to solid black. The jitter width is tied to the marker size in turn — fat dots (few points) keep a 25 % margin from the violin edge, while small dots (many points) spread to within 5 % of it, filling the body more naturally. Applies to both the healthy-data and outlier markers. STATISTICAL_NOTES updated.

## [1.6.0] - 2026-06-30

### Features

- The per-cell post-hoc tables (`Posthoc_<var>.xlsx`) now also include a marginal block: every conditioning column set to `any`, giving the pairwise comparison averaged over the conditioning factors. Added to the tables only — the plot brackets stay per-cell.

## [1.5.0] - 2026-06-30

### Changes

- `posthoc_compare` comparisons are now **conditional (per cell)** instead of marginal: each compared factor's levels are tested within every combination of the other factors, so each facet panel shows its own significance brackets and `Posthoc_<var>.xlsx` gains the conditioning factors as leading columns (one block of comparisons per cell, p-values corrected within the cell). This replaces the marginal comparison that drew the same brackets on every panel. Implemented cell-by-cell with the labelled `emmeans(~ var, at = ...)` form (the `~ var | by` form drops factor labels for the glmmTMB/pymer4 models). Demo 15, README, and STATISTICAL_NOTES updated.

## [1.4.3] - 2026-06-30

### Documentation

- Updated the README and STATISTICAL_NOTES diagnostic-plot descriptions to match the 1.4.2 residual split: the distribution panels (histogram, Q-Q) use DHARMa quantile residuals, while the structure panels (residuals-vs-fitted, lagged, scale-location) use deviance residuals.

## [1.4.2] - 2026-06-30

### Bugs

- Removed edge-line / stacking artifacts from the diagnostic scatter panels. The structure panels (residuals-vs-fitted, lagged residuals, scale-location) now use deviance residuals instead of DHARMa quantile residuals: the quantile residuals' ±Inf boundary capping (observations beyond every simulated draw, pinned to ±7) lined up into a frame along the panel edges. The distribution panels (histogram, Q-Q) keep the DHARMa quantile residuals for the normality check. Both residual types are noted in the diagnostics footer and `Summary.txt`.

## [1.4.1] - 2026-06-30

### Features

- New demo `demo_15_posthoc_compare` (script + notebook) showcasing `options.posthoc_compare`: it reuses the two-way ToothGrowth model from Demo 3 and compares both factors in one run, each plotted as if it were the first x-variable (its own `DataPlots_<var>` and `Posthoc_<var>`). Demo 3 now cross-references it.

## [1.4.0] - 2026-06-30

### Features

- Diagnostic plots now use DHARMa simulation-based quantile residuals (transformed to the normal scale) instead of Pearson residuals. Under a correctly specified model these are ~N(0, 1) for any family (gaussian, gamma, binomial, Poisson, ...), so the residual histogram (with its Normal reference curve) and the Q-Q plot are honest normality checks even for non-Gaussian GLMMs. Falls back to deviance residuals (then Pearson) if DHARMa is unavailable or the simulation fails; the residual type is shown in the diagnostics footer.

### Dependencies

- Added the R package DHARMa (installed by install.sh).

## [1.3.1] - 2026-06-30

### Changes

- The residual histogram in the diagnostics plot now overlays a Normal(mean, sd) reference curve instead of a KDE. A KDE merely traced the bars and could not reveal non-normality; the fixed Gaussian lets skew and heavy tails show as gaps between the histogram and the dashed curve. The panel's y-axis is now density.

## [1.3.0] - 2026-06-30

### Features

- New option `max_iterations` (default 10000) setting the glmmTMB optimizer's iteration/evaluation cap for non-Gaussian GLMMs.

### Changes

- Raised the default glmmTMB optimizer iteration limit (`max_iterations=10000`). Large fixed-effect models — e.g. a `factor * factor` interaction with many levels — that previously stopped at the optimizer's default cap with a benign "Model convergence problem; iteration limit reached" warning now converge cleanly (code 0). Verified the estimates are unchanged (the default fit was already at the optimum).

## [1.2.0] - 2026-06-30

### Features

- New option `posthoc_compare` to choose which fixed-effect factor(s) get pairwise level comparisons. Each listed factor is plotted as if it were the first x-variable (its levels on the x-axis, the others as facet panels) with significance brackets between its violins, written to `DataPlots_<var>.*` and `Posthoc_<var>.xlsx`. `'auto'` (default) compares the first x-variable (previous behaviour); `''` or `'none'` turns comparisons off (violin plots only, no brackets). `auto`/`none` are reserved factor names.

### Changes

- Data-plot and posthoc output files are now suffixed with the compared variable's original name, e.g. `DataPlots_condition.png` / `Posthoc_condition.xlsx` (previously `DataPlots.png` / `Posthoc.xlsx`). With comparisons off, the plot is written as the unsuffixed `DataPlots.*` with no brackets and no posthoc table.

## [1.1.2] - 2026-06-30

### Bugs

- Silenced the repeated "Blended transforms not yet supported" warning emitted by mpld3 while writing the interactive HTML plots. It is an unactionable mpld3 limitation (its exporter cannot represent seaborn's blended-transform violins); the HTML still renders, only its zoom is approximate.

## [1.1.1] - 2026-06-30

### Bugs

- Data-plot suptitle no longer overlaps the top row of panels on tall faceted figures (e.g. one row per subject). It is anchored a constant physical distance above the panels — matching the diagnostics plot — instead of at a fixed figure fraction.

## [1.1.0] - 2026-06-29

### Features

- Connecting lines in the violin plots now span any number of factor levels (previously only two), tracing each subject's points across adjacent levels by identity.

### Bugs

- Connecting lines now tolerate outlier removal: a flagged point drops only the line segments touching it, rather than suppressing the lines for the whole panel. Pairing is now by subject id instead of by matching data values, which also fixes mis-connections when two subjects share a value.

## [1.0.0] - 2026-06-26

### Features

- Initial release. Python library for generalised linear mixed model (GLMM) analysis, modelled after the MATLAB kbstat library, with model fitting via R's lme4, glmmTMB, and emmeans (through pymer4 and rpy2).
- Post-hoc pairwise comparisons with Kenward-Roger / Satterthwaite degrees of freedom, Type III sums of squares, and effects-coded contrasts.
- Data transformation with automatic back-transformation of estimates for plots and tables.
- Standalone correlation analysis (Pearson and partial) and multicollinearity diagnostics (Variance Inflation Factor).
- Support for multiple dependent variables (multi-y) in a single call, with family-wise correction across them.
- Demo scripts on classic R datasets (demos/) and a run_demos.py runner.
