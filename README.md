# kbstatpy

[![Release](https://img.shields.io/github/v/release/kimbostroem/kbstatpy?label=release&color=blue)](https://github.com/kimbostroem/kbstatpy/releases) [![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/kimbostroem/kbstatpy/blob/master/demos/kbstatpy_colab.ipynb)

A Python library for generalised linear mixed model (GLMM) analysis with post-hoc pairwise comparisons, data transformation, correlation analysis, and multicollinearity diagnostics. Modelled after the MATLAB `kbstat` library.

Fitting is done via R's `lme4` (Gaussian LMMs), `glmmTMB` (non-Gaussian GLMMs), and `emmeans` packages (through `pymer4` and `rpy2`), giving access to the same statistical machinery used in R — Kenward-Roger / Satterthwaite degrees of freedom, Type III sums of squares, and effects-coded contrasts — from a clean Python interface.

## Table of contents

- [Requirements](#requirements)
- [Installation](#installation) · [INSTALL.md](INSTALL.md)
- [Data format](#data-format)
- [Quick start](#quick-start)
- [Options reference](#options-reference)
  - [Notes on particular options](#notes-on-particular-options)
- [Multi-y](#multi-y)
- [Data transformation](#data-transformation)
- [Correlation analysis](#correlation-analysis)
- [Residual spread ratio](#residual-spread-ratio)
- [Variance Inflation Factor (VIF)](#variance-inflation-factor-vif)
- [Level-wise profile analysis](#level-wise-profile-analysis)
- [Curve analysis (SPM1D)](#curve-analysis-spm1d)
- [Output files](#output-files)
- [Demo scripts](#demo-scripts)
  - [Try the demos on Google Colab](#try-the-demos-on-google-colab)
- [Statistical notes](#statistical-notes)
- [Known issues and workarounds](#known-issues-and-workarounds)
- [Changelog](CHANGELOG.md) · [Releases](https://github.com/kimbostroem/kbstatpy/releases)

---

## Requirements

- Python 3.10+ (64-bit)
- R 4.4+
- **Platform:** macOS, Linux, or Windows. macOS and Linux are the routinely tested platforms; native Windows is supported by `install_windows.ps1` (see below), with [WSL](https://learn.microsoft.com/windows/wsl/install) as a fallback.

All Python and R package dependencies are handled by the installers; see [Installation](#installation) and [INSTALL.md](INSTALL.md).

---

## Installation

The short version; [INSTALL.md](INSTALL.md) has the details, the troubleshooting, and a step-by-step guide for Colab and JupyterHub.

**macOS / Linux**

```bash
cd kbstatpy
bash install_mac_linux.sh
```

**Windows**

```powershell
cd kbstatpy
powershell -ExecutionPolicy Bypass -File install_windows.ps1
```

**JupyterHub** (in a terminal on the hub, no Google account needed; [step by step](INSTALL.md#jupyterhub))

```bash
curl -sSL https://raw.githubusercontent.com/kimbostroem/kbstatpy/master/install_jupyterhub.sh | bash
```

**Google Colab:** nothing to install; open the [template notebook](https://colab.research.google.com/github/kimbostroem/kbstatpy/blob/master/analysis_template.ipynb) and run it.

---

## Data format

kbstatpy requires input data in **long format**: one row per observation, with separate columns for the response variable and each grouping factor. Wide-format data — where repeated measurements are spread across columns (e.g. `Week_0`, `Week_2`, `Week_4`) — must be reshaped before use.

```python
# Convert wide → long with pandas
df_long = df_wide.melt(id_vars='Subject', var_name='Week', value_name='score')
```

See [STATISTICAL_NOTES.md](STATISTICAL_NOTES.md#long-vs-wide-data-format) for a full explanation with examples and the R equivalent (`tidyr::pivot_longer()`).

**Empty cells.** A row with no value for a factor or the grouping column (`options.x`, `options.id`, or the same variables in `formula`), as when a questionnaire joined to the measurements is missing for some subjects, is left out of the whole analysis: fit, cell means, post-hoc and plots. kbstatpy warns, and `Summary.txt` shows `Rows left out: n (no value for …)` under MODEL INFORMATION. Constraints are applied first, so rows they exclude are not counted. A missing `y` is left to the fit, which skips the row.

---

## Quick start

```python
from kbstatpy import Kbstat, KbstatOptions

options = KbstatOptions()
options.in_file    = 'data/mydata.csv'       # path to your data file (.csv or .xlsx)
options.out_dir    = 'results/myanalysis'    # output folder (created if it doesn't exist)
options.y          = 'ResponseVariable'      # dependent variable column name
options.x          = 'FactorA, FactorB'      # fixed-effect factors (comma-separated list)
options.id         = 'Subject'               # random-effect grouping variable
options.distribution = 'gamma'
options.link       = 'log'

kb = Kbstat(options)
kb.run_save()   # compute, display, and save — all in one call
```

The first `import kbstatpy` in a session starts R and loads its packages: a few seconds on a laptop, up to a minute on a small cloud share. In a notebook it says so (`kbstatpy: starting R ...`, then `kbstatpy … ready`); scripts print nothing extra. While R starts, a notebook also looks up whether a newer kbstatpy has been released and, if so, says so (silent without network; `KBSTATPY_NO_UPDATE_CHECK=1` switches the lookup off). `KBSTATPY_QUIET=1` silences both. `kbstatpy.update()` then updates kbstatpy, and its R packages where the new release needs newer ones; restart the kernel afterwards. See [Updating](INSTALL.md#updating). `kbstatpy.version` is the running version; `kbstatpy.info()` prints it with its release date, how kbstatpy is installed, and the Python, R and R packages it runs on, which is worth pasting when asking for help.

`run_save()` is the convenience one-liner: it is exactly `run()` followed by
`save()`, which you can also call separately. `run()` computes the analysis,
displays it, and gathers the results into `kb.output`; `save()` writes
`kb.output` to `out_dir` (a no-op if `out_dir` is unset). The split is handy in
notebooks — run to view inline, then save only when you want files:

```python
kb.run()      # fit, ANOVA, post-hoc, plots, printed summary → kb.output
kb.save()     # write kb.output to out_dir
```

You can also drive the pipeline step by step and then save what was produced:

```python
kb.fit()      # fit the LMM / GLMM
kb.anova()    # Type III ANOVA table
kb.posthoc()  # pairwise comparisons via emmeans
kb.save()     # write the results produced so far to out_dir
```

On a remote Jupyter server, `save()` writes to the *server*. To pull the results
to your own machine, `kb.download_link()` zips `out_dir` and returns a clickable
download link (pass a folder to zip a parent holding several runs):

```python
kb.save()
kb.download_link()
```

All list-valued options (`x`, `covariate`, `slope`, `interaction`, `y_units`, `x_units`, `correlation`, `correlation_control`, `correlation_target`) accept either a Python list or a comma-separated string — whichever is more convenient — and all default to `''`, with the exception of `interaction`, whose default is the structure keyword `'auto'`.

To start from something fuller, copy [`analysis_template.py`](analysis_template.py) from the repository root: the five required options are filled in and the rest are commented out, each showing the value kbstatpy would use anyway and a one-line note on what it does.

### Relative paths and where the script is run from

`in_file` and `out_dir` are resolved against the working directory, which is set by whatever started the script and is not necessarily the folder the script is in. An IDE's run button, a terminal, a cron entry and a double-click can each pick a different one, so a plain relative path may silently read or write somewhere unintended.

**`base_dir` anchors them to the script**, without moving the process, so anything else the script does relative to where it was launched keeps working:

```python
options.base_dir = 'script_dir'     # 'auto' is a synonym
options.in_file  = 'Data/gait.csv'  # the script's Data, wherever it is run from
options.out_dir  = 'Results/gait'
```

| `base_dir` | meaning |
|---|---|
| `''` | default, relative paths follow the working directory |
| `'.'` | the same, said explicitly |
| `'script_dir'` / `'auto'` | the calling script's own folder |
| any path | that folder, absolute or itself relative to the working directory |

The keyword is resolved when it is assigned, so `options.base_dir` afterwards holds the real path: print it and you see where the analysis will read and write. An absolute `in_file` or `out_dir` ignores it. Both keywords are ordinary words, so if a directory of that name exists, assigning the keyword warns and takes the keyword; write `'./auto'` or an absolute path to mean the directory.

**`Kbstat.chdir()` anchors the whole script instead**, by moving the working directory to the calling script's folder. Use it when every path in the script should be script-relative, not only kbstatpy's two:

```python
from kbstatpy import Kbstat

Kbstat.chdir()            # now in the script's folder
Kbstat.chdir('../Data')   # script-relative, because that is where we are
```

It replaces the usual `script_dir = os.path.dirname(os.path.abspath(__file__))` opening and returns the directory it moved to. It takes the same vocabulary as `base_dir`: `'script_dir'` (the default, `'auto'` synonymous), or any path. **A plain path resolves the way `os.chdir` resolves it, against the working directory, not against the script** — redefining that would give one relative path two meanings depending on which function received it. So a lone `chdir('../Data')` still depends on where the script was started; move to the script first, as above.

`Kbstat.script_dir()` returns the same folder **without** changing anything, for a script that would rather build its paths explicitly. `base_dir = Kbstat.script_dir()` is the spelling with no keyword at all.

Both take the path from the call stack, so nothing has to be passed in and `__file__` never appears in the script. In a REPL, a notebook cell or `exec()` there is no script to locate: they return `None`, and `chdir()` warns and leaves the working directory alone rather than guessing. Both are also importable on their own, as `chdir` and `script_dir`; the methods exist so a script needs no import beyond the `Kbstat` it already has.

### Several input files

`in_file` can name several files, which are stacked row by row into one data set:

```python
options.in_file = 'data/'                       # every .csv/.xlsx/.xls in the folder
options.in_file = 'data/s*.csv'                 # a pattern; 'data/**/*.csv' includes subfolders
options.in_file = 'pilot.csv; data/main/*.xlsx' # parts separated by ';' (or a Python list)
```

- Each row gets its source in a column `file`, the file name without extension (`s01` for `s01.csv`). Often the file name is the only record of the subject or session, so `file` can serve as `id`, as a factor, in `constraints`, or as `split` for one analysis per file. A data file that already has a column `file` stops the run.
- Files are read in natural order (`s2` before `s10`), the same on every machine. Hidden files and Excel's lock files (`~$name.xlsx`) are skipped; a folder or pattern that finds nothing stops the run.
- Files may differ in their columns: the result has all of them, empty where a file lacks one, and a warning names those files, since rows without `y` or a factor drop out of the fit.
- Two files with the same name in different folders are told apart by their path (`a/s1`, `b/s1`).
- The stacking comes first, before `wide2long`, so wide files are stacked and then reshaped, with `wide_row` counting across all of them. Summary.txt lists the files and their row counts.
- A single plain path works as before, with no `file` column.

When the file names carry the design, `file_vars` turns them into columns, by a template whose `{placeholders}` name the columns:

```python
options.file_vars = 'subject_{Subject}'         # subject_308.csv -> Subject = 308
options.file_vars = '{Subject}_{Time}'          # S01_pre.csv     -> Subject = S01, Time = pre
options.file_vars = '{Subject}/{*}_{Time}'      # S01/run1_pre.csv: a folder level, '{*}' skips a part
```

- Text outside the braces must appear literally; each placeholder takes as little as it can, so a value may contain `_` when the text after it is unambiguous.
- The columns follow `file`, numbers as numbers, as in a data file. A file whose name does not match stops the run with the names that failed, rather than leaving its rows without values.
- It also works on a single file, giving constant columns. Summary.txt names the file variables.


### Formulas and several outcomes

`formula` replaces the fields it covers, so `y`, `x`, `id` and `interaction` can be left unset:

```python
options.formula = 'score ~ group * condition + (1 | subject)'
```

**The left-hand side and `options.y` are the same slot.** Write `y` there and it is a placeholder that `options.y` fills in, so one right-hand side serves several outcomes:

```python
options.y       = 'y1, y2'
options.formula = 'y ~ x1 + (1 | subject)'   # fits y1 ~ x1 + (1 | subject), then y2 ~ ...
```

`Y` reads the same as `y`. An expression keeps its shape, so `log(y) ~ x1` becomes `log(y1) ~ x1`.

**Write a real column name instead and that one outcome is fitted**, whatever `options.y` lists. That is the quick way to look at a single model without editing `options.y`, and kbstatpy says so rather than dropping the list silently:

```python
options.y       = 'y1, y2'
options.formula = 'y1 ~ x1 + (1 | subject)'   # fits y1 only, and warns that y is ignored
```

Random terms are written as in lme4, including nested (`(1 | subject/session)`) and several terms (`(1 | subject) + (1 | subject:session)`).

**Intercept-only models.** With no factor and no covariate, either `options.x = ''` or `formula = 'y ~ 1'`, the model is the mean alone: `y ~ 1` is the one-sample t-test, `y ~ 1 + (1 | subject)` the same with several values per subject. `Summary.txt` then reports the mean with its CI and its test against `test_value` (default 0), and the data plot is a single violin. The textbook form `(y - 40) ~ 1` works too. A constant on the left shifts the outcome itself, in any model: data, mean, plots and labels show `y - 40`, and `test_value` refers to the shifted outcome. With a normal outcome this is the t-test against 40, like `y ~ 1` with `test_value = 40`; under a link or `y_transform` it is a different model (a Gamma for `y - 40` is not one for `y`). A bare number on the right, `y ~ 40`, is refused. See [Intercept-only models](STATISTICAL_NOTES.md#intercept-only-models-the-mean-and-the-icc).

With neither given, the dependent variable is taken from the formula. The cost of the convention is that a column genuinely called `y` or `Y` cannot be named on the left; set `options.y` to it instead.


## Options reference

<details>
<summary><b>Values are case-insensitive, and a wrong one raises</b></summary>

The options that take a fixed set of values (`distribution`, `plot_style`, `figure_display`, `x_label`, `y_label`, `correlation_method`, `correlation_correction`, `posthoc_method`, `posthoc_family`, `posthoc_contrasts`, `effect_labels`, `y_correction`, `split_correction`, `y_scale`, `data_outliers`, `slope_correlated`) accept any capitalisation and reject anything outside their set, rather than falling back silently. `posthoc_correction` is the exception: its value goes to R, where method names such as `BH` and `BY` are case-sensitive.

</details>

<details>
<summary><b>Switching an option off</b></summary>

Which of `''` and `'none'` turns something off depends on what the option names, and the two are not interchangeable. Options that name *things* — variables, factors, expressions (`x`, `covariate`, `slope`, `interaction`, `correlation`, `correlation_control`, `correlation_target`, `profile_across`, `dispersion`, `constraints`, `split`) — are switched off by leaving them **empty**; `'none'` there is read as a name, so `correlation = 'none'` looks for a column called `none` and fails. Options that name a *mode or method* (`posthoc_correction`, `y_correction`, `split_correction`, `correlation_correction`, `data_outliers`, `x_label`, `y_label`) take **`'none'`** as one of their listed choices, and `''` falls back to the default rather than to "off". On/off flags (`show_group_size`, `show_emm_lines`, `remove_outliers_*`) also accept `'none'` for off, alongside `False`. Two deliberate exceptions: `posthoc_compare` accepts either spelling, and for `title` the two differ — `''` shows the plain variable name, `'none'` removes the title entirely.

</details>

| Option | Type | Description |
|---|---|---|
| `in_file` | str | Path or URL of the input data (`.csv` or `.xlsx`). A URL is downloaded; a share link without extension, such as a sciebo/Nextcloud link ending in `/download`, is recognised by its content. A link to the share's web page is rejected with a hint. A leading `~` is the home folder, as in `'~/sciebo/data.csv'`. Several files: a folder, a pattern or a `;`-separated list, stacked with each row's source in a column `file`, see [Several input files](#several-input-files) |
| `file_vars` | str | Columns read from the file names by a template: `'subject_{Subject}'` reads `subject_308.csv` as `Subject = 308`. Text outside the braces must appear literally, `'{*}'` skips a part, `/` covers folder levels. A name that does not match stops the run. See [Several input files](#several-input-files) |
| `out_dir` | str | Output directory, resolved against `base_dir` (the working directory by default). Empty (default) displays results without writing anything, which suits notebooks |
| `save_script` | bool | Default `True`. `save()` writes the code that created the options into `out_dir`: a script is copied under its own name, a notebook cell is written as `analysis.py` with the run call appended. Nothing is written where no source is recoverable (a REPL line, `exec()` of a string) |
| `table_out` | str | Default `'csv'`. Format of the result tables (`Anova`, `Posthoc_<x>`, `Statistics`, …): `'csv'`, `'xlsx'`, or both (`'csv, xlsx'`). csv opens everywhere, also in JupyterLab, which cannot open `.xlsx`. A table with several sheets is one workbook as `.xlsx` and one `<table>_<sheet>.csv` per sheet as csv |
| `base_dir` | str | Directory a relative `in_file`/`out_dir` resolves against. `''` (default) the working directory; `'script_dir'` (or `'auto'`) the calling script's folder; or any path. Absolute paths ignore it |
| `demo_dir` | str | *(auto)* Absolute path to the bundled demo folder, for example inputs: `os.path.join(options.demo_dir, 'data/sleep.csv')` |
| `formula` | str | Explicit Wilkinson formula. A complete alternative to `y`, `x`, `id` and `interaction` rather than an addition. `y` (or `Y`) on the left is a placeholder that `options.y` fills in, one model per entry; a real column name there fits that one outcome (see below). **`^` on a single numeric variable is a power, unlike R**: `z^2` fits z + z², see [Curved covariates](#curved-covariates-powers-and-functions) |
| `y` | str or list | Dependent variable(s). Several run one analysis each, see [Multi-y](#multi-y) |
| `y_units` | str or list | Default `''` (no units). Unit label(s) for the y-axis, e.g. `'ms'`, or `'kg, N, m'` for multi-y, matched to `y` by position. An empty entry, or `'1'`, means that variable has no unit |
| `x` | list / str | Fixed-effect factor column names. Each becomes a factor with one level per value, so a numeric measurement belongs in `covariate`: a numeric `x` with more than ten values, most of them distinct, stops with `ContinuousFactor` |
| `x_order` | str or dict | Level order, e.g. `'dose: low, medium, high; supp: OJ, VC'`. Levels not named follow in data order. With `rename`, use the renamed names |
| `wide2long` | str or list | Wide data to long on reading: `'time = (pre, post)'` stacks the columns pre and post into `y` (`'value'` if `y` is empty, except in a correlation-only run), with a new factor `time` whose levels are the column names. Several factors list their levels: `'side = (L, R); time = (pre, post)'` stacks `L_pre`, `L_post`, `R_pre`, `R_post`. Runs first, so `rename`, `x_order` and `constraints` refer to the long data. With `id` empty, a column `wide_row` (the wide row number) is created and used as `id`. One per y as a list. See [Long vs. wide](STATISTICAL_NOTES.md#long-vs-wide-data-format) |
| `curve` | str | Curve analysis, SPM1D-style: the model is fitted at every point of a curve, each term gets an F curve and each pairwise comparison a t curve, tested against one threshold for the whole curve. `'Time'` names the column of curve points in long data; `'KA_0 : KA_100'` a range of wide columns, stacked into `Time` (`'Phase = (KA_0 : KA_100)'` names it). Normal models (LM, LMM) only. See [Curve analysis](#curve-analysis-spm1d) |
| `rename` | str or dict | Display labels for variables and levels, e.g. `'cyl -> Cylinders; cyl: 4 -> 4 cyl, 6 -> 6 cyl'`. Variable renames affect labels and headers, level renames affect the data before fitting. A variable named twice (`'cyl: 4 -> four; cyl: 6 -> six'`) gets both |
| `x_units` | list / str | Default `''` (no units). Unit label(s) for x-axis tick groups, matched to `x` by position. An empty entry, or `'1'`, means that factor has no unit, e.g. `', mg'` labels the second factor only |
| `id` | str | Random grouping factor(s). Several, comma-separated, are crossed; lme4's `/` and `:` nest. Several trials per subject and condition: `'subject/session'`, or the condition effect is tested against the trial scatter. Also makes `correlation` a repeated-measures correlation, see [Correlation analysis](#correlation-analysis). See [Crossed and nested grouping factors](STATISTICAL_NOTES.md#crossed-and-nested-grouping-factors) and [pseudo-replication](STATISTICAL_NOTES.md#several-trials-per-condition-pseudo-replication) |
| `nested` | str | Default `''`. A factor nested in the first grouping factor of `id`: `nested = 'session'` with `id = 'subject'` fits `(1 \| subject/session)`, the same as `id = 'subject/session'`, and is read back from either. For several trials per subject and condition, name the condition, not the trial number. With one row per subject and condition the fit stops with an explanation: the term would be the residual |
| `x_within` | str / list | Default `'auto'`. The within factors of `x` (those that vary within a unit of `id`). Each gets `(1 \| subject:A)`, and each combination `(1 \| subject:A:B)`, the error strata of a repeated-measures ANOVA, so every within effect is tested against its own variation between units and repeated values per cell are not counted as units. `'auto'` takes every factor of `x` that varies within a unit; a list names them; `''` or `'none'` turns it off (then kbstatpy warns when cells hold repeats). A term with one row per cell is the residual and is left out. Ignored with `formula` |
| `slope` | list / str | Variables with random slopes, e.g. `'A, B'` → `(1 + A + B \| id)`. Needs several values per id and level of the slope variable; with one value per subject and condition the fit stops with a plain `UnidentifiableRandomEffects` error |
| `slope_correlated` | bool or str | Default `'auto'`. Covariance structure for the slopes: `True` full, `False` diagonal, `'auto'` full with a diagonal fallback when it comes back singular. A diagonal slope on a factor depends on the factor's coding, and kbstatpy warns when one is fitted; see [slopes](STATISTICAL_NOTES.md#random-slopes-in-glmms) |
| `slope_by` | str | Default `''`. A random-slope variance of its own per level of a group factor: `slope = 'Time', slope_by = 'Group'` fits `(1 \| id)` plus uncorrelated slope terms, one per later level of Time and group, coded as change from the first level (with `baseline`, the baseline). The slope's analogue of `dispersion`. Opt-in: compare the AIC with the shared variance. Needs one slope and `id`; not with `formula`, ordinal or `slope_correlated = True` |
| `baseline` | str | Default `''`. Constrained baseline (cLDA) for randomised pre/post designs: `'Time: pre'`, or just `'pre'` when only one factor of `x` has that level (two factors with the level is an error asking for the `'Time: pre'` form). With `x = 'Time, Group'` it fits `y ~ Time + Time:Group` with one baseline mean shared by all groups, so they differ only at the follow-ups (the mixed-model ANCOVA). Subjects measured at baseline only are kept. ANOVA rows `Time` and `Time:Group`; post-hoc of each group contrast at each follow-up and each group's change from baseline; plots show the shared baseline. A further factor in `x` (e.g. `x = 'Time, Group, Joint'`) is a stratum: a common baseline within each of its levels, ANOVA rows for it and its interactions with `Time` and `Time:Group`, post-hoc within each level. The group is the factor that never varies within subjects; if that is ambiguous, name it: `'Time: pre; group: Group'`. Not with `formula`, `model_comparison`, `profile_across`, `ordered` or `curve`. See [cLDA or Time × Group](STATISTICAL_NOTES.md#randomised-prepost-designs-constrained-baseline-clda-or-time--group-interaction-demo-27). Also accepted as `clda` |
| `interaction` | list / str / int | Default `'auto'`, every interaction the design can support. `''` is additive, an integer caps the order, `'all'` is the full factorial, or name the terms. `'all'` and an order cross the covariates with the factors; `'auto'` leaves covariates additive. Generated terms such as `z^2` stay additive. See [Model structure](STATISTICAL_NOTES.md#model-structure-and-why-kbstatpy-will-not-pick-one-for-you) |
| `covariate` | list / str | Numeric covariates: in the model, out of the plots and post-hoc. An entry may be a power or function of one column: `'z^2'` fits the polynomial z + z² from centred z, `'log(w)'`, `'sqrt(t)'` or `'z^0.5'` transform the raw values, `'I(z^2)'` is exactly z². See [Curved covariates](#curved-covariates-powers-and-functions) |
| `scale_covariates` | bool | Default `True`. Centre and scale the numeric covariates to z-scores before fitting. It changes no result — a covariate not in an interaction has its coefficient and its standard error divided by the same number, so every t, F and p is identical, and estimated marginal means are evaluated at the covariate means either way — but it conditions the optimisation, which matters where covariates span very different magnitudes. `Data.csv` keeps each covariate in its own units and adds the fitted values beside it as `<name>_scaled`, and `Summary.txt` names what was scaled. Categorical and constant covariates are left alone |
| `y_transform` | str or list | Transform with `y` as placeholder, e.g. `'log(y)'`, `'sqrt(y)'`, `'y**0.4'`. `^` is accepted for exponentiation. EMMs and CIs are back-transformed, data plots stay in original units. A list gives one per `y` (`''` = none) |
| `correlation` | list / str | Numeric variables for pairwise correlation, see [Correlation analysis](#correlation-analysis). Also spelled `correlate` |
| `correlation_method` | str | Default `'pearson'`. Or `'spearman'`, rank-based and robust to outliers. Applies to the raw and partial tables. Not available with `id` (repeated-measures correlation is Pearson's) |
| `correlation_control` | list / str | Variable(s) partialled out of every correlation, numeric or categorical (as dummies). They are not shown in the matrix |
| `correlation_target` | list / str | Default `''` (all pairs). Correlate only these variables with the others: fewer tests, so more power after the correction. Not tied to `y` or `x` |
| `correlation_correction` | str | Default `'holm'`. Correction of the correlations' p across the reported pairs: `'holm'`, `'fdr'` (Benjamini-Hochberg) or `'none'`. With a nested `id`, one family per level. Stars and colours use `p_adj` |
| `correlation_partial` | bool or str | Default `'auto'`: partial correlations (each pair on all other variables) without `id`, none with it. `True` / `False` force them |
| `constraints` | str or list | Row filter applied before analysis, e.g. `'Year > 1950 & group != "control"'`. Columns are compared as in the file: numeric codes unquoted (`code != 2`), text quoted; a renamed level by its new name. A literal of the wrong kind stops the run. A list gives one filter per `y`, matched by position (see [Multi-y](#multi-y)). Also spelled `constraint` |
| `distribution` | str or list | Default `'normal'`. Response distribution, see [Supported distributions](#supported-distributions). One per `y` for multi-y, matched by position, e.g. `'poisson, binomial, normal'` |
| `link` | str or list | Link function, one per `y` for multi-y like `distribution`. `'auto'` (default) is identity for normal, logit for binomial, log for the rest. That is kbstatpy's choice, not R's canonical link, for gamma and inverse Gaussian (see [Supported distributions](#supported-distributions)) |
| `binomial_n` | str, int or list | Default `''` (y is binary). Number of trials n when `y` counts successes out of n: a column name, or a number when n is the same for every row. The model is then binomial or beta-binomial of y out of n, R's `cbind(y, n - y)`, which `formula` may also say; means are proportions, ratios odds ratios, and `Statistics` and the data plots show y/n. A list gives one per `y` (see [Successes out of n](STATISTICAL_NOTES.md#successes-out-of-n-binomial_n-and-beta-binomial-demo-23)) |
| `y_levels` | str or list | Default `''`. The categories of an ordinal `y` (`distribution = 'ordinal'`), lowest first, e.g. `'never, sometimes, often'`. Needed when `y` holds text; numbers are ordered by value without it. Every value of `y` must be listed |
| `offset` | str or list | Default `''`. Term added with its coefficient fixed at 1, as R's `offset()`. For counts over unequal exposures, `'log(duration)'` models the rate per unit of `duration` (see [Rates](STATISTICAL_NOTES.md#rates-counts-over-unequal-exposures-offset)). A list gives one per `y`. An `offset(...)` term in `formula` is read into it |
| `dispersion` | str | Dispersion model for the glmmTMB families. A factor name gives that factor its own dispersion |
| `fit_method` | str | Default `'MPL'`. Label for the estimator named in `Summary.txt`; nothing is passed to the fitting engine |
| `max_iterations` | int | Default `10000`. Optimizer cap for glmmTMB fits. Raise it if a large model reports an iteration limit at the optimum |
| `df_method` | str | Default `'auto'`. Denominator df for the ANOVA and the post-hoc, used for both so they agree. Also `'kenward-roger'`, `'satterthwaite'`, `'asymptotic'`. See [Degrees of freedom](STATISTICAL_NOTES.md#degrees-of-freedom-kenward-roger-and-satterthwaite) |
| `kr_max_obs` | int | Default `5000`. Above this, `df_method='auto'` takes Satterthwaite. A cost threshold, not a statistical one; `0` removes it |
| `test_value` | float | Default `None` (tests against 0). Value the mean is tested against in an intercept-only model, in the units of y; drawn as a dashed line in the data plot. Ignored, with a warning, when `x` or `covariate` is set. With `formula = '(y - 40) ~ 1'` it refers to the shifted outcome |
| `model_comparison` | bool | Default `False`. Report AIC/BIC for a ladder of fixed-effect structures beside the fitted one. With `formula`, your model is refitted beside the ladder and matched to it by likelihood: a rung with the same fit is marked fitted (`same fit` if written differently, e.g. `a + a:b` for `a * b`), and a model equal to none gets its own row. **A report, not a selection**, see [Model structure](STATISTICAL_NOTES.md#model-structure-and-why-kbstatpy-will-not-pick-one-for-you) |
| `random_test` | str or list | Default `''`. Likelihood-ratio test of random terms: does a grouping factor vary beyond what the other terms explain? `'subject:condition'` drops that term and refits; `'a, b'` (or a list) tests each separately; `'a + b'` drops both jointly; `'all'` tests every term on its own. p is boundary-corrected (for one variance, half the naive p, which is reported beside it). lmer by REML, glmmTMB by ML. Writes `RandomTest.csv`. See [Random effects](STATISTICAL_NOTES.md#random-effects-variance-components-tests-and-per-group-estimates) |
| `random_estimates` | str or list | Default `''`. Per-group estimates (conditional modes, BLUPs) of the named random terms, or `'all'`, with conditional SD and a 1 − `alpha` interval. For a term crossing the grouping factor with fixed factors (`subject:condition`), also each subject's own contrasts (fixed contrast + modes) with prediction intervals and a forest plot. Modes are shrunk; an interval excluding 0 is **not** a per-subject test. Writes `RandomEstimates_<term>.csv`, `RandomContrasts_<term>.csv/.png` |
| `replication` | str | Default `''`. Do individual responses replicate? Name the factor whose two levels repeat the same conditions (e.g. `'date'`, two sessions). Each subject's contrast of the first other factor in `x` is formed within each repeat, repeat 1 is plotted against repeat 2, and the Pearson r across subjects is given with its p and stars. Ratios under a log link, differences otherwise. Writes `Replication.png`, `Replication_values.csv`, `Replication_r.csv`. See [Do individual responses replicate?](STATISTICAL_NOTES.md#do-individual-responses-replicate) |
| `remove_outliers_prefit` | bool | Default `False`. Exclude outliers before fitting, by the IQR rule per group |
| `remove_outliers_postfit` | bool | Default `False`. Exclude outliers after fitting, by Pearson residual, then refit. Combines with the prefit rule |
| `posthoc_method` | str | Default `'emm'` (emmeans) |
| `effect_labels` | str | Default `'cohen'`. Verbal effect size labels: `'cohen'` uses Cohen's values as lower thresholds (negligible, small, medium, large); `'centred'` gives seven bins centred on them (very small … very large), the scheme up to 1.48. See [Effect-size labels](STATISTICAL_NOTES.md#effect-size-labels) |
| `alpha` | float | Default `0.05`. Significance level: a p at or above it is `n.s.`, and it sets the plot brackets, the trend lines and the curve thresholds (`curve`). Every confidence interval is at 1 − `alpha` (90 % at 0.10), so an unadjusted CI excludes the null exactly when the test is significant; the `Statistics.csv` columns are named by the level (`mean_CI90_*`) |
| `alpha_stars` | str | Default `'cut'`. What the stars mean when `alpha` is not 0.05: `'cut'` keeps the usual levels (`***` .001, `**` .01, `*` .05) but calls a p at or above `alpha` `n.s.`, and marks a p between .05 and a larger `alpha` with `+`; `'scale'` moves the levels with `alpha` (`*` alpha, `**` alpha/5, `***` alpha/50); `'keep'` uses the usual levels whatever `alpha` is, so a `*` may then not be significant |
| `posthoc_correction` | str | Default `'holm'`. P-value correction within a model: `'bonferroni'`, `'fdr'`, `'tukey'`, … |
| `posthoc_family` | str | Default `'cell'`. What the correction spans: `'cell'` each cell separately, `'pooled'` all cells as one family, `'cross'` within each cell then across. See [What counts as a family](STATISTICAL_NOTES.md#what-counts-as-a-family-posthoc_family) |
| `posthoc_compare` | str | Default `'auto'` (the first x-variable). Which factor(s) get pairwise comparisons, comma-separated; `''` or `'none'` turns them off. Comparisons are per cell, see [Comparing any factor](STATISTICAL_NOTES.md#comparing-any-factor-per-cell-demo-15). `'group | limb'` compares group within each level of limb only, averaged over the other factors, written to `Posthoc_group_by_limb.csv` |
| `posthoc_contrasts` | str | Default `'pairwise'`. Which pairwise contrasts, in which direction: `'pairwise'` earlier minus later level (A − B, as emmeans' `pairs()`), `'revpairwise'` later minus earlier (B − A, e.g. post − pre), `'trt.vs.ctrl'` each level minus a reference level (k − 1 comparisons). One method per run, so a table never holds both directions. The `contrast` column of `Posthoc_<var>.csv` writes each row out |
| `posthoc_reference` | str | Default `''` (the first level). Reference level for `posthoc_contrasts = 'trt.vs.ctrl'`: a level name for every compared factor that has it, or one per factor, `'group = control, time = pre'` |
| `profile_across` | str | Name one ordered factor to profile the factors interacting with it across its levels, see [Level-wise profile analysis](#level-wise-profile-analysis) |
| `ordered` | list / str | Default `''` (off). Categorical variables with ordered levels (dose steps, sets, age bands), in `x` or as categorical covariates. The model is unchanged; the variable's k−1 df are also split into linear, quadratic and cubic trend components plus a joint test beyond, marginal and, when it interacts, per cell. Positions come from numeric labels, otherwise `x_order` is required. Writes `Trend_<variable>.csv`, see [Ordered factors](#ordered-factors-trend-components) |
| `y_correction` | str | Default `'none'`. Correction across the dependent variables of a multi-y run: `'bonferroni'`, `'holm'`, `'FDR'`, `'FDR_correlated'`. See [Family-wise correction](STATISTICAL_NOTES.md#family-wise-correction-across-dependent-variables-demo-13) |
| `split` | str | Default `''` (off). Fit the same model separately for each level of this column, e.g. one model per task; results go to `<out_dir>/<y>/<level>/`. Level order follows `x_order[split]` if given. See [One model per level](#one-model-per-level-split) |
| `split_correction` | str | Default `'none'`. Correct each post-hoc contrast, and each ANOVA term, across the levels of `split`: `'bonferroni'`, `'holm'`, `'FDR'`, `'FDR_correlated'`. Applied to `pCorr`; gives the column `pSplit`, which then drives `significance` and the plot brackets. See [Correction across split levels](STATISTICAL_NOTES.md#correction-across-split-levels) |
| `plot_style` | str | Default `'auto'` (bar for binary outcomes, violin otherwise). Or `'violin'`, `'bar'` |
| `show_group_size` | bool | Default `False`. Annotate each group with its observation count |
| `show_emm_lines` | bool or str | Default `False`. Draw a reference line at each group's marginal mean. `True` is dotted; a line style may be given instead |
| `title` | str | Data-plot title prefix: the title becomes `'<title> (<DV>)'`. Empty (default) shows the variable name alone, `'none'` suppresses the title entirely |
| `title_font` | str or list | Font for plot titles. Empty (default) derives a condensed variant of `font` where one is installed |
| `x_label` | str | Default `'variable_below_levels'`. How the x-axis labels the first factor: also `'variable_equals_level'`, `'levels'`, `'none'` |
| `y_label` | str | Default `'variable_with_units'`. Also `'variable_only'` and `'none'` |
| `data_outliers` | str | Default `'text'`, which annotates the count rather than plotting it, so the axis scales to the rest of the data. Also `'plot'` and `'none'` |
| `diagnostic_sims` | int/str | Default `'auto'`. Simulations behind the DHARMa quantile residuals, which sets their resolution. An integer pins it |
| `y_scale` | str | Default `'linear'`. `'log'` suits panels spanning orders of magnitude and log-link models; it needs strictly positive values and falls back with a warning |
| `figure_display` | str | Default `'show_close'`. Also `'save_only'` and `'show_keep'`. Every mode saves files |
| `color_scheme` | str | Default `'Set1'`. Seaborn/matplotlib palette |
| `color_sat` | float | Default `0.9`. Violin colour saturation, 0 to 1 |
| `color_alpha` | float | Default `0.5`. Violin fill transparency, 0 transparent to 1 opaque |
| `font` | str or list | Default `'Helvetica, DejaVu Sans'`. Font family, or a fallback chain tried in order. See [Fonts](#fonts) |

### Notes on particular options

#### Ordered factors: trend components

A factor whose levels are ordered, such as dose 0 / 1 / 2 / 5 mg, keeps everything a factor gets: post-hoc comparisons, EMMs per level, its panel in the data plot. `ordered` adds the question the order poses, whether the means rise steadily or bend:

```python
options.x       = 'dose, sex'
options.ordered = 'dose'                       # numeric labels: their spacing is used
options.x_order = 'fitness: low, medium, high' # non-numeric labels need their order
```

The k−1 degrees of freedom of the factor are split into orthogonal polynomial contrasts on the EMMs: **linear**, **quadratic** and **cubic**, each a focused 1-df test, and one **joint test beyond the cubic** when there are more than four levels. A focused test can be significant where the omnibus F, spread over all k−1 df, is not. The linear estimate is the change per unit of the labels (per step when the positions are ranks); the higher components are in contrast units and are read by their tests. The model, the ANOVA and the post-hoc comparisons do not change.

When the factor interacts with another categorical predictor, the trend is also reported within each of its levels, since the marginal trend averages over a pattern that may differ between them. A categorical covariate can be ordered too and gets the trend table only, like its other output. A numeric covariate is refused with a pointer to `z^2`, which gives a curve in a variable that has an order already. Results go to `Summary.txt` and `Trend_<variable>.csv`; see [Trend components](STATISTICAL_NOTES.md#trend-components-of-an-ordered-factor).

#### Curved covariates: powers and functions

A linear model is linear in its coefficients, not in its predictors, so a curved relationship needs no other kind of model, only the right columns. A covariate entry, or a fixed-effect term of `formula`, may be an expression in one numeric column:

```python
options.covariate = 'cadence^2'                    # cadence + cadence^2, an inverted U
options.covariate = 'age^3, log(dose)'             # a cubic in age, and the log of dose
options.formula   = 'power ~ sex + cadence^2 + (1 | subject)'
```

| Written | Fitted |
|---|---|
| `z^k`, k = 2, 3, … | The polynomial z + z² + … + zᵏ, the powers built from z centred at its mean (its z-score when `scale_covariates` is on). The lower powers are added because without them the curve's vertex is pinned to z = 0, an arbitrary point of the scale |
| `I(z^2)` | Exactly z², raw, nothing added: R's "as is", for a vertex that really is at zero |
| `log(z)`, `log10`, `log2`, `exp`, `sqrt`, `abs`, `z^0.5`, `1/z` | The transform of the raw values, then scaled like any covariate. Values outside the domain (log of 0) raise and name the column |

Centring changes no fit, no prediction and not the test of the highest power; it makes the lower terms slopes at the mean of z rather than at z = 0, and removes most of their collinearity. Each term is its own column, labelled as written in `Anova.csv` and `Summary.txt`; `Summary.txt` lists how each was built and, for a formula, both the formula as written and the one passed to R. See [Polynomial covariates](STATISTICAL_NOTES.md#polynomial-covariates-centring-and-lower-order-terms).

**In a formula, `^` here departs from R**, and kbstatpy warns when it reads one as a power. R reads `z^2` as z crossed with itself, which is z: the square silently disappears. Since that reading is a no-op, nothing meaningful is lost; `(a + b)^2`, the crossing that means something, keeps its R meaning. A formula copied from kbstatpy into R must use the version `Summary.txt` reports as passed to R. A power inside an interaction (`group * z^2`) and R's `poly()` are refused with a message; powers apply to covariates only, since a factor's levels already allow any pattern of means.

Options whose behaviour needs more than a line. The statistical ones are in [STATISTICAL_NOTES.md](STATISTICAL_NOTES.md), linked from the table above.

#### Fonts

`font` takes a family or a comma-separated fallback chain, tried in order. The default resolves to **Helvetica**: the real font on macOS and Windows, and the bundled **TeX Gyre Heros** clone on Linux and Colab, so plots look the same everywhere without installing anything. kbstatpy also bundles **Latin Modern Sans** (the LaTeX look) and **TeX Gyre Termes** (a Times clone), registered on import and available under the GUST Font License (see `kbstatpy/fonts/`).

A request for Helvetica, Arial or Times falls back to the bundled clone where the real font is absent, rather than dropping to the visibly different DejaVu Sans. Family names match case-insensitively, and `'Sans'`/`'Modern'` and `'Times'` are accepted as aliases. A missing family never warns; `''` and `'auto'` use matplotlib's own default.

`title_font` sets the title face separately. Left empty it derives a condensed variant of the body font where one is installed, e.g. `'Arial'` → `'Arial Narrow'`.

To make a hand-built matplotlib figure match kbstatpy's plots, call the public `Kbstat.apply_font()` before building it, then use `fontweight='bold'` on the labels and ticks that should match.

#### Reference lines at the marginal means

`show_emm_lines` draws a horizontal line across the panel at each group's estimated marginal mean, in that group's colour, so levels can be read off against the other groups' distributions instead of comparing dot heights by eye. `True` uses a dotted line, which recedes furthest behind the violins and brackets so it cannot be mistaken for plotted data; passing a style (`'-'`, `'--'`, `':'`, `'-.'`, or the matplotlib names) overrides that, with solid reading calmest at the cost of looking more like content. Each panel uses its own EMMs, falling back to the median where none is available.

#### Logarithmic y-axis

`y_scale = 'log'` helps where the panels of one figure span orders of magnitude, since a shared linear axis flattens the small-valued panels into slivers, and for gamma or log-link models, where a constant ratio becomes a constant distance. Significance brackets and the axis padding are computed in log space so their spacing stays even, and the axis label gains a `(log scale)` note because the ticks show untransformed values. Diagnostic and correlation figures are never rescaled.

#### Diagnostic simulation count

`diagnostic_sims` sets the resolution of the DHARMa quantile residuals: a quantile residual can only take the values `k/n_sim`, so the most extreme value expressible is `qnorm(1/n_sim)` and anything beyond it is capped. Too few simulations show up as horizontal rows of points at the ends of the Q-Q plot and inflate the capped count. `'auto'` asks for twice the number of observations, bounded and then held under a memory budget, since DHARMa keeps an observations × simulations matrix. These simulations serve the diagnostic figures only; no estimate, statistic or p-value comes from them.

#### Outliers in the data plot

`data_outliers` governs only the display; exclusion is `remove_outliers_prefit` and `remove_outliers_postfit`. The default `'text'` omits the points and annotates the count and percentage under each panel, so the y-axis scales to the remaining data instead of being squashed by an extreme value. `'plot'` draws each one as a red X. (Renamed from `show_outliers`, which still works with a deprecation warning.)

#### Figures in notebooks

`figure_display` pauses only on interactive GUI backends. In a script, `'show_keep'` leaves the windows open at the end and the script finishes once you close them. In a notebook, `'show_close'` and `'show_keep'` both render inline once and `'save_only'` suppresses the inline display. Every mode writes the files.

#### On/off options

`remove_outliers_prefit`, `remove_outliers_postfit`, `show_group_size`, `show_emm_lines`, `model_comparison` and `save_script` accept `True`/`False` and also the strings `'true'`/`'false'`, `'on'`/`'off'`, `'yes'`/`'no'` and `'none'` (= off), so scripts ported from MATLAB work unchanged. An unrecognised value raises rather than being read as truthy.

### Supported distributions

| `distribution` | R family | Typical use |
|---|---|---|
| `'normal'` | `gaussian` | Continuous, symmetric outcomes → LMM |
| `'gamma'` | `Gamma` | Positive, right-skewed outcomes (reaction times, distances). Uses a **log** link, not R's canonical inverse (see below) |
| `'binomial'` | `binomial` | Binary 0/1 outcomes, or k successes out of n trials with `binomial_n` (steps of ten walked, attempts that succeeded). `Summary.txt` reports the Pearson dispersion and suggests `'beta_binomial'` when it is well above 1 |
| `'beta_binomial'` | `betabinomial` | Successes out of n trials that vary more than the binomial allows (needs `binomial_n`), Var = n p (1 − p) (1 + (n − 1)/(φ + 1)). `Summary.txt` reports φ; a large φ means binomial would do. `'betabinomial'` is a synonym |
| `'poisson'` | `poisson` | Count data |
| `'negative_binomial'` | `nbinom2` | Counts whose variance exceeds the mean (overdispersion), Var = μ + μ²/θ. `Summary.txt` reports the estimated θ; a large θ means Poisson would do |
| `'inverse_gaussian'` | `inverse.gaussian` | Positive, heavy right tail. Uses a **log** link, not R's canonical `1/mu^2` (see below) |
| `'ordinal'` | — (`ordinal::clmm` / `clm`) | Ordered categories: ratings, pain or effort scales, "never / sometimes / often". Cumulative logit model with proportional odds; text categories need `y_levels`. Writes `Probabilities.csv` and `Proportions.png` (see [Ordered categories](STATISTICAL_NOTES.md#ordered-categories-the-ordinal-model-demo-24)) |
| `'tweedie'` | `tweedie` | Positive continuous, variance between Poisson and gamma. The others fix the variance power at 0, 1, 2 and 3; tweedie estimates it, and `Summary.txt` reports the estimate |

**The link `'auto'` chooses is kbstatpy's recommendation, not R's canonical one.** They coincide for every family but gamma and inverse Gaussian. R's `Gamma()` defaults to the inverse link, which applied practice abandoned: `beta` then acts on 1/mu, so a *positive* coefficient means a *smaller* mean and every gamma coefficient reads backwards; `mu = 1/(X beta)` requires the linear predictor to stay positive, where `exp(X beta)` never can; and every other positive-outcome family here uses a log, so switching `distribution` between `'gamma'` and `'tweedie'` used to change the mean model rather than only the variance function, leaving the two uncomparable by AIC. Set `link = 'inverse'` to get the canonical link back. `inverse_gaussian` gets a log for the same reasons, its canonical `1/mu^2` being harder still to read.

**A caveat specific to `inverse_gaussian`:** glmmTMB accepts `link = '1/mu^2'` and then fits a **log** link anyway, while `family(m)$link` keeps echoing `1/mu^2`. Verified on a model with a continuous covariate by reconstructing the linear predictor from the fitted values: with `'1/mu^2'` requested, η equals log(μ), and the fit is identical to the log fit in coefficients and log-likelihood. (A factor-only design cannot show this: it saturates the fixed-effect means, so every link gives the same fitted values.) This is not a display-only bug — the numbers themselves are the log fit's. Checked against glmmTMB 1.1.14. kbstatpy therefore reports the link actually used, and warns if you ask for `1/mu^2`. So the default change costs nothing for existing inverse Gaussian models: they were already being fitted on a log link, whatever the summary claimed. `'inverse'` and `'identity'` *are* honoured.

When `distribution = 'normal'` a linear mixed model (LMM) is fitted via `lmer`, and `'ordinal'` a cumulative link mixed model via `ordinal::clmm`. All other distributions produce a GLMM via `glmmTMB`. (Earlier versions used `lme4::glmer`, but it returns mis-scaled standard errors for the continuous dispersion families — Gamma and inverse Gaussian — so `glmmTMB`, which estimates the dispersion explicitly, is used instead. See `STATISTICAL_NOTES.md`.)

---

## Multi-y

Set `options.y` to a list (or comma-separated string) to run the full pipeline independently for each dependent variable:

```python
options.y       = 'Sepal.Length, Sepal.Width, Petal.Length, Petal.Width'
options.y_units = 'cm'   # single entry expands to all variables
```

`distribution`, `link`, `constraints`, `offset`, `binomial_n` and `y_transform` also take one entry per dependent variable, matched by position like `y_units`, so outcomes of different types can share one run. A single value applies to all of them, an empty entry means the default, and any other number of entries is an error. `distribution`, `link` and `binomial_n` accept a comma-separated string; `constraints`, `offset` and `y_transform` need a list, since they can themselves contain a comma:

```python
options.y            = 'Nb_errors, Stable, Sway'
options.distribution = 'poisson, binomial, normal'
options.constraints  = ['duration > 59', '', '']   # the count on full-length trials only
options.offset       = ['log(duration)', '', '']    # or keep all trials and model the rate
```

Per-y constraints cannot be combined with `correlation`, which uses one set of rows for all variables.

Results are saved into per-variable subdirectories under `out_dir`. A shared correlation analysis (if `options.correlation` is set) runs once after all models have been fitted.

To correct for multiple comparisons across these dependent variables, set `options.y_correction` (`'bonferroni'`, `'holm'`, `'FDR'`, or `'FDR_correlated'`). Each model term is treated as its own family — e.g. the `Role` p-values across all DVs are adjusted together, the `Age` p-values separately, and so on — and the raw and adjusted p-values are written to `MultipleComparisons.csv` in `out_dir`. This corrects across dependent variables. When the family is instead the same test repeated on separate subsets of the data (e.g. one model per task), use `split` with `split_correction`, below.

### One model per level: `split`

When each level of a column is its own set of observations, for example the trials of different tasks, and the same model should be fitted to each, set `options.split` to that column. kbstatpy then runs the whole analysis once per level, on that level's rows only, and writes each to `<out_dir>/<y>/<level>/`:

```python
options.y      = 'rom'
options.x      = 'session'
options.id     = 'subject/session'
options.split  = 'task'           # one model per task
options.split_correction   = 'FDR'   # each contrast corrected across the tasks
options.posthoc_correction = 'none'  # correct across the tasks only
```

With `split_correction` set, the same post-hoc contrast in every level (same compared levels, same conditioning cell) forms one family and is adjusted together, and so is every ANOVA term. The adjusted value is the column `pSplit` of each `Posthoc_<factor>.csv`; the `significance` column and the brackets of the data plots follow it, so a contrast that is significant in one task alone but not after the correction gets no bracket. All values are also collected in `<out_dir>/<y>/SplitCorrection.csv`. The correction is applied to `pCorr`, i.e. after the within-model `posthoc_correction`; with `posthoc_correction = 'none'` it corrects across the levels only. See [Correction across split levels](STATISTICAL_NOTES.md#correction-across-split-levels).

---

## Data transformation

Set `options.y_transform` to an expression using `y` as the placeholder:

```python
options.y_transform = 'log(y)'   # log-transform before fitting
```

The inverse is derived automatically via `sympy`. Estimated marginal means, confidence intervals, and pairwise differences in the post-hoc table are all back-transformed to the original scale.

---

## Correlation analysis

Set `options.correlation` to a list of numeric variable names:

```python
options.correlation = 'hp, wt'   # variables must be numeric
```

This produces:
- **`Correlation.png/.pdf`** — scatter plot grid (one panel per unique pair) with regression line and r/p annotation
- **`CorrelationTable.png/.pdf`** — colour-coded lower-triangle table (red = positive, blue = negative; significant pairs coloured, non-significant shown as `n.s.`)
- **`Correlation.csv`** — full pairwise table: r with its 95 % CI, n, df, p, `p_adj`, significance stars (from `p_adj`) and Cohen's r label
- **`CorrelationSummary.txt`** — what was computed: rows used, the correction and its family size, and the caveats below

**Multiple testing.** p is corrected across the reported pairs, Holm by default (`correlation_correction = 'fdr'` or `'none'`). Ten variables are 45 pairs; above about 50 the summary suggests `correlation_target`, which correlates only the named variables with the others.

**Repeated measures.** When `options.id` is set, the rows are taken as repeated measurements of the units it names, and the correlation becomes the **repeated-measures correlation** (rmcorr, Bakdash & Marusich 2017; the values agree with R's `rmcorr` package). Both variables are residualised on one intercept per person, so only within-person covariation counts, and df = N − persons − 1 rather than N − 2. Rows that are repeated measurements correlated as if they were independent people mix between- and within-person association and inflate significance; this is what `id` prevents. There is no separate switch: `id` is what says the rows repeat.

```python
options.correlation         = 'knee_flexion, stride_length, KCF, HCF'
options.id                  = 'subject/measurement'  # cycles in measurements in subjects
options.correlation_target  = 'KCF, HCF'         # only these against the rest
options.correlation_control = 'speed'            # partialled out; categorical is fine
```

- `r` is the main result, the common within-person slope as a correlation. `r_between` (on person means, n = number of persons) is reported beside it with its own p: the two can differ in size and even in sign.
- A **nested id** (`'subject/measurement'`, the same syntax as for models) gives one r per level, each with its own df: between subjects on subject means; within subject on measurement means with subject intercepts (`r`, the main result); within measurement on the rows with measurement intercepts (`r_within_measurement`; the column is named after the id's inner level). A **measurement** is one continuous recording of one subject in one combination of the experimental factors (e.g. subject × condition × speed), with several cycles in it, and has one value per recording in its column. ("Trial" is kept for a repetition of the same condition on the same subject: trial 1, 2, 3 within a cell.) The within-measurement p is optimistic, since consecutive cycles are autocorrelated, and the summary says so.
- With a **single-level id** on rows that are repeated cycles of the same condition, kbstatpy cannot tell; the summary states the rows and persons used and suggests a nested id. If `options.x` is set and rows repeat within person × x cells, it warns.
- If every id has one row, there is nothing within persons and plain Pearson is used.
- Partial correlations are off in this mode (`correlation_partial = True` turns them on); Spearman is not available, and the error names the mixed model to fit instead.
- The scatter plot gives each person a colour and draws the rmcorr model: parallel lines with the common slope. rmcorr assumes that one slope fits everyone; for individual slopes or a non-normal outcome fit the mixed model `y ~ x + controls + (1 + x | id)`, which the summary names.

See [Repeated-measures correlation](STATISTICAL_NOTES.md#repeated-measures-correlation) and Demo 25.

When three or more variables are correlated (and `id` is not set, or `correlation_partial = True`), partial correlations are also produced (residuals after regressing out all other variables):
- **`PartialCorrelation.png/.pdf`** — scatter grid of residuals
- **`PartialCorrelationTable.png/.pdf`** — colour-coded lower-triangle table for partial r
- **`PartialCorrelation.csv`** — partial r, p, significance, and Cohen's r label

VIF is computed for every model with two or more numeric covariates, independently of this analysis (see below).

---

## Residual spread ratio

The **Residuals vs Fitted** panel carries a `spread ratio`: mean |residual| in the top third of fitted values divided by the same in the bottom third. It puts a number on the fan that the panel is there to show, so two fits can be compared without flipping between figures.

Near 1 is constant spread. Rising well above it is heteroscedasticity, the residuals widening as the fitted values grow. It is reported in `Summary.txt` as well as on the panel.

**It is descriptive, not a test.** There is no null distribution behind it, so it carries no p-value and is never starred. A formal check would be a Breusch-Pagan or White test, neither of which transfers cleanly to a mixed model.

**It compares fits of the same family, not one family against another.** The ratio is computed on whichever residuals the panel draws. For a gaussian fit those are the response residuals, so it measures the raw fan. For a GLMM they are deviance or Pearson residuals, already divided by the standard deviation the model assumes, so it measures the fan *left over* once the variance function has done its work. A tweedie fit reporting a ratio near 1 has accounted for its heteroscedasticity; it does not mean the raw data were homoscedastic.

It is omitted when there are too few observations for the tertiles to mean anything, when the fitted values barely vary, or when the bottom third has no spread to divide by.

---

## Variance Inflation Factor (VIF)

VIF is computed for every fit with two or more numeric covariates. In practice that means `options.covariate`: `options.x` is cast to factors before fitting, so a numeric variable placed there is a grouping factor with one level per distinct value, not a continuous predictor with a variance to inflate. It needs no `correlation` analysis and no numeric variable in `x`: up to version 1.23.2 it lived inside the correlation analysis and so went unreported unless that was separately requested, which is how a model with severely collinear covariates could come out looking healthy.

A predictor nearly determined by the others cannot be estimated precisely. The coefficients stay unbiased and the fit is unaffected, but the standard error of such a term is inflated by about √VIF, so its own p-value should not be read as an effect. Terms that are not collinear keep their precision. A correlation matrix will not reveal this: a variable can be nearly determined by two others while correlating only moderately with each.

```
VIF < 5    → OK
VIF 5–10   → concerning
VIF > 10   → severe
```

These are the conventional rules of thumb, not tests, and they have no distributional basis. What matters is whether the resulting standard error is too wide for the question, so a high VIF on a nuisance covariate is far less troubling than one on the term under test.

**Read the VIF together with the sample size.** For an ordinary least-squares fit the standard error is exactly

```
SE(β̂ⱼ) = (σ / sⱼ) · √( VIF / (n − 1) )
```

so collinearity and sample size enter it together: a large VIF matters less when there is plenty of data and more when there is not. The reported table therefore carries `n` beside the VIF, and next to it the number of **independent** units, which is the count that actually carries the information. A predictor that is constant within each subject is estimated from the subjects however many rows there are, and reporting the row count alone would overstate the evidence, easily by an order of magnitude:

```
  variable               VIF   SE x      n  indep.  verdict     varies
  Weight                31.9   5.7x    578      25  severe      between Subject
  BMI                   17.7   4.2x    578      25  severe      between Subject
  Avg_walking_speed      9.8   3.1x    578     578  concerning  within Subject
  Step_Width             1.1   1.1x    578     578  OK          within Subject
```

Every predictor is listed, in `Summary.txt` and in **`VIF.csv`** beside the model's other tables, worst first — a value below the flag is information too, and the table's absence would otherwise be ambiguous. The diagnostics figure, which has no room for a table, names only the flagged terms and the worst of them. A term at 10 or above also raises a warning.

---

## Level-wise profile analysis

When one factor is an **ordered series of levels** — spinal segments, joints along
a limb, dose steps, time points — the question is often not "is there an effect at
some level?" but "how does another factor's effect change *across* the ordered
levels?" The pattern across levels is itself the finding. Set `options.profile_across`
to that ordered factor:

```python
options.x            = 'supp, dose'
options.interaction  = 'supp, dose'          # B must interact with the profiled factor
options.x_order      = 'dose: low, medium, high'   # fixes the level order for the trend
options.profile_across = 'dose'
```

On top of the usual analyses, kbstatpy then profiles the factor(s) that interact
with B (here `supp`) across B's ordered levels, in two layers:

- **Layer 1 — per level.** Each interacting factor's pairwise contrast computed
  *within* every level of B (the level-by-level profile), with per-level estimate,
  CI, and p — marginal over any further factors.
- **Layer 2 — trend.** The interaction as a focused **1-df linear trend** across
  B's ordered positions (an emmeans polynomial interaction contrast on the fitted
  model), reported alongside the factor-omnibus `A:B` already in the ANOVA. Leading
  with the trend follows the principle that *a focused trend beats a diffuse
  omnibus*.

Level order is taken from `x_order[B]` if set, else B's existing order. Positions
are the level labels' numeric values when they all parse as numbers — so genuinely
unequal spacing (e.g. dose `1, 2, 10`) is honoured — otherwise equal-spaced ranks.
The trend's estimate is the per-unit slope of the profiled contrast across B, and
its test reduces exactly to the equal-spaced polynomial trend when spacing is equal.
The analysis is meaningful only when B
interacts with the profiled factor (otherwise the profile is flat by construction)
and has ≥3 ordered levels (with 2, the "trend" is just the single contrast); both
cases warn. This produces:

- **`LevelProfile.pdf/.png`** — the profile plot: response EMMs across B, one line
  per level of the profiled factor, with 95 % CI error bars.
- **`LevelProfile_Trend.csv`** — the linear-trend and factor-omnibus tests, plus
  **`LevelProfile_Profile_<factor>.csv`** per interacting factor (the per-level contrasts);
  with `table_out = 'xlsx'` one workbook `LevelProfile.xlsx` with these as sheets.

See `demos/scripts/demo_16_profile.py` for a worked example (the OJ-vs-VC advantage
in `ToothGrowth` attenuating monotonically across dose).

---

## Curve analysis (SPM1D)

Many outcomes are curves: a joint angle over the gait cycle, a force over stance, a temperature over the year. `options.curve` analyses the whole curve instead of a summary number such as its peak. The model you set up with `x`, `id`, `slope`, `covariate` and `interaction` is fitted at every point; each model term gets an F curve and each pairwise comparison a t curve. One threshold per curve, from random field theory, keeps the chance of a false positive anywhere on it at `alpha`. A stretch above the threshold is a **cluster**, reported with its start and end, its peak and its p. This is the method of SPM1D (Pataky 2016), and for the designs SPM1D covers kbstatpy reproduces its numbers; with kbstatpy's mixed models, repeated trials per subject, unbalanced designs and random slopes work as well.

```python
options.curve = 'Time'                     # long data: the column of curve points
options.curve = 'KA_0 : KA_100'            # wide data: a range of columns, first : last
options.curve = 'Phase = (KA_0 : KA_100)'  # the same, naming the column it creates
```

- **Wide data**: one row per curve, one column per point. The range is taken in file order; the values go into `y` (`'value'` if `y` is empty). The points are the numbers the column names end with (`KA_0 … KA_100`), or 0 to 100 % spread evenly when the names hold none.
- **Long data**: one row per curve and point. Each curve must have every point once. Repeated trials need no trial column: the k-th row of a subject and condition at a point belongs to its k-th curve, so keep the rows of a trial in a consistent order.
- The points must be **equally spaced** (resample to a common grid first), and `y` complete.
- **Post-hoc**: the pairs of the compared factor, within each cell of the other factors, as in the ordinary post-hoc; each is a two-sided t curve, tested at the Šidák level of `alpha` over all comparison curves.
- **Output**: `Summary.txt` (smoothness, thresholds, clusters per term and comparison), `Curve_Clusters.csv`, `Curve_Points.csv`, `Curve_Means.csv` (sheets of one `Curve.xlsx` with `table_out = 'xlsx'`), `CurveSPM` (the statistic curves with thresholds and clusters) and `CurveMeans` (estimated mean curves with bands at 1 − `alpha`, 95 % by default, the clusters of each comparison marked under them).
- **Not yet**: non-normal distributions (random field theory needs Gaussian residual curves), `y_transform`, `split`, outlier removal and explicit `formula`s stop with a message.

See [Curves: SPM1D](STATISTICAL_NOTES.md#curves-spm1d-demo-21) for the method and Demo 21 for an example.

---

## Output files

All files are written into a per-variable subdirectory of `out_dir` (named after the dependent variable). Tables are `.csv` by default, `.xlsx` with `table_out = 'xlsx'` (or both); the names below are the csv ones. A table with several sheets (`LevelProfile`, `Curve`) gives one `<table>_<sheet>.csv` per sheet:

| File | Contents |
|---|---|
| `Anova.csv` | Type III ANOVA table with F, df, p, partial η² with its 95 % CI (`etaSqp_CI95_*`), effect size label. For an intercept-only model, one row: the test of the mean (F = t²) with its Cohen's d |
| `Posthoc.csv` | Pairwise EMM comparisons: response-scale means and CIs, difference with its 95% CI (`diffCI`; a ratio with `ratioCI` under a log or logit link), t/z, p (raw + corrected), SMD (Cohen's d against the total SD of y), effect size label |
| `Posthoc_interaction.csv` | Interaction contrasts (differences of differences) of every two-way interaction of factors: for each pair of levels of A and of B, (A₁ − A₂ at B₂) − (A₁ − A₂ at B₁), written out in the `contrast` column, so a positive `diff` is an increase from B₁ to B₂; with SE, df, 95 % CI, t, p and `pCorr`, as `emmeans::contrast(interaction = c("pairwise", "revpairwise"))`. In a 2 × 2 design the one contrast is the interaction's test, with the CI of the interaction effect |
| `Statistics.csv` | Descriptive statistics per group: N, raw mean with its 95% CI (`mean_CI95_*`), SD, SE, median, IQR, and the EMM with its model-based 95% CI (`emm_CI95_*`). With another `alpha`, the CIs are at 1 − `alpha` and the columns named accordingly (`mean_CI90_*`) |
| `Data.csv` | Copy of the input data as loaded and filtered. With `scale_covariates` on, each scaled covariate appears beside its original as `<name>_scaled` |
| `Summary.txt` | Human-readable summary: formula, fit stats, ANOVA, post-hoc, and explanatory notes. Its MODEL INFORMATION says where the result came from: kbstatpy version and release date, R and package versions, when it ran, the script, the input file's name with its change date, and the rows `constraints` excluded. For every mixed model also the variance components (on the link scale for a GLMM) and, where the random part is intercepts only and there is a residual to compare with, the ICC, named ICC(1,1), ICC(2,1) or ICC(3,1) to fit the model ([ICC forms](STATISTICAL_NOTES.md#intercept-only-models-the-mean-and-the-icc)) |
| `DataPlots.pdf/.png/.html` | Data plots with model 95 % CI bar, EMM marker, and significance brackets. Style depends on `plot_style`: violin + jitter scatter (default for continuous outcomes), or observed mean/proportion bars (default for binary outcomes). `show_emm_lines` extends each group's EMM across the panel as a reference line, and `show_group_size` labels each group with its observation count. The `.html` version is interactive: hover over any data point to see its observation index, group, and value; hover over an EMM dot to see the marginal mean. A single plot shows at most three factors (x-axis, column facets, row facets); with a 4th (or further) fixed-effect factor the plot is split into one file per level-combination of the extra factor(s), named `DataPlots_<level>` (e.g. `DataPlots_male`, `DataPlots_female`) |
| `Diagnostics.pdf/.png/.html` | Six model diagnostic plots: histogram of residuals, Q-Q plot, residuals vs. fitted, lagged residuals, fitted vs. response, and either a random-effects Q-Q plot (for models with a random effect) or a Scale-Location plot (for plain linear models). The distribution panels (histogram, Q-Q) use DHARMa quantile residuals (normal-scaled; ~N(0,1) under a correct model for any family, so they are valid normality checks even for non-Gaussian GLMMs, with a deviance/Pearson fallback if DHARMa is unavailable); the structure panels (residuals vs. fitted, lagged, scale-location) use deviance residuals, which avoid the quantile residuals' boundary capping and suit structure/autocorrelation/homoscedasticity checks. The `.html` version is interactive with hover tooltips on all scatter panels. Inspect after every run — visual diagnostics are more reliable than formal tests (Shapiro–Wilk, Levene, Durbin–Watson) because formal tests have too little power at small n and flag trivial deviations at large n. See [STATISTICAL_NOTES.md](STATISTICAL_NOTES.md#diagnostic-plots) for panel-by-panel interpretation |
| `<script>.py` / `analysis.py` | The code that created the options (`save_script`), in `out_dir` itself: the script under its own name, or the notebook cell as `analysis.py` with the run call appended, so the folder can be rerun |
| `RandomEffects.csv` | Every mixed model: variance and SD of each random term, and the residual where the family has one on the link scale (normal: σ²; gamma with log link: the variance of log y, trigamma(1/σ²); binomial: the latent π²/3). Log link: `SD_percent` = 100 (exp(SD) − 1). `share` of the total where a residual exists |
| `RandomTest.csv` | `random_test`: per test the terms dropped, df, both log-likelihoods, LR, naive p, boundary-corrected p, the dropped variance and its share |
| `RandomEstimates_<term>.csv` | `random_estimates`: each level's conditional mode with conditional SD and interval (log link: also as a ratio) |
| `RandomContrasts_<term>.csv/.png` | `random_estimates`, for a term like `subject:condition`: each subject's own contrasts of the fixed factor (by any factor it interacts with), split into fixed and random part, with prediction-error SE and interval, and a forest plot. Under a log link the contrast is labelled `a / b`: `estimate`, `fixed`, `random`, `SE` and the `CI_` columns are on the log scale, the `ratio` columns are the ratios plotted |
| `Replication.pdf/.png`, `Replication_values.csv`, `Replication_r.csv` | `replication`: each subject's contrast in the first repeat against the second, one panel per contrast and level of the other factors, with r, p and stars per panel |
| `Correlation.pdf/.png` | Scatter plot grid for `options.correlation` variables |
| `CorrelationTable.pdf/.png` | Colour-coded lower-triangle correlation table; `n.s.` on non-significant pairs |
| `Correlation.csv` | Pairwise r with 95 % CI, n, df, p, `p_adj`, significance, Cohen's r label; with `id` also `r_between` and, for a nested id, `r_within_<level>`, each with n, df, p and `p_adj` |
| `CorrelationSummary.txt` | What the correlation analysis computed: rows and persons used, the levels, the correction and its family size, caveats |
| `PartialCorrelation.pdf/.png` | Scatter grid of residual-based partial correlations (3+ variables only) |
| `PartialCorrelationTable.pdf/.png` | Colour-coded lower-triangle table for partial correlations |
| `PartialCorrelation.csv` | Partial r, p, significance, and Cohen's r label |
| `VIF.csv` | Variance Inflation Factors for the numeric predictors, with the sample size and the number of independent units beside each |
| `Trend_<variable>.csv` | Trend components of an `ordered` variable: cell (`all`, or the level of an interacting factor), component, estimate, SE, CI, df, t/z or F, p |
| `LevelProfile.pdf/.png` | Profile plot for `profile_across`: response EMMs across the ordered factor, one line per level of the profiled factor, with 95 % CI error bars |
| `LevelProfile_<sheet>.csv` | Level-wise profile tables (when `profile_across` is set): `LevelProfile_Trend.csv` (linear-trend + factor-omnibus interaction tests) and `LevelProfile_Profile_<factor>.csv` of per-level contrasts per interacting factor |
| `MultipleComparisons.csv` | Across-y multiple-comparison correction (when `y_correction` is set and `y` has >1 component): per term, the raw and adjusted p-values for every dependent variable |
| `Curve_<sheet>.csv` | Curve analysis (`curve`): `Curve_Clusters.csv` (every cluster of every term and comparison: from, to, peak, threshold, p, which level is higher), `Curve_Points.csv` (the F or t of every test at every point), `Curve_Means.csv` (estimated means with their CI at 1 − `alpha` at every point) |
| `CurveSPM.pdf/.png` | Curve analysis: the F curve of each term and the t curve of each comparison, with the threshold dashed and the clusters shaded |
| `CurveMeans.pdf/.png` | Curve analysis: estimated mean curves with bands at 1 − `alpha` (95 % by default), one panel per cell of the other factors, the clusters of each comparison as bars below |
| `SplitCorrection.csv` | Across-level correction (when `split_correction` is set): per dependent variable, every post-hoc contrast and ANOVA term in every level of `split`, with `p`, `pCorr` and `pSplit`. Written to `<out_dir>/<y>/` |

The effect size labels use Cohen's small, medium and large values as lower thresholds (`negligible`, `small`, `medium`, `large`); `effect_labels = 'centred'` gives the seven bins centred on them that kbstatpy used up to 1.48. `Summary.txt` lists the ranges for the measures it uses; both tables are in [Effect-size labels](STATISTICAL_NOTES.md#effect-size-labels).

`Anova.csv`, `Posthoc.csv`, `Statistics.csv`, `Data.csv`, `Summary.txt`, `DataPlots`, and `Diagnostics` are written into a per-variable subdirectory of `out_dir` (named after the dependent variable), for single- and multi-y runs alike; with `split`, into one further subdirectory per level (`<out_dir>/<y>/<level>/`). Shared outputs that span all dependent variables — correlation results and `MultipleComparisons.csv` — are written to `out_dir` directly.

---

## Demo scripts

Twenty-eight worked examples are included in the `demos/` folder; each demo's script
docstring and notebook intro cell explain its dataset and statistical content.
Run any demo with:

```bash
cd kbstatpy
python3 demos/scripts/demo_01_unpaired.py
```

| Script | Dataset | Description |
|---|---|---|
| `demo_00_intercept_only.py` | `sleepstudy.csv` | Intercept-only models: `Reaction ~ 1` (one-sample t-test against `test_value` = 250 ms) vs `Reaction ~ 1 + (1 \| Subject)` on the two baseline days. Same mean, but t(35) becomes t(17): pseudo-replication. The ICC is the test-retest reliability |
| `demo_01_unpaired.py` | `sleep.csv` | Unpaired t-test equivalent — two independent groups, plain LM |
| `demo_02_paired.py` | `sleep.csv` | Paired t-test equivalent — same data with random intercept per subject |
| `demo_03_twoway.py` | `toothgrowth.csv` | Two-way ANOVA equivalent — two between-subject factors |
| `demo_04_lmm.py` | `ergostool.csv` | LMM with random intercepts — one within-subject factor (one-way RM-ANOVA equivalent) |
| `demo_05_correlation.py` | `longley.csv` | Standalone correlation analysis — no model fitted; `constraints` restricts to post-war years (numeric filter) |
| `demo_06_lmm_slopes.py` | `sleepstudy.csv` | LMM with random intercepts and random slopes |
| `demo_07_lmm_transform.py` | `sleepstudy.csv` | LMM with log-transform; EMMs and CIs back-transformed to original scale |
| `demo_08_glmm_gamma.py` | `oats.csv` | GLMM with gamma distribution and log link |
| `demo_09_lmm_partial_interaction.py` | `npk.csv` | LMM with three factors and a partial interaction |
| `demo_10_outliers.py` | `stackloss.csv` | Outlier removal: same LM run twice (default vs. pre-fit IQR + post-fit residual removal) to show the effect on fit quality and estimates |
| `demo_11_glmm_binomial.py` | `bacteria.csv` | GLMM with binomial distribution and logit link — binary outcome (bacteria present/absent) with repeated measures per child |
| `demo_12_multi_y.py` | `iris.csv` | Multiple dependent variables + pairwise correlation analysis; `constraints` excludes setosa (categorical filter) |
| `demo_13_family_correction.py` | `mtcars.csv` | Family-wise correction across multiple dependent variables (`y_correction`) — six outcomes vs transmission, FDR-adjusted as one family per term |
| `demo_14_lm_vif.py` | `mtcars.csv` | LM with mixed numeric/categorical predictors and automatic VIF |
| `demo_15_posthoc_compare.py` | `toothgrowth.csv` | Compare several factors with `posthoc_compare` — one per-cell comparison plot + post-hoc table per factor, each plotted as if it were first |
| `demo_16_profile.py` | `toothgrowth.csv` | Level-wise profile analysis with `profile_across` — how the supp effect changes across the ordered dose levels: per-level contrast (Layer 1) + focused linear-trend interaction (Layer 2) |
| `demo_17_dispersion.py` | `toothgrowth.csv` | Per-group dispersion with `dispersion` (glmmTMB `dispformula`) — a Gamma model fitted with constant vs by-dose dispersion; the by-dose fit lowers AIC when groups differ in relative scatter |
| `demo_18_plot_annotations.py` | `toothgrowth.csv` | Plot annotations that leave the model untouched: `show_emm_lines` extends each group's EMM across its panel (and picks the line style), `show_group_size` labels each group with its observation count |
| `demo_19_wide2long.py` | `pbg_wide.csv` | Wide data with two within-subject factors: `wide2long = 'Treatment = (Placebo, MDL); dose = (6.25, …, 200)'` reshapes one row per rabbit with twelve treatment × dose columns into long data, fitted as a gamma GLMM <code>deltaBP ~ Treatment * dose + (1&#124;Rabbit) + (1&#124;Rabbit:dose)</code>, the per-dose comparisons corrected as one family (`posthoc_family = 'pooled'`) |
| `demo_20_several_files.py` | `sleepstudy_subjects/` | Several input files: `in_file` names a folder of 18 files, one per subject, stacked with each row's source in the column `file`; `file_vars = 'subject_{Subject}'` reads the subject from the file names. Same results as demo 6, which reads the data from one file |
| `demo_21_curves.py` | `canadian_weather.csv` | Curves: `curve = 'Day = (day_1 : day_365)'` fits <code>Temperature ~ Region</code> at every day of the year for 35 weather stations, with one random-field threshold for each F and t curve (SPM1D) |
| `demo_22_model_comparison.py` | `toothgrowth.csv`, `npk.csv` | Comparing model structures with `model_comparison`: AIC/BIC of additive, all two-way and full factorial beside the fitted model, reported, never chosen; formulas matched by likelihood (`supp + supp:dose` = `supp * dose`, "same fit"), a partial interaction as its own row |
| `demo_23_beta_binomial.py` | `cbpp.csv` | Successes out of n trials with `binomial_n`: new cases out of herd size, fitted as binomial and as beta-binomial; the binomial's Pearson dispersion points to the beta-binomial, which is better by 6 AIC and widens the too-narrow binomial intervals |
| `demo_24_ordinal.py` | `wine.csv` | Ordered categories with `distribution = 'ordinal'`: bitterness ratings 1–5 of nine judges, temperature × skin contact; expected categories, odds ratios, category probabilities and the proportional-odds test, and the same data as text categories with `y_levels` |
| `demo_25_repeated_correlation.py` | `bland1995.csv`, `gait.csv` (simulated) | Repeated-measures correlation with `id`: within-subject r = −0.51 against a between-subject r of 0.08 (as R's `rmcorr`); then gait cycles in trials in participants, `id = 'subject/trial'`, with `correlation_target` and `correlation_control = 'speed'`. Pooled naively, knee flexion and KCF give r = −0.11 on 1438 df; within participants r = 0.84, between them −0.92 |
| `demo_26_random_effects.py` | `insoles.csv` (simulated) | Random effects: per-subject t-tests on strides call two recordings of the same insole "different" as often as two insoles; the variance components, `random_test` of the individual-response terms (`subject:condition`) against recording noise (`measurement`), each subject's own insole contrast with `random_estimates`, and whether it replicates two weeks later with `replication = 'date'` |
| `demo_27_constrained_baseline.py` | `training_rct.csv` (simulated) | Randomised pre/post trial with `baseline = 'pre'` (cLDA): the waitlist group started 13 % slower by chance; the Time × Group interaction misses the training effect (p = 0.097), the constrained baseline finds it (ratio 0.90, p = 0.016), keeping the four drop-outs |
| `demo_28_within_strata.py` | `machines.csv` | Within factors and their error strata (`x_within`): six workers × three machines × three repeats. With `(1 \| Worker)` only the repeats count as units, F(2, 46), p = 2e-16; the default `x_within = 'auto'` adds `(1 \| Worker:Machine)`, F(2, 10), p = 0.0003 |

**Equivalence to classical tests** (demos 0–5) — see [STATISTICAL_NOTES.md](STATISTICAL_NOTES.md):

- **Demo 0** — `y ~ 1` is the one-sample t-test; with a random intercept the test counts subjects, not rows, and the variance components give the ICC
- **Demo 1** — identical to an independent-samples t-test (F = t², same df and p-value)
- **Demo 2** — equivalent to a paired t-test for balanced data (same estimate, SE, df = n − 1, and p-value); generalises to missing data and unequal group sizes
- **Demo 3** — identical to a classical two-way factorial ANOVA with Type III SS (10 observations per cell)
- **Demo 4** — identical to a one-way repeated-measures ANOVA (4-level within-subject factor) under compound symmetry; LMM generalises to missing cells and unbalanced designs
- **Demo 5** — classical Pearson correlation; additionally computes partial correlations to isolate direct associations when variables co-trend

**Transcending classical tests** (demos 6–11) — see [STATISTICAL_NOTES.md](STATISTICAL_NOTES.md):

- **Demo 6** — no classical equivalent; random slopes capture subject-specific trajectories that RM-ANOVA assumes away
- **Demo 7 vs. 8** — log-transform LMM and gamma GLMM are both valid for right-skewed positive data; gamma is preferred when variance scales with the mean
- **Demo 9** — partial interactions keep the model parsimonious; classical ANOVA always tests all pairwise interactions
- **Demo 10** — data imbalance (unequal cell sizes) can arise by design, through data loss, or through outlier removal; all three cases invalidate classical ANOVA, while GLM fits by maximum likelihood on individual observations and handles any degree of imbalance without modification
- **Demo 11** — binary dependent variables cannot be modelled with gaussian ANOVA; binomial GLMM with logit link models the probability directly and correctly

**Analytical extensions** (demos 12–15) — see [STATISTICAL_NOTES.md](STATISTICAL_NOTES.md):

- **Demo 12** — multiple dependent variables in one call; within-model post-hoc is Holm-corrected, and correction across the dependent variables is available via `y_correction` (Demo 13)
- **Demo 13** — family-wise correction across multiple dependent variables (`y_correction`), one family per model term
- **Demo 14** — VIF flags collinearity among numeric predictors before it distorts coefficient estimates
- **Demo 15** — `posthoc_compare` runs the pairwise comparisons (and brackets) on any chosen factor(s) instead of just the first, each plotted as if it were the first variable, and per cell (the factor is compared within each combination of the others, so every facet panel gets its own brackets)
- **Demo 16** — `profile_across` profiles a factor's effect across an ordered factor's levels: per-level contrasts (Layer 1) plus the interaction as a focused 1-df linear trend reported against the diffuse omnibus (Layer 2) — the "pattern across levels is the finding" view
- **Demo 17** — `dispersion` sets glmmTMB's `dispformula` so the dispersion can vary by a factor instead of the default constant `~1`; a Gamma model fitted with constant vs by-group dispersion shows the better fit (lower AIC) when groups differ in relative scatter
- **Demo 19** — `wide2long` reads wide data directly, here with two within-subject factors in the column names, so no reshaping by hand before the analysis
- **Demo 20** — `in_file` reads a whole folder, one file per subject, and `file_vars` reads the subject ID from the file names
- **Demo 21** — `curve` tests whole curves, SPM1D-style: an F curve per term, a t curve per comparison, one threshold per curve from random field theory
- **Demo 22** — `model_comparison` reports which fixed-effect structure the data support, next to the analysis and without changing it; within 2 AIC the criteria do not choose, and a formula is matched to the structures by likelihood, not by its text
- **Demo 26** — whether subjects respond differently is a question about a variance: `random_test` compares `subject:condition` with the recording-to-recording noise, where counting "significant" subjects counts the noise
- **Demo 27** — `baseline` fits a randomised pre/post trial with one baseline for all groups (cLDA), so a chance baseline difference and its regression to the mean are not mistaken for a treatment effect

The demo datasets are already included as CSVs in `demos/data/`. You only need
to regenerate them if you change `export_datasets.R`:

```bash
Rscript export_datasets.R
```

### Try the demos on Google Colab

Every demo is also a **notebook you can open and run in the browser** — no local
install, no R to set up on your own machine — on a free
[Google Colab](https://colab.research.google.com) runtime. Open one and run it
top to bottom: the first cell installs everything (~3–5 min, once per session) and
the analysis — tables and figures — renders inline. Running or editing a cell
gives you your own private copy, so you can experiment freely.

New here? The guided playground walks through one demo and points to the rest:

[![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/kimbostroem/kbstatpy/blob/master/demos/kbstatpy_colab.ipynb)

**Your own data on Colab.** The template notebook is [`analysis_template.py`](analysis_template.py) as a notebook: setup, upload your file and see its columns, fill in the options, run, download the results as a zip. The zip also holds `analysis.py`, the options cell as a script that reruns the analysis (`save_script`). Uploads and results vanish with the runtime; to keep them, download the results zip, which includes the script, or mount Google Drive. Data behind a link need no upload at all: set `in_file` to the URL, for a sciebo/Nextcloud share the link ending in `/download`.

[![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/kimbostroem/kbstatpy/blob/master/analysis_template.ipynb)

`analysis_template.ipynb` is built from `analysis_template.py` by `demos/make_template_notebook.py`; rerun it after editing the template, or `tests/test_analysis_template.py` fails.

**Your own data on a JupyterHub, without a Google account.** The same template runs on a JupyterHub, such as a university's; kbstatpy installs there once, with one command. Step by step: [INSTALL.md](INSTALL.md#jupyterhub).

Or open any individual demo directly — each installs itself and renders its
results inline:

| Demo | Open in Colab |
|---|---|
| 0 · Intercept-only models: one-sample t-test and ICC | [notebook ▸](https://colab.research.google.com/github/kimbostroem/kbstatpy/blob/master/demos/notebooks/demo_00_intercept_only.ipynb) |
| 1 · Unpaired *t*-test equivalent | [notebook ▸](https://colab.research.google.com/github/kimbostroem/kbstatpy/blob/master/demos/notebooks/demo_01_unpaired.ipynb) |
| 2 · Paired *t*-test equivalent | [notebook ▸](https://colab.research.google.com/github/kimbostroem/kbstatpy/blob/master/demos/notebooks/demo_02_paired.ipynb) |
| 3 · Two-way ANOVA equivalent | [notebook ▸](https://colab.research.google.com/github/kimbostroem/kbstatpy/blob/master/demos/notebooks/demo_03_twoway.ipynb) |
| 4 · One-way RM-ANOVA (LMM) | [notebook ▸](https://colab.research.google.com/github/kimbostroem/kbstatpy/blob/master/demos/notebooks/demo_04_lmm.ipynb) |
| 5 · Standalone correlation analysis | [notebook ▸](https://colab.research.google.com/github/kimbostroem/kbstatpy/blob/master/demos/notebooks/demo_05_correlation.ipynb) |
| 6 · LMM with random slopes | [notebook ▸](https://colab.research.google.com/github/kimbostroem/kbstatpy/blob/master/demos/notebooks/demo_06_lmm_slopes.ipynb) |
| 7 · LMM with log-transform | [notebook ▸](https://colab.research.google.com/github/kimbostroem/kbstatpy/blob/master/demos/notebooks/demo_07_lmm_transform.ipynb) |
| 8 · GLMM (gamma, log link) | [notebook ▸](https://colab.research.google.com/github/kimbostroem/kbstatpy/blob/master/demos/notebooks/demo_08_glmm_gamma.ipynb) |
| 9 · LMM with partial interaction | [notebook ▸](https://colab.research.google.com/github/kimbostroem/kbstatpy/blob/master/demos/notebooks/demo_09_lmm_partial_interaction.ipynb) |
| 10 · Outlier removal (pre/post-fit) | [notebook ▸](https://colab.research.google.com/github/kimbostroem/kbstatpy/blob/master/demos/notebooks/demo_10_outliers.ipynb) |
| 11 · GLMM (binomial, logit link) | [notebook ▸](https://colab.research.google.com/github/kimbostroem/kbstatpy/blob/master/demos/notebooks/demo_11_glmm_binomial.ipynb) |
| 12 · Multiple dependent variables + correlation | [notebook ▸](https://colab.research.google.com/github/kimbostroem/kbstatpy/blob/master/demos/notebooks/demo_12_multi_y.ipynb) |
| 13 · Family-wise correction across DVs | [notebook ▸](https://colab.research.google.com/github/kimbostroem/kbstatpy/blob/master/demos/notebooks/demo_13_family_correction.ipynb) |
| 14 · LM with mixed predictors + VIF | [notebook ▸](https://colab.research.google.com/github/kimbostroem/kbstatpy/blob/master/demos/notebooks/demo_14_lm_vif.ipynb) |
| 15 · `posthoc_compare` across factors | [notebook ▸](https://colab.research.google.com/github/kimbostroem/kbstatpy/blob/master/demos/notebooks/demo_15_posthoc_compare.ipynb) |
| 16 · Level-wise profile (`profile_across`) | [notebook ▸](https://colab.research.google.com/github/kimbostroem/kbstatpy/blob/master/demos/notebooks/demo_16_profile.ipynb) |
| 17 · Per-group dispersion (`dispersion`) | [notebook ▸](https://colab.research.google.com/github/kimbostroem/kbstatpy/blob/master/demos/notebooks/demo_17_dispersion.ipynb) |
| 18 · Plot annotations (`show_emm_lines`, `show_group_size`) | [notebook ▸](https://colab.research.google.com/github/kimbostroem/kbstatpy/blob/master/demos/notebooks/demo_18_plot_annotations.ipynb) |
| 19 · Wide data with two within factors (`wide2long`) | [notebook ▸](https://colab.research.google.com/github/kimbostroem/kbstatpy/blob/master/demos/notebooks/demo_19_wide2long.ipynb) |
| 20 · Several input files (one per subject) | [notebook ▸](https://colab.research.google.com/github/kimbostroem/kbstatpy/blob/master/demos/notebooks/demo_20_several_files.ipynb) |
| 21 · Curves, SPM1D-style (`curve`) | [notebook ▸](https://colab.research.google.com/github/kimbostroem/kbstatpy/blob/master/demos/notebooks/demo_21_curves.ipynb) |
| 22 · Comparing model structures (`model_comparison`) | [notebook ▸](https://colab.research.google.com/github/kimbostroem/kbstatpy/blob/master/demos/notebooks/demo_22_model_comparison.ipynb) |
| 23 · Successes out of n: binomial and beta-binomial (`binomial_n`) | [notebook ▸](https://colab.research.google.com/github/kimbostroem/kbstatpy/blob/master/demos/notebooks/demo_23_beta_binomial.ipynb) |
| 24 · Ordered categories (`distribution = 'ordinal'`) | [notebook ▸](https://colab.research.google.com/github/kimbostroem/kbstatpy/blob/master/demos/notebooks/demo_24_ordinal.ipynb) |
| 25 · Repeated-measures correlation (`id` in a correlation) | [notebook ▸](https://colab.research.google.com/github/kimbostroem/kbstatpy/blob/master/demos/notebooks/demo_25_repeated_correlation.ipynb) |
| 26 · Random effects: variances, tests, per-subject estimates (`random_test`, `random_estimates`) | [notebook ▸](https://colab.research.google.com/github/kimbostroem/kbstatpy/blob/master/demos/notebooks/demo_26_random_effects.ipynb) |
| 27 · Randomised pre/post trial: constrained baseline (`baseline`, cLDA) | [notebook ▸](https://colab.research.google.com/github/kimbostroem/kbstatpy/blob/master/demos/notebooks/demo_27_constrained_baseline.ipynb) |
| 28 · Within factors and their error strata (`x_within`) | [notebook ▸](https://colab.research.google.com/github/kimbostroem/kbstatpy/blob/master/demos/notebooks/demo_28_within_strata.ipynb) |

---

## Statistical notes

See [STATISTICAL_NOTES.md](STATISTICAL_NOTES.md) for the rationale behind key design decisions:

- **Effects coding** (`contr.sum`) — why it is used and why treatment coding is problematic
- **Type III sums of squares** — when Type II would differ and why Type III is preferred
- **Kenward-Roger / Satterthwaite df vs. df = Inf** — the `df_method` option, why GLMMs yield asymptotic tests, and how large fits are handled
- **Post-hoc comparisons with emmeans** — marginal means and Holm correction, over a family scope you choose (`posthoc_family`)
- **Which scale the post-hoc columns are on** — `emm_1`, `emm_2` and `diff` are on the response scale; `t`, `df` and `p` come from the contrast on the link scale, so under a non-identity link `t` is not `diff` over its standard error, and under a decreasing link the two carry opposite signs. `Summary.txt` states this whenever the link is not the identity
- **Effect size and CI of the difference** — SMD is Cohen's d against the total SD of y, so pairing changes the CI, not d; `diffCI` is unadjusted and goes with `p`, not `pCorr`
- **Confidence intervals of the ANOVA effects** — the noncentral-F interval of partial η², and the interaction contrasts, so that a non-significant effect still says how large it may be
- **VIF and multicollinearity** — what VIF measures and when it matters
- **Constrained baseline (cLDA) or Time × Group** — when a randomised pre/post trial should share one baseline (`baseline`): regression to the mean, Lord's paradox, drop-outs under MAR, and when not to
- **Curves (SPM1D)** — the model at every point, random field theory for one threshold per curve, and where kbstatpy's mixed models differ from SPM1D's

---

## Known issues and workarounds

- **GLMM engine (glmmTMB, not glmer):** all non-Gaussian GLMMs are fitted with `glmmTMB` rather than `lme4::glmer`. glmer fits the correct point estimates and log-likelihood but returns a mis-scaled fixed-effect covariance for the continuous dispersion families (Gamma, inverse Gaussian), which collapses the standard errors and inflates Wald omnibus tests, post-hoc p-values, and EMM confidence intervals. glmmTMB estimates the dispersion as an explicit parameter and computes the covariance from a proper Hessian, so those quantities are reliable and mutually coherent. glmmTMB also handles random slopes natively, which additionally removes the old pymer4 random-slope crash (no `GlmerDirect` workaround needed). No action required from the user. See `STATISTICAL_NOTES.md` for details.
