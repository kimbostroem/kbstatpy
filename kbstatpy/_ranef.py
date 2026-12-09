"""Random effects: variance components, likelihood-ratio tests of random terms,
and per-group estimates (conditional modes) with each group's own contrasts.

Three questions a mixed model answers that its fixed-effect table does not:

* How large is each source of variation? (`variance_rows`) Reported for every
  engine, on the link scale, with the distribution-specific residual where
  there is one to compare against.
* Does a grouping factor vary beyond what the other terms explain?
  (`split_random` / `assemble` build the model without it; `chibar_p` gives
  the boundary-corrected p.) A variance cannot be negative, so its null value
  0 lies on the edge of the parameter space and the likelihood-ratio statistic
  is not chi-square with the naive df: for one variance it is a 50:50 mixture
  of chi2_0 and chi2_1 (Self & Liang 1987; Stram & Lee 1994), and the naive p
  is twice the right one.
* What did each group do? (`modes`, `combined`) The conditional modes (BLUPs)
  and, for a term like subject:condition, each subject's own condition
  contrast: the fixed contrast plus the difference of that subject's modes.

The R side is defined once per session (`_ensure`) and works for glmmTMB and
lme4 fits alike; `engine` says which.
"""

import re

import numpy as np
import pandas as pd
import rpy2.robjects as ro
import scipy.stats as stats

