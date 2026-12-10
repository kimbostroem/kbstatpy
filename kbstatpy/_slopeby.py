"""options.slope_by: a random-slope variance of its own for each group.

The usual random slope, (1 + Time | subject), gives every subject a deviation
from the population change, drawn from ONE distribution for all groups. When
an intervention makes children respond more differently from one another than
a waitlist does, that variance differs by group, and pooling it misstates the
precision of each group's change. `slope_by = 'Group'` with `slope = 'Time'`
fits

    (1 | subject) + diag(0 + Time_t1_A + Time_t1_B + ... | subject)

one random intercept, and one random deviation per subject for each later
level of Time, with a variance of its own in each group. Each dummy is 1 for a
row of that group at that level and 0 otherwise: the slope is coded as change
from the FIRST level of the slope factor (with options.baseline, the
baseline). It is the analogue for the slope of `dispersion = 'Group'` for the
residual.

The coding is a choice, and it matters: a diagonal structure on a factor is
not invariant to how the factor is coded (see _diagonal_coding_warning).
Change from the first level is the one that means something in a repeated-
measures design, and with two levels it is the only one there is.

Mixed into Kbstat; kbstat.py calls _normalize_slope_by, _apply_slope_by,
_slope_by_re_terms and _slope_by_note.
"""
import re
import warnings

import numpy as np
import pandas as pd


