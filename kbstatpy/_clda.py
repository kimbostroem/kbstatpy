"""options.baseline: constrained longitudinal data analysis (cLDA).

For a randomised pre/post design -- one baseline, one or more follow-ups, two
or more groups -- the groups are equal at baseline by design, so the model
should not estimate a group difference there. cLDA (Liang & Zeger 2000; Liu et
al. 2009) fits one common baseline mean and lets the groups differ only at the
follow-ups: the mixed-model analogue of ANCOVA on the baseline, which also uses
the subjects who have only a baseline measurement.

The model is y ~ Time + Time:Group with the baseline group contrast removed.
Written that way its fixed-effect matrix is rank-deficient, which glmmTMB
refuses, so it is fitted through an equivalent coding: one factor, cLDA, with
the levels  pre, post1:GroupA, post1:GroupB, ..., post2:GroupA, ...  That
factor spans exactly the same column space, so estimates, likelihood and every
contrast are those of the constrained model. Time itself stays in the data,
so a random slope on it (options.slope) is unaffected.

Further factors in x (strata), e.g. x = 'Time, Group, Joint' with Joint
measured within subjects: the baseline is common to the groups WITHIN each
stratum level, and the groups may differ at follow-up differently in each.
The cells are then  pre:ankle, pre:hip, ..., post:A:ankle, ...  -- the model
y ~ Time*Joint + Time:Group + Time:Group:Joint, with neither a Group main
effect nor Group:Joint. The group factor is the factor besides Time that does
not vary within subjects; when that is not unique it is named,
'Time: pre; group: Group'.

Everything a reader sees is translated back to Time and Group: the Anova
rows, the post-hoc tables, the EMM grid behind the plots (where both groups
show the one baseline estimate). Mixed into Kbstat; kbstat.py calls the hooks
_normalize_baseline, _apply_clda, _clda_rhs, _clda_anova, _clda_posthoc,
_clda_compare_vars and _clda_summary_lines.
"""
import itertools
import textwrap
import warnings

import numpy as np
import pandas as pd
import rpy2.robjects as ro
from rpy2.robjects import default_converter, pandas2ri
from rpy2.robjects.conversion import localconverter

#: Name of the combined factor the constrained model is fitted with. It appears
#: in the formula in Summary.txt, so it says what it is.
CLDA_COL = 'cLDA'

# Weights of a set of contrasts over the levels of the cLDA factor: a named
# list of numeric vectors in the order of levels(emm). Kept in R so the joint
# test and the single contrasts are computed from the one emmGrid.
_R_CLDA = r'''
function(m, L, adjust, joint) {
  e <- emmeans::emmeans(m, ~ cLDA)
  ct <- emmeans::contrast(e, method = L, adjust = adjust)
  if (joint) return(as.data.frame(emmeans::test(ct, joint = TRUE)))
  as.data.frame(summary(ct, infer = c(TRUE, TRUE), adjust = adjust))
}
'''


def _to_pd(r_df):
    with localconverter(default_converter + pandas2ri.converter):
        return ro.conversion.rpy2py(r_df)