# Combined per-group effects on the link scale: for each unit (e.g. subject)
# and each cell of the fixed factors, the fixed cell mean (emmeans' linear
# function, so other factors are averaged as in the EMMs) plus every
# intercept mode indexed by that unit and that cell; then pairwise contrasts
# of each fixed factor of the requested term within the unit.
#
# The standard errors are prediction-error SEs from the joint covariance of
# the fixed effects and the modes, so the uncertainty of the population
# contrast and of the unit's deviation from it both count, with their
# covariance. glmmTMB: TMB's joint precision of all parameters (the same
# matrix predict(se.fit = TRUE) uses; the cell SEs agree to machine
# precision). lme4: Henderson's mixed-model equations at the estimated
# variance parameters, sigma^2 * C^-1, which lme4 does not export.
#
# A level of a term that has no data for a unit (a subject who never wore
# insole bs) has mode 0 and its full variance; it enters through E, a column
# per such level, so a contrast that uses it twice is not counted twice.
_R_SRC = r'''
.kbstat_re_modes <- function(m, engine) {
  r <- if (engine == "glmmTMB") as.data.frame(glmmTMB::ranef(m, condVar = TRUE))
       else as.data.frame(lme4::ranef(m, condVar = TRUE))
  if (!is.null(r$component)) r <- r[r$component == "cond", ]
  data.frame(group = as.character(r$grpvar), term = as.character(r$term),
             level = as.character(r$grp), estimate = r$condval, SD = r$condsd,
             stringsAsFactors = FALSE)
}

.kbstat_re_vc <- function(m) {
  vc <- glmmTMB::VarCorr(m)$cond
  if (!length(vc)) return(data.frame(group = character(), term = character(),
                                     variance = numeric()))
  do.call(rbind, lapply(names(vc), function(g) {
    v <- as.matrix(vc[[g]])
    tn <- colnames(v); if (is.null(tn)) tn <- "(Intercept)"
    data.frame(group = g, term = tn, variance = diag(v), stringsAsFactors = FALSE)
  }))
}

.kbstat_re_combined <- function(m, engine, term, unit, xf) {
  suppressMessages(library(emmeans))
  if (engine == "glmmTMB") {
    re <- m$modelInfo$reTrms$cond; cnms <- re$cnms; fl <- re$flist
    vcs <- lapply(glmmTMB::VarCorr(m)$cond, function(v) diag(as.matrix(v)))
    labs <- attr(terms(formula(m)), "term.labels")
  } else {
    cnms <- m@cnms; fl <- lme4::getME(m, "flist")
    vcs <- lapply(lme4::VarCorr(m), function(v) diag(as.matrix(v)))
    labs <- attr(terms(formula(m)), "term.labels")
  }
  labs <- strsplit(labs[!grepl("|", labs, fixed = TRUE)], ":", fixed = TRUE)
  asgn <- attr(fl, "assign")
  nc <- lengths(cnms); nl <- vapply(fl, nlevels, 1L)[asgn]
  Gp <- c(0, cumsum(nc * nl))
  tvars <- lapply(names(cnms), function(s) strsplit(s, ":", fixed = TRUE)[[1]])
  ti <- which(vapply(tvars, function(v) setequal(v, strsplit(term, ":", fixed = TRUE)[[1]]), TRUE))[1]
  if (is.na(ti)) stop("term not found: ", term)
  cellf <- intersect(tvars[[ti]], xf)
  keep <- which(vapply(seq_along(cnms), function(t)
    all(unit %in% tvars[[t]]) && all(tvars[[t]] %in% c(unit, xf)), TRUE))
  if (any(vapply(keep, function(t) !identical(cnms[[t]], "(Intercept)"), TRUE)))
    stop("a random term of the unit has slopes; combined effects need intercepts only")
  rg <- if (engine == "glmmTMB") emmeans(m, xf) else emmeans(m, xf, lmer.df = "asymptotic")
  L <- rg@linfct; grid <- rg@grid[xf]
  p <- ncol(L); q <- Gp[length(Gp)]
  tl <- strsplit(levels(fl[[asgn[ti]]]), ":", fixed = TRUE)
  if (any(lengths(tl) != length(tvars[[ti]])))
    stop("a level of ", term, " contains ':', which cannot be split into its factors")
  tl <- do.call(rbind, tl); colnames(tl) <- tvars[[ti]]
  units <- unique(as.data.frame(tl[, unit, drop = FALSE], stringsAsFactors = FALSE))
  rownames(units) <- NULL
  ncell <- nrow(grid); nu <- nrow(units)
  A <- matrix(0, p + q, ncell * nu)
  miss <- character(); missvar <- numeric(); Ecol <- list()
  j <- 0
  for (u in seq_len(nu)) for (c in seq_len(ncell)) {
    j <- j + 1
    A[seq_len(p), j] <- L[c, ]
    vals <- c(unlist(units[u, ]), vapply(grid[c, , drop = FALSE], as.character, ""))
    names(vals) <- c(unit, xf)
    for (t in keep) {
      lev <- paste(vals[tvars[[t]]], collapse = ":")
      k <- match(lev, levels(fl[[asgn[t]]]))
      if (is.na(k)) {
        key <- paste(t, lev); mi <- match(key, miss)
        if (is.na(mi)) { miss <- c(miss, key); missvar <- c(missvar, vcs[[t]][1]); mi <- length(miss) }
        Ecol[[length(Ecol) + 1]] <- c(mi, j)
      } else A[p + Gp[t] + k, j] <- 1
    }
  }
  E <- matrix(0, length(miss), ncell * nu)
  for (e in Ecol) E[e[1], e[2]] <- 1
  if (engine == "glmmTMB") {
    sdr <- TMB::sdreport(m$obj, par.fixed = m$fit$par, getJointPrecision = TRUE)
    Q <- Matrix::forceSymmetric(Matrix::Matrix(sdr$jointPrecision, sparse = TRUE))
    ib <- which(rownames(sdr$jointPrecision) == "beta")
    iu <- which(rownames(sdr$jointPrecision) == "b")
    est <- c(sdr$par.fixed[names(sdr$par.fixed) == "beta"],
             sdr$par.random[names(sdr$par.random) == "b"])
    pv <- function(B) { F <- matrix(0, nrow(Q), ncol(B)); F[c(ib, iu), ] <- B
      colSums(F * as.matrix(Matrix::solve(Q, F))) }
  } else {
    X <- lme4::getME(m, "X"); Lam <- lme4::getME(m, "Lambda")
    ZL <- lme4::getME(m, "Z") %*% Lam
    C <- rbind(cbind(Matrix::crossprod(X), Matrix::crossprod(X, ZL)),
               cbind(Matrix::crossprod(ZL, X), Matrix::crossprod(ZL) + Matrix::Diagonal(q)))
    est <- c(lme4::fixef(m), as.vector(lme4::getME(m, "b")))
    s2 <- sigma(m)^2
    pv <- function(B) {
      Bs <- rbind(B[seq_len(p), , drop = FALSE],
                  as.matrix(Matrix::t(Lam) %*% B[-seq_len(p), , drop = FALSE]))
      s2 * colSums(Bs * as.matrix(Matrix::solve(C, Bs))) }
  }
  sev <- function(B, Em) sqrt(pv(B) + if (nrow(Em)) colSums(Em^2 * missvar) else 0)
  fixed <- function(B) as.vector(crossprod(B[seq_len(p), , drop = FALSE], est[seq_len(p)]))
  cells <- cbind(units[rep(seq_len(nu), each = ncell), , drop = FALSE],
                 grid[rep(seq_len(ncell), nu), , drop = FALSE])
  rownames(cells) <- NULL
  for (f in xf) cells[[f]] <- as.character(cells[[f]])
  cells$fixed <- fixed(A); cells$estimate <- as.vector(crossprod(A, est))
  cells$SE <- sev(A, E)

  rows <- list(); B <- list(); EB <- list()
  for (F in cellf) {
    partners <- unique(c(unlist(lapply(labs, function(l) if (F %in% l) l)),
                         unlist(lapply(keep, function(t) if (F %in% tvars[[t]]) tvars[[t]]))))
    by <- setdiff(intersect(xf, partners), F)
    levF <- levels(grid[[F]])
    byc <- if (length(by)) unique(grid[by]) else data.frame(row.names = 1)
    for (u in seq_len(nu)) for (b in seq_len(nrow(byc))) {
      inb <- rep(TRUE, ncell)
      for (v in by) inb <- inb & as.character(grid[[v]]) == as.character(byc[b, v])
      for (i in seq_along(levF)) for (k in seq_along(levF)) if (i < k) {
        ci <- (u - 1) * ncell + which(inb & grid[[F]] == levF[i])
        ck <- (u - 1) * ncell + which(inb & grid[[F]] == levF[k])
        B[[length(B) + 1]] <- rowMeans(A[, ci, drop = FALSE]) - rowMeans(A[, ck, drop = FALSE])
        EB[[length(EB) + 1]] <- if (nrow(E)) rowMeans(E[, ci, drop = FALSE]) -
                                              rowMeans(E[, ck, drop = FALSE]) else numeric()
        rows[[length(rows) + 1]] <- data.frame(
          units[u, , drop = FALSE], factor = F,
          contrast = paste(levF[i], "-", levF[k]),
          by = if (length(by)) paste(by, "=", vapply(byc[b, , drop = FALSE], as.character, ""),
                                     collapse = ", ") else "",
          stringsAsFactors = FALSE, row.names = NULL)
      }
    }
  }
  if (!length(rows)) return(list(cells = cells, contrasts = NULL))
  ct <- do.call(rbind, rows)
  Bm <- do.call(cbind, B)
  Em <- if (nrow(E)) do.call(cbind, EB) else matrix(0, 0, ncol(Bm))
  ct$fixed <- fixed(Bm); ct$estimate <- as.vector(crossprod(Bm, est))
  ct$SE <- sev(Bm, Em)
  list(cells = cells, contrasts = ct)
}
'''