class SlopeByMixin:
    """The slope_by option; see the module docstring."""

    def _slope_by_active(self) -> bool:
        return bool(getattr(self, '_slope_by', None))

    def _normalize_slope_by(self):
        """Refuse what slope_by cannot mean before any data are read."""
        o = self.options
        spec = o.slope_by
        prev = getattr(self, '_slope_by', None)
        if prev and prev.get('built') and prev['spec'] == spec:
            return
        self._slope_by = None
        if spec is None or (isinstance(spec, str) and not spec.strip()):
            o.slope_by = ''
            return
        if not isinstance(spec, str):
            raise ValueError(f"options.slope_by must be the name of a factor (got {spec!r}).")
        by = spec.strip()
        slopes = [s for s in (o.slope or []) if s]
        x = list(o.x or [])
        if len(slopes) != 1:
            raise ValueError(
                f"options.slope_by = {by!r} needs exactly one random slope in "
                f"options.slope, whose variance is then estimated per level of "
                f"{by!r} (got slope = {slopes}).")
        if by not in x:
            raise ValueError(f"options.slope_by = {by!r} must be one of the factors "
                             f"in x = {x}.")
        if by == slopes[0]:
            raise ValueError(f"options.slope_by = {by!r} is the slope variable itself; "
                             f"name the group factor, e.g. slope = 'Time', slope_by = 'Group'.")
        if not o.id:
            raise ValueError("options.slope_by needs a random grouping factor (options.id).")
        if o.formula:
            raise ValueError("options.slope_by cannot be combined with options.formula: "
                             "it writes its own random part; drop the formula and set x, "
                             "id and slope instead.")
        if str(o.distribution).lower() == 'ordinal':
            raise ValueError("options.slope_by is not available for distribution = "
                             "'ordinal': ordinal::clmm has no diagonal random-effect structure.")
        if o.slope_correlated is True:
            raise ValueError(
                "options.slope_by fits the per-group slopes as uncorrelated (diagonal) "
                "terms; slope_correlated = True cannot apply. Leave it at 'auto'.")
        self._slope_by = {'spec': spec, 'by': by, 'slope': slopes[0]}

    def _apply_slope_by(self):
        """Build one 0/1 column per later slope level and group."""
        if getattr(self, '_slope_by', None) is None and self.options.slope_by:
            self._normalize_slope_by()
        if not self._slope_by_active() or self.data is None:
            return
        c = self._slope_by
        d = self.data
        s, by = c['slope'], c['by']

        def _levels(v):
            col = d[v]
            return [str(l) for l in (col.cat.categories if hasattr(col, 'cat')
                                     else pd.unique(col.dropna()))]
        s_levels, g_levels = _levels(s), _levels(by)
        if len(g_levels) < 2:
            raise ValueError(f"options.slope_by: {by!r} has only one level, so there is "
                             f"no variance per group to estimate.")
        # With options.baseline the reference is the baseline, wherever it is
        # in the level order; otherwise the first level.
        clda = getattr(self, '_clda', None) or {}
        ref = clda.get('base') if clda.get('time') == s else s_levels[0]
        later = [l for l in s_levels if l != ref]
        s_str, g_str = d[s].astype(str), d[by].astype(str)
        cols, labels, used = [], {}, set(d.columns)
        for lv in later:
            for g in g_levels:
                name = self._slope_by_name(f'{s}_{lv}_{g}', used)
                used.add(name)
                ind = ((s_str == lv) & (g_str == g)).astype(float)
                if ind.sum() == 0:
                    continue                    # no such cell: no variance to estimate
                self.data[name] = ind.to_numpy()
                cols.append(name)
                labels[name] = (lv, g)
        c.update(ref=ref, later=later, groups=g_levels, cols=cols, labels=labels,
                 built=True)

    @staticmethod
    def _slope_by_name(raw, used):
        """A syntactic R name for a dummy column, unique among the columns."""
        name = re.sub(r'[^A-Za-z0-9_.]', '_', raw)
        if not re.match(r'[A-Za-z]', name):
            name = 'x' + name
        base, k = name, 2
        while name in used:
            name, k = f'{base}_{k}', k + 1
        return name

    def _slope_by_re_terms(self, subject):
        """The random part for the first grouping factor under slope_by."""
        cols = self._slope_by['cols']
        if not cols:
            return [f'(1 | {subject})']
        if str(self.options.distribution).lower() in ('normal', 'gaussian', ''):
            # lme4 has no diag(); separate terms on numeric columns are the same
            # diagonal structure.
            return [f'(1 | {subject})'] + [f'(0 + {c} | {subject})' for c in cols]
        return [f'(1 | {subject})', f'diag(0 + {" + ".join(cols)} | {subject})']

    def _slope_by_note(self, short=False):
        c = self._slope_by
        if short:
            return f"slope variance per {c['by']}"
        return (f"random slope of {c['slope']} with a variance per level of "
                f"{c['by']} (slope_by), uncorrelated, as change from "
                f"{c['slope']} = {c.get('ref', '?')}")

    def _slope_by_summary_lines(self):
        """What the dummy terms in VARIANCE COMPONENTS stand for."""
        if not self._slope_by_active() or not self._slope_by.get('built'):
            return []
        c = self._slope_by
        lines = ['SLOPE VARIANCE PER GROUP (slope_by)',
                 '-----------------------------------',
                 f"  Each term below is one subject-level deviation in the change from "
                 f"{c['slope']} = {c['ref']},",
                 f"  with a variance of its own in each level of {c['by']}:"]
        for name, (lv, g) in c['labels'].items():
            lines.append(f"    {name:<28} {c['slope']} = {lv}, {c['by']} = {g}")
        lines += ['  Opt-in, with more parameters than one shared slope variance: compare',
                  '  the AIC with slope_by = \'\' before relying on it.', '']
        return lines

    # ---------------------------------------------------------------- warning
    def _diagonal_coding_warning(self):
        """Warn when an uncorrelated slope sits on an effects-coded factor.

        A diagonal covariance is not invariant to the coding of a factor: with
        effects coding diag(1 + Time | id) makes the random variance the same at
        every level of Time, with treatment coding it grows from the first
        level, and the fixed-effect tests follow (on one data set 1.818,
        p = .0064 against 1.764, p = .020). The correlated structure spans the
        same space under any coding and has no such dependence. In kbstatpy
        every slope variable is a factor (slope must be in x), so this applies
        to every diagonal slope, the 'auto' fallback included.
        """
        if self._slope_by_active() or self.options.formula or not self.options.slope:
            return None
        if self._effective_slope_correlated():
            return None
        how = ('fallen back to' if getattr(self, '_slope_re_autoflipped', False)
               else 'been set to')
        slopes = ', '.join(self.options.slope)
        return (f"The random slope on {slopes} has {how} an uncorrelated (diagonal) "
                f"structure. On a factor this structure depends on how the factor "
                f"is coded (kbstatpy: effects coding), and the tests change with it; "
                f"the correlated structure does not. slope_by = '<group>' fits "
                f"uncorrelated slopes coded as change from the first level, with a "
                f"variance per group.")