class CldaMixin:
    """The cLDA option; see the module docstring."""

    # ------------------------------------------------------------------ options
    def _clda_active(self) -> bool:
        return bool(getattr(self, '_clda', None))

    def _normalize_baseline(self):
        """Parse options.baseline into (time factor, baseline level, group factor).

        Accepts 'Time: pre' or just 'pre'. The bare level is looked up in the
        data later (_apply_clda), since only the data say which factor has it.
        Everything that can be refused without data is refused here, before
        anything is read or fitted.
        """
        o = self.options
        spec = o.baseline
        # run() and fit() both normalise; keep what _apply_clda resolved.
        prev = getattr(self, '_clda', None)
        if prev and prev.get('built') and prev['spec'] == spec:
            return
        self._clda = None
        if spec is None or (isinstance(spec, str) and not spec.strip()):
            o.baseline = ''
            return
        if not isinstance(spec, str):
            raise ValueError(f"options.baseline must be a string such as 'Time: pre' "
                             f"(got {spec!r}).")
        parts = [p.strip() for p in spec.split(';')]
        named_group = ''
        for extra in parts[1:]:
            key, sep, val = extra.partition(':')
            if not (sep and key.strip().lower() == 'group' and val.strip()):
                raise ValueError(
                    f"options.baseline = {spec!r}: after ';' only 'group: <factor>' "
                    f"is understood, e.g. 'Time: pre; group: Group'.")
            named_group = val.strip()
        factor, sep, level = parts[0].partition(':')
        factor, level = (factor.strip(), level.strip()) if sep else ('', factor.strip())
        if not level:
            raise ValueError(f"options.baseline = {spec!r} names no level; write it as "
                             f"'Time: pre' or just 'pre'.")
        x = list(o.x or [])
        if len(x) < 2:
            raise ValueError(
                f"options.baseline (cLDA) needs at least two factors in x, the time "
                f"factor and the group factor, e.g. x = 'Time, Group' (got x = {x}). "
                f"Numeric variables go in options.covariate.")
        if factor and factor not in x:
            raise ValueError(f"options.baseline = {spec!r}: {factor!r} is not one of "
                             f"the factors in x = {x}.")
        if named_group and named_group not in x:
            raise ValueError(f"options.baseline = {spec!r}: the group factor "
                             f"{named_group!r} is not one of the factors in x = {x}.")
        if named_group and named_group == factor:
            raise ValueError(f"options.baseline = {spec!r}: the group factor cannot be "
                             f"the time factor {factor!r}.")
        clash = {
            'formula': "cLDA writes its own fixed effects; drop options.formula and "
                       "set x, id and slope instead",
            'curve': "cLDA is not available for curves",
            'profile_across': "profile_across compares group profiles over all time "
                              "points, baseline included, which cLDA constrains to be equal",
            'ordered': "a trend over the time levels is not defined on the cLDA coding",
        }
        for name, why in clash.items():
            val = getattr(o, name, '')
            if val not in (None, '', [], False):
                raise ValueError(f"options.baseline cannot be combined with "
                                 f"options.{name}: {why}.")
        if o.model_comparison:
            raise ValueError("options.baseline cannot be combined with "
                             "options.model_comparison: the compared ladder of "
                             "interaction structures does not include the constrained model.")
        ia = o.interaction
        if not (isinstance(ia, str) and ia in ('auto', 'all', '')) and ia not in ([], None):
            warnings.warn(
                f"options.interaction = {ia!r} is ignored with options.baseline: the "
                "cLDA model is y ~ Time + Time:Group (times any further factor) "
                "with a common baseline.",
                stacklevel=3)
        self._clda = {'spec': spec, 'factor': factor, 'level': level,
                      'named_group': named_group}

    # --------------------------------------------------------------------- data
    def _apply_clda(self):
        """Resolve the baseline against the data and build the cLDA factor.

        Runs after the categorical cast and the row filters, so the levels are
        the analysed ones in their final order.
        """
        # A worker of run() for one y or one split level gets the options
        # already normalised, but not this parse, which it would otherwise do
        # only in fit() -- after this, leaving the formula without its column.
        if getattr(self, '_clda', None) is None and self.options.baseline:
            self._normalize_baseline()
        if not self._clda_active() or self.data is None:
            return
        c = self._clda
        x = list(self.options.x)
        d = self.data
        if CLDA_COL in d.columns and not c.get('built'):
            raise ValueError(f"The data already have a column {CLDA_COL!r}, which "
                             f"options.baseline needs for the constrained factor; "
                             f"rename it.")

        def _levels(v):
            col = d[v]
            return [str(l) for l in (col.cat.categories if hasattr(col, 'cat')
                                     else pd.unique(col.dropna()))]
        if c['factor']:
            time = c['factor']
            if c['level'] not in _levels(time):
                raise ValueError(
                    f"options.baseline = {c['spec']!r}: {time!r} has no level "
                    f"{c['level']!r} in the analysed data (levels: {_levels(time)}).")
        else:
            having = [v for v in x if c['level'] in _levels(v)]
            if not having:
                raise ValueError(
                    f"options.baseline = {c['spec']!r}: no factor in x has the level "
                    f"{c['level']!r} (levels: "
                    + '; '.join(f'{v}: {_levels(v)}' for v in x) + ').')
            if len(having) > 1:
                raise ValueError(
                    f"options.baseline = {c['spec']!r}: the level {c['level']!r} occurs "
                    f"in both {having[0]!r} and {having[1]!r}, so the baseline factor is "
                    f"ambiguous. Write it as '{having[0]}: {c['level']}' (or "
                    f"'{having[1]}: {c['level']}').")
            time = having[0]
        base = c['level']
        groups = self._id_groups() if hasattr(self, '_id_groups') else []
        subj = groups[0] if groups and groups[0] in d.columns else None
        group = self._clda_resolve_group(time, x, subj)
        strata = [v for v in x if v not in (time, group)]
        t_levels = _levels(time)
        g_levels = _levels(group)
        s_levels = [_levels(v) for v in strata]
        w_combos = list(itertools.product(*s_levels))
        follow = [t for t in t_levels if t != base]
        if not follow:
            raise ValueError(f"options.baseline: {time!r} has no level besides the "
                             f"baseline {base!r}, so there is no follow-up to compare.")
        if len(g_levels) < 2:
            raise ValueError(f"options.baseline: the group factor {group!r} has only "
                             f"one level; cLDA compares two or more groups.")
        t_str = d[time].astype(str)
        g_str = d[group].astype(str)
        w_str = None
        for v in strata:
            w_str = d[v].astype(str) if w_str is None else w_str + ':' + d[v].astype(str)

        def _lab(t, g, w):
            core = t if t == base else f'{t}:{g}'
            return core + ''.join(f':{lv}' for lv in w)
        label = np.where(t_str == base, base, t_str + ':' + g_str)
        if w_str is not None:
            label = pd.Series(label, index=d.index) + ':' + w_str
            label = label.to_numpy()
        cells = ([_lab(base, None, w) for w in w_combos]
                 + [_lab(t, g, w) for t in follow for g in g_levels for w in w_combos])
        present = set(label)
        empty = [cl for cl in cells if cl not in present]
        if empty:
            warnings.warn(f"options.baseline: no observations for {empty}; those "
                          f"cells are left out of the cLDA model.", stacklevel=3)
        cells = [cl for cl in cells if cl in present]
        self.data[CLDA_COL] = pd.Categorical(label, categories=cells)
        # The cLDA cell of each (time, group, stratum), for translating back;
        # every group maps to the one baseline cell of its stratum.
        cell_of = {}
        for t in t_levels:
            for g in g_levels:
                for w in w_combos:
                    lab = _lab(t, g, w)
                    if lab in present:
                        cell_of[(t, g, w)] = lab
        # Subjects measured only at baseline: they enter the baseline mean (and
        # the random part), which is the point of fitting them at all.
        base_only = None
        if subj is not None:
            nonbase = d.loc[t_str != base, subj].astype(str).unique()
            allsub = d[subj].astype(str).unique()
            base_only = int(len(set(allsub) - set(nonbase)))
        c.update(time=time, group=group, base=base, follow=follow,
                 t_levels=t_levels, g_levels=g_levels, strata=strata,
                 s_levels=s_levels, w_combos=w_combos, cells=cells,
                 cell_of=cell_of, subject=subj, base_only=base_only, built=True)

    def _clda_resolve_group(self, time, x, subj):
        """The randomised factor: named, the only other one, or inferred.

        With more than two factors the group is the one that never varies
        within a subject -- randomisation assigns a subject to one group, while
        a stratum such as a joint or a task is measured within subjects. A
        second between-subject factor (sex, site) makes that ambiguous, and so
        does the absence of a subject id; then it must be named.
        """
        c = self._clda
        others = [v for v in x if v != time]
        if c.get('named_group'):
            return c['named_group']
        if len(others) == 1:
            return others[0]
        hint = (f"Name it: options.baseline = '{time}: {c['level']}; group: "
                f"<factor>'.")
        if subj is None:
            raise ValueError(f"options.baseline: with the factors {others} besides "
                             f"{time!r}, the group factor is the one that does not vary "
                             f"within subjects, which needs options.id. {hint}")
        d = self.data
        between = [v for v in others
                   if (d.groupby(d[subj].astype(str), observed=True)[v]
                       .nunique(dropna=True) <= 1).all()]
        if len(between) != 1:
            which = ('none of them is' if not between
                     else f"{' and '.join(map(repr, between))} all are")
            raise ValueError(f"options.baseline: of {others}, {which} constant within "
                             f"{subj!r}, so the group factor is ambiguous. {hint}")
        return between[0]

    def _clda_rhs(self):
        """Fixed part of the formula: the cLDA factor plus covariates."""
        covs = ' + '.join(self.options.covariate)
        return f'{CLDA_COL} + {covs}' if covs else CLDA_COL

    # ---------------------------------------------------------------- contrasts
    def _clda_weights(self, pairs):
        """Named weight vectors for `pairs` = [(label, {cell: weight})]."""
        cells = self._clda_r_levels
        out = {}
        for name, w in pairs:
            out[name] = ro.FloatVector([float(w.get(cl, 0.0)) for cl in cells])
        return ro.ListVector(out)

    def _clda_run(self, pairs, adjust='none', joint=False):
        r_obj = getattr(self.model, 'r_model', getattr(self.model, 'model_obj', None))
        fn = ro.r(_R_CLDA)
        return _to_pd(fn(r_obj, self._clda_weights(pairs), adjust, joint))

    def _clda_prepare(self):
        """Levels of the cLDA factor as the fitted model has them."""
        r_obj = getattr(self.model, 'r_model', getattr(self.model, 'model_obj', None))
        lv = ro.r('function(m) levels(emmeans::emmeans(m, ~ cLDA))[[1]]')(r_obj)
        self._clda_r_levels = [str(v) for v in lv]

    def _clda_group_pairs(self, t, w=()):
        """Pairwise group contrasts at follow-up t in stratum w."""
        c = self._clda
        gs = [g for g in c['g_levels'] if (t, g, w) in c['cell_of']]
        return [(f'{a} - {b}', {c['cell_of'][(t, a, w)]: 1.0, c['cell_of'][(t, b, w)]: -1.0})
                for a, b in itertools.combinations(gs, 2)]

    def _clda_time_pairs(self, g, w=()):
        """Pairwise time contrasts within group g in stratum w, the baseline shared."""
        c = self._clda
        ts = [t for t in c['t_levels'] if (t, g, w) in c['cell_of']]
        return [(f'{a} - {b}', {c['cell_of'][(a, g, w)]: 1.0, c['cell_of'][(b, g, w)]: -1.0})
                for a, b in itertools.combinations(ts, 2)]

    # -------------------------------------------------------------------- anova
    def _clda_strata_contrasts(self, subset):
        """Contrasts over the stratum cells for the factors in `subset`.

        Each is a weight per stratum combination w: for a factor in the subset
        level j against its first level (+1, -1), for a factor outside it the
        average over its levels. The empty subset is the plain average. Any
        full-rank set of contrasts gives the same joint test; these keep the
        labels readable.
        """
        c = self._clda
        S, L = c['strata'], c['s_levels']
        out = []
        for js in itertools.product(*[range(1, len(L[i])) for i in subset]):
            jmap = dict(zip(subset, js))
            cw = {}
            for w in c['w_combos']:
                val = 1.0
                for i, lv in enumerate(w):
                    if i in jmap:
                        k = L[i].index(lv)
                        val *= 1.0 if k == jmap[i] else (-1.0 if k == 0 else 0.0)
                    else:
                        val /= len(L[i])
                if val:
                    cw[w] = val
            label = ', '.join(f'{S[i]} {L[i][j]} - {L[i][0]}' for i, j in jmap.items())
            out.append((label, cw))
        return out

    def _clda_anova(self, method):
        """Wald tests of the cLDA hypotheses, in the shape of anova()'s table.

        Time      : no change from the common baseline at any follow-up, the
                    follow-up means averaged over the groups with equal weight
                    (df = number of follow-ups).
        Time:Group: no group difference at any follow-up (df = (G - 1) x
                    follow-ups) -- the treatment effect, the ANCOVA question.
        With strata, each is averaged over them, and is joined by its
        interaction with every set of strata (Time:Joint, Time:Group:Joint),
        and by the strata's own terms (Joint), averaged over time and group.
        There is no Group term nor Group:stratum: the groups are not compared
        at baseline, so they have no difference that does not involve time.
        """
        c = self._clda
        self._clda_prepare()
        cell_of, base, gl = c['cell_of'], c['base'], c['g_levels']
        nT = len(c['t_levels'])

        def _add(w, cell, v):
            w[cell] = w.get(cell, 0.0) + v

        def _sfx(lab):
            return f' ({lab})' if lab else ''
        subsets = [list(sub) for k in range(len(c['strata']) + 1)
                   for sub in itertools.combinations(range(len(c['strata'])), k)]

        def _name(*parts):
            return ':'.join(parts)
        terms = []
        for sub in subsets:                       # stratum main effects
            if not sub:
                continue
            pairs = []
            for lab, cw in self._clda_strata_contrasts(sub):
                if any((base, gl[0], wc) not in cell_of for wc in cw):
                    continue
                w = {}
                for wc, v in cw.items():
                    _add(w, cell_of[(base, gl[0], wc)], v / nT)
                    for t in c['follow']:
                        gs = [g for g in gl if (t, g, wc) in cell_of]
                        for g in gs:
                            _add(w, cell_of[(t, g, wc)], v / nT / len(gs))
                pairs.append((lab, w))
            terms.append((_name(*[c['strata'][i] for i in sub]), pairs))
        time_terms = []
        for sub in subsets:                       # Time and Time:strata
            pairs = []
            for t in c['follow']:
                for lab, cw in self._clda_strata_contrasts(sub):
                    if any((base, gl[0], wc) not in cell_of for wc in cw):
                        continue
                    w = {}
                    for wc, v in cw.items():
                        gs = [g for g in gl if (t, g, wc) in cell_of]
                        for g in gs:
                            _add(w, cell_of[(t, g, wc)], v / len(gs))
                        _add(w, cell_of[(base, gl[0], wc)], -v)
                    pairs.append((f'{t} - {base}' + _sfx(lab), w))
            time_terms.append((_name(c['time'], *[c['strata'][i] for i in sub]), pairs))
        group_terms = []
        for sub in subsets:                       # Time:Group and Time:Group:strata
            pairs = []
            for t in c['follow']:
                for g in gl[1:]:
                    for lab, cw in self._clda_strata_contrasts(sub):
                        if any((t, g, wc) not in cell_of or (t, gl[0], wc) not in cell_of
                               for wc in cw):
                            continue
                        w = {}
                        for wc, v in cw.items():
                            _add(w, cell_of[(t, g, wc)], v)
                            _add(w, cell_of[(t, gl[0], wc)], -v)
                        pairs.append((f'{t}: {g} - {gl[0]}' + _sfx(lab), w))
            group_terms.append((_name(c['time'], c['group'],
                                      *[c['strata'][i] for i in sub]), pairs))
        rows = []
        for term, pairs in [time_terms[0]] + terms + time_terms[1:] + group_terms:
            if not pairs:
                continue
            jt = self._clda_run(pairs, joint=True)
            r = jt.iloc[0]
            rows.append({'Term': term, 'DF1': float(r['df1']), 'DF2': float(r['df2']),
                         'F': float(r['F.ratio']), 'p': float(r['p.value'])})
        out = pd.DataFrame(rows)
        # As joint_tests reports it for an asymptotic test: the Wald chi-square.
        if len(out) and np.isinf(out['DF2']).all():
            out.insert(out.columns.get_loc('F') + 1, 'Chisq', out['F'] * out['DF1'])
        return out

    # ------------------------------------------------------------------ posthoc
    def _clda_compare_vars(self):
        """posthoc_compare in cLDA mode: entries 'Group | Time', 'Time | Group'
        (with strata, 'Group | Time * Joint' and 'Time | Group * Joint').

        'auto' gives both, the group contrast first since it is the result the
        design exists for. A factor named on its own means its cLDA entry.
        """
        c = self._clda
        x = list(self.options.x)
        time = c.get('time') or c['factor'] or x[0]
        group = c.get('group') or c.get('named_group') or next(v for v in x if v != time)
        strata = c.get('strata', [v for v in x if v not in (time, group)])
        entries = {group: f"{group} | {' * '.join([time] + strata)}",
                   time: f"{time} | {' * '.join([group] + strata)}"}
        spec = str(self.options.posthoc_compare or '').strip()
        low = spec.lower()
        if low in ('', 'none'):
            return []
        if low == 'auto':
            return [entries[group], entries[time]]
        out = []
        for part in (p.strip() for p in spec.split(',') if p.strip()):
            var = part.partition('|')[0].strip()
            if var in strata:
                raise ValueError(f"options.posthoc_compare entry {part!r}: with "
                                 f"options.baseline the strata {strata} are not compared "
                                 f"themselves; the comparisons are of {group!r} or "
                                 f"{time!r}, within each {var!r} level.")
            if var not in entries:
                raise ValueError(f"options.posthoc_compare entry {part!r}: with "
                                 f"options.baseline the comparisons are of "
                                 f"{group!r} or {time!r}.")
            out.append(entries[var])
        return list(dict.fromkeys(out))

    def _clda_emm_grid(self):
        """EMMs on the response scale as a Time x Group grid; the baseline row
        repeated for every group, since it is one estimate shared by all."""
        c = self._clda
        r_obj = getattr(self.model, 'r_model', getattr(self.model, 'model_obj', None))
        ro.globalenv['kbstat_clda_model'] = r_obj
        emm = _to_pd(ro.r(f'as.data.frame(emmeans::emmeans(kbstat_clda_model, ~ cLDA, '
                          f'{self._resp_emm_arg()}))'))
        return self._clda_expand(emm), emm

    def _clda_expand(self, df):
        """Rows by cLDA cell -> rows by the factors of x, in front, the cLDA
        column dropped; a baseline row is repeated for every group."""
        c = self._clda
        cell = df[CLDA_COL].astype(str)
        parts = []
        for (t, g, w), lab in c['cell_of'].items():
            sub = df[cell == lab].drop(columns=[CLDA_COL]).copy()
            for v, lv in reversed(list(zip(c['strata'], w))):
                sub.insert(0, v, lv)
            sub.insert(0, c['group'], g)
            sub.insert(0, c['time'], t)
            parts.append(sub)
        if not parts:
            return df
        out = pd.concat(parts, ignore_index=True)
        x = [v for v in self.options.x if v in out.columns]
        return out[x + [col for col in out.columns if col not in x]]

    def _clda_posthoc(self):
        """Fill the post-hoc attributes posthoc() would, from cLDA contrasts."""
        c = self._clda
        self._clda_prepare()
        adj = self.options.posthoc_correction
        self.contrasts_by_var, self.posthoc_by_var = {}, {}
        self._posthoc_family_info, self._emm_grid_by_entry = {}, {}
        grid, emm_cells = self._clda_emm_grid()
        self._emm_df_full = grid
        self._emm_df = grid
        self._clda_emm_cells = emm_cells
        for entry in self._clda_compare_vars():
            var = entry.partition('|')[0].strip()
            if var == c['group']:
                by = [c['time']] + c['strata']
                cells = [((t,) + w, self._clda_group_pairs(t, w))
                         for t in c['follow'] for w in c['w_combos']]
            else:
                by = [c['group']] + c['strata']
                cells = [((g,) + w, self._clda_time_pairs(g, w))
                         for g in c['g_levels'] for w in c['w_combos']]
            adj_parts, raw_parts = [], []
            for lvl, pairs in cells:
                if not pairs:
                    continue
                ca = self._clda_run(pairs, adjust=adj)
                cr = self._clda_run(pairs, adjust='none')
                for dfc in (ca, cr):
                    dfc['contrast'] = [p[0] for p in pairs]
                    for col, val in zip(by, lvl):
                        dfc[col] = val
                adj_parts.append(ca)
                raw_parts.append(cr)
            if not adj_parts:
                continue
            ct_adj = pd.concat(adj_parts, ignore_index=True)
            ct_raw = pd.concat(raw_parts, ignore_index=True)
            ct_adj = self._apply_posthoc_family(entry, ct_adj, ct_raw,
                                                [len(a) for a in adj_parts])
            self.contrasts_by_var[entry] = ct_adj
            self.posthoc_by_var[entry] = self._build_posthoc_table(
                var, by, grid, ct_adj, ct_raw)
        entries = self._clda_compare_vars()
        primary = entries[0] if entries else None
        self.contrasts_table = self.contrasts_by_var.get(primary)
        self.posthoc_table = self.posthoc_by_var.get(primary)
        self.statistics_table = self._build_statistics_table(list(self.options.x))
        return self.posthoc_table

    # ------------------------------------------------------------------ summary
    def _clda_structure_label(self):
        c = self._clda
        within = (f" within each {' x '.join(c['strata'])} level"
                  if c.get('strata') else '')
        return (f"constrained baseline (cLDA): one {c['time']} = {c['base']} mean "
                f"for all {c['group']} levels{within}, {c['group']} differences only "
                f"at follow-up")

    def _clda_summary_lines(self):
        """The CONSTRAINED BASELINE section of Summary.txt."""
        if not self._clda_active() or not self._clda.get('built'):
            return []
        c = self._clda
        head = 'CONSTRAINED BASELINE (cLDA)'
        lines = [head, '-' * len(head),
                 f"  Baseline               : {c['time']} = {c['base']}  "
                 f"(options.baseline = {c['spec']!r})",
                 f"  Group factor           : {c['group']} ({', '.join(c['g_levels'])})",
                 *([f"  Strata                 : "
                    + '; '.join(f"{v} ({', '.join(L)})"
                                for v, L in zip(c['strata'], c['s_levels']))
                    + ", a common baseline within each"] if c['strata'] else []),
                 f"  Follow-up levels       : {', '.join(c['follow'])}",
                 f"  {CLDA_COL + ' levels':<22} : {' | '.join(c['cells'])}"]
        if c.get('base_only') is not None:
            lines.append(f"  Baseline only          : {c['base_only']} "
                         f"{c['subject']} level(s), used for the baseline mean")
        txt = (f"The model is {self.options.y} ~ {c['time']} + {c['time']}:{c['group']} "
               f"without a {c['group']} difference at {c['time']} = {c['base']}: all "
               f"groups share one baseline mean, as randomisation makes them equal "
               f"there in the population. It is fitted as {self.options.y} ~ "
               f"{CLDA_COL}, which spans the same model (its FIXED EFFECTS {CLDA_COL}1, "
               f"{CLDA_COL}2, ... are the levels above, effects-coded). In the ANOVA, {c['time']} "
               f"tests change from the common baseline (averaged over the groups) and "
               f"{c['time']}:{c['group']} tests the group differences at the "
               f"follow-ups, the treatment effect adjusted for baseline as in an "
               f"ANCOVA. The post-hoc tables give each group contrast at each "
               f"follow-up and each group's change from the shared baseline. See "
               f"STATISTICAL_NOTES.md for when this is the right model.")
        if c['strata']:
            st = ' x '.join(c['strata'])
            txt += (f" With the strata {st}, the baseline is common to the groups within "
                    f"each {st} level, and the group differences at follow-up may "
                    f"differ between them: the model is crossed with {st}, without a "
                    f"{c['group']} or {c['group']}:{st} term. The ANOVA adds {st} "
                    f"(averaged over time and group), {c['time']}:{st} and "
                    f"{c['time']}:{c['group']}:{st}, and the post-hoc tables are "
                    f"given within each {st} level.")
        lines += textwrap.wrap(txt, 70, initial_indent='  ', subsequent_indent='  ')
        return lines + ['']

    def _clda_posthoc_summary_lines(self):
        """Both post-hoc tables, since in cLDA neither is secondary."""
        from .kbstat import _bounded_p_table
        c = self._clda
        out = []
        within = f" and {' x '.join(c['strata'])}" if c['strata'] else ''
        titles = {c['group']: f"{c['group']} difference at each follow-up{within} "
                              f"({c['time']} = {c['base']} is shared, so not compared)",
                  c['time']: f"Change across {c['time']} within each {c['group']}{within} "
                             f"(from the common baseline)"}
        for entry, ph in self.posthoc_by_var.items():
            var = entry.partition('|')[0].strip()
            out += [f'  {titles.get(var, entry)}  [posthoc_compare: {entry}]']
            out += self._posthoc_family_lines(self._posthoc_family_info.get(entry))
            out += [self._disp_cols(_bounded_p_table(ph)).to_string(index=False), '']
        return out