_defined = False


def _ensure():
    global _defined
    if not _defined:
        ro.r(_R_SRC)
        _defined = True


def _df(r_df):
    import rpy2.robjects.pandas2ri as p2ri
    from rpy2.robjects import default_converter
    from rpy2.robjects.conversion import localconverter
    with localconverter(default_converter + p2ri.converter):
        out = ro.conversion.rpy2py(r_df)
    return out.reset_index(drop=True)


# --- the random part of a formula ---------------------------------------------

# One random term: an optional covariance-structure wrapper (glmmTMB's diag),
# the model inside the bars, one bar or lme4's double bar, the grouping term.
_BAR = re.compile(r'(\w*)\(\s*([^()|]*?)\s*(\|\|?)\s*([^()|]+?)\s*\)')


def split_random(formula):
    """(lhs, fixed right-hand side, random terms) of a model formula.

    Each random term is a dict(wrap, left, bar, group). A nested grouping term
    is expanded as lme4 does, (1 | a/b) -> (1 | a) + (1 | a:b), so that one
    level of the nesting can be dropped on its own.
    """
    lhs, _, rhs = formula.partition('~')
    terms = []
    for m in _BAR.finditer(rhs):
        wrap, left, bar, grp = m.groups()
        parts = [p.strip() for p in grp.split('/')]
        for i in range(len(parts)):
            terms.append(dict(wrap=wrap, left=left.strip(), bar=bar,
                              group=':'.join(parts[:i + 1])))
    fixed = _BAR.sub('', rhs)
    fixed = re.sub(r'(\+\s*)+\+', '+', fixed)
    fixed = re.sub(r'\+\s*$', '', re.sub(r'^\s*\+', '', fixed.strip())).strip()
    return lhs.strip(), fixed or '1', terms


