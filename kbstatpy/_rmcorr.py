"""Correlation arithmetic for :meth:`Kbstat.correlate`: plain, partial and
repeated-measures (rmcorr) correlations, and the multiple-testing correction.

Every coefficient here is one construction: residualise both variables on a
design -- group intercepts (one per person, or none but the grand mean) plus
any control and conditioning variables -- and take the Pearson r of the two
residual vectors. Its test uses df = n - (number of groups) - rank(controls)
- 1. That one formula is:

* plain Pearson: one group, no controls, df = n - 2;
* partial correlation on g variables: df = n - 2 - g;
* rmcorr (Bakdash & Marusich 2017): one intercept per person, df = N - k - 1,
  the residual df of R's ``lm(y ~ Participant + x)``, whose type-III F test on
  x is the square of the t test used here.

The intercepts are removed by demeaning within each group rather than by
dummy columns. By the Frisch-Waugh-Lovell theorem the residuals are the same,
and demeaning is what keeps a within-trial level of ~9000 rows and ~70 trial
dummies cheap when it is repeated for every pair of variables.

The confidence interval is Fisher's z with se = 1/sqrt(df - 1): for plain
Pearson that is the textbook 1/sqrt(n - 3), and for rmcorr it is what the R
package computes (``psych::r.con(r, df + 2)``), so the interval matches it.
"""
import numpy as np
import pandas as pd

CORRECTIONS = ('holm', 'fdr', 'none')


def p_adjust(p, method):
    """Holm or Benjamini-Hochberg adjusted p-values; NaN stays NaN and is not
    counted in the family."""
    p = np.asarray(p, dtype=float)
    out = np.full_like(p, np.nan)
    ok = ~np.isnan(p)
    m = int(ok.sum())
    if m == 0 or method == 'none':
        out[ok] = p[ok]
        return out
    pv = p[ok]
    order = np.argsort(pv)
    ranked = pv[order]
    if method == 'holm':
        adj = np.maximum.accumulate((m - np.arange(m)) * ranked)
    elif method == 'fdr':
        adj = np.minimum.accumulate((m / np.arange(m, 0, -1)) * ranked[::-1])[::-1]
    else:
        raise ValueError(f'unknown correction {method!r}')
    adj = np.minimum(adj, 1.0)
    res = np.empty(m)
    res[order] = adj
    out[ok] = res
    return out


def _demean(a, codes, n_groups):
    """Subtract the group mean from each column of ``a`` (1-D or 2-D)."""
    a = np.asarray(a, dtype=float)
    cnt = np.bincount(codes, minlength=n_groups).astype(float)
    if a.ndim == 1:
        return a - (np.bincount(codes, weights=a, minlength=n_groups) / cnt)[codes]
    out = np.empty_like(a)
    for j in range(a.shape[1]):
        col = a[:, j]
        out[:, j] = col - (np.bincount(codes, weights=col, minlength=n_groups) / cnt)[codes]
    return out


def resid_corr(x, y, codes=None, C=None, ci_level=0.95, want_ci=True):
    """Correlation of x and y after removing group intercepts and controls C.

    ``codes`` are integer group codes (None = one group, i.e. the grand mean);
    ``C`` an n x c array of control/conditioning columns. Returns a dict with
    r, df, p, CI_low, CI_high, n and the two residual vectors.
    """
    from scipy.stats import norm, t as tdist
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    n = len(x)
    if codes is None:
        codes = np.zeros(n, dtype=int)
    codes = np.asarray(codes)
    n_groups = int(codes.max()) + 1 if n else 0
    ex, ey = _demean(x, codes, n_groups), _demean(y, codes, n_groups)
    rank_c = 0
    if C is not None and np.size(C):
        Cd = _demean(np.asarray(C, dtype=float).reshape(n, -1), codes, n_groups)
        keep = Cd.std(axis=0) > 1e-12 * (1 + np.abs(Cd).max(axis=0))
        Cd = Cd[:, keep]
        if Cd.shape[1]:
            rank_c = int(np.linalg.matrix_rank(Cd))
            beta = np.linalg.lstsq(Cd, np.column_stack([ex, ey]), rcond=None)[0]
            res = np.column_stack([ex, ey]) - Cd @ beta
            ex, ey = res[:, 0], res[:, 1]
    df = n - n_groups - rank_c - 1
    out = dict(r=np.nan, df=df, p=np.nan, CI_low=np.nan, CI_high=np.nan, n=n,
               ex=ex, ey=ey)
    sx, sy = np.sqrt((ex ** 2).sum()), np.sqrt((ey ** 2).sum())
    if n < 2 or sx <= 0 or sy <= 0:
        return out
    r = float(np.clip((ex * ey).sum() / (sx * sy), -1.0, 1.0))
    out['r'] = r
    if df <= 0:
        return out
    if abs(r) >= 1.0:
        out['p'] = 0.0
    else:
        tstat = r * np.sqrt(df / (1.0 - r * r))
        out['p'] = float(2.0 * tdist.sf(abs(tstat), df))
    if want_ci and df > 1 and abs(r) < 1.0:
        z, se = np.arctanh(r), 1.0 / np.sqrt(df - 1)
        q = norm.ppf(0.5 + ci_level / 2)
        out['CI_low'], out['CI_high'] = float(np.tanh(z - q * se)), float(np.tanh(z + q * se))
    return out


def group_codes(frame, cols):
    """Integer codes 0..k-1 of the cells defined by ``cols`` (in first-seen order)."""
    if not cols:
        return np.zeros(len(frame), dtype=int)
    return frame.groupby(list(cols), sort=False, observed=True).ngroup().to_numpy()


def control_matrix(frame, controls, rank_numeric=False):
    """The control variables as numeric columns: numbers as they are (ranked
    for Spearman), categorical ones as dummies of all but the first level."""
    parts = []
    for c in controls:
        s = frame[c]
        if (pd.api.types.is_numeric_dtype(s) and not pd.api.types.is_bool_dtype(s)):
            v = s.astype(float)
            parts.append((v.rank() if rank_numeric else v).to_numpy()[:, None])
        else:
            d = pd.get_dummies(s.astype(str), prefix=c, drop_first=True, dtype=float)
            if d.shape[1]:
                parts.append(d.to_numpy())
    if not parts:
        return np.zeros((len(frame), 0))
    return np.hstack(parts)


def aggregate(frame, cols, value_cols):
    """Mean of ``value_cols`` per cell of ``cols``; the cell columns are kept."""
    return (frame.groupby(list(cols), sort=False, observed=True)[list(value_cols)]
            .mean().reset_index())
