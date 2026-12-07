"""
Cumulative link (mixed) model wrapper for ordinal outcomes, via the R package ordinal.

An ordinal outcome -- a rating from 1 to 5, a pain scale, "worse / same /
better" -- has ordered categories with no known spacing. A normal model
treats the scores as equally spaced numbers and can predict values off the
scale; the binomial needs successes out of n. The cumulative link model
fits the ordering and nothing more: P(y <= j) = F(theta_j - eta), with one
threshold theta_j between neighbouring categories and one linear predictor
eta per observation, shared by every threshold (proportional odds).

ordinal::clmm fits it with random effects, ordinal::clm without. emmeans
supports both: on the latent scale (eta, where contrasts are log odds ratios)
for the tests, and as the expected category (mode = "mean.class") for the
values shown in tables and plots.

The class exposes the interface kbstat.py expects from a model object, as
GlmmTMB does (fit / anova / emmeans / set_factors / set_contrasts and the
r_model, residuals, fits, result_anova, coefs, fit_stats attributes).

The outcome column must hold the category codes 1..K; kbstat.py recodes y
before the fit (Kbstat._apply_ordinal) and keeps the labels for display.
"""

import re
import warnings

import numpy as np
import pandas as pd
import rpy2.robjects as ro
from rpy2.robjects import pandas2ri, default_converter
from rpy2.robjects.conversion import localconverter

_R_DATA = '.__kbstat_ord_data__'
_R_MODEL = '.__kbstat_ord_model__'

# Probability of each category for every observation, with the random effects
# at their conditional modes: eta = X beta + sum over terms of Z_g b_g, then
# F(theta_j - eta). Built per random term from ranef(), not from clmm's own Zt
# and ranef slots, whose order did not match for several terms. Checked
# against clmm's fitted values (the probability of the observed category) to
# 1e-16 for intercepts, slopes, crossed and interaction grouping factors and
# clm. Used for the fitted values (expected category) and to simulate
# responses for the DHARMa residuals.
_R_HELPERS = r'''
.__kbstat_ord_probs__ <- function(m, data) {
    tt <- delete.response(terms(m))
    X <- model.matrix(tt, model.frame(tt, data))
    X <- X[, colnames(X) != "(Intercept)", drop = FALSE]
    eta <- if (ncol(X)) drop(X %*% m$beta[colnames(X)]) else rep(0, nrow(data))
    bars <- (if (requireNamespace("reformulas", quietly = TRUE)) reformulas::findbars else lme4::findbars)(formula(m$call$formula))
    if (length(bars)) {
        re <- ordinal::ranef(m)
        # clmm codes the random-effect design with R's default contrasts,
        # whatever coding the factors carry for the fixed effects.
        dr <- data
        for (v in names(dr)) if (is.factor(dr[[v]])) attr(dr[[v]], "contrasts") <- NULL
        for (i in seq_along(bars)) {
            g <- deparse(bars[[i]][[3]])
            Xr <- model.matrix(as.formula(paste("~", deparse(bars[[i]][[2]]))), dr)
            grp <- interaction(lapply(strsplit(g, ":")[[1]], function(v) data[[v]]),
                               sep = ":", drop = TRUE)
            b <- as.matrix(re[[g]])[as.character(grp), colnames(Xr), drop = FALSE]
            eta <- eta + rowSums(Xr * b)
        }
    }
    F <- switch(m$link, logit = plogis, probit = pnorm, cloglog = function(x) 1 - exp(-exp(x)),
                loglog = function(x) exp(-exp(-x)), cauchit = pcauchy)
    cum <- cbind(sapply(m$alpha, function(th) F(th - eta)), 1)
    cbind(cum[, 1], cum[, -1, drop = FALSE] - cum[, -ncol(cum), drop = FALSE])
}
'''


def _ordinal_version() -> str:
    try:
        return str(ro.r('as.character(packageVersion("ordinal"))')[0])
    except Exception:
        return '?'