def term_text(t):
    return f"{t['wrap']}({t['left']} {t['bar']} {t['group']})"


def assemble(lhs, fixed, terms):
    rhs = ' + '.join([fixed] + [term_text(t) for t in terms])
    return f'{lhs} ~ {rhs}'


def group_key(name):
    """A grouping term as a set of variables: subject:condition and
    condition:subject (lme4 writes nested terms inner first) are one term.
    lme4's double bar splits (1 + x || g) into groups g, g.1, ...: one term."""
    name = re.sub(r'\.\d+$', '', str(name).strip())
    return frozenset(v.strip() for v in name.split(':') if v.strip())


def parse_term_list(value, allow_joint):
    """Normalise random_test / random_estimates: '' -> [], 'all' -> 'all',
    else a list of tests, each a list of grouping terms. A '+' inside one
    entry (or an inner list) makes a joint test."""
    if value is None or value is False:
        return []
    if isinstance(value, str):
        v = value.strip()
        if not v or v.lower() in ('none', 'off', 'false'):
            return []
        if v.lower() == 'all':
            return 'all'
        value = [s for s in v.split(',')]
    out = []
    for entry in value:
        parts = (list(entry) if isinstance(entry, (list, tuple))
                 else str(entry).split('+'))
        parts = [p.strip().replace(' ', '') for p in parts if str(p).strip()]
        if not parts:
            continue
        if len(parts) > 1 and not allow_joint:
            raise ValueError(f"random_estimates takes single terms, not {entry!r}")
        out.append(parts)
    return out


# --- likelihood-ratio test ------------------------------------------------------

def chibar_p(lr, k):
    """p of a likelihood-ratio statistic for k variances tested at zero.

    The null distribution is the chi-bar-square mixture sum_j C(k, j) 2^-k
    chi2_j (Self & Liang 1987), exact when the k components are estimated
    independently of each other and approximate otherwise; for k = 1 it is
    the familiar 50:50 mixture of chi2_0 (a point mass at 0) and chi2_1, i.e.
    half the naive p.
    """
    from math import comb
    lr = max(float(lr), 0.0)
    p = 0.0
    for j in range(k + 1):
        w = comb(k, j) / 2 ** k
        p += w * ((1.0 if lr <= 0 else 0.0) if j == 0 else stats.chi2.sf(lr, j))
    return min(p, 1.0)


# --- per-group estimates ---------------------------------------------------------

def modes(r_obj, engine):
    _ensure()
    return _df(ro.r['.kbstat_re_modes'](r_obj, engine))


def variance_rows_glmmtmb(r_obj):
    _ensure()
    d = _df(ro.r['.kbstat_re_vc'](r_obj))
    return [(str(r.group), str(r.term), float(r.variance)) for r in d.itertuples()]


def combined(r_obj, engine, term, unit, xf):
    """Each unit's cell values and contrasts on the link scale; see _R_SRC."""
    _ensure()
    res = ro.r['.kbstat_re_combined'](r_obj, engine, term, ro.StrVector(unit),
                                     ro.StrVector(xf))
    cells = _df(res.rx2('cells'))
    ct = res.rx2('contrasts')
    contrasts = None if ct is ro.NULL else _df(ct)
    return cells, contrasts


