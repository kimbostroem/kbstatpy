import copy
import os
import itertools
import re
import textwrap
import warnings
import numpy as np
import pandas as pd
import polars as pl
from pymer4.models import lm as Lm
from pymer4.models import lmer as Lmer
import rpy2.robjects as ro
import matplotlib
import matplotlib.pyplot as plt
import seaborn as sns
import scipy.stats as stats

ro.r('emmeans::emm_options(msg.interaction = FALSE)')
ro.r('options(contrasts = c("contr.sum", "contr.poly"))')

from dataclasses import dataclass, field

from .options import KbstatOptions
from ._glmmtmb import GlmmTMB
from ._clmm import Clmm
from . import _ranef
from ._curve_kbstat import CurveMixin, _CURVE_NODE, _CURVE_ROW
from ._clda import CldaMixin, CLDA_COL
from ._slopeby import SlopeByMixin
from ._scriptdir import (chdir as _chdir,
                         script_dir as _script_dir)

# Spellings accepted wherever an option is a plain on/off flag. The string forms
# are taken so a value that arrives as text -- from a config file, a command line,
# a spreadsheet cell -- needs no conversion; 'none' means off, matching the
# display options (data_outliers, x_label, ...) where 'none' switches a feature
# off.
_FLAG_TRUE = ('true', 'yes', 'on', '1')
_FLAG_FALSE = ('false', 'no', 'off', '0', 'none', '')


def _as_flag(value, name, extra=None):
    """Interpret an on/off option.

    Returns True or False, or -- when ``extra`` is given, a dict of further
    accepted spellings such as line styles -- the value ``extra`` maps the
    spelling to. Anything unrecognised raises, deliberately: a bare bool() would
    read a typo like 'offf', or a misremembered 'hide', as truthy and switch the
    feature ON, which is the opposite of what was asked for.
    """
    if not isinstance(value, str):
        return bool(value)
    t = value.strip().lower()
    if t in _FLAG_TRUE:
        return True
    if t in _FLAG_FALSE:
        return False
    if extra and t in extra:
        return extra[t]
    allowed = 'True or False'
    if extra:
        allowed += ', or one of ' + ', '.join(repr(k) for k in extra)
    raise ValueError(f'{name} must be {allowed} (got {value!r})')


# Line styles accepted by options.show_emm_lines, mapped to the matplotlib spelling
# the EMM reference lines are drawn with. The names are matplotlib's own, so a
# user who knows matplotlib can guess either spelling.
_EMM_LINE_STYLES = {'-': '-', '--': '--', ':': ':', '-.': '-.',
                     'solid': '-', 'dashed': '--', 'dotted': ':',
                     'dashdot': '-.'}
# Minimum clear gap, in points, between a significance bracket's downward ticks
# and the tallest thing its panel renders below them (violin tail, data point, CI
# bar, 'n=' label). Enforced only once the y-limits are final -- see the
# correction pass in _build_data_figure -- because the bracket spacing is derived
# from the y-range as it stood BEFORE the stack expanded the axis, so the gap a
# panel ends up showing is not the gap its layout asked for. 5 pt is the largest
# value that leaves the bar plots (which looked right already, at ~4.7 pt of gap)
# untouched while lifting the violins, whose gap had collapsed to under a pixel.
_BRACKET_MIN_GAP_PT = 5.0

# Style used when show_emm_lines is switched on without naming one (True / 'true').
# Dotted recedes furthest behind the violins and the significance brackets, so a
# line crossing a violin cannot be mistaken for plotted data the way a solid one
# can. Set an explicit style for a heavier line.
_EMM_LINE_DEFAULT = ':'


def _file_changed(path):
    """Modification time of a local input file as 'YYYY-MM-DD HH:MM', or ''
    for a URL or a path that cannot be read."""
    import datetime as _dt
    try:
        if _is_url(path):
            return ''
        return _dt.datetime.fromtimestamp(os.path.getmtime(path)).strftime('%Y-%m-%d %H:%M')
    except (OSError, ValueError):
        return ''


_R_VERSIONS = None


def _r_versions():
    """'R 4.5.1; glmmTMB 1.1.11, emmeans 1.11.1, lme4 1.1-37', read once per
    session: the versions a result depends on, for reproducing or explaining it."""
    global _R_VERSIONS
    if _R_VERSIONS is None:
        try:
            r_ver = str(ro.r('paste(R.version$major, R.version$minor, sep = ".")')[0])
            pkgs = []
            for p in ('glmmTMB', 'emmeans', 'lme4', 'ordinal'):
                try:
                    expr = 'as.character(packageVersion("' + p + '"))'
                    pkgs.append(f'{p} {ro.r(expr)[0]}')
                except Exception:
                    pass
            _R_VERSIONS = f'R {r_ver}' + (f'; {", ".join(pkgs)}' if pkgs else '')
        except Exception:
            _R_VERSIONS = 'unknown'
    return _R_VERSIONS


class UnidentifiableRandomEffects(ValueError):
    """The random part asks for at least as many random effects as there are
    observations, so lme4 cannot tell them apart from the residual."""


class ContinuousFactor(ValueError):
    """A numeric variable in options.x has so many distinct values that it is
    a measurement, not a factor: as a factor it costs one parameter per value."""


# lme4's own check for that case. It fires before any fitting, so the numbers
# in it are exact; kbstatpy turns them into a plain message.
_LME4_RE_COUNT = re.compile(
    r'number of observations \(=(\d+)\) <= number of random effects \(=(\d+)\) '
    r'for term \((.+?)\);')


_KEEP_HOOKED = False


def _quiet_residuals(r_obj, kind):
    """residuals(m, type = kind) without R's console notes.

    glmmTMB answers a family that has no deviance residuals (betabinomial,
    tweedie) with NA and "deviance residuals not defined for family ...: returning NA"
    on the console. The callers check the values and fall back to Pearson,
    so the note only suggested something had gone wrong.
    """
    return ro.r('function(m, k) suppressWarnings(suppressMessages(residuals(m, type = k)))')(r_obj, kind)


def _keep_windows_at_exit():
    """Keep 'show_keep' windows open when a plain script ends.

    A script exits as soon as its last line has run, and its figure windows
    close with it. So, once per process, register an exit hook that blocks in
    plt.show() until the user has closed the windows. Not in an interactive
    session (IPython, Spyder, a notebook, python -i): its own event loop keeps
    the windows alive. Registered after pyplot's own hook, so it runs first.
    """
    global _KEEP_HOOKED
    import sys
    ipython = sys.modules.get('IPython')   # imported by some libraries, so ask
    shell = ipython.get_ipython() if ipython else None   # whether one runs
    if _KEEP_HOOKED or hasattr(sys, 'ps1') or sys.flags.interactive or shell:
        return
    import atexit
    _KEEP_HOOKED = True

    def _block():
        if plt.get_fignums():
            print('kbstatpy: close the figure windows to finish.', flush=True)
            plt.show(block=True)
    atexit.register(_block)


@dataclass
class ModelResult:
    """Results of fitting one dependent variable (for one level of options.split)."""
    y: str = ''
    split: str = ''               # level of options.split this result belongs to, or ''
    formula: str = ''
    anova: object = None          # ANOVA table (DataFrame)
    posthoc: object = None        # post-hoc pairwise table (DataFrame)
    posthoc_interaction: object = None  # interaction contrasts (DataFrame), or None
    statistics: object = None     # descriptive statistics table (DataFrame)
    vif: object = None            # variance inflation factors of the numeric fixed effects
    summary: str = ''             # human-readable summary text
    data: object = None           # the data the model was fitted on
    fig_data: object = None       # data plot figure
    fig_diagnostics: object = None  # diagnostics figure
    model_comparison: object = None  # ML criteria per fixed-effect structure, or None
    random_effects: object = None   # variance per random term (DataFrame), or None
    random_test: object = None      # likelihood-ratio tests of random terms, or None
    random_estimates: object = None  # {term: {'modes', 'contrasts', 'fig'}}, or None
    replication: object = None      # {'table', 'tests', 'fig'} (options.replication), or None
    profile_across: object = None   # level-wise profile result dict, or None
    trend: object = None            # {ordered variable: trend result dict}, or None
    fig_profile_across: object = None  # profile plot figure, or None
    fig_profile_contrast: object = None  # differential (contrast) profile figure, or None
    curve: object = None            # options.curve result dict, or None
    fig_curve_spm: object = None    # statistic curves with thresholds and clusters
    fig_curve_means: object = None  # mean curves with bands and post-hoc clusters
    probabilities: object = None    # ordinal: estimated probability of each category per cell
    fig_proportions: object = None  # ordinal: observed category proportions per cell

    def __repr__(self):
        # Concise: the default dataclass repr dumps the full summary text,
        # the DataFrames, and the Figure objects — unreadable when echoed in
        # a notebook. The tables/figures remain accessible as attributes.
        sp = f', split={self.split!r}' if self.split else ''
        return f"ModelResult(y={self.y!r}{sp}, formula={self.formula!r})"


@dataclass
class CorrelationResult:
    """Results of a correlation analysis."""
    correlation_table: object = None
    partial_table: object = None
    vif_table: object = None
    fig_scatter: object = None
    fig_table: object = None
    fig_partial_scatter: object = None
    fig_partial_table: object = None
    summary: str = ''                  # what was computed and how to read it

    def __repr__(self):
        tables = [n for n in ('correlation_table', 'partial_table', 'vif_table')
                  if getattr(self, n) is not None]
        return f"CorrelationResult(tables={tables})"


@dataclass
class Output:
    """Everything produced by run(): one ModelResult per dependent variable
    plus an optional CorrelationResult. Read it for results, or pass to save()."""
    results: list = field(default_factory=list)   # list[ModelResult]
    correlation: object = None                     # CorrelationResult or None
    multiple_comparisons: object = None            # across-y correction table or None
    split_corrections: dict = field(default_factory=dict)  # {y: across-split correction table}

    def __repr__(self):
        ys = ', '.join(repr(r.y) for r in self.results)
        extras = [n for n in ('correlation', 'multiple_comparisons')
                  if getattr(self, n) is not None]
        suffix = f'; {" & ".join(extras)}' if extras else ''
        return f"<kbstatpy.Output: {len(self.results)} model(s) [{ys}]{suffix}>"


class Kbstat(CldaMixin, SlopeByMixin, CurveMixin):
    """Generalized linear mixed model analysis with post-hoc pairwise comparisons."""

    # Exposed on the class as well as at package level, so a script that has
    # already imported Kbstat -- which every script has -- needs no second
    # import to place itself. Both forms are the same function: the caller is
    # found by walking out of this package, so the extra frame these add is
    # skipped like any other.
    chdir = staticmethod(_chdir)
    script_dir = staticmethod(_script_dir)

    def __init__(self, options: KbstatOptions):
        self.options = options
        self._resolve_synonyms()
        self.data: pd.DataFrame = None
        self.model = None
        self.anova_table: pd.DataFrame = None
        self.posthoc_table: pd.DataFrame = None
        self.contrasts_table: pd.DataFrame = None
        self.contrasts_by_var: dict = {}   # {factor: contrasts table} per posthoc_compare variable
        self.posthoc_by_var: dict = {}      # {factor: posthoc table} per posthoc_compare variable
        # Interaction contrasts (differences of differences) of every two-way
        # interaction of factors, or None; see _interaction_contrasts.
        self.posthoc_interaction: pd.DataFrame = None
        self._posthoc_interaction_info: list = []
        # {factor: what posthoc_family did} -- family, cell count and per-cell
        # family sizes, so Summary.txt can state whether the correction could
        # act at all rather than leaving 'pCorr == p' to be read as a defect.
        self._posthoc_family_info: dict = {}
        # Resolved interaction structure: (terms, dropped), or None before a fit.
        self._interaction_cache = None
        self._posthoc_family_warned: bool = False
        self._n_y: int = 1                  # dependent variables in the run (set by run())
        self.statistics_table: pd.DataFrame = None
        self.vif_table: pd.DataFrame = None
        self._scaled_covariates: list = []
        self._covariate_originals: dict = {}
        self._built_terms: list = []          # generated covariate columns built for this fit (_terms.py)
        self.AIC    = None
        self.BIC    = None
        self.logLik = None
        # Resolved random-slope covariance structure (set in fit()): None until a
        # fit runs, then True (correlated) or False (uncorrelated/diagonal).
        self._slope_correlated_effective = None
        self._slope_re_autoflipped = False   # 'auto' fell back to diagonal
        self._slope_re_singular = False      # slope_correlated=True fit was singular
        self._display_names: dict = {}   # internal col → display label (from options.rename)
        self.fig_diagnostics = None
        self.fig_data = None
        self.fig_correlation = None
        self.correlation_table: pd.DataFrame = None
        self._transform_fn = None             # forward transform: array → array
        self._inverse_fn   = None             # inverse transform: array → array
        self._emm_df       = None             # raw emmeans DataFrame, stored after posthoc()
        self._emm_df_full  = None             # full interaction EMM grid (multi-factor models)
        self._df_runtime   = None             # df method after any runtime KR fallback (set in anova)
        self.n_obs_fit     = None             # rows the fit actually used (set in _construct_and_fit)
        self.dropped_missing = None           # (rows, columns) left out for a missing factor or id value
        self.model_comparison_table = None    # ML criteria per fixed-effect structure (opt-in)
        self.random_effects_table = None      # variance per random term (set after the fit)
        self.random_test_table = None         # LRT of random terms (options.random_test)
        self.random_estimates = None          # {term: {'modes', 'contrasts', 'fig'}} (options.random_estimates)
        self.replication = None               # {'table', 'tests', 'fig'} (options.replication)
        self.intercept_test: dict = None      # test of the mean, intercept-only models (set in anova)
        self.output: Output = None            # populated by run(); read or pass to save()

    # ------------------------------------------------------------------
    # Public interface
    # ------------------------------------------------------------------

    def _body_font(self):
        """The configured body font as an ordered family list, or None when unset:
        '' or 'auto' (case-insensitive) both mean 'use matplotlib's default font'.
        A comma-separated string is split into a fallback chain, so matplotlib
        tries each family in turn (e.g. Helvetica on macOS, Arial on Windows, a
        libre clone on Linux, DejaVu Sans as the guaranteed final fallback)."""
        f = self.options.font
        if not f or (isinstance(f, str) and f.strip().lower() == 'auto'):
            return None
        return self._split_csv(f)

    # Cache of resolved body-font fallback chains, keyed by the requested chain.
    # Filtering out not-installed families here (once) means matplotlib's
    # findfont never has to try and warn about them on every plot.
    _resolved_body_font = {}

    @staticmethod
    def _extract_ttc_bold_face(ttc_path, family_name):
        """Extract the Bold sub-face of `family_name` from a .ttc collection
        into a standalone cached .ttf, so matplotlib can actually render it.
        matplotlib's FT2Font wrapper always opens face index 0 of a .ttc, so a
        Bold sub-face bundled alongside Regular (e.g. macOS's Helvetica.ttc)
        is otherwise invisible to it even though the glyphs exist on disk.
        Returns the cached path, or None if extraction isn't possible (e.g.
        fontTools missing, or no matching Bold sub-face)."""
        import hashlib
        cache_dir = os.path.join(matplotlib.get_cachedir(), 'kbstatpy_fonts')
        digest = hashlib.sha1(ttc_path.encode()).hexdigest()[:10]
        out_path = os.path.join(cache_dir, f'{family_name.replace(" ", "_")}-Bold-{digest}.ttf')
        if os.path.exists(out_path):
            return out_path
        try:
            from fontTools.ttLib import TTCollection
            os.makedirs(cache_dir, exist_ok=True)
            tt = TTCollection(ttc_path)
            for font in tt.fonts:
                names = font['name']
                if (names.getDebugName(1) or '').strip().lower() == family_name.lower() \
                        and (names.getDebugName(2) or '').strip().lower() == 'bold':
                    font.save(out_path)
                    return out_path
        except Exception:
            return None
        return None

    def _apply_font(self):
        """Apply options.font to matplotlib rcParams (see Kbstat.apply_font)."""
        f = self._body_font()
        if f:
            Kbstat.apply_font(f)

    _bundled_fonts_registered = False

    @staticmethod
    def _register_bundled_fonts():
        """Register the fonts bundled in kbstatpy/fonts/ with matplotlib (once), so
        the house default (Latin Modern Sans) and the Helvetica clone (TeX Gyre
        Heros) are available on every platform without any system font install."""
        if Kbstat._bundled_fonts_registered:
            return
        Kbstat._bundled_fonts_registered = True
        try:
            import glob
            from matplotlib import font_manager as fm
            font_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'fonts')
            for path in glob.glob(os.path.join(font_dir, '*.otf')):
                try:
                    fm.fontManager.addfont(path)
                except Exception:
                    pass
        except Exception:
            pass

    # Friendly aliases for options.font: short/common names -> the canonical
    # matplotlib family, matched case-insensitively. Beyond these, apply_font also
    # matches any family name case-insensitively; it does NOT fuzzy-guess partial
    # names, which would be ambiguous ('modern' could be Latin Modern Sans, Roman
    # or Mono; 'sans' substring-matches dozens of families).
    _FONT_ALIASES = {
        'sans': 'Latin Modern Sans',
        'modern': 'Latin Modern Sans',
        'latin modern': 'Latin Modern Sans',
        'computer modern': 'Latin Modern Sans',
        'lm sans': 'Latin Modern Sans',
        'times': 'Times New Roman',
        'heros': 'TeX Gyre Heros',
        'helvetica clone': 'TeX Gyre Heros',
        'termes': 'TeX Gyre Termes',
    }

    # Bundled metric-compatible clones injected as a fallback when a proprietary
    # family is requested but absent (Linux/Colab): the request keeps the real
    # font where present (macOS/Windows) and degrades to the clone otherwise,
    # instead of dropping to the visibly-different DejaVu Sans.
    _CLONE_FALLBACKS = [
        (('helvetica', 'arial'), 'TeX Gyre Heros'),
        (('times', 'times new roman'), 'TeX Gyre Termes'),
    ]

    @staticmethod
    def apply_font(font='Helvetica, DejaVu Sans'):
        """Apply kbstat's house font-resolution to matplotlib's rcParams, without
        needing a Kbstat/KbstatOptions instance. Narrows the fallback chain (a
        string, comma-separated, or an already-split list) to families that are
        both installed and have a genuine bold face, extracting one from a .ttc
        collection first if needed (see _extract_ttc_bold_face). This does double
        duty: absent families never trigger matplotlib's 'font not found'
        warnings, and families that would otherwise silently render bold-
        emphasised labels/titles as regular weight are fixed up or skipped --
        matplotlib's family-match score keeps a family over a later, genuinely-
        bold-capable one even when 'bold' is requested.

        Same semantics as KbstatOptions.font: '' or 'auto' (case-insensitive)
        is a no-op, leaving matplotlib's own default untouched. Useful to make a
        hand-built matplotlib figure (not produced via Kbstat.run_save()) match
        kbstat's own DataPlots visually -- call this once before building it,
        then bold the labels/ticks that should match (fontweight='bold')."""
        if not font or (isinstance(font, str) and font.strip().lower() == 'auto'):
            return
        Kbstat._register_bundled_fonts()
        f = Kbstat._split_csv(font) if isinstance(font, str) else list(font)
        # Resolve friendly aliases ('Sans'/'Modern' -> Latin Modern Sans,
        # 'Times' -> Times New Roman, ...), case-insensitively.
        f = [Kbstat._FONT_ALIASES.get(str(x).strip().lower(), x) for x in f]
        # Insert the bundled clone after any requested proprietary family so it
        # degrades gracefully where that font is absent (see _CLONE_FALLBACKS).
        for _names, _clone in Kbstat._CLONE_FALLBACKS:
            _idx = [i for i, fam in enumerate(f) if str(fam).strip().lower() in _names]
            if _idx and _clone not in f:
                f.insert(_idx[-1] + 1, _clone)
        key = tuple(f)
        cache = Kbstat._resolved_body_font
        if key not in cache:
            from matplotlib import font_manager as fm
            weights_by_name = {}
            ttc_path_by_name = {}
            for fam in fm.fontManager.ttflist:
                weights_by_name.setdefault(fam.name, set()).add(fam.weight)
                if fam.fname.lower().endswith('.ttc'):
                    ttc_path_by_name.setdefault(fam.name, fam.fname)
            # Case-insensitive lookup so e.g. 'latin modern sans' matches the
            # installed 'Latin Modern Sans'.
            lower_actual = {name.lower(): name for name in weights_by_name}
            def _has_bold(name):
                return any(isinstance(w, (int, float)) and w >= 600
                           for w in weights_by_name.get(name, ()))
            resolved = []
            for fam in f:
                if fam not in weights_by_name:
                    fam = lower_actual.get(str(fam).strip().lower(), fam)
                if fam not in weights_by_name:
                    continue
                if _has_bold(fam):
                    resolved.append(fam)
                    continue
                ttc = ttc_path_by_name.get(fam)
                bold_path = Kbstat._extract_ttc_bold_face(ttc, fam) if ttc else None
                if bold_path:
                    fm.fontManager.addfont(bold_path)
                    resolved.append(fam)
            cache[key] = resolved or f
        plt.rcParams['font.family'] = cache[key]
        # Match mathtext to the body font when it resolves to Latin Modern Sans
        # (Computer Modern), so any $...$ in the plots (e.g. the Scale-Location
        # sqrt label) shares the LaTeX look. Left untouched for any other font.
        if cache[key] and str(cache[key][0]).strip().lower() == 'latin modern sans':
            plt.rcParams['mathtext.fontset'] = 'cm'
        # House plot sizes. The default body font (Latin Modern Sans) reads small
        # at a given point size, so enlarge the labelling uniformly across all
        # plots. Set via rcParams so the data, diagnostics and profile plots (which
        # rely on the defaults) all match; plots that set explicit sizes (the dense
        # correlation grids) keep their own. Tick numbers stay modest at 11.
        # Bold titles and axis labels house-wide (weight set here so the data,
        # diagnostics and profile plots all match; numeric tick labels stay
        # regular). Plots that draw titles via ax.text (the correlation grids)
        # set their own weight and are unaffected.
        plt.rcParams.update({
            'axes.titlesize': 13,
            'axes.labelsize': 13,
            'axes.titleweight': 'bold',
            'axes.labelweight': 'bold',
            'xtick.labelsize': 11,
            'ytick.labelsize': 11,
        })

    @staticmethod
    def _split_csv(value):
        """Split a comma-separated string into a stripped list, or pass a list through."""
        if isinstance(value, str):
            return [v.strip() for v in value.split(',') if v.strip()]
        return list(value)

    @staticmethod
    def _split_csv_positional(value):
        """Split a comma-separated string, KEEPING empty entries.

        For the unit options an entry's position is what ties it to a variable,
        so discarding an empty one shifts every later unit onto the wrong
        variable: 'mg, s' against three factors silently labels the first two
        rather than saying the first has no unit. `'1'` exists as a placeholder
        for exactly that reason; an empty entry now serves as well, which is what
        the Python list form has always accepted.

        A spec that is empty throughout means "no units", not one blank slot.
        """
        if isinstance(value, str):
            parts = [v.strip() for v in value.split(',')]
            return [] if not any(parts) else parts
        return list(value)

    def _resolve_path(self, path):
        """Resolve a relative path against options.base_dir, else the cwd.

        Default (`base_dir = ''`) is standard Python behaviour: a relative
        in_file/out_dir is taken relative to where the user is working, never
        the package or script location, so output lands in the user's own
        (writable) directory.

        `base_dir` anchors those two paths somewhere else -- typically the
        script's own folder, via `base_dir = 'script_dir'` -- without moving
        the process, so the rest of the script keeps resolving against the
        working directory as before. An absolute path ignores it either way.

        A leading `~` is the home folder, as in a shell. Without this,
        '~/sciebo/data.csv' (where a JupyterHub mounts sciebo) became a folder
        literally named '~' under the working directory. The expanded path is
        normalised: on Windows the home folder comes with backslashes and the
        rest of '~/sciebo/x.csv' with slashes.
        """
        if not path or _is_url(path):
            return path
        if path.startswith('~'):
            path = os.path.normpath(os.path.expanduser(path))
        if os.path.isabs(path):
            return path
        base = getattr(self.options, 'base_dir', '') or ''
        if base:
            return os.path.abspath(os.path.join(base, path))
        return os.path.abspath(path)

    def _ci_pct(self):
        """Confidence level in percent, 1 - alpha: '95' at the default alpha."""
        return f'{(1 - self.options.alpha) * 100:.10g}'

    def _stars(self, p):
        """Significance stars of p at options.alpha (see _sig_stars)."""
        return _sig_stars(p, self.options.alpha, self.options.alpha_stars)

    def _disp(self, name):
        """Return the display label for an internal column name."""
        return self._display_names.get(name, name)

    def _disp_cols(self, df: 'pd.DataFrame') -> 'pd.DataFrame':
        """Return a copy of df with column names substituted via _display_names.

        Handles exact matches and trailing _1/_2 suffixes (e.g. cyl_1 → cylinder_1).
        """
        if not self._display_names:
            return df
        def _map(c):
            if c in self._display_names:
                return self._display_names[c]
            for suffix in ('_1', '_2'):
                if c.endswith(suffix):
                    base = c[:-len(suffix)]
                    if base in self._display_names:
                        return self._display_names[base] + suffix
            return c
        return df.rename(columns=_map)

    def _disp_vals(self, df: 'pd.DataFrame', col: str) -> 'pd.DataFrame':
        """Return a copy of df with values in `col` substituted via _display_names."""
        if not self._display_names or col not in df.columns:
            return df
        df = df.copy()
        # An interaction term is mapped part by part: matched whole, 'dose' in
        # 'Treatment:dose' kept its column name while the main effect showed
        # the display name, so one table named the same factor two ways.
        names = self._display_names
        df[col] = df[col].map(lambda v: names.get(str(v), ':'.join(
            names.get(p, p) for p in str(v).split(':'))) if isinstance(v, str) else v)
        return df

    def _disp_term(self, term):
        """A model term or grouping factor as R names it, with display names:
        'Period1' (factor Period, effects-coded column 1) -> 'Day1',
        'conda' (level a, dummy-coded) -> 'Conditiona', 'Days' -> 'Time',
        'subj.1' (lme4's second term of subj) -> 'Subject.1', 'a1:b2' part
        by part. A part is a variable name followed by nothing, digits, or
        one of its levels; anything else is left alone."""
        names = self._display_names
        if not names or not isinstance(term, str):
            return term
        keys = sorted(names, key=len, reverse=True)
        data = getattr(self, 'data', None)

        def levels(k):
            if data is None or k not in getattr(data, 'columns', ()):
                return set()
            return {str(v) for v in pd.unique(data[k].dropna())}

        def part(p):
            if p in names:
                return names[p]
            for k in keys:
                if not k or not p.startswith(k):
                    continue
                rest = p[len(k):]
                if (rest.isdigit() or (rest[:1] == '.' and rest[1:].isdigit())
                        or rest in levels(k)):
                    return names[k] + rest
            return p
        return ':'.join(part(p) for p in term.split(':'))

    def _log_scale_ok(self, ax, context=''):
        """True if a log y-axis is safe here, i.e. every plotted y value is > 0.

        Matplotlib silently drops non-positive points on a log axis, which would
        quietly delete data from the figure, so a non-positive value downgrades to
        a linear axis with a warning instead.
        """
        import numpy as _np
        from matplotlib.collections import (PolyCollection as _Poly,
                                           LineCollection as _LineColl,
                                           PathCollection as _PathColl)
        vals = []
        for coll in ax.collections:
            try:
                # Handle the collection types explicitly. In particular a
                # LineCollection (errorbar bars) reports a default offset of
                # [[0, 0]] when none was set, which would look like a zero data
                # value and veto the log axis for no reason.
                if isinstance(coll, _Poly):
                    for pth in coll.get_paths():
                        vals.append(pth.vertices[:, 1])
                elif isinstance(coll, _LineColl):
                    for seg in coll.get_segments():
                        seg = _np.asarray(seg, dtype=float)
                        if seg.ndim == 2 and seg.shape[1] >= 2:
                            vals.append(seg[:, 1])
                elif isinstance(coll, _PathColl):
                    off = coll.get_offsets()
                    if off is not None and len(off):
                        vals.append(_np.asarray(off)[:, 1])
            except Exception:
                continue
        for line in ax.get_lines():
            vals.append(_np.asarray(line.get_ydata(), dtype=float))
        if not vals:
            return True
        flat = _np.concatenate([_np.asarray(v, dtype=float).ravel() for v in vals])
        flat = flat[_np.isfinite(flat)]
        if flat.size and flat.min() <= 0:
            warnings.warn(
                f"y_scale='log' requested but the {context or 'figure'} contains "
                f"non-positive values (min {flat.min():.4g}); falling back to a "
                "linear y-axis for this figure.", stacklevel=2)
            return False
        return True

    def _resolve_covariate_terms(self):
        """Turn expression terms in options.covariate and options.formula into
        generated column names, registered on the options.

        The registry lives on the options object, not on this instance, because
        the options are normalised more than once and are deep-copied for each
        dependent variable and each split level; a second pass finds only
        registered names and leaves them alone.
        """
        from ._terms import expand, rewrite_formula
        o = self.options
        registry = dict(getattr(o, '_cov_terms', {}))
        covs = list(o.covariate or [])
        if o.formula:
            if getattr(o, '_formula_written', None) is None:
                object.__setattr__(o, '_formula_written', o.formula)
            new_formula, entries, registry, caret = rewrite_formula(o.formula, registry)
            if caret:
                warnings.warn(
                    "In kbstatpy formulas '^' on a single numeric variable is a "
                    "power and does NOT follow R's formula syntax: 'z^2' fits the "
                    "polynomial z + z^2 (powers of centred z), where R would read "
                    "it as z alone. '(a + b)^2' keeps its R meaning. The formula "
                    f"passed to R is: {new_formula}", stacklevel=4)
            o.formula = new_formula
            covs += [e for e in entries if e not in covs]
        columns, registry, notes = expand(covs, registry)
        for line in notes:
            print(f'Polynomial covariate         : {line}')
        o.covariate = columns
        object.__setattr__(o, '_cov_terms', registry)
        for col, term in registry.items():
            self._display_names.setdefault(col, term.label)
        factors = set(o.x if isinstance(o.x, list) else self._split_csv(o.x or ''))
        on_factor = sorted({t.label for t in registry.values() if t.var in factors})
        if on_factor:
            raise ValueError(
                f"{', '.join(on_factor)}: powers and functions apply to numeric "
                "covariates only, and the variable is a factor in options.x. A "
                "factor's levels already allow any pattern of means.")

    def _build_covariate_terms(self):
        """Compute the generated covariate columns in the data.

        After _scale_covariates, so a power is built from the z-score of its
        variable when the covariates are scaled (centred either way), while a
        transform such as log(z) is taken of the raw values and then scaled
        itself. After the constraints, so the centring describes the analysed
        sample.
        """
        terms = getattr(self.options, '_cov_terms', {}) or {}
        self._built_terms = []
        if self.data is None:
            return
        for col, t in terms.items():
            if col not in (self.options.covariate or []):
                continue
            if t.var not in self.data.columns:
                raise ValueError(f"covariate term {t.label!r}: column {t.var!r} "
                                 "is not in the data")
            if not pd.api.types.is_numeric_dtype(self.data[t.var]):
                raise ValueError(
                    f"covariate term {t.label!r}: {t.var!r} is not numeric. "
                    "Powers and functions apply to numeric covariates only.")
            if col in self.data.columns:
                raise ValueError(
                    f"covariate term {t.label!r} is fitted as column {col!r}, and "
                    "the data already has a column of that name. Rename it.")
            raw = self._covariate_originals.get(t.var, self.data[t.var]).astype(float)
            if t.kind == 'power':
                base = (self.data[t.var] if t.var in self._scaled_covariates
                        else raw - raw.mean())
                self.data[col] = base ** t.power
            else:
                with np.errstate(all='ignore'):
                    vals = np.asarray(t.function()(raw.to_numpy()), dtype=float)
                bad = np.isfinite(raw.to_numpy()) & ~np.isfinite(vals)
                if bad.any():
                    eg = ', '.join(f'{v:g}' for v in pd.unique(raw[bad])[:3])
                    raise ValueError(
                        f"covariate term {t.label!r} is undefined for {int(bad.sum())} "
                        f"value(s) of {t.var!r} (e.g. {eg}). Restrict the data with "
                        "options.constraints or choose another transform.")
                self.data[col] = vals
                sd = float(self.data[col].std())
                if self.options.scale_covariates and np.isfinite(sd) and sd > 0:
                    self._covariate_originals[col] = self.data[col].copy()
                    self.data[col] = (self.data[col] - self.data[col].mean()) / sd
                    self._scaled_covariates.append(col)
            self._built_terms.append(t)

    def _resolve_synonyms(self):
        """Copy any alternative option spelling onto its canonical option.

        A dataclass takes any attribute assignment, so an unrecognised spelling
        would otherwise be stored and silently ignored -- the option would simply
        appear not to work. Both spellings are supported equally, so neither
        warns; the alias is cleared once copied, which keeps the second call
        (_normalize_options runs on both run() and fit()) a no-op.
        """
        o = self.options
        for alias, canon in _OPTION_SYNONYMS.items():
            val = getattr(o, alias, None)
            if val is None:
                continue
            cur = getattr(o, canon, None)
            if cur not in ('', None, [], {}) and cur != val:
                raise ValueError(
                    f"options.{alias} and options.{canon} are the same option, "
                    f"but were set to different values ({val!r} and {cur!r}). "
                    "Set only one of them.")
            setattr(o, canon, val)
            setattr(o, alias, None)

    def _normalize_options(self):
        """Normalize comma-separated string options to lists and resolve paths."""
        o = self.options
        self._resolve_synonyms()
        self._refuse_trial_options()
        # Several inputs: a list, or parts separated by ';'. Each part is
        # resolved on its own; a single path is left exactly as before.
        if isinstance(o.in_file, (list, tuple)):
            o.in_file = [self._resolve_path(str(p).strip()) for p in o.in_file
                         if str(p).strip()]
        elif isinstance(o.in_file, str) and ';' in o.in_file:
            o.in_file = '; '.join(self._resolve_path(p.strip())
                                  for p in o.in_file.split(';') if p.strip())
        else:
            o.in_file = self._resolve_path(o.in_file)
        o.out_dir = self._resolve_path(o.out_dir)

        # A formula already names its dependent variable, so options.y need not
        # repeat it. Without this, a formula-only run found no y, iterated over
        # an empty list of dependent variables, and therefore fitted nothing,
        # wrote nothing and warned about nothing -- the analysis simply did not
        # happen, silently. Setting options.y as well still wins, and
        # _validate_options_vs_formula reports it if the two disagree.
        self._lift_formula_cbind()
        self._lift_formula_shift()
        self._refuse_numeric_terms()
        if o.formula:
            _fy = self._formula_y_name(o.formula)
            if _fy and not self._is_y_placeholder(_fy):
                # The formula names a real column, so it pins the outcome and
                # any list in options.y would otherwise fit this one model once
                # per entry, under the wrong labels.
                if o.y and self._split_csv(o.y) != [_fy]:
                    warnings.warn(
                        f"options.formula fits '{_fy}', so options.y="
                        f"{o.y!r} is ignored. Write the left-hand side as "
                        f"'{self._Y_PLACEHOLDER} ~ ...' to fit each of them.",
                        stacklevel=2)
                o.y = _fy
            elif not o.y:
                o.y = _fy or ''
        # correlation_control joined this late: it was added with its splitting
        # done inline in correlate(), never here, so it was the one list-valued
        # option that kept whatever spelling it was given. The inline handling
        # stays, since it also covers a direct correlate() call.
        for attr in ('x', 'slope', 'covariate', 'correlation_control',
                     'correlation_target', 'ordered'):
            v = getattr(o, attr)
            if isinstance(v, str):
                setattr(o, attr, self._split_csv(v))
        # Covariate terms that are expressions of one column -- z^2, log(w) --
        # become generated columns, here in the options and in _build_terms
        # in the data; see _terms.py for what each expression means. Before
        # the formula backfill, so the base variables of a formula's powers are
        # known to be covariates and are not cast to factors.
        self._lift_formula_offset()
        self._resolve_covariate_terms()
        # A formula names the factors and grouping variables too. Fill them in
        # here, not first in fit(): the categorical cast runs before fit(), and
        # with options.x still empty it skipped the formula's factors, so
        # x_order was never applied and levels came out in data order.
        if o.formula:
            self._backfill_options_from_formula(o.formula)
        self._resolve_nested()
        self._normalize_x_within()
        self._normalize_per_y_options()
        self._normalize_wide2long()
        self._normalize_curve()
        self._normalize_baseline()
        self._normalize_slope_by()
        try:
            o.alpha = float(o.alpha)
        except (TypeError, ValueError):
            raise ValueError(f'options.alpha must be a number, not {o.alpha!r}.') from None
        if not 0 < o.alpha < 1:
            raise ValueError(f'options.alpha must lie between 0 and 1, not {o.alpha:g}.')
        # The US spelling of effect_labels' 'centred', resolved before the
        # validation below, whose table holds the canonical values only.
        if str(o.effect_labels or '').strip().lower() == 'centered':
            o.effect_labels = 'centred'
        # Enumerated options: one lower-casing and one validation for all of them.
        # An empty value is left alone, since several read it as "use the
        # default"; anything else must be a value the option actually takes,
        # because silently ignoring it is how a typo becomes a different model.
        # A per-y distribution is a list, and each entry is checked the same way.
        def _enum(name, raw, allowed):
            val = str(raw if raw is not None else '').strip().lower()
            if not val:
                return raw
            if val not in allowed:
                raise ValueError(
                    f"{name} must be one of: {', '.join(allowed)} "
                    f"(got {raw!r})")
            return val
        # glmmTMB's spelling of the family, accepted as a synonym and resolved
        # first, so Summary.txt has one name whichever was written.
        def _bb(v):
            return ('beta_binomial' if isinstance(v, str)
                    and v.strip().lower() == 'betabinomial' else v)
        o.distribution = ([_bb(v) for v in o.distribution]
                          if isinstance(o.distribution, list) else _bb(o.distribution))
        for _name, _allowed in _ENUM_OPTIONS.items():
            _raw = getattr(o, _name)
            if isinstance(_raw, list):
                setattr(o, _name, [_enum(_name, v, _allowed) for v in _raw])
            else:
                setattr(o, _name, _enum(_name, _raw, _allowed))
        if o.effect_labels in ('', None):
            o.effect_labels = 'cohen'
        # link goes to R as a name; lower-case it, but do not enumerate -- the
        # set depends on the family and R has the authoritative list.
        if isinstance(o.link, str):
            o.link = o.link.strip().lower()
        elif isinstance(o.link, list):
            o.link = [v.lower() for v in o.link]
        # y_correction: normalize to lowercase, validate against the allowed set.
        yc = o.y_correction
        o.y_correction = (yc or 'none').strip().lower()
        if o.y_correction in ('', 'none'):
            o.y_correction = 'none'
        elif o.y_correction not in _Y_CORRECTION_MAP:
            raise ValueError(
                "y_correction must be one of: none, bonferroni, holm, FDR, "
                f"FDR_correlated (got {yc!r})")
        sc = o.split_correction
        o.split_correction = (sc or 'none').strip().lower()
        if o.split_correction in ('', 'none'):
            o.split_correction = 'none'
        elif o.split_correction not in _Y_CORRECTION_MAP:
            raise ValueError(
                "split_correction must be one of: none, bonferroni, holm, FDR, "
                f"FDR_correlated (got {sc!r})")
        o.split = str(o.split or '').strip()
        if o.split_correction != 'none' and not o.split:
            raise ValueError("split_correction needs options.split: it corrects "
                             "across the levels of that column")
        # posthoc_family: scope of the family posthoc_correction is applied over.
        # Resolved here rather than at the point of use because _pairwise_for
        # runs inside a broad try/except -- a ValueError raised there would not
        # surface as an error, it would silently cost the whole post-hoc table.
        pf = o.posthoc_family
        o.posthoc_family = (pf or 'cell').strip().lower()
        if o.posthoc_family not in _POSTHOC_FAMILIES:
            raise ValueError(
                "posthoc_family must be one of: cell, pooled, cross "
                f"(got {pf!r})")
        # posthoc_contrasts / posthoc_reference: resolved here for the same
        # reason as posthoc_family (_pairwise_for swallows errors).
        pc = o.posthoc_contrasts
        o.posthoc_contrasts = str(pc or 'pairwise').strip().lower().replace('_', '.')
        if o.posthoc_contrasts not in _POSTHOC_CONTRASTS:
            raise ValueError("posthoc_contrasts must be one of: pairwise, revpairwise, "
                             f"trt.vs.ctrl (got {pc!r})")
        if isinstance(o.posthoc_reference, dict):
            ref = {str(k).strip(): str(v).strip() for k, v in o.posthoc_reference.items()}
        else:
            ref = {}
            for part in str(o.posthoc_reference or '').split(','):
                part = part.strip()
                if not part:
                    continue
                if '=' in part:
                    f, lev = (q.strip() for q in part.split('=', 1))
                    ref[f] = lev
                else:
                    ref[None] = part
        self._posthoc_ref = ref
        if ref and o.posthoc_contrasts != 'trt.vs.ctrl':
            warnings.warn("posthoc_reference is used only with posthoc_contrasts = "
                          f"'trt.vs.ctrl' (posthoc_contrasts is {o.posthoc_contrasts!r}); "
                          "ignored.", stacklevel=2)
        o.scale_covariates = _as_flag(o.scale_covariates, 'scale_covariates')
        # test_value: None (test against 0 on the fitted scale) or a number in
        # the units of y. Checked here, not where it is used, so a typo fails
        # before the fit rather than after it.
        _tv = o.test_value
        if _tv is None or (isinstance(_tv, str) and _tv.strip().lower() in ('', 'none')):
            o.test_value = None
        else:
            try:
                o.test_value = float(_tv)
            except (TypeError, ValueError):
                raise ValueError(f"test_value must be a number or None (got {_tv!r})")
        _pc = str(o.posthoc_correction or 'none').strip().lower()
        if o.posthoc_family == 'pooled' and _pc not in _POSTHOC_ADJUST_MAP:
            warnings.warn(
                f"posthoc_correction={o.posthoc_correction!r} is an exact "
                "within-family method and has no pooled form across cells; "
                "falling back to posthoc_family='cross' (corrected within each "
                "cell, then Bonferroni across them).", stacklevel=2)
            o.posthoc_family = 'cross'
        # run() and fit() both normalise, so the advice is gated on a flag rather
        # than repeated once per call.
        if (o.posthoc_family != 'cell' and _pc == 'none'
                and not self._posthoc_family_warned):
            warnings.warn(
                f"posthoc_family={o.posthoc_family!r} has no effect while "
                "posthoc_correction='none'.", stacklevel=2)
        self._posthoc_family_warned = True
        # show_emm_lines: off, on, or on with an explicit line style. Accepts
        # False/True, their string spellings ('true'/'false'), and any style in
        # _EMM_LINE_STYLES. Normalises to False or to the style string the
        # lines are drawn with, so the one option is both the flag and the style
        # (it is therefore no longer a bool once normalised). Note 'none' switches
        # the lines off, as with the other display options -- it is not
        # matplotlib's 'none' meaning "draw the line invisibly". Anything else is
        # a typo worth failing on rather than silently reading as truthy.
        pl = _as_flag(o.show_emm_lines, 'show_emm_lines', _EMM_LINE_STYLES)
        o.show_emm_lines = _EMM_LINE_DEFAULT if pl is True else pl
        o.show_group_size = _as_flag(o.show_group_size, 'show_group_size')
        # The older flags go through the same parser. They used to be read as raw
        # truthiness, so remove_outliers_prefit='off' -- a non-empty string --
        # switched outlier removal ON; now it means off, and a typo raises.
        # slope_correlated keeps its third value: 'auto' is a real mode, not a
        # spelling of on or off. Its consumers compare with `is not False` and
        # `== 'auto'`, both of which need exactly True / False / 'auto' here.
        for _flag in ('remove_outliers_prefit', 'remove_outliers_postfit',
                      'model_comparison', 'save_script'):
            setattr(o, _flag, _as_flag(getattr(o, _flag), _flag))
        o.slope_correlated = _as_flag(o.slope_correlated, 'slope_correlated',
                                      {'auto': 'auto'})
        o.correlation_partial = _as_flag(o.correlation_partial, 'correlation_partial',
                                         {'auto': 'auto'})
        if o.correlation_correction in ('', None):
            o.correlation_correction = 'holm'
        o.table_out = self._table_formats(o.table_out)
        # random_test: a list of tests, each a list of grouping terms dropped
        # together ('a + b' is one joint test), or 'all'. random_estimates: a
        # list of single terms, or 'all'. Idempotent, like the rest, since run()
        # and fit() both normalise.
        o.random_test = _ranef.parse_term_list(o.random_test, allow_joint=True)
        o.random_estimates = _ranef.parse_term_list(o.random_estimates, allow_joint=False)
        # y_scale: normalize + validate ('linear' | 'log')
        ys = (o.y_scale or 'linear')
        o.y_scale = str(ys).strip().lower() or 'linear'
        if o.y_scale not in ('linear', 'log'):
            raise ValueError(f"y_scale must be 'linear' or 'log' (got {ys!r})")
        # interaction: a flat comma-separated string becomes a flat list (single interaction pair)
        # interaction: 'auto' / 'all' / an integer order describe a STRUCTURE, so
        # they are resolved before the comma split that turns a list of factor
        # names into a list. 'auto' and 'all' are therefore reserved names.
        _ia = o.interaction
        if isinstance(_ia, bool):
            raise ValueError(
                "interaction must be factor names, an integer order, 'auto' or "
                f"'all' (got {_ia!r})")
        if isinstance(_ia, int):
            if _ia < 1:
                raise ValueError(
                    f"interaction as an order must be 1 or more (got {_ia!r}); "
                    "1 is the additive model, same as ''")
            o.interaction = _ia
        elif isinstance(_ia, str) and _ia.strip().lower() in ('auto', 'all'):
            o.interaction = _ia.strip().lower()
            _clash = [f for f in (o.x or [])
                      if str(f).strip().lower() in ('auto', 'all')]
            if _clash:
                raise ValueError(
                    f"Fixed-effect factor(s) {_clash} use a name reserved by "
                    "options.interaction ('auto'/'all'). Please rename them.")
        elif isinstance(_ia, str):
            o.interaction = self._split_csv(_ia)
        # y_units / x_units: normalize to list, matched positionally to y / x variables
        if isinstance(o.y_units, str):
            o.y_units = self._split_csv_positional(o.y_units)
        if isinstance(o.x_units, str):
            o.x_units = self._split_csv_positional(o.x_units)
        if isinstance(o.correlation, str):
            o.correlation = self._split_csv(o.correlation)
        # x_order: parse 'var: l1, l2; var2: l1, l2' string into dict
        if isinstance(o.x_order, str):
            result = {}
            for part in o.x_order.split(';'):
                part = part.strip()
                if ':' in part:
                    var, levels = part.split(':', 1)
                    result[var.strip()] = [l.strip() for l in levels.split(',') if l.strip()]
            o.x_order = result
        # rename: parse string into level renames (dict) and variable display names.
        # Two forms per semicolon-separated entry:
        #   'cyl -> cylinder'         — variable rename (no colon) → _display_names
        #   'cyl: 4 -> 4 cyl, ...'   — level rename (has colon)   → options.rename dict
        if isinstance(o.rename, str):
            level_renames = {}
            for part in o.rename.split(';'):
                part = part.strip()
                if not part:
                    continue
                if ':' in part:
                    # Level rename
                    var, pairs_str = part.split(':', 1)
                    mapping = {}
                    for pair in pairs_str.split(','):
                        if '->' in pair:
                            orig, renamed = pair.split('->', 1)
                            mapping[orig.strip()] = renamed.strip()
                    # Merged, not replaced: 'g: 0 -> Young; g: 1 -> Old' kept only
                    # the last entry, and level 0 stayed unrenamed without a word.
                    level_renames.setdefault(var.strip(), {}).update(mapping)
                elif '->' in part:
                    # Variable display rename
                    orig, renamed = part.split('->', 1)
                    self._display_names[orig.strip()] = renamed.strip()
            o.rename = level_renames
        # Remap x_order keys: allow display names as well as original column names.
        # _display_names maps original → display; invert it to resolve display → original.
        if isinstance(o.x_order, dict) and self._display_names:
            inv = {v: k for k, v in self._display_names.items()}
            o.x_order = {inv.get(k, k): v for k, v in o.x_order.items()}
        # data_outliers governs how rows excluded from the data are shown in the
        # data plot. It takes 'plot' | 'text' | 'none'; 'hide' and 'off' are
        # accepted spellings of 'none', and unknown values fall back to 'text'.
        # show_outliers (<= 1.10.0) is the old name for it and still wins if set.
        if o.show_outliers is not None:
            warnings.warn(
                "options.show_outliers is deprecated; use data_outliers instead.",
                DeprecationWarning, stacklevel=2)
            o.data_outliers = o.show_outliers
            o.show_outliers = None
        v = str(o.data_outliers or 'text').strip().lower()
        if v in ('plot', 'text'):
            o.data_outliers = v
        elif v in ('hide', 'off', 'none'):
            o.data_outliers = 'none'
        else:
            # Was a silent fall back to 'text', which is how a typo turned into
            # a plot that quietly did not show what was asked for.
            raise ValueError(
                "data_outliers must be one of: text, plot, none ('hide' and "
                f"'off' also mean none) (got {o.data_outliers!r})")

    def _normalize_per_y_options(self):
        """Resolve the options that may take one value per dependent variable.

        A list is matched to y by position, as y_units is; a single value
        applies to every y. A list whose entries all agree is a single value,
        so after this a list means the values really differ, and has one entry
        per y. These are what changes between the outcomes of one study in
        practice: a count, a binary and a continuous outcome side by side, the
        count analysed on its own subset of trials, with its exposure as an
        offset, a correlation on Fisher's z scale. The MATLAB kbstat took the first three the same way.
        """
        o = self.options
        n_y = len(self._split_csv(o.y)) if o.y else 0
        for name in _PER_Y_OPTIONS:
            val = getattr(o, name)
            if isinstance(val, tuple):
                val = list(val)
            # A comma never belongs to a distribution or link name, so a
            # comma-separated string is a per-y list there. A constraint, an
            # offset or a transform can contain one (`limb in ["sl", "wl"]`,
            # `pmax(t, 1)`), so for them only a list is.
            if isinstance(val, str) and name in ('distribution', 'link', 'binomial_n') and ',' in val:
                val = val.split(',')
            if not isinstance(val, list):
                continue
            val = ['' if v is None else str(v).strip() for v in val]
            if len(val) not in (1, n_y):
                raise ValueError(
                    f"options.{name} has {len(val)} entries but options.y has "
                    f"{n_y}. Give one entry per dependent variable, matched by "
                    "position, or a single value for all of them.")
            setattr(o, name, val[0] if len(set(val)) == 1 else val)
        # The correlation analysis runs once, on one set of rows, so it has no
        # way to choose between per-y constraints.
        if isinstance(o.constraints, list) and o.correlation:
            raise ValueError(
                "options.constraints differs between the dependent variables, "
                "so it does not say which rows the correlation analysis should "
                "use. Run the correlation analysis in a separate Kbstat with a "
                "single constraint.")

    def _lift_formula_offset(self):
        """Move offset() terms of options.formula into options.offset."""
        from ._terms import split_offsets
        o = self.options
        if not o.formula:
            return
        formula, lifted = split_offsets(o.formula)
        if not lifted:
            return
        if getattr(o, '_formula_written', None) is None:
            object.__setattr__(o, '_formula_written', o.formula)
        if o.offset not in ('', None) and o.offset != lifted:
            raise ValueError(
                f"options.formula has the offset {lifted!r} and options.offset "
                f"is {o.offset!r}. Set the offset in one place only.")
        o.formula, o.offset = formula, lifted

    #: R's left-hand side for successes out of n: cbind(y, n - y).
    _CBIND_LHS = re.compile(
        r'^\s*cbind\s*\(\s*([A-Za-z_.][A-Za-z0-9_.]*)\s*,\s*'
        r'([A-Za-z_.][A-Za-z0-9_.]*|\d+)\s*-\s*\1\s*\)\s*~')

    #: A constant shift of the outcome on the left: y - 40, (y - 40), I(y - 40),
    #: or the same with +. Brackets are checked for balance after the match.
    _SHIFT_LHS = re.compile(
        r'^\s*(?:I\s*\(|\()?\s*([A-Za-z_.][A-Za-z0-9_.]*)\s*([-+])\s*'
        r'((?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)\s*\)?\s*~')

    #: Option names that kbstatpy does not have and that would otherwise be
    #: accepted without a word (KbstatOptions takes any attribute), with what
    #: to use instead. The MATLAB kbstat's options.trial nested a trial
    #: variable in the subject (its alias nested is kbstatpy's option, for
    #: the factor that should be nested); 'trials' is the near miss of
    #: binomial_n, which means something else entirely.
    _REFUSED_OPTIONS = {
        'trial':  "a factor nested in the subject is options.nested, and "
                  "with several trials per subject and condition it is the "
                  "condition that is nested (nested = 'session'), not the "
                  "trial number",
        'trials': "a factor nested in the subject is options.nested, and "
                  "with several trials per subject and condition it is the "
                  "condition that is nested (nested = 'session'), not the "
                  "trial number",
    }

    def _refuse_trial_options(self):
        """Stop on options.trial / trials rather than ignore them.

        Set from MATLAB habit, they were silently dropped and the trials fitted
        as independent rows, the pseudo-replication the option existed to
        prevent. Refused, with both things the name could have meant.
        """
        for name, hint in self._REFUSED_OPTIONS.items():
            val = getattr(self.options, name, None)
            if val is None or (isinstance(val, str) and not val.strip()):
                continue
            raise ValueError(
                f"options.{name} is not a kbstatpy option: {hint}. The number of "
                "trials of a binomial outcome (y successes out of n) is "
                "options.binomial_n.")

    def _nesting_in_id(self):
        """(outer, inner) of the nesting id already holds, or None.

        Reads both of lme4's spellings: 'subject/session', and the expanded
        'subject, subject:session' that a formula with (1 | subject) +
        (1 | subject:session) leaves in options.id.
        """
        groups = self._id_groups()
        if not groups:
            return None
        g0 = groups[0]
        if '/' in g0:
            outer, inner = g0.split('/', 1)
            return outer.strip(), inner.strip()
        for g in groups[1:]:
            if g.replace(' ', '').startswith(g0.replace(' ', '') + ':'):
                return g0, g.split(':', 1)[1].strip()
        return None

    def _resolve_nested(self):
        """Write options.nested into options.id, or read it back from there.

        nested is a spelling of id = 'subject/<factor>', not a second
        mechanism: once it is in id, the formula, the categorical cast, the
        missing-value drop and the checks all treat it as they treat id. Runs
        on every normalisation, so it must accept its own result.
        """
        o = self.options
        nv = o.nested
        if nv is None or isinstance(nv, bool):
            nv = ''
        if not isinstance(nv, str):
            raise ValueError(f"options.nested must be the name of a factor, not {nv!r}.")
        nv = nv.strip()
        if ',' in nv:
            raise ValueError(
                f"options.nested = {nv!r}: name one factor (or one combination "
                "such as 'condition:time'). Several separate nested terms are "
                "written out in options.id or options.formula.")
        have = self._nesting_in_id()
        if not nv:
            o.nested = have[1] if have else ''
            return
        groups = self._id_groups()
        if not groups:
            raise ValueError(
                f"options.nested = {nv!r} is nested in the grouping factor of "
                "options.id, which is not set. Set id = 'subject' (or whatever "
                "identifies the units measured repeatedly).")
        if have:
            if have[1].replace(' ', '') != nv.replace(' ', ''):
                where = 'options.formula' if o.formula else 'options.id'
                raise ValueError(
                    f"{where} nests {have[1]!r} in {have[0]!r} and options.nested "
                    f"is {nv!r}. Set the nesting in one place only.")
            o.nested = nv
            return
        if o.formula:
            raise ValueError(
                f"options.nested = {nv!r}, but options.formula decides the random "
                f"part and has no ({groups[0]} | ...) nesting. Write "
                f"(1 | {groups[0]}/{nv}) in the formula, or leave nested out.")
        o.id = ', '.join([f'{groups[0]}/{nv}'] + groups[1:])
        o.nested = nv

    def _normalize_x_within(self):
        """options.x_within -> 'auto', [] (off) or a list of factors of x.

        Only the parts that need no data are checked here; which factors are
        within, and which of their terms have replicates, is decided in
        _resolve_x_within at fit time, from the rows actually fitted.
        """
        o = self.options
        v = o.x_within
        if v is None or v is False:
            v = ''
        if isinstance(v, str):
            t = v.strip()
            if t.lower() == 'auto':
                o.x_within = 'auto'
                return
            if t.lower() in ('', 'none'):
                o.x_within = []
                return
            v = self._split_csv(t)
        try:
            names = [str(f).strip() for f in v if str(f).strip()]
        except TypeError:
            raise ValueError(f"options.x_within must be 'auto', 'none' or factor names, "
                             f"not {v!r}.") from None
        if names and o.formula:
            raise ValueError(
                "options.x_within adds random terms, but options.formula writes the "
                "random part itself. Put (1 | subject:A) terms in the formula, or "
                "leave the formula out.")
        if names and not self._id_groups():
            raise ValueError("options.x_within needs options.id: the within factors "
                             "vary within its units.")
        x = list(o.x or [])
        bad = [f for f in names if x and f not in x]
        if bad:
            raise ValueError(f"options.x_within names {', '.join(bad)}, which "
                             f"{'is' if len(bad) == 1 else 'are'} not in options.x.")
        o.x_within = names

    def _id_unit(self):
        """The column of the first grouping factor ('subject' of 'subject/session')."""
        groups = self._id_groups()
        return re.split(r'[/:]', groups[0])[0].strip() if groups else None

    @staticmethod
    def _fixed_term_sets(formula):
        """The fixed-effect terms of a formula as sets of variable names, read
        by R's terms() so A * B, A:B and (A + B)^2 all count alike."""
        rhs = formula.split('~', 1)[1] if '~' in formula else formula
        rhs = re.sub(r'(diag)?\([^()]*\|[^()]*\)', '', rhs)
        rhs = re.sub(r'\+\s*(\+\s*)+', '+ ', rhs).strip().strip('+').strip() or '1'
        try:
            labels = list(ro.r(f'function() attr(terms(~ {rhs}), "term.labels")')())
        except Exception:
            return set()
        return {frozenset(t.split(':')) for t in labels}

    def _resolve_x_within(self, data, fixed=None):
        """Decide the within-factor random terms for this fit.

        Sets self._x_within_terms (grouping terms such as 'subject:A') and
        self._x_within_info for Summary.txt. A term is added for every
        non-empty combination of within factors whose unit x combination cells
        hold more than one row; the combination of all within factors with one
        row per cell is the residual and is left out, as in a repeated-measures
        ANOVA with one value per cell.
        """
        self._x_within_terms, self._x_within_info = [], None
        self._pseudo_rep = None
        o = self.options
        unit = self._id_unit()
        if o.formula or not unit or data is None or unit not in data.columns:
            return
        x = [f for f in (o.x or []) if f in data.columns]
        explicit = o.x_within != 'auto'
        cand = list(o.x_within) if explicit else x
        if not cand:
            self._pseudo_replication_check(data, unit, x)
            return
        rows = data
        if isinstance(o.y, str) and o.y in rows.columns:
            rows = rows[rows[o.y].notna()]
        within, between = [], []
        for f in cand:
            varies = bool((rows.groupby(unit, observed=True)[f].nunique() > 1).any())
            (within if varies else between).append(f)
        if explicit and between:
            raise ValueError(
                f"options.x_within names {', '.join(between)}, but "
                f"{'it does' if len(between) == 1 else 'they do'} not vary within any "
                f"{unit}: a between factor. Leave {'it' if len(between) == 1 else 'them'} "
                "out of x_within.")
        # Terms the id already has (nested = 'A' -> subject/A) are not added twice.
        have = set()
        for g in self._id_groups():
            parts = [p.strip() for p in re.split(r'[/:]', g)]
            if '/' in g:
                have.add(tuple(sorted(parts)))
            elif ':' in g:
                have.add(tuple(sorted(parts)))
        # A factor with a random slope on the unit already has its variation
        # between units modelled; a cell intercept on top would model it twice.
        sloped = set(o.slope or []) if isinstance(o.slope, (list, tuple)) else set()
        terms, residual = [], []
        for k in range(1, len(within) + 1):
            for combo in itertools.combinations(within, k):
                cols = [unit] + list(combo)
                if tuple(sorted(cols)) in have or sloped & set(combo):
                    continue
                if fixed is not None and frozenset(combo) not in fixed:
                    continue
                if int(rows.groupby(cols, observed=True).size().max()) > 1:
                    terms.append(':'.join(cols))
                else:
                    residual.append(':'.join(cols))
        self._x_within_terms = terms
        self._x_within_info = {'within': within, 'terms': terms, 'residual': residual,
                               'auto': not explicit}

    def _pseudo_replication_check(self, data, unit, x):
        """With x_within off: warn when the cells of the within factors hold
        several rows but no random term separates them (case (c), trials
        counted as independent units)."""
        self._pseudo_rep = None
        if not x:
            return
        within = [f for f in x
                  if bool((data.groupby(unit, observed=True)[f].nunique() > 1).any())]
        if not within:
            return
        if any(':' in g or '/' in g for g in self._id_groups()):
            return                       # the user wrote cell terms into id
        cols = [unit] + within
        if int(data.groupby(cols, observed=True).size().max()) <= 1:
            return
        self._pseudo_rep = within
        warnings.warn(
            f"Several rows per {unit} and {' x '.join(within)} cell, but no random term "
            f"for those cells (x_within is off): the repeated values count as independent "
            f"{unit} units and p comes out too small. Set x_within = 'auto', or average "
            "per cell.", stacklevel=2)

    def _check_nested_cells(self, family, data):
        """Refuse a nested term that has one row per cell, where it is the residual.

        With one measurement per subject and condition, the subject-condition
        intercept and the residual are the same quantity. lme4 then stops with
        "number of levels of each grouping factor must be < number of
        observations", which says nothing about the design; glmmTMB fits it
        for a family with a dispersion parameter (gamma, tweedie, ...), where
        it competes with that parameter and is not really estimated at all.
        Poisson and binomial with binomial_n have no free dispersion, so there
        the term is identified and takes up overdispersion; it is left alone.
        """
        if family == 'poisson' or (family == 'binomial'
                                   and _TRIALS_COL in data.columns
                                   and (data[_TRIALS_COL] > 1).any()):
            return
        y = self.options.y
        rows = data[data[y].notna()] if isinstance(y, str) and y in data.columns else data
        for g in self._id_groups():
            if '/' in g:
                outer, inner = g.split('/', 1)
                cols = [outer] + re.split(r':', inner)
            elif ':' in g:
                outer, inner = g.split(':', 1)
                cols = re.split(r':', g)
            else:
                continue
            cols = [c.strip() for c in cols]
            if not cols or not all(c in rows.columns for c in cols) or rows.empty:
                continue
            if int(rows.groupby(cols, observed=True).size().max()) > 1:
                continue
            outer, inner = outer.strip(), inner.strip()
            raise UnidentifiableRandomEffects(
                f"options.id = {self.options.id!r} gives every {outer}-{inner} "
                f"cell its own random intercept, but each cell has one row here, "
                f"so that intercept is the residual itself and cannot be "
                f"estimated. With one measurement per {outer} and {inner}, "
                f"id = {outer!r} is the model (the paired t-test or "
                f"repeated-measures ANOVA). Nesting is for several rows per cell, "
                f"e.g. several trials per {outer} and {inner}.")

    def _lift_formula_cbind(self):
        """Read cbind(y, n - y) on the left of options.formula into options.binomial_n.

        The way R writes successes out of n, and so the way it gets written
        here; left in the formula, y would be taken for a function call and the
        model would have no dependent variable. Only this exact shape is read:
        cbind(y, failures) with a separate failure column says nothing about n
        that the user could check, and is refused below rather than guessed at.
        """
        o = self.options
        if not o.formula or 'cbind' not in o.formula.partition('~')[0]:
            return
        m = self._CBIND_LHS.match(o.formula)
        if not m:
            raise ValueError(
                f"options.formula = {o.formula!r}: kbstatpy reads cbind() on the "
                "left only as cbind(y, n - y), y successes out of n trials. For "
                "anything else set options.y to the successes and "
                "options.binomial_n to n.")
        y, n = m.group(1), m.group(2)
        if o.binomial_n not in ('', None) and str(o.binomial_n).strip() != n:
            raise ValueError(
                f"options.formula has {n!r} trials and options.binomial_n is "
                f"{o.binomial_n!r}. Set the number of trials in one place only.")
        if getattr(o, '_formula_written', None) is None:
            object.__setattr__(o, '_formula_written', o.formula)
        o.formula = f'{y} ~' + o.formula[m.end():]
        o.binomial_n = int(n) if n.isdigit() else n

    def _lift_formula_shift(self):
        """Read a constant shift of the outcome, `(y - c) ~ ...`, as a shifted outcome.

        R fits `(y - 40) ~ 1` correctly as it stands, but kbstatpy takes the
        data, the plots and the labels from the column y, so the shift reached
        the model and nothing else: the plot showed the raw data (around 42)
        beside a model mean on the shifted scale (around 2). The formula is
        therefore rewritten to the bare outcome and the shift is applied to the
        column itself in _load_data, so model, plots and summary all see y - c.
        It is not turned into test_value: under a link or y_transform the two
        are different models (log(y - 40) is not log y), and with predictors the
        shift must stay in the fit too, e.g. to make a Gamma outcome positive.
        """
        o = self.options
        if not o.formula:
            return
        m = self._SHIFT_LHS.match(o.formula)
        if not m:
            return
        lhs = o.formula[:m.end() - 1]
        if lhs.count('(') != lhs.count(')'):
            return
        y, sign, num = m.group(1), m.group(2), float(m.group(3))
        if getattr(o, '_formula_written', None) is None:
            object.__setattr__(o, '_formula_written', o.formula)
        o.formula = f'{y} ~' + o.formula[m.end():]
        object.__setattr__(o, '_y_shift', num if sign == '+' else -num)

    def _refuse_numeric_terms(self):
        """Refuse a bare number among the fixed terms, such as `y ~ 40`.

        A number other than the intercept controls 0, 1 and -1 is not a model
        term in R, and kbstatpy read it as a variable called '40', which failed
        later with a message about a missing column. Writing it there is almost
        always an attempt to test the mean against that value, so say how.
        """
        o = self.options
        if not o.formula or '~' not in o.formula:
            return
        nums = [t for t in self._parse_formula(o.formula)['x']
                if re.fullmatch(r'(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?', t)]
        if nums:
            v = nums[0]
            raise ValueError(
                f"options.formula {o.formula!r}: the number {v} on the right is "
                "not a model term. To test the mean against "
                f"{v}, use y ~ 1 with options.test_value = {v}, or (y - {v}) ~ 1 "
                f"to model the outcome y - {v}.")

    def _check_offset(self, family, link):
        """Refuse an offset that cannot mean what was intended."""
        off = self.options.offset
        if not isinstance(off, str) or not off.strip():
            return
        off = off.strip()
        missing = [n for n in re.findall(r'[A-Za-z_.][A-Za-z0-9_.]*', off)
                   if n not in self.data.columns and n not in _R_MATH_FUNCTIONS]
        if missing:
            raise ValueError(
                f"options.offset = {off!r} reads {missing}, which are not "
                "columns of the data.")
        # Scaling would hand the offset z-scores, whose log is undefined for
        # half of them and which in any case are no longer the exposure.
        scaled = [v for v in self._offset_vars() if v in (self.options.covariate or [])]
        if scaled and self.options.scale_covariates:
            raise ValueError(
                f"{scaled} is both a covariate and in options.offset, and "
                "covariates are scaled to z-scores, which the offset would then "
                "read. Set scale_covariates = False to use it in both.")
        # The offset is on the link scale, so under a log link a bare exposure
        # column multiplies the count by e^duration rather than by duration.
        log_link = link == 'log' or (link in ('', 'default')
                                     and family in ('poisson', 'nbinom2', 'tweedie'))
        if log_link and re.fullmatch(r'[A-Za-z_.][A-Za-z0-9_.]*', off):
            warnings.warn(
                f"options.offset = {off!r} is added on the log scale. For a rate "
                f"per unit of {off}, write offset = 'log({off})'.", stacklevel=3)

    def _offset_note(self):
        """Summary lines on the offset: what it does, and the exposure the
        estimated means refer to, which emmeans chooses and the table omits."""
        off = self.options.offset
        if not isinstance(off, str) or not off.strip() or self.model is None:
            return []
        off = off.strip()
        lines = [f'  Offset {off}: added with its coefficient fixed at 1, so the',
                 '  model is one of y per unit of exposure. Ratios, t and p do not',
                 '  depend on the exposure; the estimated means and their difference',
                 '  are for the reference value below.']
        r_obj = getattr(self.model, 'r_model', getattr(self.model, 'model_obj', None))
        try:
            ref = float(ro.r('function(m) mean(emmeans::ref_grid(m)@grid[[".offset."]])')(r_obj)[0])
        except Exception:
            return lines
        if not np.isfinite(ref):
            return lines
        m = re.fullmatch(r'log\s*\(\s*([A-Za-z_.][A-Za-z0-9_.]*)\s*\)', off)
        lines.append(f'  Reference offset: {ref:.4g}'
                     + (f', i.e. {self._disp(m.group(1))} = {np.exp(ref):.4g}' if m else ''))
        return lines

    def _offset_vars(self):
        """The data columns the offset expression reads."""
        off = self.options.offset
        if not isinstance(off, str) or not off.strip() or self.data is None:
            return []
        names = re.findall(r'[A-Za-z_.][A-Za-z0-9_.]*', off)
        return [n for n in dict.fromkeys(names) if n in self.data.columns]

    def _trials_spec(self):
        """options.binomial_n as ('column', name), ('constant', n), or None."""
        tr = self.options.binomial_n
        if tr is None or isinstance(tr, bool):
            if tr is True:
                raise ValueError("options.binomial_n must be a column name or a number, not True.")
            return None
        if isinstance(tr, str):
            tr = tr.strip()
            if not tr:
                return None
            if self.data is not None and tr in self.data.columns:
                return ('column', tr)
            try:
                tr = float(tr)
            except ValueError:
                raise ValueError(
                    f"options.binomial_n = {tr!r} is neither a column of the data nor "
                    "a number.") from None
        try:
            n = float(tr)
        except (TypeError, ValueError):
            raise ValueError(f"options.binomial_n must be a column name or a number, "
                             f"not {tr!r}.") from None
        if not (np.isfinite(n) and n >= 1 and n == int(n)):
            raise ValueError(f"options.binomial_n = {tr!r}: the number of trials must "
                             "be a whole number of at least 1.")
        return ('constant', int(n))

    def _apply_trials(self):
        """Make y the proportion of successes and keep n for the fit's weights.

        glmmTMB fits a binomial (or beta-binomial) of y successes out of n
        identically from cbind(y, n - y) and from the proportion y/n with
        weights n -- same likelihood, estimates and DHARMa residuals. The
        second form is the one taken, because it leaves the formula's left-hand
        side the plain y that every other part of the package parses, and
        because the proportion is what the statistics table, the data plots and
        the fitted values should show: a count of 7 means nothing until one
        knows whether it was out of 8 or out of 20.

        Checked here, before R sees them, since glmmTMB accepts a count above n
        or a fractional count with at most a warning and fits nonsense.
        """
        spec = self._trials_spec()
        fam = self._family()
        if spec is None:
            if fam == 'betabinomial':
                raise ValueError(
                    "distribution = 'beta_binomial' needs options.binomial_n, the "
                    "number of trials n of which y counts the successes. With a "
                    "binary y (n = 1) the extra-binomial variance it estimates "
                    "cannot be told apart from the mean, so the model is not "
                    "identified; use 'binomial'.")
            return
        if fam not in ('binomial', 'betabinomial'):
            raise ValueError(
                f"options.binomial_n is set, which makes y a count of successes out "
                f"of n, but distribution is {self.options.distribution!r}. Use "
                "'binomial' or 'beta_binomial'.")
        if self.options.y_transform:
            raise ValueError("options.binomial_n and options.y_transform cannot be "
                             "combined: y is a count of successes, modelled on the "
                             "logit (link) scale of its proportion.")
        y = self.options.y
        d = self.data
        k = pd.to_numeric(d[y], errors='coerce')
        if (k.isna() & d[y].notna()).any():
            raise ValueError(f"options.binomial_n is set, so {y!r} must be a count of "
                             "successes, but it holds values that are not numbers.")
        if spec[0] == 'column':
            n = pd.to_numeric(d[spec[1]], errors='coerce')
            label = repr(spec[1])
        else:
            n = pd.Series(float(spec[1]), index=d.index)
            label = str(spec[1])
        present = k.notna()
        problems = []
        if (present & n.isna()).any():
            problems.append(f"{int((present & n.isna()).sum())} row(s) have y but no "
                            "number of trials")
        nn = n[present & n.notna()]
        if ((nn < 1) | (nn != np.round(nn))).any():
            problems.append("the number of trials must be a whole number of at "
                            f"least 1 (found {nn[(nn < 1) | (nn != np.round(nn))].iloc[0]:g})")
        kk = k[present]
        if ((kk < 0) | (kk != np.round(kk))).any():
            problems.append("y must be a whole number of successes, 0 or more (found "
                            f"{kk[(kk < 0) | (kk != np.round(kk))].iloc[0]:g})")
        over = present & n.notna() & (k > n)
        if over.any():
            i = over.idxmax()
            problems.append(f"{int(over.sum())} row(s) have more successes than "
                            f"trials (e.g. y = {k[i]:g} of n = {n[i]:g})")
        if problems:
            raise ValueError(f"options.binomial_n = {label} for y = {y!r}: "
                             + '; '.join(problems) + '.')
        if fam == 'betabinomial' and not (nn > 1).any():
            raise ValueError("distribution = 'beta_binomial' needs more than one "
                             "trial in some row; with n = 1 throughout its "
                             "dispersion is not identified. Use 'binomial'.")
        d[_Y_SUCCESSES] = k
        d[_TRIALS_COL] = n.astype(float)
        d[y] = k / n

    def _apply_ordinal(self):
        """Recode an ordinal y to the category codes 1..K the fit needs.

        clm/clmm take y as an ordered factor, and the expected category that
        emmeans reports (mode = "mean.class") is on the scale of the codes
        1..K, not of the values in the file. Recoding here puts the data
        plots, the statistics table and the fitted values on that same scale,
        so the model's estimates sit among the data they describe; the labels
        go back onto the axis and into Data.csv. A y already coded 1..K is
        unchanged.
        """
        self._ordinal_levels = None
        if self._family() != 'ordinal':
            if str(self.options.y_levels or '').strip() not in ('', '[]'):
                warnings.warn("options.y_levels applies only to distribution = "
                              "'ordinal' and is ignored here.", stacklevel=2)
            return
        y = self.options.y
        d = self.data
        raw = d[y]
        present = raw.notna()
        spec = self.options.y_levels
        given = ([str(v).strip() for v in spec] if isinstance(spec, (list, tuple))
                 else [v.strip() for v in str(spec or '').split(',') if v.strip()])
        if given:
            if len(set(given)) < len(given):
                raise ValueError(f"options.y_levels = {spec!r} names a category twice.")
            # 2, 2.0 and '2' are the same category, so numbers compare by value.
            def _key(v):
                v = str(v).strip()
                try:
                    return f'{float(v):g}'
                except ValueError:
                    return v
            keys = [_key(g) for g in given]
            codes = pd.Series([keys.index(_key(v)) + 1 if pd.notna(v) and _key(v) in keys
                               else np.nan for v in raw], index=raw.index)
            unknown = sorted({str(raw[i]) for i in raw.index[present & codes.isna()]})
            if unknown:
                raise ValueError(
                    f"y = {y!r} holds {unknown[:5]}, which options.y_levels = {spec!r} "
                    "does not list. Every value of y must be one of the categories.")
            labels = given
        else:
            num = pd.to_numeric(raw, errors='coerce')
            if (num.isna() & present).any():
                text = sorted({str(v) for v in raw[num.isna() & present]})[:5]
                raise ValueError(
                    f"distribution = 'ordinal': y = {y!r} holds text ({text}), whose "
                    "order kbstatpy cannot know. Give the categories lowest first in "
                    "options.y_levels, e.g. y_levels = 'never, sometimes, often'.")
            values = sorted(num[present].unique())
            codes = num.map({v: i + 1 for i, v in enumerate(values)})
            labels = [f'{v:g}' for v in values]
        used = sorted(set(codes.dropna().astype(int)))
        if len(used) < len(labels):
            # clm/clmm drop a category that never occurs and renumber the rest,
            # which would shift every label after the gap. Drop it here, said.
            missing = [labels[i - 1] for i in range(1, len(labels) + 1) if i not in used]
            warnings.warn(
                f"y = {y!r}: the categor{'y' if len(missing) == 1 else 'ies'} "
                f"{missing} of options.y_levels do{'es' if len(missing) == 1 else ''} not "
                "occur in the analysed rows and is left out of the model; it has no "
                "threshold to estimate.", stacklevel=2)
            codes = codes.map({c: i + 1 for i, c in enumerate(used)})
            labels = [labels[c - 1] for c in used]
            used = list(range(1, len(labels) + 1))
        if len(used) < 3:
            raise ValueError(
                f"distribution = 'ordinal' needs at least three categories of y; "
                f"{y!r} has {len(used)} in the analysed rows. With two, use "
                "distribution = 'binomial' on a 0/1 y.")
        if len(labels) > 20:
            warnings.warn(
                f"y = {y!r} has {len(labels)} categories. An ordinal model fits a "
                "threshold between every neighbouring pair; with this many, a "
                "normal model on the scores is usually the better choice.",
                stacklevel=2)
        d[_Y_ORDINAL_LABEL] = raw
        d[y] = codes.astype(float)
        self._ordinal_levels = labels

    #: Options an ordinal model refuses, with the reason. Each either has no
    #: meaning for ordered categories or depends on a glmmTMB/lmer machinery
    #: that clm/clmm do not share.
    _ORDINAL_REFUSED = {
        'offset': 'an offset is an exposure on a count or rate scale',
        'dispersion': 'the categories leave no dispersion to model',
        'y_transform': 'a transform cannot change the order of the categories, '
                       'which is all the model uses',
        'remove_outliers_prefit': 'an outlier rule on category codes would remove '
                                  'whole categories',
        'remove_outliers_postfit': 'an outlier rule on category codes would remove '
                                   'whole categories',
        'model_comparison': 'not available for ordinal models yet',
        'profile_across': 'not available for ordinal models yet',
        'ordered': 'not available for ordinal models yet',
        'curve': 'not available for ordinal models',
        'random_test': 'not available for ordinal models yet',
        'random_estimates': 'not available for ordinal models yet',
        'replication': 'not available for ordinal models yet',
    }

    def _check_ordinal_options(self):
        """Refuse what an ordinal model cannot do, before R is asked to."""
        o = self.options
        if self._intercept_only():
            raise ValueError(
                "distribution = 'ordinal' needs a factor (x) or a covariate: an "
                "ordinal model without them has only its thresholds, which test "
                "nothing. To describe the categories, see the Statistics table "
                "of any model, or use options.y_levels with a factor.")
        for name, why in self._ORDINAL_REFUSED.items():
            val = getattr(o, name, None)
            if val not in (None, '', False, [], 'none', 0) and not (
                    isinstance(val, str) and not val.strip()):
                raise ValueError(f"options.{name} cannot be used with distribution = "
                                 f"'ordinal': {why}.")
        if o.slope and o.slope_correlated is False:
            raise ValueError(
                "slope_correlated = False is not available for distribution = "
                "'ordinal': ordinal::clmm fits random slopes with their correlation "
                "only. Use slope_correlated = 'auto' or True.")
        link = str(o.link or 'auto').strip().lower()
        if link not in ('auto', '', 'logit', 'probit', 'cloglog', 'loglog', 'cauchit'):
            raise ValueError(f"options.link = {o.link!r} is not a link of the ordinal "
                             "model; use 'logit' (the default), 'probit', 'cloglog', "
                             "'loglog' or 'cauchit'.")

    def _ordinal_extras(self):
        """For an ordinal fit: the category probabilities per cell, the
        proportional-odds test, and the figure of observed proportions."""
        self.probabilities_table = self.nominal_test_table = self.fig_proportions = None
        if not isinstance(self.model, Clmm):
            return
        import rpy2.robjects.pandas2ri as p2ri
        labels = list(self._ordinal_levels or [])
        y = self.options.y
        factors = list(self.options.x or [])
        # cLDA: the model knows the cells, not Time x Group; expanded below.
        by = [CLDA_COL] if self._clda_active() else factors
        spec = f'~ {y}' + (f' | {" * ".join(by)}' if by else '')
        try:
            ro.globalenv['kbstat_prob_model'] = self.model.r_model
            ro.r(f'._kbstat_prob <- as.data.frame(emmeans::emmeans(kbstat_prob_model, '
                 f'{spec}, mode = "prob"))')
            for c in [y] + by:
                ro.r(f'._kbstat_prob[["{c}"]] <- as.character(._kbstat_prob[["{c}"]])')
            pr = p2ri.rpy2py(ro.r('._kbstat_prob'))
            pr = pd.DataFrame(pr).reset_index(drop=True)
            if self._clda_active():
                pr = self._clda_expand(pr)
            code = pd.to_numeric(pr[y], errors='coerce')
            pr.insert(pr.columns.get_loc(y) + 1, 'category',
                      [labels[int(k) - 1] if pd.notna(k) and 0 < k <= len(labels) else ''
                       for k in code])
            pr = pr.rename(columns={y: f'{y}_code'})
            front = factors + [f'{y}_code', 'category']
            pr = pr[front + [c for c in pr.columns if c not in front]]
            self.probabilities_table = pr
        except Exception as exc:
            warnings.warn(f'Category probabilities could not be computed: {exc}',
                          stacklevel=2)
        # Proportional odds is tested on the model without random effects:
        # ordinal::nominal_test exists for clm only. The fixed part is what
        # the assumption is about, so this is the usual check.
        fixed = self._formula_without_offset()
        fixed = re.sub(r'\s*\+\s*\([^()]*\|[^()]*\)', '', fixed)
        self.nominal_test_table = self.model.nominal_test(fixed)
        if factors:
            self.fig_proportions = self._ordinal_proportion_figure(factors, labels)

    def _ordinal_proportion_figure(self, factors, labels):
        """Stacked bars of the observed category proportions per cell.

        The picture an ordinal model describes: how the distribution over
        the categories shifts between cells. The violin plot of the codes
        shows the expected category with its CI; this one shows the data
        behind it without treating the codes as numbers.
        """
        self._apply_font()
        d = self.data
        if 'is_outlier' in d.columns:
            d = d[~d['is_outlier']]
        y = self.options.y
        d = d[d[y].notna()]
        def _levels(f):
            c = d[f]
            return ([str(v) for v in c.cat.categories] if hasattr(c, 'cat')
                    else sorted(str(v) for v in c.dropna().unique()))
        import itertools
        cells = list(itertools.product(*[_levels(f) for f in factors]))
        key = d[factors].astype(str).apply(tuple, axis=1)
        K = len(labels)
        props, ns = [], []
        for cell in cells:
            yy = d.loc[key == cell, y].astype(int)
            ns.append(len(yy))
            counts = np.bincount(yy, minlength=K + 1)[1:K + 1]
            props.append(counts / max(len(yy), 1))
        props = np.array(props)
        keep = [i for i, n in enumerate(ns) if n > 0]
        if not keep:
            return None
        cells = [cells[i] for i in keep]
        props, ns = props[keep], [ns[i] for i in keep]
        colors = plt.get_cmap('viridis')(np.linspace(0.08, 0.92, K))
        fig, ax = plt.subplots(figsize=(max(4.5, 0.9 * len(cells) + 2.6), 4.6))
        xpos = np.arange(len(cells))
        bottom = np.zeros(len(cells))
        for k in range(K):
            ax.bar(xpos, props[:, k], bottom=bottom, color=colors[k], width=0.7,
                   edgecolor='white', linewidth=0.6, label=labels[k])
            for i in range(len(cells)):
                if props[i, k] >= 0.08:
                    lum = np.dot(colors[k][:3], [0.299, 0.587, 0.114])
                    ax.text(xpos[i], bottom[i] + props[i, k] / 2, f'{props[i, k]:.0%}',
                            ha='center', va='center', fontsize=8,
                            color='black' if lum > 0.5 else 'white')
            bottom += props[:, k]
        ax.set_xticks(xpos)
        ax.set_xticklabels(['\n'.join(c) + f'\nn = {n}' for c, n in zip(cells, ns)])
        ax.set_xlabel(' / '.join(self._disp(f) for f in factors))
        ax.set_ylabel('Proportion')
        ax.set_ylim(0, 1)
        ax.yaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1.0))
        handles, leg = ax.get_legend_handles_labels()
        ax.legend(handles[::-1], leg[::-1], title=self._disp(y), frameon=False,
                  bbox_to_anchor=(1.01, 1), loc='upper left')
        for side in ('top', 'right'):
            ax.spines[side].set_visible(False)
        self._add_suptitle(fig, f'{self._disp(y)}: observed categories')
        fig.tight_layout()
        self._show_fig(fig)
        return fig

    def _ordinal_note(self):
        """Summary lines on an ordinal model: categories, scales, assumption."""
        labels = getattr(self, '_ordinal_levels', None)
        if not labels:
            return []
        link = self._fitted_link() or 'logit'
        coded = ', '.join(f'{i} = {lab}' for i, lab in enumerate(labels, 1))
        same = all(lab == str(i) for i, lab in enumerate(labels, 1))
        out = ['ORDINAL MODEL', '-------------',
               f'  Cumulative {link} model (proportional odds), ordinal::'
               f'{"clmm" if getattr(self.model, "has_random", False) else "clm"}.',
               f'  Categories of {self._disp(self.options.y)}, lowest first: '
               + (f'{len(labels)} ({labels[0]} to {labels[-1]}).' if same else coded + '.')]
        out += textwrap.wrap(
            'emm, emm_1, emm_2 and diff are on the scale of the categories: the '
            'expected category, sum of k * P(y = k)' + ('' if same else ' with the '
            'categories counted from 1') + '. The tests (ANOVA chi-square, post-hoc z) '
            'are on the latent scale, where a contrast is a log odds ratio'
            + (', so the post-hoc ratio is the odds ratio of a higher category: how '
               'much the odds of being above any given category are multiplied.'
               if link == 'logit' else '.'), width=72, initial_indent='  ',
            subsequent_indent='  ')
        out += textwrap.wrap(
            'Probabilities.csv holds the estimated probability of every category '
            'per cell.', width=72, initial_indent='  ', subsequent_indent='  ')
        nt = getattr(self, 'nominal_test_table', None)
        if nt is not None and len(nt):
            out += ['', '  Proportional odds (one shift for all thresholds), likelihood-ratio',
                    '  test per term against category-specific effects, without the random',
                    '  effects (ordinal::nominal_test):']
            for r in nt.itertuples():
                if not np.isfinite(r.df):
                    # nominal_test leaves interactions out: a category-specific
                    # interaction needs its main effects category-specific too.
                    out.append(f'    {self._disp_term(str(r.term)):<20} not tested (interaction)')
                    continue
                out.append(f'    {self._disp_term(str(r.term)):<20} LRT({int(r.df)}) = '
                           f'{r.LRT:.2f}, {_p_text(r.p)}')
            bad = [str(r.term) for r in nt.itertuples()
                   if np.isfinite(r.p) and r.p < self.options.alpha]
            if bad:
                out += textwrap.wrap(
                    f'Proportional odds is in doubt for {", ".join(self._disp_term(b) for b in bad)}: '
                    'the effect differs between thresholds, so one odds ratio '
                    'summarises it only roughly. Look at Probabilities.csv to see '
                    'where the categories shift.', width=72, initial_indent='  ',
                    subsequent_indent='  ')
        out.append('')
        return out

    def _trials_note(self):
        """Summary line saying that y is modelled as successes out of n."""
        spec = self._trials_spec() if _TRIALS_COL in getattr(self.data, 'columns', ()) else None
        if spec is None:
            return []
        y = self.options.y
        n = spec[1] if spec[0] == 'column' else str(spec[1])
        return [f'  Response: {y} successes out of {n} trials, cbind({y}, {n} - {y});',
                f'  fitted as the proportion {y}/{n} with weights {n}. Means are',
                '  proportions, ratios are odds ratios (logit link).']

    #: Pearson dispersion ratio above which a binomial of successes out of n
    #: is called overdispersed in Summary.txt. A hint, not a test. Set lower
    #: than the 1.5 often quoted for GLMs because the residuals here are
    #: conditional on the random effects, which absorb part of the extra
    #: variance: on lme4's cbpp data, where the beta-binomial is better by 6
    #: AIC and turns a corrected p of .005 into .07, the ratio is only 1.24.
    #: A well-specified binomial scatters around 1 by about sqrt(2 / df), so
    #: this is a prompt to compare the two fits, not evidence on its own.
    _OVERDISPERSION_RATIO = 1.2

    def _binomial_dispersion_lines(self):
        """Summary lines on extra-binomial variance, for binomial with trials.

        The binomial fixes the variance at n p (1 - p); when the success
        probability varies between rows beyond what the model explains, the
        spread is larger and every standard error too small, so the p-values
        are too small. Nothing else in the output shows it, which is why it is
        stated: the Pearson chi^2 / df ratio is 1 under the binomial.
        """
        if (self._family() != 'binomial' or self.data is None
                or _TRIALS_COL not in self.data.columns or self.model is None):
            return []
        r_obj = getattr(self.model, 'r_model', None)
        # From R, not self.model.residuals: plot_diagnostics replaces those with
        # the DHARMa quantile residuals, which are simulated, so the ratio came
        # out different from run to run (1.21 or 1.41 on the same fit).
        try:
            res = np.asarray(ro.r('function(m) residuals(m, type = "pearson")')(r_obj),
                             dtype=float)
            df = float(ro.r('df.residual')(r_obj)[0])
        except Exception:
            return []
        res = res[np.isfinite(res)]
        if not res.size or not df > 0:
            return []
        ratio = float(np.sum(res ** 2) / df)
        self._binomial_dispersion_ratio = ratio
        lines = [f'  Binomial dispersion (Pearson chi^2/df): {ratio:.2f}; 1 under the binomial.']
        if ratio > self._OVERDISPERSION_RATIO:
            lines += ['  Above 1: the proportions vary more than the binomial allows, so',
                      '  its standard errors and p-values are too small. Consider',
                      "  distribution = 'beta_binomial' and compare the AIC."]
        return lines

    def _trials_units(self):
        """Default unit for y when it is a proportion of n trials, else ''."""
        if self.data is None or _TRIALS_COL not in self.data.columns:
            return ''
        spec = self._trials_spec()
        return f'proportion of {spec[1]}' if spec else 'proportion'

    def _per_y(self, i):
        """The per-y options for the i-th dependent variable, as {name: value}."""
        return {name: (val[i] if isinstance(val, list) else val)
                for name in _PER_Y_OPTIONS
                for val in [getattr(self.options, name)]}

    def run(self):
        """Compute the full analysis and gather the results into ``self.output``.

        run() never writes files — it fits a model for each dependent variable
        defined (skipped entirely if none is), runs the correlation analysis if
        ``correlation`` is set, displays each result as it goes, and collects
        everything into ``self.output`` (an :class:`Output`). Call :meth:`save`
        afterwards to persist it to ``out_dir``. Returns ``self.output``.
        """
        import copy

        self._normalize_options()
        self.output = Output()

        y_list = self._split_csv(self.options.y)
        units_list = self.options.y_units  # already normalized to list
        if len(units_list) == 1:
            units_list = units_list * max(len(y_list), 1)
        multi = len(y_list) > 1

        for i, y_var in enumerate(y_list):
            if self.options.split:
                self._run_split(y_var, units_list[i] if i < len(units_list) else '',
                                self._per_y(i))
                continue
            if multi:
                opts = copy.deepcopy(self.options)
                opts.y = y_var
                opts.y_units = units_list[i] if i < len(units_list) else ''
                for name, val in self._per_y(i).items():
                    setattr(opts, name, val)
                worker = Kbstat(opts)
                worker._display_names = self._display_names.copy()
                worker._evaluated_stamp = self._evaluated_at()
            else:
                self.options.y = y_var
                self.options.y_units = units_list[i] if i < len(units_list) else ''
                worker = self
            worker._n_y = len(y_list)
            if self.options.curve:
                saved = ro.r('getOption("emmeans")')
                try:
                    worker._compute_curve()
                finally:
                    ro.r('function(x) invisible(options(emmeans = x))')(saved)
                worker.print_summary()
                self.output.results.append(ModelResult(
                    y=worker.options.y, formula=worker.curve_result['formula'],
                    summary=worker._summary_text(),
                    data=worker._data_for_export(),
                    curve=worker.curve_result,
                    fig_curve_spm=worker.fig_curve_spm,
                    fig_curve_means=worker.fig_curve_means))
                continue
            worker._compute_single()
            worker.print_summary()
            self.output.results.append(ModelResult(
                y=worker.options.y,
                formula=worker._build_formula(),
                anova=worker.anova_table,
                posthoc=(worker.posthoc_by_var or None),  # {var: table} per posthoc_compare, or None
                posthoc_interaction=getattr(worker, 'posthoc_interaction', None),
                statistics=worker.statistics_table,
                probabilities=getattr(worker, 'probabilities_table', None),
                fig_proportions=getattr(worker, 'fig_proportions', None),
                vif=worker.vif_table,
                model_comparison=getattr(worker, 'model_comparison_table', None),
                random_effects=getattr(worker, 'random_effects_table', None),
                random_test=getattr(worker, 'random_test_table', None),
                random_estimates=getattr(worker, 'random_estimates', None),
                replication=getattr(worker, 'replication', None),
                summary=worker._summary_text() if worker.model is not None else '',
                data=worker._data_for_export(),
                fig_data=worker.fig_data,
                fig_diagnostics=worker.fig_diagnostics,
                profile_across=getattr(worker, 'profile_across_result', None),
                trend=(getattr(worker, 'trend_results', None) or None),
                fig_profile_across=getattr(worker, 'fig_profile_across', None),
                fig_profile_contrast=getattr(worker, 'fig_profile_contrast', None),
            ))

        # Across-y multiple-comparison correction (one family per model term, and
        # per split level when options.split is set).
        if self.options.y_correction != 'none' and len({r.y for r in self.output.results}) > 1:
            self.output.multiple_comparisons = _multiple_comparisons_table(
                self.output.results, self.options.y_correction, self.options.alpha,
                self.options.alpha_stars)
            print(f"Applied y_correction='{self.options.y_correction}' across "
                  f"{len(self.output.results)} dependent variables "
                  f"(per term) -> MultipleComparisons table")

        if self.options.correlation:
            if self.data is None:
                self._load_data()
                self._apply_constraints()
            self.output.correlation = self.correlate()

        return self.output

    def _split_levels(self, options=None):
        """Levels of options.split in x_order[split] order if given, else in the
        order of first appearance in the data (constraints applied). `options`
        are those of one dependent variable, whose constraints may be its own."""
        probe = Kbstat(copy.deepcopy(options or self.options))
        probe._load_data()
        probe._apply_constraints()
        col = self.options.split
        if col not in probe.data.columns:
            raise ValueError(f"options.split = {col!r} is not a column of the data")
        present = [str(v) for v in pd.unique(probe.data[col].dropna().astype(str))]
        xo = self.options.x_order
        order = [str(v) for v in xo.get(col, [])] if isinstance(xo, dict) else []
        order = order or probe._wide2long_order(col)
        return [v for v in order if v in present] + [v for v in present if v not in order]

    def _run_split(self, y_var, y_units, per_y):
        """Fit y_var once per level of options.split, correct every post-hoc contrast
        across the levels (options.split_correction), then draw the data plots so
        their brackets use the corrected values, and collect the results."""
        y_opts = copy.deepcopy(self.options)
        y_opts.y, y_opts.y_units = y_var, y_units
        for name, val in per_y.items():
            setattr(y_opts, name, val)
        levels = self._split_levels(y_opts)
        workers = []
        for lvl in levels:
            opts = copy.deepcopy(y_opts)
            worker = Kbstat(opts)
            worker._display_names = self._display_names.copy()
            worker._evaluated_stamp = self._evaluated_at()
            worker._split_level = lvl
            worker._defer_data_plot = True
            worker._n_y = 1
            print(f'--- {y_var}: {self.options.split} = {lvl} ---')
            worker._compute_single()
            workers.append(worker)
        method = self.options.split_correction
        if method != 'none' and len(workers) > 1:
            table = _split_correction_table(workers, self.options.split, method,
                                           self.options.alpha, self.options.alpha_stars)
            if table is not None:
                self.output.split_corrections[y_var] = table
                print(f"Applied split_correction='{method}' across {len(workers)} levels of "
                      f"'{self.options.split}' -> SplitCorrection table")
        for lvl, worker in zip(levels, workers):
            worker.plot_data()
            worker.print_summary()
            summary = worker._summary_text() if worker.model is not None else ''
            if summary:
                summary += (f"\n\nSplit: {self.options.split} = {lvl} "
                            f"(one of {len(levels)} levels, each fitted separately).")
                if method != 'none' and len(workers) > 1:
                    summary += (f" Post-hoc p-values corrected across the levels with "
                                f"split_correction = '{method}' (column pSplit); the "
                                f"significance column and the plot brackets use pSplit. "
                                f"See ../{self._table_file('SplitCorrection')}.")
            self.output.results.append(ModelResult(
                y=worker.options.y, split=lvl,
                formula=worker._build_formula(),
                anova=worker.anova_table,
                posthoc=(worker.posthoc_by_var or None),
                posthoc_interaction=getattr(worker, 'posthoc_interaction', None),
                statistics=worker.statistics_table,
                probabilities=getattr(worker, 'probabilities_table', None),
                fig_proportions=getattr(worker, 'fig_proportions', None),
                vif=worker.vif_table,
                model_comparison=getattr(worker, 'model_comparison_table', None),
                random_effects=getattr(worker, 'random_effects_table', None),
                random_test=getattr(worker, 'random_test_table', None),
                random_estimates=getattr(worker, 'random_estimates', None),
                replication=getattr(worker, 'replication', None),
                summary=summary,
                data=worker._data_for_export(),
                fig_data=worker.fig_data,
                fig_diagnostics=worker.fig_diagnostics,
                profile_across=getattr(worker, 'profile_across_result', None),
                trend=(getattr(worker, 'trend_results', None) or None),
                fig_profile_across=getattr(worker, 'fig_profile_across', None),
                fig_profile_contrast=getattr(worker, 'fig_profile_contrast', None),
            ))

    def run_save(self):
        """Convenience: :meth:`run` then :meth:`save`.

        Computes and displays the analysis, then writes it to ``out_dir`` (a
        no-op if ``out_dir`` is unset). Equivalent to calling ``run()`` and
        ``save()`` in sequence. Returns ``self.output``.
        """
        self.run()
        self.save()
        return self.output

    def download_link(self, path=None, archive_name=None):
        """Zip a results directory and return an IPython FileLink for one-click
        download — handy when running on a remote Jupyter server, where save()
        writes to the server, not your machine.

        Defaults to ``options.out_dir``; pass ``path`` to archive a different
        folder (e.g. a parent holding several runs). Call after :meth:`save`.
        Outside a notebook it just prints the archive path.
        """
        import shutil
        target = path or self.options.out_dir
        if not target or not os.path.isdir(target):
            print('Nothing to download — set out_dir and call save() first.')
            return None
        base = archive_name or os.path.basename(os.path.normpath(target))
        archive = shutil.make_archive(base, 'zip', target)
        try:
            from IPython.display import FileLink
            return FileLink(os.path.relpath(archive))
        except Exception:
            print(f'Results archived to {archive}')
            return archive

    def _gather_output(self):
        """Build an Output from the current state (used by save() when run() was
        not called — e.g. after step-by-step fit()/anova()/... calls)."""
        out = Output()
        if self.model is not None:
            out.results.append(ModelResult(
                y=self.options.y if isinstance(self.options.y, str) else '',
                formula=self._build_formula(),
                anova=self.anova_table,
                posthoc=(self.posthoc_by_var or None),  # {var: table} per posthoc_compare, or None
                posthoc_interaction=getattr(self, 'posthoc_interaction', None),
                statistics=self.statistics_table,
                probabilities=getattr(self, 'probabilities_table', None),
                fig_proportions=getattr(self, 'fig_proportions', None),
                vif=self.vif_table,
                model_comparison=getattr(self, 'model_comparison_table', None),
                random_effects=getattr(self, 'random_effects_table', None),
                random_test=getattr(self, 'random_test_table', None),
                random_estimates=getattr(self, 'random_estimates', None),
                replication=getattr(self, 'replication', None),
                summary=self._summary_text(),
                data=self._data_for_export(),
                fig_data=self.fig_data,
                fig_diagnostics=self.fig_diagnostics,
                profile_across=getattr(self, 'profile_across_result', None),
                trend=(getattr(self, 'trend_results', None) or None),
                fig_profile_across=getattr(self, 'fig_profile_across', None),
                fig_profile_contrast=getattr(self, 'fig_profile_contrast', None),
            ))
        return out

    def _check_y_exists(self):
        """Fail with a message that names the problem, not R's.

        Without this the run reaches R and dies on "Objekt 'y' nicht gefunden",
        which names the column but not the reason. The likely reason is the
        placeholder: a formula written `y ~ ...` expects options.y to say which
        outcome to put there, and with options.y unset the placeholder is taken
        literally as a column name.
        """
        if self.data is None:
            return
        y = self.options.y
        if not isinstance(y, str) or not y or y in self.data.columns:
            return
        hint = ''
        if (self.options.formula
                and self._is_y_placeholder(
                    self._formula_y_name(self.options.formula))
                and self._is_y_placeholder(y)):
            hint = (f" The formula's left-hand side is the placeholder "
                    f"'{self._Y_PLACEHOLDER}', which needs options.y to say which "
                    f"outcome goes there; with options.y unset it was taken as a "
                    f"column name.")
        raise ValueError(
            f"dependent variable {y!r} is not a column in the data.{hint} "
            f"Columns: {', '.join(map(str, self.data.columns))}")

    def _compute_single(self):
        """Compute (but do not save) the pipeline for a single dependent variable.

        The emmeans options the analysis sets for itself (lmer.df, and the
        pbkrtest/lmerTest observation limits, which it sets to this model's size)
        are restored afterwards, so the R session is left as it was found. Left
        in place, a limit sized to a small model made a later emmeans call on
        more rows fall back silently from Kenward-Roger to asymptotic df.
        """
        saved = ro.r('getOption("emmeans")')
        try:
            self._compute_single_inner()
        finally:
            ro.r('function(x) invisible(options(emmeans = x))')(saved)

    def _compute_single_inner(self):
        self._load_data()
        self._apply_rename()
        self._check_y_exists()
        self._apply_categorical()
        self._apply_constraints()
        self._drop_missing_factor_rows()
        self._apply_clda()
        self._apply_slope_by()
        # After the constraints, so a constraint on y reads the counts as they
        # are in the file, not proportions.
        self._apply_trials()
        self._apply_ordinal()
        # After the constraints, so the z-scores describe the analysed sample.
        self._scale_covariates()
        self._build_covariate_terms()
        self.vif_table = self._compute_vif()
        self._vif_warning()
        if self.options.remove_outliers_prefit:
            self.remove_outliers_pre()
        self.fit()
        if self.options.remove_outliers_postfit:
            self.remove_outliers_post()
            self.fit()
        self.anova()
        self._singular_info = self._singular_check()
        self.posthoc()
        self._ordinal_extras()
        if self.options.model_comparison:
            self.model_comparison_table = self._compare_model_structures()
        self._random_effects_outputs()
        if self.options.replication:
            self.replication = self._replication()
        if self.options.profile_across:
            self.profile_across()
        if self.options.ordered:
            self.trend()
        self.plot_diagnostics()
        # With options.split the data plots wait until the across-split correction
        # is known, so their brackets show pSplit (run() draws them then).
        if not getattr(self, '_defer_data_plot', False):
            self.plot_data()

    def fit(self):
        """Load data and fit the LMM or GLMM depending on distribution."""
        if self.data is None:
            self._load_data()
        self._normalize_options()
        self._check_id_groups()
        # Cleared per fit: postfit outlier removal changes which cells are
        # populated, so estimability has to be judged again on the rows kept.
        self._interaction_cache = None
        # Every interval emmeans reports -- EMMs, diffCI, ratioCI, the curve
        # bands -- is at 1 - alpha, so an interval excludes the null exactly
        # when the unadjusted test is significant. Set per fit: a later
        # analysis with another alpha in the same R session resets it.
        ro.r(f'emmeans::emm_options(summary = list(level = {1 - self.options.alpha!r}))')
        # Reset the resolved random-slope structure so a re-fit (e.g. after
        # postfit outlier removal) re-decides the correlated/diagonal choice.
        self._slope_correlated_effective = None
        self._slope_re_autoflipped = False
        self._slope_re_singular = False
        _fit_rows = self.data
        if _fit_rows is not None and 'is_outlier' in _fit_rows.columns:
            _fit_rows = _fit_rows[~_fit_rows['is_outlier']]
        # The within terms follow the fixed part: one stratum per within effect
        # the model tests (an additive model gets no subject:A:B), so the fixed
        # part is built first without them.
        self._x_within_terms = []
        self._resolve_x_within(_fit_rows, self._fixed_term_sets(self._build_formula()))
        formula = self._build_formula()
        self._backfill_options_from_formula(formula)
        self._validate_options_vs_formula(formula)
        self._validate_slopes()
        data_to_use = self.data
        if 'is_outlier' in self.data.columns:
            data_to_use = self.data[~self.data['is_outlier']]
        family = self._family()
        link = (self.options.link if self.options.link not in ('auto', '')
                else self._default_link(family) or 'default')
        self._check_offset(family, link)
        self._check_nested_cells(family, data_to_use)
        has_random = bool(self._parse_formula(formula)['id'])
        has_slopes = bool(self._parse_formula(formula)['slopes'])
        # Dispersion model (glmmTMB dispformula): normalise the option to a formula.
        disp = (self.options.dispersion or '').strip()
        dispformula = ('' if not disp
                       else disp if disp.startswith('~') else f'~ {disp}')
        if dispformula and family == 'gaussian':
            warnings.warn("options.dispersion is ignored for gaussian (LM/LMM) models")
            dispformula = ''
        self._dispformula_used = dispformula

        # Random-slope covariance structure. Honour slope_correlated: 'auto' (the
        # default) falls back to an uncorrelated (diagonal) structure when the
        # correlated fit is singular; True keeps it but warns and points at 'auto'.
        # Skipped for an explicit formula (the caller owns the RE structure there).
        mode = self.options.slope_correlated
        handle_re = (has_slopes and mode is not False and not self.options.formula
                     and not self._slope_by_active())
        if family == 'ordinal':
            self._check_ordinal_options()
            # clmm has no diagonal random-effect structure to fall back to
            # ('0 + x' terms are merged into the correlated block), so the
            # correlated fit stands and a singular one is reported.
            handle_re = False
        if not handle_re:
            self._construct_and_fit(formula, data_to_use, family, link,
                                    dispformula, has_random)
            if family == 'ordinal' and has_slopes and self._fit_is_singular():
                self._slope_re_singular = True
                warnings.warn(
                    "The random-slope structure of this ordinal model is singular "
                    "(a variance at zero or a correlation at +/-1): the data do not "
                    "support it. ordinal::clmm has no uncorrelated structure to fall "
                    "back to; consider dropping the slope.", stacklevel=2)
        else:
            # First attempt: the correlated structure (for both 'auto' and True).
            # glmmTMB fits it and flags a degenerate covariance after the fact;
            # lme4 instead raises for an over-parameterised RE. Treat either as a
            # singular correlated structure.
            try:
                self._construct_and_fit(formula, data_to_use, family, link,
                                        dispformula, has_random)
                singular = self._fit_is_singular()
            except UnidentifiableRandomEffects:
                # The diagonal structure has at least as many random effects
                # as the correlated one, so the 'auto' refit would fail the
                # same check and only add a misleading warning first.
                raise
            except Exception:
                if mode != 'auto':
                    warnings.warn(
                        "The correlated random-effect structure could not be "
                        "fitted (it is over-parameterised / unidentifiable). "
                        "Consider slope_correlated='auto' (auto-fallback) or "
                        "False (uncorrelated/diagonal).", stacklevel=2)
                    raise
                singular = True     # 'auto': an unfittable correlated model triggers fallback
            if mode == 'auto' and singular:
                self._slope_correlated_effective = False
                self._slope_re_autoflipped = True
                formula = self._build_formula()          # now diagonal
                warnings.warn(
                    "slope_correlated='auto': the correlated random-effect "
                    "structure was singular or unfittable; refitting with an "
                    f"uncorrelated (diagonal) structure -> {formula}", stacklevel=2)
                self._construct_and_fit(formula, data_to_use, family, link,
                                        dispformula, has_random)
            elif mode is not False and mode != 'auto' and singular:  # explicit True
                self._slope_re_singular = True
                warnings.warn(
                    "The correlated random-effect structure is singular "
                    "(non-positive-definite Hessian / boundary correlation), "
                    "so AIC/logLik may be NaN and the estimates unstable. "
                    "Consider slope_correlated='auto' (auto-fallback) or "
                    "False (uncorrelated/diagonal).", stacklevel=2)

        self._df_runtime = None                 # re-resolve df method for the (re)fitted model
        _coding = self._diagonal_coding_warning()
        if _coding:
            warnings.warn(_coding, stacklevel=2)
        if not getattr(self, '_df_validated', False):
            self._validate_df_method()          # warn once if df_method is unavailable here
            self._df_validated = True

    def _construct_and_fit(self, formula, data_to_use, family, link, dispformula,
                           has_random):
        """Build the model object for `formula`, fit it, and extract fit stats.

        Factored out of :meth:`fit` so the ``slope_correlated='auto'`` path can
        refit with a diagonal random-effect term without duplicating the setup.
        """
        data_pl = pl.from_pandas(data_to_use)
        if family == 'ordinal':
            self.model = Clmm(formula, data=data_to_use,
                              link=link if link not in ('', 'default') else 'logit',
                              n_levels=len(self._ordinal_levels or []))
            self.model._pending_contrasts = {f: 'contr.sum' for f in (
                [CLDA_COL] if self._clda_active() else (self.options.x or []))}
        elif family == 'gaussian' and not has_random:
            self.model = Lm(formula, data=data_pl)           # plain LM
        elif family == 'gaussian':
            # LMM via lmer/lmerTest (keeps Satterthwaite degrees of freedom)
            self.model = Lmer(formula, data=data_pl)
        else:
            # All non-Gaussian GLMMs use glmmTMB. lme4::glmer returns mis-scaled
            # standard errors for the continuous dispersion families (Gamma,
            # inverse Gaussian); glmmTMB estimates the dispersion explicitly and
            # gives a correct covariance, and it handles random slopes natively.
            self.model = GlmmTMB(formula, data=data_to_use, family=family, link=link,
                                 max_iterations=self.options.max_iterations,
                                 dispformula=dispformula,
                                 weights=(_TRIALS_COL if _TRIALS_COL in data_to_use.columns
                                          else ''))
        try:
            self.model.fit(summarize=False)
        except Exception as e:
            m = _LME4_RE_COUNT.search(str(e))
            if m is None:
                raise
            # A raw R error inside a Python traceback (on a German system it
            # even starts with "Fehler:") tells a student nothing; say what the
            # data lack instead. `from None` keeps the R chain out of the trace.
            raise UnidentifiableRandomEffects(self._unidentifiable_re_message(
                int(m.group(1)), int(m.group(2)), m.group(3), data_to_use)) from None

        _asked_link = str(self.options.link)
        _subst = self._SUBSTITUTED_LINKS.get(family, {}).get(_asked_link)
        if _subst:
            warnings.warn(
                f"glmmTMB does not implement the {_asked_link!r} link for "
                f"{family}; it fits a {_subst!r} link instead while still "
                f"reporting {_asked_link!r}. kbstatpy reports the link actually "
                f"used. Ask for {_subst!r} to say so explicitly, or use another "
                f"family if you need {_asked_link!r}.", stacklevel=2)

        _tw_note = self._tweedie_boundary_note()
        if _tw_note:
            warnings.warn(f'Tweedie fit: {_tw_note}.', stacklevel=2)

        # Rows the fit actually used. `data_to_use` already excludes flagged
        # outliers; R additionally drops rows with missing values, so prefer the
        # model's own nobs() and fall back to the row count we handed it.
        self.n_obs_fit = len(data_to_use)

        # Information criteria. lmer fits by REML, whose likelihood is computed on
        # residual contrasts that depend on the fixed-effect design matrix -- so
        # REML AIC/BIC/logLik cannot be compared between models with different
        # fixed effects, which is the comparison anyone running two variants of an
        # analysis will make. On one real dataset the REML values said -820.6
        # additive against -780.5 full factorial, a decisive-looking win, where the
        # honest ML values are -857.1 and -857.3, a tie. So the criteria come from
        # an ML refit, while the model used for every estimate, standard error and
        # test stays REML: ML biases the variance components low, and pbkrtest
        # refuses Kenward-Roger on an ML fit outright ("Kenward-Roger's method is
        # only available for REML model fits").
        r_obj = getattr(self.model, 'r_model', getattr(self.model, 'model_obj', None))
        self.ic_refit_ml = False
        if r_obj is not None:
            ic_obj = r_obj
            if isinstance(self.model, Lmer):
                try:
                    ro.globalenv['._kbstat_remlfit'] = r_obj
                    ic_obj = ro.r('update(._kbstat_remlfit, REML = FALSE)')
                    self.ic_refit_ml = True
                except Exception:
                    ic_obj = r_obj                      # fall back to the REML values
            try:
                self.AIC    = float(ro.r('AIC')(ic_obj)[0])
                self.BIC    = float(ro.r('BIC')(ic_obj)[0])
                self.logLik = float(ro.r('logLik')(ic_obj)[0])
            except Exception:
                self.AIC = self.BIC = self.logLik = None
                self.ic_refit_ml = False
            try:
                self.n_obs_fit = int(ro.r('nobs')(r_obj)[0])
            except Exception:
                pass
        else:
            self.AIC = self.BIC = self.logLik = None

    def _fit_is_singular(self) -> bool:
        """True if the current random-slope fit has a degenerate RE covariance.

        Uses glmmTMB's pdHess / boundary-correlation check for the GLMMs and
        ``lme4::isSingular`` for gaussian LMMs. Any detection error is treated as
        not-singular so it never aborts a fit.
        """
        if self.model is None:
            return False
        if isinstance(self.model, (GlmmTMB, Clmm)):
            try:
                return bool(self.model.is_singular())
            except Exception:
                return self.logLik is None or not np.isfinite(self.logLik)
        r_obj = getattr(self.model, 'model_obj', getattr(self.model, 'r_model', None))
        if r_obj is None:
            return False
        try:
            return bool(ro.r('lme4::isSingular')(r_obj)[0])
        except Exception:
            return False

    # Accepted options.df_method values (normalized) -> canonical request.
    _DF_ALIASES = {
        'auto': 'auto',
        'kr': 'kenward-roger', 'kenward-roger': 'kenward-roger', 'kenwardroger': 'kenward-roger',
        'satt': 'satterthwaite', 'satterthwaite': 'satterthwaite',
        'wald': 'asymptotic', 'asymptotic': 'asymptotic',
    }

    def _pbkrtest_available(self):
        """True if the R package pbkrtest (needed for Kenward-Roger) is installed."""
        cache = getattr(type(self), '_pbkrtest', None)
        if cache is None:
            try:
                cache = bool(ro.r('requireNamespace')('pbkrtest', quietly=True)[0])
            except Exception:
                cache = False
            type(self)._pbkrtest = cache
        return cache

    def _canonical_df_request(self):
        """Normalize options.df_method to a canonical request ('auto',
        'kenward-roger', 'satterthwaite', 'asymptotic'); None if unrecognised."""
        raw = getattr(self.options, 'df_method', 'auto')
        if raw is None:
            return 'auto'
        key = str(raw).strip().lower().replace('_', '-').replace(' ', '')
        return self._DF_ALIASES.get(key)

    def _resolve_df_method(self):
        """Effective df method for the fitted model after honouring
        options.df_method, pbkrtest availability and any runtime fallback. One of
        'kenward-roger', 'satterthwaite', 'asymptotic', 'exact'."""
        if self._df_runtime:                            # runtime KR fallback already decided
            return self._df_runtime
        if not isinstance(self.model, Lmer):
            # Plain LM -> exact residual df; GLMM -> asymptotic. Not user-changeable.
            return 'exact' if isinstance(self.model, Lm) else 'asymptotic'
        req = self._canonical_df_request() or 'auto'    # unknown value -> auto (validate warns)
        if req in ('auto', 'kenward-roger'):
            if not self._pbkrtest_available():
                return 'satterthwaite'
            # Kenward-Roger's cost grows as roughly n^2.5 (~80 s at n = 18000
            # against a flat ~0.06 s) while its df converge on Satterthwaite's,
            # so 'auto' drops it on the large fits; an explicit request keeps it.
            if req == 'auto' and self._exceeds_kr_limit():
                return 'satterthwaite'
            return 'kenward-roger'
        return req                                      # 'satterthwaite' or 'asymptotic'

    def _exceeds_kr_limit(self):
        """True if the fit is larger than options.kr_max_obs (0 = no cap)."""
        try:
            cap = max(0, int(getattr(self.options, 'kr_max_obs', 0) or 0))
        except (TypeError, ValueError):
            cap = 0
        return bool(cap and (self.n_obs_fit or 0) > cap)

    def _df_method(self):
        """emmeans lmer.df argument for the current model, honouring df_method.

        The ANOVA and the post-hoc both use this so the two strata stay
        consistent. Returns None where lmer.df does not apply: plain LMs (exact
        residual df) and GLMMs (asymptotic by default)."""
        if not isinstance(self.model, Lmer):
            return None                                 # LM: ignored (exact); GLMM: default asymptotic
        return self._resolve_df_method()                # 'kenward-roger'|'satterthwaite'|'asymptotic'

    def _lift_emm_obs_limits(self, method):
        """Raise emmeans' observation caps so the requested df method survives.

        emmeans stops computing finite-sample df once the fit exceeds
        pbkrtest.limit / lmerTest.limit -- both 3000 by default -- and quietly
        returns asymptotic df = Inf instead. Every Gaussian LMM past 3000 rows
        would otherwise be reported as Kenward-Roger or Satterthwaite while
        actually being tested by Wald z. Satterthwaite is cheap at any size, so
        its cap always goes up; the Kenward-Roger cap follows only when KR is
        the method in force, which _resolve_df_method already withholds from
        'auto' on the large fits where KR would be ruinously slow.
        """
        n = int(self.n_obs_fit or 0)
        if n <= 0 or not isinstance(self.model, Lmer):
            return                                      # LM (exact) / GLMM (asymptotic): no caps apply
        ro.r(f'emmeans::emm_options(lmerTest.limit = {n})')
        if method == 'kenward-roger':
            ro.r(f'emmeans::emm_options(pbkrtest.limit = {n})')

    def _posthoc_family_lines(self, info):
        """The 'Correction:' block of Summary.txt: the method, the family it was
        applied over, and how many comparisons that family held.

        A correction over a family of one is the identity, so a two-level factor
        compared within each cell yields pCorr == p throughout. That is correct
        and it is also indistinguishable from a broken correction, which is why
        the family sizes are stated rather than just the method name.
        """
        method = self.options.posthoc_correction
        head = [f'  Contrasts: {self._contrast_label()}']
        if not info or info.get('n_cells', 0) < 1:
            return head + [f'  Correction: {method}']
        fam, n_cells = info['family'], info['n_cells']
        sizes, n_tests = info['cell_sizes'], info['n_tests']
        if fam == 'cell':
            scope = 'within each cell'
        elif fam == 'pooled':
            scope = 'across all cells as one family'
        else:
            scope = 'within each cell, then Bonferroni across the cells'
        out = head + [f"  Correction: {method}, {scope} (posthoc_family='{fam}')"]
        if fam == 'pooled':
            out += [f'  1 family of {n_tests} comparisons.']
            return out
        _sz = (f'{sizes[0]} comparison{"s" if sizes[0] != 1 else ""} each'
               if len(set(sizes)) == 1 else f'{n_tests} comparisons in total')
        out += [f'  {n_cells} famil{"y" if n_cells == 1 else "ies"} of {_sz}.']
        if fam == 'cross' and n_cells > 1:
            out += [f'  Each cell is held to alpha / {n_cells}, so the union of all '
                    f'{n_tests} comparisons',
                    '  is controlled at alpha.', '']
        elif fam == 'cell' and max(sizes) == 1 and n_cells > 1:
            out += [
                '  A family of one admits no adjustment, so pCorr equals p',
                f'  throughout and the {n_cells} cells are not corrected for one',
                "  another. Set posthoc_family='pooled' if you want to correct",
                '  them as one family.', '',
            ]
        return out

    def _posthoc_any_lines(self, ph):
        """Summary note on the leading 'any' rows of a post-hoc table split by
        further factors: the comparison averaged over those factors. It is
        corrected as a family of its own, not with the per-cell comparisons,
        so without this note the table holds more rows than the family count
        above it says, and a single such row keeps pCorr == p unexplained."""
        x = list(self.options.x or [])
        by = [b for b in x[1:] if b in ph.columns]
        if not by or len(x) < 1:
            return []
        n_any = int(ph[by].eq('any').all(axis=1).sum())
        if not n_any:
            return []
        import textwrap
        names = ' and '.join(self._disp(b) for b in by)
        one = n_any == 1
        f = self._disp(x[0])
        text = (f"The {'row' if one else 'rows'} with {names} = 'any' "
                f"compare{'s' if one else ''} {f} averaged over {names}: the main "
                + (f'effect, the same test as {f} in the ANOVA table. Reported twice '
                   'but tested once, it stays outside the family above, so its pCorr '
                   'is its p.' if one else
                   f'effect, which the ANOVA table tests as a whole. They stay outside '
                   f'the family above and are corrected among themselves '
                   f'({n_any} comparisons).'))
        return textwrap.wrap(text, width=72, initial_indent='  ', subsequent_indent='  ')

    def _coefficient_table(self):
        """The fixed-effect coefficients with their tests, or None.

        One layout for every engine: Estimate, Std. Error, the statistic, df
        where there are any, p, and the term. Up to 1.61.0 only the glmmTMB
        wrapper supplied this table, so a normal model -- lm or lmer -- had no
        coefficients in Summary.txt at all: the ANOVA's F and p said a
        covariate mattered, but not in which direction or by how much.

        For lmer the df come from the same method as the ANOVA, so a one-df
        coefficient test agrees with its F test (t^2 = F).
        """
        model = getattr(self, 'model', None)
        if model is None:
            return None
        if isinstance(model, (GlmmTMB, Clmm)):
            coefs = getattr(model, 'coefs', None)
            return None if coefs is None else coefs
        r_obj = getattr(model, 'r_model', None)
        if r_obj is None:
            return None
        try:
            if isinstance(model, Lmer):
                method = self._resolve_df_method()
                if method == 'asymptotic':
                    # Wald z, as the ANOVA and post-hoc use under this method.
                    fn = ro.r('''function(m) {
                        cf <- coef(summary(m))[, 1:2, drop = FALSE]
                        z <- cf[, 1] / cf[, 2]
                        out <- data.frame(cf, z, 2 * pnorm(-abs(z)), check.names = FALSE)
                        names(out) <- c("Estimate", "Std. Error", "z value", "Pr(>|z|)")
                        out }''')
                else:
                    ddf = 'Kenward-Roger' if method == 'kenward-roger' else 'Satterthwaite'
                    fn = ro.r(f'''function(m) {{
                        if (!inherits(m, "lmerModLmerTest"))
                            m <- lmerTest::as_lmerModLmerTest(m)
                        as.data.frame(coef(summary(m, ddf = "{ddf}")), check.names = FALSE) }}''')
            else:
                fn = ro.r('''function(m) {
                    cf <- as.data.frame(coef(summary(m)), check.names = FALSE)
                    data.frame(cf[, 1:2, drop = FALSE], df = df.residual(m),
                               cf[, 3:4, drop = FALSE], check.names = FALSE) }''')
            from rpy2.robjects import pandas2ri
            from rpy2.robjects.conversion import localconverter
            with localconverter(ro.default_converter + pandas2ri.converter):
                df = ro.conversion.rpy2py(fn(r_obj))
        except Exception:
            return None
        df = pd.DataFrame(df)
        df['term'] = list(df.index)
        df = df.reset_index(drop=True)
        df.index = range(1, len(df) + 1)        # numbered from 1, as the glmmTMB table
        return df

    def _coefficient_notes(self):
        """How to read FIXED EFFECTS: units of the covariates, factor coding,
        scale of the estimates. Each is a way the bare numbers mislead."""
        out = []
        family = self._family()
        if family != 'gaussian' or self.options.y_transform:
            scale = (f'the {self._fitted_link() or "link"} scale' if family != 'gaussian'
                     else 'the scale of y_transform')
            out.append(f'  Estimates are on {scale}, as the model is fitted.')
        if self.options.x:
            out.append('  Factors are effects-coded (contr.sum): Factor1, Factor2, ... are the')
            out.append('  levels in order, each as its deviation from the unweighted mean over')
            out.append('  all levels, not from a reference level; the last level is minus the')
            out.append('  sum of the others.')
        covs = [c for c in (self.options.covariate or [])
                if self.data is not None and c in self.data.columns
                and pd.api.types.is_numeric_dtype(self.data[c])]
        scaled = list(getattr(self, '_scaled_covariates', []) or [])
        if scaled:
            sds = ', '.join(
                f'{self._disp(c)} SD = {float(self._covariate_originals[c].std()):.4g}'
                for c in scaled if c in getattr(self, '_covariate_originals', {}))
            out.append('  Covariates scaled to z-scores (scale_covariates = True): estimates')
            out.append('  are per SD, the intercept is at the covariate means. Per unit, divide')
            out.append(f'  a linear term by its SD ({sds}).')
        unscaled = [c for c in covs if c not in scaled]
        if unscaled:
            out.append('  Covariates in their own units: '
                       + ', '.join(self._disp(c) for c in unscaled) + '.')
        return out

    def _singular_check(self):
        """Detect a singular mixed-model fit and warn once; returns the details
        for Summary.txt, or None.

        A singular fit (a variance estimated at 0, or a correlation at +-1) is
        reported by lme4 only as an R message the user rarely reads, and
        Summary.txt showed nothing but a 0 in VARIANCE COMPONENTS. The fixed-
        effect tests then rest on a model that behaves as if the zero term were
        absent, and the denominator df depend on the method: Satterthwaite
        drops to the df of the model without the term, Kenward-Roger keeps the
        df the design implies. For the commonest case, subject:condition with
        repeated trials per cell, the Satterthwaite df count trials as
        independent units (false replication), so p is far too small; the
        model on the cell means cannot fall into that trap.
        """
        if self.model is None or self._re_engine() is None:
            return None
        if not self._fit_is_singular():
            return None
        vc = self._variance_components() or []
        total = sum(v for _, _, v in vc) or 1.0
        zero = [g for g, _, v in vc if g != 'Residual' and v / total < 1e-6]
        xf = set(self.options.x or [])
        cells = []                      # (unit factors, within factors) per zero term
        for g in zero:
            parts = g.split(':')
            within = [q for q in parts if q in xf]
            unit = [q for q in parts if q not in xf]
            if within and unit:
                cells.append((unit, within))
        df2 = []
        at = self.anova_table
        if at is not None and 'DF2' in getattr(at, 'columns', []):
            for _, r in at.iterrows():
                if str(r['Term']) != '(confounded)':
                    df2.append((self._disp_term(str(r['Term'])), float(r['DF2'])))
        info = {'zero': zero, 'cells': cells, 'df2': df2,
                'method': self._df_method_label() if df2 else None,
                'gaussian': self._family() == 'gaussian'}
        what = (', '.join(self._disp_term(g) for g in zero) + ' estimated as 0'
                if zero else 'a random-effect correlation at +-1')
        warnings.warn(f'Singular fit ({what}): the DF2 and p of the fixed effects '
                      'cannot be taken at face value. See SINGULAR FIT in Summary.txt.',
                      stacklevel=2)
        return info

    def _singular_lines(self) -> list:
        """Summary section for a singular fit (see _singular_check)."""
        info = getattr(self, '_singular_info', None)
        if not info:
            return []
        wrap = dict(width=76, initial_indent='  ', subsequent_indent='  ',
                    break_on_hyphens=False)
        lines = ['WARNING: SINGULAR FIT', '---------------------']
        if info['zero']:
            terms = ', '.join(self._disp_term(g) for g in info['zero'])
            many = len(info['zero']) > 1
            text = (f"{terms} {'have' if many else 'has'} variance 0, so the model acts as if "
                    f"{'these terms were' if many else 'the term were'} absent. ")
        else:
            text = 'A random-effect correlation is at +-1 (degenerate random part). '
        text += 'The DF2 of the fixed effects cannot be trusted:'
        lines += textwrap.wrap(text, **wrap)
        if info['df2']:
            w = max(len(t) for t, _ in info['df2'])
            lines += [f'    {t:<{w}}  DF2 = {d:.1f}' for t, d in info['df2']]
            lines.append(f"    (df method: {info['method']})")
        if info['cells'] and info['gaussian']:
            unit, within = info['cells'][0]
            u, wv = ' x '.join(unit), ' x '.join(within)
            text = (f'Satterthwaite counts repeated values per {u} and {wv} as independent '
                    f'units (false replication, p too small); Kenward-Roger keeps the design df, '
                    f'but its p is too large. '
                    f'Recommended: average the repeated values per {u} and {wv}, and fit '
                    f'without (1|{":".join(unit + within)}).')
        else:
            text = ('Recommended: drop the zero term and check that DF2 matches the number '
                    'of independent units.')
        lines += textwrap.wrap(text, **wrap)
        lines.append('')
        return lines

    def _df_method_label(self):
        """Human-readable denominator-df method, for reporting in Summary.txt."""
        return {
            'kenward-roger': 'Kenward-Roger',
            'satterthwaite': 'Satterthwaite',
            'asymptotic':    'asymptotic (Wald z, df = Inf)',
            'exact':         'exact residual df (n - p)',
        }[self._resolve_df_method()]

    def _validate_df_method(self):
        """Warn if options.df_method cannot be honoured for the fitted model and
        recommend alternatives (including 'auto'). Resolution falls back
        gracefully; this only surfaces the reason to the user."""
        if self.model is None:
            return
        raw = getattr(self.options, 'df_method', 'auto')
        req = self._canonical_df_request()
        if req is None:
            warnings.warn(
                f"df_method={raw!r} is not recognised; using 'auto'. Valid values: "
                "'auto', 'kenward-roger', 'satterthwaite', 'asymptotic' "
                "(aliases 'kr', 'satt', 'wald').", stacklevel=2)
            return
        if req == 'auto':
            return
        if isinstance(self.model, Lm):
            warnings.warn(
                f"df_method={req!r} has no effect for a plain linear model (no random "
                "effects): exact residual df (n - p) are always used. Set df_method='auto' "
                "to silence this.", stacklevel=2)
        elif not isinstance(self.model, Lmer):          # GLMM
            if req != 'asymptotic':
                warnings.warn(
                    f"df_method={req!r} is not defined for generalised linear mixed models "
                    f"(distribution={self.options.distribution!r}); using asymptotic "
                    "(Wald z, df = Inf). Set df_method to 'asymptotic' or 'auto'.", stacklevel=2)
        else:                                           # Gaussian LMM
            if req == 'kenward-roger' and not self._pbkrtest_available():
                warnings.warn(
                    "df_method='kenward-roger' requires the R package 'pbkrtest', which is "
                    "not installed; using Satterthwaite. Install pbkrtest, or set df_method "
                    "to 'satterthwaite', 'asymptotic', or 'auto'.", stacklevel=2)
            elif req == 'kenward-roger' and self._exceeds_kr_limit():
                warnings.warn(
                    f"df_method='kenward-roger' on {self.n_obs_fit} observations is slow "
                    f"(of the order of a minute per dependent variable) and at this size "
                    "differs from Satterthwaite by well under a percent. Honouring the "
                    "request; set df_method='satterthwaite' or 'auto' to skip the cost.",
                    stacklevel=2)

    def anova(self):
        """Extract and enrich the ANOVA table from the fitted model.

        Denominator degrees of freedom follow _df_method(): Kenward-Roger for
        Gaussian LMMs when pbkrtest is available, else Satterthwaite. The
        post-hoc uses the same method, so the two strata are consistent. (GLMMs
        are asymptotic; plain LMs use exact df.)
        """
        if self.model is None:
            raise RuntimeError('Call fit() before anova()')

        data_to_use = self.data
        if 'is_outlier' in self.data.columns:
            data_to_use = self.data[~self.data['is_outlier']]

        method = self._df_method() or 'satterthwaite'  # ignored by LM (exact) / GLMM (asymptotic)
        self._lift_emm_obs_limits(method)
        self.intercept_test = None
        if self._intercept_only():
            self.anova_table = self._intercept_anova(method, data_to_use)
            return self.anova_table
        if self.options.test_value is not None:
            warnings.warn(
                "options.test_value applies only to an intercept-only model (no x, "
                "no covariate) and is ignored here.", stacklevel=2)
        if self._clda_active():
            return self._clda_anova_table(method, data_to_use)
        try:
            self.model.anova(jointtest_kwargs={'mode': method, 'lmer_df': method})
        except Exception as exc:
            if method != 'kenward-roger':
                raise
            # KR can fail for some models/datasets (e.g. singular fits); fall back
            # to Satterthwaite and keep the post-hoc and reporting consistent.
            warnings.warn(
                f"Kenward-Roger could not be computed for this model/dataset "
                f"({type(exc).__name__}); falling back to Satterthwaite. Set "
                "df_method='satterthwaite' or 'auto' to silence this.", stacklevel=2)
            self._df_runtime = 'satterthwaite'
            method = 'satterthwaite'
            self.model.anova(jointtest_kwargs={'mode': method, 'lmer_df': method})
        raw = self.model.result_anova.to_pandas() if hasattr(self.model.result_anova, 'to_pandas') else self.model.result_anova
        raw = raw.rename(columns={
            'model term': 'Term',
            'df1': 'DF1',
            'df2': 'DF2',
            'F_ratio': 'F',
            'Chisq': 'Chisq',
            'p_value': 'p',
        })
        return self._finish_anova(raw, data_to_use)

    def _finish_anova(self, raw, data_to_use):
        """Effect sizes and stars for an ANOVA table with Term/DF1/DF2/F/p."""
        # Same count the fit used (n_obs_fit also discounts rows R dropped as
        # missing, which data_to_use still contains).
        n_obs = self.n_obs_fit or len(data_to_use)
        raw['etaSqp'] = _f2eta_sq_p(raw['F'], raw['DF1'], raw['DF2'], n_obs)
        # Its CI, so that a term that is not significant still says how
        # large an effect the data are compatible with.
        _add_eta_ci(raw, n_obs, self.options.alpha)
        # No SMD here: a term is not a difference between two means, and the
        # 2·sqrt(F/df) it used to show is d only for two independent groups. On
        # a within-subject factor it came out near twice d_z (2.71 on the paired
        # sleep data, where d = 0.83). The pairwise d is in the post-hoc table.
        raw['effectSize'] = raw['etaSqp'].apply(
            lambda v: _effect_label_eta(v, self.options.effect_labels))
        raw['significance'] = raw['p'].apply(self._stars)
        self.anova_table = raw
        return self.anova_table

    def _clda_anova_table(self, method, data_to_use):
        """anova() for options.baseline, with the same KR fallback."""
        _dfm = self._df_method()
        if _dfm:
            ro.r("emmeans::emm_options(lmer.df = '%s')" % _dfm)
        try:
            raw = self._clda_anova(method)
        except Exception as exc:
            if _dfm != 'kenward-roger':
                raise
            warnings.warn(
                f"Kenward-Roger could not be computed for this model/dataset "
                f"({type(exc).__name__}); falling back to Satterthwaite.", stacklevel=2)
            self._df_runtime = 'satterthwaite'
            ro.r("emmeans::emm_options(lmer.df = 'satterthwaite')")
            raw = self._clda_anova('satterthwaite')
        return self._finish_anova(raw, data_to_use)

    def _intercept_only(self) -> bool:
        """No factor and no covariate: the model is y ~ 1, plus any random terms."""
        return not self.options.x and not self.options.covariate

    def _intercept_null(self, r_obj):
        """The tested value on the model's scale, and what it is on the response scale.

        options.test_value is given in the units of y, so it goes through the
        same transformation as y: y_transform, or the link of a GLMM. Without
        one, the test is against 0 on the fitted scale, which is 0 itself for an
        untransformed normal outcome and, for example, a mean of 1 under a log
        link -- the response-scale value is returned so the summary can say so.
        """
        v = self.options.test_value
        link_fun = link_inv = None
        if self.options.y_transform:
            link_fun = lambda a: float(self._transform_fn(np.array([a]))[0])
            link_inv = (lambda a: float(self._inverse_fn(np.array([a]))[0])
                        if self._inverse_fn is not None else None)
        elif self._family() != 'gaussian':
            def link_fun(a):
                return float(ro.r('function(m, v) family(m)$linkfun(v)')(r_obj, a)[0])

            def link_inv(a):
                return float(ro.r('function(m, v) family(m)$linkinv(v)')(r_obj, a)[0])
        if v is None:
            try:
                resp = link_inv(0.0) if link_inv else 0.0
            except Exception:
                resp = float('nan')
            return 0.0, resp
        null = link_fun(v) if link_fun else v
        if not np.isfinite(null):
            raise ValueError(
                f"test_value={v:g} has no value on the scale the model is fitted on "
                "(y_transform or link); choose a value inside its domain.")
        return null, v

    def _intercept_anova(self, method, data_to_use):
        """Test of the mean for an intercept-only model, as a one-row ANOVA table.

        emmeans::joint_tests, which builds the ANOVA for every other model, has
        no factor to test here and stops ("There are no factors to test"). The
        only fixed effect is the intercept, i.e. the mean, so the test is
        emmeans' test of that one estimated marginal mean against
        options.test_value, with the same df method as everywhere else. Without
        a random effect this is the one-sample t-test; F = t^2 keeps the table
        in the shape the rest of the output expects.
        """
        import rpy2.robjects.pandas2ri as p2ri
        r_obj = getattr(self.model, 'r_model', getattr(self.model, 'model_obj', None))
        null, null_resp = self._intercept_null(r_obj)
        ro.globalenv['kbstat_int_model'] = r_obj

        def _test(m):
            if m:
                ro.r("emmeans::emm_options(lmer.df = '%s')" % m)
            emm = ro.r('emmeans::emmeans(kbstat_int_model, ~ 1)')
            return p2ri.rpy2py(ro.r('as.data.frame')(
                ro.r('emmeans::test')(emm, null=null)))
        try:
            tst = _test(method)
        except Exception as exc:
            if method != 'kenward-roger':
                raise
            warnings.warn(
                f"Kenward-Roger could not be computed for this model/dataset "
                f"({type(exc).__name__}); falling back to Satterthwaite. Set "
                "df_method='satterthwaite' or 'auto' to silence this.", stacklevel=2)
            self._df_runtime = method = 'satterthwaite'
            tst = _test(method)
        row = tst.iloc[0]
        est, se = float(row['emmean']), float(row['SE'])
        df = float(row['df']) if 'df' in tst.columns else float('inf')
        t = (est - null) / se
        p = float(row['p.value'])
        resp = p2ri.rpy2py(ro.r('as.data.frame')(
            ro.r('emmeans::emmeans(kbstat_int_model, ~ 1, type = "response")')))
        r0 = resp.iloc[0]
        val_col = next(c for c in ('emmean', 'mean.class', 'response', 'rate', 'prob') if c in resp.columns)
        lo_col = next(c for c in ('lower.CL', 'asymp.LCL') if c in resp.columns)
        hi_col = next(c for c in ('upper.CL', 'asymp.UCL') if c in resp.columns)
        mean, lo, hi = float(r0[val_col]), float(r0[lo_col]), float(r0[hi_col])
        if self.options.y_transform and self._inverse_fn is not None:
            mean, lo, hi = (float(self._inverse_fn(np.array([v]))[0]) for v in (mean, lo, hi))
        # Cohen's d: the distance from the tested value in units of the total
        # SD of y -- every variance component plus the residual, so a random
        # intercept does not make the same distance look larger. Not defined on
        # a link scale, where there is no residual SD to divide by.
        d = (est - null) / self._total_sd()
        n_obs = self.n_obs_fit or len(data_to_use)
        F = t ** 2
        self.intercept_test = dict(mean=mean, ci_low=lo, ci_high=hi, null=null,
                                   null_resp=null_resp, estimate=est, SE=se, df=df,
                                   t=t, p=p, d=d)
        table = pd.DataFrame([{'Term': '(Intercept)', 'DF1': 1.0, 'DF2': df, 'F': F, 'p': p}])
        table['etaSqp'] = _f2eta_sq_p(table['F'], table['DF1'], table['DF2'], n_obs)
        _add_eta_ci(table, n_obs, self.options.alpha)
        table['SMD'] = abs(d)
        table['effectSize'] = table['etaSqp'].apply(
            lambda v: _effect_label_eta(v, self.options.effect_labels))
        table['significance'] = table['p'].apply(self._stars)
        return table

    def _intercept_emm(self):
        """The overall mean as a one-row EMM grid keyed by the plot's constant
        column, and the one-row statistics table, for an intercept-only model."""
        import rpy2.robjects.pandas2ri as p2ri
        r_obj = getattr(self.model, 'r_model', getattr(self.model, 'model_obj', None))
        ro.globalenv['kbstat_int_model'] = r_obj
        emm = p2ri.rpy2py(ro.r('as.data.frame')(
            ro.r('emmeans::emmeans(kbstat_int_model, ~ 1, type = "response")')))
        emm = emm.drop(columns=[c for c in emm.columns if c == '1'])
        emm.insert(0, self._ALL_COL, self._ALL_LEVEL)
        self._emm_df = emm
        self._emm_df_full = None
        self.statistics_table = self._build_statistics_table([])

    #: The constant one-level column an intercept-only model is plotted against,
    #: so the single group goes through the same violin/EMM code as any factor.
    _ALL_COL, _ALL_LEVEL = '_all', 'all'

    def _total_sd(self):
        """The SD of y the model implies, for standardising a mean difference;
        NaN where there is none (a GLMM, whose link scale has no residual SD).

        Every variance component plus the residual, so a contrast is measured
        against the whole spread of y and not against the part the random
        effects leave over: the same difference then gives the same d whether
        it was observed paired or unpaired, and only its precision differs. On
        Student's sleep data that is 0.832 both ways, Cohen's d with the pooled
        SD. The marginal variance is averaged over the observations rather than
        summed from VarCorr, because with a random slope it differs between
        cells and the covariance terms count too; for random intercepts alone
        the two agree.
        """
        if isinstance(self.model, Clmm):
            # The latent scale has an SD: the link fixes its residual part
            # (pi/sqrt(3) for the logit), and the random effects add theirs.
            # A latent difference over it is the d of the continuous variable
            # behind the categories; without random effects it is Chinn's
            # (2000) d = log(OR) * sqrt(3) / pi.
            vc = self._variance_components()
            if vc is None and self.model.link in ('logit', 'probit'):
                vc = [('Residual', '', np.pi ** 2 / 3 if self.model.link == 'logit' else 1.0)]
            return float(np.sqrt(sum(v for _, _, v in vc))) if vc else float('nan')
        if self._family() != 'gaussian':
            return float('nan')
        r_obj = getattr(self.model, 'r_model', getattr(self.model, 'model_obj', None))
        try:
            if isinstance(self.model, Lmer):
                v = ro.r('function(m) mean(sigma(m)^2 * (1 + Matrix::rowSums('
                         '(lme4::getME(m, "Z") %*% lme4::getME(m, "Lambda"))^2)))')(r_obj)[0]
                return float(np.sqrt(v))
            return float(ro.r('sigma')(r_obj)[0])
        except Exception:
            return float('nan')

    def _variance_components(self):
        """Variance components of a mixed model, or None.

        A list of (group, term, variance) rows from VarCorr, residual last
        where there is one; covariances between random terms are left out.
        For lmer the residual is on the scale of y. For glmmTMB the variances
        are on the link scale, and a residual is added only where the family
        has a link-scale residual to compare them with
        (_glmm_residual_variance); without one there is no residual row, and
        no shares or ICC can be formed.
        """
        if isinstance(self.model, Clmm):
            # On the latent scale, whose residual variance is fixed by the
            # link: pi^2 / 3 for the logistic, 1 for the normal (probit). The
            # ICC is then the latent-scale ICC of the ordinal literature.
            rows = self.model.variance_components()
            if not rows:
                return None
            resid = {'logit': np.pi ** 2 / 3, 'probit': 1.0, 'cloglog': np.pi ** 2 / 6,
                     'loglog': np.pi ** 2 / 6}.get(self.model.link)
            # cauchit: the Cauchy has no variance, so there are no shares.
            return rows + [('Residual', '', resid)] if resid else None
        if isinstance(self.model, GlmmTMB):
            if self._re_engine() is None:
                return None
            try:
                rows = _ranef.variance_rows_glmmtmb(self.model.r_model)
            except Exception:
                return None
            if not rows:
                return None
            resid = self._glmm_residual_variance()
            return rows + [('Residual', '', resid)] if resid is not None else rows
        if not isinstance(self.model, Lmer):
            return None
        import rpy2.robjects.pandas2ri as p2ri
        r_obj = getattr(self.model, 'r_model', getattr(self.model, 'model_obj', None))
        try:
            # The NA filtering is done in R: rpy2 hands NA_character_ over as
            # an object that is neither None nor NaN, so pandas cannot see it.
            vc = p2ri.rpy2py(ro.r(
                'function(m) { d <- as.data.frame(lme4::VarCorr(m)); '
                'd <- d[is.na(d$var2), ]; d$var1[is.na(d$var1)] <- ""; d }')(r_obj))
        except Exception:
            return None
        rows = [(str(r.grp), str(r.var1), float(r.vcov)) for r in vc.itertuples()]
        return rows or None

    def posthoc(self):
        """Perform post-hoc pairwise comparisons and build a comparison table.

        For Gaussian LMMs the contrast df use the same method as the ANOVA
        (Kenward-Roger when pbkrtest is available, else Satterthwaite), pinned
        via emm_options below so the result does not depend on the ambient
        emmeans default. For GLMMs neither applies and emmeans falls back to
        asymptotic inference (df=Inf); plain LMs use exact df. This is expected
        behaviour, not an error.
        """
        if self.model is None:
            raise RuntimeError('Call fit() before posthoc()')
        factors = self.options.x if self.options.x else []
        if not factors:
            if self._intercept_only():
                self._intercept_emm()
            return None
        if self._clda_active():
            _dfm = self._df_method()
            if _dfm:
                ro.r("emmeans::emm_options(lmer.df = '%s')" % _dfm)
            self._lift_emm_obs_limits(_dfm)
            return self._clda_posthoc()
        self.model.set_factors(factors)
        # Override the contr.treatment default that set_factors() hard-codes
        self.model.set_contrasts({f: 'contr.sum' for f in factors})
        # Pin the contrast df method to match anova() (KR/Satterthwaite); no-op
        # for LM (exact) and GLMM (asymptotic), which ignore lmer.df.
        _dfm = self._df_method()
        if _dfm:
            ro.r("emmeans::emm_options(lmer.df = '%s')" % _dfm)
        self._lift_emm_obs_limits(_dfm)
        self.model.emmeans(
            marginal_var=factors[0],
            p_adjust=self.options.posthoc_correction,
        )

        # Use R directly so factor labels are the actual level values, not the
        # integer indices pymer4 returns.
        import rpy2.robjects.pandas2ri as p2ri
        r_obj = getattr(self.model, 'r_model', getattr(self.model, 'model_obj', None))

        # Full interaction EMM grid (independent of which factor is compared) so
        # plot_data() can place each panel's CI bar at the correct per-cell value.
        self._emm_df_full = None
        if r_obj is not None and len(factors) > 1:
            try:
                _formula_full = ' * '.join(factors)
                ro.globalenv['kbstat_full_model'] = r_obj
                _emm_full = ro.r(f'emmeans::emmeans(kbstat_full_model, ~{_formula_full}, '
                                 f'{self._resp_emm_arg()})')
                _emm_full_r = ro.r('as.data.frame')(_emm_full)
                ro.r.assign('._emm_full_tmp', _emm_full_r)
                for _fc in factors:
                    ro.r(f'._emm_full_tmp[["{_fc}"]] <- as.character(._emm_full_tmp[["{_fc}"]])')
                self._emm_df_full = p2ri.rpy2py(ro.r('._emm_full_tmp'))
            except Exception:
                pass

        # Pairwise comparisons for each factor named by options.posthoc_compare,
        # conditional: each factor's levels are compared within every cell of the
        # other factors (i.e. per panel), not marginally. 'none'/'' -> none.
        compare_vars = self._compare_vars()
        self.contrasts_by_var = {}
        self.posthoc_by_var = {}
        self._posthoc_family_info = {}
        # EMM grid over the compared and conditioning factors only, for an
        # entry like 'group | limb' that averages over the rest; keyed by entry.
        self._emm_grid_by_entry = {}
        primary_emm = None
        if self.options.posthoc_contrasts == 'trt.vs.ctrl':
            for entry in compare_vars:
                self._reference_level(_compare_parts(entry)[0])   # raises on a bad level
        for entry in compare_vars:
            if r_obj is None:
                break
            var, by = _compare_parts(entry)
            by_factors = [f for f in factors if f != var] if by is None else by
            ct_adj, ph_df, var_emm = self._pairwise_for(r_obj, var, by_factors, key=entry)
            if ct_adj is not None:
                self.contrasts_by_var[entry] = ct_adj
            if ph_df is not None:
                self.posthoc_by_var[entry] = ph_df
            if primary_emm is None:
                primary_emm = var_emm

        # Primary tables (first compared variable, or None when comparisons are
        # off) — kept for the summary text and backward compatibility.
        primary = compare_vars[0] if compare_vars else None
        self.contrasts_table = self.contrasts_by_var.get(primary)
        self.posthoc_table = self.posthoc_by_var.get(primary)

        # EMM table for the single-factor dot fallback (plot_data prefers the full
        # grid; this covers single-factor models and the comparisons-off case).
        if primary_emm is None and r_obj is not None:
            _, _, primary_emm = self._pairwise_for(r_obj, factors[0], [])
        self._emm_df = primary_emm
        self.statistics_table = self._build_statistics_table(factors)
        # Interaction contrasts, unless comparisons are switched off altogether.
        self.posthoc_interaction = None
        if compare_vars:
            self._interaction_contrasts(r_obj)
        return self.posthoc_table

    def _resp_emm_arg(self):
        """The emmeans argument for the values shown in tables and plots.

        The response scale for every family but the ordinal, where there is no
        single response: there it is the expected category (mode =
        "mean.class"), sum of k * P(y = k), on the scale of the codes 1..K.
        The tests stay on the latent scale, emmeans' default for clmm, where
        a contrast is a log odds ratio.
        """
        return 'mode = "mean.class"' if self._family() == 'ordinal' else 'type = "response"'

    def _posthoc_averaging_lines(self, entry):
        """Say which factors a 'factor | by' comparison averages over, since
        the table has no column for them."""
        if not entry:
            return []
        var, by = _compare_parts(entry)
        if by is None:
            return []
        averaged = [f for f in (self.options.x or []) if f != var and f not in by]
        if not averaged:
            return []
        disp = lambda fs: ', '.join(self._disp(f) for f in fs)
        return [f"  {self._disp(var)} compared within each cell of {disp(by)}, averaged over "
                f"{disp(averaged)} (posthoc_compare = '{entry}')."]

    def _compare_vars(self):
        """Resolve options.posthoc_compare into the list of factors to compare.

        '' / 'none' -> [] (comparisons off); 'auto' -> [first factor]; otherwise
        the listed entries, each a factor or 'factor | conditioning factors' (see
        _compare_parts). Raises if a factor is named with a reserved word
        ('auto'/'none') or if a listed name is not a fixed-effect factor.
        """
        if self._clda_active():
            return self._clda_compare_vars()
        factors = list(self.options.x or [])
        clash = [f for f in factors if str(f).strip().lower() in ('auto', 'none')]
        if clash:
            raise ValueError(
                f"Fixed-effect factor(s) {clash} use a name reserved by "
                f"options.posthoc_compare ('auto'/'none'). Please rename them.")
        spec = str(self.options.posthoc_compare or '').strip()
        low = spec.lower()
        if low in ('', 'none'):
            return []
        if low == 'auto':
            return factors[:1]
        requested = []
        for entry in (v.strip() for v in spec.split(',') if v.strip()):
            var, by = _compare_parts(entry)
            bad = [v for v in [var] + (by or []) if v not in factors]
            if bad:
                raise ValueError(
                    f"options.posthoc_compare entry {entry!r} names {bad}, which "
                    f"are not fixed-effect factors (x = {factors}).")
            if by is not None and (not by or var in by or len(set(by)) < len(by)):
                raise ValueError(
                    f"options.posthoc_compare entry {entry!r}: after '|' name the "
                    f"factor(s) to compare {var} within, each once and other than "
                    f"{var}, e.g. '{var} | {next((f for f in factors if f != var), 'B')}'.")
            # Canonical spelling, so 'group|limb' and 'group | limb' are one entry.
            requested.append(var if by is None else f"{var} | {' * '.join(by)}")
        return list(dict.fromkeys(requested))

    def _reference_level(self, var):
        """The reference level of ``var`` for 'trt.vs.ctrl', or None for the
        first level. Raises ValueError if a named level does not exist; called
        outside _pairwise_for's try block so the error reaches the user."""
        ref = getattr(self, '_posthoc_ref', {}) or {}
        lev = ref.get(var, ref.get(None))
        if lev is None:
            return None
        c = self.data[var]
        levels = [str(x) for x in (c.cat.categories if hasattr(c, 'cat')
                                   else c.dropna().unique())]
        if lev not in levels:
            if var in ref:
                raise ValueError(f"posthoc_reference: {var!r} has no level {lev!r} "
                                 f"(levels: {', '.join(levels)})")
            return None          # a bare level name applies only where it exists
        return lev

    def _contrasts(self, emm, var, adjust):
        """emmeans contrasts of ``var`` in the direction options.posthoc_contrasts
        asks for -- one method, so a table never holds both directions."""
        method = getattr(self.options, 'posthoc_contrasts', 'pairwise') or 'pairwise'
        if method != 'trt.vs.ctrl':
            return ro.r('function(e, m, a) emmeans::contrast(e, method = m, adjust = a)')(
                emm, method, adjust)
        ref = self._reference_level(var)
        fn = ro.r('function(e, v, a, r) { lv <- as.character(e@levels[[v]]); '
                  'k <- if (!nzchar(r)) 1L else match(r, lv); '
                  'emmeans::contrast(e, method = "trt.vs.ctrl", ref = k, adjust = a) }')
        return fn(emm, var, adjust, ref if ref is not None else '')

    def _contrast_label(self):
        """How the rows of a pairwise table are formed, for Summary.txt."""
        m = getattr(self.options, 'posthoc_contrasts', 'pairwise')
        if m == 'revpairwise':
            return 'revpairwise (later level minus earlier level)'
        if m == 'trt.vs.ctrl':
            ref = getattr(self, '_posthoc_ref', {}) or {}
            r = ', '.join(f'{k} = {v}' if k else v for k, v in ref.items()) or 'the first level'
            return f'trt.vs.ctrl (each level minus the reference: {r})'
        return 'pairwise (earlier level minus later level, in level order)'

    def _pairwise_for(self, r_obj, var, by_factors=None, key=None):
        """Pairwise contrasts + rich posthoc table for factor ``var``, conditional
        on ``by_factors``: ``var``'s levels are compared within each cell of those
        factors. With no by_factors the comparison is marginal. Returns
        (contrasts_adj, posthoc_df, emm_df); any element may be None.

        Conditional comparisons are computed cell-by-cell with the marginal form
        ``emmeans(~ var, at = list(<other factors fixed>))`` rather than a single
        ``emmeans(~ var | by)``: for this glmmTMB/pymer4 model the ``by`` form makes
        emmeans drop the factor labels (contrast/by columns come back as integer
        codes), whereas the ``at=`` form keeps proper labels. The cell labels are
        supplied here, and EMM display values come from the labelled full grid.

        When ``by_factors`` leaves some factors out ('group | limb'), the at= form
        averages over them, as emmeans does for any factor it is not given; the
        EMM display values then come from the grid over var and by_factors
        alone. ``key`` is the posthoc_compare entry the result is filed under.
        """
        import rpy2.robjects.pandas2ri as p2ri
        import itertools
        by_factors = [b for b in (by_factors or []) if b]
        key = key or var
        others = [f for f in (self.options.x or []) if f != var]
        averaged = [f for f in others if f not in by_factors]
        adj = self.options.posthoc_correction
        ct_adj = ct_raw = emm_df = None
        posthoc_df = pd.DataFrame()
        # The unadjusted contrasts carry their 95% CI, which becomes diffCI. It
        # is unadjusted on purpose: the default correction, Holm, has no
        # compatible interval (emmeans silently substitutes Bonferroni), and
        # posthoc_family re-corrects the p-values here, past anything emmeans'
        # own adjusted interval would know about.
        _raw_pairs = lambda e: ro.r('as.data.frame')(ro.r('summary')(
            self._contrasts(e, var, 'none'), infer=ro.BoolVector([True, True])))
        try:
            ro.globalenv['kbstat_cmp_model'] = r_obj
            if not by_factors:
                # Marginal comparison of var (averaged over any other factors).
                _emm = ro.r(f'emmeans::emmeans(kbstat_cmp_model, ~ {var})')
                ct_adj = p2ri.rpy2py(ro.r('as.data.frame')(self._contrasts(_emm, var, adj)))
                ct_raw = p2ri.rpy2py(_raw_pairs(_emm))
                _emm_resp = ro.r(f'emmeans::emmeans(kbstat_cmp_model, ~ {var}, {self._resp_emm_arg()})')
                ro.r.assign('._emm_df_tmp', ro.r('as.data.frame')(_emm_resp))
                ro.r(f'._emm_df_tmp[["{var}"]] <- as.character(._emm_df_tmp[["{var}"]])')
                emm_df = p2ri.rpy2py(ro.r('._emm_df_tmp'))
                posthoc_df = self._build_posthoc_table(var, [], emm_df, ct_adj, ct_raw)
            else:
                # Conditional: one labelled marginal comparison per cell of the
                # other factors, via at=. Per-cell p-values are corrected within
                # the cell (across var's pairs there).
                def _levels(b):
                    c = self.data[b]
                    return [str(x) for x in (c.cat.categories if hasattr(c, 'cat')
                                             else sorted(c.dropna().unique()))]
                by_levels = {b: _levels(b) for b in by_factors}
                adj_parts, raw_parts = [], []
                for combo in itertools.product(*[by_levels[b] for b in by_factors]):
                    at_str = ', '.join(f'{b} = "{lvl}"' for b, lvl in zip(by_factors, combo))
                    _emm = ro.r(f'emmeans::emmeans(kbstat_cmp_model, ~ {var}, at = list({at_str}))')
                    ca = p2ri.rpy2py(ro.r('as.data.frame')(self._contrasts(_emm, var, adj)))
                    cr = p2ri.rpy2py(_raw_pairs(_emm))
                    for dfc in (ca, cr):
                        for b, lvl in zip(by_factors, combo):
                            dfc[b] = lvl  # supply the cell labels ourselves
                    adj_parts.append(ca); raw_parts.append(cr)
                cell_sizes = [len(a) for a in adj_parts]
                ct_adj = pd.concat(adj_parts, ignore_index=True) if adj_parts else None
                ct_raw = pd.concat(raw_parts, ignore_index=True) if raw_parts else None
                # Widen the family beyond the single cell if asked to. Done on the
                # concatenated contrasts, so the plot brackets (ct_adj) and the
                # exported table stay in agreement automatically.
                ct_adj = self._apply_posthoc_family(key, ct_adj, ct_raw, cell_sizes)
                # EMM display values come from the labelled full interaction grid,
                # or, when factors are averaged over, from the grid without them.
                emm_df = self._emm_df_full
                if averaged:
                    grid = [var] + by_factors
                    ro.r.assign('._emm_by_tmp', ro.r('as.data.frame')(ro.r(
                        f'emmeans::emmeans(kbstat_cmp_model, ~ {" * ".join(grid)}, {self._resp_emm_arg()})')))
                    for _fc in grid:
                        ro.r(f'._emm_by_tmp[["{_fc}"]] <- as.character(._emm_by_tmp[["{_fc}"]])')
                    emm_df = p2ri.rpy2py(ro.r('._emm_by_tmp'))
                    self._emm_grid_by_entry[key] = emm_df
                cond_tbl = self._build_posthoc_table(var, by_factors, emm_df, ct_adj, ct_raw)
                # Marginal comparison (averaged over the conditioning factors),
                # added to the TABLE only — NOT to ct_adj (the plot brackets) — as a
                # leading block with every conditioning column set to 'any'.
                _emm_m = ro.r(f'emmeans::emmeans(kbstat_cmp_model, ~ {var})')
                cma = p2ri.rpy2py(ro.r('as.data.frame')(self._contrasts(_emm_m, var, adj)))
                cmr = p2ri.rpy2py(_raw_pairs(_emm_m))
                ro.r.assign('._emm_m_tmp', ro.r('as.data.frame')(
                    ro.r(f'emmeans::emmeans(kbstat_cmp_model, ~ {var}, {self._resp_emm_arg()})')))
                ro.r(f'._emm_m_tmp[["{var}"]] <- as.character(._emm_m_tmp[["{var}"]])')
                marg_emm_df = p2ri.rpy2py(ro.r('._emm_m_tmp'))
                marg_tbl = self._build_posthoc_table(var, [], marg_emm_df, cma, cmr)
                for i, b in enumerate(by_factors):
                    marg_tbl.insert(i, b, 'any')
                posthoc_df = pd.concat([marg_tbl, cond_tbl], ignore_index=True)
        except Exception:
            pass
        return ct_adj, posthoc_df, emm_df

    def _interaction_terms(self):
        """The two-way interactions of factors that the ANOVA tests, as (A, B)
        pairs in the order of options.x. Interactions with a covariate have no
        levels to contrast, and three-way and higher ones are left out (see
        _interaction_contrasts)."""
        if self.anova_table is None or 'Term' not in self.anova_table.columns:
            return []
        factors = list(self.options.x or [])
        pairs = []
        for term in self.anova_table['Term'].astype(str):
            parts = term.split(':')
            if len(parts) == 2 and all(p in factors for p in parts):
                pairs.append(tuple(sorted(parts, key=factors.index)))
        return pairs

    def _interaction_contrasts(self, r_obj):
        """Interaction contrasts -- differences of differences -- for every
        two-way interaction of factors in the model.

        For each pair of levels (a1, a2) of A and each pair (b1, b2) of B the
        estimate is (a1 - a2 at b2) - (a1 - a2 at b1): how much the A contrast
        changes from b1 to b2, so that a positive value is an increase (equally,
        how much b2 - b1 changes from a2 to a1). The A contrast keeps the
        direction of the pairwise tables, a1 - a2; B runs forwards, b2 - b1,
        which is emmeans::contrast(emmeans(m, ~ A * B), interaction =
        c("pairwise", "revpairwise")). Other factors are averaged over, exactly
        as the A:B row of the ANOVA averages over them; with 2 x 2 levels the
        single contrast is that row's test (t^2 = F). Its CI is the interval
        of the interaction effect itself, which the F test does not give.

        Each term is one family for posthoc_correction (A pairs x B pairs
        contrasts). diffCI is unadjusted, as in the pairwise tables, and so
        matches p, not pCorr.

        Three-way and higher interactions are left out: their contrasts are
        differences of differences of differences, which few readers can
        interpret, and their number grows multiplicatively. The A:B contrasts
        within each level of C would answer the usual follow-up question, but
        they would not be tests of any ANOVA row; the ANOVA's etaSqp CI covers
        the three-way term itself.
        """
        import rpy2.robjects.pandas2ri as p2ri
        import itertools
        self.posthoc_interaction = None
        self._posthoc_interaction_info = []
        pairs = self._interaction_terms()
        if r_obj is None or not pairs:
            return None
        adj = self.options.posthoc_correction or 'none'
        link = self._fitted_link() or 'identity'
        ci_kind = ('' if self.options.y_transform else
                   'diff' if link == 'identity' else
                   'ratio' if link in ('log', 'logit') else '')
        inv = self._inverse_fn
        ro.globalenv['kbstat_int_model'] = r_obj
        tables = []
        for A, B in pairs:
            try:
                emm = ro.r(f'emmeans::emmeans(kbstat_int_model, ~ {A} * {B})')
                lev = {str(k): [str(v) for v in vals]
                       for k, vals in zip(ro.r('names')(ro.r('levels')(emm)),
                                          ro.r('levels')(emm))}
                ct = ro.r('function(e, a) emmeans::contrast(e, interaction = '
                          'c("pairwise", "revpairwise"), adjust = a)')
                raw_s = ro.r('summary')(ct(emm, 'none'), infer=ro.BoolVector([True, True]))
                adj_s = ro.r('summary')(ct(emm, adj), infer=ro.BoolVector([False, True]))
                raw = p2ri.rpy2py(ro.r('as.data.frame')(raw_s))
                padj = p2ri.rpy2py(ro.r('as.data.frame')(adj_s))
                mesg = [str(m) for m in (ro.r('function(s) attr(s, "mesg")')(adj_s) or [])]
                # Response-scale cell means for diff, averaged like the test.
                # Labels made character in R: rpy2 would hand factors over as codes.
                cells = p2ri.rpy2py(ro.r(
                    f'function(m) {{ d <- as.data.frame(emmeans::emmeans(m, ~ {A} * {B}, '
                    f'{self._resp_emm_arg()})); d${A} <- as.character(d${A}); '
                    f'd${B} <- as.character(d${B}); d }}')(r_obj))
            except Exception as exc:
                warnings.warn(f'Interaction contrasts for {A}:{B} could not be computed '
                              f'({type(exc).__name__}: {exc}).', stacklevel=2)
                continue
            val_col = next((c for c in ('emmean', 'mean.class', 'rate', 'response', 'prob')
                            if c in cells.columns), None)

            def cell(a, b):
                r = cells[(cells[A].astype(str) == a) & (cells[B].astype(str) == b)]
                if not len(r) or val_col is None:
                    return np.nan
                v = float(r.iloc[0][val_col])
                return float(inv(np.array([v]))[0]) if (inv is not None and self.options.y_transform) else v
            # emmeans orders pairwise contrasts (1,2), (1,3), ..., (2,3), ...
            # but revpairwise ones by the later level: 2-1, 3-1, 3-2, 4-1, ...
            # (the two agree up to three levels), with A's contrast varying
            # fastest. The rows are rebuilt from that order rather than parsed
            # from the labels, which glmmTMB models can return as integer codes.
            lb = lev[B]
            b_pairs = [(lb[i], lb[j]) for j in range(1, len(lb)) for i in range(j)]
            combos = [(a, b) for b in b_pairs
                      for a in itertools.combinations(lev[A], 2)]
            if len(combos) != len(raw):
                warnings.warn(f'Interaction contrasts for {A}:{B}: unexpected number of '
                              'rows from emmeans; skipped.', stacklevel=2)
                continue
            lo_c = next((c for c in ('lower.CL', 'asymp.LCL') if c in raw.columns), None)
            hi_c = next((c for c in ('upper.CL', 'asymp.UCL') if c in raw.columns), None)
            ratio_c = 't.ratio' if 't.ratio' in raw.columns else 'z.ratio'
            rows = []
            for ((a1, a2), (b1, b2)), (_, r), (_, ra) in zip(combos, raw.iterrows(), padj.iterrows()):
                est, se = float(r['estimate']), float(r['SE'])
                lo = float(r[lo_c]) if lo_c else np.nan
                hi = float(r[hi_c]) if hi_c else np.nan
                # The contrast written out, so that a row reads without the
                # Summary: ASCII only, as Excel misreads a UTF-8 csv without BOM.
                row = {'Term': f'{A}:{B}', f'{A}_1': a1, f'{A}_2': a2, f'{B}_1': b1, f'{B}_2': b2,
                       'contrast': f'({a1} - {a2})@{b2} - ({a1} - {a2})@{b1}',
                       'diff': (cell(a1, b2) - cell(a2, b2)) - (cell(a1, b1) - cell(a2, b1))}
                if ci_kind == 'diff':
                    row['diffCI'] = f'({lo:.3f}, {hi:.3f})'
                elif ci_kind == 'ratio':
                    row['ratio'] = float(np.exp(est))
                    row['ratioCI'] = f'({np.exp(lo):.3f}, {np.exp(hi):.3f})'
                if ci_kind != 'diff':
                    # The test is on the model scale; its estimate goes with SE.
                    row['estimate'] = est
                p_corr = float(ra['p.value'])
                row.update({'SE': se, 't': float(r[ratio_c]),
                            'df': float(r['df']) if 'df' in raw.columns else float('inf'),
                            'p': float(r['p.value']), 'pCorr': p_corr,
                            'significance': self._stars(p_corr)})
                rows.append(row)
            tables.append(pd.DataFrame(rows))
            self._posthoc_interaction_info.append(
                {'term': f'{A}:{B}', 'n': len(rows),
                 'adjust': next((m for m in mesg if m.startswith('P value adjustment')), '')})
        if not tables:
            return None
        tbl = pd.concat(tables, ignore_index=True)
        # Factor columns of terms a row does not belong to stay blank.
        lead = ['Term'] + [c for c in tbl.columns if c.endswith(('_1', '_2'))] + ['contrast']
        tbl = tbl[lead + [c for c in tbl.columns if c not in lead]]
        tbl[lead] = tbl[lead].fillna('')
        self.posthoc_interaction = tbl
        return tbl

    def _apply_posthoc_family(self, var, ct_adj, ct_raw, cell_sizes):
        """Re-correct the conditional contrasts over a wider family, per
        ``options.posthoc_family``. Returns ct_adj with its ``p.value`` replaced
        (or unchanged for 'cell'), and records what was done for Summary.txt.

        'pooled' pools every cell's contrasts into one family and corrects the
        RAW p-values once. 'cross' keeps the per-cell correction and multiplies
        by the number of cells: each cell is then held to alpha / n_cells, so a
        Bonferroni argument over the cells controls the union at alpha without
        needing the cells to be the same size (which emmeans' own `cross.adjust`
        does require).

        Only 'pooled' is available for the exact within-family methods, and only
        by falling back -- see _normalize_options, which resolves that before any
        of this runs.
        """
        n_cells = len(cell_sizes)
        fam = self.options.posthoc_family
        adj = str(self.options.posthoc_correction or 'none').strip().lower()
        info = {'family': fam, 'n_cells': n_cells, 'cell_sizes': cell_sizes,
                'correction': adj, 'n_tests': int(sum(cell_sizes))}
        self._posthoc_family_info[var] = info
        if ct_adj is None or ct_raw is None or n_cells < 2 or fam == 'cell':
            # A single cell makes all three definitions the same family.
            info['family'] = 'cell' if n_cells < 2 else fam
            return ct_adj
        if fam == 'pooled':
            ct_adj = ct_adj.copy()
            ct_adj['p.value'] = _adjust_pvalues(ct_raw['p.value'].to_numpy(float), adj)
        else:  # 'cross'
            if adj in _POSTHOC_ADJUST_MAP and max(cell_sizes) == 1:
                # Provable, not a matter of taste: with one contrast per cell the
                # within-cell stage is the identity, so 'cross' degenerates to a
                # plain Bonferroni over the cells, which step-down Holm (and the
                # FDR methods) beat at the same family-wise level. With two or
                # more contrasts per cell neither choice dominates, so no advice
                # is offered there.
                warnings.warn(
                    f"posthoc_family='cross' with posthoc_correction={adj!r} and "
                    f"1 comparison per cell: the within-cell stage is the identity, "
                    f"so this is a plain Bonferroni over the {n_cells} cells. "
                    "posthoc_family='pooled' controls the same family-wise error "
                    "rate and is uniformly more powerful here.", stacklevel=2)
            ct_adj = ct_adj.copy()
            ct_adj['p.value'] = np.minimum(
                1.0, n_cells * ct_adj['p.value'].to_numpy(float))
        return ct_adj

    def _build_posthoc_table(self, factor_col, by_factors, emm_df, ct_adj, ct_raw):
        """Rich pairwise posthoc DataFrame for ``factor_col``, conditional on
        ``by_factors`` — one block of comparisons per cell of those factors, with
        the cell levels as leading columns. EMM lookups are within the cell."""
        by_factors = [b for b in (by_factors or []) if b]
        if not (emm_df is not None and ct_adj is not None and ct_raw is not None
                and factor_col in emm_df.columns):
            return emm_df if emm_df is not None else pd.DataFrame()

        def _parse_level(part, levels):
            # emmeans wraps level names containing special characters (e.g. the
            # hyphen in 'Med-ADHD') in parentheses in the contrast label; strip a
            # surrounding pair so the level matches the EMM table — otherwise the
            # EMM lookup misses and the response-scale difference comes out NaN.
            p = part.strip()
            p_np = p[1:-1] if len(p) >= 2 and p[0] == '(' and p[-1] == ')' else p
            for lev in levels:
                ls = str(lev)
                if p == ls or p_np == ls or p == f'{factor_col}{ls}' or p == f'{factor_col} {ls}':
                    return lev
            return p_np

        inv = self._inverse_fn  # None if no transform

        def _bt(val):
            return float(inv(np.array([val]))[0]) if inv is not None else float(val)

        emm_col = next((c for c in ('emmean', 'mean.class', 'rate', 'response', 'prob')
                        if c in emm_df.columns), emm_df.columns[1])
        lo_col = next((c for c in ('lower.CL', 'lower_CL', 'asymp.LCL') if c in emm_df.columns), None)
        hi_col = next((c for c in ('upper.CL', 'upper_CL', 'asymp.UCL') if c in emm_df.columns), None)

        def _cell_subset(cell):
            sub = emm_df
            for b, v in cell.items():
                if b in sub.columns:
                    sub = sub[sub[b].astype(str) == str(v)]
            return sub

        def _emm_ci_str(lev, cell):
            row = _cell_subset(cell)
            row = row[row[factor_col] == lev]
            if len(row) == 0:
                return ''
            r = row.iloc[0]
            emm = _bt(r[emm_col])
            lo = _bt(r[lo_col]) if lo_col else np.nan
            hi = _bt(r[hi_col]) if hi_col else np.nan
            if np.isnan(lo) or np.isnan(hi):
                return f"{emm:.3f}"
            return f"{emm:.3f} ({lo:.3f}, {hi:.3f})"

        def _emm_val(lev, cell):
            row = _cell_subset(cell)
            row = row[row[factor_col] == lev]
            return _bt(row.iloc[0][emm_col]) if len(row) else np.nan

        # Residual degrees of freedom (n_obs - n_fixed_params) for the effect-size
        # fallback when the contrast test is asymptotic (GLMM: df = Inf). This
        # reproduces the MATLAB kbstat / Paper 2 convention (df2 = model DFE) so
        # the SMD / partial eta-squared are not degenerate; see _f2smd below.
        _rm = getattr(self.model, 'r_model', getattr(self.model, 'model_obj', None))
        try:
            _n_obs = int(ro.r('nobs')(_rm)[0])
        except Exception:
            _n_obs = int(len(getattr(self.model, 'fits', []) or
                             getattr(self.model, 'residuals', []) or []))
        _p = self._n_fixed_params(_rm)
        df_resid = float(_n_obs - _p) if (_n_obs and _p and _n_obs > _p) else float('nan')

        # Cohen's d against the total SD of y (see _total_sd); NaN for a GLMM,
        # which keeps the F-based fallback below.
        total_sd = self._total_sd()
        # The contrast CI is on the model scale. It goes beside `diff` only when
        # that is the response scale too; under a log or logit link it becomes
        # a ratio (rate, mean or odds ratio); otherwise there is no interval of
        # the response-scale difference to give, and none is shown.
        link = self._fitted_link() or 'identity'
        ci_kind = ('' if self.options.y_transform else
                   'diff' if link == 'identity' else
                   'ratio' if link in ('log', 'logit') else '')
        ci_lo = next((c for c in ('lower.CL', 'asymp.LCL') if c in ct_raw.columns), None)
        ci_hi = next((c for c in ('upper.CL', 'asymp.UCL') if c in ct_raw.columns), None)
        if not (ci_lo and ci_hi):
            ci_kind = ''

        levels = emm_df[factor_col].astype(str).unique().tolist()
        rows = []
        for (_, cadj), (_, craw) in zip(ct_adj.iterrows(), ct_raw.iterrows()):
            cell = {b: str(cadj[b]) for b in by_factors if b in cadj.index}
            parts = [p.strip() for p in str(cadj['contrast']).split(' - ')]
            lev1 = _parse_level(parts[0], levels) if len(parts) > 0 else ''
            lev2 = _parse_level(parts[1], levels) if len(parts) > 1 else ''
            ratio_col = 't.ratio' if 't.ratio' in cadj.index else 'z.ratio'
            t_val = float(cadj[ratio_col])
            df_val = float(cadj['df']) if 'df' in cadj.index else float('inf')
            # Effect sizes from the 1-df contrast (F = t^2). A finite test df
            # (LMM: Satterthwaite/KR) is used directly; an asymptotic GLMM df
            # (Inf) falls back to the residual df n - p, so SMD / partial
            # eta-squared are the (approximate, liberal) non-zero values the
            # MATLAB kbstat / Paper 2 reported rather than 0 / undefined.
            _F = t_val ** 2
            etasqp = _f2eta_sq_p(_F, 1.0, df_val, n_obs=df_resid)
            if np.isfinite(total_sd) and total_sd > 0:
                smd = abs(float(craw['estimate'])) / total_sd
                label = _d_label(smd, self.options.effect_labels)
            else:
                smd = _f2smd(_F, 1.0, df_val, n_obs=df_resid)
                label = _effect_label_eta(etasqp, self.options.effect_labels)
            p_raw = float(craw['p.value'])
            p_corr = float(cadj['p.value'])
            diff = _emm_val(lev1, cell) - _emm_val(lev2, cell)
            row = {b: cell[b] for b in by_factors if b in cell}  # leading cell columns
            row.update({
                'contrast': f'{lev1} - {lev2}',
                f'{factor_col}_1': str(lev1),
                f'{factor_col}_2': str(lev2),
                'emm_1': _emm_ci_str(lev1, cell),
                'emm_2': _emm_ci_str(lev2, cell),
                'diff': diff,
            })
            if ci_kind:
                lo, hi = float(craw[ci_lo]), float(craw[ci_hi])
                if ci_kind == 'diff':
                    row['diffCI'] = f'({lo:.3f}, {hi:.3f})'
                else:
                    row['ratio'] = float(np.exp(float(craw['estimate'])))
                    row['ratioCI'] = f'({np.exp(lo):.3f}, {np.exp(hi):.3f})'
            row.update({
                't': t_val, 'df': df_val,
                'p': p_raw, 'pCorr': p_corr, 'SMD': smd, 'etaSqp': etasqp,
                # Labelled from d where there is one; a GLMM's fallback d is
                # liberal, so its label comes from partial eta-squared, as the
                # MATLAB kbstat emm post-hoc did.
                'effectSize': label, 'significance': self._stars(p_corr),
            })
            rows.append(row)
        return pd.DataFrame(rows)

    def _n_fixed_params(self, r_obj):
        """Number of fixed-effect columns in the fitted model.

        Asked of R rather than read off the model wrapper: only the glmmTMB
        wrapper carries a `.coefs` table, pymer4's lmer does not, so the wrapper
        route silently counted 0 on the Gaussian LMM path and turned every
        fallback effect size into NaN. fixef() serves both engines -- lme4
        returns a plain vector, glmmTMB a list whose conditional component is
        the fixed-effect one. An ordinal model counts its thresholds too:
        they are fixed parameters, the intercepts of the cumulative logits.
        """
        if isinstance(self.model, Clmm):
            try:
                return int(len(self.model.coefs))
            except Exception:
                return 0
        if r_obj is not None:
            try:
                return int(ro.r('function(m) { fe <- fixef(m); '
                                'if (is.list(fe)) fe <- fe$cond; length(fe) }')(r_obj)[0])
            except Exception:
                pass
        try:
            return int(len(self.model.coefs))
        except Exception:
            return 0

    def _profile_level_order(self, B):
        """Ordered level labels for factor B: options.x_order[B] if given, else B's
        existing categorical / first-appearance order (as strings)."""
        xo = self.options.x_order
        order = None
        if isinstance(xo, dict):
            order = xo.get(B)
        elif isinstance(xo, list) and self.options.x and B == self.options.x[0]:
            order = xo
        if order:
            return [str(v) for v in order]
        col = self.data[B]
        cats = col.cat.categories if hasattr(col, 'cat') else pd.unique(col.dropna())
        return [str(v) for v in cats]

    def _profile_positions(self, order):
        """Numeric positions for the ordered levels: the labels' numeric values when
        all parse as numbers (respecting real spacing), else equal-spaced ranks."""
        try:
            return [float(str(l)) for l in order]
        except (ValueError, TypeError):
            return [float(i + 1) for i in range(len(order))]

    def _profile_partners(self, B):
        """Fixed factors that share an interaction term with B."""
        ia = self.options.interaction
        if ia and not isinstance(ia[0], list):
            ia = [ia]
        factors = list(self.options.x or [])
        partners = []
        for pair in (ia or []):
            if B in pair:
                for f in pair:
                    if f != B and f in factors and f not in partners:
                        partners.append(f)
        return partners

    def _profile_trend(self, r_obj, B, partners, positions):
        """Layer 2 trend rows: each partner factor's interaction with B as a focused
        1-df linear trend, plus the factor-omnibus A:B from the ANOVA table. The
        trend is a custom linear contrast over B whose weights are proportional to
        the (centered) numeric positions — so its test matches the equal-spaced
        polynomial trend when spacing is equal, and honours real numeric spacing
        otherwise. Weights are slope-normalised, so the estimate is the per-unit
        slope of A's contrast across B. Returns a list of dict rows."""
        import rpy2.robjects.pandas2ri as p2ri
        import re
        rows = []
        if r_obj is None:
            return rows
        for A in partners:
            # Factor-omnibus A:B from the already-computed ANOVA (order-independent).
            if self.anova_table is not None:
                for _, ar in self.anova_table.iterrows():
                    term = str(ar.get('Term', ''))
                    parts = set(re.split(r'[:*x×]', term.replace(' ', '')))
                    if A in parts and B in parts and len(parts) == 2:
                        rows.append({
                            'factor': A, 'component': 'omnibus (A:B, factor)',
                            'estimate': np.nan,
                            'stat': float(ar.get('F', np.nan)) if 'F' in ar.index else np.nan,
                            'df1': float(ar.get('DF1', np.nan)) if 'DF1' in ar.index else np.nan,
                            'df2': float(ar.get('DF2', np.nan)) if 'DF2' in ar.index else np.nan,
                            'p': float(ar.get('p', np.nan)) if 'p' in ar.index else np.nan,
                        })
                        break
            # Linear-trend component: a custom linear contrast over B with weights
            # proportional to the centered numeric positions (slope-normalised, so
            # the estimate is the per-unit slope of A's contrast across B). Reduces
            # to emmeans' equal-spaced 'poly' linear trend when spacing is equal.
            try:
                pmean = sum(positions) / len(positions)
                ss = sum((p - pmean) ** 2 for p in positions)
                if ss > 0:
                    w = ','.join(repr((p - pmean) / ss) for p in positions)
                    ro.globalenv['kbstat_cmp_model'] = r_obj
                    df = p2ri.rpy2py(ro.r(
                        f'as.data.frame(emmeans::contrast(emmeans::emmeans('
                        f'kbstat_cmp_model, ~ {B} * {A}), interaction = list('
                        f'{B} = list(linear = c({w})), {A} = "pairwise")))'))
                    pw_col = next((c for c in df.columns if str(c).endswith('_pairwise')), None)
                    ratio_col = next((c for c in ('t.ratio', 'z.ratio') if c in df.columns), None)
                    acol = self.data[A]
                    alev = [str(v) for v in (acol.cat.categories if hasattr(acol, 'cat')
                                             else pd.unique(acol.dropna()))]
                    label = f'{alev[0]} - {alev[1]}' if len(alev) == 2 else ''
                    # For 3+ levels emmeans returns integer codes in the *_pairwise
                    # column for this model class (the same label-dropping quirk
                    # documented in _pairwise_for), which would leave the trend rows
                    # unjoinable to the contrasts they describe. Fetch the real
                    # labels from pairs() on the same emmeans grid, so the ordering
                    # comes from emmeans itself rather than from the data's factor
                    # order (which x_order may have changed).
                    pair_labels = []
                    if not label:
                        try:
                            _lab = p2ri.rpy2py(ro.r(
                                f'as.data.frame(pairs(emmeans::emmeans('
                                f'kbstat_cmp_model, ~ {A})))'))
                            if 'contrast' in _lab.columns:
                                pair_labels = [str(v) for v in _lab['contrast']]
                        except Exception:
                            pair_labels = []
                    for _i, (_, rr) in enumerate(df.iterrows()):
                        rows.append({
                            'factor': A,
                            'component': 'linear trend (A:B slope, 1 df)',
                            'contrast': (label
                                         or (pair_labels[_i] if _i < len(pair_labels)
                                             else (str(rr[pw_col]) if pw_col else ''))),
                            'estimate': float(rr['estimate']) if 'estimate' in df.columns else np.nan,
                            'stat': float(rr[ratio_col]) if ratio_col else np.nan,
                            'df1': 1.0,
                            'df2': float(rr['df']) if 'df' in df.columns else float('inf'),
                            'p': float(rr['p.value']) if 'p.value' in df.columns else np.nan,
                        })
            except Exception:
                pass
        return rows

    #: Highest trend component reported on its own; anything beyond is one
    #: joint test, since a quartic in five dose steps is rarely interpretable.
    _TREND_MAX_ORDER = 3

    _TREND_R = '''
        function(emm, p, by, max_order) {
          k <- length(p)
          cp <- contr.poly(k, scores = p)
          meth <- list(linear = (p - mean(p)) / sum((p - mean(p))^2))
          if (k >= 3 && max_order >= 2) meth$quadratic <- cp[, 2]
          if (k >= 4 && max_order >= 3) meth$cubic <- cp[, 3]
          ct <- emmeans::contrast(emm, method = meth)
          main <- as.data.frame(summary(ct, infer = c(TRUE, TRUE)))
          rem <- NULL
          if (k - 1 > max_order) {
            rm <- lapply((max_order + 1):(k - 1), function(j) cp[, j])
            names(rm) <- paste0("order", (max_order + 1):(k - 1))
            ct2 <- emmeans::contrast(emm, method = rm)
            rem <- as.data.frame(emmeans::test(
              ct2, joint = TRUE, by = if (length(by)) by else NULL))
          }
          # Factor columns as text: rpy2 hands an R factor over as its codes,
          # which turned 'supp = OJ' into 'supp = 1.0' in the per-cell rows.
          chr <- function(d) { if (!is.null(d)) d[] <- lapply(d, function(c)
                                 if (is.factor(c)) as.character(c) else c); d }
          list(main = chr(main), rem = chr(rem))
        }'''

    def _ordered_levels(self, B):
        """(levels in order, positions) of the ordered variable B.

        Positions are the labels' numeric values when every label parses as a
        number, so dose 1 / 2 / 10 keeps its real spacing; the order is then
        the numeric one unless x_order says otherwise. Non-numeric labels have
        no order of their own, so x_order must give it -- guessing from the
        order of appearance would make the trend depend on how the file was
        sorted.
        """
        present = [str(v) for v in pd.unique(self.data[B].dropna().astype(str))]
        xo = self.options.x_order
        given = [str(v) for v in xo.get(B, [])] if isinstance(xo, dict) else []
        try:
            numeric = {l: float(l) for l in present}
        except ValueError:
            numeric = None
        if given:
            order = [l for l in given if l in present]
            missing = [l for l in present if l not in order]
            if missing:
                raise ValueError(
                    f"options.ordered: x_order for {B!r} does not list the "
                    f"level(s) {missing}")
        elif numeric is not None:
            order = sorted(present, key=numeric.get)
        else:
            raise ValueError(
                f"options.ordered: the levels of {B!r} are not numbers, so their "
                f"order has to be given, e.g. x_order = '{B}: "
                f"{', '.join(present[:3])}'")
        positions = ([numeric[l] for l in order] if numeric is not None
                     else [float(i + 1) for i in range(len(order))])
        return order, positions

    def trend(self):
        """Polynomial trend components of every variable in options.ordered.

        Contrasts on the estimated marginal means, on the link scale, with
        orthogonal polynomial weights for the level positions (R's contr.poly
        with scores). The model is not touched: the components split the
        variable's k-1 degrees of freedom into focused 1-df questions -- does
        it rise steadily, does it bend -- which can be significant where the
        diffuse omnibus is not. The linear weights are slope-normalised, so its
        estimate is the change per unit of position (per step when the
        positions are ranks); the higher components are in contrast units and
        are read by their tests. The components are planned and orthogonal, so
        their p-values are not corrected.

        When B shares a model term with another categorical predictor, the
        trend is reported within each of that predictor's levels as well,
        since the marginal trend averages over an interaction that may differ
        in direction between them.
        """
        import rpy2.robjects.pandas2ri as p2ri
        self.trend_results = {}
        names = list(self.options.ordered or [])
        if not names or self.model is None:
            return self.trend_results
        r_obj = getattr(self.model, 'r_model', getattr(self.model, 'model_obj', None))
        factors = list(self.options.x or [])
        cats = factors + [c for c in (self.options.covariate or [])
                          if c in self.data.columns
                          and not pd.api.types.is_numeric_dtype(self.data[c])]
        for B in names:
            if B not in self.data.columns:
                raise ValueError(f"options.ordered: {B!r} is not a column of the data")
            if B not in cats:
                if B in (self.options.covariate or []):
                    raise ValueError(
                        f"options.ordered: {B!r} is a numeric covariate, which has "
                        f"an order already. For a curved effect write it as "
                        f"covariate = '{B}^2'.")
                raise ValueError(f"options.ordered: {B!r} is not a factor or "
                                 "categorical covariate of the model")
            order, positions = self._ordered_levels(B)
            if len(order) < 3:
                warnings.warn(
                    f"options.ordered: {B!r} has {len(order)} levels; with two the "
                    "trend is the single contrast, so none is reported.", stacklevel=2)
                continue
            partners = []
            terms = self.anova_table['Term'] if self.anova_table is not None else []
            for term in terms:
                parts = str(term).split(':')
                if B in parts and len(parts) > 1:
                    partners += [f for f in parts
                                 if f != B and f in cats and f not in partners]
            rows = []
            for by in ([[]] + ([partners] if partners else [])):
                rows += self._trend_rows(r_obj, B, order, positions, by, p2ri)
            self.trend_results[B] = {'order': order, 'positions': positions,
                                     'partners': partners, 'table': pd.DataFrame(rows)}
        return self.trend_results

    def _trend_rows(self, r_obj, B, order, positions, by, p2ri):
        """Trend rows for B, marginal (by = []) or within the cells of `by`."""
        ro.globalenv['kbstat_trend_model'] = r_obj
        spec = f'~ {B}' + (f' | {" * ".join(by)}' if by else '')
        emm = ro.r(f'suppressMessages(emmeans::emmeans(kbstat_trend_model, {spec}))')
        levs = [str(v) for v in
                ro.r('function(e, v) as.character(levels(e)[[v]])')(emm, B)]
        # The model's level labels may be spelled differently from the data's
        # ('1' against '1.0'), so a label that does not match is matched by value.
        pos_of = dict(zip(order, positions))
        pos = []
        for l in levs:
            if l in pos_of:
                pos.append(pos_of[l])
                continue
            try:
                pos.append(next(p for o, p in pos_of.items() if float(o) == float(l)))
            except (StopIteration, ValueError):
                raise RuntimeError(
                    f"options.ordered: could not match the levels of {B!r} in the "
                    f"model ({levs}) to their order ({order})") from None
        res = ro.r(self._TREND_R)(emm, ro.FloatVector(pos), ro.StrVector(by),
                                  self._TREND_MAX_ORDER)
        main = p2ri.rpy2py(res[0])
        rem = None if res[1] is ro.NULL else p2ri.rpy2py(res[1])

        def _cell(row):
            if not by:
                return 'all'
            return ', '.join(f'{self._disp(v)} = {row[v]}' for v in by)

        stat = next((c for c in ('t.ratio', 'z.ratio') if c in main.columns), None)
        lo = next((c for c in ('lower.CL', 'asymp.LCL') if c in main.columns), None)
        hi = next((c for c in ('upper.CL', 'asymp.UCL') if c in main.columns), None)
        rows = []
        for _, r in main.iterrows():
            rows.append({'cell': _cell(r), 'component': str(r['contrast']),
                         'estimate': float(r['estimate']), 'SE': float(r['SE']),
                         'CI_low': float(r[lo]) if lo else np.nan,
                         'CI_high': float(r[hi]) if hi else np.nan,
                         'df1': 1.0,
                         'df2': float(r['df']) if 'df' in main.columns else np.inf,
                         'stat': float(r[stat]) if stat else np.nan,
                         'p': float(r['p.value'])})
        if rem is not None:
            for _, r in rem.iterrows():
                rows.append({'cell': _cell(r),
                             'component': f'beyond cubic ({int(r["df1"])} df, joint)',
                             'estimate': np.nan, 'SE': np.nan, 'CI_low': np.nan,
                             'CI_high': np.nan, 'df1': float(r['df1']),
                             'df2': float(r['df2']), 'stat': float(r['F.ratio']),
                             'p': float(r['p.value'])})
        for r in rows:
            r['significance'] = self._stars(r['p'])
        return rows

    def profile_across(self):
        """Level-wise profile analysis across the ordered factor options.profile_across.

        See the KbstatOptions.profile_across docstring for the full description.
        Populates self.profile_across_result (a dict) and self.fig_profile_across.
        Requires a fitted model with post-hoc already run (needs self._emm_df_full).
        """
        self.profile_across_result = None
        self.fig_profile_across = None
        self.fig_profile_contrast = None
        pa = self.options.profile_across
        if isinstance(pa, (list, tuple)):
            pa = pa[0] if pa else ''
        B = str(pa or '').strip()
        if not B:
            return None
        if self.model is None:
            raise RuntimeError('Call fit()/posthoc() before profile_across()')
        factors = list(self.options.x or [])
        if B not in factors:
            warnings.warn(
                f"profile_across='{B}' is not a fixed-effect factor (x={factors}); "
                "skipping the profile analysis.", stacklevel=2)
            return None
        order = self._profile_level_order(B)
        positions = self._profile_positions(order)
        partners = self._profile_partners(B)
        if len(order) < 3:
            warnings.warn(
                f"profile_across='{B}' has only {len(order)} level(s); the linear "
                "trend across <3 levels is degenerate (equals the single contrast). "
                "Interpret with care.", stacklevel=2)
        if not partners:
            warnings.warn(
                f"profile_across='{B}' does not interact with any fixed factor, so "
                "the per-level profile is flat by construction and no trend is "
                f"defined. Add {B} to an interaction (e.g. interaction='A, {B}').",
                stacklevel=2)
        r_obj = getattr(self.model, 'r_model', getattr(self.model, 'model_obj', None))
        per_level = {}
        per_level_link = {}
        for A in partners:
            ct_adj, ph_df, _ = self._pairwise_for(r_obj, A, [B])
            if ph_df is not None and len(ph_df):
                per_level[A] = ph_df
            # emmeans' own contrast table, on the LINK scale: `estimate` and `SE`
            # are what the contrast figure needs, and reconstructing them from the
            # response-scale posthoc table is neither exact nor necessary.
            if ct_adj is not None and len(ct_adj):
                per_level_link[A] = ct_adj
        trend_rows = self._profile_trend(r_obj, B, partners, positions)
        trend_df = None
        if trend_rows:
            trend_df = pd.DataFrame(trend_rows)
            _cols = ['factor', 'contrast', 'component', 'estimate', 'stat', 'df1', 'df2', 'p']
            trend_df = trend_df.reindex(columns=[c for c in _cols if c in trend_df.columns])
        self.profile_across_result = {
            'factor': B,
            'order': order,
            'positions': positions,
            'partners': partners,
            'per_level': per_level,
            'per_level_link': per_level_link,
            'trend': trend_df,
        }
        try:
            self.fig_profile_across = self._plot_profile_across()
        except Exception:
            self.fig_profile_across = None
        try:
            self.fig_profile_contrast = self._plot_profile_contrast()
        except Exception:
            self.fig_profile_contrast = None
        return self.profile_across_result

    def _plot_profile_contrast(self):
        """Differential profile plot: the pairwise CONTRASTS between levels of each
        partner factor A, plotted across the ordered factor B, with 95% CIs and the
        fitted 1-df linear trend.

        This is the companion to _plot_profile_across. That figure shows absolute
        EMMs per level of A; the trend statistic reported alongside it is a linear
        trend of the CONTRAST between levels of A, which absolute EMMs do not
        display. Here the contrast itself is the y-axis, so the tested quantity is
        the thing being drawn.

        Scale: for a log link the contrast is a log ratio, so it is shown as a
        ratio on a log axis with a reference line at 1; otherwise it is a plain
        difference on a linear axis with a reference line at 0. Estimates and SEs
        are emmeans' own, on the link scale.

        The fitted straight line is drawn for EVERY significant trend, because the
        p-value is a statement about the slope, so the slope is what the annotation
        refers to and what should be drawn. The estimates and their CIs are plotted
        regardless, so a pattern that departs from a straight line shows up as
        points sitting off the line: the line cannot conceal a bend, it simply does
        not trace one. Suppressing the line for non-collinear patterns was tried
        (1.13.0) and was worse, because it hid significant results; joining the
        estimates instead was also tried and shows the observed shape but not the
        tested quantity, degenerating into an uninterpretable zigzag once the
        profiled factor has more than three levels.
        """
        import matplotlib.pyplot as plt
        res = self.profile_across_result
        if not res or not res.get('partners'):
            return None
        per_link = res.get('per_level_link') or {}
        if not per_link:
            return None
        B, order, positions = res['factor'], res['order'], res['positions']
        trend = res.get('trend')
        log_link = str(getattr(self.options, 'link', '') or '').lower() == 'log'

        partners = [A for A in res['partners'] if A in per_link]
        if not partners:
            return None
        self._apply_font()
        fig, axes = plt.subplots(1, len(partners), figsize=(5.6 * len(partners), 4.4),
                                 squeeze=False)
        pos = np.asarray(positions, dtype=float)

        for ax, A in zip(axes[0], partners):
            ct = per_link[A]
            if B not in ct.columns or 'contrast' not in ct.columns:
                continue
            ref = 1.0 if log_link else 0.0
            ax.axhline(ref, color='#999999', lw=.9, ls=(0, (4, 3)), zorder=1)
            labels = list(dict.fromkeys(str(v) for v in ct['contrast']))
            colors = sns.color_palette(n_colors=max(len(labels), 3))
            notes = []
            for k, lab in enumerate(labels):
                sub = ct[ct['contrast'].astype(str) == lab]
                sub = sub.set_index(sub[B].astype(str)).reindex(order)
                est = sub['estimate'].to_numpy(dtype=float)
                se = (sub['SE'].to_numpy(dtype=float) if 'SE' in sub.columns
                      else np.full(len(est), np.nan))
                good = np.isfinite(est)
                if good.sum() < 2:
                    continue
                zq = stats.norm.ppf(1 - self.options.alpha / 2)
                lo, hi = est - zq * se, est + zq * se
                y, ylo, yhi = ((np.exp(est), np.exp(lo), np.exp(hi)) if log_link
                               else (est, lo, hi))
                off = (k - (len(labels) - 1) / 2) * (0.04 * (pos.max() - pos.min() or 1))
                ax.errorbar(pos[good] + off, y[good],
                            yerr=[(y - ylo)[good], (yhi - y)[good]],
                            marker='o', ms=6, lw=0, elinewidth=1.2, capsize=3,
                            color=colors[k], label=lab, zorder=3)
                # fitted trend, only where it is significant and near-collinear
                trow = None
                if trend is not None and 'contrast' in trend.columns:
                    m = trend[(trend.get('factor') == A)
                              & (trend['contrast'].astype(str) == lab)
                              & (trend['component'].astype(str).str.startswith('linear'))]
                    trow = m.iloc[0] if len(m) else None
                if trow is None or not np.isfinite(float(trow.get('p', np.nan))):
                    continue
                p_val = float(trow['p'])
                if p_val < self.options.alpha:
                    coef = np.polyfit(pos[good], est[good], 1)
                    xf = np.linspace(pos.min(), pos.max(), 50)
                    fit = np.polyval(coef, xf)
                    ax.plot(xf, np.exp(fit) if log_link else fit,
                            color=colors[k], lw=1.6, alpha=.85, zorder=2)
                    notes.append(f'{lab}: trend p = {p_val:.2g}')
            if log_link:
                import matplotlib.ticker as _mt
                ax.set_yscale('log')
                # Ratios read as plain decimals; the default log formatter prints
                # '2 x 10^0' where a ratio axis should simply say '2'.
                def _plain(v, _p=None):
                    if v <= 0:
                        return ''
                    return f'{v:g}' if v >= 1 else f'{v:.2f}'.rstrip('0').rstrip('.')
                ax.yaxis.set_major_formatter(_mt.FuncFormatter(_plain))
                ax.yaxis.set_minor_locator(_mt.LogLocator(base=10, subs=(2, 3, 5)))
                ax.yaxis.set_minor_formatter(_mt.FuncFormatter(_plain))
                ax.tick_params(axis='y', which='minor', labelsize=9)
            ax.set_xticks(list(pos))
            ax.set_xticklabels(order)
            ylab = ('Ratio of estimated marginal means' if log_link
                    else 'Difference of estimated marginal means')
            ax.set_ylabel(ylab + ('  (log scale)' if log_link else ''))
            ax.legend(title=self._disp(A), fontsize=9)
            if notes:
                ax.annotate('\n'.join(notes), xy=(.03, .03),
                            xycoords='axes fraction', fontsize=8, color='#333333',
                            va='bottom',
                            bbox=dict(fc='white', ec='none', alpha=.75, pad=1.5))
        st = self._add_suptitle(
            fig, f'Contrasts profiled across {self._disp(B)}')
        fig.tight_layout()
        self._fit_suptitle_to_axes(st, fig)
        self._show_fig(fig)
        return fig

    def _plot_profile_across(self):
        """Profile plot: response EMMs across the ordered factor B (x-axis), one
        line per level of each interacting partner factor, with 95% CI error bars.
        Reads the labelled A x B EMM grid built in posthoc() (self._emm_df_full)."""
        import matplotlib.pyplot as plt
        res = self.profile_across_result
        if not res or not res['partners']:
            return None
        emm = self._emm_df_full
        if emm is None or getattr(emm, 'empty', True):
            return None
        B, order, positions = res['factor'], res['order'], res['positions']
        if B not in emm.columns:
            return None
        emm_col = next((c for c in ('emmean', 'mean.class', 'rate', 'response', 'prob') if c in emm.columns), None)
        lo_col = next((c for c in ('lower.CL', 'lower_CL', 'asymp.LCL') if c in emm.columns), None)
        hi_col = next((c for c in ('upper.CL', 'upper_CL', 'asymp.UCL') if c in emm.columns), None)
        if emm_col is None:
            return None
        inv = self._inverse_fn

        def bt(v):
            return float(inv(np.array([v]))[0]) if inv is not None else float(v)

        self._apply_font()
        posmap = {lvl: positions[i] for i, lvl in enumerate(order)}
        partners = res['partners']
        fig, axes = plt.subplots(1, len(partners), figsize=(4.6 * len(partners), 4.0),
                                 squeeze=False)
        ylab = self._disp(self.options.y)
        units = self._split_csv(self.options.y_units)
        if units and units[0] not in ('', '1'):
            ylab = f'{ylab} [{units[0]}]'
        for ax, A in zip(axes[0], partners):
            acol = self.data[A]
            alev = [str(v) for v in (acol.cat.categories if hasattr(acol, 'cat')
                                     else pd.unique(acol.dropna()))]
            for al in alev:
                sub = emm[emm[A].astype(str) == al]
                xs, ys, lo, hi = [], [], [], []
                for lvl in order:
                    row = sub[sub[B].astype(str) == lvl]
                    if len(row) == 0:
                        continue
                    r = row.iloc[0]
                    xs.append(posmap[lvl]); ys.append(bt(r[emm_col]))
                    if lo_col and hi_col:
                        lo.append(ys[-1] - bt(r[lo_col])); hi.append(bt(r[hi_col]) - ys[-1])
                if not xs:
                    continue
                if lo and hi:
                    ax.errorbar(xs, ys, yerr=[lo, hi], marker='o', capsize=3, label=al)
                else:
                    ax.plot(xs, ys, marker='o', label=al)
            ax.set_xticks([posmap[l] for l in order])
            ax.set_xticklabels(order)
            # No x-axis label: the tick labels are the factor's own level names, so
            # repeating the factor name below them is redundant (and the suptitle
            # already says which factor is being profiled).
            ax.set_ylabel(ylab)
            if self.options.y_scale == 'log':
                if self._log_scale_ok(ax, 'profile plot'):
                    ax.set_yscale('log')
                    # Say so on the axis: the ticks carry untransformed values, so
                    # only the spacing reveals the scale. Only added when the log
                    # axis was actually applied, never when it fell back.
                    ax.set_ylabel(f'{ylab}  (log scale)')
            ax.legend(title=self._disp(A), fontsize=11)
        st = self._add_suptitle(fig, f'{ylab} profiled across {self._disp(B)}')
        fig.tight_layout()
        self._fit_suptitle_to_axes(st, fig)
        return fig

    def correlate(self):
        """Correlations of the variables in options.correlation, with plots.

        Without options.id every pair gets a Pearson (or Spearman) r. With
        options.id the rows are repeated measurements of the units it names,
        and the correlation is the repeated-measures correlation (rmcorr,
        Bakdash & Marusich 2017): both variables are residualised on one
        intercept per unit, so only within-unit covariation counts, and the df
        are N - k - 1 rather than N - 2. A nested id ('subject/measurement') gives one
        r per level: between subjects on subject means, within subject on
        measurement means (the main result), within measurement on the rows. The
        between-unit r is reported alongside. With one row per unit there is
        nothing within units, and plain Pearson is used.

        options.correlation_control is partialled out of every correlation
        (categorical ones as dummies); options.correlation_target restricts the
        pairs to those involving a target; options.correlation_correction
        (Holm by default) corrects p across the pairs, per level;
        options.correlation_partial adds the partial correlation of each pair
        on all the other variables (default: on without id, off with it).
        """
        import itertools
        from . import _rmcorr as rc

        if self.data is None:
            self._load_data()
        o = self.options

        def _as_list(v):
            return (self._split_csv(v) if isinstance(v, str)
                    else [c for c in list(v or []) if c])
        vars_ = _as_list(o.correlation)
        if not vars_:
            return
        targets = _as_list(o.correlation_target)
        vars_ = [t for t in targets if t not in vars_] + vars_
        control = _as_list(o.correlation_control)
        for c in vars_ + control:
            if c not in self.data.columns:
                kind = 'correlation_control' if c in control else 'correlation'
                raise ValueError(f"{kind} variable {c!r} not found in the data")
        both = [c for c in control if c in vars_]
        if both:
            raise ValueError(f"{both} is both correlated and partialled out "
                             "(correlation_control); name it in one of the two.")

        method = (o.correlation_method or 'pearson').lower()
        if method not in ('pearson', 'spearman'):
            raise ValueError("correlation_method must be 'pearson' or 'spearman' "
                             f"(got {o.correlation_method!r})")
        correction = (str(o.correlation_correction or 'holm').strip().lower()
                      or 'holm')
        if correction not in rc.CORRECTIONS:
            raise ValueError("correlation_correction must be one of: holm, fdr, "
                             f"none (got {o.correlation_correction!r})")

        # --- the id: which units the rows are repeated measurements of -------
        depth, names, notes = self._corr_id_depths()
        id_cols = depth[-1] if depth else []
        base = self.data[list(dict.fromkeys(vars_ + control + id_cols))]
        base = base.dropna(subset=id_cols) if id_cols else base
        complete = base.dropna()
        rm = bool(depth) and len(complete) > 0 and int(
            complete.groupby(depth[0], observed=True).size().max()) > 1
        if depth and not rm:
            notes.append(
                f"Every {names[0]} has one row, so there is no within-{names[0]} "
                "covariation to correlate: plain Pearson correlations are reported.")
        if rm and method == 'spearman':
            raise ValueError(
                "correlation_method = 'spearman' is not available with options.id: "
                "the repeated-measures correlation is Pearson's. For a non-normal "
                "or rank-like outcome fit the mixed model instead, e.g. y = "
                f"'{vars_[0]}', covariate = '{vars_[-1]}', slope = '{vars_[-1]}', "
                f"id = '{o.id}', with a distribution that suits the outcome.")

        partial = o.correlation_partial
        partial = (not rm) if partial == 'auto' else bool(partial)
        partial = partial and len(vars_) >= 3

        if targets:
            pairs = [(a, b) for a, b in itertools.combinations(vars_, 2)
                     if a in targets or b in targets]
        else:
            pairs = list(itertools.combinations(vars_, 2))

        # --- the levels each pair is correlated at ---------------------------
        # key '' is the main level, whose p is the one starred and plotted.
        if rm:
            levels = [dict(key='between', label=f'between {names[0]}s',
                           agg=depth[0], grp=[])]
            for i in range(len(depth)):
                deepest = i + 1 == len(depth)
                if deepest and i > 0 and int(complete.groupby(
                        depth[i], observed=True).size().max()) <= 1:
                    break          # one row per measurement: the measurement is the row
                levels.append(dict(
                    key='' if i == 0 else 'within_' + re.sub(r'\W+', '_', names[i]),
                    label=f'within {names[i]}',
                    agg=None if deepest else depth[i + 1], grp=depth[i]))
        else:
            levels = [dict(key='', label='', agg=None, grp=[])]
        rank = method == 'spearman'
        want_ci = method == 'pearson'

        def _frame(cols_xy, extra_vars):
            """Working frame: _x, _y, controls as _c*, conditioning vars as _o*."""
            d = self.data[list(dict.fromkeys(cols_xy + extra_vars + control + id_cols))].dropna()
            f = pd.DataFrame({c: d[c].to_numpy() for c in id_cols}, index=d.index)
            for nm, c in zip(('_x', '_y'), cols_xy):
                f[nm] = d[c].astype(float).rank() if rank else d[c].astype(float)
            C = rc.control_matrix(d, control, rank_numeric=rank)
            cc = []
            for j in range(C.shape[1]):
                f[f'_c{j}'] = C[:, j]
                cc.append(f'_c{j}')
            for j, v in enumerate(extra_vars):
                f[f'_o{j}'] = d[v].astype(float).rank() if rank else d[v].astype(float)
                cc.append(f'_o{j}')
            return f, cc

        def _at(f, cc, lv):
            a = f if lv['agg'] is None else rc.aggregate(f, lv['agg'], ['_x', '_y'] + cc)
            codes = rc.group_codes(a, lv['grp'])
            res = rc.resid_corr(a['_x'], a['_y'], codes, a[cc].to_numpy() if cc else None,
                                want_ci=want_ci)
            k = int(codes.max()) + 1 if len(codes) else 0
            # Plotted values: the residuals with each group's mean added back,
            # so the points keep their place and the within-group slope is
            # exactly the one r describes.
            xg = a['_x'].to_numpy() - rc._demean(a['_x'].to_numpy(), codes, k)
            yg = a['_y'].to_numpy() - rc._demean(a['_y'].to_numpy(), codes, k)
            res['plot'] = (res['ex'] + xg, res['ey'] + yg, codes if lv['grp'] else None)
            return res

        def _table(extra_of):
            rows, arrays = [], {}
            for v1, v2 in pairs:
                extra = extra_of(v1, v2)
                f, cc = _frame([v1, v2], extra)
                row = {'var_1': v1, 'var_2': v2}
                for lv in levels:
                    res = _at(f, cc, lv)
                    s = f"_{lv['key']}" if lv['key'] else ''
                    row['r' + s] = round(res['r'], 4) if np.isfinite(res['r']) else np.nan
                    if not lv['key']:
                        row['CI_low'] = round(res['CI_low'], 4) if np.isfinite(res['CI_low']) else np.nan
                        row['CI_high'] = round(res['CI_high'], 4) if np.isfinite(res['CI_high']) else np.nan
                        arrays[(v1, v2)] = res['plot']
                    row['n' + s] = res['n']
                    row['df' + s] = res['df']
                    row['p' + s] = res['p']
                rows.append(row)
            t = pd.DataFrame(rows)
            for lv in levels:
                s = f"_{lv['key']}" if lv['key'] else ''
                t['p' + s + '_adj'] = rc.p_adjust(t['p' + s], correction)
                if not lv['key']:
                    t['significance'] = [self._stars(p) for p in t['p_adj']]
                    t['effectSize'] = [_r_label(r, o.effect_labels) for r in t['r']]
            main = ['var_1', 'var_2', 'r', 'CI_low', 'CI_high', 'n', 'df', 'p', 'p_adj',
                    'significance', 'effectSize']
            if not want_ci:
                main = [c for c in main if not c.startswith('CI_')]
            rest = []
            for lv in levels:
                if lv['key']:
                    s = '_' + lv['key']
                    rest += ['r' + s, 'n' + s, 'df' + s, 'p' + s, 'p' + s + '_adj']
            return t[main + rest], arrays

        vif_table = self.vif_table if self.vif_table is not None else self._compute_vif()
        if vif_table is not None:
            for r in vif_table.sort_values('VIF', ascending=False).itertuples():
                print(f'VIF  {r.variable:<24}: {r.VIF:.3f}  ({r.verdict})')

        self.correlation_table, pair_arrays = _table(lambda a, b: [])
        partial_table, partial_arrays = None, None
        if partial:
            partial_table, partial_arrays = _table(
                lambda a, b: [v for v in vars_ if v not in (a, b)])

        # --- repeated cells of a single-level id ------------------------------
        if rm and len(depth) == 1:
            xs = [c for c in _as_list(o.x) if c in complete.columns or c in self.data.columns]
            if xs:
                cells = self.data.loc[complete.index].groupby(
                    depth[0] + xs, observed=True).size()
                if int(cells.max()) > 1:
                    msg = (f"Rows repeat within {names[0]} x {', '.join(xs)} cells "
                           f"(up to {int(cells.max())} rows per cell): these look like "
                           "repeated cycles of one condition. Correlated as they "
                           f"are, the within-{names[0]} r mixes cycle-to-cycle "
                           "scatter with differences between conditions, and its df "
                           "count every cycle as independent. Nest the cells in the "
                           f"id: id = '{names[0]}/{':'.join(xs)}', or name a "
                           f"measurement column (one value per continuous recording): "
                           f"id = '{names[0]}/measurement'.")
                    warnings.warn(msg, stacklevel=2)
                    notes.append('Warning: ' + msg)

        summary = self._corr_summary(
            method, rm, levels, depth, names, notes, complete, control,
            correction, len(pairs), partial, vars_, targets)
        print(summary)

        # --- figures ----------------------------------------------------------
        corr_word = 'Correlation' if len(pairs) == 1 else 'Correlations'
        method_label = 'Repeated-measures' if rm else method.capitalize()
        adj_note = (f' (adjusted for {", ".join(self._disp(c) for c in control)})'
                    if control else '')
        sub = []
        if rm:
            sub.append(f'within {names[0]}'
                       + (f' on {names[1]} means' if len(depth) > 1 else '')
                       + f', {complete[depth[0]].drop_duplicates().shape[0]} {names[0]}s')
        sub.append({'holm': f'Holm-adjusted p, {len(pairs)} pairs',
                    'fdr': f'FDR-adjusted p, {len(pairs)} pairs',
                    'none': 'unadjusted p'}[correction])
        corr_title = f'{method_label} {corr_word}{adj_note}\n(' + '; '.join(sub) + ')'
        pcorr_title = (f'{method_label} Partial {corr_word}{adj_note}\n(residuals after '
                       'removing all other variables; ' + '; '.join(sub) + ')')

        if targets:
            rows_v = targets
            cols_v = targets + [v for v in vars_ if v not in targets]
            plot_s = lambda t, arr, ttl, **kw: self._plot_corr_rect_scatter(
                t, rows_v, cols_v, arr, ttl, **kw)
            plot_t = lambda t, ttl: self._plot_corr_rect_table(t, rows_v, cols_v, ttl)
        else:
            plot_s = lambda t, arr, ttl, **kw: self._plot_corr_scatter(
                t, vars_, None, ttl, pair_arrays=arr, **kw)
            plot_t = lambda t, ttl: self._plot_corr_table(t, vars_, ttl)

        fig_scatter = plot_s(self.correlation_table, pair_arrays, corr_title)
        fig_table = plot_t(self.correlation_table, corr_title)
        fig_partial_scatter = fig_partial_table = None
        if partial_table is not None:
            fig_partial_scatter = plot_s(partial_table, partial_arrays, pcorr_title,
                                         xlabel_suffix=' (residual)',
                                         ylabel_suffix=' (residual)')
            fig_partial_table = plot_t(partial_table, pcorr_title)

        return CorrelationResult(
            correlation_table=self.correlation_table,
            partial_table=partial_table,
            vif_table=vif_table,
            fig_scatter=fig_scatter,
            fig_table=fig_table,
            fig_partial_scatter=fig_partial_scatter,
            fig_partial_table=fig_partial_table,
            summary=summary,
        )

    def _corr_id_depths(self):
        """options.id as the nesting levels a correlation is computed at.

        Returns (depth, names, notes): depth[i] are the columns whose combination
        identifies a unit at nesting depth i ('subject/measurement' -> [['subject'],
        ['subject', 'measurement']]), names[i] that level's name for messages
        ('subject', 'measurement'). The nesting syntax is the models' own: '/' nests,
        ':' combines ('subject/orthosis:speed' nests the condition cells in the
        subject). A crossed second grouping factor has no place in a
        correlation and is ignored, with a note.
        """
        groups = self._id_groups()
        if not groups:
            return [], [], []
        notes = []
        if len(groups) > 1:
            notes.append(f"options.id has several grouping terms; the correlation "
                         f"uses the first, {groups[0]!r}, and ignores "
                         f"{', '.join(repr(g) for g in groups[1:])}.")
        depth, names, cols = [], [], []
        for part in groups[0].split('/'):
            new = [c.strip() for c in part.split(':') if c.strip()]
            cols = cols + [c for c in new if c not in cols]
            depth.append(list(cols))
            names.append(part.strip())
        missing = [c for c in cols if c not in self.data.columns]
        if missing:
            raise ValueError(f"options.id names {missing}, not found in the data")
        return depth, names, notes

    def _corr_summary(self, method, rm, levels, depth, names, notes, complete,
                      control, correction, n_tests, partial, vars_, targets):
        """The text that says what correlate() computed and how to read it."""
        L = []
        o = self.options
        ctrl = ', '.join(self._disp(c) for c in control)
        if rm:
            unit = names[0]
            n_units = complete[depth[0]].drop_duplicates().shape[0]
            L.append("Repeated-measures correlation (rmcorr; Bakdash & Marusich 2017), "
                     f"id = '{o.id}'.")
            counts = f"Rows used: {len(complete)} of {len(self.data)}, from {n_units} {unit}s"
            for i in range(1, len(depth)):
                counts += (f", {complete[depth[i]].drop_duplicates().shape[0]} "
                           f"{names[i]}s")
            L.append(counts + " (rows complete in every variable; a pair with "
                     "missing values elsewhere may use more).")
            L.append("")
            L.append("Levels (columns of Correlation.csv):")
            for lv in levels:
                col = 'r' if not lv['key'] else f"r_{lv['key']}"
                if lv['key'] == 'between':
                    what = (f"Pearson r of the {unit} means, n = number of {unit}s, "
                            "df = n - 2")
                elif lv['agg'] is None:
                    g = names[depth.index(lv['grp'])]
                    what = f"rows, with one intercept per {g}, df = rows - {g}s - 1"
                else:
                    inner = names[depth.index(lv['agg'])]
                    what = (f"{inner} means, with one intercept per "
                            f"{names[depth.index(lv['grp'])]}, df = {inner}s - "
                            f"{names[depth.index(lv['grp'])]}s - 1")
                main = '  [main result]' if not lv['key'] else ''
                L.append(f"  {col:<18} {lv['label']}: {what}{main}")
            if control:
                L.append(f"  Every level is adjusted for {ctrl}; each control "
                         "takes one df (a categorical one, one per level beyond the first).")
            L.append("")
            L.append(f"The main r is the common within-{unit} slope, as a correlation: "
                     f"how two variables move together across the repeated measurements "
                     f"of the same {unit}. Differences between {unit}s do not enter it; "
                     f"they are r_between, which can differ in size and even sign.")
            if len(depth) > 1 and levels[-1]['agg'] is None and levels[-1]['key']:
                L.append(f"Caution: the p of the within-{names[-1]} level is optimistic. "
                         f"Consecutive cycles of one {names[-1]} are autocorrelated, so "
                         "they carry less independent information than their number "
                         "suggests, and its df count every cycle.")
            if len(depth) == 1 and not any(n.startswith('Warning: Rows repeat') for n in notes):
                L.append(f"Each row counts as one repeated measurement of its {unit}. If "
                         f"rows are repeated cycles of the same condition (several "
                         f"strides of one measurement, i.e. one continuous recording), "
                         f"they are not independent repeats: use a nested id, e.g. "
                         f"id = '{unit}/measurement', so the main r is computed on "
                         f"measurement means.")
            L.append("rmcorr assumes one slope shared by all "
                     f"{unit}s. For individual slopes or a non-normal outcome fit the "
                     f"mixed model y ~ x{' + ' + ' + '.join(control) if control else ''} "
                     f"+ (1 + x | {unit}) instead (y, covariate = x, slope = x, "
                     f"id = '{o.id}').")
        else:
            L.append(f"{method.capitalize()} correlation"
                     + (f", id = '{o.id}'" if depth else '') + ".")
            L.append(f"Rows: {len(complete)} complete in every variable, of "
                     f"{len(self.data)} (each pair uses its own complete rows).")
            if control:
                L.append(f"Adjusted for {ctrl} (df = n - 2 - number of control columns).")
        if partial:
            L.append("Partial correlations: each pair additionally adjusted for all "
                     "other correlated variables (PartialCorrelation.csv).")
        L.append("")
        cname = {'holm': 'Holm', 'fdr': 'Benjamini-Hochberg (FDR)', 'none': 'no'}[correction]
        L.append(f"Multiple testing: {cname} correction across {n_tests} pair(s)"
                 + (", per level" if rm and len(levels) > 1 else "")
                 + "; significance stars use p_adj.")
        if n_tests > 50 and not targets:
            L.append(f"{n_tests} tests is a large family, and the correction costs power "
                     "accordingly. If only some variables are of interest, name them in "
                     "correlation_target to correlate them with the others only.")
        if notes:
            L.append("")
            L.extend(notes)
        return '\n'.join(L)

    @staticmethod
    def _text_width_in(s, fontsize, weight='bold', family=None):
        """Approximate rendered width of ``s`` in inches, used to size canvases
        so a title is not clipped in the PDF. Falls back to a character-count
        estimate if the font cannot be measured."""
        try:
            from matplotlib.textpath import TextPath
            from matplotlib.font_manager import FontProperties
            prop = FontProperties(size=fontsize, weight=weight)
            if family:
                prop.set_family(family)
            return TextPath((0, 0), s, size=fontsize,
                            prop=prop).get_extents().width / 72.0
        except Exception:
            return len(s) * 0.62 * fontsize / 72.0

    def _corr_title_geom(self, title, cell_in, avail_in):
        """Lay out a (possibly multi-line) correlation-grid title.

        The first line is the title proper, any further line an explanatory
        subtitle set smaller. Small grids used to clip their title in the PDF,
        whose canvas is sized from the matrix and its diagonal labels only and
        can be much narrower than the text (a 5-variable table is under 3 in
        wide, the subtitle about 5 in). Two things prevent that: the type is
        scaled down towards the available width, and whatever still does not
        fit is handed back as ``width_in`` for the caller to widen the canvas.

        Returns ``(lines, sizes, width_in, height_du)`` with the height in
        data units.
        """
        lines = [ln for ln in title.split('\n') if ln.strip()]
        sizes = [13.0] + [11.0] * (len(lines) - 1)
        fam = self._title_font_family()
        width = lambda ss: max(self._text_width_in(ln, s, family=fam)
                               for ln, s in zip(lines, ss))
        # Shrink towards the available width, but only so far: past this the
        # title would be unreadable, and widening the canvas is the better
        # trade. Large grids have room to spare and keep the full size.
        scale = min(1.0, max(0.75, avail_in / max(width(sizes), 1e-6)))
        sizes = [s * scale for s in sizes]
        height_du = sum(s * 1.45 / 72.0 for s in sizes) / cell_in
        return lines, sizes, width(sizes), height_du

    def _draw_corr_title(self, ax, lines, sizes, x_center, y_top, cell_in,
                         sign=1.0, **kwargs):
        """Draw the title lines stacked from ``y_top`` downwards. ``sign`` is
        -1 for an inverted y-axis, where visually-down means increasing y."""
        off = 0.0
        for ln, s in zip(lines, sizes):
            h = s * 1.45 / 72.0 / cell_in
            ax.text(x_center, y_top - sign * (off + h / 2), ln,
                    ha='center', va='center', fontweight='bold', fontsize=s,
                    fontfamily=self._title_font_family(), **kwargs)
            off += h

    def _plot_corr_scatter(self, corr_df, vars_, data_arrays, title,
                           xlabel_suffix='', ylabel_suffix='', pair_arrays=None):
        """Lower-triangle scatter matrix mirroring the correlation table: variable
        names on the diagonal, and a mini scatter (with regression line and the
        r-value) in each lower-triangle cell. Returns the figure."""
        self._apply_font()
        k = len(vars_)
        disp = [self._disp(v) for v in vars_]
        color = sns.color_palette()[0]

        # Floors raised and the cell shrunk past k = 12: beyond that the type
        # sizes below hit their floor while the cell stayed fixed, so the text
        # became small relative to its box and, because the diagonal labels widen
        # the canvas, relative to the whole figure too. Behaviour for k <= 12 is
        # unchanged.
        fs_lab = max(7.0, min(9.0, 72.0 / max(k, 1)))    # diagonal labels
        fs_r   = max(6.5, min(8.0, 66.0 / max(k, 1)))    # r annotation
        cell_in = 1.0 if k <= 6 else (0.75 if k <= 12 else 0.52)  # inches per cell
        pad = 0.08                                       # gap around each scatter

        # Diagonal labels run rightwards into the empty upper triangle; widen the
        # canvas so the longest is not clipped in the PDF (PNG is saved tight).
        char_w = 0.62 * fs_lab / 72.0 / cell_in          # ~data units per character
        max_right = max((i + 0.12 + len(disp[i]) * char_w) for i in range(k))
        x_lo, x_hi = -0.1, max(k + 0.1, max_right + 0.4)
        # A title wider than that gets the canvas widened around it, so it is
        # never clipped in the PDF; the extra width is split evenly so the grid
        # stays centred underneath.
        t_lines, t_sizes, t_w, t_h = self._corr_title_geom(
            title, cell_in, (x_hi - x_lo) * cell_in)
        extra = t_w / cell_in + 0.3 - (x_hi - x_lo)
        if extra > 0:
            x_lo, x_hi = x_lo - extra / 2, x_hi + extra / 2
        # Diagonal labels sit just above their own column of scatters (label_off),
        # and the title sits just above the topmost label, so little space is
        # wasted between the title, the first name and the grid.
        label_off = 0.25
        title_y = (k - 1) + label_off + 0.55        # centre of the title block
        y_lo, y_hi = -0.1, title_y + t_h / 2 + 0.15 / cell_in

        fig = plt.figure(figsize=((x_hi - x_lo) * cell_in, (y_hi - y_lo) * cell_in))
        ax = fig.add_axes((0, 0, 1, 1))
        ax.set_xlim(x_lo, x_hi)
        ax.set_ylim(y_lo, y_hi)
        ax.axis('off')

        for i in range(k):
            yc = k - 1 - i                                # row band bottom; row 0 on top
            ax.text(i + 0.12, yc + label_off, disp[i], ha='left', va='center',
                    fontsize=fs_lab, fontweight='bold')
            for j in range(i):                            # lower triangle: x=var j, y=var i
                sub = ax.inset_axes((j + pad, yc + pad, 1 - 2 * pad, 1 - 2 * pad),
                                    transform=ax.transData)
                cell = self._corr_cell_data(pair_arrays, data_arrays, vars_[j], vars_[i])
                if cell is None:
                    sub.remove()
                    continue
                self._draw_corr_cell(sub, cell,
                                     self._corr_lookup(corr_df, vars_[j], vars_[i]),
                                     fs_r, color)

        self._draw_corr_title(
            ax, t_lines, t_sizes, (x_lo + x_hi) / 2, title_y + t_h / 2, cell_in,
            bbox=dict(boxstyle='square,pad=0.4', facecolor='none', edgecolor='none'))
        self._show_fig(fig)
        return fig

    @staticmethod
    def _corr_cell_data(pair_arrays, data_arrays, xv, yv):
        """(x, y, groups) for the scatter cell with xv across and yv up, or None.

        pair_arrays holds one (x, y, groups) per correlated pair, in the order
        the pair was computed; groups are integer person codes (None = one
        group). data_arrays, the older form, maps a variable to its column.
        """
        if pair_arrays is not None:
            if (xv, yv) in pair_arrays:
                c = pair_arrays[(xv, yv)]
            elif (yv, xv) in pair_arrays:
                c = pair_arrays[(yv, xv)]
                c = (c[1], c[0]) + tuple(c[2:])
            else:
                return None
            return (c[0], c[1], c[2] if len(c) > 2 else None)
        if data_arrays is None:
            return None
        return (data_arrays[xv], data_arrays[yv], None)

    def _draw_corr_cell(self, sub, cell, res, fs_r, color):
        """One scatter cell: points, the fitted line(s), the r annotation.

        With groups (repeated-measures mode) each person gets a colour and a
        line of the common within-person slope through their own means: the
        parallel lines are the rmcorr model, and the slope is the one its r
        describes. Without groups it is one least-squares line.
        """
        xd = np.asarray(cell[0], dtype=float)
        yd = np.asarray(cell[1], dtype=float)
        g = cell[2]
        m_ = ~(np.isnan(xd) | np.isnan(yd))
        xd, yd = xd[m_], yd[m_]
        g = None if g is None else np.asarray(g)[m_]
        if g is not None and len(g):
            _, g = np.unique(g, return_inverse=True)
            k = int(g.max()) + 1
            cmap = plt.get_cmap('tab20' if k <= 20 else 'turbo')
            cols = [cmap(i % 20) if k <= 20 else cmap(i / max(k - 1, 1)) for i in range(k)]
            sub.scatter(xd, yd, c=[cols[i] for i in g], alpha=0.6, s=6, linewidths=0)
            cnt = np.bincount(g, minlength=k).astype(float)
            mx = np.bincount(g, weights=xd, minlength=k) / cnt
            my = np.bincount(g, weights=yd, minlength=k) / cnt
            dx, dy = xd - mx[g], yd - my[g]
            if (dx ** 2).sum() > 0:
                b = (dx * dy).sum() / (dx ** 2).sum()
                for i in range(k):
                    xi = xd[g == i]
                    if len(xi) >= 2 and xi.max() > xi.min():
                        xl = np.array([xi.min(), xi.max()])
                        sub.plot(xl, my[i] + b * (xl - mx[i]), color=cols[i],
                                 linewidth=0.9)
        else:
            sub.scatter(xd, yd, color=color, alpha=0.5, s=6, linewidths=0)
            if len(xd) >= 2 and np.std(xd) > 0:
                mm, bb = np.polyfit(xd, yd, 1)
                xl = np.array([xd.min(), xd.max()])
                sub.plot(xl, mm * xl + bb, color='red', linewidth=0.9)
        sub.set_xticks([])
        sub.set_yticks([])
        for sp in sub.spines.values():
            sp.set_edgecolor('0.75')
            sp.set_linewidth(0.5)
        if res is None or not np.isfinite(res[0]):
            return
        r_val, _p, stars, sig = res
        if sig:
            tcol = '#b2182b' if r_val > 0 else '#2166ac'
            rtxt, weight = f"{r_val:.2f}{stars}", 'bold'
            # Outline the whole cell, not just its r-value: in a large grid the
            # coloured bold text alone is easy to miss. The frame's weight marks
            # significance and its colour the direction, as the r-value does.
            for sp in sub.spines.values():
                sp.set_edgecolor(tcol)
                sp.set_linewidth(1.2)
        else:
            tcol, rtxt, weight = '0.55', f"{r_val:.2f}", 'normal'
        sub.text(0.05, 0.95, rtxt, transform=sub.transAxes,
                 ha='left', va='top', fontsize=fs_r,
                 color=tcol, fontweight=weight,
                 bbox=dict(boxstyle='round,pad=0.15', facecolor='white',
                           alpha=0.6, edgecolor='none'))

    @staticmethod
    def _rect_cells(rows, cols):
        """(i, j) of the cells a target grid draws: each pair once, so a pair of
        two targets appears in the row of the earlier one only."""
        out = []
        for i, rv in enumerate(rows):
            for j, cv in enumerate(cols):
                if cv == rv or (cv in rows and rows.index(cv) < i):
                    continue
                out.append((i, j))
        return out

    def _plot_corr_rect_scatter(self, corr_df, rows, cols, pair_arrays, title,
                                xlabel_suffix='', ylabel_suffix=''):
        """Scatter grid for correlation_target: one row per target, one column
        per variable, the target on the y axis. Returns the figure."""
        # A column with no cell left (the first target's own) is dropped.
        used = sorted({j for _i, j in self._rect_cells(rows, cols)})
        cols = [cols[j] for j in used]
        self._apply_font()
        nr, nc = len(rows), len(cols)
        kmax = max(nr, nc)
        color = sns.color_palette()[0]
        fs_lab = max(7.0, min(9.0, 72.0 / max(kmax, 1)))
        fs_r = max(6.5, min(8.0, 66.0 / max(kmax, 1)))
        cell_in = 1.0 if kmax <= 6 else (0.75 if kmax <= 12 else 0.52)
        pad = 0.08
        char_w = 0.62 * fs_lab / 72.0 / cell_in
        left = max(len(self._disp(v)) for v in rows) * char_w + 0.3
        top = max(len(self._disp(v)) for v in cols) * char_w + 0.3
        x_lo, x_hi = -left, nc + 0.1
        t_lines, t_sizes, t_w, t_h = self._corr_title_geom(
            title, cell_in, (x_hi - x_lo) * cell_in)
        extra = t_w / cell_in + 0.3 - (x_hi - x_lo)
        if extra > 0:
            x_lo, x_hi = x_lo - extra / 2, x_hi + extra / 2
        y_lo, y_hi = -0.1, nr + top + t_h
        fig = plt.figure(figsize=((x_hi - x_lo) * cell_in, (y_hi - y_lo) * cell_in))
        ax = fig.add_axes((0, 0, 1, 1))
        ax.set_xlim(x_lo, x_hi)
        ax.set_ylim(y_lo, y_hi)
        ax.axis('off')
        for i, rv in enumerate(rows):
            ax.text(-0.1, nr - 1 - i + 0.5, self._disp(rv), ha='right', va='center',
                    fontsize=fs_lab, fontweight='bold')
        for j, cv in enumerate(cols):
            ax.text(j + 0.5, nr + 0.1, self._disp(cv), ha='center', va='bottom',
                    rotation=90, fontsize=fs_lab, fontweight='bold')
        for i, j in self._rect_cells(rows, cols):
            yc = nr - 1 - i
            cell = self._corr_cell_data(pair_arrays, None, cols[j], rows[i])
            if cell is None:
                continue
            sub = ax.inset_axes((j + pad, yc + pad, 1 - 2 * pad, 1 - 2 * pad),
                                transform=ax.transData)
            self._draw_corr_cell(sub, cell, self._corr_lookup(corr_df, cols[j], rows[i]),
                                 fs_r, color)
        self._draw_corr_title(ax, t_lines, t_sizes, (x_lo + x_hi) / 2, y_hi - 0.1,
                              cell_in)
        self._show_fig(fig)
        return fig

    def _plot_corr_rect_table(self, corr_df, rows, cols, title):
        """Colour-coded table for correlation_target: targets as rows, every
        variable as a column. Returns the figure."""
        # A column with no cell left (the first target's own) is dropped.
        used = sorted({j for _i, j in self._rect_cells(rows, cols)})
        cols = [cols[j] for j in used]
        self._apply_font()
        import matplotlib.patches as mpatches
        cmap = plt.cm.RdBu_r
        nr, nc = len(rows), len(cols)
        kmax = max(nr, nc)
        fs = max(7.0, min(9.0, 72.0 / max(kmax, 1)))
        cell_in = 0.55 if kmax <= 12 else 0.48
        char_w = 0.62 * fs / 72.0 / cell_in
        left = max(len(self._disp(v)) for v in rows) * char_w + 0.3
        top = max(len(self._disp(v)) for v in cols) * char_w + 0.3
        x_lo, x_hi = -left, nc + 0.1
        t_lines, t_sizes, t_w, t_h = self._corr_title_geom(
            title, cell_in, (x_hi - x_lo) * cell_in)
        extra = t_w / cell_in + 0.3 - (x_hi - x_lo)
        if extra > 0:
            x_lo, x_hi = x_lo - extra / 2, x_hi + extra / 2
        y_lo, y_hi = -(top + t_h + 0.35), nr + 0.15
        fig = plt.figure(figsize=((x_hi - x_lo) * cell_in, (y_hi - y_lo) * cell_in))
        ax = fig.add_axes((0, 0, 1, 1))
        ax.set_xlim(x_lo, x_hi)
        ax.set_ylim(y_lo, y_hi)
        ax.invert_yaxis()
        ax.axis('off')
        for i, rv in enumerate(rows):
            ax.text(-0.1, i + 0.5, self._disp(rv), ha='right', va='center',
                    fontsize=fs + 0.5, fontweight='bold')
        for j, cv in enumerate(cols):
            ax.text(j + 0.5, -0.1, self._disp(cv), ha='center', va='bottom',
                    rotation=90, fontsize=fs + 0.5, fontweight='bold')
        for i, j in self._rect_cells(rows, cols):
            res = self._corr_lookup(corr_df, cols[j], rows[i])
            if res is None or not np.isfinite(res[0]):
                continue
            r_val, _p, stars, sig = res
            if sig:
                facecolor = cmap((r_val + 1) / 2)
                textcolor = 'white' if abs(r_val) > 0.5 else '0.15'
                label, weight = f"{r_val:.2f}{stars}", 'bold'
            else:
                facecolor, textcolor = '1.0', '0.45'
                label, weight = f"{r_val:.2f}", 'normal'
            ax.add_patch(mpatches.Rectangle((j, i), 1, 1, facecolor=facecolor,
                                            edgecolor='0.8', linewidth=0.4))
            ax.text(j + 0.5, i + 0.5, label, ha='center', va='center',
                    fontsize=fs, color=textcolor, fontweight=weight)
        self._draw_corr_title(ax, t_lines, t_sizes, (x_lo + x_hi) / 2,
                              y_lo + 0.1, cell_in, sign=-1.0)
        self._show_fig(fig)
        return fig

    def _corr_lookup(self, corr_df, v1, v2):
        """Return (r, p, stars, significant) for the unordered pair (v1, v2)."""
        row = corr_df[(corr_df['var_1'] == v1) & (corr_df['var_2'] == v2)]
        if len(row) == 0:
            row = corr_df[(corr_df['var_1'] == v2) & (corr_df['var_2'] == v1)]
        if len(row) == 0:
            return None
        r_val = float(row.iloc[0]['r'])
        # The adjusted p decides significance where there is one: the stars
        # in the table are computed from it too.
        p_val = float(row.iloc[0]['p_adj' if 'p_adj' in corr_df.columns else 'p'])
        stars = str(row.iloc[0]['significance'])
        if stars in ('n.s.', 'nan', 'None'):
            stars = ''
        return r_val, p_val, stars, (p_val < self.options.alpha)

    def _plot_corr_table(self, corr_df, vars_, title):
        """Compact lower-triangle correlation table: variable names on the matrix
        diagonal, small cells (echoes the Matlab correlationTable layout).
        Returns the figure."""
        self._apply_font()
        import matplotlib.patches as mpatches
        cmap = plt.cm.RdBu_r

        k = len(vars_)
        disp = [self._disp(v) for v in vars_]
        # The floor matters here: past about k = 12 the 72/k term drops below it,
        # so with a fixed cell the numbers ended up small inside large boxes (at
        # k = 16 it was 5 pt in a 0.55 in cell). The floor is raised and the cell
        # shrunk for large k, which also keeps the overall figure narrower. The
        # widest entry is roughly '0.62***', about 4.2 * fs wide, so it still fits
        # the cell comfortably. Behaviour for k <= 12 is unchanged.
        fs = max(7.0, min(9.0, 72.0 / max(k, 1)))
        cell_in = 0.55 if k <= 12 else 0.48  # inches per matrix cell (compact)

        # Diagonal labels are left-anchored and run rightwards into the empty
        # upper triangle; size the canvas so the longest one is not clipped in
        # the PDF (the PNG is saved with bbox_inches='tight' regardless).
        char_w = 0.62 * fs / 72.0 / cell_in            # ~data units per character
        max_right = max((i + 0.22 + len(disp[i]) * char_w) for i in range(k))
        x_lo, x_hi = -0.1, max(k + 0.1, max_right + 0.4)
        # A title wider than that gets the canvas widened around it, so it is
        # never clipped in the PDF; the extra width is split evenly so the
        # matrix stays centred underneath.
        t_lines, t_sizes, t_w, t_h = self._corr_title_geom(
            title, cell_in, (x_hi - x_lo) * cell_in)
        extra = t_w / cell_in + 0.3 - (x_hi - x_lo)
        if extra > 0:
            x_lo, x_hi = x_lo - extra / 2, x_hi + extra / 2
        # A small top band holds the title (widened for a multi-line title); small
        # bottom margin. Filling the figure with the axes (proportional figsize)
        # keeps cells square and the margins tight and symmetric — no equal-aspect
        # slack at the bottom.
        title_band = max(0.7, t_h + 0.3)
        y_lo, y_hi = -title_band, k + 0.15

        fig = plt.figure(figsize=((x_hi - x_lo) * cell_in, (y_hi - y_lo) * cell_in))
        ax = fig.add_axes((0, 0, 1, 1))
        ax.set_xlim(x_lo, x_hi)
        ax.set_ylim(y_lo, y_hi)
        ax.invert_yaxis()                    # row 0 at top
        ax.axis('off')

        for i in range(k):                   # row i == variable i
            for j in range(i):               # strict lower triangle (col j < i)
                res = self._corr_lookup(corr_df, vars_[j], vars_[i])
                if res is None or not np.isfinite(res[0]):
                    continue
                r_val, p_val, stars, sig = res
                if sig:
                    facecolor = cmap((r_val + 1) / 2)
                    textcolor = 'white' if abs(r_val) > 0.5 else '0.15'
                    label = f"{r_val:.2f}{stars}"
                    weight = 'bold'
                else:
                    facecolor = '1.0'
                    textcolor = '0.45'
                    label = f"{r_val:.2f}"
                    weight = 'normal'
                ax.add_patch(mpatches.Rectangle(
                    (j, i), 1, 1, facecolor=facecolor,
                    edgecolor='0.8', linewidth=0.4))
                ax.text(j + 0.5, i + 0.5, label, ha='center', va='center',
                        fontsize=fs, color=textcolor, fontweight=weight)
            # variable name on its diagonal cell, extending right
            ax.text(i + 0.2, i + 0.5, disp[i], ha='left', va='center',
                    fontsize=fs + 0.5, fontweight='bold')

        # y is inverted here, so the block runs from its top downwards in
        # decreasing y.
        self._draw_corr_title(ax, t_lines, t_sizes, (x_lo + x_hi) / 2,
                              -title_band / 2 - t_h / 2, cell_in, sign=-1.0)
        self._show_fig(fig)
        return fig

    def save(self):
        """Persist ``self.output`` (produced by :meth:`run`) to ``out_dir``.

        Writes only what was produced — each artifact is saved only if present,
        so a correlation-only run writes just the correlation outputs, a model
        run writes its tables/figures, etc. Each dependent variable's results go
        into its own subdirectory (named after the variable), whether the run has
        one DV or many. No-op (with a notice) when ``out_dir`` is empty.
        """
        out_dir = self.options.out_dir
        if not out_dir:
            print('out_dir is empty — results shown inline only, nothing written. '
                  'Set options.out_dir to save tables and figures.')
            return
        # Prefer the gathered output from run(); fall back to the current state
        # so a step-by-step fit()/anova()/... then save() still works.
        output = self.output if self.output is not None else self._gather_output()
        if output is None or (not output.results and output.correlation is None):
            print('Nothing to save — run the analysis (run/run_save) or fit it first.')
            return
        os.makedirs(out_dir, exist_ok=True)

        # Each dependent variable's results go into their own subdirectory,
        # named after the variable — consistently, whether the run has one DV
        # or many. (Previously a single-DV run wrote flat into out_dir, which
        # made downstream result-collecting code special-case the two layouts.)
        for res in output.results:
            d = os.path.join(out_dir, self._safe_name(res.y))
            if getattr(res, 'split', ''):
                d = os.path.join(d, self._safe_name(res.split))
            os.makedirs(d, exist_ok=True)
            if res.anova is not None:
                anova_df = res.anova.to_pandas() if hasattr(res.anova, 'to_pandas') else res.anova
                self._write_table(self._disp_vals(anova_df, 'Term'), d, 'Anova')
            _vif = getattr(res, 'vif', None)
            if _vif is not None and not _vif.empty:
                self._write_table(self._disp_vals(_vif.sort_values('VIF', ascending=False),
                                                  'variable'), d, 'VIF')
            if res.posthoc is not None:
                # posthoc is a {variable: table} dict (one per posthoc_compare
                # variable); write each as Posthoc_<variable>.
                if isinstance(res.posthoc, dict):
                    for var, ph in res.posthoc.items():
                        self._write_posthoc(ph, d, f'Posthoc_{self._safe_name(_compare_label(var))}')
                else:
                    self._write_posthoc(res.posthoc, d, 'Posthoc')
            _pi = getattr(res, 'posthoc_interaction', None)
            if _pi is not None and len(_pi):
                self._write_posthoc(self._disp_vals(_pi, 'Term'), d, 'Posthoc_interaction')
            if res.statistics is not None:
                self._write_table(self._disp_cols(res.statistics), d, 'Statistics')
            if getattr(res, 'probabilities', None) is not None:
                self._write_table(self._disp_cols(res.probabilities), d, 'Probabilities')
            if getattr(res, 'fig_proportions', None) is not None:
                self._write_fig(res.fig_proportions, d, 'Proportions', html=False, tight=True)
            if getattr(res, 'model_comparison', None) is not None and len(res.model_comparison):
                self._write_table(res.model_comparison, d, 'ModelComparison')
            if getattr(res, 'random_effects', None) is not None and len(res.random_effects):
                self._write_table(res.random_effects, d, 'RandomEffects')
            if getattr(res, 'random_test', None) is not None and len(res.random_test):
                self._write_table(res.random_test, d, 'RandomTest')
            for term, est in (getattr(res, 'random_estimates', None) or {}).items():
                stem = self._safe_name(term.replace(':', '_'))
                self._write_table(est['modes'], d, f'RandomEstimates_{stem}')
                if est.get('contrasts') is not None:
                    self._write_table(est['contrasts'], d, f'RandomContrasts_{stem}')
                if est.get('fig') is not None:
                    self._write_fig(est['fig'], d, f'RandomContrasts_{stem}', html=False, tight=True)
            rep = getattr(res, 'replication', None)
            if rep is not None:
                self._write_table(None, d, 'Replication',
                                  sheets=[('values', rep['table']), ('r', rep['tests'])])
                self._write_fig(rep['fig'], d, 'Replication', html=False, tight=True)
            if res.data is not None:
                res.data.to_csv(os.path.join(d, 'Data.csv'), index=False)
                print(f'Saved Data.csv to {d}')
            if res.summary:
                with open(os.path.join(d, 'Summary.txt'), 'w', encoding='utf-8') as fh:
                    fh.write(res.summary + '\n')
                print(f'Saved Summary.txt to {d}')
            if res.fig_data is not None:
                # fig_data is a single Figure (<=3 factors) or a dict
                # {level_suffix: Figure} when a 4th+ factor split it into files.
                if isinstance(res.fig_data, dict):
                    for suffix, f in res.fig_data.items():
                        self._write_fig(f, d, f'DataPlots_{self._safe_name(suffix)}', html=True, tight=True)
                else:
                    self._write_fig(res.fig_data, d, 'DataPlots', html=True, tight=True)
            if res.fig_diagnostics is not None:
                self._write_fig(res.fig_diagnostics, d, 'Diagnostics', html=True, tight=False)
            if res.profile_across is not None:
                pa = res.profile_across
                sheets = []
                if pa.get('trend') is not None:
                    sheets.append(('Trend', pa['trend']))
                for A, tbl in (pa.get('per_level') or {}).items():
                    sheets.append((f'Profile_{A}'[:31], self._disp_cols(tbl)))
                if sheets:
                    self._write_table(None, d, 'LevelProfile', sheets=sheets)
            if res.fig_profile_across is not None:
                self._write_fig(res.fig_profile_across, d, 'LevelProfile', html=False, tight=True)
            for B, tr in (getattr(res, 'trend', None) or {}).items():
                self._write_table(tr['table'], d, f'Trend_{self._safe_name(B)}')
            if getattr(res, 'fig_profile_contrast', None) is not None:
                self._write_fig(res.fig_profile_contrast, d, 'LevelProfileContrast',
                                html=False, tight=True)
            if getattr(res, 'curve', None) is not None:
                self._write_table(None, d, 'Curve', sheets=list(res.curve['tables'].items()))
                if res.fig_curve_spm is not None:
                    self._write_fig(res.fig_curve_spm, d, 'CurveSPM', html=False, tight=True)
                if res.fig_curve_means is not None:
                    self._write_fig(res.fig_curve_means, d, 'CurveMeans', html=False, tight=True)

        for y_var, tbl in (getattr(output, 'split_corrections', None) or {}).items():
            d = os.path.join(out_dir, self._safe_name(y_var))
            os.makedirs(d, exist_ok=True)
            self._write_table(tbl, d, 'SplitCorrection')

        if output.multiple_comparisons is not None:
            self._write_table(output.multiple_comparisons, out_dir, 'MultipleComparisons')

        if self.options.save_script:
            self._save_script(out_dir)

        cr = output.correlation
        if cr is not None:
            if cr.correlation_table is not None:
                self._write_corr(cr.correlation_table, out_dir, 'Correlation')
            if cr.partial_table is not None:
                self._write_corr(cr.partial_table, out_dir, 'PartialCorrelation')
            if cr.vif_table is not None:
                self._write_corr(cr.vif_table, out_dir, 'VIF', disp_vals=False)
            if getattr(cr, 'summary', ''):
                with open(os.path.join(out_dir, 'CorrelationSummary.txt'), 'w',
                          encoding='utf-8') as fh:
                    fh.write(cr.summary + '\n')
                print(f'Saved CorrelationSummary.txt to {out_dir}')
            for fig, stem in [(cr.fig_scatter, 'Correlation'), (cr.fig_table, 'CorrelationTable'),
                              (cr.fig_partial_scatter, 'PartialCorrelation'),
                              (cr.fig_partial_table, 'PartialCorrelationTable')]:
                if fig is not None:
                    self._write_fig(fig, out_dir, stem, html=False, tight=True)

    def _save_script(self, out_dir):
        """Write the code that created the options into out_dir."""
        path, text = getattr(self.options, '_source', (None, None))
        if not text:
            return
        if path:
            name = os.path.basename(path)
            dest = os.path.join(out_dir, name)
            # out_dir may be the script's own folder; never overwrite the original.
            if os.path.exists(dest) and os.path.samefile(dest, path):
                return
        else:
            # A notebook cell holds the options and usually not the run call,
            # which sits in a later cell; append it so the file runs on its own.
            name = 'analysis.py'
            dest = os.path.join(out_dir, name)
            if not re.search(r'^[^#\n]*Kbstat\(', text, re.M):
                text = text.rstrip() + '\n\nKbstat(options).run_save()\n'
        with open(dest, 'w', encoding='utf-8') as fh:
            fh.write(text)
        print(f'Saved {name} to {out_dir}')

    @staticmethod
    def _autofit_xlsx(writer, sheet_name):
        ws = writer.sheets[sheet_name]
        for col_cells in ws.columns:
            width = max(len(str(cell.value or '')) for cell in col_cells) * 0.85 + 2
            ws.column_dimensions[col_cells[0].column_letter].width = width

    def _write_posthoc(self, posthoc, d, stem):
        ph_df = posthoc.to_pandas() if hasattr(posthoc, 'to_pandas') else posthoc
        # A copy: _disp_cols returns the table itself when nothing is renamed,
        # and the rounding below would then round the caller's table in place.
        ph_df = self._disp_cols(ph_df).copy()
        # p-values keep the full double: rounded to 4 decimals, p = 5e-10 read
        # 0.0000, a value no test produces. Excel's General format shows them
        # as 0.03093 or 4.55E-10. Other numbers are rounded to 3 decimals.
        for col in ph_df.columns:
            if col in ('p', 'pCorr', 'pSplit'):
                continue
            if ph_df[col].dtype == float:
                ph_df[col] = ph_df[col].round(3)
        self._write_table(ph_df, d, stem, sheet='Posthoc', autofit=True)

    def _write_corr(self, table, d, stem, disp_vals=True):
        out = self._disp_vals(self._disp_vals(table, 'var_1'), 'var_2') if disp_vals else table
        self._write_table(out, d, stem, sheet=stem, autofit=True)

    @staticmethod
    def _table_formats(value):
        """``options.table_out`` as a list: ['csv'], ['xlsx'] or ['csv', 'xlsx'].

        Accepts a string ('csv', 'xlsx', 'csv, xlsx', 'both') or a list; empty
        means the default, csv. Anything else raises rather than silently
        writing no tables.
        """
        items = value if isinstance(value, (list, tuple)) else \
            str(value if value is not None else '').replace(';', ',').split(',')
        fmts = [str(s).strip().lower().lstrip('.') for s in items if str(s).strip()]
        if 'both' in fmts:
            fmts = ['csv', 'xlsx']
        bad = [f for f in fmts if f not in ('csv', 'xlsx')]
        if bad:
            raise ValueError(f"table_out must be 'csv', 'xlsx' or both "
                             f"('csv, xlsx') (got {value!r})")
        return [f for f in ('csv', 'xlsx') if f in fmts] or ['csv']

    def _table_file(self, stem):
        """The file name a message should point to: ``<stem>.csv``, or .xlsx when only xlsx is written."""
        fmts = self._table_formats(getattr(self.options, 'table_out', 'csv'))
        return f"{stem}.{'csv' if 'csv' in fmts else 'xlsx'}"

    def _write_table(self, table, d, stem, sheets=None, sheet='Sheet1', autofit=False):
        """Write one result table as ``<stem>.csv`` and/or ``<stem>.xlsx`` (``table_out``).

        csv is the default because it opens everywhere: JupyterLab shows a .csv
        as a table but cannot open .xlsx at all ("not UTF-8 encoded"). A table
        with several sheets (``sheets`` = [(name, table), ...]) is one workbook
        as .xlsx and one ``<stem>_<sheet>.csv`` per sheet as csv.
        """
        fmts = self._table_formats(getattr(self.options, 'table_out', 'csv'))
        parts = sheets if sheets is not None else [(None, table)]
        parts = [(n, tb.to_pandas() if hasattr(tb, 'to_pandas') else tb) for n, tb in parts]
        written = []
        if 'csv' in fmts:
            for name, tb in parts:
                fn = f'{stem}_{self._safe_name(name)}.csv' if name else f'{stem}.csv'
                tb.to_csv(os.path.join(d, fn), index=False)
                written.append(fn)
        if 'xlsx' in fmts:
            with pd.ExcelWriter(os.path.join(d, f'{stem}.xlsx'), engine='openpyxl') as writer:
                for name, tb in parts:
                    sn = name or sheet
                    tb.to_excel(writer, sheet_name=sn, index=False)
                    if autofit:
                        self._autofit_xlsx(writer, sn)
            written.append(f'{stem}.xlsx')
        print(f"Saved {', '.join(written)} to {d}")

    # Characters Windows forbids anywhere in a path component, plus the control
    # range. Applied on every platform, not only Windows: a level value like
    # '5 mg/kg' would silently nest a directory on POSIX instead of failing, so
    # without this the same analysis writes a different tree per operating
    # system, and a results folder copied from a Mac to a PC stops resolving.
    _PATH_UNSAFE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')

    # Reserved DOS device names. Windows refuses these as a file or directory
    # name whatever the extension, so 'NUL' as a factor level would fail there
    # and nowhere else.
    _PATH_RESERVED = frozenset(
        ['CON', 'PRN', 'AUX', 'NUL']
        + ['COM%d' % i for i in range(1, 10)]
        + ['LPT%d' % i for i in range(1, 10)]
    )

    @staticmethod
    def _safe_path_component(name, fallback='unnamed'):
        """Make one path component safe to write on any platform.

        Variable names and factor *levels* end up in output paths (the per-DV
        subdirectory, ``Posthoc_<factor>.xlsx``, ``DataPlots_<var>_<levels>``),
        and levels come straight from data cells -- ``5 mg/kg``, ``50%``,
        ``pre:post`` are all ordinary values. Returns the name unchanged when it
        is already safe, so existing output paths do not move.
        """
        safe = Kbstat._PATH_UNSAFE.sub('_', str(name))
        # Windows silently strips trailing dots and spaces, so a file written as
        # 'x ' is later not found under 'x ' -- strip them here instead.
        safe = safe.strip().rstrip('. ')
        # The reserved name applies to the stem, so check before any extension
        # the caller appends.
        if safe.upper() in Kbstat._PATH_RESERVED:
            safe += '_'
        return safe if safe else fallback

    def _safe_name(self, name):
        """``_safe_path_component`` plus a one-time notice per rewritten name,
        so a folder that does not match the variable is explained rather than
        left for the user to discover."""
        safe = self._safe_path_component(name)
        if safe != str(name):
            if not hasattr(self, '_path_notices'):
                self._path_notices = set()
            if name not in self._path_notices:
                self._path_notices.add(name)
                print(f"Note: '{name}' cannot be used in a file path as-is; "
                      f"writing it as '{safe}'.")
        return safe

    def _write_fig(self, fig, d, stem, html=False, tight=True):
        fig.savefig(os.path.join(d, f'{stem}.pdf'))
        if tight:
            fig.savefig(os.path.join(d, f'{stem}.png'), dpi=150, bbox_inches='tight')
        else:
            fig.savefig(os.path.join(d, f'{stem}.png'), dpi=150)
        if html:
            self._save_interactive(fig, os.path.join(d, f'{stem}.html'))
        if self.options.figure_display != 'show_keep':
            plt.close(fig)
        print(f'Saved {stem}.pdf/.png to {d}')

    def remove_outliers_pre(self):
        """Flag outliers per group using the IQR rule (1.5 × IQR beyond Q1/Q3)."""
        y = self.options.y

        def _iqr_mask(series):
            q1, q3 = series.quantile(0.25), series.quantile(0.75)
            iqr = q3 - q1
            return (series < q1 - 1.5 * iqr) | (series > q3 + 1.5 * iqr)

        if self.options.x:
            flags = self.data.groupby(self.options.x, observed=True)[y].transform(_iqr_mask)
        else:
            flags = _iqr_mask(self.data[y])

        self.data['is_outlier'] = flags.astype(bool)
        n = int(flags.sum())
        if n:
            print(f"Pre-fit outlier removal: {n} observation(s) flagged by IQR rule.")

    def remove_outliers_post(self):
        if self.model is None:
            raise RuntimeError("You must fit the model before removing post outliers.")
            return

        r_obj = getattr(self.model, 'r_model', getattr(self.model, 'model_obj', None))

        if r_obj is not None:
            residuals = np.array(ro.r('residuals')(r_obj, type="pearson"))
        else:
            raise RuntimeError("Unable to find R model, rerun the fit")

        z_scores = np.abs((residuals - residuals.mean()) / (residuals.std() + 1e-9))

        new_outliers = z_scores > 3

        if 'is_outlier' not in self.data.columns:
            self.data['is_outlier'] = False
        healthy_points = self.data[~self.data['is_outlier']].index
        self.data.loc[healthy_points, 'is_outlier'] = new_outliers
        n = int(new_outliers.sum())
        if n:
            print(f"Post-fit outlier removal: {n} observation(s) flagged by Pearson residual z > 3.")


    @staticmethod
    def _interactive_backend():
        """True only for interactive GUI backends (MacOSX, Qt, Tk, …).

        False for the Jupyter inline backend and headless Agg, where there is
        no window to service and ``plt.pause`` would merely stall.
        """
        import matplotlib
        try:
            from matplotlib.backends import BackendFilter, backend_registry
            interactive = {b.lower() for b in
                           backend_registry.list_builtin(BackendFilter.INTERACTIVE)}
        except Exception:  # pragma: no cover - older matplotlib fallback
            interactive = {b.lower() for b in getattr(matplotlib.rcsetup, 'interactive_bk', [])}
        return matplotlib.get_backend().lower() in interactive

    def _show_fig(self, fig, close=False):
        """Display ``fig`` according to ``options.figure_display``.

        Modes (all still save files elsewhere):
          'save_only'  — do not display
          'show_close' — display briefly (~3 s); default
          'show_keep'  — display and leave the window open

        The ~3 s pause only applies to interactive GUI backends. Under the
        Jupyter inline backend (or headless Agg) there is no window to keep
        alive, so the pause is skipped and 'show_close'/'show_keep' both just
        render the figure inline once; 'save_only' still suppresses it.

        Pass ``close=True`` for figures that are saved in place (the
        correlation plots) so they are also closed here; figures saved later
        in :meth:`save` pass ``close=False`` and are closed there instead.
        'show_keep' never closes.
        """
        mode = getattr(self.options, 'figure_display', 'show_close')
        if mode != 'save_only':
            plt.show(block=False)
            if self._interactive_backend():
                if mode == 'show_close':
                    plt.pause(3)
                elif mode == 'show_keep':
                    # Draw the window now; a non-blocking show alone never
                    # runs the GUI loop, so nothing would appear.
                    plt.pause(0.1)
                    _keep_windows_at_exit()
        if close and mode != 'show_keep':
            plt.close(fig)

    # Cache of resolved title fonts, keyed by the base (body) font name. The
    # title font is a condensed/narrow variant of the body font when installed.
    _resolved_title_font = {}

    def _title_font_family(self):
        """Resolve the title font: options.title_font if set; otherwise a
        condensed/narrow variant of the body font (options.font) when one is
        installed — e.g. 'Arial' -> 'Arial Narrow', 'DejaVu Sans' -> 'DejaVu Sans
        Condensed' — else the body font itself. Probed quietly so absent families
        don't emit matplotlib 'font not found' warnings."""
        if self.options.title_font:
            return self.options.title_font
        base = self._body_font() or plt.rcParams.get('font.family', 'sans-serif')
        chain = list(base) if isinstance(base, (list, tuple)) else [base]
        key = tuple(chain)
        cache = Kbstat._resolved_title_font
        if key not in cache:
            from matplotlib import font_manager as fm
            available = {f.name for f in fm.fontManager.ttflist}
            # Base the title on the first family in the chain that is actually
            # installed, never a merely-requested one (e.g. Helvetica on Linux).
            # Handing matplotlib an absent family warns for every title at render
            # time — the body chain is pruned the same way in apply_font.
            base_name = next((fam for fam in chain if fam in available), 'sans-serif')
            cache[key] = next(
                (fam for fam in (f'{base_name} Condensed', f'{base_name} Narrow')
                 if fam in available), base_name)
        return cache[key]

    def _add_suptitle(self, fig, text, max_size=15):
        """Create the bold figure suptitle in a narrow/condensed font (see
        options.title_font). Call :meth:`_fit_suptitle_to_axes` after the layout
        is final to centre it over the plot box and shrink it to that width.
        Returns the Text object, or None if `text` is empty (no suptitle is
        added at all, so no vertical space is reserved for it)."""
        if not text:
            return None
        return fig.suptitle(text, fontweight='bold', fontsize=max_size,
                            fontfamily=self._title_font_family())

    def _fit_suptitle_to_axes(self, st, fig, min_size=8, margin=0.98):
        """Centre the suptitle over the axes (plot box) span and shrink its font
        so it stays within the box's horizontal extent. Call after the layout is
        settled (e.g. after tight_layout), when axes positions are final."""
        if st is None:
            return
        boxes = [a.get_position() for a in fig.axes]
        if not boxes:
            return
        x0 = min(b.x0 for b in boxes)
        x1 = max(b.x1 for b in boxes)
        st.set_x(0.5 * (x0 + x1))
        avail_px = (x1 - x0) * fig.get_figwidth() * fig.dpi
        try:
            text_px = st.get_window_extent(renderer=fig.canvas.get_renderer()).width
        except Exception:
            # Fallback estimate: a bold condensed glyph is roughly 0.55 em wide.
            text_px = len(st.get_text()) * 0.55 * st.get_fontsize() * fig.dpi / 72.0
        if text_px > margin * avail_px:
            st.set_fontsize(max(min_size, st.get_fontsize() * margin * avail_px / text_px))

    def plot_data(self):
        """Generate publication-ready summary plots matching the MATLAB kbstat style.

        Layout mirrors plotGroups.m: one panel per level of the 2nd independent
        variable (or a single panel when there is only one x-variable).  Within
        each panel the 1st x-variable is on the x-axis with colored violins,
        scatter points in matching colors, paired-subject connecting lines,
        a white EMM marker with a 95 % CI bar, and significance brackets.
        """
        self._apply_font()
        if not self.options.x and not self._intercept_only():
            print("No independent variables to plot.")
            return
        # Plot y in original units: under y_transform the analysed rows carry
        # the untransformed values alongside, filtered with everything else.
        base = self.data
        if base is not None and _Y_UNTRANSFORMED in base.columns:
            base = base.copy()
            base[self.options.y] = base.pop(_Y_UNTRANSFORMED)
        if base is not None and 'is_outlier' not in base.columns:
            base = base.copy()
            base['is_outlier'] = False
        if not self.options.x:
            self.fig_data = self._intercept_figure(base)
            return

        x_all = list(self.options.x)

        def _is_continuous(v):
            if self.data is None:
                return False
            col = self.data[v]
            underlying = col.cat.categories if hasattr(col, 'cat') else col
            n_unique = len(underlying.unique()) if hasattr(underlying, 'unique') else len(set(underlying))
            return pd.api.types.is_numeric_dtype(underlying) and n_unique > 15

        compare_vars = self._compare_vars()

        # Comparisons off: a single plain plot (first factor on the x-axis, no
        # significance brackets), saved as DataPlots.* with no variable suffix.
        if not compare_vars:
            if _is_continuous(x_all[0]):
                print(f"Skipping data plot: '{x_all[0]}' is continuous — violin plots need a categorical x variable.")
                self.fig_data = None
                return
            self.fig_data = self._build_data_figure(base, x_all[:3], {}, contrasts=None)
            self._label_ordinal_axes(self.fig_data)
            return

        # One comparison plot per requested variable, each with that variable on
        # the x-axis (as if it were first) and the others as facet panels. Files
        # are keyed by the original variable name -> DataPlots_<var>.*.
        # An entry 'group | limb' plots group within limb only: the data of the
        # averaged factors are pooled in each panel, as the comparison pools them.
        figs = {}
        for entry in compare_vars:
            var, by = _compare_parts(entry)
            if _is_continuous(var):
                print(f"Skipping posthoc_compare='{var}': continuous variable, no level comparison.")
                continue
            x_ordered = [var] + ([v for v in x_all if v != var] if by is None else by)
            figs.update(self._compare_figures(
                base, _compare_label(entry), x_ordered, self.contrasts_by_var.get(entry),
                emm_grid=getattr(self, '_emm_grid_by_entry', {}).get(entry)))
        self.fig_data = figs if figs else None
        self._label_ordinal_axes(self.fig_data)

    def _label_ordinal_axes(self, figs):
        """Put the category labels of an ordinal y on the axis of its codes."""
        labels = getattr(self, '_ordinal_levels', None)
        if not labels or figs is None:
            return
        if all(lab == str(i) for i, lab in enumerate(labels, 1)):
            return
        for fig in (figs.values() if isinstance(figs, dict) else [figs]):
            for ax in getattr(fig, 'axes', []):
                if ax.get_ylabel() or ax.get_yticks().size:
                    ax.set_yticks(range(1, len(labels) + 1))
                    ax.set_yticklabels(labels)

    def _intercept_figure(self, base):
        """Data plot of an intercept-only model: one violin of all observations
        with the estimated mean and its CI, plus a dashed line at test_value
        when one was given. Drawn by the ordinary data-figure code against a
        constant one-level column, so it looks like any other kbstatpy plot."""
        base = base.copy()
        base[self._ALL_COL] = pd.Categorical([self._ALL_LEVEL] * len(base))
        self._display_names.setdefault(self._ALL_COL, '')
        fig = self._build_data_figure(base, [self._ALL_COL], {}, contrasts=None)
        tv = self.options.test_value
        if tv is not None and fig is not None and fig.axes:
            ax = fig.axes[0]
            ax.axhline(tv, color='0.35', lw=1.2, ls='--', zorder=0.5)
            ax.annotate(f'test value {tv:g}', xy=(1, tv), xycoords=('axes fraction', 'data'),
                        xytext=(-4, 3), textcoords='offset points', ha='right',
                        va='bottom', fontsize=9, color='0.35')
        return fig

    def _compare_figures(self, base, var, x_ordered, contrasts, emm_grid=None):
        """Build the data figure(s) for one comparison variable, keyed by the
        original variable name (plus a level suffix when a 4th+ factor splits it).

        A data plot shows at most three factors (x-axis, column facets, row
        facets); a further factor produces one figure per level-combination.
        """
        if len(x_ordered) <= 3:
            return {var: self._build_data_figure(base, x_ordered, {}, contrasts=contrasts,
                                                 emm_grid=emm_grid)}
        import itertools
        split_vars = x_ordered[3:]
        base_x = x_ordered[:3]

        def _levels(df, v):
            c = df[v]
            return c.cat.categories.tolist() if hasattr(c, 'cat') else sorted(c.dropna().unique())

        out = {}
        for combo in itertools.product(*[_levels(base, v) for v in split_vars]):
            sub = base
            for v, lev in zip(split_vars, combo):
                sub = sub[sub[v] == lev]
            if sub.empty:
                continue
            suffix = '_'.join(str(lev) for lev in combo)
            out[f'{var}_{suffix}'] = self._build_data_figure(
                sub, base_x, dict(zip(split_vars, combo)), contrasts=contrasts,
                emm_grid=emm_grid)
        return out

    def _build_data_figure(self, plot_data, x_list, emm_extra, contrasts=None,
                           emm_grid=None):
        """Build one data-plot figure from ``plot_data`` using up to three factors
        in ``x_list`` (x-axis, column facets, row facets). ``emm_extra`` maps any
        further factors held fixed for this figure to their level, used to pick the
        matching cell of the EMM grid. Returns the matplotlib Figure.
        """
        n_vars = len(x_list)
        x_var = x_list[0]                # Violin / x-axis variable  (e.g. Chocolate)
        y_var = self.options.y           # Dependent variable        (e.g. Distance)
        facet_var = x_list[1] if n_vars > 1 else None  # Panel variable (e.g. Gender)
        # Subject identifier for connecting lines. With several grouping factors
        # the first one is the subject; a replicate index or a crossed factor
        # does not identify a line to connect.
        id_var = (self._id_vars() or [''])[0]
        # y_units is a scalar string for this variable, but fit() re-runs
        # _normalize_options and re-wraps it into a single-element list; accept
        # either form so the units aren't silently dropped from the axis label.
        yu = self.options.y_units
        if isinstance(yu, (list, tuple)):
            yu = yu[0] if len(yu) == 1 else ''
        y_units = yu if isinstance(yu, str) and yu.strip() != '1' else ''   # '1': no unit
        if not (isinstance(yu, str) and yu.strip()):
            y_units = self._trials_units()
        # options.y_label controls the y-axis label:
        #   'variable_with_units' (default) variable name plus '[units]'
        #   'variable_only'                 variable name, no units
        #   'none'                          no y-axis label at all
        y_style = (self.options.y_label or 'variable_with_units').lower()
        if y_style == 'none':
            y_label = ''
        elif y_units and y_style != 'variable_only':
            y_label = f"{self._disp(y_var)} [{y_units}]"
        else:
            y_label = self._disp(y_var)
        if y_label and self.options.y_transform:
            y_label = f"{y_label}  (original scale)"

        # Determine plot style: 'auto' uses bar for binary outcomes, violin for continuous
        y_vals = plot_data[y_var].dropna()
        is_binary = set(y_vals.unique()).issubset({0, 1, 0.0, 1.0}) and len(y_vals.unique()) <= 2
        style = self.options.plot_style
        use_bar = (style == 'bar') or (style == 'auto' and is_binary)
        use_violin = not use_bar
        if use_bar and is_binary and y_style != 'none':
            y_label = f"{self._disp(y_var)} (proportion)"

        # Use MATLAB's default color cycle (first N colors from 'tab10')
        x_levels = plot_data[x_var].cat.categories.tolist() if hasattr(plot_data[x_var], 'cat') else sorted(plot_data[x_var].unique())
        palette = dict(zip(x_levels, sns.color_palette(self.options.color_scheme, len(x_levels))))

        # Determine column facets (x[1]) and row facets (x[2])
        row_var = x_list[2] if n_vars > 2 else None

        if facet_var:
            facet_levels = plot_data[facet_var].cat.categories.tolist() if hasattr(plot_data[facet_var], 'cat') else sorted(plot_data[facet_var].unique())
        else:
            facet_levels = [None]

        if row_var:
            row_levels = plot_data[row_var].cat.categories.tolist() if hasattr(plot_data[row_var], 'cat') else sorted(plot_data[row_var].unique())
        else:
            row_levels = [None]

        n_cols = len(facet_levels)
        n_rows = len(row_levels)

        # Per-panel width is fixed (4 in). Panel height shrinks once there is more
        # than one row so multi-row figures don't become excessively tall: the
        # first row is 4.8 in, each further row adds only 3.6 in (1 row -> 4.8,
        # 2 -> 8.4, 3 -> 12) instead of a flat 4.8 in per row.
        fig_height = 4.8 + 3.6 * (n_rows - 1)
        fig, axes = plt.subplots(n_rows, n_cols, figsize=(4 * n_cols, fig_height), sharey=True)
        # Normalise to a 2-D list so axes[row_idx][col_idx] always works
        if n_rows == 1 and n_cols == 1:
            axes = [[axes]]
        elif n_rows == 1:
            axes = [list(axes)]
        elif n_cols == 1:
            axes = [[ax] for ax in axes]
        else:
            axes = [list(row) for row in axes]

        healthy_data = plot_data[~plot_data['is_outlier']]
        outlier_data = plot_data[plot_data['is_outlier']]

        # options.show_group_size: off by default, in both styles. The labels are
        # collected per panel here and drawn after the panel loop, once the y-axis
        # scale and padding are final, so the offset above each group is uniform
        # and correct on a log axis -- and so the significance brackets, anchored
        # above everything already rendered, stack above the labels instead of
        # through them (with the clearance pass keeping a visible gap).
        show_n = bool(self.options.show_group_size)
        group_size_labels = {}   # (row_idx, col_idx) -> [(x position, group top, n)]

        for row_idx, row_val in enumerate(row_levels):
          for col_idx, facet_val in enumerate(facet_levels):
            ax = axes[row_idx][col_idx]

            # Subset for this panel
            mask_h = pd.Series(True, index=healthy_data.index)
            mask_o = pd.Series(True, index=outlier_data.index)
            if facet_var is not None:
                mask_h = mask_h & (healthy_data[facet_var] == facet_val)
                mask_o = mask_o & (outlier_data[facet_var] == facet_val)
            if row_var is not None:
                mask_h = mask_h & (healthy_data[row_var] == row_val)
                mask_o = mask_o & (outlier_data[row_var] == row_val)
            panel_healthy = healthy_data[mask_h]
            panel_outlier = outlier_data[mask_o]

            # --- LAYER 1: Violins (skipped in bar style) ---
            violin_colls = []
            if use_violin:
                n_viol_before = len(ax.collections)
                sns.violinplot(
                    data=panel_healthy, x=x_var, y=y_var, order=x_levels,
                    hue=x_var, hue_order=x_levels, palette=palette, dodge=False,
                    cut=0.3, inner=None, linewidth=1, saturation=self.options.color_sat,
                    ax=ax, legend=False, density_norm='width'
                )
                violin_colls = ax.collections[n_viol_before:]
                for coll in violin_colls:
                    coll.set_alpha(self.options.color_alpha)

            def _violin_top(xi):
                """Top of the violin for group xi, KDE tail included; -inf if the
                group has no violin (bar style, or an empty group)."""
                top = -np.inf
                for coll in violin_colls:
                    for path in coll.get_paths():
                        verts = path.vertices
                        if len(verts) and abs(verts[:, 0].mean() - xi) <= 0.6:
                            top = max(top, float(np.nanmax(verts[:, 1])))
                return top

            def _violin_hw(xi, y_val):
                """Half-width of the violin for group xi at height y_val."""
                for coll in violin_colls:
                    for path in coll.get_paths():
                        verts = path.vertices
                        if abs(verts[:, 0].mean() - xi) > 0.6:
                            continue
                        xs = []
                        for i in range(len(verts) - 1):
                            x0, y0 = verts[i];  x1, y1 = verts[i + 1]
                            if y0 == y1:
                                continue
                            if min(y0, y1) <= y_val <= max(y0, y1):
                                t = (y_val - y0) / (y1 - y0)
                                xs.append(x0 + t * (x1 - x0))
                        if len(xs) >= 2:
                            return (max(xs) - min(xs)) / 2
                return 0.35  # fallback if violin not found

            # --- LAYER 2: Jittered scatter (violin style) or observed mean/proportion bar (bar style) ---
            # Dots shrink and fade as the count grows so dense violins stay
            # readable instead of saturating to solid black. Both taper with
            # 1/sqrt(n); the floors keep a handful of points still visible.
            n_pts = len(panel_healthy)
            dot_size = float(np.clip(25 / np.sqrt(max(n_pts, 1)), 1.5, 7))
            dot_alpha = float(np.clip(4 / np.sqrt(max(n_pts, 1)), 0.08, 0.4))
            # Spread dots wider as they shrink: fat dots keep a margin so they
            # don't spill over the violin edge; tiny dots fill closer to it.
            jitter_frac = 0.95 - (dot_size - 1.5) / 5.5 * 0.20
            rng = np.random.default_rng(0)
            dot_xy = {}   # level -> (x_positions, y_values) for paired-line lookup
            id_xy = {}    # level -> {subject id: (x_position, y_value)} for connecting lines
            for xi, level in enumerate(x_levels):
                sub_df = panel_healthy[panel_healthy[x_var] == level].dropna(subset=[y_var])
                subset = sub_df[y_var]
                if len(subset) == 0:
                    dot_xy[level] = (np.array([]), np.array([]))
                    id_xy[level] = {}
                    continue
                if use_bar:
                    bar_val = subset.mean()
                    color = palette[level]
                    ax.bar(xi, bar_val, width=0.4, color=color,
                           alpha=self.options.color_alpha,
                           edgecolor='black', linewidth=1.0, zorder=2)
                    dot_xy[level] = (np.array([xi]), np.array([bar_val]))
                else:
                    jx = np.array([
                        xi + rng.uniform(-_violin_hw(xi, y) * jitter_frac, _violin_hw(xi, y) * jitter_frac)
                        for y in subset.values
                    ])
                    sc = ax.scatter(jx, subset.values, color='black', s=dot_size ** 2,
                                    alpha=dot_alpha, zorder=4, linewidths=0)
                    tip_labels = [
                        f'obs {idx}, {self._disp(x_var)}={level}, {self._disp(y_var)}={v:.3f}'
                        for idx, v in zip(subset.index, subset.values)
                    ]
                    self._tooltip(ax, sc, tip_labels)
                    dot_xy[level] = (jx, subset.values)
                    # record subject id -> (x, y) for identity-based connecting lines
                    if id_var:
                        id_xy[level] = {
                            sid: (jxi, yi) for sid, jxi, yi
                            in zip(sub_df[id_var].values, jx, subset.values)
                        }

            # --- LAYER 2b: Outliers (red X markers, count text, or hidden) ---
            # Controlled by options.data_outliers: 'text' (default), 'plot', or
            # 'none' (normalized in _normalize_options).
            show_out = self.options.data_outliers
            if show_out == 'text':
                n_out = int(panel_outlier[y_var].notna().sum())
                n_tot = n_out + int(panel_healthy[y_var].notna().sum())
                pct = 100.0 * n_out / n_tot if n_tot else 0.0
                ax.text(0.02, 0.02, f'{pct:.1f}% outliers ({n_out} of {n_tot})',
                        transform=ax.transAxes, ha='left', va='bottom',
                        fontsize=10, color='black', zorder=7,
                        bbox=dict(boxstyle='round,pad=0.3', facecolor='white',
                                  alpha=0.7, edgecolor='none'))
            elif show_out == 'plot' and len(panel_outlier) > 0:
                for xi, level in enumerate(x_levels):
                    subset = panel_outlier[panel_outlier[x_var] == level][y_var].dropna()
                    if len(subset) == 0:
                        continue
                    jx = np.array([
                        xi + rng.uniform(-_violin_hw(xi, y) * jitter_frac, _violin_hw(xi, y) * jitter_frac)
                        for y in subset.values
                    ])
                    sc = ax.scatter(jx, subset.values, color='red', s=dot_size ** 2,
                                    marker='X', alpha=0.9, zorder=4, linewidths=0)
                    tip_labels = [
                        f'obs {idx}, {self._disp(x_var)}={level}, {self._disp(y_var)}={v:.3f} [outlier]'
                        for idx, v in zip(subset.index, subset.values)
                    ]
                    self._tooltip(ax, sc, tip_labels)

            # --- LAYER 3: Connecting lines for paired subjects ---
            # Drawn when the design is paired, i.e. at most one (healthy) observation per
            # subject per level. Each subject is connected across adjacent levels by its
            # identity (id_var), so the lines are correct for any number of levels and
            # tolerate outlier removal: a removed point simply drops the segments touching
            # it, while the subject's remaining points stay connected.
            if id_var and not use_bar and len(x_levels) >= 2:
                counts = panel_healthy.groupby([id_var, x_var], observed=True)[y_var].count()
                if counts.empty or (counts <= 1).all():
                    for li in range(len(x_levels) - 1):
                        map_a = id_xy.get(x_levels[li], {})
                        map_b = id_xy.get(x_levels[li + 1], {})
                        for sid in map_a.keys() & map_b.keys():
                            xa, ya = map_a[sid]
                            xb, yb = map_b[sid]
                            ax.plot([xa, xb], [ya, yb],
                                    color='black', alpha=0.4, linewidth=1.0, zorder=3)

            # --- LAYER 4: EMM marker + 95 % CI bar ---
            # Prefer full interaction grid for multi-factor models (correct per-panel values)
            # emm_grid: the grid of a comparison that averages over some factors.
            _full = emm_grid if emm_grid is not None else getattr(self, '_emm_df_full', None)
            emm_df_plot = _full if (_full is not None and not _full.empty) else getattr(self, '_emm_df', None)
            inv = getattr(self, '_inverse_fn', None)

            def _bt_plot(val):
                return float(inv(np.array([val]))[0]) if inv is not None else float(val)

            for i, level in enumerate(x_levels):
                subset = panel_healthy[panel_healthy[x_var] == level][y_var].dropna()
                if len(subset) == 0:
                    continue

                emm_val = ci_lo = ci_hi = None
                if emm_df_plot is not None and not emm_df_plot.empty:
                    factor_col_plot = x_var if x_var in emm_df_plot.columns else emm_df_plot.columns[0]
                    row_mask = emm_df_plot[factor_col_plot].astype(str) == str(level)
                    # In multi-factor models also filter by the facet and row variables for this panel
                    if facet_var is not None and facet_var in emm_df_plot.columns and facet_val is not None:
                        row_mask = row_mask & (emm_df_plot[facet_var].astype(str) == str(facet_val))
                    if row_var is not None and row_var in emm_df_plot.columns and row_val is not None:
                        row_mask = row_mask & (emm_df_plot[row_var].astype(str) == str(row_val))
                    # Hold any further (4th+) factors fixed at this figure's level
                    for _ev, _el in emm_extra.items():
                        if _ev in emm_df_plot.columns:
                            row_mask = row_mask & (emm_df_plot[_ev].astype(str) == str(_el))
                    if row_mask.any():
                        row = emm_df_plot[row_mask].iloc[0]
                        emm_col = next((c for c in ('emmean', 'mean.class', 'rate', 'response', 'prob')
                                        if c in emm_df_plot.columns), None)
                        lo_col  = next((c for c in ('lower.CL', 'lower_CL', 'asymp.LCL')
                                        if c in emm_df_plot.columns), None)
                        hi_col  = next((c for c in ('upper.CL', 'upper_CL', 'asymp.UCL')
                                        if c in emm_df_plot.columns), None)
                        if emm_col:
                            emm_val = _bt_plot(row[emm_col])
                        if lo_col:
                            ci_lo = _bt_plot(row[lo_col])
                        if hi_col:
                            ci_hi = _bt_plot(row[hi_col])

                # Fall back to median / IQR if no EMM available
                if emm_val is None:
                    emm_val = subset.median()
                if ci_lo is None:
                    ci_lo = subset.quantile(0.25)
                if ci_hi is None:
                    ci_hi = subset.quantile(0.75)

                # Optional EMM reference line (options.show_emm_lines): the group's
                # marginal mean extended across the whole panel, in the group's
                # own colour, so its level can be read off against the other
                # groups' violins instead of comparing dot heights by eye. Drawn
                # above the violins (whose translucent fill would otherwise dim
                # it) but below the CI bar and EMM dot, which stay the primary
                # markers.
                if self.options.show_emm_lines:
                    # Normalised, the option IS the line style; a bare True that
                    # never passed _normalize_options falls back to the default.
                    _ls = self.options.show_emm_lines
                    ax.axhline(emm_val, color=palette[level],
                               linestyle=(_ls if isinstance(_ls, str) else _EMM_LINE_DEFAULT),
                               linewidth=1.2, alpha=0.9, zorder=3.5)
                # CI bar
                ax.plot([i, i], [ci_lo, ci_hi], color='0.2', linewidth=4, zorder=5)
                # EMM dot
                emm_sc = ax.scatter(i, emm_val, color='white', edgecolors='0.2',
                                    s=80, zorder=6, linewidths=1.2)
                self._tooltip(ax, emm_sc,
                              [f'{self._disp(x_var)}={level}, {self._disp(y_var)}={emm_val:.3f}'
                               f' [{ci_lo:.3f}, {ci_hi:.3f}]'])
                # Group size (options.show_group_size): remember where this
                # group's label goes; it is drawn after the panel loop. The anchor
                # is the top of what the group actually renders -- the violin's
                # KDE tail, or the CI bar in bar style -- so the label never lands
                # inside the group's own body.
                if show_n:
                    group_top = max(ci_hi, _violin_top(i))
                    group_size_labels.setdefault((row_idx, col_idx), []).append(
                        (i, group_top, len(subset)))

            # y-limit expansion and bracket drawing are deferred to after the
            # panel loop so that sharey=True doesn't cause compounding expansions.

            # --- Axis formatting ---
            x_units_list = self.options.x_units  # already a list
            x_unit = x_units_list[0] if len(x_units_list) > 0 else ''
            x_name = f"{self._disp(x_var)} [{x_unit}]" if x_unit and x_unit != '1' else self._disp(x_var)
            x_style = (self.options.x_label or 'variable_below_levels').lower()
            ax.set_xticks(range(len(x_levels)))
            if x_style == 'none':
                # no x-axis labelling at all: hide both level ticks and variable
                ax.set_xticklabels([''] * len(x_levels))
                ax.set_xlabel('')
            elif x_style == 'variable_equals_level':
                # each tick reads 'Variable = level'; no separate axis label
                ax.set_xticklabels([f'{self._disp(x_var)} = {lev}' for lev in x_levels])
                ax.set_xlabel('')
            elif x_style == 'levels':
                # only the level names; the variable name is not shown
                ax.set_xticklabels([str(lev) for lev in x_levels])
                ax.set_xlabel('')
            else:  # 'variable_below_levels' (default): levels as ticks, variable name below
                ax.set_xticklabels([str(lev) for lev in x_levels])
                ax.set_xlabel(x_name, fontweight='bold')
            # Bold the categorical level labels on the x-axis (numeric y-ticks stay
            # regular weight) to match the emphasised axis labelling.
            for _lbl in ax.get_xticklabels():
                _lbl.set_fontweight('bold')
            # y-axis label: leftmost column only; row label replaces it when there are multiple rows
            if col_idx == 0:
                if n_rows > 1:
                    ax.set_ylabel(f'{self._disp(row_var)} = {row_val}', fontweight='bold')
                else:
                    ax.set_ylabel(y_label, fontweight='bold')
            else:
                ax.set_ylabel('')
            # column header: top row only
            if row_idx == 0 and facet_var is not None:
                facet_unit = x_units_list[1] if len(x_units_list) > 1 else ''
                facet_label = f"{self._disp(facet_var)} [{facet_unit}]" if facet_unit and facet_unit != '1' else self._disp(facet_var)
                ax.set_title(f"{facet_label} = {facet_val}", fontweight='bold')

        # Super title. title='none' suppresses it entirely (no vertical space
        # reserved either, see _add_suptitle) while leaving the y-axis label
        # untouched -- unlike blanking the variable's display name, which would
        # blank the y-axis label too since both derive from self._disp(y_var).
        if str(self.options.title).strip().lower() == 'none':
            plot_title = ''
        elif self.options.title:
            plot_title = f'{self.options.title} ({self._disp(y_var)})'
        else:
            plot_title = self._disp(y_var)
        _data_suptitle = self._add_suptitle(fig, plot_title)

        # --- Post-loop: expand y-limits once, then draw brackets ---
        # sharey=True means a set_ylim on any panel affects all; doing this after
        # all data is drawn avoids compounding expansions across panels.
        ref_ax = axes[0][0]
        # A log y-axis must be set BEFORE the limits are read, and all the padding
        # and bracket geometry below then works in log space (see _yt/_yi): adding
        # a constant to a value near 1 and to one near 100 produces wildly
        # different visual gaps on a log axis.
        logy = (self.options.y_scale == 'log'
                and not (use_bar and is_binary)
                and all(self._log_scale_ok(ax, 'data plot')
                        for row in axes for ax in row))
        if logy:
            for row in axes:
                for ax in row:
                    ax.set_yscale('log')
                    # Mark the scale on the axis label, mirroring the
                    # '(original scale)' note used for y_transform. Keyed to the
                    # scale actually applied, so a fallback to linear never gets
                    # labelled 'log'. Panels whose ylabel is a facet row label
                    # rather than the response label are left alone.
                    if y_label and ax.get_ylabel() == y_label:
                        ax.set_ylabel(f'{y_label}  (log scale)', fontweight='bold')
        _yt = (lambda v: np.log10(v)) if logy else (lambda v: v)      # to axis space
        _yi = (lambda t: 10.0 ** t) if logy else (lambda t: t)        # back to data
        y_lo, y_hi = ref_ax.get_ylim()   # data-driven limits before any expansion
        y_range = _yt(y_hi) - _yt(y_lo)
        if use_bar and is_binary:
            ref_ax.set_ylim(bottom=0.0, top=1.15)
            for row in axes:
                for ax in row:
                    ax.yaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f'{v:.0%}'))
        elif use_bar:
            # 0.061 in log10 units is the same 1.15x headroom used on a linear axis
            ref_ax.set_ylim(bottom=(y_lo if logy else 0.0),
                            top=(_yi(_yt(y_hi) + 0.061) if logy else y_hi * 1.15))
        else:
            y_pad = y_range * 0.08
            ref_ax.set_ylim(bottom=_yi(_yt(y_lo) - y_pad * 0.5),
                            top=_yi(_yt(y_hi) + y_pad))

        def _text_top(ax, txt):
            """Top edge of a rendered text artist in ``ax``'s data coordinates,
            or -inf if this backend cannot measure it."""
            try:
                bb = txt.get_window_extent(renderer=fig.canvas.get_renderer())
            except Exception:                                   # noqa: BLE001
                return -np.inf
            return float(ax.transData.inverted().transform((bb.x0, bb.y1))[1])

        # --- Group-size labels (options.show_group_size) ---
        # Drawn here, not in the panel loop, so the 2 % offset is taken from the
        # final y-range and computed in log space when the axis is logarithmic.
        if group_size_labels:
            for (row_idx, col_idx), items in group_size_labels.items():
                ax = axes[row_idx][col_idx]
                for xi, group_top, n in items:
                    if not np.isfinite(group_top):
                        continue
                    ax.text(xi, _yi(_yt(group_top) + y_range * 0.02), f'n={n}',
                            ha='center', va='bottom', fontsize=9, color='0.4',
                            zorder=7)
            # Make room for them: without brackets nothing else expands the axis,
            # so a label on the tallest group would be clipped by the frame.
            label_top = max((_text_top(ax, txt)
                             for row in axes for ax in row for txt in ax.texts),
                            default=-np.inf)
            if np.isfinite(label_top) and label_top > ref_ax.get_ylim()[1]:
                ref_ax.set_ylim(top=_yi(_yt(label_top) + y_range * 0.01))

        if contrasts is not None:
            ct = contrasts
            if 'p.value' in ct.columns:
                bracket_step = y_range * 0.07

                # Visual top of a panel: the highest point of any violin polygon,
                # data point, bar, or CI bar. seaborn's violins do NOT update
                # ax.dataLim, so the KDE tail (cut=0.3) and the CI bar sit above
                # dataLim.y1 — we therefore introspect the rendered artists.
                from matplotlib.collections import PolyCollection

                def _panel_top(ax, skip=()):
                    """Top of the content of ``ax``, ignoring the artists in
                    ``skip`` (a set of ids) -- used to exclude the brackets
                    themselves when re-measuring what they have to clear."""
                    top = -np.inf
                    for coll in ax.collections:
                        if id(coll) in skip:
                            continue
                        if isinstance(coll, PolyCollection):          # violins
                            for path in coll.get_paths():
                                v = path.vertices
                                if len(v):
                                    top = max(top, float(np.nanmax(v[:, 1])))
                        else:                                         # scatter
                            off = np.asarray(coll.get_offsets())
                            if off.size:
                                top = max(top, float(np.nanmax(off[:, 1])))
                    for patch in ax.patches:                          # bars
                        top = max(top, patch.get_y() + patch.get_height())
                    for line in ax.lines:                             # CI bars
                        if id(line) in skip:
                            continue
                        yd = np.asarray(line.get_ydata(), dtype=float)
                        if yd.size:
                            top = max(top, float(np.nanmax(yd)))
                    for txt in ax.texts:                              # 'n=' labels
                        if id(txt) in skip:
                            continue
                        # Rendered height, so the bracket stack starts above the
                        # label instead of being drawn through it. The outlier
                        # annotation is anchored at the bottom of the panel, so it
                        # never raises this.
                        top = max(top, _text_top(ax, txt))
                    return top if np.isfinite(top) else ax.dataLim.y1

                # Each panel's brackets are anchored just above THAT panel's own
                # violins, so they track the data per panel. With sharey=True the
                # shared y-axis is expanded once afterwards to fit the tallest
                # panel's bracket stack so nothing is clipped.

                def _contrast_positions(contrast_str, x_var, x_levels):
                    parts = [p.strip() for p in contrast_str.split(' - ')]
                    if len(parts) != 2:
                        return None, None
                    found = []
                    for part in parts:
                        # emmeans wraps level names containing special characters
                        # (e.g. the hyphen in 'Med-ADHD') in parentheses or
                        # backticks; strip one such layer so the name matches the
                        # categorical level instead of falling back to full width.
                        part = part.strip().strip('`').strip()
                        if part.startswith('(') and part.endswith(')'):
                            part = part[1:-1].strip()
                        for i, lev in enumerate(x_levels):
                            ls = str(lev)
                            if part == ls or part.endswith(ls) or part == f'{x_var} {ls}':
                                found.append(i)
                                break
                    return (found[0], found[1]) if len(found) == 2 else (None, None)

                # Conditional posthoc: keep only the contrasts for each panel's
                # cell (that panel's levels of the conditioning factors). Match the
                # by-factor columns in the contrast table to the panel's facet/row
                # levels and any split-figure fixed levels. Columns absent from ct
                # are simply not filtered (covers the marginal / single-factor
                # case).
                panel_cts = {}
                for row_idx, row_val in enumerate(row_levels):
                    for col_idx, facet_val in enumerate(facet_levels):
                        cell = dict(emm_extra)
                        if facet_var is not None and facet_val is not None:
                            cell[facet_var] = facet_val
                        if row_var is not None and row_val is not None:
                            cell[row_var] = row_val
                        panel_ct = ct
                        for _k, _v in cell.items():
                            if _k in panel_ct.columns:
                                panel_ct = panel_ct[panel_ct[_k].astype(str) == str(_v)]
                        panel_cts[(row_idx, col_idx)] = panel_ct

                bracket_y_max = -np.inf
                bracket_artists = {}   # (row, col) -> [(line, label, tooltip dot)]
                for (row_idx, col_idx), panel_ct in panel_cts.items():
                    ax = axes[row_idx][col_idx]
                    # anchor just above THIS panel's tallest rendered content
                    bracket_y = _yt(_panel_top(ax)) + bracket_step * 0.5
                    tick_h = bracket_step * 0.3
                    for _, crow in panel_ct.iterrows():
                        p_val = crow['p.value']
                        if not np.isfinite(p_val) or p_val >= self.options.alpha:
                            continue
                        label = self._stars(p_val)
                        xi, xj = _contrast_positions(str(crow['contrast']), x_var, x_levels)
                        if xi is None:
                            xi, xj = 0, len(x_levels) - 1
                        _bl, = ax.plot([xi, xi, xj, xj],
                                       [_yi(bracket_y - tick_h), _yi(bracket_y),
                                        _yi(bracket_y), _yi(bracket_y - tick_h)],
                                       color='black', linewidth=1.5)
                        _bt = ax.text((xi + xj) / 2, _yi(bracket_y), label,
                                      ha='center', va='bottom', fontsize=12,
                                      fontweight='bold')
                        bsc = ax.scatter((xi + xj) / 2, _yi(bracket_y), s=200,
                                         alpha=0, zorder=10)
                        self._tooltip(ax, bsc, [f'{crow["contrast"]}: p={p_val:.4f} ({label})'])
                        # kept so the clearance pass below can lift the whole stack
                        bracket_artists.setdefault((row_idx, col_idx), []).append(
                            (_bl, _bt, bsc))
                        bracket_y += bracket_step * 1.4
                    bracket_y_max = max(bracket_y_max, bracket_y)
                # expand the shared y-axis once to fit the tallest panel's stack
                # (headroom so the topmost bracket label isn't jammed at the frame)
                if np.isfinite(bracket_y_max):
                    ref_ax.set_ylim(top=_yi(bracket_y_max + bracket_step * 0.6))

                # --- Clearance pass ---
                # Only now are the y-limits final, and only now is the gap between
                # a stack and the content beneath it the gap the reader will see:
                # the layout above spaces brackets by 7 % of the y-range as it stood
                # BEFORE the stack expanded the axis, so on a tall stack that gap
                # comes out a few pixels rather than the intended few points. Lift
                # any panel that ended up tighter than _BRACKET_MIN_GAP_PT. Panels
                # that already clear the content keep their own spacing, so this
                # adds air only where it is missing (which is why the bar plots,
                # whose limits are pinned, come through unchanged). Lifting can
                # push the top label into the frame, so the axis is re-expanded and
                # the measurement repeated -- the residual shrinks by about the
                # ratio of label height to axis height each round.
                gap_px = _BRACKET_MIN_GAP_PT * fig.dpi / 72.0
                for _ in range(3):
                    lifted = False
                    for (row_idx, col_idx), items in bracket_artists.items():
                        ax = axes[row_idx][col_idx]
                        skip = {id(a) for group in items for a in group}
                        content = _panel_top(ax, skip)
                        if not np.isfinite(content):
                            continue
                        tick_bottoms = [float(np.nanmin(line.get_ydata()))
                                        for line, _, _ in items]
                        deficit = gap_px - (ax.transData.transform((0, min(tick_bottoms)))[1]
                                            - ax.transData.transform((0, content))[1])
                        if deficit <= 0.5:            # sub-pixel: leave it alone
                            continue
                        lifted = True

                        def _up(y, _ax=ax, _d=deficit):
                            """y shifted up by _d pixels, in data coordinates."""
                            py = _ax.transData.transform((0, y))[1] + _d
                            return float(_ax.transData.inverted().transform((0, py))[1])

                        for line, txt, dot in items:
                            line.set_ydata([_up(v) for v in line.get_ydata()])
                            txt.set_y(_up(txt.get_position()[1]))
                            off = np.asarray(dot.get_offsets(), dtype=float)
                            if off.size:
                                dot.set_offsets([[off[0, 0], _up(off[0, 1])]])
                    if not lifted:
                        break
                    # re-expand for the raised stacks: the topmost bracket label
                    # must still sit inside the frame
                    top_needed = max((_text_top(axes[r][c], txt)
                                      for (r, c), items in bracket_artists.items()
                                      for _, txt, _ in items), default=-np.inf)
                    if np.isfinite(top_needed) and top_needed > ref_ax.get_ylim()[1]:
                        ref_ax.set_ylim(top=_yi(_yt(top_needed) + bracket_step * 0.2))

        # Place the suptitle a constant physical gap above the panels, matching the
        # diagnostics plot, independent of figure height. tight_layout reserves no
        # room for a suptitle, so on a tall faceted grid a fixed-fraction title would
        # collide with the top row; anchoring it just above the rendered top of the
        # panels (column titles included) keeps the same small gap at any height.
        fig.tight_layout()
        if _data_suptitle is not None:
            fig.canvas.draw()
            _inv = fig.transFigure.inverted()
            _top_y = max(ax.get_tightbbox(fig.canvas.get_renderer()).transformed(_inv).y1
                         for ax in fig.axes)
            _data_suptitle.set_verticalalignment('bottom')
            _data_suptitle.set_y(min(0.999, _top_y + 0.167 / fig_height))
            self._fit_suptitle_to_axes(_data_suptitle, fig)

        self._show_fig(fig)
        return fig

    # DHARMa holds an n_obs x n_sim matrix of simulated responses. 20 million
    # cells is about 160 MB as doubles, which is the most worth spending on a
    # diagnostic panel; past that the simulation count gives way.
    _SIM_CELL_BUDGET = 20_000_000

    def _diagnostic_sims(self):
        """Number of simulated datasets for the DHARMa quantile residuals.

        An explicit options.diagnostic_sims wins. 'auto' asks for 2 x n_obs,
        the resolution needed to express the most extreme order statistic of an
        n_obs sample (tail probability ~ 1/(2 n_obs)) rather than collapsing it
        onto the grid's last rung, bounded to [1000, 5000] so small fits are not
        under-resolved and large ones do not run away. The memory budget then
        caps the product, but never below DHARMa's own default of 250: a very
        large fit degrades to the old behaviour instead of exhausting memory.
        """
        raw = getattr(self.options, 'diagnostic_sims', 'auto')
        if not (raw is None or (isinstance(raw, str) and raw.strip().lower() in ('auto', ''))):
            try:
                return max(2, int(raw))
            except (TypeError, ValueError):
                warnings.warn(
                    f"options.diagnostic_sims={raw!r} is not an integer or 'auto'; "
                    "using 'auto'.", stacklevel=2)
        n_obs = int(self.n_obs_fit or 0)
        if n_obs <= 0:
            return 1000
        target = int(min(5000, max(1000, 2 * n_obs)))
        mem_cap = max(250, self._SIM_CELL_BUDGET // n_obs)
        return int(min(target, mem_cap))

    # Fewer observations than this and the tertiles are too small to say
    # anything: three points a side is noise, not a trend.
    _SPREAD_RATIO_MIN_N = 30

    def _spread_ratio(self, fitted, resid):
        """How much wider the residuals are at high fitted values than at low.

        Mean |residual| in the top third of fitted values over the same in the
        bottom third. A constant-variance model sits near 1; the fan that gives
        heteroscedasticity away on a residuals-vs-fitted plot is this number
        rising above it.

        Descriptive, not a test. There is no null distribution behind it and no
        p-value: it puts a number on what the eye is already doing with the
        panel, so two models can be compared without flipping between figures.
        A formal check would be a Breusch-Pagan or White test, neither of which
        transfers cleanly to a mixed model.

        It is computed on whichever residuals the panel draws, which makes it
        comparable between fits of the same family and NOT between families.
        For a gaussian fit those are the response residuals, so the ratio is
        the raw fan. For a GLMM they are deviance or Pearson residuals, already
        divided by the standard deviation the model assumes, so the ratio is
        the fan *left over* after the variance function has done its work --
        which is what tells you whether the family is adequate, but is a
        different quantity. A tweedie fit near 1 has accounted for its
        heteroscedasticity; it does not mean the raw data were homoscedastic.

        Returns None when there are too few observations, when the fitted
        values barely vary (the tertiles would not separate), or when the lower
        third has essentially no spread to divide by.
        """
        fitted = np.asarray(fitted, dtype=float)
        resid = np.asarray(resid, dtype=float)
        ok = np.isfinite(fitted) & np.isfinite(resid)
        fitted, resid = fitted[ok], resid[ok]
        if fitted.size < self._SPREAD_RATIO_MIN_N:
            return None

        lo_cut, hi_cut = np.quantile(fitted, [1.0 / 3.0, 2.0 / 3.0])
        if not np.isfinite(lo_cut) or not np.isfinite(hi_cut) or hi_cut <= lo_cut:
            return None

        low = np.abs(resid[fitted <= lo_cut])
        high = np.abs(resid[fitted >= hi_cut])
        if low.size == 0 or high.size == 0:
            return None
        denom = float(np.mean(low))
        if not np.isfinite(denom) or denom <= 0:
            return None
        ratio = float(np.mean(high)) / denom
        return ratio if np.isfinite(ratio) else None

    def _diagnostic_residuals(self, r_obj):
        """Residuals for the diagnostic panels: (values, label, capped_mask).

        Prefer DHARMa simulation-based quantile residuals transformed to the
        normal scale: under a correctly specified model these are ~N(0, 1) for
        *any* family (gaussian, gamma, binomial, Poisson, ...), so the histogram
        Normal overlay and the Q-Q-vs-normal plot become honest checks. Fall back
        to deviance residuals (better-behaved than Pearson for GLMs) if DHARMa is
        unavailable or the simulation fails, and to Pearson only as a last resort.

        ``capped_mask`` flags the capped residuals — observations more extreme
        than every simulated dataset, whose scaled residual is 0 or 1 and which
        DHARMa therefore parks at z = +/-7. It is all-False for the
        deviance/Pearson fallbacks (no capping). The capped observations are
        never drawn; Summary.txt reports how many there were.
        """
        # Cleared up front so a multi-y run cannot carry a previous variable's
        # simulation count into a fallback that never simulated anything.
        self._resid_nsim = None
        self._resid_skip_reason = self._dharma_skip_reason()
        try:
            if self._resid_skip_reason is None and \
                    int(ro.r('as.integer(requireNamespace("DHARMa", quietly=TRUE))')[0]) == 1:
                ro.r('suppressMessages(library(DHARMa))')
                ro.globalenv['._kbstat_rmodel'] = r_obj
                n_sim = self._diagnostic_sims()
                if isinstance(self.model, Clmm):
                    # DHARMa cannot simulate from clm/clmm; it is handed draws
                    # from the fitted category probabilities instead (random
                    # effects at their conditional modes, as DHARMa does for
                    # glmmTMB by default). integerResponse randomises within
                    # a category, which is what makes discrete data give
                    # uniform residuals under a correct model.
                    m = self.model
                    ro.globalenv['._kbstat_ordsim'] = ro.r('matrix')(
                        ro.FloatVector(m.simulate(n_sim).ravel(order='F')),
                        nrow=len(m.fits))
                    ro.globalenv['._kbstat_ordobs'] = ro.FloatVector(m.fits + m.residuals)
                    ro.globalenv['._kbstat_ordfit'] = ro.FloatVector(m.fits)
                    dharma = ('{ set.seed(42); DHARMa::createDHARMa(simulatedResponse = '
                              '._kbstat_ordsim, observedResponse = ._kbstat_ordobs, '
                              'fittedPredictedResponse = ._kbstat_ordfit, '
                              'integerResponse = TRUE) }')
                else:
                    dharma = (f'DHARMa::simulateResiduals(._kbstat_rmodel, n = {n_sim}, '
                              'plot = FALSE, seed = 42)')
                ro.r(f'''
                ._kbstat_dharma <- {dharma}
                ._kbstat_sc  <- ._kbstat_dharma$scaledResiduals
                ._kbstat_cap <- ._kbstat_sc <= 0 | ._kbstat_sc >= 1
                # Randomised (Dunn-Smyth) quantile residuals. The scaled residual
                # is an ECDF position, so it can only be k/n_sim and a plain qnorm
                # snaps every observation onto one of n_sim rungs -- which draws
                # horizontal rows at the ends of the Q-Q, where consecutive rungs
                # are far apart in z. Under the null an observation lying between
                # simulation order statistics k and k+1 has a true quantile
                # uniform on (k/n, (k+1)/n), so drawing from that interval is the
                # exact value and the rung edge is the approximation: the
                # randomised residual is exactly U(0,1), hence exactly N(0,1),
                # under a correct model. Seeded so figures reproduce.
                set.seed(42)
                ._kbstat_u <- ._kbstat_sc + stats::runif(length(._kbstat_sc), 0, 1/{n_sim})
                ._kbstat_u <- pmin(pmax(._kbstat_u, 1e-12), 1 - 1e-12)
                ._kbstat_qres <- stats::qnorm(._kbstat_u)
                # Outside the simulated envelope the quantile is undefined, not
                # merely coarse, so those keep DHARMa's +/-7 placeholder and are
                # never drawn, and Summary.txt records the count.
                ._kbstat_qres[._kbstat_sc <= 0] <- -7
                ._kbstat_qres[._kbstat_sc >= 1] <- 7
                ''')
                res = np.asarray(ro.r('._kbstat_qres'), dtype=float)
                if res.size and np.isfinite(res).any():
                    self._resid_nsim = n_sim
                    cap = np.asarray(ro.r('._kbstat_cap'), dtype=bool)
                    if cap.shape != res.shape:
                        cap = np.zeros(res.shape, dtype=bool)
                    return res, 'DHARMa quantile residuals', cap
        except Exception:
            pass
        # Same caveat as the structure panels: a family without deviance
        # residuals answers with NA rather than an error, so check the values.
        for kind, label in (('deviance', 'deviance residuals'),
                            ('pearson', 'Pearson residuals')):
            try:
                r = np.asarray(_quiet_residuals(r_obj, kind), dtype=float)
            except Exception:
                continue
            if np.isfinite(r).any():
                return r, label, np.zeros(r.shape, dtype=bool)
        r = np.asarray(self.model.residuals, dtype=float)
        return r, 'model residuals', np.zeros(r.shape, dtype=bool)

    def plot_diagnostics(self):
        """Generate a grid of 6 diagnostic plots for the model."""
        self._apply_font()
        if self.model is None:
            raise RuntimeError ("You must fit the model before plotting diagnostics.")

        r_obj = getattr(self.model, 'r_model', getattr(self.model, 'model_obj', None))

        if r_obj is not None:
            self.model.residuals, self._resid_label, self._resid_capped = \
                self._diagnostic_residuals(r_obj)
        else:
            raise RuntimeError("Unable to find R model, rerun the fit")

        # Structural panels (residuals-vs-fitted, lagged, scale-location) use
        # deviance residuals rather than the DHARMa quantile residuals: deviance
        # residuals have no ±Inf boundary capping (so no edge-line artifacts in the
        # scatter panels) and are the right residual for checking structure,
        # autocorrelation, and homoscedasticity. The distribution panels (histogram,
        # Q-Q) keep the DHARMa quantile residuals for an honest normality check.
        # Tried in order, because a family may simply not define the first.
        # glmmTMB has no deviance residuals for tweedie and answers with a
        # vector of NA and a message rather than an error, so the failure has to
        # be read off the values: an except clause never fires, and the panels
        # were left with nothing to draw.
        struct_resid, self._struct_resid_label = None, None
        for kind, label in (('deviance', 'deviance residuals'),
                            ('pearson', 'Pearson residuals')):
            try:
                cand = np.asarray(_quiet_residuals(r_obj, kind), dtype=float)
            except Exception:
                continue
            if np.isfinite(cand).any():
                struct_resid, self._struct_resid_label = cand, label
                break
        if struct_resid is None:
            struct_resid = np.asarray(self.model.residuals, dtype=float)
            self._struct_resid_label = self._resid_label

        if r_obj is None:
            raise RuntimeError("Unable to find R model, rerun the fit")
        if not isinstance(self.model, Clmm):
            # clm/clmm's fitted() is the probability of the observed category;
            # the wrapper's fits are the expected category, on the scale of y.
            self.model.fits = np.array(ro.r('fitted')(r_obj))

        # Create a 2x3 grid of subplots. Keep the window within a typical laptop
        # screen: 12 x 7.5 in is ~1200 x 750 px at the default 100 dpi.
        fig, axes = plt.subplots(nrows=2, ncols=3, figsize=(12, 7.5))
        axes = axes.flatten()

        # Page title mirrors the data-plot title, prefixed with "Diagnostics of".
        # title='none' only suppresses the *data-plot* title (see options.title);
        # the diagnostics page is an internal QC figure and always keeps its
        # identifying "Diagnostics of <DV>" label, so 'none' is treated like the
        # falsy default here rather than printed literally.
        _diag_y = self._disp(self.options.y)
        _title_prefix = self.options.title if str(self.options.title).strip().lower() != 'none' else ''
        diag_title = (f'Diagnostics of {_title_prefix} ({_diag_y})'
                      if _title_prefix else f'Diagnostics of {_diag_y}')
        _diag_suptitle = self._add_suptitle(fig, diag_title)

        n_diag = len(self.model.residuals)
        s_diag = (5 * 1.2) ** 2  # fixed dot size for all diagnostic plots

        # Build per-observation group label for hover tooltips.
        # active_data must hold exactly the rows the model was fit on, in fit
        # order: non-outlier *complete cases* over the formula variables. R drops
        # any row with NA in a model variable, so self.model.fits/residuals have
        # length = complete cases; without dropping NaNs here too, active_data and
        # y_actual desync from them and the diagnostic plots raise a length error.
        fit_rows = self.data[~self.data['is_outlier']] \
            if 'is_outlier' in self.data.columns else self.data
        _model_vars = []
        for _grp in (self.options.y, self.options.x, self.options.covariate,
                     self.options.slope, self._id_vars(), self._offset_vars()):
            if isinstance(_grp, list):
                _model_vars.extend(_grp)
            elif _grp:
                _model_vars.append(_grp)
        _model_vars = [v for v in dict.fromkeys(_model_vars) if v in fit_rows.columns]
        active_data = fit_rows.dropna(subset=_model_vars).reset_index(drop=True)
        x_vars = [v for v in (self.options.x if isinstance(self.options.x, list) else [self.options.x])
                  if v in active_data.columns]
        def _group_label(i):
            parts = [f'obs {i}']
            for v in x_vars:
                parts.append(f'{self._disp(v)}={active_data.at[i, v]}')
            return ', '.join(parts)

        # ---------------------------------------------------------
        # Plot 1: Histogram of Residuals with a Normal reference curve
        # ---------------------------------------------------------
        # Overlay N(mean, sd) of the residuals (not a KDE, which would merely
        # trace the bars) so departures from normality — skew, heavy tails — show
        # as gaps between the histogram and the dashed reference curve.
        #
        # Capped residuals (observations off the whole simulated range) are never
        # drawn: z = +/-7 is a placeholder for an undefined value, so a point there
        # would be an invention, and it would squeeze the whole panel into a third
        # of its axis besides. Summary.txt records how many there were.
        resid_all = np.asarray(self.model.residuals, dtype=float)
        capped_all = np.asarray(
            getattr(self, '_resid_capped', np.zeros(resid_all.shape, dtype=bool)),
            dtype=bool)
        finite = np.isfinite(resid_all)
        resid = resid_all[finite]
        capped = (capped_all[finite] if capped_all.shape == resid_all.shape
                  else np.zeros(resid.shape, dtype=bool))
        # The capped residuals are dropped here and reported in Summary.txt
        # instead. The panels used to carry the count, twice, but it does not
        # earn the space: it barely separates a sound model from a broken one
        # (9x the null rate for the model actually used against 20x for the
        # wrong family), it moves with the simulation count and with which rows
        # are in the frame, and the Q-Q beside it already shows tail misfit far
        # more sharply. What remains is bookkeeping -- that some observations are
        # missing from these two panels -- which belongs in the text.
        main = resid[~capped]

        sns.histplot(main, stat='density', ax=axes[0])
        ref = main
        if ref.size:
            mu, sd = float(np.mean(ref)), float(np.std(ref, ddof=1))
            if sd > 0:
                xs = np.linspace(float(ref.min()), float(ref.max()), 200)
                axes[0].plot(xs, stats.norm.pdf(xs, mu, sd), color='red', linestyle='--')
        axes[0].set_title("Histogram of Residuals")
        axes[0].set_xlabel("Residuals", labelpad=4)
        axes[0].set_ylabel("Density", labelpad=4)

        # ---------------------------------------------------------
        # Plot 2: Normal Q-Q Plot
        # ---------------------------------------------------------
        # Capped residuals are omitted here for the same reason as in the
        # histogram. seaborn_color = the muted blue used for the bulk of points.
        seaborn_color = sns.color_palette()[0]
        stats.probplot(main, dist="norm", plot=axes[1])
        axes[1].get_lines()[0].set(color=seaborn_color, markerfacecolor=seaborn_color,
                                   markeredgecolor='none')
        axes[1].get_lines()[1].set(color='red', linestyle='--')
        axes[1].set_title("Normal Q-Q Plot")
        axes[1].set_xlabel("Theoretical quantiles", labelpad=4)
        axes[1].set_ylabel("Ordered Values", labelpad=4)

        # ---------------------------------------------------------
        # Plot 3: Residuals vs Fitted
        # ---------------------------------------------------------
        sns.scatterplot(x=self.model.fits, y=struct_resid, ax=axes[2], s=s_diag)
        axes[2].axhline(0, color='red', linestyle='--')
        axes[2].set_title("Residuals vs Fitted")
        axes[2].set_xlabel("Fitted Values", labelpad=4)
        # The residuals actually drawn: a family without deviance residuals
        # (betabinomial, tweedie) falls back to Pearson above, and the axis
        # said "Deviance residuals" regardless.
        axes[2].set_ylabel((self._struct_resid_label or 'residuals').capitalize(), labelpad=4)
        # Put a number on the fan the panel is there to show, so two fits can be
        # compared without flipping between figures. Descriptive only -- see
        # _spread_ratio -- so it is stated as a ratio and never starred.
        self._spread_ratio_value = self._spread_ratio(self.model.fits, struct_resid)
        if self._spread_ratio_value is not None:
            axes[2].annotate(
                f'spread ratio {self._spread_ratio_value:.2f}',
                xy=(0.02, 0.97), xycoords='axes fraction',
                ha='left', va='top', fontsize='x-small',
                bbox=dict(boxstyle='round,pad=0.25', facecolor='white',
                          edgecolor='0.7', alpha=0.85))
        self._tooltip(axes[2], axes[2].collections[-1],
                      [f'{_group_label(i)}, fitted={self.model.fits[i]:.3f}, resid={struct_resid[i]:.3f}'
                       for i in range(n_diag)])

        # ---------------------------------------------------------
        # Plot 4: Lagged Residuals
        # ---------------------------------------------------------
        sns.scatterplot(x=struct_resid[:-1], y=struct_resid[1:], ax=axes[3], s=s_diag)
        axes[3].set_title("Lagged Residuals")
        axes[3].set_xlabel("Residual (i)", labelpad=4)
        axes[3].set_ylabel("Residual (i+1)", labelpad=4)
        self._tooltip(axes[3], axes[3].collections[-1],
                      [f'{_group_label(i)}, r(i)={struct_resid[i]:.3f}, r(i+1)={struct_resid[i+1]:.3f}'
                       for i in range(n_diag - 1)])

        # ---------------------------------------------------------
        # Plot 5: Fitted vs Response
        # ---------------------------------------------------------
        # Same fit-row frame as active_data, so length/order match self.model.fits.
        y_actual = active_data[self.options.y]

        sns.scatterplot(x=y_actual, y=self.model.fits, ax=axes[4], s=s_diag)

        min_val = min(self.model.fits.min(), y_actual.min())
        max_val = max(self.model.fits.max(), y_actual.max())
        axes[4].plot([min_val, max_val], [min_val, max_val], color='red', linestyle='--')

        axes[4].set_title("Fitted vs Response")
        axes[4].set_xlabel("Actual Raw Data", labelpad=4)
        axes[4].set_ylabel("Fitted Values", labelpad=4)
        self._tooltip(axes[4], axes[4].collections[-1],
                      [f'{_group_label(i)}, actual={float(y_actual.iloc[i]):.3f}, fitted={self.model.fits[i]:.3f}'
                       for i in range(n_diag)])

        # ---------------------------------------------------------
        # Plot 6: Random-effects Q-Q (if random effects present) else Scale-Location
        # ---------------------------------------------------------
        # When the model has a random effect (any LMM or GLMM), show a normal
        # Q-Q of the per-group random intercepts (conditional modes / BLUPs),
        # which checks the mixed-model assumption that the random effects are
        # normally distributed. When there is no random effect to plot (a plain
        # linear model), fall back to a Scale-Location plot so the panel is never
        # empty. Both apply regardless of family.
        re_vals = None
        grp = (self._id_vars() or [None])[0]
        if r_obj is not None and grp:
            try:
                # ranef() dispatches for both glmmTMB (nested under $cond) and
                # lme4 merMod / lmerModLmerTest (keyed by grouping factor).
                _re_extract = ro.r('''
                function(m, grp) {
                    r <- ranef(m)
                    if (!is.null(r$cond)) r <- r$cond
                    as.numeric(r[[grp]][["(Intercept)"]])
                }
                ''')
                re_vals = np.asarray(_re_extract(r_obj, grp), dtype=float)
            except Exception:
                re_vals = None

        if re_vals is not None and len(re_vals) >= 3 and np.ptp(re_vals) > 0:
            # Random-effects Q-Q plot
            stats.probplot(re_vals, dist="norm", plot=axes[5])
            axes[5].set_title("Random Effects Q-Q Plot")
            seaborn_color = sns.color_palette()[0]
            axes[5].get_lines()[0].set(color=seaborn_color, markerfacecolor=seaborn_color,
                                       markeredgecolor='none')
            axes[5].get_lines()[1].set(color='red', linestyle='--')
            axes[5].set_xlabel(axes[5].get_xlabel(), labelpad=4)
            axes[5].set_ylabel(f'Random intercept ({self._disp(grp)})', labelpad=4)
        else:
            # Scale-Location fallback (no random effect): sqrt(|residual|) vs
            # fitted. A flat trend confirms homoscedasticity.
            fitted = np.asarray(self.model.fits, dtype=float)
            sqrt_abs = np.sqrt(np.abs(struct_resid))
            sns.scatterplot(x=fitted, y=sqrt_abs, ax=axes[5], s=s_diag)
            order = np.argsort(fitted)
            # An intercept-only LM has one fitted value for every row: there is
            # no trend to draw, and fitting one only warns ("poorly conditioned").
            flat = np.ptp(fitted) <= 1e-12 * max(1.0, np.abs(fitted).max())
            if not flat:
                try:  # lowess trend if available, else a linear fit
                    from statsmodels.nonparametric.smoothers_lowess import lowess
                    sm = lowess(sqrt_abs, fitted, frac=0.67, return_sorted=True)
                    axes[5].plot(sm[:, 0], sm[:, 1], color='red', linestyle='--', linewidth=1.2)
                except Exception:
                    if len(fitted) > 2:
                        coef = np.polyfit(fitted, sqrt_abs, 1)
                        axes[5].plot(fitted[order], np.polyval(coef, fitted[order]),
                                     color='red', linestyle='--', linewidth=1.2)
            axes[5].set_title("Scale-Location")
            axes[5].set_xlabel("Fitted Values", labelpad=4)
            axes[5].set_ylabel(r"$\sqrt{|\mathrm{Residuals}|}$", labelpad=4)
            self._tooltip(axes[5], axes[5].collections[-1],
                          [f'{_group_label(i)}, fitted={fitted[i]:.3f}, '
                           f'sqrt|resid|={sqrt_abs[i]:.3f}' for i in range(n_diag)])

        # Footer: the formula on its own line, everything else under it. One
        # line could not hold both -- a formula with a few covariates already
        # filled it, and anything appended ran off the figure. The residual
        # types are in the README, STATISTICAL_NOTES and Summary.txt, so they
        # are left out to keep this short.
        formula_line = f'Formula: {self._build_formula()}'
        parts = []
        # Note the RE structure only when it departs from the plain correlated
        # default (diagonal, auto-selected, or a flagged singular fit); the plain
        # case is already evident from the formula.
        re_note = self._re_structure_note(short=True)
        if re_note and (not self._effective_slope_correlated() or self._slope_re_singular):
            parts.append(f'RE: {re_note}')
        if self.AIC is not None:
            parts += [f'AIC = {self.AIC:.3f}', f'BIC = {self.BIC:.3f}', f'logLik = {self.logLik:.3f}']
        # Collinearity belongs on the page you check the model on, but it is not
        # a residual diagnostic and does not deserve a panel: named here when it
        # is bad enough to change how a term is read, silent otherwise.
        _flag = self._vif_flagged()
        if _flag is not None:
            _w = _flag.iloc[0]
            parts.append(f'VIF: {len(_flag)} term(s) >= {_VIF_FLAG:g}, worst '
                         f'{self._disp(_w["variable"])} = {_w["VIF"]:.1f}')
        lines_ = [formula_line] + ([' | '.join(parts)] if parts else [])
        footer = '\n'.join(_wrap_footer(l, fig) for l in lines_)
        n_lines = footer.count('\n') + 1
        band = 0.045 + 0.022 * n_lines          # grows with the wrapped height
        fig.subplots_adjust(bottom=band)
        fig.text(0.5, 0.012, footer, ha='center', va='bottom', fontsize=10,
                 fontstyle='italic', color='0.3', linespacing=1.4)

        # Reserve the bottom band for the footer; let the top auto-fit (as the
        # data plot does) so the suptitle sits close to the panels rather than
        # leaving a large fixed gap.
        plt.tight_layout(rect=[0, band, 1, 1.0])
        # Align y-labels within each column. (The previous fixed offset of -0.18
        # axes-units pushed the middle/right columns' labels into the panel to
        # their left; align_ylabels keeps each label just outside its own panel.)
        fig.align_ylabels(axes)
        self._fit_suptitle_to_axes(_diag_suptitle, fig)

        self.fig_diagnostics = fig
        self._show_fig(fig)

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------
    #

    def _save_interactive(self, fig, path, scale=0.6):
        """Save a matplotlib figure as interactive HTML with hover tooltips via mpld3."""
        try:
            import mpld3
            orig_size = fig.get_size_inches()
            orig_dpi = fig.get_dpi()
            orig_params = dict(fig.subplotpars.__dict__)
            fig.set_size_inches(orig_size * scale)
            # mpld3 bakes (inches * fig.dpi) into the HTML pixel size, while fonts
            # stay fixed in points. Pin the dpi so the HTML looks the same whatever
            # produced it — otherwise an interactive GUI backend on a Retina display
            # reports dpi 200 (vs 100 for the notebook inline backend), doubling the
            # figure and the markers relative to the text.
            fig.set_dpi(100)
            fig.tight_layout()
            try:
                # mpld3's exporter cannot represent matplotlib blended transforms
                # (seaborn's violins use them) and warns once per artist. The HTML
                # still renders; only its zoom behaviour is approximate. Silence the
                # known, unactionable warning so it doesn't flood the console.
                with warnings.catch_warnings():
                    warnings.filterwarnings(
                        'ignore', message='Blended transforms not yet supported')
                    mpld3.save_html(fig, path)
                print(f'Saved interactive HTML to {path}')
            finally:
                fig.set_size_inches(orig_size)
                fig.set_dpi(orig_dpi)
                fig.subplots_adjust(**{k: v for k, v in orig_params.items()
                                       if k in ('left', 'right', 'top', 'bottom', 'wspace', 'hspace')})
        except Exception as e:
            print(f'Warning: interactive HTML export failed ({e})')

    @staticmethod
    def _tooltip(ax, collection, labels):
        """Attach an mpld3 PointLabelTooltip to a scatter PathCollection."""
        try:
            import mpld3
            from mpld3 import plugins
            plugins.connect(ax.get_figure(), plugins.PointLabelTooltip(collection, labels=labels))
        except Exception:
            pass

    def _calculate_z_score(self, data):
        # We add 1e-9 to prevent Divide By Zero crashes if a group's std is 0
        return np.abs((data - data.mean()) / (data.std() + 1e-9))

    def _build_transform(self):
        """Parse options.y_transform and build forward/inverse functions.

        The transform string uses 'y' as the placeholder for the dependent
        variable, e.g. 'log(y)', 'sqrt(y)', 'y**2'. Sympy is used to derive
        the analytical inverse; if inversion fails a RuntimeError is raised.
        """
        expr_str = self.options.y_transform.strip()
        if not expr_str:
            return
        # '^' means exponentiation in R, in sympy's default parser and in
        # ordinary mathematical writing; in Python it is bitwise XOR. Left
        # alone, 'y^0.4' reached numpy and failed with "ufunc 'bitwise_xor' not
        # supported", which names neither the option nor the cause.
        if '^' in expr_str:
            expr_str = expr_str.replace('^', '**')

        import sympy as sp

        y_sym  = sp.Symbol('y',  positive=True)
        yi_sym = sp.Symbol('yi', positive=True)

        try:
            fwd_expr = sp.sympify(expr_str, locals={'y': y_sym})
        except Exception as e:
            raise ValueError(f'Could not parse y_transform expression "{expr_str}": {e}')

        # Forward function via numpy eval
        np_ns = {k: getattr(np, k) for k in dir(np) if not k.startswith('_')}
        def _forward(arr, _expr=expr_str, _ns=np_ns):
            y = np.asarray(arr, dtype=float)
            return eval(_expr, {**_ns, 'y': y})
        self._transform_fn = _forward

        # Inverse via sympy: solve fwd_expr = yi for y
        try:
            solutions = sp.solve(fwd_expr - yi_sym, y_sym)
            if not solutions:
                raise ValueError('No solution found')
            inv_expr = solutions[0]
            inv_fn   = sp.lambdify(yi_sym, inv_expr, modules='numpy')
            self._inverse_fn = lambda arr: inv_fn(np.asarray(arr, dtype=float))
            print(f'Transform : {expr_str}')
            print(f'Inverse   : {sp.pretty(inv_expr, use_unicode=False)}')
        except Exception as e:
            raise RuntimeError(
                f'Could not derive analytical inverse of "{expr_str}": {e}. '
                'Specify the inverse manually or choose a simpler transform.'
            )

    @staticmethod
    def _read_table(path):
        """One data file (or URL) as a DataFrame."""
        source, is_csv = (_fetch_url(path) if _is_url(path)
                          else (path, path.lower().endswith('.csv')))
        if is_csv:
            df = pd.read_csv(source, sep=None, engine='python', encoding_errors='replace')
            df.columns = df.columns.str.lstrip('﻿')
            return df
        return pd.read_excel(source)

    def _input_files(self):
        """The files options.in_file names, and whether it names several.

        A part may be a file, a URL, a folder (its .csv/.xlsx/.xls files, not
        those in subfolders) or a glob pattern ('**' descends). Hidden files and
        Excel's lock files (~$name.xlsx, present while the file is open) are
        skipped in folders and patterns. Matches are sorted naturally
        (s2 before s10), so the row order, and with it every first-appearance
        level order, is the same on every machine. A file named twice is read
        once. Returns (paths, multi): multi is True for anything but a single
        plain path, so a folder that happens to hold one file still gets the
        'file' column a script may rely on.
        """
        import glob
        spec = self.options.in_file
        parts = ([str(p).strip() for p in spec] if isinstance(spec, (list, tuple))
                 else [p.strip() for p in str(spec or '').split(';')])
        parts = [p for p in parts if p]
        if not parts:
            raise ValueError('options.in_file is required')

        def natural(path):
            return [int(t) if t.isdigit() else t.lower()
                    for t in re.split(r'(\d+)', path)]

        def wanted(path):
            name = os.path.basename(path)
            return (os.path.isfile(path) and not name.startswith(('.', '~$'))
                    and os.path.splitext(name)[1].lower() in _DATA_EXTENSIONS)

        multi = len(parts) > 1 or isinstance(spec, (list, tuple))
        paths = []
        for part in parts:
            if _is_url(part):
                paths.append(part)
            elif os.path.isdir(part):
                multi = True
                found = sorted((os.path.join(part, f) for f in os.listdir(part)
                                if wanted(os.path.join(part, f))), key=natural)
                if not found:
                    raise ValueError(
                        f"options.in_file: the folder {part!r} holds no data file "
                        f"({', '.join(_DATA_EXTENSIONS)}).")
                paths += found
            elif glob.has_magic(part):
                multi = True
                found = sorted((f for f in glob.glob(part, recursive=True) if wanted(f)),
                               key=natural)
                if not found:
                    raise ValueError(
                        f"options.in_file: no data file matches {part!r}.")
                paths += found
            else:
                paths.append(part)
        return list(dict.fromkeys(paths)), multi

    @staticmethod
    def _file_labels(paths):
        """The value of the 'file' column for each path: the file name without
        its extension, or, where two names agree (a/s1.csv, b/s1.csv), the path
        below the folders they share."""
        def stem(p):
            name = p.rstrip('/').rsplit('/', 1)[-1].split('?')[0] if _is_url(p) \
                else os.path.basename(p)
            return os.path.splitext(name)[0]
        labels = [stem(p) for p in paths]
        if len(set(labels)) < len(labels):
            local = [p for p in paths if not _is_url(p)]
            root = os.path.commonpath(local) if len(local) > 1 else ''
            labels = [os.path.splitext(os.path.relpath(p, root))[0].replace(os.sep, '/')
                      if root and not _is_url(p) else stem(p) for p in paths]
        seen = {}
        for i, l in enumerate(labels):
            seen[l] = seen.get(l, 0) + 1
            if seen[l] > 1:
                labels[i] = f'{l} ({seen[l]})'
        return labels

    @staticmethod
    def _parse_file_vars(template):
        """options.file_vars as (regex, names): each '{name}' becomes a group
        matching as little as possible, '{*}' or '{}' a part matched and
        dropped, the text between them must appear literally."""
        pieces = re.split(r'\{([^{}]*)\}', template)
        if '{' in pieces[-1] or '}' in ''.join(pieces[::2]):
            raise ValueError(f"options.file_vars: unbalanced braces in {template!r}.")
        names, rx = [], ''
        for i, piece in enumerate(pieces):
            if i % 2 == 0:
                rx += re.escape(piece)
                continue
            name = piece.strip()
            if name in ('', '*'):
                rx += '.+?'
                continue
            if name in names:
                raise ValueError(f"options.file_vars: {name!r} appears twice in {template!r}.")
            names.append(name)
            rx += '(.+?)'
        if not names:
            raise ValueError(
                f"options.file_vars: {template!r} names no column; put each one "
                "in braces, e.g. 'subject_{Subject}'.")
        return re.compile(rx), names

    @staticmethod
    def _file_name_tail(path, depth):
        """The last depth+1 parts of path, '/'-joined, without the extension:
        what a file_vars template with `depth` slashes is matched against."""
        if _is_url(path):
            parts = path.split('?')[0].rstrip('/').split('/')
        else:
            parts = os.path.normpath(os.path.abspath(path)).split(os.sep)
        tail = '/'.join(parts[-(depth + 1):])
        return os.path.splitext(tail)[0]

    def _file_vars_values(self, paths):
        """{column: [value per path]} from options.file_vars, or {}. Every
        name must match: a file that does not would get empty values and its
        rows would leave the fit without a word. A column whose values are
        all numbers becomes numeric, as it would in a data file."""
        template = str(getattr(self.options, 'file_vars', '') or '').strip()
        if not template:
            self._file_vars_names = []
            return {}
        rx, names = self._parse_file_vars(template)
        if _FILE_COL in names:
            raise ValueError(
                f"options.file_vars: {_FILE_COL!r} is the column of source files; "
                "choose another name.")
        depth = template.count('/')
        values, misses = {n: [] for n in names}, []
        for path in paths:
            tail = self._file_name_tail(path, depth)
            m = rx.fullmatch(tail)
            if m is None:
                misses.append(tail)
                continue
            for n, v in zip(names, m.groups()):
                values[n].append(v)
        if misses:
            shown = ', '.join(misses[:10]) + (f' (and {len(misses) - 10} more)'
                                              if len(misses) > 10 else '')
            raise ValueError(
                f"options.file_vars: {template!r} does not match the name of "
                f"{len(misses)} of {len(paths)} files: {shown}. Text outside "
                "the braces must appear literally; '{*}' skips a part.")
        for n in names:
            try:
                values[n] = list(pd.to_numeric(pd.Series(values[n])))
            except (ValueError, TypeError):
                pass
        self._file_vars_names = names
        return values

    @staticmethod
    def _insert_file_vars(df, file_vars, i, path):
        """Insert the file_vars columns for file number i into its table, after
        'file' if present, else first."""
        pos = 1 if _FILE_COL in df.columns else 0
        for n, vals in file_vars.items():
            if n in df.columns:
                raise ValueError(
                    f"options.file_vars: {path} already has a column {n!r}. "
                    "Name the placeholder differently.")
            df.insert(pos, n, vals[i])
            pos += 1

    def _load_data(self):
        """Read data from in_file into a DataFrame.

        Several files are stacked row by row, each row marked with its source
        in a column 'file' (see _input_files), since the file name is often
        the only record of the subject or session the rows belong to.
        """
        paths, multi = self._input_files()
        self._input_paths = paths
        file_vars = self._file_vars_values(paths)
        if not multi:
            self.data = self._read_table(paths[0])
            self._insert_file_vars(self.data, file_vars, 0, paths[0])
            self._input_file_rows = None
        else:
            labels = self._file_labels(paths)
            frames = []
            for i, (path, label) in enumerate(zip(paths, labels)):
                df = self._read_table(path)
                if _FILE_COL in df.columns:
                    raise ValueError(
                        f"options.in_file: {path} already has a column {_FILE_COL!r}, "
                        "which kbstatpy creates to name the source file of each row "
                        "when it reads several files. Rename that column.")
                df.insert(0, _FILE_COL, label)
                self._insert_file_vars(df, file_vars, i, path)
                frames.append(df)
            union = list(dict.fromkeys(c for df in frames for c in df.columns))
            gaps = [(label, [c for c in union if c not in df.columns])
                    for label, df in zip(labels, frames)]
            gaps = [(label, cols) for label, cols in gaps if cols]
            if gaps:
                # A missing column becomes NaN, and rows missing y or a factor
                # then leave the fit without a word, so the gap is named.
                shown = '; '.join(f"{label}: {', '.join(cols)}" for label, cols in gaps[:10])
                more = f' (and {len(gaps) - 10} more files)' if len(gaps) > 10 else ''
                warnings.warn(
                    f"options.in_file: not every file has every column, so the "
                    f"missing values are empty. Files without: {shown}{more}.",
                    stacklevel=2)
            self.data = pd.concat(frames, ignore_index=True, sort=False)[union]
            self._input_file_rows = [(label, len(df)) for label, df in zip(labels, frames)]
            if not getattr(self, '_input_files_reported', False):
                print(f"in_file: {len(paths)} files, {len(self.data)} rows, "
                      f"source in column {_FILE_COL!r}")
                self._input_files_reported = True
        if file_vars and not getattr(self, '_file_vars_reported', False):
            print(f"file_vars: {', '.join(file_vars)} taken from the file "
                  f"name{'s' if multi else ''} ({self.options.file_vars!r})")
            self._file_vars_reported = True

        # options.wide2long: first of all, so every later step (rename, split,
        # y_transform, constraints) refers to the columns of the long data.
        self._apply_wide2long()
        # options.curve with a range of wide columns: stacked the same way.
        self._apply_curve_wide()

        # options.split: this worker analyses one level's rows only. Filtered here,
        # before the raw copy for plotting, so model and plots see the same rows.
        split_level = getattr(self, '_split_level', None)
        if split_level is not None:
            col = self.options.split
            if col not in self.data.columns:
                raise ValueError(f"options.split = {col!r} is not a column of the data")
            self.data = self.data[self.data[col].astype(str) == split_level].reset_index(drop=True)

        # Apply y_transform: transform y for fitting, and keep the untransformed
        # values for plotting as a column of the same frame. A separate copy of
        # the frame, as this used to be, was taken here, before the rename, the
        # categorical cast and the constraints, and so plotted rows and levels
        # the model never saw.
        self._apply_y_shift()
        self._build_transform()
        if self._transform_fn is not None:
            y_col = self.options.y
            self.data[_Y_UNTRANSFORMED] = self.data[y_col].values
            self.data[y_col] = self._transform_fn(self.data[y_col].values)

    def _apply_y_shift(self):
        """Shift the outcome column by the constant of `(y + d) ~ ...`.

        Done here, after the split filter and before y_transform, so the
        shifted column is what the model, the plots, test_value and a transform
        all refer to: `(y - 40) ~ 1` with y_transform 'log(y)' fits log(y - 40).
        The data are read afresh on every run, so the shift cannot compound;
        the display label is guarded separately because it persists.
        """
        d = getattr(self.options, '_y_shift', None)
        if not d:
            return
        y_col = self.options.y
        if y_col not in self.data.columns:
            return
        if not pd.api.types.is_numeric_dtype(self.data[y_col]):
            raise ValueError(
                f"options.formula shifts {y_col} by {d:g}, but {y_col} is not "
                "numeric.")
        self.data[y_col] = self.data[y_col] + d
        suffix = f" {'-' if d < 0 else '+'} {abs(d):g}"
        shown = self._display_names.get(y_col, y_col)
        if not shown.endswith(suffix):
            self._display_names[y_col] = shown + suffix

    def _validate_options_vs_formula(self, formula: str):
        """Warn when explicit options fields disagree with an explicitly provided formula.

        Only runs when the user has set both options.formula and one or more of
        y / x / id / slope, since that combination is likely a mistake.
        """
        # Nothing to check if formula was built from the fields rather than set explicitly
        if not self.options.formula:
            return

        parsed = self._parse_formula(formula)
        problems = []

        # options.y is not checked against the formula's left-hand side: when
        # both are given, y wins and is substituted in (see _build_formula), so
        # a difference is the feature rather than a conflict. The formula passed
        # here has already had the substitution applied.
        # Compare grouping TERMS, not columns: 'subject/session' is one term over two
        # columns, and a formula with several random terms lists them comma-joined.
        formula_groups = [g.strip() for g in parsed['id'].split(',') if g.strip()]
        if self.options.id and set(formula_groups) != set(self._id_groups()):
            problems.append(
                f"  options.id='{self.options.id}' but formula has grouping variable '{parsed['id']}'"
            )
        if self.options.x:
            formula_x = set(parsed['x']) - set(self.options.covariate)
            options_x = set(self.options.x)
            extra   = options_x - formula_x
            missing = formula_x - options_x
            if extra:
                problems.append(f"  options.x contains {sorted(extra)} not found as fixed effects in formula")
            if missing:
                problems.append(f"  options.x is missing {sorted(missing)} that appear as fixed effects in formula")
        if self.options.slope:
            formula_slopes = set(parsed['slopes'])
            options_slopes = set(self.options.slope)
            extra   = options_slopes - formula_slopes
            missing = formula_slopes - options_slopes
            if extra:
                problems.append(f"  options.slope contains {sorted(extra)} not present as random slopes in formula")
            if missing:
                problems.append(f"  options.slope is missing {sorted(missing)} that appear as random slopes in formula")

        if problems:
            msg = "options fields are inconsistent with the explicit formula:\n" + "\n".join(problems)
            raise ValueError(msg)

    def _unidentifiable_re_message(self, n_obs, n_re, term, data):
        """Plain explanation of lme4's "number of observations <= number of
        random effects" refusal, naming what the data would need."""
        slopes = [v for v in (self.options.slope or []) if v]
        groups = self._id_groups()
        group = groups[0] if groups else 'id'
        msg = (f"The random part cannot be estimated with these data: the model "
               f"needs {n_re} random effects for ({term}) but there are only "
               f"{n_obs} observations, so they cannot be told apart from the "
               f"residual noise.")
        if slopes:
            s_txt = ', '.join(repr(v) for v in slopes)
            detail = ''
            try:
                cols = [group] + slopes
                if all(c in data.columns for c in cols) and \
                        int(data.groupby(cols).size().max()) == 1:
                    detail = (f" Here each {group!r} has only one value per level "
                              f"of {s_txt}.")
            except Exception:
                pass
            msg += (f" A random slope for {s_txt} (an own effect per {group!r}) "
                    f"needs several values per {group!r} and level of {s_txt}."
                    f"{detail} Remove options.slope, or use data with repeated "
                    f"measurements per {group!r} and condition (for example the "
                    f"single trials instead of their means).")
        return msg + f" (lme4: number of observations (={n_obs}) <= number of random effects (={n_re}))"

    def _validate_slopes(self):
        """Raise a clear error if any slope variable is not among the fixed-effect factors."""
        unknown = [s for s in self.options.slope if s not in self.options.x]
        if unknown:
            raise ValueError(
                f"Random slope variable(s) {unknown} not found in fixed-effect factors "
                f"{self.options.x}. Each slope must be one of the fixed-effect variables."
            )

    def _effective_slope_correlated(self) -> bool:
        """Resolve slope_correlated (True/False/'auto') to a concrete bool.

        Once a fit has run, returns the structure actually used (set in
        :meth:`fit`). Before that — and for the first attempt of an 'auto' run —
        both True and 'auto' build the correlated structure; only False builds
        the diagonal one.
        """
        if self._slope_by_active():
            return False                    # per-group slopes are diagonal terms
        if self._slope_correlated_effective is not None:
            return self._slope_correlated_effective
        mode = self.options.slope_correlated
        return True if mode == 'auto' else bool(mode)

    def _re_structure_note(self, short: bool = False):
        """Human-readable description of the random-slope covariance structure and
        any auto-fallback / singularity, or None when there is no random slope or
        an explicit formula is in force (the caller owns the structure there)."""
        if self.options.formula:
            return None
        if self._slope_by_active():
            return self._slope_by_note(short)
        if not self._parse_formula(self._build_formula())['slopes']:
            return None
        if self._effective_slope_correlated():
            if self._slope_re_singular:
                return ('correlated slopes (SINGULAR)' if short else
                        "correlated random slopes — SINGULAR fit; consider "
                        "slope_correlated='auto' or False")
            return 'correlated slopes' if short else 'correlated random slopes'
        if self._slope_re_autoflipped:
            return ('uncorrelated slopes (auto)' if short else
                    "uncorrelated (diagonal) random slopes — auto-selected after "
                    "the correlated structure was singular")
        return ('uncorrelated slopes' if short else
                'uncorrelated (diagonal) random slopes (slope_correlated=False)')

    def _id_groups(self):
        """``options.id`` split into random-effect grouping TERMS.

        One term per comma, each kept whole so lme4's nesting operators survive:
        'subject, session' -> ['subject', 'session'] (crossed, one intercept
        each), 'subject/trial' -> ['subject/trial'] (one term that lme4 expands
        to subject + subject:trial).
        """
        raw = str(self.options.id or '').strip()
        if not raw:
            return []
        return [g.strip() for g in raw.split(',') if g.strip()]

    def _id_vars(self):
        """The data COLUMNS referenced by options.id, in order and deduplicated.

        Distinct from _id_groups: the grouping term 'subject/trial' is one term
        but two columns, and both have to survive the NaN drop and be cast to
        categorical or R sees a numeric replicate index as a covariate.
        """
        out = []
        for grp in self._id_groups():
            for v in re.split(r'[/:]', grp):
                v = v.strip()
                if v and v not in out:
                    out.append(v)
        return out

    def _check_id_groups(self):
        """Warn where a crossed reading of options.id is unlikely to be meant.

        Two shapes are worth catching, both silent disasters otherwise. A second
        grouping factor whose levels all recur inside every level of the first is
        an implicitly NESTED replicate index -- read as crossed it asserts that
        'repetition 1' means the same thing for every subject, and lme4 will fit
        that happily. And a crossed grouping factor with fewer than three levels
        has a variance component estimated from two numbers, which is not
        estimable in any useful sense.
        """
        groups = self._id_groups()
        if len(groups) < 2 or self.data is None:
            return
        plain = [g for g in groups if not re.search(r'[/:]', g)]
        outer = plain[0] if plain else None
        for g in plain[1:]:
            if g not in self.data.columns or outer not in self.data.columns:
                continue
            per_outer = self.data.groupby(outer, observed=True)[g].apply(
                lambda c: frozenset(c.dropna().unique()))
            n_lev = self.data[g].nunique(dropna=True)
            if len(per_outer) > 1 and len(set(per_outer)) == 1 and n_lev > 1:
                warnings.warn(
                    f"options.id='{self.options.id}' fits '{g}' as CROSSED with "
                    f"'{outer}', but every level of '{outer}' contains the same "
                    f"{n_lev} levels of '{g}' -- the shape of a replicate index "
                    f"nested inside '{outer}', not of a factor shared across it. "
                    f"Crossed, this pools '{g}' levels across all of '{outer}'. "
                    f"Write id='{outer}/{g}' for the nested reading, or leave "
                    f"'{g}' out of options.id altogether: a block term the data "
                    "do not support comes back as a zero variance component and "
                    "a singular fit, and the simpler model is then the right one.",
                    stacklevel=2)
            if n_lev < 3:
                warnings.warn(
                    f"options.id groups by '{g}', which has {n_lev} level(s): a "
                    "variance component estimated from that many groups is "
                    "unreliable. Consider a fixed effect instead.", stacklevel=2)

    # --- interaction structure -------------------------------------------------

    def _interaction_order_terms(self, factors, order):
        """All interaction terms among `factors` of order 2..order, canonically
        ordered (by order, then by the position of the factors in x)."""
        import itertools
        order = min(int(order), len(factors))
        return [tuple(c) for k in range(2, order + 1)
                for c in itertools.combinations(factors, k)]

    def _term_estimability(self, factors, terms):
        """How many of each term's degrees of freedom the DESIGN can support.

        Returns [(term, nominal_df, estimable_df), ...], each term judged on top
        of the ones already accepted before it.

        This reads the model matrix only -- which cells were observed -- and never
        the response, so it is not model selection: a term whose cells are missing
        cannot be estimated whatever the data say. Compare options.model_comparison,
        which does look at the likelihood and therefore reports rather than chooses.

        A term contributing 0 df is wholly unestimable. One contributing some but
        not all of its df is PARTIALLY estimable: R drops the redundant column and
        the remaining contrasts are real, so the term is kept -- dropping it would
        discard estimable information, which no necessity requires.
        """
        import rpy2.robjects.pandas2ri as p2ri
        from rpy2.robjects import default_converter
        from rpy2.robjects.conversion import localconverter

        d = self.data
        if 'is_outlier' in d.columns:
            d = d[~d['is_outlier']]
        cols = [c for c in dict.fromkeys(list(factors)) if c in d.columns]
        d = d.dropna(subset=cols)[cols]
        if d.empty or not terms:
            return [(t, 0, 0) for t in terms]

        ro.r(_R_TERM_RANKS)
        base = ' + '.join(factors)
        cands = [':'.join(t) for t in terms]
        with localconverter(default_converter + p2ri.converter):
            m = ro.r['kbstat_term_ranks'](d, base, ro.StrVector(cands))
        m = np.asarray(m, dtype=float).reshape(len(terms), 2)
        return [(t, int(m[i, 0]), int(m[i, 1])) for i, t in enumerate(terms)]

    def _empty_cells(self, term):
        """The level combinations of `term` the data never observe -- the reason a
        term is unestimable, and the only actionable part of saying so."""
        import itertools
        d = self.data
        if 'is_outlier' in d.columns:
            d = d[~d['is_outlier']]
        cols = [c for c in term if c in d.columns]
        if len(cols) != len(term):
            return []
        if not all(hasattr(d[c], 'cat') for c in cols):
            return []          # a covariate has no cells; listing its values would explode
        levels = [[str(v) for v in (d[c].cat.categories if hasattr(d[c], 'cat')
                                    else sorted(d[c].dropna().unique()))]
                  for c in cols]
        seen = {tuple(str(v) for v in row)
                for row in d[cols].dropna().itertuples(index=False)}
        return [c for c in itertools.product(*levels) if c not in seen]

    def _crossed_variables(self):
        """The variables options.interaction's structure keywords cross.

        'all' and an order cross the covariates with the factors: asked for
        explicitly, a covariate left additive was a silent surprise. 'auto', the
        default, crosses the factors only, so a nuisance covariate stays
        additive (the ANCOVA convention) unless an interaction is asked for.
        Generated terms such as z^2 stay additive under every keyword, as they
        are refused in an interaction written out.
        """
        crossed = list(self.options.x or [])
        if self.options.interaction != 'auto':
            generated = getattr(self.options, '_cov_terms', {}) or {}
            crossed += [c for c in (self.options.covariate or [])
                        if c not in generated and c not in crossed]
        return crossed

    def _resolve_interaction(self):
        """The interaction terms to fit, and what was dropped getting there.

        Returns (terms, dropped): terms a list of factor-name tuples, dropped a
        list of (term, empty_cells) for the wholly unestimable ones. (None, [])
        means options.interaction named its terms explicitly and the older path
        in _build_formula handles it.

        Cached per fit, because the rank computation needs R and the formula is
        rebuilt several times in a run.
        """
        cached = getattr(self, '_interaction_cache', None)
        if cached is not None:
            return cached
        ia = self.options.interaction
        mode = ia if isinstance(ia, str) and ia in ('auto', 'all') else None
        order = ia if isinstance(ia, int) and not isinstance(ia, bool) else None
        if mode is None and order is None:
            return None, []
        factors = self._crossed_variables()
        if len(factors) < 2:
            self._interaction_cache = ([], [])
            return self._interaction_cache
        wanted = self._interaction_order_terms(
            factors, len(factors) if mode else order)
        if self.data is None:
            return wanted, []          # not cached: the check still has to run

        graded = self._term_estimability(factors, wanted)
        keep, dropped = [], []
        for term, nominal, got in graded:
            if got == 0 and nominal > 0:
                dropped.append((term, self._empty_cells(term)))
            else:
                keep.append(term)
        if dropped and mode != 'auto':
            names = ', '.join(':'.join(t) for t, _ in dropped)
            detail = '; '.join(
                "{} has no observations for {}{}".format(
                    ':'.join(t), ', '.join('/'.join(c) for c in cells[:4]),
                    ' ...' if len(cells) > 4 else '')
                for t, cells in dropped if cells)
            raise ValueError(
                "The requested interaction structure is not estimable: {} cannot "
                "be estimated because the design has empty cells. {}. Use "
                "interaction='auto' to fit the estimable terms and have the "
                "dropped ones reported, or name the terms you want explicitly."
                .format(names, detail))
        self._interaction_cache = (keep, dropped)
        return self._interaction_cache

    def _scale_covariates(self):
        """Centre and scale the numeric covariates to z-scores, in place.

        Numerical hygiene rather than a change of model. A covariate spanning
        hundreds while the response spans thousandths makes lmer warn that the
        predictors are on very different scales, and the fit is worse
        conditioned than it needs to be. Centring and scaling a predictor that
        is not in an interaction divides its coefficient and its standard error
        by the same number, so every t, F and p is untouched.

        What does change is the units: a covariate estimate is now per standard
        deviation rather than per m/s or per year, and the intercept is the
        value at the mean of every covariate. Summary.txt says so, since a
        coefficient silently changing units would be worse than the warning.

        Only options.covariate is touched, because it is the only place a
        numeric predictor survives: _apply_categorical casts every options.x
        variable to a factor, and a random slope must be one of those.
        """
        self._scaled_covariates = []
        self._covariate_originals = {}
        if not self.options.scale_covariates or self.data is None:
            return
        for c in (self.options.covariate or []):
            if c not in self.data.columns:
                continue
            if not pd.api.types.is_numeric_dtype(self.data[c]):
                continue          # a categorical covariate, e.g. Sex
            sd = float(self.data[c].std())
            if not np.isfinite(sd) or sd == 0:
                continue          # constant: nothing to scale, and no dividing by 0
            self._covariate_originals[c] = self.data[c].copy()
            self.data[c] = (self.data[c] - self.data[c].mean()) / sd
            self._scaled_covariates.append(c)

    def _data_for_export(self, data=None):
        """The analysed data as it should be saved: the covariates in their own
        units, with the scaled values that were actually fitted alongside as
        `<name>_scaled`.

        Saving only the z-scores would silently replace the measurements with
        numbers in a different unit, and saving only the originals would hide
        what the model saw. Both, named, is the only version that is neither
        lossy nor misleading.
        """
        d = self.data if data is None else data
        if d is not None and _Y_UNTRANSFORMED in d.columns:
            d = d.drop(columns=_Y_UNTRANSFORMED)
        if d is not None and _Y_SUCCESSES in d.columns:
            # The counts as in the file, with the proportion that was fitted
            # beside them, and n where it was a constant rather than a column.
            d = d.copy()
            y = self.options.y
            self._export_insert(d, y, f'{y}_proportion', d[y])
            d[y] = d.pop(_Y_SUCCESSES)
            spec = self._trials_spec()
            if spec and spec[0] == 'constant':
                self._export_insert(d, y, f'{y}_n', spec[1])
            d = d.drop(columns=_TRIALS_COL)
        if d is not None and _Y_ORDINAL_LABEL in d.columns:
            # The categories as in the file, with the code that was fitted.
            d = d.copy()
            y = self.options.y
            self._export_insert(d, y, f'{y}_code', d[y])
            d[y] = d.pop(_Y_ORDINAL_LABEL)
        if d is not None and _CURVE_NODE in d.columns:
            d = d.drop(columns=[c for c in (_CURVE_NODE, _CURVE_ROW) if c in d.columns])
        if d is None or not getattr(self, '_covariate_originals', None):
            return d
        out = d.copy()
        for c, original in self._covariate_originals.items():
            if c not in out.columns:
                continue
            idx = out.index.intersection(original.index)
            self._export_insert(out, c, f'{c}_scaled', out[c])
            out.loc[idx, c] = original.loc[idx]
        return out

    @staticmethod
    def _export_insert(df, after, name, values):
        """Put a derived column `name` right after `after`, in place.

        The input may already have one: a Data.csv that kbstatpy exported,
        read back in, carries AgePre_scaled or y_proportion from the last run,
        and DataFrame.insert refused the duplicate -- after the model had been
        fitted, so the whole run failed at export. The column written now is
        the one this run fitted, so it replaces the old one; if the values
        differ, the old column was not a stale export, and saying so is
        better than overwriting it silently.
        """
        if name in df.columns:
            old = df.pop(name)
            new = pd.Series(values, index=df.index)
            try:
                same = np.allclose(pd.to_numeric(old), pd.to_numeric(new),
                                   rtol=1e-9, atol=1e-12, equal_nan=True)
            except (TypeError, ValueError):
                same = old.astype(str).equals(new.astype(str))
            if not same:
                warnings.warn(
                    f"The data already have a column {name!r} that is not what this "
                    f"run fitted; the exported Data.csv has kbstatpy's {name!r} in "
                    f"its place (the input file is unchanged). Rename the column to "
                    f"keep both.", stacklevel=3)
        df.insert(df.columns.get_loc(after) + 1, name, values)

    def _compute_vif(self):
        """Variance inflation factors for the model's numeric fixed effects.

        A property of the design matrix, not of the fit, so it needs no model --
        but it is a diagnostic OF the model, which is why it is computed here
        rather than inside correlate(). It used to live only there, reachable
        only if options.correlation happened to be set, so a model whose
        covariates were badly collinear reported nothing at all unless its owner
        had asked for an unrelated analysis.

        options.x and options.covariate are both fixed effects and are treated
        alike; only the numeric ones have a VIF, since a factor's contrasts have
        no single variance to inflate.

        The VIF alone cannot say whether a term is estimated precisely enough,
        because the standard error is (sigma / sd of the predictor) times
        sqrt(VIF / (n - 1)) -- collinearity and sample size both enter it. So
        the table carries n beside the VIF, and alongside it the number of
        INDEPENDENT units: a predictor constant within each subject is estimated
        from the subjects however many rows there are.
        """
        if self.data is None:
            return None
        preds = list(self.options.x or []) + list(self.options.covariate or [])
        num = [v for v in dict.fromkeys(preds)
               if v in self.data.columns
               and pd.api.types.is_numeric_dtype(self.data[v])]
        if len(num) < 2:
            return None            # collinearity needs at least two of them
        d = self.data
        if 'is_outlier' in d.columns:
            d = d[~d['is_outlier']]
        X = d[num].dropna().astype(float)
        if len(X) < len(num) + 2:
            return None
        from sklearn.linear_model import LinearRegression   # local: sklearn is slow to import
        # The grouping factor decides how much independent information a
        # predictor really carries. One that is constant within each subject is
        # estimated from the subjects, not from the rows, however many rows
        # there are -- so reporting the row count beside its VIF would overstate
        # the evidence, here by more than an order of magnitude.
        groups = None
        for g in (self._id_vars() or []):
            if g in d.columns:
                groups = d[g]
                break
        group_name = self._id_vars()[0] if (self._id_vars() and groups is not None) else ''
        # z, z^2, z^3 are correlated by construction, and that says nothing
        # about whether the polynomial as a whole is confounded with the other
        # predictors -- so each member is regressed on the rest only.
        family = {}
        for col, t in (getattr(self.options, '_cov_terms', {}) or {}).items():
            if t.kind == 'power':
                family.setdefault(t.var, {t.var}).add(col)
        own = {m: fam for fam in family.values() for m in fam}
        rows = []
        for v in num:
            others = [c for c in num if c != v and c not in own.get(v, ())]
            if not others:
                continue
            r2 = LinearRegression().fit(X[others], X[v]).score(X[others], X[v])
            vif = 1 / (1 - r2) if r2 < 1.0 else float('inf')
            if groups is not None:
                within = d.loc[X.index].groupby(groups.loc[X.index],
                                                observed=True)[v].nunique().max() > 1
                n_indep = len(X) if within else int(groups.loc[X.index].nunique())
                varies = f'within {group_name}' if within else f'between {group_name}'
            else:
                n_indep, varies = len(X), ''
            rows.append({'variable': v, 'VIF': round(vif, 3),
                         'verdict': _vif_verdict(vif),
                         'SE_factor': round(vif ** 0.5, 2),
                         'n': len(X), 'n_indep': n_indep, 'varies': varies})
        return pd.DataFrame(rows) if rows else None

    def _vif_flagged(self):
        """The rows worth reporting (VIF >= _VIF_FLAG), worst first, or
        None when there are none. Every output goes through this so the table,
        the footer and Summary.txt cannot disagree about what counts."""
        t = self.vif_table
        if t is None or t.empty:
            return None
        flagged = t[t['VIF'] >= _VIF_FLAG].sort_values('VIF', ascending=False)
        return flagged if not flagged.empty else None

    def _vif_warning(self):
        """Warn once about severely collinear fixed effects.

        Worth a warning rather than only a table: the coefficients stay
        unbiased, so nothing looks wrong, while the standard errors of the
        collinear terms are inflated by sqrt(VIF) and their p-values are not
        worth reading. Pairwise correlations do not reveal this -- a variable
        can be nearly determined by two others while correlating only
        moderately with each.
        """
        t = self.vif_table
        if t is None or t.empty:
            return
        bad = t[t['VIF'] >= _VIF_SEVERE]
        if bad.empty:
            return
        worst = ', '.join(f"{r.variable} ({r.VIF:.1f})"
                          for r in bad.sort_values('VIF', ascending=False).itertuples())
        warnings.warn(
            f"Severe collinearity among the numeric fixed effects: {worst}. "
            "Their coefficients stay unbiased, but the standard errors are "
            "inflated by about sqrt(VIF) and the individual p-values of these "
            "terms should not be read as effects. The other terms are "
            f"unaffected unless they are collinear too. See {self._table_file('VIF')}.",
            stacklevel=2)

    def _build_formula(self) -> str:
        """The model formula, with options.offset as an offset() term."""
        formula = self._formula_without_offset()
        off = self.options.offset
        if isinstance(off, str) and off.strip():
            formula = f'{formula} + offset({off.strip()})'
        return formula

    def _formula_without_offset(self) -> str:
        """Compose a Wilkinson formula from options, or return the explicit one.

        With an explicit formula, its left-hand side is a placeholder whenever
        `options.y` is also set: the formula describes the right-hand side, and
        `y` says which outcome to apply it to. That is what makes multi-y work
        with a formula -- run() sets options.y to one variable per iteration, so
        `y = 'y1, y2'` with `formula = 'y ~ x1 + (1 | subject)'` fits
        `y1 ~ x1 + (1 | subject)` and then `y2 ~ ...`. Before, the two were
        mutually exclusive and the run raised on the mismatch.

        An expression on the left keeps its shape: `log(y) ~ x` becomes
        `log(y1) ~ x`, since only the variable inside it is substituted.
        """
        if self.options.formula:
            return self._formula_with_y(self.options.formula, self.options.y)
        y = self.options.y
        if self._clda_active():
            return self._formula_tail(y, self._clda_rhs())
        ia = self.options.interaction
        # 'auto' / 'all' / an integer order resolve to an explicit list of terms,
        # written out with ':' so a single unestimable one can be left out. The
        # '*' shorthand cannot express that, since it always implies every
        # lower-order term with it.
        _terms, _ = self._resolve_interaction()
        if _terms is not None:
            factors = list(self.options.x or [])
            rhs_terms = list(factors) + [':'.join(t) for t in _terms]
            x = ' + '.join(rhs_terms)
            covs = ' + '.join(self.options.covariate)
            return self._formula_tail(y, f'{x} + {covs}' if covs else x)
        # Normalise: flat list ['A','B'] → [['A','B']]; nested stays as-is
        if ia and not isinstance(ia[0], list):
            ia = [ia]
        if ia:
            # Build fixed-effects string: use * for interacting pairs, + for the rest
            ia_sets = [set(pair) for pair in ia]
            placed = set()
            terms = []
            for pair in ia:
                term = ' * '.join(pair)
                terms.append(term)
                placed.update(pair)
            for var in self.options.x:
                if var not in placed:
                    terms.append(var)
            x = ' + '.join(terms)
        else:
            x = ' + '.join(self.options.x)
        covs = ' + '.join(self.options.covariate)
        rhs = f'{x} + {covs}' if covs else x
        return self._formula_tail(y, rhs)

    def _formula_tail(self, y, rhs):
        """Attach the random-effect terms to a finished fixed-effect right-hand
        side. Shared by the explicit and the resolved-structure paths."""
        # No factor and no covariate is the intercept-only model, y ~ 1: written
        # out, since 'y ~ ' is not a formula and '~ + z' only parses by luck.
        rhs = rhs.strip().strip('+').strip() or '1'
        groups = self._id_groups()
        if groups:
            # Slopes attach to the first grouping factor only. Repeating them on
            # every factor would multiply the variance components and is almost
            # never what a second grouping factor is there for.
            subject = groups[0]
            slopes = self.options.slope
            if self._slope_by_active() and self._slope_by.get('built'):
                re_terms = (self._slope_by_re_terms(subject)
                            + [f'(1 | {g})' for g in groups[1:]]
                            + [f'(1 | {g})' for g in getattr(self, '_x_within_terms', [])])
                return f'{y} ~ {rhs} + ' + ' + '.join(re_terms)
            if slopes:
                random_term = ' + '.join(['1'] + slopes)
                if self._effective_slope_correlated():
                    re_term = f'({random_term} | {subject})'
                elif str(self.options.distribution).lower() in ('normal', 'gaussian', ''):
                    re_term = f'({random_term} || {subject})'      # lme4 diagonal
                else:
                    re_term = f'diag({random_term} | {subject})'   # glmmTMB diagonal
            else:
                re_term = f'(1 | {subject})'
            re_terms = [re_term] + [f'(1 | {g})' for g in groups[1:]]
            re_terms += [f'(1 | {g})' for g in getattr(self, '_x_within_terms', [])]
            return f'{y} ~ {rhs} + ' + ' + '.join(re_terms)
        return f'{y} ~ {rhs}'

    #: The left-hand side that means "put the dependent variable here" rather
    #: than naming one. Anything else on the left is taken literally, which is
    #: what lets a formula pin a single outcome while options.y still lists
    #: several -- handy for looking at one of them without editing options.y.
    _Y_PLACEHOLDER = 'y'

    @staticmethod
    def _is_y_placeholder(name) -> bool:
        """Whether `name` is the dependent-variable placeholder.

        Case-insensitive, so `Y ~ ...` reads the same as `y ~ ...`. The cost is
        that a column genuinely called 'Y' cannot be named on the left of an
        explicit formula; name it through options.y instead.
        """
        return isinstance(name, str) and name.strip().lower() == Kbstat._Y_PLACEHOLDER

    @staticmethod
    def _formula_y_name(formula: str):
        """The single variable on the left of `formula`, or None.

        None when the left holds no identifier or more than one, so `y1 + y2 ~ x`
        is left alone rather than guessed at. Function names do not count: in
        `log(y) ~ x` the variable is y, not log.
        """
        lhs, sep, _ = formula.partition('~')
        if not sep:
            return None
        names = [m.group(0) for m in re.finditer(r'[A-Za-z_.][A-Za-z0-9_.]*', lhs)
                 if not lhs[m.end():].lstrip().startswith('(')]
        return names[0] if len(names) == 1 else None

    @staticmethod
    def _formula_with_y(formula: str, y) -> str:
        """`formula` with its dependent variable replaced by `y`.

        Returns it unchanged when `y` is empty, is not a single name, or the
        left-hand side does not hold exactly one identifier to substitute --
        cases where guessing what to replace would be worse than leaving it.
        """
        if not y or not isinstance(y, str) or ',' in y:
            return formula
        y = y.strip()
        lhs, sep, rhs = formula.partition('~')
        if not sep or not y:
            return formula
        name = Kbstat._formula_y_name(formula)
        # Only the placeholder is substituted. A formula that names a real
        # column means that column, so it can pin one outcome while options.y
        # still lists several.
        if not Kbstat._is_y_placeholder(name) or name == y:
            return formula
        lhs = re.sub(rf'\b{re.escape(name)}\b', y, lhs)
        return f'{lhs.strip()} {sep} {rhs.strip()}'

    def _parse_formula(self, formula: str) -> dict:
        """Extract y, x, id, and random slopes from a Wilkinson formula string.

        Handles formulas of the form:
            y ~ A * B + (1 | id)
            y ~ A + B + (A + B | id)
            y ~ A + (1 | subject/session)             (nested: one grouping term)
            y ~ A + (1 | subject) + (1 | site)        (several random terms)
            y ~ A * B              (no random effect)
        Returns a dict with keys: y, x (list), id, slopes (list). With several random
        terms, id lists every grouping term comma-joined, the same convention as
        options.id, and slopes collects the slope variables of all terms.
        """
        import re
        from ._terms import split_offsets

        formula, _ = split_offsets(formula)
        formula = formula.replace(' ', '')

        # Split on ~
        lhs, rhs = formula.split('~', 1)
        y = lhs.strip()

        # Extract all random-effect groups: (... | grouping)
        random_terms = re.findall(r'\(([^)]+)\)', rhs)
        groups = []
        slopes = []
        for term in random_terms:
            if '|' in term:
                # Normalise lme4's diagonal '||' to a single bar for splitting.
                left, right = term.replace('||', '|').split('|', 1)
                if right.strip() not in groups:
                    groups.append(right.strip())
                # Slopes are everything before | except the intercept controls
                # (1 keeps it, 0 drops it — neither is a slope variable).
                for s in left.split('+'):
                    if s.strip() not in ('0', '1', '') and s.strip() not in slopes:
                        slopes.append(s.strip())
        id_var = ', '.join(groups)

        # Remove random-effect groups from rhs to isolate fixed effects. The
        # optional \w* also strips a covariance-structure prefix like diag(...).
        # Only groups with a bar: `(vision + stance)^2` is a fixed term, and
        # stripping every bracket left '^2' behind as a "variable".
        fixed_rhs = re.sub(r'\+?\s*\w*\([^)]*\|[^)]*\)', '', rhs).strip().strip('+').strip()
        fixed_rhs = Kbstat._expand_crossing_powers(fixed_rhs)

        # The intercept controls 1, 0 and -1 are not variables. Read as one,
        # `y ~ 1` reported a factor called '1' and `y ~ 1 + group` handed it
        # to emmeans as a factor to compare.
        fixed_rhs = '+'.join(t for t in re.split(r'[+]', fixed_rhs)
                             if t.strip() not in ('0', '1', '-1', '')
                             and not t.strip().startswith('-'))

        # Collect unique main-effect variable names (ignore interaction terms with :)
        x = []
        seen = set()
        for term in re.split(r'[+]', fixed_rhs):
            term = term.strip()
            # Expand * into constituent names (A*B → A, B)
            parts = re.split(r'[*:]', term)
            for part in parts:
                part = part.strip().strip('()').strip()
                if part and part not in seen:
                    seen.add(part)
                    x.append(part)

        # Collect interaction pairs (terms joined by * or :)
        interactions = []
        seen_ia = set()
        for term in re.split(r'[+]', fixed_rhs):
            term = term.strip()
            if '*' in term or ':' in term:
                parts = [p.strip().strip('()').strip() for p in re.split(r'[*:]', term)
                         if p.strip().strip('()').strip()]
                key = tuple(sorted(parts))
                if key not in seen_ia:
                    seen_ia.add(key)
                    interactions.append(list(parts))

        return {'y': y, 'x': x, 'id': id_var, 'slopes': slopes, 'interactions': interactions}

    @staticmethod
    def _expand_crossing_powers(fixed_rhs: str) -> str:
        """Write bracketed fixed terms out as R reads them, for parsing only.

        `(a + b + c)^2` is a + b + c + a:b + a:c + b:c (every term up to order
        2), `(a + b)*c` is a + b + c + a:c + b:c. Each top-level piece of the
        sum that holds a bracket is replaced by its terms joined with ':'; the
        rest is left as it was, so plain formulas parse exactly as before. R
        still receives the formula as written. A power of a single variable,
        `z^2`, is no crossing: _terms rewrites it before this point.
        """
        from itertools import combinations

        def split_top(t, ops):
            """Split at operators in `ops` outside brackets; keep the operators."""
            out, depth, cur = [], 0, ''
            for ch in t:
                depth += (ch == '(') - (ch == ')')
                if depth == 0 and ch in ops:
                    out += [cur, ch]
                    cur = ''
                else:
                    cur += ch
            return out + [cur]

        def terms_of(t):
            """Terms of an expression, each a tuple of variable names."""
            parts = split_top(t, '+')[::2]
            if len(parts) > 1:
                return list(dict.fromkeys(x for p in parts for x in terms_of(p)))
            toks = split_top(t, '*:')
            if len(toks) > 1:
                acc = terms_of(toks[0])
                for op, operand in zip(toks[1::2], toks[2::2]):
                    rhs = terms_of(operand)
                    prod = [tuple(dict.fromkeys(l + r)) for l in acc for r in rhs]
                    acc = list(dict.fromkeys((acc + rhs if op == '*' else []) + prod))
                return acc
            t = t.strip()
            m = re.fullmatch(r'\((.*)\)\s*\^\s*(\d+)', t)
            if m:
                base = terms_of(m.group(1))
                k = int(m.group(2))
                out = []
                for order in range(1, min(k, len(base)) + 1):
                    for combo in combinations(base, order):
                        out.append(tuple(dict.fromkeys(v for term in combo for v in term)))
                return list(dict.fromkeys(out))
            if t.startswith('(') and t.endswith(')'):
                return terms_of(t[1:-1])
            return [(t,)] if t else []

        pieces = split_top(fixed_rhs, '+')[::2]
        ordered = []        # bracketed pieces expanded in place
        for p in pieces:
            ordered += [':'.join(t) for t in terms_of(p)] if '(' in p else [p]
        return '+'.join(ordered)

    def _backfill_options_from_formula(self, formula: str):
        """Fill in options.y, .x, .id from formula if not already set."""
        parsed = self._parse_formula(formula)
        if not self.options.y:
            self.options.y = parsed['y']
            print(f'Detected dependent variable  : {self.options.y}')
        if not self.options.x:
            # Exclude declared covariates so they don't appear as factors
            covs = set(self.options.covariate)
            self.options.x = [v for v in parsed['x'] if v not in covs]
            if self.options.x:
                print(f'Detected independent variables: {", ".join(self.options.x)}')
            if covs:
                print(f'Detected covariates          : {", ".join(self._disp(c) for c in self.options.covariate)}')
        if not self.options.id:
            self.options.id = parsed['id']
            if self.options.id:
                print(f'Detected grouping variable   : {self.options.id}')
        if not self.options.slope and parsed['slopes']:
            self.options.slope = parsed['slopes']
            print(f'Detected random slopes       : {", ".join(self.options.slope)}')
        if not self.options.interaction and parsed['interactions']:
            ia = parsed['interactions']
            # Store as flat list when there is only one interaction pair
            self.options.interaction = ia[0] if len(ia) == 1 else ia
            ia_str = ', '.join(' * '.join(pair) for pair in self.options.interaction)
            print(f'Detected interactions        : {ia_str}')

    def _family(self) -> str:
        """Map options.distribution to an R family name string."""
        mapping = {
            'normal':           'gaussian',
            'binomial':         'binomial',
            # Successes out of n trials whose spread exceeds the binomial's:
            # the success probability itself varies between rows (a beta
            # distribution), so Var = n p (1 - p) (1 + (n - 1) / (phi + 1)).
            # Binomial as phi -> infinity. See STATISTICAL_NOTES.md.
            'beta_binomial':    'betabinomial',
            'betabinomial':     'betabinomial',
            'poisson':          'poisson',
            # Counts whose variance exceeds the mean: Var = mu + mu^2/theta,
            # theta estimated, Poisson as theta -> infinity. glmmTMB's nbinom2
            # is the parametrisation of MASS::glm.nb and of most of the
            # literature; nbinom1 (Var = mu(1 + phi)) is the less common one.
            'negative_binomial': 'nbinom2',
            'gamma':            'Gamma',
            'inverse_gaussian': 'inverse.gaussian',
            # Tweedie fills the gap between Poisson and gamma: its variance is
            # phi * mu^p with p estimated from the data, where the others fix p
            # at 0, 1, 2 and 3. A positive continuous outcome whose spread grows
            # faster than the mean but slower than the mean squared -- a range,
            # an amplitude -- lands between the fixed rungs and is fitted badly
            # by either neighbour. glmmTMB estimates p; it is reported in
            # Summary.txt, since the family is only as good as that estimate.
            'tweedie':          'tweedie',
            # Ordered categories (ratings, scales): cumulative link model with
            # proportional odds, fitted by ordinal::clmm / clm, not glmmTMB.
            'ordinal':          'ordinal',
        }
        return mapping.get(self.options.distribution.lower(), 'gaussian')

    def _nbinom_theta(self):
        """The negative binomial theta that glmmTMB estimated, or None.

        The one number that says how far the counts are from Poisson, which is
        the reason to have chosen this family: Var = mu + mu^2/theta, so the
        extra variance is mu^2/theta, and a large theta is Poisson again.
        """
        if self._family() != 'nbinom2':
            return None
        r_obj = getattr(self.model, 'r_model', getattr(self.model, 'model_obj', None))
        if r_obj is None:
            return None
        try:
            theta = float(ro.r('sigma')(r_obj)[0])
        except Exception:
            return None
        return theta if np.isfinite(theta) else None

    def _betabinomial_phi(self):
        """The beta-binomial dispersion phi that glmmTMB estimated, or None.

        Like theta for the negative binomial, the number that says how far the
        data are from the binomial: Var = n p (1 - p) (1 + (n - 1) / (phi + 1)).
        1/(1 + phi) is the correlation between the trials of one row, which is
        easier to read; a large phi is the binomial again.
        """
        if self._family() != 'betabinomial':
            return None
        r_obj = getattr(self.model, 'r_model', getattr(self.model, 'model_obj', None))
        if r_obj is None or self.options.dispersion:
            return None
        try:
            phi = float(ro.r('sigma')(r_obj)[0])
        except Exception:
            return None
        return phi if np.isfinite(phi) else None

    def _tweedie_power(self):
        """The Tweedie variance power p that glmmTMB estimated, or None.

        Worth stating: the whole reason to choose tweedie over its neighbours is
        that p is estimated rather than fixed at 1 or 2, so the number is the
        substance of the choice. A p that lands next to a neighbour says the
        simpler family would have done.
        """
        if str(self.options.distribution).lower() != 'tweedie':
            return None
        r_obj = getattr(self.model, 'r_model', getattr(self.model, 'model_obj', None))
        if r_obj is None:
            return None
        try:
            return float(np.asarray(ro.r('glmmTMB::family_params')(r_obj))[0])
        except Exception:
            return None

    #: Where kbstatpy's 'auto' departs from R's canonical link. Both entries
    #: are the same argument. R's Gamma() defaults to the inverse and
    #: inverse.gaussian() to 1/mu^2, canonical links that applied practice
    #: abandoned: beta then acts on 1/mu or 1/mu^2, both DECREASING in the
    #: mean, so a POSITIVE coefficient means a SMALLER mean and every
    #: coefficient reads backwards; mu = 1/(X beta), or (X beta)^-1/2, needs
    #: the linear predictor to stay positive, where exp(X beta) never can; and
    #: every other positive-outcome family here uses a log, so switching
    #: `distribution` between them silently changed the mean model rather than
    #: only the variance function, which made the families uncomparable by AIC.
    #:
    #: 1/mu^2 is the worse of the two: a change in the reciprocal of the
    #: squared mean has no reading in any applied field, and the squaring puts
    #: the fit nearer the edge of its parameter space. Set link explicitly to
    #: get either canonical link back.
    _DEFAULT_LINKS = {'Gamma': 'log', 'inverse.gaussian': 'log'}

    def _default_link(self, family: str) -> str:
        """The link 'auto' resolves to, or '' to leave the choice to R.

        'auto' means the link kbstatpy recommends, not the one R happens to
        make canonical. For every family but gamma the two coincide.
        """
        return self._DEFAULT_LINKS.get(family, '')

    #: Links glmmTMB accepts and then does not use, as {family: {asked: used}}.
    #: glmmTMB has no 1/mu^2 and fits a log instead, without saying so, while
    #: family(m)$link keeps echoing what was requested -- so the link cannot be
    #: taken at face value. Verified by fitting both: identical coefficients
    #: and log-likelihood under glmmTMB, where base R's glm() gives the two
    #: different parameterisations it should. 'inverse' and 'identity' are
    #: honoured; only this one is substituted. tests/test_gamma_link_and_scale
    #: checks the substitution still happens, so this stops being silently
    #: wrong if a later glmmTMB implements the link.
    _SUBSTITUTED_LINKS = {'inverse.gaussian': {'1/mu^2': 'log'}}

    def _fitted_link(self) -> str:
        """The bare name of the link in force, or '' if it cannot be read.

        Reports what was fitted, not what was asked for, which for one family
        are different things -- see _SUBSTITUTED_LINKS.
        """
        if isinstance(self.model, Clmm):
            return self.model.link
        r_obj = getattr(self.model, 'r_model', getattr(self.model, 'model_obj', None))
        if r_obj is None:
            return ''
        try:
            reported = str(ro.r('function(m) family(m)$link')(r_obj)[0])
        except Exception:
            return ''
        return self._SUBSTITUTED_LINKS.get(self._family(), {}).get(reported, reported)

    #: Links under which a larger mean gives a SMALLER linear predictor, so the
    #: contrast's sign is the opposite of the response-scale difference's.
    _DECREASING_LINKS = ('inverse', '1/mu^2')

    def _posthoc_scale_lines(self):
        """Say which scale each column of the post-hoc table is on.

        The row mixes two: `emm_1`, `emm_2` and `diff` are on the response
        scale (`diff` is the difference of the back-transformed means), while
        `t`, `df` and `p` come from the contrast emmeans tested on the link
        scale. Under a non-identity link those are different quantities, so t
        cannot be recovered from diff -- and under a decreasing link the two
        do not even share a sign, which is how the mismatch was noticed
        (diff = -0.938 beside t = +9.38 in one gamma fit).

        Reporting an interpretable effect beside a test from a transformed
        model is ordinary; leaving the reader to discover it is not. Nothing is
        renamed and no number moves: flipping t would misreport emmeans, and
        redefining diff as the link-scale estimate would replace the one figure
        in the row anybody can quote with a log ratio.

        Empty for an identity link, where the two scales coincide.
        """
        link = self._fitted_link()
        if isinstance(self.model, Clmm):
            return ['  emm_1, emm_2 and diff are expected categories (see ORDINAL MODEL);',
                    '  t, df and p come from the contrast on the latent scale, so t is not',
                    '  diff divided by its standard error.']
        if not link or link == 'identity':
            return []
        out = [
            '  emm_1, emm_2 and diff are on the response scale; t, df and p come',
            f'  from the contrast on the {link} scale, where the test is defined,',
            '  so t is not diff divided by its standard error.',
        ]
        if link in self._DECREASING_LINKS:
            out.append(
                f'  A larger mean gives a smaller {link} predictor, so t carries the')
            out.append('  opposite sign to diff throughout. The p-values are unaffected.')
        return out

    def _posthoc_effect_lines(self, ph):
        """Say what SMD is standardised by and which p-value diffCI goes with.

        Both were silent before 1.41.0, when SMD was 2·|t|/sqrt(df) -- d for two
        independent groups, and near twice d_z for a paired one -- and there
        was no interval of the difference at all.
        """
        out = []
        if 'SMD' in ph.columns:
            if isinstance(self.model, Clmm):
                out.append('  SMD is Cohen\'s d on the latent scale: |latent difference| / latent SD')
                out.append('  (random-effect variances plus the residual the link fixes).')
            elif not np.isfinite(self._total_sd()):
                out.append('  SMD is approximated from the contrast F (no residual SD on the link scale).')
            elif isinstance(self.model, Lmer):
                out.append('  SMD is Cohen\'s d: |difference| / SD of y around the fixed effects (every')
                out.append('  variance component plus the residual); pairing narrows the CI, not d.')
            else:
                out.append('  SMD is Cohen\'s d: |difference| / residual SD.')
        ci = next((c for c in ('diffCI', 'ratioCI') if c in ph.columns), None)
        if ci == 'diffCI':
            what = 'difference'
        elif ci:
            what = ('odds ratio of emm_1 to emm_2' if self._fitted_link() == 'logit'
                    else 'ratio emm_1 / emm_2')
        if ci:
            out.append(f'  {ci} is the unadjusted {self._ci_pct()}% CI of the {what}; '
                       'it matches p, not pCorr.')
        elif self.options.y_transform:
            out.append('  No CI of diff: the contrast is on the y_transform scale, diff is not.')
        return out

    def _link_label(self) -> str:
        """The link the fit actually used, not the option that asked for it.

        options.link defaults to 'auto', which used to print as 'default' -- true
        but useless, since the reader wants to know whether effects are additive
        or multiplicative, and 'auto' resolves differently per family (identity
        for gaussian, log for the counts, tweedie and now gamma). Ask the
        fitted object.
        """
        asked = str(self.options.link)
        fitted = self._fitted_link()
        if fitted:
            return (fitted if asked in ('auto', '')
                    else f'{fitted} (options.link={asked!r})')
        return asked if asked not in ('auto', '') else 'default'

    # A tweedie power this close to an endpoint is the optimiser pressed against
    # the wall rather than an estimate: glmmTMB parametrises the power as
    # 1 + plogis(theta), so 1 and 2 are only reachable as theta -> -+infinity.
    _TWEEDIE_BOUNDARY_TOL = 0.01
    # Expected Poisson count per simulated observation above which DHARMa's
    # simulation is not worth attempting. 1e4 summed gamma draws per observation
    # is already slow; the pathological cases run to 1e6 and beyond.
    _DHARMA_MAX_POISSON_RATE = 1.0e4

    def _tweedie_sim_rate(self):
        """Expected Poisson count per simulated observation, or None.

        A compound Poisson-gamma draw is N ~ Poisson(lambda) gamma variates
        summed, with lambda = mu^(2-p) / (phi * (2-p)). As p -> 2 that
        denominator goes to zero and lambda diverges, so simulating one dataset
        costs unboundedly more than fitting the model did. This is what makes a
        boundary tweedie fit hang in the diagnostics rather than in the fit:
        observed at p = 1.99999499, where lambda reached 1.7e6 and DHARMa's
        default simulation count would have needed ~2e11 gamma draws.
        """
        p = self._tweedie_power()
        if p is None or not (1.0 < p < 2.0):
            return None
        r_obj = getattr(self.model, 'r_model', getattr(self.model, 'model_obj', None))
        if r_obj is None:
            return None
        try:
            phi = float(np.asarray(ro.r('sigma')(r_obj))[0])
            mu = float(np.nanmean(np.asarray(ro.r('fitted')(r_obj), dtype=float)))
        except Exception:
            return None
        if not (np.isfinite(phi) and np.isfinite(mu)) or phi <= 0 or mu <= 0:
            return None
        return mu ** (2.0 - p) / (phi * (2.0 - p))

    def _tweedie_boundary_note(self):
        """Advice when the estimated power has pinned at an endpoint, else None.

        Worth saying plainly, because the number alone looks like a result. A
        power at the wall means the data wanted a variance function the family
        cannot express, and the family that can is the one on the other side of
        the endpoint -- gaussian below 1 (there is no Tweedie at all for
        0 < p < 1), gamma at 2.
        """
        p = self._tweedie_power()
        if p is None:
            return None
        tol = self._TWEEDIE_BOUNDARY_TOL
        if p >= 2.0 - tol:
            return (f'the estimated Tweedie power has pinned at its upper bound '
                    f'(p = {p:.5f}, bound 2). glmmTMB admits only 1 < p < 2, so '
                    f'this is the optimiser against the wall, not an estimate: '
                    f"the data want p = 2. Use distribution = 'gamma'")
        if p <= 1.0 + tol:
            return (f'the estimated Tweedie power has pinned at its lower bound '
                    f'(p = {p:.5f}, bound 1). glmmTMB admits only 1 < p < 2, and '
                    f'no Tweedie distribution exists for 0 < p < 1, so the data '
                    f"are reaching past the family: use distribution = 'normal' "
                    f"(p = 0), or 'poisson' for counts (p = 1)")
        return None

    def _dharma_skip_reason(self):
        """Why the DHARMa simulation must be skipped for this fit, or None.

        DHARMa cannot be given a time budget: R's setTimeLimit never fires,
        because the cost is inside the compiled rpois/rgamma loop and control
        never returns to the interpreter to check it. Verified against a fit
        that ran past a 30 s limit for more than ten minutes. So the guard has
        to be predictive -- price the simulation first and decline it.
        """
        rate = self._tweedie_sim_rate()
        if rate is not None and rate > self._DHARMA_MAX_POISSON_RATE:
            return (f'simulating from this fit would draw ~{rate:.3g} gamma '
                    f'variates per observation (Tweedie power near 2)')
        return None

    def _model_structure_label(self) -> str:
        """Whether the fixed effects are additive, full factorial, or in between.

        Worth stating either way. An additive model is not a neutral choice but
        an assertion that each factor's effect is the same at every level of the
        others, and left unsaid it surfaces later as post-hoc rows identical
        across cells that look like a fault. A factorial one is worth naming
        because it is what a plain `x` now gives: since 1.22.0 `interaction`
        defaults to 'auto'.
        """
        if self._intercept_only():
            return 'intercept only (no predictors)'
        if self._clda_active():
            return self._clda_structure_label()
        labels = []
        r_obj = getattr(self.model, 'r_model', getattr(self.model, 'model_obj', None))
        if r_obj is not None:
            try:
                labels = [str(t) for t in
                          ro.r('function(m) attr(terms(m), "term.labels")')(r_obj)]
            except Exception:
                labels = []
        if not labels:                              # formula fallback
            f = str(getattr(self.model, 'formula', '') or '')
            rhs = f.split('~', 1)[1] if '~' in f else ''
            rhs = re.sub(r'\([^)]*\)', '', rhs)
            labels = [t.strip() for t in rhs.split('+') if t.strip()]
            if any('*' in t for t in labels):
                return 'full factorial' if len(labels) == 1 else 'partial (some interactions)'
        inter = [t for t in labels if ':' in t]
        if not inter:
            return 'additive (no interaction terms)'
        k = len({t for lab in labels for t in lab.split(':')})
        full = 2 ** k - k - 1                       # every interaction among k factors
        return 'full factorial' if len(inter) >= full else 'partial (some interactions)'

    def _compare_model_structures(self):
        """ML information criteria for a ladder of fixed-effect structures.

        Reported, never acted on: see options.model_comparison for why choosing
        by AIC and then quoting the winner's p-values is not sound. The random
        effects are held fixed across the rungs, since the comparison is about
        the fixed effects and the random part is what costs the time. Fitted by
        ML, because REML likelihoods do not compare across fixed-effect
        structures (that is the trap this table exists to keep people out of).

        With options.formula the fitted model is refitted by ML too and matched
        to the rungs by likelihood, not by the formula's text: R codes
        `a + a:b` as b nested in a, the same model as `a * b`, and
        `(a + b + c)^2` is the all-two-way rung. A rung with the same logLik
        and number of parameters is marked fitted; a model equal to none of
        them gets its own row, so it is always in the table.

        Returns a DataFrame, or None when there is nothing to compare: fewer
        than two factors (no interaction is possible).
        """
        if self.model is None:
            return None
        covs = [c for c in (self.options.covariate or [])]
        factors = [f for f in (self.options.x or []) if f not in covs]
        if len(factors) < 2:
            return None
        fitted_formula = str(getattr(self.model, 'formula', '') or '')
        re_terms = re.findall(r'\([^)]*\|[^)]*\)', fitted_formula)
        off = self.options.offset
        off_term = [f'offset({off.strip()})'] if isinstance(off, str) and off.strip() else []
        tail = ''.join(f' + {t}' for t in re_terms + covs + off_term)

        rungs = [('additive', ' + '.join(factors))]
        if len(factors) > 2:
            rungs.append(('all two-way', f"({' + '.join(factors)})^2"))
        rungs.append(('full factorial', ' * '.join(factors)))

        y = self.options.y if isinstance(self.options.y, str) else ''
        data_to_use = self.data
        if 'is_outlier' in self.data.columns:
            data_to_use = self.data[~self.data['is_outlier']]
        import rpy2.robjects.pandas2ri as p2ri
        from rpy2.robjects import default_converter
        from rpy2.robjects.conversion import localconverter
        with localconverter(default_converter + p2ri.converter):
            ro.globalenv['._kbstat_cmp_data'] = data_to_use

        family = self._family()
        link = (self.options.link if self.options.link not in ('auto', '')
                else self._default_link(family))
        fam_expr = f'{family}(link="{link}")' if link and link != 'default' else family
        has_random = bool(re_terms)

        def ml_row(label, rhs, f):
            try:
                if family == 'gaussian' and has_random:
                    ro.r('suppressMessages(library(lmerTest))')
                    m = ro.r(f'lmerTest::lmer({f}, data = ._kbstat_cmp_data, REML = FALSE)')
                elif family == 'gaussian':
                    m = ro.r(f'lm({f}, data = ._kbstat_cmp_data)')
                else:
                    ro.r('suppressMessages(library(glmmTMB))')
                    w = (f', weights = `{_TRIALS_COL}`'
                         if _TRIALS_COL in data_to_use.columns else '')
                    m = ro.r(f'glmmTMB({f}, data = ._kbstat_cmp_data, family = {fam_expr}{w})')
                return {
                    'Structure': label,
                    'Fixed effects': rhs,
                    'npar': int(ro.r('function(m) attr(logLik(m), "df")')(m)[0]),
                    'logLik': float(ro.r('logLik')(m)[0]),
                    'AIC': float(ro.r('AIC')(m)[0]),
                    'BIC': float(ro.r('BIC')(m)[0]),
                }
            except Exception as exc:
                warnings.warn(f"model_comparison: the {label!r} structure could not be "
                              f"fitted ({type(exc).__name__}); it is left out of the table.",
                              stacklevel=3)
                return None

        rows = [r for r in (ml_row(label, rhs, f'{y} ~ {rhs}{tail}') for label, rhs in rungs) if r]
        if self.options.formula:
            own_f = self._build_formula()
            own_rhs = re.sub(r'\s*\+\s*(\w*\([^)]*\|[^)]*\)|offset\([^)]*\))', '',
                             own_f.split('~', 1)[1]).strip()
            own_rhs = re.sub(r'^1\s*\+\s*', '', own_rhs)
            own = ml_row('your formula', own_rhs, own_f)
            if own is None:
                return None
            same = [i for i, r in enumerate(rows)
                    if r['npar'] == own['npar']
                    and abs(r['logLik'] - own['logLik']) <= 1e-6 * max(1.0, abs(own['logLik']))]
            if same:
                fitted_idx = same[0]
            else:
                rows.append(own)
                fitted_idx = len(rows) - 1
        if len(rows) < 2:
            return None
        df = pd.DataFrame(rows)
        df['dAIC'] = df['AIC'] - df['AIC'].min()
        if self.options.formula:
            # Written differently from the rung it equals (a + a:b for a * b):
            # say that it is the same fit, or the reader looks for their formula.
            mark = '<-- fitted'
            if fitted_idx < len(rungs) and \
                    own_rhs.replace(' ', '') != df.at[fitted_idx, 'Fixed effects'].replace(' ', ''):
                mark = '<-- fitted (same fit)'
            df['fitted'] = [mark if i == fitted_idx else '' for i in range(len(df))]
        else:
            fitted = self._model_structure_label().split(' (')[0]
            df['fitted'] = ['<-- fitted' if r == fitted else '' for r in df['Structure']]
        return df

    # Below this AIC gap two structures are not meaningfully distinguishable
    # (Burnham & Anderson's rule of thumb). Above it the larger model has real
    # support; below it, preferring the smaller one is parsimony, not a verdict.
    _AIC_INDIFFERENCE = 2.0

    def _model_comparison_verdict(self, mc):
        """Lines reading the comparison table: which structure the criteria
        actually favour, and where they favour nothing.

        The failure mode this exists to prevent is reading a gap of a fraction of
        an AIC unit as a result. Among the structures the data cannot separate,
        the recommendation is the smallest one, which is parsimony rather than a
        finding -- and where that is not the fitted structure, the caveat about
        choosing a model from the data comes with it.
        """
        if mc is None or len(mc) < 2:
            return []
        best = mc['AIC'].min()
        close = mc[mc['AIC'] - best < self._AIC_INDIFFERENCE]
        pick = close.sort_values(['npar', 'AIC']).iloc[0]
        fitted_rows = mc[mc['fitted'] != '']
        fitted = fitted_rows.iloc[0]['Structure'] if len(fitted_rows) else None

        out = []
        if len(close) == len(mc):
            out.append(f'  All {len(mc)} structures lie within {self._AIC_INDIFFERENCE:.0f} AIC '
                       'of each other, so the criteria do not')
            out.append('  choose between them.')
        elif len(close) > 1:
            out.append(f'  {len(close)} structures lie within {self._AIC_INDIFFERENCE:.0f} AIC of '
                       'the best, so the criteria do not separate those.')

        if pick['Structure'] == fitted:
            out.append(f"  Of those, '{pick['Structure']}' is the smallest, and it is the one "
                       'fitted:')
            out.append('  nothing here argues for changing it.')
        else:
            out.append(f"  The smallest structure the criteria do not rule out is "
                       f"'{pick['Structure']}'")
            out.append(f"  (dAIC {pick['dAIC']:.2f}, {int(pick['npar'])} parameters), against the "
                       f"fitted '{fitted}'.")
            out.append('  Re-fitting with it is your decision, not one the table makes: p-values')
            out.append('  from a structure picked this way are optimistic, so say it was chosen.')
        return out

    def _fit_method_label(self) -> str:
        """The estimator that actually ran, for MODEL INFORMATION.

        Reported from the engine rather than from options.fit_method, which is
        never passed to anything: its 'MPL' default described neither lmer (REML)
        nor glmmTMB (ML), so the summary named an estimator that had not been
        used. A caller who sets fit_method explicitly still gets their string.
        """
        override = (self.options.fit_method or '').strip()
        if override and override != 'MPL':
            return override
        if isinstance(self.model, Lmer):
            return 'REML (lme4::lmer)'
        if isinstance(self.model, Lm):
            return 'OLS (stats::lm)'
        if isinstance(self.model, Clmm):
            return ('ML, Laplace (ordinal::clmm)' if self.model.has_random
                    else 'ML (ordinal::clm)')
        if self.model is not None:
            return 'ML (glmmTMB)'
        return override or 'unknown'

    def _n_obs_label(self) -> str:
        """The observation count the fit used, plus what was held out.

        The number the reader needs is the one the model was fitted on, not the
        row count of the input table: pre-/post-fit outlier removal and missing
        values both shrink it. Reported as e.g.
        '6635 (of 7100: 465 excluded as outliers)' so the two are never confused
        (MATLAB kbstat reports the post-removal count, so a bare input-table
        count also made the two libraries look like they disagreed on the data).
        """
        n_total = len(self.data) if self.data is not None else None
        n_fit = self.n_obs_fit
        if n_fit is None:
            return str(n_total) if n_total is not None else '?'
        if not n_total or n_total == n_fit:
            return str(n_fit)

        n_outliers = (int(self.data['is_outlier'].sum())
                      if 'is_outlier' in self.data.columns else 0)
        parts = []
        if n_outliers:
            parts.append(f'{n_outliers} excluded as outliers')
        n_missing = n_total - n_outliers - n_fit
        if n_missing > 0:
            parts.append(f'{n_missing} with missing values')
        if not parts:                       # unexplained gap — state it plainly
            parts.append(f'{n_total - n_fit} not used')
        return f'{n_fit} (of {n_total}: {", ".join(parts)})'

    def _summary_text(self) -> str:
        """Build the human-readable analysis summary (formula, fit stats, ANOVA, post-hoc, notes)."""
        if getattr(self, 'curve_result', None):
            return self._curve_summary_text()
        lines = []

        sep = '=' * 70

        # --- Header --- (version read live from the package single source of truth)
        from kbstatpy import _VERSION as _kbstatpy_version, _RELEASE_DATE as _kbstatpy_date
        lines += [sep, f'kbstatpy {_kbstatpy_version} — Analysis Summary', sep, '']

        # --- Formula ---
        formula = self._build_formula()
        lines += ['FORMULA', '-------', formula]
        _written = getattr(self.options, '_formula_written', None)
        if _written and self._formula_with_y(_written, self.options.y) != formula:
            lines.append(f'  as written: {self._formula_with_y(_written, self.options.y)}')
        lines += self._trials_note()
        lines += self._offset_note()
        lines.append('')
        lines += self._ordinal_note()
        lines += self._clda_summary_lines()

        # --- Non-convergence, first: everything below rests on the fit ---
        _conv = getattr(getattr(self, 'model', None), 'convergence_problem', None)
        if _conv:
            head = 'WARNING: THE MODEL DID NOT CONVERGE'
            lines += [head, '-' * len(head)]
            lines += textwrap.wrap(
                f'glmmTMB: {_conv}. The estimates, tests and post-hoc comparisons '
                'below may be wrong. Simplify the model (fewer terms, no '
                'dispersion formula, a diagonal random-effect structure) or check '
                'the data for values the distribution cannot take.', 70,
                initial_indent='  ', subsequent_indent='  ')
            lines.append('')

        # --- Model information ---
        n_obs = self._n_obs_label()
        family = self._family()
        link = self._link_label()
        fit_method = self._fit_method_label()
        lines += [
            'MODEL INFORMATION',
            '-----------------',
            f'  {"Software":<22} : kbstatpy {_kbstatpy_version} (released {_kbstatpy_date})',
            f'  {"R and packages":<22} : {_r_versions()}',
            # When the script ran, so a results folder says how old it is.
            f'  {"Evaluated":<22} : {self._evaluated_at()}',
        ] + self._provenance_lines() + self._input_files_lines() + [
            f'  Number of observations : {n_obs}',
        ] + ([f'  Rows left out          : {self.dropped_missing[0]} '
              f'(no value for {", ".join(self.dropped_missing[1])})']
             if self.dropped_missing else []) + [
            f'  Distribution           : {self.options.distribution}',
        ] + ([f'  Wide to long           : {self.options.wide2long}']
             if isinstance(self.options.wide2long, str) and self.options.wide2long.strip()
             else []) + ([f'  Transform of y         : {self.options.y_transform}']
             if self.options.y_transform else []) + [
            f'  Link function          : {link}',
        ] + ([f'  Dispersion formula     : {self._dispformula_used}']
             if getattr(self, '_dispformula_used', '') else []) + [
            f'  Fit method             : {fit_method}',
            f'  Model structure        : {self._model_structure_label()}',
        ]
        _nb = self._nbinom_theta()
        if _nb is not None:
            lines.append(f'  Negative binomial theta: {_nb:.4g} '
                         '(variance = mean + mean^2/theta; large theta = Poisson)')
        _bb = self._betabinomial_phi()
        if _bb is not None:
            lines.append(f'  Beta-binomial phi      : {_bb:.4g} '
                         f'(intra-row correlation 1/(1+phi) = {1 / (1 + _bb):.3g}; '
                         'large phi = binomial)')
        _tw = self._tweedie_power()
        if _tw is not None:
            lines.append(f'  Tweedie power          : {_tw:.3f} '
                         '(variance proportional to mean^p; 1 = Poisson, 2 = gamma)')
            _tw_note = self._tweedie_boundary_note()
            if _tw_note:
                import textwrap as _tw_wrap
                lines += _tw_wrap.wrap(
                    'WARNING: ' + _tw_note + '.', width=70,
                    initial_indent='  ', subsequent_indent='      ')
        lines += [
        ]
        if self._scaled_covariates:
            _sc = ', '.join(self._disp(c) for c in self._scaled_covariates)
            lines.append(f'  Scaled covariates      : {_sc}')
        lines += [
        ]
        if self.options.id:
            _groups = self._id_groups()
            _label = ('Random grouping factor ' if len(_groups) < 2
                      else 'Random grouping factors')
            _how = '' if len(_groups) < 2 else '  (crossed: one intercept each)'
            lines.append(f'  {_label}: {", ".join(_groups)}{_how}')
        _xw = getattr(self, '_x_within_info', None)
        if _xw:
            _src = " (x_within = 'auto')" if _xw['auto'] else ''
            lines.append(f"  Within factors         : {', '.join(_xw['within'])}{_src}")
            if _xw['terms']:
                lines += textwrap.wrap(
                    'Within terms           : ' + ' + '.join(f'(1 | {t})' for t in _xw['terms']),
                    90, initial_indent='  ', subsequent_indent=' ' * 27)
            if _xw['residual']:
                lines += textwrap.wrap(
                    'Left out               : ' + ', '.join(_xw['residual'])
                    + ' (one row per cell: that term is the residual)',
                    90, initial_indent='  ', subsequent_indent=' ' * 27)
        if getattr(self, '_pseudo_rep', None):
            lines += textwrap.wrap(
                'WARNING: several rows per ' + self._id_unit() + ' and '
                + ' x '.join(self._pseudo_rep) + " cell but no random term for those cells "
                "(x_within is off): they count as independent units, p is too small. "
                "Set x_within = 'auto' or average per cell.",
                70, initial_indent='  ', subsequent_indent='  ')
        re_note = self._re_structure_note()
        if re_note:
            lines.append(f'  Random-slope structure : {re_note}')
        _coding = self._diagonal_coding_warning() if self.model is not None else None
        if _coding:
            lines += textwrap.wrap('NOTE: ' + _coding, 70, initial_indent='  ',
                                   subsequent_indent='  ')
        if self.options.x:                  # no factor, no coding to report
            lines.append(f'  Contrast coding        : effects (contr.sum)')
        if self.model is not None:
            lines.append(f'  {"Deg.-of-freedom method":<22} : {self._df_method_label()}')
        lines.append('')

        # --- Fit statistics ---
        # Use a single source: the model's fit_stats table when present (glmmTMB:
        # AIC/BIC/logLik/deviance), otherwise the AIC/BIC/logLik attributes
        # (LM/LMM). Emit each stat once, formatted consistently.
        # --- Interaction structure that was actually fitted ---
        # Only when options.interaction asked for a structure rather than naming
        # its terms: a reader comparing two runs needs to see that one lost a
        # term the other kept, and why, rather than inferring it from an absent
        # ANOVA row. Different dependent variables can legitimately differ here,
        # since their missing-value patterns differ.
        _ia_terms, _ia_dropped = self._resolve_interaction()
        if (_ia_terms is not None and len(self._crossed_variables()) > 1
                and not self._clda_active()):
            _spec = self.options.interaction
            _asked = ("every estimable interaction" if _spec == 'auto'
                      else "the full factorial" if _spec == 'all'
                      else f"interactions up to order {_spec}")
            lines += ['INTERACTION STRUCTURE', '---------------------',
                      f'  Requested: {_asked} (options.interaction={_spec!r})']
            lines += [('  Fitted   : ' + (', '.join(':'.join(t) for t in _ia_terms)
                                          or 'no interaction terms'))]
            if _ia_dropped:
                lines += ['',
                          '  Dropped as not estimable (the design has no observations in',
                          '  these cells, so the term carries no degrees of freedom; this',
                          '  follows from which cells were measured, not from the data values):']
                for _t, _cells in _ia_dropped:
                    _shown = ', '.join('/'.join(c) for c in _cells[:6])
                    _more = f' (+{len(_cells) - 6} more)' if len(_cells) > 6 else ''
                    lines += [f'    {":".join(_t)}  -- empty: {_shown}{_more}'
                              if _cells else f'    {":".join(_t)}']
                lines += ["  Use interaction='all' to have this raise instead."]
            lines += ['']

        lines += ['FIT STATISTICS', '--------------']
        # Not `stats`: that is scipy.stats at module level, and shadowing it here
        # made any later use of it in this method an AttributeError.
        fit_stat_vals = {}
        if hasattr(self.model, 'fit_stats') and self.model.fit_stats is not None:
            fs = self.model.fit_stats
            fs_df = fs.to_pandas() if hasattr(fs, 'to_pandas') else fs
            if len(fs_df) > 0:
                fit_stat_vals = {col: fs_df[col].iloc[0] for col in fs_df.columns}
        elif self.AIC is not None:
            fit_stat_vals = {'AIC': self.AIC, 'BIC': self.BIC, 'logLik': self.logLik}
        if getattr(self, 'ic_refit_ml', False):
            lines.append('  (AIC/BIC/logLik from an ML refit, so they compare across models;')
            lines.append('   everything else comes from the REML fit)')
        for name, val in fit_stat_vals.items():
            try:
                num = float(val)
            except (TypeError, ValueError):
                lines.append(f'  {name:<24}: {val}')
                continue
            # A family may not define every statistic -- glmmTMB returns NA for
            # the tweedie deviance -- and 'deviance : nan' reads as a failed fit
            # rather than as a quantity that does not exist. Leave it out.
            if not np.isfinite(num):
                continue
            lines.append(f'  {name:<24}: {num:.3f}')
        lines.append('')

        # --- Fixed effects ---
        coef_df = self._coefficient_table()
        if coef_df is not None:
            coef_df = coef_df.copy()
            if 'term' in coef_df.columns:
                coef_df['term'] = coef_df['term'].map(self._disp_term)
            else:
                coef_df.index = [self._disp_term(t) for t in coef_df.index]
            lines += ['FIXED EFFECTS', '-------------', coef_df.to_string()]
            lines += self._coefficient_notes() + ['']

        # --- ANOVA table ---
        if self.anova_table is not None and self.intercept_test is not None:
            lines += self._intercept_test_lines()
        elif self.anova_table is not None:
            at = self.anova_table.to_pandas() if hasattr(self.anova_table, 'to_pandas') else self.anova_table
            lines += ['ANOVA (Type III)', '----------------',
                      _bounded_p_table(self._disp_vals(at, 'Term')).to_string(index=False),
                      f'  Denominator df method: {self._df_method_label()}']
            _pct = self._ci_pct()
            if f'etaSqp_CI{_pct}_lower' in at.columns:
                _half = f'{self.options.alpha / 2:g}'.lstrip('0')
                _a = f'{self.options.alpha:g}'.lstrip('0')
                lines += [
                    f'  etaSqp_CI{_pct}_lower/upper: two-sided {_pct}% CI of etaSqp (noncentral',
                    '  F, same df as the test). The upper bound is the largest effect the data',
                    '  still allow, so a non-significant term is not shown to be zero. The',
                    f'  interval excludes 0 only when p < {_half}: with {_half} <= p < {_a} it reaches 0',
                    '  although the term is significant.']
                _below = (pd.to_numeric(at[f'etaSqp_CI{_pct}_upper'], errors='coerce')
                          < pd.to_numeric(at['etaSqp'], errors='coerce') - 1e-12)
                if bool(_below.any()):
                    lines += [
                        '  With F near or below 1 the interval can lie below etaSqp: etaSqp is',
                        '  biased upwards in small samples, the interval is not. Read such a',
                        '  term as having an effect close to 0.']
            lines += ['']
            lines += self._singular_lines()

            # --- The two markers an incomplete design puts in the table ---
            # emmeans::joint_tests prints its own one-line legend for these; that
            # legend does not survive into the table kbstatpy builds, so a reader
            # meets a bare 'e' and a row called '(confounded)' with nothing to
            # say what either means. Both appear only when the design has empty
            # cells, which is also when they most need explaining.
            _terms_col = at['Term'].astype(str) if 'Term' in at.columns else pd.Series([], dtype=str)
            _has_conf = bool((_terms_col == '(confounded)').any())
            _has_e = bool('note' in at.columns
                          and at['note'].astype(str).str.contains('e').any())
            if _has_conf or _has_e:
                lines += ['NOTE: estimability markers in the ANOVA table',
                          '---------------------------------------------',
                          'The design does not observe every combination of the factor levels,',
                          'so some contrasts cannot be estimated and the Type III table cannot',
                          'attribute every degree of freedom to a single term.', '']
                if _has_e:
                    lines += [
                        "  e            in the note column: that term's df1 was REDUCED because",
                        '               some of its contrasts are not estimable. The F-test is a',
                        '               valid test of the contrasts that remain, on the df shown,',
                        '               not of the full term you would get from a complete design.',
                    ]
                if _has_conf:
                    lines += [
                        '  (confounded) degrees of freedom that are testable but belong to no one',
                        '               term -- effects the design cannot separate. This row is not',
                        '               a test of any interpretable hypothesis and is normally not',
                        '               reported; it is shown so the df account for themselves.',
                    ]
                lines += [
                    '',
                    'Both come from emmeans::joint_tests. Neither is an error, and neither',
                    'means the model is wrong -- they are the design telling you which',
                    'questions it can answer. INTERACTION STRUCTURE above, when present,',
                    'names the cells that are empty.',
                    '',
                ]

            # Check for infinite df2 and add explanatory note
            has_inf_df = False
            if 'DF2' in at.columns:
                has_inf_df = bool(np.any(np.isinf(at['DF2'].astype(float).values)))
            if has_inf_df:
                lines += ['NOTE: df = Inf in ANOVA table',
                          '------------------------------']
                if isinstance(self.model, Lmer):
                    # A Gaussian LMM reaches asymptotic df only on request.
                    lines += [
                        'This is a linear mixed model, for which finite-sample df are',
                        'available (Kenward-Roger, Satterthwaite). They were not used because',
                        'df_method resolved to the asymptotic Wald test, which reports df = Inf',
                        'and a chi-square statistic. Set df_method to \'auto\', \'satterthwaite\'',
                        'or \'kenward-roger\' for finite-sample df.',
                        '',
                        'The two agree closely once the number of observations is large',
                        'relative to the number of parameters, and diverge when it is not.',
                        '',
                    ]
                else:
                    lines += [
                        'Finite-sample df methods (Kenward-Roger and Satterthwaite) are defined',
                        'only for linear mixed models (LMMs, distribution = normal); this package',
                        'uses Kenward-Roger when pbkrtest is available, else Satterthwaite. For',
                        'generalised linear mixed models (GLMMs) the likelihood is not quadratic',
                        'and neither method applies, so R\'s emmeans falls back to asymptotic',
                        'inference, yielding df = Inf and Wald chi-square tests.',
                        '',
                        'This is mathematically correct behaviour — not a software error.',
                        '',
                        'For comparison: MATLAB\'s fitglme also does not support these methods',
                        'for GLMMs. Instead it uses the finite approximation df2 = n - p, where',
                        'n is the number of observations and p is the number of fixed-effect',
                        'columns. Both approaches are approximations; the asymptotic (df = Inf)',
                        'method used here is the more principled one.',
                        '',
                    ]

        lines += self._slope_by_summary_lines()
        lines += self._variance_component_lines()
        lines += self._random_test_lines()
        lines += self._random_estimates_lines()
        lines += self._replication_lines()

        # --- Model-structure comparison (opt-in) ---
        mc = getattr(self, 'model_comparison_table', None)
        if mc is not None and len(mc):
            show = mc.copy()
            for c in ('logLik', 'AIC', 'BIC', 'dAIC'):
                if c in show.columns:
                    show[c] = show[c].map(lambda v: f'{v:.3f}')
            lines += ['MODEL STRUCTURE COMPARISON', '--------------------------',
                      show.to_string(index=False),
                      '  Maximum likelihood, same random effects throughout; lower AIC is better.']
            if (mc['fitted'] == '<-- fitted (same fit)').any():
                lines.append('  (same fit): your formula is written differently, but it is the same '
                             'model as this row.')
            elif 'your formula' in set(mc['Structure']):
                lines.append('  your formula: the fitted model, which is none of the structures '
                             'above.')
            lines += self._model_comparison_verdict(mc)
            lines += ['']

        # --- Post-hoc ---
        if self.posthoc_table is not None:
            ph = self.posthoc_table
            if hasattr(ph, 'to_pandas'):
                ph = ph.to_pandas()
            lines += ['POST-HOC PAIRWISE COMPARISONS', '-----------------------------']
            _primary = (self._compare_vars() or [None])[0]
            lines += self._posthoc_averaging_lines(_primary)
            if not self._clda_active():      # cLDA: per table, below
                lines += self._posthoc_family_lines(
                    self._posthoc_family_info.get(_primary))
            lines += self._posthoc_any_lines(ph)
            lines += [f'  Denominator df method: {self._df_method_label()}']
            lines += self._posthoc_scale_lines()
            lines += self._posthoc_effect_lines(ph)
            lines += ['']
            if self._clda_active():
                # Both tables: the group contrast and the change from baseline
                # answer different questions, and neither is secondary.
                lines += self._clda_posthoc_summary_lines()
                _n_blanked = 0
            else:
                _ph_show, _n_blanked = _blank_repeated_contrasts(
                    ph, self.options.x[0] if self.options.x else '')
                lines += [self._disp_cols(_bounded_p_table(_ph_show)).to_string(index=False), '']
            if _n_blanked:
                _f = self._disp(self.options.x[0])
                _by = [self._disp(b) for b in (self.options.x[1:] if self.options.x else [])
                       if b in ph.columns]
                lines += [
                    f'  Blank = same value as the row above it. The model has no interaction',
                    f'  between {_f} and ' + (' or '.join(_by) if _by else 'the other factors')
                    + f', so the {_f} contrast is the same in every',
                    '  cell by construction and is shown once; only the marginal means differ.',
                    f'  Add the interaction (options.interaction) to let it vary by cell.',
                    '',
                ]

            # Caution about the df approximation behind the fallback effect sizes.
            _ph_inf = False
            if 'df' in ph.columns:
                _ph_inf = bool(np.any(np.isinf(
                    pd.to_numeric(ph['df'], errors='coerce').to_numpy(dtype=float))))
            if _ph_inf:
                _smd_too = not np.isfinite(self._total_sd())
                lines += [
                    'NOTE: effect sizes for asymptotic contrasts (SMD, etaSqp)' if _smd_too
                    else 'NOTE: effect size for asymptotic contrasts (etaSqp)',
                    '---------------------------------------------------------',
                    'The pairwise tests above are asymptotic (df = Inf), so the standardized',
                    ('effect sizes — SMD (Cohen\'s d) and partial eta-squared (etaSqp) — cannot'
                     if _smd_too else
                     'effect size partial eta-squared (etaSqp) cannot'),
                    'be derived from the test df. They are computed from the contrast F = t^2',
                    'with the residual df n - p as the denominator (n observations, p fixed-',
                    'effect columns), matching the MATLAB kbstat / Paper 2 convention so they',
                    'are non-zero. CAUTION: n - p treats the repeated within-subject',
                    'observations as independent, so it overstates the degrees of freedom and',
                    'these effect sizes are correspondingly LIBERAL (approximate upper bounds).',
                    'Read them as rough magnitudes, not exact values; the p-values and EMMs',
                    'are unaffected.',
                    '',
                ]

        lines += self._interaction_contrast_lines()

        # --- What scaling was applied, and what it does not mean ---
        if self._scaled_covariates:
            lines += [
                'COVARIATE SCALING',
                '-----------------',
                '  The numeric covariates were centred and scaled to z-scores before',
                '  fitting (options.scale_covariates). This conditions the optimisation',
                '  and changes no result: a covariate that is not in an interaction has',
                '  its coefficient and its standard error divided by the same number, so',
                '  every F, t and p above is what the unscaled model gives. Estimated',
                '  marginal means are unaffected, being evaluated at the covariate means',
                '  either way. Data.csv keeps each covariate in its own units and adds',
                '  the fitted values beside it as <name>_scaled.',
                '',
            ]

        # --- Covariate terms computed from an expression ---
        if self._built_terms:
            lines += ['COVARIATE TERMS', '---------------']
            w = max(len(t.label) for t in self._built_terms)
            for t in self._built_terms:
                how = (f'power {t.power} of {t.var}, centred'
                       + (' (z-score)' if t.var in self._scaled_covariates else '')
                       if t.kind == 'power' else
                       f'computed from the raw values of {t.var}'
                       + (', then scaled' if t.column in self._scaled_covariates else ''))
                lines.append(f'  {t.label:<{w}}  fitted as {t.column}: {how}')
            if any(t.kind == 'power' for t in self._built_terms):
                lines += [
                    '  A power z^k is fitted with all lower powers of z, built from z',
                    '  centred at its mean. The lower-order terms are therefore slopes',
                    '  and curvatures at the mean of z, not at z = 0; the fit and the',
                    '  test of the highest power are the same either way. The VIF of a',
                    '  power is computed against the predictors outside its polynomial,',
                    '  since z, z^2, ... are correlated by construction.',
                ]
            lines += ['  Estimated marginal means hold each term column at its mean.', '']

        # --- Collinearity among the numeric fixed effects ---
        # Only when there is something to say. A table of VIFs near 1 is noise;
        # a term whose standard error is inflated several-fold is not, and
        # nothing else in the output hints at it -- the coefficients stay
        # unbiased, so the model looks healthy.
        # Every predictor, worst first: a reader comparing terms wants the whole
        # column, and a value below the flag is information too. Shown whenever
        # it could be computed, so an absent section means "fewer than two
        # numeric predictors" rather than an unstated all-clear.
        _vt = self.vif_table
        if _vt is not None and not _vt.empty:
            lines += ['COLLINEARITY (VIF)', '------------------']
            _show = _vt.sort_values('VIF', ascending=False).copy()
            _w = max(9, *(len(self._disp(v)) for v in _show['variable']))
            # Without a grouping factor every row is its own unit, so 'indep.'
            # only repeats n and 'varies' has nothing to say: drop both rather
            # than print an empty column.
            _grouped = bool(_show['varies'].astype(str).str.strip().any())
            _head = f'  {"variable":<{_w}} {"VIF":>8} {"SE x":>6} {"n":>6}'
            lines += [_head + (f' {"indep.":>7}  {"verdict":<11} varies'
                               if _grouped else f'  {"verdict"}')]
            for _r in _show.itertuples():
                _row = (f'  {self._disp(_r.variable):<{_w}} {_r.VIF:8.1f} '
                        f'{_r.SE_factor:5.1f}x {_r.n:6d}')
                lines += [_row + (f' {_r.n_indep:7d}  {_r.verdict:<11} {_r.varies}'
                                  if _grouped else f'  {_r.verdict}')]
            if self._vif_flagged() is not None:
                lines += [
                    '',
                    '  A predictor nearly determined by the others cannot be estimated',
                    '  precisely. The coefficients stay unbiased and the fit is unaffected,',
                    '  but the standard error of a flagged term is inflated by the factor',
                    '  in the SE column, so its own p-value should not be read as an',
                    '  effect. Terms that are not collinear keep their precision.',
                    '',
                    '  Read the VIF together with n: the standard error depends on both,',
                    '  so a large VIF matters less when there is plenty of data and more',
                    '  when there is not. Where a grouping factor is present, "indep." is',
                    '  the count that actually carries the information -- a predictor',
                    '  constant within each subject is estimated from the subjects, not',
                    '  from the rows.',
                ]
            lines += [
                f'  Bands: < {_VIF_FLAG:g} OK, {_VIF_FLAG:g}-{_VIF_SEVERE:g} concerning, '
                f'> {_VIF_SEVERE:g} severe. Conventional rules of thumb,',
                '  not tests: what matters is whether the resulting standard error is',
                '  too wide for the question, so a high VIF on a nuisance covariate is',
                '  far less troubling than one on the term under test.',
                '',
            ]

        # --- Across-variable multiplicity ---
        # A second axis of multiplicity, invisible from inside a single model:
        # every p-value in this file is corrected (at most) within this model,
        # while the run tested several dependent variables. Stated whether or not
        # y_correction is set, so the scope of every p-value above is on the page.
        if self._n_y > 1:
            _n = self._n_y
            lines += ['MULTIPLE DEPENDENT VARIABLES', '----------------------------',
                      f'  This run fits {_n} dependent variables, each in its own model.']
            if self.options.y_correction == 'none':
                lines += [
                    '  The p-values above are corrected only within this model. Nothing',
                    f'  is corrected across the {_n} variables (y_correction=\'none\'), so the',
                    '  chance of at least one false positive grows with their number.',
                    "  Set y_correction to 'bonferroni', 'holm', 'FDR' or 'FDR_correlated'",
                    '  if you want to read the variables as one family.',
                    '',
                ]
            else:
                lines += [
                    f'  Their omnibus p-values are additionally corrected across the {_n}',
                    f"  variables with y_correction='{self.options.y_correction}', one family per model",
                    f"  term. Those adjusted values are in {self._table_file('MultipleComparisons')}; the",
                    '  tables above show the within-model values.',
                    '',
                ]

        # --- Trend components of the ordered variables ---
        for B, tr in (getattr(self, 'trend_results', None) or {}).items():
            title = f'TREND ACROSS {self._disp(B)} (options.ordered)'
            t = tr['table'].copy()
            for c in ('estimate', 'SE', 'CI_low', 'CI_high', 'stat'):
                t[c] = t[c].round(4)
            t['df2'] = t['df2'].round(2)
            lines += [title, '-' * len(title),
                      '  Levels (positions): ' + ', '.join(
                          f'{l} ({p:g})' for l, p in zip(tr['order'], tr['positions'])),
                      _bounded_p_table(t).to_string(index=False),
                      '  Contrasts on the estimated marginal means'
                      + (' (link scale)' if self._family() != 'gaussian' else '') + '.',
                      '  linear: change per unit of position (per step when the positions',
                      '  are ranks). quadratic and cubic are orthogonal polynomial contrasts',
                      '  in contrast units: read them by their tests. The components are',
                      '  planned and orthogonal and are not corrected for multiplicity.']
            if tr['partners']:
                lines += [f'  {self._disp(B)} interacts with '
                          f'{", ".join(self._disp(f) for f in tr["partners"])}, so the',
                          '  trend is also given within each cell; the "all" rows average',
                          '  over a pattern that may differ between the cells.']
            lines.append('')

        # --- Level-wise profile ---
        pa = getattr(self, 'profile_across_result', None)
        if pa:
            lines += ['LEVEL-WISE PROFILE', '------------------',
                      f'  Ordered factor    : {pa["factor"]} '
                      f'(levels: {", ".join(pa["order"])}; positions: '
                      f'{", ".join(str(p) for p in pa["positions"])})',
                      f'  Profiled factor(s): '
                      f'{", ".join(pa["partners"]) if pa["partners"] else "(none — factor is not in an interaction; profile is flat)"}',
                      '']
            for A, tbl in (pa.get('per_level') or {}).items():
                t = tbl.to_pandas() if hasattr(tbl, 'to_pandas') else tbl
                lines += [f'  Layer 1 — {A} contrast within each {pa["factor"]} level:',
                          t.to_string(index=False), '']
            if pa.get('trend') is not None:
                lines += ['  Layer 2 — trend across levels (focused linear trend vs factor omnibus):',
                          pa['trend'].to_string(index=False), '']

        # --- Diagnostics note ---
        _resid = getattr(self, '_resid_label', None)
        _struct = getattr(self, '_struct_resid_label', None)
        if _resid:
            _ns = getattr(self, '_resid_nsim', None)
            _sims = f' ({_ns} simulations)' if _ns else ''
            lines += ['DIAGNOSTICS', '-----------',
                      f'  Distribution panels (histogram, Q-Q): {_resid}{_sims}.']
            _sr = getattr(self, '_spread_ratio_value', None)
            if _sr is not None:
                lines.append(
                    f'  Residual spread ratio (top vs bottom third of fitted '
                    f'values): {_sr:.2f}')
                lines.append(
                    '  1 is constant spread; well above it is the fan of '
                    'heteroscedasticity. Measured on the residuals plotted '
                    'above, so it')
                lines.append(
                    '  compares fits of the same family, not one family '
                    'against another.')
            if _struct and _struct != _resid:
                lines.append(f'  Structure panels (residuals-vs-fitted, lagged, scale-location): {_struct}.')
            lines += self._binomial_dispersion_lines()
            if _resid.startswith('DHARMa'):
                lines += [
                    '  DHARMa quantile residuals are ~N(0, 1) under a correctly specified',
                    '  model for any distribution family, so both panels are valid normality',
                    '  checks even for non-Gaussian GLMMs.',
                ]
                _cap = np.asarray(getattr(self, '_resid_capped', []), dtype=bool)
                if _cap.size and _cap.any():
                    _nc, _nt = int(_cap.sum()), int(_cap.size)
                    lines += [
                        f'  {_nc} of {_nt} observations ({100.0 * _nc / _nt:.2f}%) are left out of the'
                        ' histogram and',
                        '  Q-Q because they fell outside the range simulated for those two panels.',
                    ]
                lines.append('')
            elif getattr(self, '_resid_skip_reason', None):
                import textwrap as _tw
                lines += _tw.wrap(
                    f'(DHARMa quantile residuals were skipped: '
                    f'{self._resid_skip_reason}. These residuals can be mildly '
                    f'skewed for non-Gaussian families even when the model is '
                    f'correct.)', width=70,
                    initial_indent='  ', subsequent_indent='  ')
            else:
                lines += [
                    '  (DHARMa was unavailable; these residuals can be mildly skewed for',
                    '  non-Gaussian families even when the model is correct.)',
                ]
            lines.append('')

        lines += self._effect_label_key()

        # --- Significance key ---
        lines += _sig_key(self.options.alpha, self.options.alpha_stars) + ['', sep]

        return '\n'.join(lines)

    def _interaction_contrast_lines(self):
        """The Summary.txt block for the interaction contrasts."""
        tbl = getattr(self, 'posthoc_interaction', None)
        if tbl is None or not len(tbl):
            return []
        info = self._posthoc_interaction_info or []
        A, B = (info[0]['term'].split(':') if info else ['A', 'B'])
        a, b = self._disp(A), self._disp(B)
        lines = ['INTERACTION CONTRASTS (differences of differences)',
                 '--------------------------------------------------',
                 f'  Each row is ({a}_1 - {a}_2 at {b}_2) - ({a}_1 - {a}_2 at {b}_1),',
                 f'  as written out in the contrast column: how much the {a} difference',
                 f'  changes from {b}_1 to {b}_2, so a positive diff is an increase.',
                 '  Other factors are averaged over, as in the ANOVA row of the term; with',
                 '  2 x 2 levels the single contrast is that row\'s test (t^2 = F), and its',
                 '  CI is the confidence interval of the interaction effect itself.',
                 '  Each term is one family for the correction.']
        for i in info:
            if i.get('adjust'):
                lines.append(f'  {self._disp(i["term"])}: {i["adjust"]} (pCorr).')
        if 'diffCI' in tbl.columns:
            lines.append(f'  diffCI is the unadjusted {self._ci_pct()}% CI; it matches p, not pCorr.')
        elif 'ratioCI' in tbl.columns:
            lines.append('  ratio = exp(estimate): a ratio of ratios; ratioCI is unadjusted and '
                         'matches p, not pCorr.')
        if 'estimate' in tbl.columns:
            lines.append('  estimate and SE are on the scale the model is fitted on; diff is '
                         'the same difference of differences on the response scale.')
        show = tbl.copy()
        for c in ('diff', 'ratio', 'estimate', 'SE', 't'):
            if c in show.columns:
                show[c] = show[c].astype(float).round(3)
        lines += ['  Three-way and higher interactions are not broken down; the ANOVA',
                  '  gives their etaSqp with its CI.', '',
                  self._disp_cols(_bounded_p_table(self._disp_vals(show, 'Term'))).to_string(index=False), '']
        return lines

    def _effect_label_key(self) -> list:
        """The effectSize labels' ranges, for the measures this Summary uses:
        partial eta^2 for the ANOVA (and the test of the mean), Cohen's d for
        a Gaussian post-hoc table. A GLMM's post-hoc labels come from eta^2."""
        cols = []
        if self.anova_table is not None:
            cols.append(('partial eta^2', _ETA_ANCHORS))
        if (self.posthoc_table is not None and len(self.posthoc_table)
                and self._family() == 'gaussian'):
            cols.append(("Cohen's d", _D_ANCHORS))
        if not cols:
            return []
        scheme = self.options.effect_labels
        def ranges(anchors):
            e = [f'{x:g}' for x in _cohen_edges(anchors, scheme)]
            return ([f'< {e[0]}'] + [f'{a} to {b}' for a, b in zip(e, e[1:])]
                    + [f'>= {e[-1]}'])
        table = [ranges(a) for _, a in cols]
        w = [max(len(h), *(len(r) for r in rs)) + 3 for (h, _), rs in zip(cols, table)]
        head = '  ' + ' ' * 17 + ''.join(h.ljust(wi) for (h, _), wi in zip(cols, w))
        rows = ['  ' + lab.ljust(17) + ''.join(rs[i].ljust(wi) for rs, wi in zip(table, w))
                for i, lab in enumerate(_cohen_labels(scheme))]
        import textwrap
        anchors = '; '.join(f"{h} {' / '.join(f'{x:g}' for x in a)}" for h, a in cols)
        if scheme == 'cohen':
            how = ("are their lower thresholds (effect_labels = 'cohen'; "
                   "'centred' gives seven bins centred on them).")
        else:
            how = ("are the centres of their bins, not lower thresholds "
                   "(effect_labels = 'centred'; 'cohen' uses them as thresholds).")
        note = textwrap.wrap(
            f"Cohen's small / medium / large values ({anchors}) {how} Ranges "
            'include the lower bound and apply to the absolute value. See '
            'STATISTICAL_NOTES.md.',
            width=70, initial_indent='  ', subsequent_indent='  ')
        return (['EFFECT SIZE LABELS', '------------------', head.rstrip()]
                + [r.rstrip() for r in rows] + note + [''])

    def _intercept_test_lines(self) -> list:
        """Summary section for an intercept-only model: the mean and its test."""
        it = self.intercept_test
        yu = self.options.y_units
        if isinstance(yu, (list, tuple)):
            yu = yu[0] if len(yu) == 1 else ''
        unit = f' {yu}' if isinstance(yu, str) and yu.strip() not in ('', '1') else ''
        has_re = bool(self._id_groups())
        inf_df = not np.isfinite(it['df'])
        stat = (f"z = {it['t']:.3f}" if inf_df else f"t({it['df']:.4g}) = {it['t']:.3f}")
        tv = self.options.test_value
        if tv is not None:
            against = f'{tv:g}{unit} (options.test_value)'
        elif self.options.y_transform or self._family() != 'gaussian':
            against = (f'0 on the fitted scale, i.e. {it["null_resp"]:.4g}{unit} '
                       'on the scale of y')
        else:
            against = f'0{unit}'
        lines = ['TEST OF THE MEAN (intercept-only model)',
                 '---------------------------------------',
                 f"  Mean (EMM) [{self._ci_pct()}% CI] : {it['mean']:.4g}{unit} "
                 f"[{it['ci_low']:.4g}, {it['ci_high']:.4g}]",
                 f'  Tested against      : {against}',
                 f"  Test                : {stat}, {_p_text(it['p'])}"]
        if np.isfinite(it['d']):
            lines.append(f"  Cohen's d           : {it['d']:.3f} "
                         f"({_d_label(it['d'], self.options.effect_labels)})")
        lines += [f'  Denominator df method: {self._df_method_label()}', '']
        if not has_re and self._family() == 'gaussian' and not self.options.y_transform:
            lines += ['  The model has no predictor, so its only coefficient is the mean:',
                      '  y = b0 + e. Testing b0 is the one-sample t-test.']
        elif has_re:
            lines += ['  The model has no predictor, so its only fixed coefficient is the',
                      '  mean: y = b0 + u + e, with u the random intercept. The test',
                      '  counts the grouping units, not the rows, as the replicates, so',
                      '  several values per unit do not inflate it.']
        else:
            lines += ['  The model has no predictor, so its only coefficient is the mean,',
                      '  tested on the scale the model is fitted on.']
        if tv is None:
            lines += ['  Set options.test_value to test against another value.']
        if self._family() == 'gaussian':
            lines += ["  Cohen's d is the distance from the tested value in units of the",
                      '  total SD of y' + (' (all variance components plus the residual)'
                                            if has_re else '')
                      + (', on the transformed scale.' if self.options.y_transform else '.')]
        lines.append('')
        return lines

    def _variance_component_lines(self) -> list:
        """Summary section: variance per random term and residual, and the ICC
        where the random part is intercepts only."""
        vc = self._variance_components()
        if not vc:
            return []
        total = sum(v for _, _, v in vc)
        has_resid = vc[-1][0] == 'Residual'
        glmm = isinstance(self.model, GlmmTMB)
        pct = glmm and self._fitted_link() == 'log'
        w = max(8, *(len(self._disp_term(g)) for g, _, _ in vc))
        tw = max(12, *(len(self._disp_term(t)) for _, t, _ in vc))
        lines = ['VARIANCE COMPONENTS', '-------------------',
                 f'  {"group":<{w}}  {"term":<{tw}} {"variance":>10} {"SD":>9}'
                 + (f' {"SD %":>7}' if pct else '') + (f' {"share":>7}' if has_resid else '')]
        for g, term, v in vc:
            lines.append(f'  {self._disp_term(g):<{w}}  {self._disp_term(term):<{tw}} {v:10.4g} '
                         f'{np.sqrt(v):9.4g}'
                         + (f' {100 * (np.exp(np.sqrt(v)) - 1):6.1f}%' if pct else '')
                         + (f' {v / total:7.1%}' if has_resid else ''))
        if glmm:
            fam, link = self._family(), self._fitted_link()
            note = f'Variances are on the {link} (link) scale. '
            if pct:
                note += ('SD %: 100 (exp(SD) - 1), how much larger the response of a group one '
                         'SD above average is (one SD below: 100 (1 - exp(-SD)) smaller). ')
            if has_resid and fam == 'Gamma':
                note += ('The residual is the variance of log y around its mean for a gamma '
                         'with this dispersion, trigamma(1 / sigma^2); shares and ICCs are '
                         'on the log scale. ')
            elif has_resid:
                note += (f'The residual is that of the latent variable the {link} link implies, '
                         'fixed, not estimated; shares and ICCs are on that latent scale. ')
            else:
                note += (f'The {fam} family has no residual variance on this scale that does '
                         'not depend on the mean, so no shares or ICC are given. ')
            lines += textwrap.wrap(note.strip(), width=72, initial_indent='  ',
                                   subsequent_indent='  ')
        intercepts_only = all(t in ('(Intercept)', '') for _, t, _ in vc)
        # A term that crosses the grouping factor with a fixed factor
        # (subject:condition) is an individual-response term, not a nested
        # rater or occasion, and the ICC wording below would misdescribe it.
        _xf = set(self.options.x or [])
        crossed_fixed = [g for g, _, _ in vc
                         if g != 'Residual' and set(g.split(':')) & _xf]
        if not has_resid:
            pass
        elif crossed_fixed:
            cell = self._cell_icc_lines(crossed_fixed, vc)
            lines += cell or textwrap.wrap(
                'No ICC: ' + ', '.join(crossed_fixed) + ' cross' + ('es' if len(crossed_fixed) == 1 else '')
                + ' the grouping factor with a fixed factor, a term for individual responses, '
                'for which no single ICC is standard. The shares say how the variance divides.',
                width=72, initial_indent='  ', subsequent_indent='  ')
        elif intercepts_only and total > 0:
            adjusted = not self._intercept_only()
            var = {g: v for g, _, v in vc if g != 'Residual'}
            # nested terms (subject:rater, from subject/rater): two values of the same
            # rater within a subject share the subject's variance as well
            parents = {g: [p for p in g.split(':') if p in var] for g in var if ':' in g}
            nested = {g: ps for g, ps in parents.items() if ps}
            for g, v in var.items():
                label = self._disp(g)
                if g in nested:
                    v += sum(var[p] for p in nested[g])
                    label += ', incl. ' + ', '.join(self._disp(p) for p in nested[g])
                lines.append(f'  ICC ({label})' + (' adjusted' if adjusted else '')
                             + f' : {v / total:.3f}')
            n_groups = len(var)
            lines += ['  The ICC is the share of the variance that lies between the units',
                      '  of the grouping factor: 0 means they do not differ, 1 means all',
                      '  values within a unit are equal.']
            if nested:
                lines += ['  With a nested factor, e.g. subject:rater (each rater measures',
                          '  within a subject), ICC (subject) is the similarity of values',
                          '  from different raters of the same subject (inter-rater); the',
                          '  ICC incl. subject is that of values from the same rater of the',
                          '  same subject (test-retest).']
            elif n_groups > 1:
                lines += ['  With crossed grouping factors, e.g. subjects and raters, the',
                          "  subjects' ICC is the agreement ICC, ICC(2,1): a rater's constant",
                          '  offset counts as error.']
            elif adjusted:
                lines += ['  With the rater (or occasion) as a fixed factor, this is the',
                          '  consistency ICC, ICC(3,1): a constant offset of a rater does',
                          '  not count as error.']
            else:
                lines += ['  With one grouping factor and no fixed effects it is the one-way',
                          '  ICC, ICC(1,1): the reliability of a single measurement, with any',
                          '  rater or occasion differences counted as error.']
            if adjusted:
                lines += ['  "adjusted": computed after the fixed effects, so it describes',
                          '  the variance they leave unexplained.']
        else:
            lines += ['  No ICC: with random slopes the share of a grouping factor depends',
                      '  on the value of the slope variable.']
        if self.options.y_transform:
            lines += ['  Variances are on the transformed scale (y_transform).']
        if isinstance(self.model, Clmm):
            lines += textwrap.wrap(
                'Variances are on the latent scale of the ordinal model; the residual '
                f'is fixed by the {self.model.link} link '
                + {'logit': '(pi^2 / 3), ', 'probit': '(1), '}.get(self.model.link, '(pi^2 / 6), ')
                + 'not estimated.', width=72, initial_indent='  ', subsequent_indent='  ')
        lines.append('')
        return lines

    def _cell_icc_lines(self, crossed, vc) -> list:
        """Cell ICC of subject:condition terms with repeated values per cell.

        sigma2_cell / (sigma2_cell + sigma2_residual) is the share of a single
        value's variance (beyond the subject's own level) that is a stable
        per-subject condition response rather than trial noise. It decides
        whether the term can be estimated at all: at 0 the fit is singular and
        the model on the cell means is the safe test (see SINGULAR FIT); above
        0 the raw values with the term give the means' test for equal cell
        sizes and weight unequal ones correctly. Only for gaussian lmer fits,
        where the residual is on the scale of y; [] otherwise, and the caller
        keeps its plain "No ICC" note.
        """
        if self._family() != 'gaussian' or not isinstance(self.model, Lmer):
            return []
        var = {g: v for g, t, v in vc if t in ('(Intercept)', '')}
        resid = var.get('Residual')
        if not resid:
            return []
        try:
            data = self._fit_data()
        except Exception:
            data = self.data
        wrap = dict(width=72, initial_indent='  ', subsequent_indent='  ',
                    break_on_hyphens=False)
        lines = []
        for g in crossed:
            parts = g.split(':')
            if g not in var or data is None or not all(p in data.columns for p in parts):
                continue
            sizes = data.groupby(parts, observed=True).size()
            k = float(sizes.mean())
            if k <= 1:
                continue
            icc = var[g] / (var[g] + resid)
            rel = k * icc / (1 + (k - 1) * icc)
            lines.append(f'  Cell ICC ({g}) : {icc:.3f}  ({k:.3g} values per cell, '
                         f'mean reliability {rel:.2f})')
            unit = [q for q in parts if q not in set(self.options.x or [])]
            if icc < 1e-6:
                text = ('Cell ICC 0: the cells differ no more than trial noise, so this '
                        'term cannot be estimated. Average per '
                        f'{" and ".join(parts)} (see SINGULAR FIT).')
            else:
                eq = sizes.nunique() == 1
                text = ('The share of a single value\'s variance that is a stable response of '
                        f'each {" x ".join(unit)} to the condition, not trial noise. Above 0, '
                        'so the raw values with this term are justified: '
                        + ('with equal cell sizes they give the same test as the cell means.'
                           if eq else 'with unequal cell sizes they weight the cells '
                           'correctly, which averaging does not.'))
            lines += textwrap.wrap(text, **wrap)
        return lines

    def _re_engine(self):
        """'lmer' or 'glmmTMB' for a fitted model with random effects, else None."""
        if isinstance(self.model, Lmer):
            return 'lmer'
        if isinstance(self.model, GlmmTMB) and getattr(self.model, 'r_model', None) is not None:
            return 'glmmTMB' if _ranef.split_random(str(self.model.formula))[2] else None
        return None

    def _glmm_residual_variance(self):
        """The link-scale residual variance of a glmmTMB family, or None.

        Gamma with a log link: the variance of log y given its mean,
        trigamma(shape), shape = 1 / sigma^2 in glmmTMB's parametrisation
        (sigma is the coefficient of variation) -- the distribution-specific
        variance of Nakagawa, Johnson & Schielzeth (2017), exact for the gamma,
        where their lognormal approximation log(1 + sigma^2) is not. Binomial:
        the variance of the latent logistic (pi^2 / 3) or normal (1)
        distribution the link implies. Every other family has none that does
        not depend on the mean, and a dispersion model makes the gamma's
        depend on the cell, so then there is no single residual.
        """
        family, link = self._family(), self._fitted_link()
        if family == 'Gamma' and link == 'log' and not getattr(self, '_dispformula_used', ''):
            try:
                sigma = float(ro.r('sigma')(self.model.r_model)[0])
                return float(ro.r('trigamma')(1.0 / sigma ** 2)[0])
            except Exception:
                return None
        if family == 'binomial':
            return {'logit': np.pi ** 2 / 3, 'probit': 1.0,
                    'cloglog': np.pi ** 2 / 6}.get(link)
        return None

    def _random_effects_table(self):
        """RandomEffects.csv: variance and SD per random term on the link
        scale; for a log link the SD as a percentage, 100 (exp(SD) - 1): a
        group one SD above average has a response that much larger; and the
        share of the total where a residual exists."""
        vc = self._variance_components()
        if not vc:
            return None
        has_resid = vc[-1][0] == 'Residual'
        total = sum(v for _, _, v in vc)
        df = pd.DataFrame({'group': [g for g, _, _ in vc], 'term': [t for _, t, _ in vc],
                           'variance': [v for _, _, v in vc]})
        df['SD'] = np.sqrt(df['variance'])
        if self._fitted_link() == 'log':
            df['SD_percent'] = 100 * (np.exp(df['SD']) - 1)
        if has_resid and total > 0:
            df['share'] = df['variance'] / total
        return df

    def _random_effects_outputs(self):
        """Variance table always; the tests and per-group estimates on request."""
        try:
            self.random_effects_table = self._random_effects_table()
        except Exception as exc:
            warnings.warn(f'Variance components could not be extracted ({exc}).', stacklevel=2)
            self.random_effects_table = None
        o = self.options
        if not (o.random_test or o.random_estimates):
            return
        if self._re_engine() is None:
            warnings.warn('random_test and random_estimates need a model with random '
                          'effects (options.id, or a formula with (1 | group)); ignored.',
                          stacklevel=2)
            return
        if o.random_test:
            self.random_test_table = self._random_test()
        if o.random_estimates:
            self.random_estimates = self._random_estimates_compute()

    def _fit_data(self):
        """The rows the model was fitted on (flagged outliers left out)."""
        data = self.data
        if 'is_outlier' in data.columns:
            data = data[~data['is_outlier']]
        return data

    def _random_term_names(self, terms):
        out = []
        for t in terms:
            if t['group'] not in out:
                out.append(t['group'])
        return out

    def _unknown_random_term(self, option, name, available):
        return ValueError(
            f"options.{option}: {name!r} is not a random term of the model. Its random "
            f"terms are: {', '.join(available)}. Write a term as in the formula, e.g. "
            f"'subject:condition'; the order of the factors does not matter.")

    def _random_test(self):
        """Likelihood-ratio test of each requested set of random terms.

        The reduced model is the fitted formula without those terms, fitted on
        the same rows. lmer: REML in both, which is valid because the fixed
        part is identical and less biased than ML (lmerTest::ranova does the
        same; anova(refit = FALSE) agrees); a model left without random terms
        is fitted by lm, whose REML likelihood is comparable. glmmTMB: ML.
        """
        engine = self._re_engine()
        r_obj = self.model.r_model if engine == 'glmmTMB' else getattr(
            self.model, 'r_model', getattr(self.model, 'model_obj', None))
        lhs, fixed, terms = _ranef.split_random(str(self.model.formula))
        available = self._random_term_names(terms)
        have = {_ranef.group_key(g) for g in available}
        reqs = ([[g] for g in available] if self.options.random_test == 'all'
                else self.options.random_test)
        for req in reqs:
            for name in req:
                if _ranef.group_key(name) not in have:
                    raise self._unknown_random_term('random_test', name, available)
        vc = self._variance_components() or []
        has_resid = bool(vc) and vc[-1][0] == 'Residual'
        total = sum(v for _, _, v in vc)
        total_random = sum(v for g, _, v in vc if g != 'Residual')

        import rpy2.robjects.pandas2ri as p2ri
        from rpy2.robjects import default_converter
        from rpy2.robjects.conversion import localconverter
        with localconverter(default_converter + p2ri.converter):
            ro.globalenv['._kbstat_rt_data'] = self._fit_data()
        ll = ro.r('function(m, reml) { l <- if (is.na(reml)) logLik(m) else logLik(m, REML = reml); '
                  'c(as.numeric(l), attr(l, "df"), nobs(m)) }')
        reml = (bool(ro.r('lme4::isREML')(r_obj)[0]) if engine == 'lmer' else None)
        full = np.array(ll(r_obj, ro.NA_Logical if reml is None else reml))
        # A fit that did not converge has no usable likelihood. TMB can return
        # a finite logLik from a failed optimisation, so glmmTMB's own
        # convergence code is checked too, not only finiteness.
        conv = ro.r('function(m) if (inherits(m, "glmmTMB")) '
                    'as.integer(m$fit$convergence) else 0L')
        if not np.isfinite(full[0]) or int(conv(r_obj)[0]) != 0:
            warnings.warn('random_test: the full model has no valid log-likelihood (it '
                          'did not converge); no term was tested.', stacklevel=2)
            self._random_test_reml = bool(reml)
            return None
        rows = []
        failed = []
        for req in reqs:
            keys = {_ranef.group_key(n) for n in req}
            kept = [t for t in terms if _ranef.group_key(t['group']) not in keys]
            f0 = _ranef.assemble(lhs, fixed, kept)
            try:
                if engine == 'lmer':
                    rf = 'TRUE' if reml else 'FALSE'
                    if kept:
                        m0 = ro.r(f'lme4::lmer({f0}, data = ._kbstat_rt_data, REML = {rf})')
                    else:
                        m0 = ro.r(f'lm({f0}, data = ._kbstat_rt_data)')
                    red = np.array(ll(m0, reml))
                else:
                    mdl = self.model
                    disp = f', dispformula = {mdl.dispformula}' if mdl.dispformula else ''
                    w = f', weights = `{mdl.weights}`' if mdl.weights else ''
                    n = int(mdl.max_iterations)
                    m0 = ro.r(f'suppressWarnings(glmmTMB::glmmTMB({f0}, data = ._kbstat_rt_data, '
                              f'family = {mdl._family_expr()}{disp}{w}, control = '
                              f'glmmTMB::glmmTMBControl(optCtrl = list(iter.max = {n}, '
                              f'eval.max = {n}))))')
                    red = np.array(ll(m0, ro.NA_Logical))
            except Exception as exc:
                warnings.warn(f"random_test: the model without {' + '.join(req)} could not "
                              f"be fitted ({exc}); left out.", stacklevel=2)
                failed.append(' + '.join(req))
                continue
            # A NaN logLik would pass through max(0, ...) as LR = 0, p = 1: a
            # failed refit reported as "no evidence for the term".
            if not np.isfinite(red[0]) or int(conv(m0)[0]) != 0:
                warnings.warn(f"random_test: the model without {' + '.join(req)} did not "
                              "converge (no valid log-likelihood); left out, not reported "
                              "as p = 1.", stacklevel=2)
                failed.append(' + '.join(req))
                continue
            if red[2] != full[2]:
                warnings.warn(f"random_test: the model without {' + '.join(req)} uses "
                              f"{int(red[2])} rows, the full model {int(full[2])}; the "
                              "likelihoods are not comparable. Left out.", stacklevel=2)
                continue
            lr = max(0.0, 2 * (full[0] - red[0]))
            dfree = int(round(full[1] - red[1]))
            vrows = [v for g, _, v in vc if g != 'Residual' and _ranef.group_key(g) in keys]
            nvar = len(vrows)
            p_naive = float(stats.chi2.sf(lr, dfree)) if dfree > 0 else float('nan')
            p = _ranef.chibar_p(lr, nvar) if nvar == dfree and nvar > 0 else float('nan')
            var = float(sum(vrows))
            base = total if has_resid else total_random
            rows.append({'terms': ' + '.join(req), 'df': dfree, 'variances': nvar,
                         'logLik_full': full[0], 'logLik_reduced': red[0], 'LR': lr,
                         'p_naive': p_naive, 'p': p, 'variance': var,
                         'share': var / base if base > 0 else float('nan'),
                         'share_of': 'total' if has_resid else 'random'})
        self._random_test_reml = bool(reml)
        self._random_test_failed = failed
        return pd.DataFrame(rows) if rows else None

    def _random_estimates_compute(self):
        """Conditional modes per requested term, and each unit's own contrasts
        where the term crosses the unit with fixed factors."""
        engine = self._re_engine()
        r_obj = self.model.r_model if engine == 'glmmTMB' else getattr(
            self.model, 'r_model', getattr(self.model, 'model_obj', None))
        md = _ranef.modes(r_obj, engine)
        groups = list(dict.fromkeys(md['group']))
        reqs = ([[g] for g in groups] if self.options.random_estimates == 'all'
                else self.options.random_estimates)
        z = float(stats.norm.ppf(1 - self.options.alpha / 2))
        log_link = self._fitted_link() == 'log'
        covs = list(self.options.covariate or [])
        xf = [f for f in (self.options.x or []) if f not in covs and f in self.data.columns]
        out = {}
        for (name,) in reqs:
            key = _ranef.group_key(name)
            match = [g for g in groups if _ranef.group_key(g) == key]
            if not match:
                raise self._unknown_random_term('random_estimates', name, groups)
            g = match[0]
            sel = md[md['group'] == g].reset_index(drop=True)
            vars_ = g.split(':')
            parts = sel['level'].str.split(':')
            tab = pd.DataFrame()
            if (parts.str.len() == len(vars_)).all():
                for i, v in enumerate(vars_):
                    tab[v] = parts.str[i]
            else:
                tab['level'] = sel['level']
            tab['term'] = sel['term']
            tab['estimate'] = sel['estimate']
            tab['SD'] = sel['SD']
            tab['CI_low'] = sel['estimate'] - z * sel['SD']
            tab['CI_high'] = sel['estimate'] + z * sel['SD']
            if log_link:
                for c, src in (('ratio', 'estimate'), ('ratio_low', 'CI_low'),
                               ('ratio_high', 'CI_high')):
                    tab[c] = np.exp(tab[src])
            entry = {'modes': tab, 'contrasts': None, 'fig': None}
            unit = [v for v in vars_ if v not in xf]
            cellf = [v for v in vars_ if v in xf]
            if unit and cellf:
                try:
                    _, ct = _ranef.combined(r_obj, engine, g, unit, xf)
                except Exception as exc:
                    warnings.warn(f"random_estimates: no per-{':'.join(unit)} contrasts for "
                                  f"{g} ({exc}).", stacklevel=2)
                    ct = None
                if ct is not None and len(ct):
                    ct['random'] = ct['estimate'] - ct['fixed']
                    ct['CI_low'] = ct['estimate'] - z * ct['SE']
                    ct['CI_high'] = ct['estimate'] + z * ct['SE']
                    if log_link:
                        for c, src in (('ratio', 'estimate'), ('ratio_low', 'CI_low'),
                                       ('ratio_high', 'CI_high'), ('ratio_fixed', 'fixed')):
                            ct[c] = np.exp(ct[src])
                        # The label names what the plot and the ratio columns
                        # show; estimate/fixed/SE stay on the log scale, where
                        # the ratio is a difference.
                        ct['contrast'] = ct['contrast'].str.replace(' - ', ' / ', regex=False)
                    lead = unit + ['factor', 'contrast', 'by', 'fixed', 'random', 'estimate',
                                   'SE', 'CI_low', 'CI_high']
                    ct = ct[lead + [c for c in ct.columns if c not in lead]]
                    entry['contrasts'] = ct
                    entry['unit'] = unit
                    fig = _ranef.forest_figure(
                        ct, unit, log_link,
                        f"{self._disp(self.options.y if isinstance(self.options.y, str) else '')}"
                        f": each {':'.join(unit)}'s own contrast ({g}), "
                        f"{100 * (1 - self.options.alpha):g}% interval")
                    self._show_fig(fig)
                    entry['fig'] = fig
            out[g] = entry
        return out

    def _replication(self):
        """Each unit's contrast in one repeat against the same contrast in the
        other (options.replication), with the Pearson r across units.

        The contrast is formed within a repeat (a day), so whatever shifts a
        unit's whole day (a subject:date effect) cancels from it, and the two
        repeats' contrasts share no measurement: their noise is independent,
        and any correlation between them is the stable part of the individual
        response. The test is across units, so its n is the number of units;
        it is a valid test of "do individual responses replicate", unlike a
        per-unit test on strides. Computed from the data, not the model,
        which it only asks for the scale (ratio under a log link).
        """
        o = self.options
        rf = str(o.replication).strip()
        data = self._fit_data()
        y = o.y if isinstance(o.y, str) else ''
        if rf not in data.columns:
            raise ValueError(f"options.replication = {rf!r} is not a column of the data.")
        ids = self._id_vars()
        if not ids:
            raise ValueError("options.replication needs options.id (or a random term in the "
                             "formula): the units whose responses are compared across repeats.")
        unit = ids[0]
        covs = list(o.covariate or [])
        factors = [f for f in (o.x or []) if f not in covs and f != rf and f in data.columns]
        if not factors:
            raise ValueError("options.replication needs a factor in x besides the repeat "
                             f"factor {rf!r}: the conditions whose contrast is compared.")
        F, by = factors[0], factors[1:]
        reps = [l for l in self._levels_in_order(data, rf)]
        if len(reps) != 2:
            raise ValueError(f"options.replication: {rf!r} has {len(reps)} levels "
                             f"({', '.join(map(str, reps))}); it needs exactly two, the two "
                             "repeats of the same conditions.")
        log_scale = (self._fitted_link() == 'log'
                     or str(o.y_transform or '').strip().lower().startswith('log'))
        # Measurement means: every row of a unit x condition x by x repeat cell.
        cell = data.groupby([unit, F] + by + [rf], observed=True)[y].mean()
        levF = self._levels_in_order(data, F)
        rows = []
        by_levels = (data[by].drop_duplicates().sort_values(by).itertuples(index=False)
                     if by else [()])
        for byv in list(by_levels):
            byv = tuple(byv)
            for i, a in enumerate(levF):
                for b in levF[i + 1:]:
                    for u in self._levels_in_order(data, unit):
                        vals = []
                        for r in reps:
                            try:
                                ma = cell[(u, a) + byv + (r,)]
                                mb = cell[(u, b) + byv + (r,)]
                            except KeyError:
                                vals = None
                                break
                            vals.append(ma / mb if log_scale else ma - mb)
                        if vals is None:
                            continue
                        rows.append({unit: u, 'factor': F, 'contrast': f'{a} - {b}' if not log_scale
                                     else f'{a} / {b}',
                                     'by': ', '.join(f'{v} = {x}' for v, x in zip(by, byv)),
                                     f'{rf}={reps[0]}': vals[0], f'{rf}={reps[1]}': vals[1]})
        if not rows:
            raise ValueError(f"options.replication: no pair of levels of {F!r} was measured "
                             f"in both levels of {rf!r} for any {unit}.")
        table = pd.DataFrame(rows)
        c1, c2 = f'{rf}={reps[0]}', f'{rf}={reps[1]}'
        tests = []
        for (f, c, b), d in table.groupby(['factor', 'contrast', 'by'], sort=False):
            if len(d) < 3:
                continue
            x1 = np.log(d[c1]) if log_scale else d[c1]
            x2 = np.log(d[c2]) if log_scale else d[c2]
            if np.std(x1) == 0 or np.std(x2) == 0:
                continue
            r, p = stats.pearsonr(x1, x2)
            tests.append({'factor': f, 'contrast': c, 'by': b, 'n': len(d), 'r': float(r),
                          'p': float(p),
                          'significance': _sig_stars(p, o.alpha, o.alpha_stars)})
        tests = pd.DataFrame(tests, columns=['factor', 'contrast', 'by', 'n', 'r', 'p',
                                             'significance'])
        fig = _ranef.replication_figure(table, tests, unit, c1, c2, log_scale,
                                        f"{self._disp(y)}: does each {unit}'s response "
                                        f"replicate across {rf}?")
        self._show_fig(fig)
        self._replication_info = dict(unit=unit, factor=rf, reps=reps, log=log_scale)
        return {'table': table, 'tests': tests, 'fig': fig}

    def _levels_in_order(self, data, var):
        col = data[var]
        if isinstance(col.dtype, pd.CategoricalDtype):
            return [l for l in col.cat.categories if (col == l).any()]
        return list(dict.fromkeys(col.dropna()))

    def _replication_lines(self) -> list:
        rep = self.replication
        if not rep:
            return []
        info = self._replication_info
        t = rep['tests']
        lines = ['REPLICATION OF INDIVIDUAL RESPONSES', '-----------------------------------']
        lines += textwrap.wrap(
            f"Each {info['unit']}'s contrast in {info['factor']} = {info['reps'][0]} against "
            f"the same contrast in {info['factor']} = {info['reps'][1]} "
            f"({'ratios, r on their logs' if info['log'] else 'differences'}).",
            width=76, initial_indent='  ', subsequent_indent='  ')
        lines.append(f"  {'contrast':<16} {'by':<18} {'n':>3} {'r':>7} {'p':>9}")
        for r in t.itertuples():
            lines.append(f'  {r.contrast:<16} {r.by:<18} {r.n:3d} {r.r:7.3f} {r.p:9.4g} '
                         f'{r.significance}')
        text = ('r is the Pearson correlation across units. If individual responses are real '
                'and stable, a unit that responds strongly in the first repeat does so in the '
                'second (r > 0); if they are measurement noise, r is near 0. The test is '
                'across units, n = number of units, and its p is not corrected across the '
                'panels. Pairs not measured in both repeats are left out.')
        lines += textwrap.wrap(text, width=76, initial_indent='  ', subsequent_indent='  ')
        lines.append('')
        return lines

    def _random_test_lines(self) -> list:
        rt = self.random_test_table
        failed = getattr(self, '_random_test_failed', [])
        if rt is None or not len(rt):
            if not failed:
                return []
            return (['TEST OF RANDOM TERMS (likelihood ratio)',
                     '---------------------------------------']
                    + [f'  {t}: the model without it did not converge; not tested.'
                       for t in failed] + [''])
        w = max(12, *(len(t) for t in rt['terms']))
        lines = ['TEST OF RANDOM TERMS (likelihood ratio)', '---------------------------------------',
                 f'  {"term(s) dropped":<{w}} {"df":>3} {"LR":>9} {"p naive":>9} {"p":>9}'
                 f' {"variance":>10} {"share":>7}']
        for r in rt.itertuples():
            p = '   (n/a)' if np.isnan(r.p) else f'{r.p:9.4g}'
            lines.append(f'  {r.terms:<{w}} {r.df:3d} {r.LR:9.3f} {r.p_naive:9.4g} {p:>9}'
                         f' {r.variance:10.4g} {r.share:7.1%}')
        reml = getattr(self, '_random_test_reml', False)
        text = (
            'Each row compares the model with and without the term(s): a small p says the '
            'grouping factor varies beyond what the other terms explain. '
            + ('Both models are fitted by REML, valid here because their fixed parts are the '
               'same. ' if reml else 'Both models are fitted by maximum likelihood. ')
            + 'A variance tested at 0 lies on the edge of its range, so the LR is not chi2(df): '
            'p is from the mixture of chi2_0 ... chi2_k with binomial weights (for one variance, '
            'half the naive p). p naive is conservative. Where the dropped term has '
            'correlation parameters the mixture does not apply and p is n/a. '
            f"share: of the {'total variance, residual included' if (rt['share_of'] == 'total').all() else 'random-effect variance (this family has no residual on the link scale)'}.")
        lines += textwrap.wrap(text, width=76, initial_indent='  ', subsequent_indent='  ')
        for t in failed:
            lines.append(f'  {t}: the model without it did not converge; not tested.')
        lines.append('')
        return lines

    def _random_estimates_lines(self) -> list:
        est = self.random_estimates
        if not est:
            return []
        lines = ['PER-GROUP ESTIMATES (conditional modes)', '---------------------------------------']
        for g, e in est.items():
            stem = self._safe_name(g.replace(':', '_'))
            lines.append(f'  {g}: {len(e["modes"])} modes -> {self._table_file("RandomEstimates_" + stem)}')
            ct = e.get('contrasts')
            if ct is not None:
                unit = ':'.join(e.get('unit', []))
                lines.append(f'    each {unit}\'s own contrasts -> '
                             f'{self._table_file("RandomContrasts_" + stem)}, '
                             f'RandomContrasts_{stem}.png')
                ratio = 'ratio' in ct.columns
                for (f, c, by), d in ct.groupby(['factor', 'contrast', 'by'], sort=False):
                    sd = float(np.std(d['estimate'], ddof=1)) if len(d) > 1 else float('nan')
                    v = d['ratio'] if ratio else d['estimate']
                    fx = d['ratio_fixed'].iloc[0] if ratio else d['fixed'].iloc[0]
                    lines.append(f'    {c}{" (" + by + ")" if by else ""}: fixed {fx:.4g}, '
                                 f'per {unit} {v.min():.4g} to {v.max():.4g} '
                                 f'(SD of the {"log ratios" if ratio else "estimates"} {sd:.3g})')
        text = (
            'Modes (BLUPs) are shrunk towards 0, the more so the less data a group has and the '
            'smaller the variance of its term, so their spread understates the true spread '
            '(use the variance in VARIANCE COMPONENTS for that). Intervals are 1 - alpha '
            'prediction intervals on the link scale. An interval that excludes 0 is not a '
            'per-group significance test, and counting such groups does not estimate how many '
            'respond: whether groups differ at all is what random_test answers.')
        lines += textwrap.wrap(text, width=76, initial_indent='  ', subsequent_indent='  ')
        lines.append('')
        return lines

    def _write_summary(self, out_dir: str):
        """Write the analysis summary to Summary.txt."""
        with open(os.path.join(out_dir, 'Summary.txt'), 'w', encoding='utf-8') as fh:
            fh.write(self._summary_text() + '\n')

    def print_summary(self):
        """Print the analysis summary to stdout (no-op if no model has been fitted)."""
        if self.model is not None or getattr(self, 'curve_result', None):
            print(self._summary_text())

    def _build_statistics_table(self, factors: list) -> pd.DataFrame:
        """Build descriptive statistics table per group."""
        y = self.options.y
        inv = getattr(self, '_inverse_fn', None)

        # Prefer full interaction EMM grid; fall back to single-factor grid
        _full = getattr(self, '_emm_df_full', None)
        emm_src = _full if (_full is not None and not _full.empty) else getattr(self, '_emm_df', None)

        def _lookup_emm(keys_dict):
            """The cell's EMM and its 95% CI, on the response scale."""
            none = (None, None, None)
            if emm_src is None or emm_src.empty:
                return none
            mask = pd.Series(True, index=emm_src.index)
            for col, val in keys_dict.items():
                if col in emm_src.columns:
                    mask = mask & (emm_src[col].astype(str) == str(val))
            if not mask.any():
                return none
            row = emm_src[mask].iloc[0]
            emm_col = next((c for c in ('emmean', 'mean.class', 'rate', 'response', 'prob')
                            if c in emm_src.columns), None)
            if emm_col is None:
                return none
            lo_col = next((c for c in ('lower.CL', 'lower_CL', 'asymp.LCL')
                           if c in emm_src.columns), None)
            hi_col = next((c for c in ('upper.CL', 'upper_CL', 'asymp.UCL')
                           if c in emm_src.columns), None)
            vals = [float(row[emm_col]),
                    float(row[lo_col]) if lo_col else np.nan,
                    float(row[hi_col]) if hi_col else np.nan]
            if inv is not None:
                vals = [float(v) for v in inv(np.array(vals))]
            # A decreasing back-transform (1/y) swaps the limits.
            lo, hi = sorted(vals[1:]) if not np.isnan(vals[1:]).any() else vals[1:]
            return vals[0], lo, hi

        rows = []
        # observed=True: report only factor-level combinations that actually
        # occur. With categorical factors the default (observed=False) returns
        # the full cartesian product, padding the table with empty N=0/NaN cells.
        groups = (self.data.groupby(factors, observed=True) if factors
                  else [((), self.data)])                  # intercept-only: one row
        for keys, group in groups:
            if not isinstance(keys, tuple):
                keys = (keys,)
            keys_dict = dict(zip(factors, keys))
            row = dict(keys_dict)
            vals = group[y].dropna()
            row['N'] = len(vals)
            # Each estimate is followed by its own CI, so neither can be read
            # with the other's: the raw mean's normal-theory CI (descriptive,
            # no covariates, no model) and the model's back-transformed EMM CI.
            # The two used to share one CI95 pair next to the EMM, and the raw
            # CI was published as the EMM's.
            ci = stats.norm.ppf(1 - self.options.alpha / 2) * vals.sem()
            pct = self._ci_pct()
            row['mean'] = vals.mean()
            row[f'mean_CI{pct}_lower'] = vals.mean() - ci
            row[f'mean_CI{pct}_upper'] = vals.mean() + ci
            row['std'] = vals.std()
            row['SE'] = vals.sem()
            row['median'] = vals.median()
            row['q25'] = vals.quantile(0.25)
            row['q75'] = vals.quantile(0.75)
            emm, emm_lo, emm_hi = _lookup_emm(keys_dict)
            row['emm'] = emm
            row[f'emm_CI{pct}_lower'] = emm_lo
            row[f'emm_CI{pct}_upper'] = emm_hi
            rows.append(row)
        return pd.DataFrame(rows)

    @staticmethod
    def _parse_wide2long(spec):
        """Parse a wide2long spec into its factors and the columns they index.

        'time = (pre, post)' -> (['time'], [('pre', ('pre',)), ('post', ('post',))]);
        'side = (L, R); time = (pre, post)' -> (['side', 'time'],
        [('L_pre', ('L', 'pre')), ('L_post', ('L', 'post')), ...]). Each entry
        lists one factor's LEVELS; a column name is its levels joined by '_' in
        the order of the entries, so with one factor the levels are the column
        names. Built, not split, so a level may contain '_' itself
        (Left_knee_pre). '' -> None.
        """
        import itertools
        if not isinstance(spec, str) or not spec.strip():
            return None
        factors, levels = [], []
        for part in [p for p in spec.split(';') if p.strip()]:
            m = re.fullmatch(r'\s*([^=()]+?)\s*=\s*\(?([^()]*?)\)?\s*', part)
            lev = [c.strip() for c in m.group(2).split(',') if c.strip()] if m else []
            if not m or len(lev) < 2:
                raise ValueError(
                    "options.wide2long must read 'newVar = (level1, level2, ...)', "
                    "with at least two levels; several factors are separated by ';' "
                    f"(got {spec!r})")
            if len(set(lev)) < len(lev):
                raise ValueError(f"options.wide2long lists a level of {m.group(1)!r} "
                                 f"twice: {spec!r}")
            factors.append(m.group(1))
            levels.append(lev)
        if len(set(factors)) < len(factors):
            raise ValueError(f"options.wide2long names a factor twice: {spec!r}")
        cells = [('_'.join(combo), combo) for combo in itertools.product(*levels)]
        return factors, cells

    def _normalize_wide2long(self):
        """Validate wide2long and give the long data a grouping variable.

        After the reshape each unit (a wide row) has one row per level, so the
        model needs the unit as a random effect; without one the levels would be
        fitted as independent observations. options.id therefore defaults to
        _WIDE_ROW, the wide row number. A generic name such as 'id' could pick
        up an unrelated column of that name (a site, a device) and group by it
        without a word; 'wide_row' says where the grouping came from.

        options.y, the column the stacked values go into, defaults to
        _WIDE_VALUE, the name pandas' melt and tidyr's pivot_longer use. The
        log says so, since the name labels the y-axis and the results folder.
        """
        o = self.options
        specs = o.wide2long if isinstance(o.wide2long, list) else [o.wide2long]
        parsed = [self._parse_wide2long(s) for s in specs]
        if not any(parsed):
            return
        n_y = len(self._split_csv(o.y)) if o.y else 0
        if n_y == 0 and o.correlation:
            # An empty y with correlation set asks for the correlation analysis
            # alone, and a default y would fit a model nobody asked for. Nor do
            # correlations belong on the stacked data: each unit would count
            # once per level, as if its rows were independent.
            raise ValueError(
                "options.wide2long with options.correlation and no options.y: "
                "correlations are computed on the wide data, so leave out "
                "wide2long for them (correlate the wide columns directly, e.g. "
                "'pre, post'), or set options.y if you also want a model on the "
                "long data.")
        if n_y == 0:
            o.y = _WIDE_VALUE
            o._wide_value_default = True
            n_y = 1
        if n_y > 1 and not isinstance(o.wide2long, list):
            raise ValueError(
                "options.wide2long is a single spec but options.y has "
                f"{n_y} entries, so every y would be the same stacked columns. "
                "Give one spec per dependent variable, as a list.")
        if not o.id:
            o.id = _WIDE_ROW
            # Marks the id as ours, so a column of that name in the data is a
            # clash rather than the user's grouping. Deep copies to the per-y
            # workers keep it.
            o._wide_row_default = True

    def _apply_wide2long(self):
        """Reshape the wide columns of options.wide2long into long format."""
        # Again here for a direct fit(), which reads the data before it
        # normalises the options; idempotent, so harmless after run().
        self._normalize_wide2long()
        if isinstance(self.options.wide2long, list):
            # Only the correlation analysis of a multi-y run gets here.
            raise ValueError(
                "options.wide2long differs between the dependent variables, so it "
                "does not say which long data the correlation analysis should use. "
                "Run the correlation analysis in a separate Kbstat.")
        spec = self._parse_wide2long(self.options.wide2long)
        if spec is None or self.data is None:
            return
        factors, cells = spec
        y_list = self._split_csv(self.options.y) if self.options.y else []
        if len(y_list) != 1:
            # Only the correlation analysis of a multi-y run gets here.
            raise ValueError(
                "options.wide2long needs a single options.y to name the stacked "
                f"values (got {self.options.y!r}).")
        y_col = y_list[0]
        df = self.data
        absent = [c for c, _ in cells if c not in df.columns]
        if len(factors) == 1 and absent:
            # One factor lists the columns themselves, so an absent one is a typo.
            raise ValueError(
                f"options.wide2long: {absent} are not columns of the data "
                f"(columns: {list(df.columns)})")
        if len(absent) == len(cells):
            raise ValueError(
                f"options.wide2long: none of the columns {absent} is in the data. "
                "With several factors the lists hold the LEVELS, and the columns are "
                f"their combinations joined by '_', e.g. {cells[0][0]!r}; the entries "
                "go in the order the parts appear in the column names "
                f"(columns: {list(df.columns)})")
        if absent:
            # A mixed model fits an incomplete design, but a missing combination
            # is more often a typo than intended, so it is said out loud.
            warnings.warn(
                f"options.wide2long: the data has no column {absent}, so these "
                "combinations of levels are missing and the design is incomplete.",
                stacklevel=2)
        # Each factor's levels as listed, taken before the absent columns go,
        # for the categorical cast, which runs after rename and so looks them
        # up under their renamed labels.
        listed = {f: list(dict.fromkeys(combo[i] for _, combo in cells))
                  for i, f in enumerate(factors)}
        cells = [(c, combo) for c, combo in cells if c in df.columns]
        cols = [c for c, _ in cells]
        value_default = getattr(self.options, '_wide_value_default', False)
        y_what = ('the default value column (options.y is empty)' if value_default
                  else 'options.y')
        for name, what in [(f, 'the new factor') for f in factors] + [(y_col, y_what)]:
            if name in df.columns:
                raise ValueError(
                    f"options.wide2long: {what} {name!r} is already a column of the "
                    "data. Choose a name the wide data does not use"
                    + (", and set it with options.y." if name == y_col and value_default
                       else "."))
        id_vars = self._id_vars()
        id_col = id_vars[0] if len(id_vars) == 1 else None
        default = getattr(self.options, '_wide_row_default', False)
        if default and id_col in df.columns:
            raise ValueError(
                f"options.wide2long: the data already has a column {id_col!r}, which "
                "kbstatpy would otherwise create as the wide row number. Set "
                "options.id to the column that identifies the units.")
        created = id_col is not None and id_col not in df.columns
        if created:
            # Strings, so the categorical cast treats it as a label, not a count.
            df = df.copy()
            df[id_col] = [str(i) for i in range(1, len(df) + 1)]
        keep = [c for c in df.columns if c not in cols]
        row, col = '_row_order', '_wide_col'
        long = df.assign(**{row: range(len(df))}).melt(
            id_vars=[row] + keep, value_vars=cols,
            var_name=col, value_name=y_col)
        # Unit by unit, columns in the order the spec generates them, as a long
        # file is written by hand; melt itself stacks column by column.
        long[col] = pd.Categorical(long[col], categories=cols)
        long = (long.sort_values([row, col], kind='stable')
                    .drop(columns=row).reset_index(drop=True))
        # Levels from the spec, never from splitting the column names.
        lookup = dict(cells)
        for i, f in enumerate(factors):
            long.insert(long.columns.get_loc(col), f,
                        long[col].astype(str).map(lambda c, i=i: lookup[c][i]))
        long = long.drop(columns=col)
        self.data = long
        self._wide2long_levels = listed
        new_var = ', '.join(repr(f) for f in factors)
        print(f"wide2long: {len(cols)} columns -> {new_var} with the values in "
              f"{y_col!r}"
              + (" (default, since options.y is empty; set options.y to name the "
                 "values)" if value_default else "")
              + f"; {len(df)} rows -> {len(long)}"
              + (f"; created {id_col!r} = wide row number" if created else "")
              + (" and used it as options.id (set options.id if another column "
                 "identifies the units)" if default else ""))

    def _evaluated_at(self):
        """Date and time of the run, fixed at its first use so every dependent
        variable of one run shows the same moment."""
        if getattr(self, '_evaluated_stamp', None) is None:
            import datetime as _dt
            self._evaluated_stamp = _dt.datetime.now().strftime('%Y-%m-%d %H:%M')
        return self._evaluated_stamp

    def _provenance_lines(self):
        """Summary lines saying what went in: the script, the input file and
        when it last changed, and the row filter with how much it removed."""
        lines = []
        src = getattr(self.options, '_source', (None, None))[0]
        if src:
            lines.append(f'  {"Script":<22} : {os.path.basename(src)}')
        paths = getattr(self, '_input_paths', None) or []
        stamps = [_file_changed(p) for p in paths]
        if len(paths) == 1:
            when = f' (changed {stamps[0]})' if stamps[0] else ''
            # The name alone: the full path says little outside this machine.
            shown = paths[0].rstrip('/').split('?')[0].replace('\\', '/').rsplit('/', 1)[-1]
            lines.append(f'  {"Input file":<22} : {shown}{when}')
        elif paths:
            known = sorted(t for t in stamps if t)
            if known:
                span = known[0] if known[0] == known[-1] else f'{known[0]} to {known[-1]}'
                lines.append(f'  {"Input files changed":<22} : {span}')
        if self.options.constraints and getattr(self, '_constraint_rows', None):
            n_out, n_in, n_empty, empty_cols = self._constraint_rows
            more = (f'; {n_empty} more with no value for {", ".join(map(str, empty_cols))}'
                    if n_empty else '')
            lines.append(f'  {"Constraints":<22} : {self.options.constraints} '
                         f'({n_out} of {n_in} rows excluded{more})')
        return lines

    def _input_files_lines(self):
        """Summary lines naming the files read, when in_file named several, so
        a results folder records which data went in."""
        lines = []
        rows = getattr(self, '_input_file_rows', None)
        if rows:
            shown = ', '.join(f'{label} ({n})' for label, n in rows[:20])
            more = f', ... ({len(rows) - 20} more)' if len(rows) > 20 else ''
            lines += [f'  Input files            : {len(rows)}, rows read per file: {shown}{more}',
                      f"  Source file column     : '{_FILE_COL}'"]
        names = getattr(self, '_file_vars_names', None)
        if names:
            lines.append(f"  File variables         : {', '.join(names)} "
                         f"(from {self.options.file_vars!r})")
        return lines

    def _wide2long_order(self, var):
        """The levels of wide2long factor `var` in the order listed, renamed by
        options.rename; [] if var is not one."""
        levels = getattr(self, '_wide2long_levels', {}).get(var, [])
        rename = self.options.rename
        mapping = rename.get(var, {}) if isinstance(rename, dict) else {}
        return [mapping.get(l, l) for l in levels]

    def _apply_rename(self):
        """Apply options.rename mappings to any column in the dataframe."""
        rename = self.options.rename
        if not isinstance(rename, dict) or self.data is None:
            return
        for col, mapping in rename.items():
            if col in self.data.columns and mapping:
                self.data[col] = self.data[col].astype(str).map(
                    lambda v, m=mapping: m.get(v, v))

    def _check_continuous_factors(self):
        """Stop on a numeric options.x variable that looks like a measurement.

        Every x variable becomes a factor with one level per distinct value. For
        a coded factor (speed 13/25, dose 1/2/3) that is meant; for a continuous
        measurement it is one parameter per value, and crossed in an interaction
        the product of them: three measurements on 72 rows asked for 280 000
        cells, and the Jupyter kernel died of memory before R could object.
        A coded factor repeats its levels; a measurement mostly does not, so
        more than half the values distinct (and more than ten) is the sign.
        """
        if self.data is None:
            return
        for var in self.options.x:
            if var not in self.data.columns:
                continue
            col = self.data[var].dropna()
            if not pd.api.types.is_numeric_dtype(col):
                continue
            n_lev, n = col.nunique(), len(col)
            if n_lev > 10 and 2 * n_lev > n:
                raise ContinuousFactor(
                    f"'{var}' is numeric with {n_lev} different values in {n} rows. "
                    f"options.x makes it a factor with {n_lev} levels, one parameter "
                    "per value, and an interaction multiplies the levels of its "
                    "factors. A measurement belongs in options.covariate, which fits "
                    "one slope; interaction='all' crosses covariates too. If it is a coded factor, store its "
                    "levels as text.")

    def _apply_categorical(self):
        self._check_continuous_factors()
        self._factor_numeric_values = {}
        categorical_vars = self.options.x.copy()
        categorical_vars.extend(v for v in self._id_vars()
                                if v not in categorical_vars)

        if self.data is not None:
            for var in categorical_vars:
                if var in self.data.columns:
                    # Convert numeric-valued categoricals to string so rpy2 passes
                    # them as character vectors, which R treats as factors
                    col = self.data[var]
                    if pd.api.types.is_numeric_dtype(col):
                        # Kept for the constraints, which see the column as it
                        # is in the file: `code != 2`, not `code != "2"`.
                        self._factor_numeric_values[var] = col.copy()
                        col = col.astype(str).where(col.notna(), None)
                    # Resolve user-specified level order, if any
                    x_order = self.options.x_order
                    if isinstance(x_order, dict):
                        order = x_order.get(var, None)
                    elif isinstance(x_order, list) and var == self.options.x[0]:
                        order = x_order
                    else:
                        order = None
                    if order is None:
                        # Without x_order, a wide2long factor takes the order its
                        # levels were listed in, not that of first appearance,
                        # which a level missing from the first unit would upset.
                        # Only levels with data: an absent one would warn below.
                        listed = self._wide2long_order(var)
                        if listed:
                            have = set(col.dropna().astype(str))
                            order = [l for l in listed if l in have] or None
                    if order is not None:
                        # x_order sets the order of the levels it names; the
                        # others follow in data order. Categories from the named
                        # levels alone turned every other level into NaN, which
                        # R then dropped from the fit without a word, and which
                        # a constraint such as `grp != "B"` kept, since NaN is
                        # not "B", so emmeans met rows the model never had.
                        categories = [str(v) for v in order]
                        present = [str(v) for v in col.dropna().unique()]
                        absent = [v for v in categories if v not in present]
                        if absent:
                            warnings.warn(
                                f"x_order for {var!r} names {absent}, which do not "
                                f"occur in the data (levels: {present}).", stacklevel=2)
                        categories += [v for v in present if v not in categories]
                        col = col.astype(str).where(col.notna(), None)
                    else:
                        # A missing value is not a level: pandas refuses NaN
                        # among the categories. The row itself goes in
                        # _drop_missing_factor_rows, after the constraints.
                        categories = col.dropna().unique().tolist()
                    self.data[var] = pd.Categorical(
                        col,
                        categories=categories,
                        ordered=False
                    )

    def _apply_constraints(self):
        """Filter rows by options.constraints, on the columns as in the file.

        A numeric factor (codes 1, 2, 3) is text by now, for R. Queried as it
        stood, `code != 2` compared text with a number, dropped nothing and said
        nothing. The query therefore sees the original numbers, and a literal of
        the wrong kind, quoted or not, stops the run instead of filtering nothing.
        """
        if self.options.constraints != '':
            expr = self.options.constraints
            view = self.data.copy()
            for var, values in getattr(self, '_factor_numeric_values', {}).items():
                if var in view.columns:
                    view[var] = values
            self._check_constraint_literals(expr, view)
            mask = np.asarray(view.eval(expr), dtype=bool)
            # Rows with no value in a column the constraint names fail any
            # comparison, so they drop out too; count them apart, or a single
            # excluded outlier among 56 empty cells reads as 57 exclusions.
            used = [c for c in view.columns
                    if re.search(rf'(?<![\w.`"\']){re.escape(str(c))}(?![\w`])', expr)
                    or f'`{c}`' in expr]
            empty = (view[used].isna().any(axis=1).to_numpy() & ~mask
                     if used else np.zeros(len(view), dtype=bool))
            empty_cols = [c for c in used if view[c].isna().to_numpy()[empty].any()]
            n_before = len(self.data)
            self.data = self.data[mask]
            n_empty = int(empty.sum())
            self._constraint_rows = (n_before - len(self.data) - n_empty,
                                     n_before - n_empty, n_empty, empty_cols)
            for col in self.data.columns:
                if hasattr(self.data[col], 'cat'):
                    self.data[col] = self.data[col].cat.remove_unused_categories()

    @staticmethod
    def _check_constraint_literals(expr, view):
        """Stop on a comparison that would silently match every row or none.

        `col == "2"` on a numeric column and `col == 2` on a text column are
        never true, so `!=` keeps everything and `==` drops everything, with no
        error from pandas. Both are almost certainly a quoting slip.
        """
        ops = r'(?:==|!=)'
        for col in view.columns:
            name = re.escape(str(col))
            ref = rf'(?<![\w.`"\']){name}(?![\w`])'
            s = view[col]
            if pd.api.types.is_numeric_dtype(s) and not pd.api.types.is_bool_dtype(s):
                pat = rf'{ref}\s*{ops}\s*["\']|["\'][^"\']*["\']\s*{ops}\s*{ref}'
                if re.search(pat, expr):
                    raise ValueError(
                        f"options.constraints compares {col!r} with a quoted value, but "
                        f"{col!r} holds numbers, so the comparison is never true. "
                        f"Leave the number unquoted: {col} != 2, not {col} != \"2\".")
            elif s.dtype == object or isinstance(s.dtype, pd.CategoricalDtype):
                pat = rf'{ref}\s*{ops}\s*-?\d|(?<![\w."\'])-?\d[\d.]*\s*{ops}\s*{ref}'
                if re.search(pat, expr):
                    raise ValueError(
                        f"options.constraints compares {col!r} with a number, but "
                        f"{col!r} holds text (its levels, after any rename), so the "
                        f"comparison is never true. Quote the value: {col} != \"B\".")

    def _drop_missing_factor_rows(self):
        """Leave out rows with no value for a factor or a grouping column.

        R drops such a row from the fit anyway, but the cell means, post-hoc
        grid and plots are built from self.data, which then held rows the
        model never had, and emmeans failed on the mismatch. Dropping them here,
        after the constraints (which may already exclude them), keeps every
        step on the same rows; the warning and Summary.txt say how many went.
        A missing y is left to the fit, as before.
        """
        if self.data is None:
            return
        cols = [v for v in dict.fromkeys(list(self.options.x) + self._id_vars())
                if v in self.data.columns]
        if not cols:
            return
        na = self.data[cols].isna()
        rows = na.any(axis=1)
        if not rows.any():
            return
        which = [c for c in cols if na[c].any()]
        n = int(rows.sum())
        self.dropped_missing = (n, which)
        warnings.warn(f"{n} row(s) left out: no value for {', '.join(which)}.", stacklevel=2)
        self.data = self.data.loc[~rows].reset_index(drop=True)
        for col in which:
            if hasattr(self.data[col], 'cat'):
                self.data[col] = self.data[col].cat.remove_unused_categories()

# ------------------------------------------------------------------
# Statistical helper functions
# ------------------------------------------------------------------

def _blank_repeated_contrasts(df, factor_col):
    """Display copy of the post-hoc table with values that merely repeat blanked.

    A model without an interaction between the compared factor and the factors
    the table is split by asserts that the contrast is the same in every cell, so
    emmeans returns the same test in each and the rows differ only in their
    marginal means. Printed in full that reads as several tests on several
    subsets which happen to agree exactly, rather than one test shown several
    times; the repeats are blanked so the distinct numbers stand out.

    Whether a row repeats is decided by its TEST -- `t`, `df` and `p` together --
    and only then are its remaining columns blanked where they match. Deciding it
    per column instead blanks on coincidence: two cells that genuinely differ
    still share a `significance` of '***' or an `effectSize` of 'small' most of
    the time, and those cells were being emptied out of `Summary.txt` while the
    exported table and the plot showed them. It also fired the explanatory note
    about a missing interaction under a full factorial model, where it is false.

    Keying on the test also covers the mixed case a non-identity link produces:
    there the back-transformed difference varies from cell to cell while the test
    behind it does not, so `diff` survives and `t`, `df`, `p` blank out.

    Returns (display frame, number of rows with something blanked).
    """
    out = df.copy()
    pair_cols = [c for c in (f'{factor_col}_1', f'{factor_col}_2') if c in out.columns]
    value_cols = [c for c in ('diff', 'diffCI', 'ratio', 'ratioCI', 't', 'df', 'p', 'pCorr',
                              'pSplit', 'SMD', 'etaSqp',
                              'effectSize', 'significance') if c in out.columns]
    test_cols = [c for c in ('t', 'df', 'p') if c in out.columns]
    if not pair_cols or not value_cols or not test_cols or len(out) < 2:
        return out, 0

    def _same(a, b):
        try:
            fa, fb = float(a), float(b)
            return (fa == fb) or (fa != fa and fb != fb)     # equal, or both NaN
        except (TypeError, ValueError):
            return str(a) == str(b)

    # '' cannot go into a float64 column, so the value columns become object
    # first. Display only -- the exported table keeps its numeric dtypes.
    for col in value_cols:
        out[col] = out[col].astype(object)

    blanked_rows = set()
    for _, idx in out.groupby(pair_cols, sort=False).groups.items():
        idx = list(idx)
        if len(idx) < 2:
            continue
        first = idx[0]
        for i in idx[1:]:
            if not all(_same(out.at[i, c], out.at[first, c]) for c in test_cols):
                continue        # a different test, however much of it agrees
            for col in value_cols:
                if _same(out.at[i, col], out.at[first, col]):
                    out.at[i, col] = ''
                    blanked_rows.add(i)
    return out, len(blanked_rows)


def _bounded_p_table(df):
    """Copy of `df` whose p-value columns never print a small p as zero.

    A chi-square of 77000 on 1 df has p on the order of 1e-16000, far below the
    smallest positive double, so it arrives here as an exact 0. Printing '0'
    reads as a defect in the test; the bound '<1e-308' says what is actually
    known. A p below 5e-7 has the same problem in a text column (the post-hoc
    table, after blanking repeats): pandas prints it with 6 decimals, so 5e-10
    showed as 0.0. Such values print in scientific notation, the others with up
    to 6 decimals. Only the reported text is affected -- the tables and
    workbooks keep the double.
    """
    out = df.copy()
    for col in ('p', 'pCorr', 'pSplit'):
        if col not in out.columns:
            continue
        vals = pd.to_numeric(out[col], errors='coerce')
        if not ((vals >= 0) & (vals < 5e-7)).any():
            continue

        def fmt(v):
            if pd.isna(v):
                return ''
            if v == 0:
                return '<1e-308'
            if v < 1e-4:
                return f'{v:.6e}'
            return np.format_float_positional(round(float(v), 6), trim='-')
        out[col] = [fmt(v) for v in vals]
    return out


def _is_url(path) -> bool:
    """Whether in_file names a web address rather than a file."""
    return isinstance(path, str) and path.strip().lower().startswith(('http://', 'https://', 'ftp://'))


def _fetch_url(url, timeout=60):
    """Download in_file from a URL; return (file-like, is_csv).

    A share link often has no file extension -- a sciebo/Nextcloud link ends in
    /download -- so the format is read from the bytes themselves: xlsx is a zip
    archive, xls an OLE file, anything else is taken as text. A link to the
    share's web page instead of the file returns HTML, which pandas would read
    as a table of garbage without complaint; that is caught here, since it is
    the mistake almost everyone makes with a share link once.
    """
    import io
    import urllib.error
    import urllib.request
    import ssl
    req = urllib.request.Request(url, headers={'User-Agent': 'kbstatpy'})
    # The python.org builds for macOS do not use the system certificates, so
    # every https download fails there with CERTIFICATE_VERIFY_FAILED until the
    # user runs "Install Certificates.command". certifi's bundle, where it is
    # installed (it comes with requests and most data stacks), avoids that.
    try:
        import certifi
        ctx = ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        ctx = ssl.create_default_context()
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
            data = resp.read()
    except urllib.error.HTTPError as e:
        raise ValueError(f"options.in_file: the server answered {e.code} {e.reason} for {url}") from None
    except urllib.error.URLError as e:
        raise ValueError(f"options.in_file: could not reach {url} ({e.reason})") from None
    head = data[:512].lstrip().lower()
    if head.startswith((b'<!doctype html', b'<html')) or b'<html' in head[:200]:
        raise ValueError(
            f"options.in_file: {url} returns a web page, not a data file. For a "
            "sciebo/Nextcloud share link, add /download at the end "
            "(https://.../s/<token>/download).")
    if data[:4] == b'PK\x03\x04' or data[:8] == b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1':
        return io.BytesIO(data), False
    return io.StringIO(data.decode('utf-8-sig', errors='replace')), True


def _p_text(p):
    """'p = 0.0123' for the summary prose, with the same underflow bound as
    _bounded_p_table."""
    if p is None or not np.isfinite(p):
        return 'p = n/a'
    if p == 0:
        return 'p < 1e-308'
    return f'p = {p:.4g}' if p >= 1e-4 else f'p = {p:.3e}'


def _f2eta_sq_p(F, df1, df2, n_obs=None):
    """Partial eta-squared from F statistic. Uses sample size as df2 when df2 is infinite."""
    df2 = df2.copy() if hasattr(df2, 'copy') else df2
    if n_obs is not None:
        df2 = df2.where(~np.isinf(df2), other=float(n_obs)) if hasattr(df2, 'where') else (n_obs if np.isinf(df2) else df2)
    return (F * df1) / (F * df1 + df2)


def _eta_sq_p_ci(F, df1, df2, n_obs=None, level=0.95):
    """Two-sided confidence interval of partial eta-squared, per row.

    Inverts the noncentral F distribution: the bounds are the noncentrality
    parameters lambda under which the observed F sits at the upper and lower
    (1 - level)/2 quantile, mapped to the eta-squared scale as
    lambda / (lambda + df2) -- the map that takes lambda = F * df1 to the point
    estimate. This is R's effectsize::F_to_eta2(..., alternative =
    "two.sided"), with the same df1/df2 as the F test, so it serves any number
    of numerator df, multi-df interactions included. A bound whose lambda
    would have to be negative is 0.

    Two-sided, so that the upper bound says how large an effect the data still
    allow; effectsize's default is the one-sided interval [lower, 1]. The
    price: a 95 % interval excludes 0 only when p < .025, so a term with
    .025 <= p < .05 is significant while its interval reaches 0. The 90 %
    interval would match the test, and some authors report that instead.

    df2 = Inf (asymptotic tests) is replaced by n_obs, as in _f2eta_sq_p.
    Returns two arrays (lower, upper); NaN where F or a df is not finite.
    """
    from scipy.stats import ncf
    from scipy.optimize import brentq
    F = np.atleast_1d(np.asarray(F, dtype=float))
    df1 = np.broadcast_to(np.asarray(df1, dtype=float), F.shape)
    df2 = np.broadcast_to(np.asarray(df2, dtype=float), F.shape).copy()
    if n_obs is not None:
        df2[np.isinf(df2)] = float(n_obs)
    alpha = (1.0 - level) / 2.0

    def ncp(f, d1, d2, q):
        # cdf(f; lambda) falls from cdf(f; 0) towards 0 as lambda grows;
        # find the lambda where it equals q.
        if ncf.cdf(f, d1, d2, 0.0) <= q:
            return 0.0
        hi = max(1.0, f * d1)
        while ncf.cdf(f, d1, d2, hi) > q:
            hi *= 2.0
            if hi > 1e7:
                return float('nan')
        return brentq(lambda lam: ncf.cdf(f, d1, d2, lam) - q, 0.0, hi,
                      xtol=1e-10, rtol=1e-10)

    lo = np.full(F.shape, np.nan)
    up = np.full(F.shape, np.nan)
    for i, (f, d1, d2) in enumerate(zip(F, df1, df2)):
        if not (np.isfinite(f) and np.isfinite(d1) and np.isfinite(d2)
                and d1 > 0 and d2 > 0 and f >= 0):
            continue
        l_lo, l_up = ncp(f, d1, d2, 1.0 - alpha), ncp(f, d1, d2, alpha)
        lo[i] = l_lo / (l_lo + d2)
        up[i] = l_up / (l_up + d2)
    return lo, up


def _add_eta_ci(table, n_obs, alpha=0.05):
    """Insert etaSqp_CI<level>_lower/upper after etaSqp in an ANOVA table, at
    the 1 - alpha level of every other interval (CI95 at the default)."""
    lo, up = _eta_sq_p_ci(pd.to_numeric(table['F'], errors='coerce'),
                          pd.to_numeric(table['DF1'], errors='coerce'),
                          pd.to_numeric(table['DF2'], errors='coerce'), n_obs,
                          level=1 - alpha)
    pct = f'{(1 - alpha) * 100:.10g}'
    at = list(table.columns).index('etaSqp') + 1
    table.insert(at, f'etaSqp_CI{pct}_lower', lo)
    table.insert(at + 1, f'etaSqp_CI{pct}_upper', up)
    return table


def _f2smd(F, df1, df2, n_obs=None):
    """Standardised mean difference (Cohen's d equivalent) from F."""
    eta = _f2eta_sq_p(F, df1, df2, n_obs)
    return np.sqrt(4 * eta / (1 - eta))


def _cohen_label(value, anchors, scheme='cohen'):
    """Verbal label of an effect size, given Cohen's (small, medium, large)
    values for the measure (partial eta-squared 0.01/0.06/0.14, Cohen's d
    0.2/0.5/0.8, r 0.1/0.3/0.5) and options.effect_labels:
      'cohen'   -- the values are lower thresholds: negligible / small /
                   medium / large, as in most of the literature and in R's
                   effectsize and effsize packages.
      'centred' -- seven bins centred on the values, reproducing the MATLAB
                   kbstat ``effprint`` scheme (see _cohen_edges).
    Labels apply to the absolute value; NaN gives ''."""
    try:
        v = abs(float(value))
    except (TypeError, ValueError):
        return ''
    if v != v:  # NaN
        return ''
    labels = _cohen_labels(scheme)
    for edge, lab in zip(_cohen_edges(anchors, scheme), labels):
        if v < edge:
            return lab
    return labels[-1]


# Cohen's small / medium / large values per measure.
_ETA_ANCHORS, _D_ANCHORS, _R_ANCHORS = (0.01, 0.06, 0.14), (0.2, 0.5, 0.8), (0.1, 0.3, 0.5)

_COHEN_LABELS = {
    'cohen':   ('negligible', 'small', 'medium', 'large'),
    'centred': ('very small', 'small', 'small to medium', 'medium',
                'medium to large', 'large', 'very large'),
}


def _cohen_labels(scheme='cohen'):
    """The labels of an effect_labels scheme, smallest first."""
    return _COHEN_LABELS[scheme]


def _cohen_edges(anchors, scheme='cohen'):
    """The edges between the labels of _cohen_label, also what Summary.txt
    tabulates, so the key cannot drift from the labels. 'cohen': the three
    values themselves. 'centred': six edges, Cohen's small/medium/large values
    being the centres of their bins, the in-between labels at the midpoints,
    each edge halfway between neighbouring centres, and the last halfway
    between 'large' and 1."""
    if scheme == 'cohen':
        return list(anchors)
    p1, p2, p3 = anchors
    q2, q3 = (p1 + p2) / 2.0, (p2 + p3) / 2.0
    return [p1 / 2.0, (p1 + q2) / 2.0, (q2 + p2) / 2.0,
            (p2 + q3) / 2.0, (q3 + p3) / 2.0, (p3 + 1.0) / 2.0]


def _effect_label_eta(eta, scheme='cohen'):
    """Partial-eta-squared label (Cohen's values 0.01/0.06/0.14) under the
    effect_labels scheme; 'centred' matches MATLAB kbstat ``effprint('eta2')``."""
    return _cohen_label(eta, _ETA_ANCHORS, scheme)


def _partial_corr_p(e1, e2, n_cond):
    """Pearson correlation of two residual vectors with the partial-correlation
    t-test: t = r * sqrt(df / (1 - r^2)), df = n - 2 - n_cond, where n_cond is the
    number of variables conditioned on. Returns (r, two-sided p)."""
    from scipy.stats import t as _tdist
    e1 = np.asarray(e1, dtype=float)
    e2 = np.asarray(e2, dtype=float)
    n = len(e1)
    r = float(np.corrcoef(e1, e2)[0, 1])
    df = n - 2 - n_cond
    if df <= 0:
        return r, float('nan')
    if abs(r) >= 1.0:
        return r, 0.0
    tstat = r * np.sqrt(df / (1.0 - r * r))
    return r, float(2.0 * _tdist.sf(abs(tstat), df))


def _r_label(r, scheme='cohen'):
    """Label for a correlation coefficient (Pearson r or Spearman rho), Cohen's
    values 0.1/0.3/0.5, under the effect_labels scheme; 'centred' matches MATLAB
    kbstat ``effprint('r')`` / ``effprint('rho')``."""
    return _cohen_label(r, _R_ANCHORS, scheme)


def _sig_stars(p, alpha=0.05, mode='cut'):
    """Significance stars of p at significance level alpha.

    mode (options.alpha_stars):
      'cut'   the usual levels (*** .001, ** .01, * .05), but a p at or above
              alpha is 'n.s.'; with alpha above .05, a p between .05 and alpha
              is marked '+'.
      'scale' the levels follow alpha: * alpha, ** alpha/5, *** alpha/50
              (alpha = .05 gives the usual .05/.01/.001).
      'keep'  the usual levels whatever alpha is, so with alpha below .05 a
              '*' can mark a p that is not significant at alpha; above .05 as
              'cut'.
    """
    if pd.isna(p):
        return ''
    if mode == 'scale':
        levels = (alpha / 50, alpha / 5, alpha)
    else:
        levels = (0.001, 0.01, 0.05)
    if mode == 'cut' and p >= alpha:
        return 'n.s.'
    for sym, lev in zip(('***', '**', '*'), levels):
        if p < lev:
            return sym
    return '+' if p < alpha else 'n.s.'


def _sig_key(alpha=0.05, mode='cut'):
    """The SIGNIFICANCE legend of Summary.txt for this alpha and alpha_stars."""
    lines = ['SIGNIFICANCE', '------------']
    if alpha != 0.05:
        lines.append(f"  alpha = {alpha:g} (alpha_stars = '{mode}')")
    if mode == 'scale':
        levels = (alpha / 50, alpha / 5, alpha)
    else:
        levels = (0.001, 0.01, 0.05)
    for sym, lev in zip(('***', '**', '*'), levels):
        if mode != 'cut' or lev <= alpha:
            lines.append(f'  {sym:<4} p < {lev:g}')
    if mode != 'scale' and alpha > 0.05:
        lines.append(f'  +    p < {alpha:g}')
    if mode == 'keep' and alpha < 0.05:
        lines.append(f'  n.s. p >= 0.05; significant only where p < {alpha:g}')
    else:
        lines.append(f'  n.s. p >= {alpha:g}')
    return lines


# User-facing y_correction value -> R p.adjust method name. Keys are lowercase;
# the option is matched case-insensitively.
_Y_CORRECTION_MAP = {
    'bonferroni':     'bonferroni',
    'holm':           'holm',
    'fdr':            'BH',   # Benjamini-Hochberg
    'fdr_correlated': 'BY',   # Benjamini-Yekutieli (valid under dependence)
}


# The posthoc_family values, and the emmeans `adjust=` values R's p.adjust can
# reproduce. Only the latter have a pooled form: 'tukey', 'mvt', 'dunnettx',
# 'scheffe' and 'sidak' are defined relative to the structure of ONE family (the
# number of means in it, the correlation among its contrasts), so there is no
# way to apply them to the union of several cells. Hence posthoc_family='cross'
# for those, which keeps them inside the cell where they are defined.
_POSTHOC_FAMILIES = ('cell', 'pooled', 'cross')
_POSTHOC_CONTRASTS = ('pairwise', 'revpairwise', 'trt.vs.ctrl')


# The band boundaries, which are the conventional rules of thumb rather than
# anything derived: >= 5 is worth flagging, >= 10 is severe. Summary.txt and
# VIF.xlsx list every predictor regardless -- a reader comparing terms wants the
# whole column, and a value below the flag is still information. The thresholds
# govern the verdict labels, the one-line note in the crowded diagnostics
# footer, and the warning.
_VIF_FLAG = 5.0
_VIF_SEVERE = 10.0


def _footer_tokens(text):
    """Split `text` at ' + ' and ' | ' that sit outside brackets.

    Paren-aware because a random-effect term carries both: breaking `(1 |
    Subject)` at its bar strands 'Subject)' on a line of its own, and `(1 +
    Period | Subject)` would come apart twice.
    """
    toks, cur, depth = [], '', 0
    i = 0
    while i < len(text):
        ch = text[i]
        if ch == '(':
            depth += 1
        elif ch == ')':
            depth = max(0, depth - 1)
        if depth == 0 and text[i:i + 3] in (' + ', ' | '):
            toks.append(cur + text[i:i + 2])     # keep the operator on this line
            cur = ''
            i += 3
            continue
        cur += ch
        i += 1
    if cur:
        toks.append(cur)
    return toks


def _wrap_footer(text, fig, fontsize=10):
    """Break `text` over as many lines as the figure width needs.

    The footer used to be a single line that silently ran past the edge of the
    page once a model had a few covariates. Measured against the real renderer
    rather than guessed from a character count, since the width depends on the
    font in force.
    """
    try:
        renderer = fig.canvas.get_renderer()
    except Exception:
        return text
    limit = fig.get_size_inches()[0] * fig.dpi * 0.94
    out, cur = [], ''
    for tok in _footer_tokens(text):
        trial = f'{cur} {tok}'.strip() if cur else tok
        probe = fig.text(0, 0, trial, fontsize=fontsize, fontstyle='italic')
        too_wide = probe.get_window_extent(renderer=renderer).width > limit
        probe.remove()
        if cur and too_wide:
            out.append(cur)
            cur = tok
        else:
            cur = trial
    out.append(cur)
    return '\n'.join(out)


def _vif_verdict(vif):
    """Conventional VIF bands. Rules of thumb, not tests: a high VIF on a
    nuisance covariate is far less troubling than one on the term under test."""
    return ('OK' if vif < _VIF_FLAG
            else 'concerning' if vif < _VIF_SEVERE else 'severe')

# Enumerated string options and the values they take, lower-cased. Kept in one
# table because the options used to disagree about both halves of the problem:
# some normalised case and raised on an unknown value, others took whatever they
# were given and quietly fell back, so `plot_style='Bar'` drew violins and a
# mistyped distribution fitted a Gaussian without a word.
#
# Deliberately absent: `posthoc_correction`, whose value goes to R, where the
# method names are case-sensitive ('BH', 'BY'); `df_method`, which has its own
# alias table and warns; and the free-text options (`fit_method`, `font`,
# `color_scheme`, `title`), which have no fixed set.
def _compare_parts(entry):
    """(factor, conditioning factors or None) of a posthoc_compare entry.

    'group' compares group within every cell of all other factors (None);
    'group | limb' within each level of limb, averaged over the rest, which is
    emmeans' `~ group | limb`. Several conditioning factors are joined by '*'
    or '+', as in emmeans.
    """
    var, bar, by = str(entry).partition('|')
    if not bar:
        return var.strip(), None
    return var.strip(), [b for b in re.split(r'[\s*+:]+', by) if b]


def _compare_label(entry):
    """File-name stem of a posthoc_compare entry: 'group_by_limb'."""
    var, by = _compare_parts(entry)
    return var if by is None else f"{var}_by_{'_'.join(by) or 'none'}"


# R functions an offset expression may call; any other name in it must be a column.
_R_MATH_FUNCTIONS = ('log', 'log2', 'log10', 'log1p', 'exp', 'sqrt', 'abs',
                     'pmax', 'pmin', 'I')

# Column of the analysed data that holds y before options.y_transform, for the
# data plots, which show original units.
_Y_UNTRANSFORMED = '_y_untransformed'

# Options that may take one value per dependent variable, matched to y by
# position like y_units; see Kbstat._normalize_per_y_options.
_FILE_COL = 'file'       # source file of each row when in_file names several
_DATA_EXTENSIONS = ('.csv', '.xlsx', '.xls')   # read from folders and patterns
_WIDE_ROW = 'wide_row'   # options.id created by wide2long when none is set
_WIDE_VALUE = 'value'    # options.y for wide2long's stacked values when none is set
_PER_Y_OPTIONS = ('distribution', 'link', 'constraints', 'offset', 'y_transform',
                  'wide2long', 'binomial_n')

# Column of the analysed data holding the number of trials of options.binomial_n,
# passed to glmmTMB as the binomial weights; see Kbstat._apply_trials.
_TRIALS_COL = '.kbstat_trials'
# Column holding y as counted, before _apply_trials makes it the proportion.
_Y_SUCCESSES = '.kbstat_successes'
# Column holding an ordinal y as in the file, before _apply_ordinal codes it 1..K.
_Y_ORDINAL_LABEL = '.kbstat_y_label'

_ENUM_OPTIONS = {
    'distribution':       ('normal', 'gaussian', 'binomial', 'poisson',
                           'negative_binomial', 'gamma', 'inverse_gaussian',
                           'tweedie', 'beta_binomial', 'ordinal'),
    'plot_style':         ('violin', 'bar', 'auto'),
    'figure_display':     ('save_only', 'show_close', 'show_keep'),
    'x_label':            ('variable_below_levels', 'variable_equals_level',
                           'levels', 'none'),
    'y_label':            ('variable_with_units', 'variable_only', 'none'),
    'correlation_method': ('pearson', 'spearman'),
    'correlation_correction': ('holm', 'fdr', 'none'),
    'posthoc_method':     ('emm',),
    'effect_labels':      ('cohen', 'centred'),
    'alpha_stars':        ('cut', 'scale', 'keep'),
}

# Rank contributed by each candidate interaction term, given the terms already
# accepted. Returns one row per candidate: (nominal df, estimable df). Written in
# R rather than Python because model.matrix applies the same contrast coding the
# fit will use, so the ranks are the ones lme4 would see.
_R_TERM_RANKS = """
kbstat_term_ranks <- function(d, base, cands) {
  cur <- base
  out <- list()
  X <- model.matrix(as.formula(paste("~", cur)), d)
  r0 <- qr(X)$rank; c0 <- ncol(X)
  for (t in cands) {
    f  <- paste("~", paste(c(cur, t), collapse = " + "))
    Xi <- model.matrix(as.formula(f), d)
    ri <- qr(Xi)$rank; ci <- ncol(Xi)
    out[[length(out) + 1]] <- c(ci - c0, ri - r0)
    if (ri - r0 > 0) {
      cur <- paste(c(cur, t), collapse = " + ")
      r0 <- ri; c0 <- ci
    }
  }
  do.call(rbind, out)
}
"""

# Accepted alternative spellings: {alias: canonical}. Synonyms, not deprecations
# -- neither spelling warns and neither is preferred. Resolved in __init__ and
# again in _normalize_options, so a synonym set after construction still takes.
_OPTION_SYNONYMS = {
    'correlate':  'correlation',
    'constraint': 'constraints',
    'clda':       'baseline',
}
_POSTHOC_ADJUST_MAP = {
    'holm': 'holm', 'hochberg': 'hochberg', 'hommel': 'hommel',
    'bonferroni': 'bonferroni', 'bh': 'BH', 'by': 'BY', 'fdr': 'fdr',
    'none': 'none',
}


def _adjust_pvalues(pvals, method):
    """Adjust a vector of p-values with R's p.adjust. `method` is a user-facing
    y_correction value or a posthoc_correction value (lowercased in both cases).
    NaNs are preserved and excluded from the family size n, so the adjustment is
    over the present p-values only."""
    p = np.asarray(pvals, dtype=float)
    out = np.full(p.shape, np.nan)
    mask = ~np.isnan(p)
    if not mask.any():
        return out
    r_method = _Y_CORRECTION_MAP.get(method) or _POSTHOC_ADJUST_MAP[method]
    adjusted = ro.r['p.adjust'](ro.FloatVector(p[mask].tolist()), method=r_method)
    out[mask] = np.asarray(adjusted, dtype=float)
    return out


def _multiple_comparisons_table(results, method, alpha=0.05, mode='cut'):
    """Build the across-dependent-variable correction table. For each model term,
    the per-y p-values form one family and are adjusted together. Returns a long
    DataFrame (variable, Term, p, p_corrected, significance, method), or None."""
    recs = []
    for res in results:
        anova = res.anova
        if anova is None:
            continue
        adf = anova.to_pandas() if hasattr(anova, 'to_pandas') else anova
        for _, row in adf.iterrows():
            recs.append({'variable': res.y, 'split': getattr(res, 'split', ''),
                         'Term': str(row['Term']), 'p': float(row['p'])})
    df = pd.DataFrame(recs)
    if df.empty:
        return None
    df['p_corrected'] = np.nan
    for _, idx in df.groupby(['Term', 'split']).groups.items():
        df.loc[idx, 'p_corrected'] = _adjust_pvalues(df.loc[idx, 'p'].values, method)
    df['significance'] = df['p_corrected'].apply(lambda v: _sig_stars(v, alpha, mode))
    df['method'] = method
    if not (df['split'] != '').any():
        df = df.drop(columns='split')
        return df.sort_values(['Term', 'p']).reset_index(drop=True)
    return df.sort_values(['split', 'Term', 'p']).reset_index(drop=True)


def _split_correction_table(workers, split_col, method, alpha=0.05, mode='cut'):
    """Correct every post-hoc contrast, and every ANOVA term, across the levels of
    options.split. One family per contrast: same compared levels and same
    conditioning cell in each worker (one worker per split level). pCorr (after the
    within-model correction) is adjusted; the result is written back to each
    worker's post-hoc table as pSplit (with the significance column recomputed)
    and into its plot contrasts, so the data plots draw pSplit. Returns the long
    table for SplitCorrection.xlsx, or None."""
    recs = []
    for w in workers:
        for var, ph in (w.posthoc_by_var or {}).items():
            fac = _compare_parts(var)[0]
            if ph is None or len(ph) == 0 or f'{fac}_1' not in ph.columns:
                continue
            key_cols = (list(ph.columns[:list(ph.columns).index(f'{fac}_1')])
                        + [f'{fac}_1', f'{fac}_2'])
            for i, row in ph.iterrows():
                recs.append({'kind': 'posthoc', 'factor': var, split_col: w._split_level,
                             'key': tuple(str(row[c]) for c in key_cols), '_w': w, '_i': i,
                             **{c: row[c] for c in key_cols},
                             'p': float(row['p']), 'pCorr': float(row['pCorr'])})
        at = w.anova_table
        if at is not None:
            adf = at.to_pandas() if hasattr(at, 'to_pandas') else at
            for _, row in adf.iterrows():
                recs.append({'kind': 'anova', 'factor': str(row['Term']), split_col: w._split_level,
                             'key': (str(row['Term']),), '_w': None, '_i': None,
                             'Term': str(row['Term']), 'p': float(row['p']),
                             'pCorr': float(row['p'])})
    if not recs:
        return None
    df = pd.DataFrame(recs)
    df['pSplit'] = np.nan
    for _, idx in df.groupby(['kind', 'factor', 'key']).groups.items():
        df.loc[idx, 'pSplit'] = _adjust_pvalues(df.loc[idx, 'pCorr'].values, method)
    # Write pSplit back into each worker's post-hoc tables and plot contrasts.
    for w in workers:
        for var, ph in (w.posthoc_by_var or {}).items():
            mine = df[(df['kind'] == 'posthoc') & (df['factor'] == var) & (df['_w'] == w)]
            if mine.empty:
                continue
            ph['pSplit'] = np.nan
            ph.loc[mine['_i'].values, 'pSplit'] = mine['pSplit'].values
            ph['significance'] = ph['pSplit'].apply(lambda v: _sig_stars(v, alpha, mode))
            ct = (w.contrasts_by_var or {}).get(var)
            if ct is not None and len(ct):
                by = list(ph.columns[:list(ph.columns).index(f'{_compare_parts(var)[0]}_1')])
                # The table leads with a marginal block ('any' in every conditioning
                # column) that the plot contrasts do not have; the remaining rows
                # are the plot contrasts in the same order.
                cond = ph[~ph[by].eq('any').any(axis=1)] if by else ph
                if len(cond) == len(ct):
                    ct = ct.copy()
                    ct['p.value'] = cond['pSplit'].values
                    w.contrasts_by_var[var] = ct
    out = df.drop(columns=['_w', '_i', 'key'])
    out['significance'] = out['pSplit'].apply(lambda v: _sig_stars(v, alpha, mode))
    out['method'] = method
    lead = ['kind', 'factor', split_col]
    return out[lead + [c for c in out.columns if c not in lead]]


def _d_label(d, scheme='cohen'):
    """Cohen's d label (Cohen's values 0.2/0.5/0.8) under the effect_labels
    scheme; 'centred' matches MATLAB kbstat ``effprint('d')``."""
    return _cohen_label(d, _D_ANCHORS, scheme)