class Clmm:
    """Ordinal engine backed by ordinal::clmm (random effects) or ordinal::clm."""

    def __init__(self, formula: str, data: pd.DataFrame, link: str = 'logit',
                 n_levels: int = 0):
        self.formula = formula
        self._pd_data = data
        self.link = link if link not in ('', 'auto', 'default') else 'logit'
        self.n_levels = int(n_levels)
        self.has_random = '|' in formula
        self.y = formula.split('~', 1)[0].strip()
        self.family = 'ordinal'
        self.r_model = None
        self.residuals = None
        self.fits = None
        self.probs = None
        self.result_anova = None
        self.result_fit_stats = None
        self.fit_stats = None
        self.coefs = None
        self.convergence_problem = None
        self.factors = {}
        self._r_contrasts = {}

    # ------------------------------------------------------------------
    def fit(self, summarize=False):
        if not int(ro.r('as.integer(requireNamespace("ordinal", quietly = TRUE))')[0]):
            raise RuntimeError(
                "distribution = 'ordinal' needs the R package 'ordinal', which is not "
                "installed. Run kbstatpy.update(), or install it in R with "
                "install.packages('ordinal').")
        self._push_data()
        ro.r(_R_HELPERS)
        fn = 'clmm' if self.has_random else 'clm'
        try:
            ro.r(f'''
            suppressMessages(library(ordinal))
            {_R_MODEL} <- ordinal::{fn}({self.formula}, data = {_R_DATA},
                                         link = "{self.link}")
            ''')
        except Exception as exc:
            raise RuntimeError(
                f"The ordinal model could not be fitted (ordinal {_ordinal_version()}): "
                f"{str(exc).strip()}") from exc
        self.r_model = ro.r(_R_MODEL)
        self._check_convergence()
        self.probs = np.asarray(ro.r(f'.__kbstat_ord_probs__({_R_MODEL}, {_R_DATA})'),
                                dtype=float)
        k = np.arange(1, self.probs.shape[1] + 1)
        self.fits = self.probs @ k                      # expected category
        y = np.asarray(ro.r(f'as.integer({_R_DATA}[["{self.y}"]])'), dtype=float)
        self.residuals = y - self.fits
        self._extract_coefs()
        self._extract_fit_stats()

    def anova(self, jointtest_kwargs=None, **kwargs):
        """Wald tests of each term via emmeans::joint_tests on the latent scale."""
        ro.r('suppressMessages(library(emmeans))')
        ro.r(f'.__kbstat_jt__ <- as.data.frame(joint_tests({_R_MODEL}))')
        with localconverter(default_converter + pandas2ri.converter):
            df = ro.conversion.rpy2py(ro.r('.__kbstat_jt__'))
        self.result_anova = df.rename(columns={'F.ratio': 'F_ratio', 'p.value': 'p_value'})

    def emmeans(self, marginal_var: str, by=None, p_adjust: str = 'holm', **kwargs):
        ro.r('suppressMessages(library(emmeans))')
        ro.r(f'.__kbstat_emm_df__ <- as.data.frame(emmeans({_R_MODEL}, ~ {marginal_var}, '
             f'mode = "mean.class"))')
        with localconverter(default_converter + pandas2ri.converter):
            return ro.conversion.rpy2py(ro.r('.__kbstat_emm_df__'))

    def set_factors(self, factors_and_levels):
        if isinstance(factors_and_levels, str):
            factors_and_levels = [factors_and_levels]
        if isinstance(factors_and_levels, list):
            factors_and_levels = {f: None for f in factors_and_levels}
        self.factors = dict(factors_and_levels)

    def set_contrasts(self, contrasts: dict, normalize=False):
        # The factors were coded contr.sum before the fit (kbstat.py passes the
        # coding in with the data), because clm/clmm read the contrasts at fit
        # time and keep them in the model; recoding the data afterwards, as for
        # glmmTMB, would change nothing.
        self._r_contrasts = contrasts

    def is_singular(self, tol: float = 1e-4) -> bool:
        """A random-effect SD at zero or a correlation at +/-1."""
        if not self.has_random:
            return False
        try:
            return bool(ro.r(f'''
            local({{
                bad <- FALSE
                for (m in ordinal::VarCorr({_R_MODEL})) {{
                    sds <- attr(m, "stddev"); cr <- attr(m, "correlation")
                    if (length(sds) && any(sds < {tol})) bad <- TRUE
                    if (!is.null(cr)) {{
                        off <- cr[upper.tri(cr)]
                        if (length(off) && any(abs(off) > 1 - {tol})) bad <- TRUE
                    }}
                }}
                bad
            }})''')[0])
        except Exception:
            return False

    def variance_components(self):
        """(group, term, variance) rows of the random effects; no residual."""
        if not self.has_random:
            return []
        rows = []
        try:
            vc = ro.r(f'ordinal::VarCorr({_R_MODEL})')
            names = list(ro.r('names')(vc))
            for g, m in zip(names, vc):
                mat = np.asarray(m, dtype=float)
                terms = list(ro.r('rownames')(m))
                for i, t in enumerate(terms):
                    rows.append((str(g), str(t), float(mat[i, i])))
        except Exception:
            return []
        return rows

    def nominal_test(self, fixed_formula: str):
        """Likelihood-ratio test of proportional odds per term, on the model
        without random effects (ordinal::nominal_test supports clm only).

        Returns a DataFrame (term, df, LRT, p), or None if it cannot be run.
        """
        try:
            ro.r(f'''
            .__kbstat_nt__ <- local({{
                m0 <- ordinal::clm({fixed_formula}, data = {_R_DATA}, link = "{self.link}")
                nt <- suppressWarnings(ordinal::nominal_test(m0))
                nt <- as.data.frame(nt)[-1, c("Df", "LRT", "Pr(>Chi)"), drop = FALSE]
                data.frame(term = rownames(nt), df = nt$Df, LRT = nt$LRT,
                           p = nt[["Pr(>Chi)"]], check.names = FALSE)
            }})''')
            with localconverter(default_converter + pandas2ri.converter):
                return ro.conversion.rpy2py(ro.r('.__kbstat_nt__')).reset_index(drop=True)
        except Exception:
            return None

    def simulate(self, n_sim: int, seed: int = 42):
        """n_obs x n_sim matrix of category codes drawn from the fitted
        probabilities (random effects at their conditional modes)."""
        p = self.probs
        rng = np.random.default_rng(seed)
        cum = np.cumsum(p, axis=1)
        cum[:, -1] = 1.0
        u = rng.random((p.shape[0], n_sim))
        return 1 + (u[:, :, None] > cum[:, None, :-1]).sum(axis=2)

    # ------------------------------------------------------------------
    def _push_data(self):
        with localconverter(default_converter + pandas2ri.converter):
            ro.globalenv[_R_DATA] = pandas2ri.py2rpy(self._pd_data)
        # Text columns as factors: a grouping term like (1 | subject:session)
        # needs factors to cross, and clmm stops on character vectors there.
        ro.r(f'for (.v in names({_R_DATA})) if (is.character({_R_DATA}[[.v]])) '
             f'{_R_DATA}[[.v]] <- factor({_R_DATA}[[.v]])')
        k = self.n_levels or int(np.nanmax(self._pd_data[self.y]))
        ro.r(f'{_R_DATA}[["{self.y}"]] <- factor({_R_DATA}[["{self.y}"]], '
             f'levels = 1:{k}, ordered = TRUE)')
        for col, contrast in (self._pending_contrasts or {}).items():
            ro.r(f'{_R_DATA}[["{col}"]] <- as.factor({_R_DATA}[["{col}"]])')
            ro.r(f'contrasts({_R_DATA}[["{col}"]]) <- {contrast}(nlevels({_R_DATA}[["{col}"]]))')

    #: Factors and their coding, set by kbstat.py before fit().
    _pending_contrasts = None

    def _check_convergence(self):
        problems = []
        try:
            code = ro.r(f'{_R_MODEL}$optRes$convergence' if self.has_random
                        else f'{_R_MODEL}$convergence$code')
            code = int(code[0]) if len(code) else 0
        except Exception:
            code = 0
        if code != 0:
            problems.append(f'the optimizer stopped without converging (code {code})')
        try:
            ok = bool(ro.r(f'all(is.finite(sqrt(diag(vcov({_R_MODEL})))))')[0])
        except Exception:
            ok = False
        if not ok:
            problems.append('the Hessian is singular, so standard errors and tests '
                            'are not valid')
        self.convergence_problem = '; '.join(problems) or None
        if problems:
            warnings.warn(f'ordinal: {self.convergence_problem}. Results for this fit '
                          'may be unreliable.', stacklevel=2)

    def _extract_coefs(self):
        ro.r(f'''
        .__kbstat_coefs__ <- as.data.frame(summary({_R_MODEL})$coefficients)
        .__kbstat_coefs__$term <- rownames(.__kbstat_coefs__)
        rownames(.__kbstat_coefs__) <- NULL
        ''')
        with localconverter(default_converter + pandas2ri.converter):
            df = ro.conversion.rpy2py(ro.r('.__kbstat_coefs__'))
        # Thresholds are named "1|2", "2|3": the cut between neighbouring
        # categories. Say so, so they are not read as interaction terms.
        df['term'] = [f'threshold {t}' if re.fullmatch(r'\d+\|\d+', str(t)) else t
                      for t in df['term']]
        df.index = range(1, len(df) + 1)
        self.coefs = df

    def _extract_fit_stats(self):
        ro.r(f'''
        .__kbstat_fs__ <- data.frame(AIC = AIC({_R_MODEL}), BIC = BIC({_R_MODEL}),
                                     logLik = as.numeric(logLik({_R_MODEL})),
                                     deviance = -2 * as.numeric(logLik({_R_MODEL})))
        ''')
        with localconverter(default_converter + pandas2ri.converter):
            self.result_fit_stats = ro.conversion.rpy2py(ro.r('.__kbstat_fs__'))
        self.fit_stats = self.result_fit_stats