def forest_figure(ct, unit_cols, log_link, title):
    """One panel per contrast (and by-level): each unit's own contrast with its
    interval, the fixed (population) contrast dashed, no effect dotted."""
    import matplotlib.pyplot as plt
    panels = list(ct.groupby(['factor', 'contrast', 'by'], sort=False))
    n = len(panels)
    ncol = min(n, 3)
    nrow = int(np.ceil(n / ncol))
    n_units = ct.groupby(unit_cols).ngroups
    h = max(2.5, 0.22 * n_units + 1.2)
    fig, axes = plt.subplots(nrow, ncol, figsize=(4.2 * ncol, h * nrow), squeeze=False)
    est, lo, hi = (('ratio', 'ratio_low', 'ratio_high') if log_link
                   else ('estimate', 'CI_low', 'CI_high'))
    for ax, ((f, c, by), d) in zip(axes.flat, panels):
        d = d.sort_values(est).reset_index(drop=True)
        labels = d[unit_cols].astype(str).agg(':'.join, axis=1)
        y = np.arange(len(d))
        ax.hlines(y, d[lo], d[hi], color='0.35', lw=1.2)
        ax.plot(d[est], y, 'o', color='C0', ms=4)
        fx = np.exp(d['fixed'].iloc[0]) if log_link else d['fixed'].iloc[0]
        ax.axvline(fx, color='C3', ls='--', lw=1, label='fixed (population)')
        ax.axvline(1.0 if log_link else 0.0, color='0.5', ls=':', lw=1)
        if log_link:
            # Ratios: a log axis, so that 0.9 and 1.11 lie equally far from 1,
            # with plain tick labels (the span is usually far below a decade,
            # where matplotlib's default writes 9 x 10^-1).
            from matplotlib import ticker
            ax.set_xscale('log')
            ax.xaxis.set_major_locator(ticker.MaxNLocator(nbins=5))
            ax.xaxis.set_major_formatter(ticker.FuncFormatter(lambda v, _: f'{v:g}'))
            ax.xaxis.set_minor_locator(ticker.NullLocator())
        ax.set_yticks(y, labels, fontsize=7)
        ax.set_title(f'{c}' + (f'\n{by}' if by else ''), fontsize=9)
        ax.set_xlabel('ratio' if log_link else 'difference (link scale)', fontsize=8)
        ax.tick_params(axis='x', labelsize=7)
    for ax in list(axes.flat)[n:]:
        ax.set_visible(False)
    axes.flat[0].legend(fontsize=7, loc='best')
    fig.suptitle(title, fontsize=10)
    fig.tight_layout()
    return fig


def replication_figure(table, tests, unit, c1, c2, log_scale, title):
    """Plot B: each unit's contrast in repeat 1 (x) against repeat 2 (y), one
    panel per contrast and by-level, the identity line dotted, r with its
    significance in the title."""
    import matplotlib.pyplot as plt
    panels = list(table.groupby(['factor', 'contrast', 'by'], sort=False))
    n = len(panels)
    ncol = min(n, 3)
    nrow = int(np.ceil(n / ncol))
    fig, axes = plt.subplots(nrow, ncol, figsize=(4.2 * ncol, 4.1 * nrow), squeeze=False)
    null = 1.0 if log_scale else 0.0
    for ax, ((f, c, by), d) in zip(axes.flat, panels):
        x, y = d[c1].to_numpy(float), d[c2].to_numpy(float)
        ax.scatter(x, y, s=22, color='C1', zorder=3)
        for u, xi, yi in zip(d[unit], x, y):
            ax.annotate(str(u), (xi, yi), fontsize=6, xytext=(3, 2), textcoords='offset points')
        lo, hi = min(x.min(), y.min(), null), max(x.max(), y.max(), null)
        pad = 0.06 * (hi - lo or 1)
        lo, hi = lo - pad, hi + pad
        ax.plot([lo, hi], [lo, hi], 'k:', lw=1)
        ax.axhline(null, color='0.75', lw=0.8)
        ax.axvline(null, color='0.75', lw=0.8)
        ax.set_xlim(lo, hi)
        ax.set_ylim(lo, hi)
        ax.set_aspect('equal', adjustable='box')
        t = tests[(tests['factor'] == f) & (tests['contrast'] == c) & (tests['by'] == by)]
        head = f'{c}' + (f', {by}' if by else '')
        if len(t):
            r = t.iloc[0]
            head += f"\nr = {r['r']:.2f}, p = {r['p']:.3g} {r['significance']}"
        ax.set_title(head, fontsize=9)
        ax.set_xlabel(f'{c}, {c1.replace("=", " = ")}', fontsize=8)
        ax.set_ylabel(f'{c}, {c2.replace("=", " = ")}', fontsize=8)
        ax.tick_params(labelsize=7)
    for ax in list(axes.flat)[n:]:
        ax.set_visible(False)
    fig.suptitle(title, fontsize=10)
    fig.tight_layout()
    return fig
