# Statistical Notes

## Table of contents

- [Why linear mixed models — and why GLM?](#why-linear-mixed-models-and-why-glm)
- [Equivalence to classical tests](#equivalence-to-classical-tests)
  - [Intercept-only models: the mean and the ICC](#intercept-only-models-the-mean-and-the-icc)
  - [Independent-samples t-test (Demo 1)](#independent-samples-t-test-demo-1)
  - [Paired t-test (Demo 2)](#paired-t-test-demo-2)
  - [Two-way ANOVA (Demo 3)](#two-way-anova-demo-3)
  - [Repeated-measures ANOVA (Demo 4)](#repeated-measures-anova-demo-4)
  - [Pearson and partial correlation (Demo 5)](#pearson-and-partial-correlation-demo-5)
  - [Repeated-measures correlation](#repeated-measures-correlation)
- [Transcending classical tests](#transcending-classical-tests)
  - [Random slopes — subject-specific trajectories (Demo 6)](#random-slopes-subject-specific-trajectories-demo-6)
  - [Log-transform LMM vs. gamma GLMM (Demos 7 and 8)](#log-transform-lmm-vs-gamma-glmm-demos-7-and-8)
  - [Partial interactions (Demo 9)](#partial-interactions-demo-9)
  - [Outlier removal, unbalanced designs and data loss (Demo 10)](#outlier-removal-unbalanced-designs-and-data-loss-demo-10)
  - [Binomial GLMM — binary outcomes (Demo 11)](#binomial-glmm-binary-outcomes-demo-11)
- [Analytical extensions](#analytical-extensions)
  - [Multiple dependent variables (Demo 12)](#multiple-dependent-variables-demo-12)
  - [Family-wise correction across dependent variables (Demo 13)](#family-wise-correction-across-dependent-variables-demo-13)
  - [Correction across split levels](#correction-across-split-levels)
  - [Multicollinearity diagnostics — VIF (Demo 14)](#multicollinearity-diagnostics-vif-demo-14)
  - [Comparing any factor, per cell (Demo 15)](#comparing-any-factor-per-cell-demo-15)
  - [Level-wise profile analysis (Demo 16)](#level-wise-profile-analysis-demo-16)
  - [Per-group dispersion: `dispformula` (Demo 17)](#per-group-dispersion-dispformula-demo-17)
  - [Rates: counts over unequal exposures (`offset`)](#rates-counts-over-unequal-exposures-offset)
  - [Curves: SPM1D (Demo 21)](#curves-spm1d-demo-21)
  - [Overdispersed counts: negative binomial](#overdispersed-counts-negative-binomial)
  - [Successes out of n: `binomial_n` and beta-binomial (Demo 23)](#successes-out-of-n-binomial_n-and-beta-binomial-demo-23)
  - [Ordered categories: the ordinal model (Demo 24)](#ordered-categories-the-ordinal-model-demo-24)
  - [Randomised pre/post designs: constrained baseline (cLDA) or Time × Group interaction (Demo 27)](#randomised-prepost-designs-constrained-baseline-clda-or-time--group-interaction-demo-27)
  - [Random effects: variance components, tests and per-group estimates (Demo 26)](#random-effects-variance-components-tests-and-per-group-estimates)
  - [Model structure, and why kbstatpy will not pick one for you](#model-structure-and-why-kbstatpy-will-not-pick-one-for-you)
    - [Describing the structure instead of listing the terms](#describing-the-structure-instead-of-listing-the-terms)
  - [Contrast coding: effects coding (`contr.sum`)](#contrast-coding-effects-coding-contrsum)
  - [Sums of squares: Type III](#sums-of-squares-type-iii)
  - [Degrees of freedom: Kenward-Roger and Satterthwaite](#degrees-of-freedom-kenward-roger-and-satterthwaite)
    - [Effect-size labels](#effect-size-labels)
  - [Post-hoc comparisons: `emmeans`](#post-hoc-comparisons-emmeans)
    - [What counts as a family (`posthoc_family`)](#what-counts-as-a-family-posthoc_family)
    - [Effect size and CI of the difference](#effect-size-and-ci-of-the-difference)
    - [Confidence intervals of the ANOVA effects](#confidence-intervals-of-the-anova-effects)
  - [Why estimated marginal means?](#why-estimated-marginal-means)
  - [VIF and multicollinearity](#vif-and-multicollinearity)
  - [Polynomial covariates: centring and lower-order terms](#polynomial-covariates-centring-and-lower-order-terms)
  - [Trend components of an ordered factor](#trend-components-of-an-ordered-factor)
- [Technical aspects](#technical-aspects)
  - [Long vs. wide data format](#long-vs-wide-data-format)
  - [Wilkinson notation for model formulae](#wilkinson-notation-for-model-formulae)
    - [Crossed and nested grouping factors](#crossed-and-nested-grouping-factors)
    - [Several trials per condition: pseudo-replication](#several-trials-per-condition-pseudo-replication)
  - [Data filtering: `constraints`](#data-filtering-constraints)
  - [Variable display labels: `rename`](#variable-display-labels-rename)
  - [Data plots: violin or bar plot](#data-plots-violin-or-bar-plot)
  - [Diagnostic plots](#diagnostic-plots)
  - [Back-transformation of EMM and CI](#back-transformation-of-emm-and-ci)
  - [Random slopes in GLMMs](#random-slopes-in-glmms)

---

## Why linear mixed models — and why GLM?

The classical statistical toolkit — t-tests, one-way ANOVA, repeated-measures ANOVA — was designed for narrow, idealised conditions: a flat, non-nested fixed-effects structure, perfectly balanced cell sizes, independent observations, and normally distributed response outcomes within each group. Real experimental data routinely violate several of these conditions at once, motivating two successive generalisations.

**From classical tests to linear models (LM / LMM).** A t-test or ANOVA decomposes each observation into a group mean and a residual:

```
y_ij = μ_i + ε_ij,    ε_ij ~ Normal(0, σ²)
```

Because `μ_i` is a fixed constant, this is equivalent to saying that the response outcomes within each group are normally distributed: `y_ij ~ Normal(μ_i, σ²)`. Both phrasings describe the same assumption — you will encounter both in textbooks. The "residuals" framing is more useful in practice because it is what can actually be checked after fitting.

A linear model (`lm`) and its mixed-model extension (`lmer`) make the same distributional assumption, but remove several structural constraints of the classical tests:

- **Unbalanced data** — maximum-likelihood estimation operates on individual observations, not cell means, so unequal cell sizes do not invalidate the analysis the way they do for classical ANOVA. Missing data and dropout are handled correctly *provided they are missing at random* (MAR); data missing for reasons related to the unobserved outcome (MNAR) bias the estimates regardless of how the model is fit.
- **Multiple predictors and interactions** — fixed effects, partial interactions, and numeric covariates are all accommodated in the same formula.
- **Repeated measures and nested data** — the "mixed" in LMM refers to the combination of *fixed effects* (the population-level factor effects of scientific interest, shared across all observations) and *random effects* (individual-level deviations, e.g. each subject's personal baseline or slope). Random effects account for the correlation structure within subjects or clusters, giving correct standard errors without requiring compound symmetry.

**From LMM to GLMM — the generalisation step.** The specific contribution of the *generalised* linear model is the ability to replace the fixed gaussian assumption with an explicit choice of response distribution and link function:

```
y_i ~ p(μ_i, φ)           [response distribution from the exponential family]
g(μ_i) = x_i β + z_i b   [linear predictor (fixed + random) linked to the mean via g]
```

The response distribution `p` can be gaussian (recovering the LMM case), gamma (positive right-skewed outcomes), binomial (binary or proportion outcomes), Poisson (counts), or others. The link function `g` maps the linear predictor — which ranges over all real numbers — to the natural scale of the mean (e.g. the log link constrains the mean to be positive for a gamma model; the logit link maps the predictor to a probability between 0 and 1 for a binomial model). When `p` is gaussian and `g` is the identity, GLMM reduces exactly to LMM.

Binary and other discrete outcomes deserve special mention. A binary dependent variable has a mean that is a probability, bounded strictly between 0 and 1 — something a gaussian model cannot respect. Classical t-tests and ANOVA have no principled solution for this case, whereas a binomial GLMM with logit link handles it directly and correctly (see [Demo 11](#binomial-glmm-binary-outcomes-demo-11) for the full argument).

**Why the choice of distribution matters.** Real data routinely violate the normality assumption. Reaction times and many physical measurements are strictly positive and right-skewed. Proportions are bounded between 0 and 1. Count data are discrete and cannot be negative. Fitting a gaussian model to such outcomes produces biased estimates, incorrect standard errors, and meaningless predictions (e.g. negative reaction times). The principled solution is to choose a distribution that matches the data-generating process — which is exactly what GLMM allows and what classical tests and plain LMMs cannot do.

When the classical assumptions *are* met, the full GLMM reduces to its classical equivalent and gives the same answer. The sections below document this equivalence and then demonstrate where the generalisation becomes necessary.

---

## Equivalence to classical tests

kbstatpy fits all models through the LMM/GLMM framework, but for simple designs the results reduce exactly (or nearly exactly) to their classical counterparts.

### Intercept-only models: the mean and the ICC

Demo 0 shows both models side by side on the two baseline days of `sleepstudy`.

The simplest model has no predictor at all: `y ~ 1`, i.e. y = β₀ + ε. Its only coefficient is the mean, and testing β₀ against a value μ₀ (`options.test_value`, default 0) is the **one-sample t-test**: same t, same df = n − 1, same p. Against 0 it is also the test of a column of differences, which is what a paired t-test computes internally.

With several values per unit, `y ~ 1 + (1 | id)` adds a random intercept, y = β₀ + u_id + ε. The test of β₀ then counts the units, not the rows, as the replicates; on balanced data it equals the one-sample t-test on the per-unit means, with df = (number of units) − 1. Treating the rows as independent instead would overstate the df and understate the p-value, which is the pseudo-replication the random intercept exists to prevent.

The same model splits the variance of y into the part between units (σ²_id) and the part within them (σ²_ε). Their ratio is the **intraclass correlation**, ICC = σ²_id / (σ²_id + σ²_ε), the share of the variance that lies between units. With persons as units and repeated measurements of the same quantity, it is the reliability of a single measurement, ICC(1,1) in the Shrout and Fleiss scheme (one-way random effects, single measure; Koo and Li 2016). kbstatpy reports the variance components of every normal mixed model in `Summary.txt`, and the ICC wherever the random part has intercepts only. In a model with fixed effects the ICC is labelled *adjusted*: it is computed from the variance the fixed effects leave unexplained, so it answers a different question from the intercept-only ICC and is typically larger. With random slopes no ICC is given, since a unit's share of the variance then depends on the value of the slope variable.

The other Shrout and Fleiss forms follow from where the rater (or occasion) goes in the model, with each subject measured by every rater:

| Model | ICC (subject) | Shrout & Fleiss | A rater's constant offset |
|---|---|---|---|
| <code>y ~ 1 + (1&#124;subject)</code> | σ²_subject / (σ²_subject + σ²_ε) | ICC(1,1), one-way | counts as error, inside σ²_ε |
| <code>y ~ 1 + (1&#124;subject) + (1&#124;rater)</code> | σ²_subject / (σ²_subject + σ²_rater + σ²_ε) | ICC(2,1), agreement | counts as error, as σ²_rater |
| <code>y ~ rater + (1&#124;subject)</code> | σ²_subject / (σ²_subject + σ²_ε), adjusted | ICC(3,1), consistency | removed as a fixed effect |

For balanced data REML reproduces the ANOVA forms of McGraw and Wong (1996) exactly. Agreement asks whether the next rater would give the same value, consistency only whether the raters rank the subjects alike. The residual SD of the two two-way models is the pure measurement noise; that of the one-way model also contains the rater offsets. With only two or three raters σ²_rater rests on very few levels and is imprecise. `Summary.txt` names the form that fits the model.

When each subject is measured by its own raters (raters nested in subjects), several times each, one model gives both questions: <code>y ~ 1 + (1&#124;subject) + (1&#124;subject:rater)</code>, or <code>(1&#124;subject/rater)</code>. The residual SD is then the trial-to-trial noise (the test-retest SEM), and the variance is split three ways. `Summary.txt` reports ICC (subject) = σ²_subject / total, the similarity of values from different raters of the same subject (inter-rater), and ICC (subject:rater, incl. subject) = (σ²_subject + σ²_subject:rater) / total, the similarity of values from the same rater (test-retest). A fixed `rater` factor would not do here: with different raters behind each level, it removes only the average difference between the levels and leaves the raters' offsets in the residual.

Cohen's d for the test of the mean is (mean − μ₀) / SD, with SD the total standard deviation of y: every variance component plus the residual. Dividing by the residual SD alone would make the same distance look larger the more of the variance the random intercept absorbs. The post-hoc SMD uses the same SD (see [Effect size and CI of the difference](#effect-size-and-ci-of-the-difference)). For a GLMM the test is on the link scale against the linked value of `test_value`, and no d is given.

### Independent-samples t-test (Demo 1)

`lm(y ~ group)` with effects coding and two levels is algebraically identical to an independent-samples t-test — and unlike the ANOVA equivalence in Demo 3, this holds regardless of whether the two groups are balanced. The Student's t-test uses a pooled variance and a standard error that scales with `√(1/n₁ + 1/n₂)`, which naturally accommodates unequal group sizes; `lm` does exactly the same. The F-statistic from the ANOVA table equals t², and the p-value is the same. Degrees of freedom are n − 2 in both cases.

### Paired t-test (Demo 2)

`lmer(y ~ group + (1 | id))` is algebraically identical to a paired t-test for balanced data: same point estimate, same standard error, df = n − 1 = 9, and the same p-value. The LMM arrives there differently — by estimating a random-intercept variance and applying a small-sample df method (Kenward-Roger by default, Satterthwaite otherwise; both exact here) — but the numerical result is the same. Differences arise only when the data are unbalanced, or when the model has multiple random effects or a crossed structure; in those cases the df become non-integer and the LMM and paired t-test diverge. The LMM is strictly more general: it handles missing observations and unequal group sizes without modification.

Pairing makes the difference more *precise*, not *larger*. On the sleep data the 95 % CI of the difference narrows from (−3.36, 0.20) unpaired to (−2.46, −0.70) paired, while the SMD is 0.83 in both: Cohen's d with the pooled SD. The paired t-test's own effect size, d_z = t / √n = 1.28, measures the difference against the spread of the *changes* and grows with the correlation between conditions; it is not comparable with an unpaired d and kbstatpy does not report it.

### Two-way ANOVA (Demo 3)

`lm(y ~ A * B)` with effects coding and Type III sums of squares is exactly a classical two-way factorial ANOVA, provided the design is balanced (equal n per cell). The `ToothGrowth` dataset used in Demo 3 has exactly 10 observations per cell, so the results are numerically identical to a classical two-way ANOVA.

For unbalanced designs, Type III SS with effects coding still gives well-defined, interpretable tests — classical ANOVA software often struggles or produces ambiguous results in this case.

### Repeated-measures ANOVA (Demo 4)

`lmer(y ~ condition + (1 | subject))` is equivalent to a one-way repeated-measures ANOVA when:
1. The design is balanced (one observation per subject per condition), and
2. The compound symmetry assumption holds (equal variances and equal pairwise correlations across all conditions).

Demo 4 uses the `ergoStool` data (nlme): 9 subjects each rate the perceived effort (Borg scale) of arising from 4 stool types, exactly one rating per subject per type. The design is balanced, and because the four stool types have no natural ordering there is no serial trend to make adjacent conditions correlate more strongly than distant ones — so compound symmetry is a reasonable assumption rather than a fiction. The random intercept reproduces exactly that covariance structure, and the Type III F-test matches the classical RM-ANOVA to the displayed precision: `F(3, 24) = 22.36, p = 3.9 × 10⁻⁷` from both `lmer` (with the default Kenward-Roger df, which is exact here, as is Satterthwaite) and `aov(effort ~ Type + Error(Subject/Type))`. The LMM again generalises gracefully: it handles missing cells, unbalanced designs, and more complex covariance structures (random slopes, crossed random effects) that are outside the scope of classical RM-ANOVA.

A four-level within-subject factor is also a more honest demonstration than a two-level one: a repeated-measures ANOVA with only two conditions is just a paired t-test (`F = t²`), already covered in Demo 2.

### Within factors and their error strata (`x_within`, Demo 28)

A within effect has to be tested against how *that* effect varies between the units, not against a pooled residual. A random intercept per subject alone, `(1 | subject)`, has a single error term, the residual, and it is a pool: of how the effect of A varies between subjects (subject × A), of how the effect of B varies (subject × B), of their interaction, and of any repeats within a cell. Testing A against that pool is fair only when all its parts are equal (compound symmetry, the sphericity assumption of the univariate repeated-measures ANOVA). Where subjects differ strongly in their response to A, the pool is too small for A and has too many df, and p for A is too small. Where the cells hold several values (trials), the pool is mostly trial-to-trial scatter, the repeats count as units, and DF2 runs up to the number of rows: pseudo-replication.

`x_within` adds the error strata of the repeated-measures ANOVA, `Error(subject/(A*B))`: a random intercept per subject and level of each within factor, `(1 | subject:A)`, and per subject and cell of each within interaction in the model, `(1 | subject:A:B)`. With one value per subject and cell, the highest stratum is the residual and is left out, and a balanced design then reproduces the repeated-measures ANOVA with its DF2 = (n − 1)(a − 1) etc. The default `'auto'` (since 3.0) takes every factor of `x` that varies within a unit of `id`; `'none'` restores the single random intercept, and kbstatpy then warns where cells hold repeats. Terms follow the fixed part: an additive model gets no interaction strata; a factor with a random slope on the unit is not given a stratum too, since the slope already models that variation.

Demo 28 shows it on the `Machines` data (nlme): six workers × three machines × three repeats. `(1 | Worker)` gives F(2, 46) = 87.8, p = 2 × 10⁻¹⁶; with `(1 | Worker:Machine)` it is F(2, 10) = 20.6, p = 0.0003, the evidence of six workers. The cell ICC in VARIANCE COMPONENTS (0.94) says why: the workers' machine effects differ far more than their repeats. Whether a stratum is needed can be checked rather than assumed: `random_test` gives the likelihood-ratio test of each `subject:A` term, and a stratum estimated at 0 gives a singular fit (see the SINGULAR FIT warning), where averaging per cell is the safe test.

### Pearson and partial correlation (Demo 5)

Pearson r between two variables X and Y captures their total linear association, including any portion mediated by or confounded with a third variable Z. This is a classical analysis available in any statistics package.

When three or more variables are correlated simultaneously, kbstatpy additionally computes **partial correlations**. For each pair (X, Y), both members are residualised on the *same* conditioning set — the remaining correlation variables plus any control variables, **excluding X and Y themselves** — and the Pearson r of those two residual vectors is the partial correlation. This isolates the direct association between X and Y that cannot be explained by the remaining variables, and is particularly valuable when variables co-trend over time or share a common driver (as in the Longley macroeconomic data used in Demo 5).

> **Why the conditioning set must exclude both members.** Residualising X on *all* the other variables (thereby leaving Y in the predictor set) and likewise Y on all the others is a different quantity: the correlation of those two residual vectors is identically **minus** the partial correlation, via the precision-matrix identity `partial_r(i,j) = −P_ij / √(P_ii · P_jj)` with `P = inv(cov)`. Versions up to 1.11.3 did exactly that, so every reported partial coefficient and every partial scatter slope carried the wrong sign while its magnitude was correct. Fixed in 1.11.4 and pinned by `tests/test_partial_correlation_sign.py`, which checks the coefficients against the precision-matrix definition.

**Spearman option.** By default both the raw and the partial correlations are Pearson's. Setting `options.correlation_method = 'spearman'` switches them to **Spearman's rho** — rank correlations that capture any monotone (not only linear) association and are robust to outliers and skew. The Spearman partial correlation is the same residual-of-residuals construction performed on the **ranks**: each variable is rank-transformed, then residualised on the pair's conditioning set. The figure titles name the method.

**Adjusting for covariates.** `options.correlation_control` names further variable(s) — e.g. `Age` — to partial out of *every* correlation before it is computed. The raw table then reports covariate-adjusted (first-order partial) correlations, and the partial table controls for the other correlation variables *and* those covariates; the control variables are kept out of the reported matrix, and the titles note the adjustment. This mirrors treating a variable as a covariate in the GLMMs.

**Reading the two tables together.** The raw and partial tables are most informative side by side, because it is the *difference* between them that carries the message.

- A **high raw correlation that collapses in the partial** means the pair is largely explained by the other variables: little is left once they are held fixed. A block of such pairs is a sign that those variables are measuring one underlying quantity rather than several distinct ones, and can reasonably be treated as a single construct.
- A **partial that stays high** means the pair shares something the other variables do not capture. That is the association worth looking at, since it survives everything else in the set.
- A **low raw correlation that grows in the partial** means the other variables were masking the association, i.e. suppressing it.

**What conditioning can and cannot tell you.** Partial correlation removes whatever is *linearly predictable* from the conditioning set. It has no notion of cause, so the same arithmetic does three very different things depending on what the conditioning variables actually are:

| the conditioned variable is a | effect on the reported partial |
|---|---|
| **common cause** (confounder) of X and Y | removes a spurious association — the intended use |
| **common effect** (collider), i.e. X and Y both influence it | **creates** an association between variables that are in fact unrelated |
| **mediator** on a path X → M → Y | removes a real effect, leaving only the direct part |

Note that the confounder and mediator cases produce the *same* signature — high raw, near-zero partial — with opposite meanings: in one the association was never real, in the other it is real and has just been conditioned away. Nothing in the data distinguishes them; only subject knowledge does. Where the conditioning set is chosen indiscriminately (all remaining variables, as here), all three mechanisms may be operating at once, so partial correlations are best read as a statement about redundancy *within the variable set* rather than as evidence about mechanism. Covariates named in `options.correlation_control` are the clean case: they are chosen precisely because they are confounders, which is why the raw table is adjusted for them too.

**Degrees of freedom.** A partial correlation's test uses the reduced degrees of freedom `df = n − 2 − g`, where g is the number of variables conditioned on (the other correlation variables plus any control variables). Testing a partial correlation against the naive `n − 2` would overstate its significance; kbstatpy uses the correct g-adjusted df.

**Multiple testing.** k variables give k(k − 1)/2 pairs, each a test. Since 2.0.0 their p-values are Holm-corrected by default (`correlation_correction`: `'holm'`, `'fdr'`, `'none'`), and the stars and colours use the adjusted p. The family is the set of pairs reported, which is why `correlation_target` matters: correlating three variables of interest with twenty others is 60 + 3 tests, all pairs of the 23 is 253.

### Repeated-measures correlation

**The problem.** In a typical biomechanics study a dozen participants walk in several conditions, each measurement (one continuous recording of a participant in one condition) holding many gait cycles. Correlating two variables over all rows treats every cycle as a new, independent person. Two things go wrong. The df are the number of rows, in the thousands, when the independent information is closer to the number of participants, so p is far too small. And the r mixes two different associations: how people differ from each other (between) and how a person's own measurements move together (within). These can have different sizes and opposite signs; pooled, they can cancel or reverse (Simpson's paradox). Averaging to one value per person and condition and then correlating change scores across people as if they were independent repeats the first error one level up. This is the correlation analogue of [pseudo-replication](#several-trials-per-condition-pseudo-replication).

**The method.** With `options.id` set, kbstatpy computes the repeated-measures correlation, rmcorr (Bakdash & Marusich 2017; Bland & Altman 1995): both variables are residualised on one intercept per person, and r is the Pearson correlation of the residuals. It is the partial correlation of x and y given person, the same as the type-III test of x in `lm(y ~ person + x)`, with df = N − k − 1 (N observations, k persons), minus one per control column. The 95 % CI is Fisher's z with standard error 1/√(df − 1). r, df, p and the CI agree with R's `rmcorr` package to machine precision on its reference datasets (`tests/test_rmcorr.py`). If every id has one row there is nothing within persons, and plain Pearson is used.

**Between and within.** `r_between` is the Pearson r of the person means (n = number of persons, df = n − 2), reported with its own p. It answers a different question: do people who are high on x tend to be high on y? The within r answers: when a person is higher on x than usual, are they higher on y than usual? Neither is "the" correlation. In Demo 25 knee flexion and the knee contact force correlate at r = 0.84 within participants and −0.92 between them; pooled over all cycles they give r = −0.11, "significant" on 1438 df, which describes nothing.

**Levels.** A nested id, `'subject/measurement'` (the same syntax as for models; `'subject/orthosis:speed'` nests condition cells), gives one r per level, each with its own df:

| column | data | intercepts | df |
|---|---|---|---|
| `r_between` | subject means | none (grand mean) | subjects − 2 |
| `r` (main) | measurement means | one per subject | measurements − subjects − 1 |
| `r_within_measurement` | rows (cycles) | one per measurement | rows − measurements − 1 |

A measurement here is one continuous recording of one subject in one combination of the experimental factors (subject × condition × speed), with several cycles in it; the inner column is named after the id's level (`r_within_<level>`). The word trial is kept for a repetition of the same condition on the same subject (trial 1, 2, 3 within a cell); with repeated recordings per condition, each trial is its own measurement. The main result is within subject on measurement means: a measurement is the unit that was manipulated, and its mean is far more precise than any single cycle. Within-measurement covariation (cycle to cycle) is a different, mostly physiological question, and its p is **optimistic**: consecutive cycles are autocorrelated, so they carry less independent information than their number, and nothing in the df accounts for that. The summary says so. Each level gets its own correction family.

**What kbstatpy cannot see.** With a single-level id, rows that are repeated cycles of one condition look exactly like independent repeats of different conditions. kbstatpy then states the rows and persons used and suggests a nested id; if `options.x` is set and rows repeat within person × x cells, it warns and proposes `id = 'subject/<x>'`.

**Controls.** `correlation_control` is partialled out at every level; a categorical control enters as dummies and costs one df per level beyond the first. A control that is constant within the cells of a level (for example a condition within a measurement) costs nothing there, since the intercepts already absorb it.

**The common-slope limitation.** rmcorr fits one slope for everyone, with person-specific intercepts: the parallel lines in the scatter plot. If the slope varies between persons, the r is an average of a kind and the df take no account of that variation, much as a random-intercept model without random slopes overstates the precision of a fixed effect. The mixed model `y ~ x + controls + (1 + x | id)` estimates the slope variance, and handles non-normal outcomes through `distribution`; the summary names it. Spearman's rho has no repeated-measures form here and is refused with `id`; the GLMM is the route for rank-like or skewed outcomes.

**Partial correlations** of each pair on all other variables are off by default with `id` (`correlation_partial = True` turns them on). With many variables, conditioning every pair on all the rest leaves the residuals of nearly collinear sets and few df, which is rarely what is meant.

---

## Transcending classical tests

From Demo 5 onwards the models go beyond what classical ANOVA and t-tests can express. The linear mixed model framework — and its generalisation to non-Gaussian outcomes — offers a unified language for designs that classical methods either cannot handle at all or handle only through awkward workarounds. The subsections below highlight what each demo achieves that would be impossible or impractical with classical tools.

### Random slopes — subject-specific trajectories (Demo 6)

Adding random slopes (`(1 + time | subject)`) allows each subject's response to change at a different rate across time, not just shift vertically. This has no classical equivalent: RM-ANOVA assumes a single fixed time effect shared by all subjects. When individual trajectories differ substantially — as in the sleep deprivation data, where some subjects are much more sensitive to sleep loss than others — a random-slopes model is more realistic and yields better-calibrated estimates and standard errors.

The cost is additional parameters (one variance and one covariance per random-effect term), which requires sufficient subjects (typically ≥ 20) for stable estimation.

### Log-transform LMM vs. gamma GLMM (Demos 7 and 8)

Both Demo 7 (log-transformed Gaussian LMM) and Demo 8 (gamma GLMM with log link) are appropriate for positive, right-skewed outcomes. They differ in what they assume about the error structure:

- **Log-transform LMM** (Demo 7): takes `log(y)` before fitting a Gaussian model. Assumes the *log-scale* residuals are normally distributed with constant variance. Back-transforms EMMs and CIs via `exp()`.
- **Gamma GLMM** (Demo 8): models `y` directly with a gamma distribution and log link. Assumes the *response-scale* variance is proportional to the mean squared (coefficient of variation is constant). More natural for data with multiplicative noise.

They also differ in what they estimate on the original scale: back-transforming the log-LMM mean via `exp()` yields a geometric mean — the median on the original scale — whereas the gamma GLMM with log link targets the arithmetic mean, so the two back-transformed EMMs can differ even on identical data.

In practice, both approaches often give similar conclusions. The gamma GLMM is preferred when the variance–mean relationship is clearly multiplicative; the log-transform LMM is simpler to explain and diagnose. If log-transformed residuals look Gaussian and homoscedastic, either is defensible.

### Partial interactions (Demo 9)

Classical two-way ANOVA always tests all pairwise interactions simultaneously. When a design has three or more factors, it is often scientifically meaningful to include only a subset of interactions — for example, testing N×P but not N×K. In standard ANOVA software this requires manual contrast specification; in kbstatpy it is expressed directly via `options.interaction`.

Including only the theoretically motivated interactions keeps the model parsimonious, preserves degrees of freedom, and avoids inflating the multiple-comparison burden with interactions that are not of interest.

### Outlier removal, unbalanced designs and data loss (Demo 10)

**What "unbalanced" means.** A dataset is *balanced* when every cell of the factorial design contains the same number of observations — for example, exactly 10 measurements for each combination of group and time point. Classical ANOVA was derived for this special case: equal cell sizes make the group means orthogonal, and the total variance partitions cleanly and unambiguously into factor effects. As soon as cell sizes differ, the group means are no longer independent, the Type I and Type III sums of squares diverge, and standard ANOVA formulas produce incorrect F-statistics.

**Sources of imbalance.** Cell-size inequality can arise in three distinct ways:

- **Unbalanced design**: the study was intentionally planned with unequal group sizes — for example, because one condition is harder or more expensive to recruit for, or because a control group is deliberately oversampled to increase power.
- **Data loss**: a nominally balanced protocol loses observations during data collection — through participant dropout, equipment failure, recording errors, or missing sessions. The design was balanced on paper; the data are not.
- **Outlier removal**: extreme observations are excluded after collection. Even a single removal from one cell is enough to break the balance assumptions that ANOVA requires.

All three produce the same consequence for classical ANOVA. The distinction matters because data loss and outlier removal can introduce imbalance without any deliberate choice in the study design, and researchers may not recognise that their previously balanced dataset has become unbalanced.

**GLM handles imbalance without modification.** GLM estimates model parameters directly by maximum likelihood, fitting the model to individual observations rather than to cell means. The likelihood function is well-defined for any pattern of cell sizes — balanced, partially unbalanced, or severely unbalanced — so no special treatment is needed. There is no requirement for imputation, no correction factor, and no need to drop entire groups to restore balance. kbstatpy exploits this directly: after outlier removal, the model is simply refit on whatever observations remain, and the estimates and standard errors remain valid regardless of the resulting imbalance.

**Two-pass outlier removal in kbstatpy.** Outlier removal should always be principled, not automatic. kbstatpy provides a two-pass strategy controlled by `remove_outliers_prefit` and `remove_outliers_postfit`:

1. **Pre-fit IQR pass** (`remove_outliers_prefit`): flags observations more than 1.5 × IQR beyond Q1 or Q3 within each group. This uses only the raw data, requires no model, and protects the initial fit from being distorted by extreme values.
2. **Post-fit residual pass** (`remove_outliers_postfit`): flags observations with Pearson residual z > 3 after the first fit, then refits. These are points that look unremarkable in isolation but deviate strongly from the model's predictions — a subtler form of influence. Note that because this pass selects points using the model's own residuals and then reports inference from the refit on the same data, the resulting p-values are mildly anti-conservative (a form of post-selection inference); treat them as descriptive rather than exactly calibrated.

A useful sanity check after outlier removal is whether the fixed-effect estimates and their standard errors shift materially: a substantial change confirms the removed observations were genuinely influential, while a negligible change suggests the flagged points were not actually distorting the model and removal was unnecessary. Note that AIC cannot be used for this comparison — AIC is only comparable between models fit to the *same* observations. After removing points the likelihood is evaluated on a smaller set, so the AIC will almost always drop (as in Demo 10: 108.8 → 74.5) whether or not removal was justified; the decrease therefore confirms nothing on its own.

Removed observations are retained in the dataset with `is_outlier = True` and shown as distinct markers in the data plot, making the exclusion transparent and reproducible.

### Binomial GLMM — binary outcomes (Demo 11)

Classical t-tests and ANOVA have no valid counterpart for binary dependent variables. A binary outcome — bacteria present or absent, treatment succeeded or failed, response correct or incorrect — takes only the values 0 and 1, so the mean is a probability bounded strictly between 0 and 1. Applying a gaussian model to such data is fundamentally wrong: it can predict probabilities below 0 or above 1, it assumes constant variance (whereas binomial variance is `μ(1−μ)`, highest at `μ = 0.5` and zero at the boundaries), and it produces incorrect standard errors and p-values.

A binomial GLMM with logit link handles binary outcomes correctly. The logit link function

```
logit(μ) = log(μ / (1 − μ)) = x β
```

maps the linear predictor — which ranges over all real numbers — to a probability between 0 and 1. The model estimates the log-odds of the event for each combination of predictors, and EMMs are back-transformed to the probability scale for reporting.

Demo 11 uses the `bacteria` dataset (MASS package): 50 children with otitis media, measured at up to five time points (weeks 0, 2, 4, 6, 11), under three treatments (placebo, drug, drug+). The outcome is presence or absence of *H. influenzae* bacteria. A random intercept per child accounts for the within-subject correlation across time points.

---

## Analytical extensions

Capabilities that run alongside the core modelling pipeline, and the statistical rationale behind kbstatpy's key modelling choices.

### Multiple dependent variables (Demo 12)

Running the same model independently for each of k dependent variables is a common workflow in multivariate research (e.g. analysing all limb segments, all biomarkers, or all performance metrics in one call). kbstatpy handles this via `options.y` as a list, saving results into per-variable subdirectories automatically. The variables need not share a model family: `distribution`, `link`, `constraints`, `offset` and `y_transform` take one entry per variable.

One caveat: testing k outcomes multiplies the family-wise type I error rate. kbstatpy can apply a cross-variable correction across the family of dependent variables via `options.y_correction` (see the next section); the appropriate strategy depends on the research question — confirmatory analyses with pre-registered hypotheses call for stricter correction than exploratory screening. Within each model, post-hoc p-values are Holm-corrected across pairwise comparisons.

### Family-wise correction across dependent variables (Demo 13)

When several dependent variables are tested in one run, the per-variable omnibus p-values form a family and the family-wise type I error rate grows with the number of outcomes. `options.y_correction` adjusts them together — one family per model term (the `Role` p-values across all outcomes, the `Age` p-values separately, and so on) — and writes the raw and adjusted values to `MultipleComparisons.csv`. Choices are `bonferroni` and `holm` (control the family-wise error rate), and `FDR` / `FDR_correlated` (Benjamini–Hochberg / Benjamini–Yekutieli, control the false discovery rate; the latter is valid under arbitrary dependence, appropriate when the outcomes are correlated).

This corrects across dependent variables. When the family is the same test repeated on separate subsets of the data, such as one model per task, use `split` with `split_correction` (next section).

### Correction across split levels

Some designs call for the same model on several disjoint subsets of the data: one per task, when each task is its own set of trials with its own scale and scatter. A pooled model with the task as a factor would force one variance structure on all of them, so the tasks are better fitted separately. The same contrast is then tested once per task, and those tests form a family: with three tasks, a contrast that is null in all of them still reaches p < 0.05 in at least one with a probability near 14 %.

`options.split` fits the model once per level of a column, and `options.split_correction` adjusts every post-hoc contrast across the levels. The family is defined by the contrast, not by the level: the Post vs Pre contrast of every task is one family, the Pre vs Control contrast another, so the secondary contrasts do not dilute the primary one. Each ANOVA term is corrected across the levels the same way. Benjamini-Hochberg (`'FDR'`) controls the expected share of false discoveries among the significant tasks and suits a small set of related tasks; `'bonferroni'` or `'holm'` control the chance of any false positive and are stricter; `'FDR_correlated'` (Benjamini-Yekutieli) stays valid under arbitrary dependence between the tasks, at the cost of power.

The correction acts on `pCorr`, the p-value after the within-model `posthoc_correction`. Setting `posthoc_correction = 'none'` makes `split_correction` the only correction, across the levels; leaving both on corrects first within each model and then across the levels, which is conservative. The result, `pSplit`, is what the significance column and the plot brackets show.

### Multicollinearity diagnostics — VIF (Demo 14)

Demo 14 illustrates the typical situation in biomechanical and physiological research: a categorical predictor (number of cylinders) and two correlated continuous covariates (horsepower, weight). The categorical predictor appears in the violin plot; the numeric covariates are checked for collinearity via VIF and visualised in the correlation scatter grid with VIF values on the diagonal.

Detecting collinearity before interpreting individual predictor effects is essential — highly correlated predictors inflate standard errors and destabilise coefficient estimates even when no formal assumption is violated. See [VIF and multicollinearity](#vif-and-multicollinearity) for the mathematical definition and thresholds.

### Comparing any factor, per cell (Demo 15)

By default the post-hoc pairwise comparisons run on the first fixed-effect factor. `options.posthoc_compare` points them at any factor instead — or several — each replotted as if it were the first variable (its levels on the x-axis, the remaining factors as facet panels), with its own significance brackets and `Posthoc_<factor>.csv`.

The statistically important part is that these comparisons are **conditional (per cell)**, not marginal: a factor's levels are compared *within each combination of the other factors*, so every facet panel carries its own brackets and the answer can differ between panels. That is exactly the contrast a significant interaction calls for — the **simple effects** of one factor at each level of another — rather than a marginal comparison that averages over the interacting factor and can mislead, or even reverse, when the interaction is strong. Per-cell p-values are Holm-corrected within the cell by default, which `options.posthoc_family` widens to all cells at once; the table additionally carries a marginal block (conditioning columns set to `any`) for reference. See [Post-hoc comparisons: `emmeans`](#post-hoc-comparisons-emmeans) for the mechanics and the caution about interpreting marginal main-effect estimates when an interaction is present.

Between the two lies the comparison within some factors and averaged over the others. With `x = 'group, limb, eyes'`, `posthoc_compare = 'group | limb'` compares group within each limb, averaged over eyes, as emmeans' `~ group | limb` does. It is still one model, so the group-by-limb interaction stays tested in the same fit, unlike `split = 'limb'`. The averaging is over the model's estimates with equal weight per eyes level, not a pooling of raw data. The plot shows one panel per limb, with the data of both eyes conditions pooled in it. Averaging over a factor that interacts with the compared one gives a mean effect that holds at neither of its levels, so the interaction should be checked first; `Summary.txt` names the factors averaged over. Several conditioning factors are joined by `*`, as in `'group | limb * eyes'`, which is the same as the plain `'group'` when they are all the others.

### Level-wise profile analysis (Demo 16)

Some factors are an **ordered series of levels** — spinal segments cranial→caudal, joints along a limb, dose steps, time points. There the scientific question is usually not "is there an effect at some level?" but "how does another factor's effect *change across* the ordered levels?" — the *pattern* is the finding, and testing each level in isolation both misses that pattern and pays a multiplicity price. `options.profile_across = 'B'` names the ordered factor B and, on top of the normal analyses, profiles how the factor(s) that interact with B behave across its levels, in two layers.

**Layer 1 — the per-level profile.** For each factor A that interacts with B, kbstatpy reports A's pairwise contrast computed *within each level of B*, as `emmeans` simple effects pulled from the **single fitted `A * B` model** (marginal over any further factors). Reading the per-level contrasts out of one model — rather than fitting each level separately — is deliberate: the levels of a within-subject ordered factor are correlated (a subject's six spinal levels share that subject's overall loading), and the single model with its `(1 | id)` term borrows strength across levels and shares one covariate adjustment and one residual-variance estimate, which regularises noisy per-level differences. Separate per-level fits discard that structure and, when each level is one value per subject, degenerate to a plain LM per level.

**Layer 2 — the trend across levels.** The `A:B` interaction is reported two ways. The **factor omnibus** (k−1 df, straight from the Type III ANOVA) asks whether the A-effect differs across B's levels in *any* pattern — a diffuse test. The **focused linear trend** (1 df) asks the sharper question the ordered hypothesis actually poses: does the A-effect change *monotonically* along B? It is a custom linear contrast over B whose weights are the centred level **positions** — the labels' numeric values when they parse as numbers (so genuinely unequal spacing like dose 1 / 2 / 10 is honoured), otherwise equal-spaced ranks — and its estimate is the per-unit slope of A's contrast across B. Because it is a *contrast on the same factor model* (not a refit with B entered as a numeric covariate), it stays coherent with the omnibus and the Layer-1 profile — all three come from one fit — and reduces exactly to the equal-spaced orthogonal-polynomial linear trend when the spacing is equal. Leading with the focused trend follows the general principle that **a focused 1-df test beats a diffuse omnibus** when the alternative is directional: the trend can reach significance while the omnibus does not.

**Two figures, because the trend is a contrast.** `LevelProfile` draws the absolute EMMs, one line per level of A across B. That shows the levels but not the tested quantity: the Layer-2 trend is a trend of the *contrast between* A's levels, and on a link scale at that. Where the levels differ greatly in magnitude the absolute plot is dominated by that magnitude and the contrast gradient is hard to see at all. `LevelProfileContrast` therefore plots the contrast directly, with 95% CIs from the same `emmeans` link-scale estimates the trend is computed from: as a **ratio on a logarithmic axis** (reference line at 1) for a log link, where a constant ratio is a constant distance, and as a plain **difference on a linear axis** (reference line at 0) otherwise.

The fitted trend line is drawn **for every significant trend**, because the p-value is a statement about the slope, so the slope is what the annotation refers to and what should be drawn. The estimates and their intervals are plotted regardless, so a pattern that departs from a straight line appears as points sitting off the line: the line cannot conceal a bend, it simply does not trace one. This is the ordinary logic of a regression plot, where fit and data are shown together and the reader judges the adequacy of the fit.

Two alternatives were tried and rejected. Suppressing the line where the estimates were far from collinear hid real results, since a significant trend then got no line at all. Joining the estimates instead of fitting shows the observed shape but not the tested quantity, and once the profiled factor has more than three levels it degenerates into a zigzag that nothing in the model refers to. Note also that no *departure*-from-linearity statistic is reported: with k levels the departure carries k−2 df, so singling out the quadratic term would be arbitrary for k > 3, and the diffuse alternative is already covered by the factor omnibus reported alongside.

**When it applies.** The profile is meaningful only when B **interacts** with the profiled factor: under the single-model approach an additive `A + B` model implies a constant A-effect across B by construction, so the profile would be flat and no trend is defined — kbstatpy warns in that case. It also expects B to be **ordered** (set `x_order` so the positions run in the intended direction) and to have **≥3 levels** (with two, the "trend" is just the single contrast, redundant with the omnibus). When B interacts with more than one factor (e.g. `A * B * C`), each interacting factor is profiled marginally across B and the higher-order `A:B:C` interaction is surfaced as a heterogeneity flag, since a large three-way means the marginal profile is averaging over real level-by-level differences. As with any data-driven pattern in a modest sample, the gradient is best treated as the finding rather than the per-level significance stars.

### Per-group dispersion: `dispformula` (Demo 17)

The continuous-dispersion families (Gamma, inverse Gaussian) carry a single dispersion parameter for the whole model — for a Gamma/log fit, a constant **coefficient of variation**: the scatter grows with the mean. When groups differ not only in level but in their *relative* scatter, one shared dispersion is a poor compromise. And because the fixed-effect standard errors are built from that dispersion, the inference at some groups is mis-scaled — the same class of failure as using the wrong GLMM engine, but arising from a mis-specified *variance* model rather than a mis-estimated one.

`options.dispersion` sets the right-hand side of `glmmTMB`'s **`dispformula`**, so the dispersion may vary by a factor (e.g. `dispersion = 'JointGroup'` → `dispformula = ~ JointGroup`) instead of the default constant `~ 1`. `glmmTMB` then estimates a separate dispersion per level of that factor, and the standard errors, confidence intervals and p-values are scaled correctly per group. Crucially the **mean structure is unchanged** — the fixed-effect estimates and the estimated marginal means are identical; only the dispersion model, and therefore the inference, differs.

Whether the richer dispersion model is warranted is an ordinary model-comparison question. Demo 17 fits a Gamma model (`ToothGrowth`, `len ~ supp * dose`) with constant vs by-dose dispersion and compares AIC: the by-dose fit is clearly preferred (AIC drops by ~14) because the doses differ markedly in relative scatter. The option is ignored for Gaussian LM/LMM models, which estimate their own residual variance directly, and it composes with the `glmmTMB` engine described below — the same explicit-dispersion machinery that fixes the SEs simply gains structure.

### Rates: counts over unequal exposures (`offset`)

A count depends on how long, or over how much, it was observed: five balance losses in 30 s are not five in 60 s. What is compared is then the rate, count per unit of exposure. Dividing the count by the exposure and fitting the quotient loses the count distribution (the quotient is not Poisson) and gives a short trial the same weight as a long one, which carries more information.

The standard model keeps the count as the outcome and moves the exposure into the linear predictor. Since log E[count] = log(rate) + log(duration), a Poisson model with `offset = 'log(duration)'` adds log(duration) with its coefficient fixed at 1, and every estimated coefficient describes the log rate. Under the log link the offset needs the log; a bare `offset = 'duration'` would multiply the count by e^duration, and kbstatpy warns about it. An `offset(...)` term in `formula` is the same thing.

Rate ratios, z and p do not depend on any choice of exposure. The estimated means and their difference do: they are expected counts at a reference exposure, which emmeans takes as the mean of the exposure, or, when it has only two values, as their geometric mean. `Summary.txt` states the value used. The offset also lets trials that ended early stay in the analysis. Excluding them biases the comparison when trials end early *because* of the events counted.

### Curves: SPM1D (Demo 21)

A curve (a joint angle over the gait cycle, normalised to 0–100 %) is often reduced to one number, its peak or its mean over a phase, and that number is then analysed. The choice of number decides the result, and it is easily made after looking at the curves. `options.curve` analyses the whole curve instead: the model is fitted at every point, and each model term gets a test statistic at every point, an F curve. Each pairwise comparison gets a t curve.

Tested point by point at alpha, a curve of 101 points would show a "difference" somewhere far more often than in 5 % of the cases where nothing is going on. Bonferroni over the 101 points goes too far the other way: neighbouring points are nearly the same test, since curves are smooth. **Random field theory** (RFT; Worsley et al. 1996) sits between the two. It treats the statistic curve as a smooth random field and gives the probability that its maximum exceeds a height u; the threshold is the u at which that probability is alpha. The smoother the curve, the fewer independent pieces it holds, and the lower the threshold. The smoothness is estimated from the residual curves of the model, as the full width at half maximum (FWHM) of a Gaussian kernel, in points (Kiebel et al. 1999); the curve's length divided by its FWHM is its number of **resels**.

Where the statistic exceeds the threshold, consecutive points form a **cluster**. Its endpoints are interpolated to where the curve crosses the threshold, and its p is the probability that a field this smooth produces a cluster at least this wide above this height (Friston et al. 1994). These are the conventions of SPM1D (Pataky 2016, the RFT1D paper), which kbstatpy follows: field length Q − 1 for Q points, the gradient estimate of the smoothness, and the Bonferroni bound where it is the less severe of the two (very rough curves). For a two-sample t-test, a one-sample t-test, a regression and a one-way ANOVA, kbstatpy's thresholds, clusters and cluster p agree with spm1d's (`tests/test_curve.py`; spm1d's own root search stops slightly early, so they differ in the fourth decimal).

**F curves and t curves.** A model term is tested with an F curve, a pairwise comparison with a two-sided t curve; for a term with one numerator df, F = t². The two thresholds are not quite equivalent: the RFT approximation of the field maximum is not linear in the expected Euler characteristic, so the F threshold of a one-df term is slightly lower than the square of the two-sided t threshold (13.16 against 3.636² = 13.22 in the regression case of the tests). spm1d does the same: its ANOVA agrees with kbstatpy's F, its t-tests with kbstatpy's t.

**Post-hoc comparisons.** Each pair is a t curve with its own RFT threshold, tested at the Šidák level 1 − (1 − alpha)^(1/m) over the m comparison curves, as in SPM1D's post-hoc tests. The pairs are those of the ordinary post-hoc: the compared factor within each cell of the other factors.

**Mixed models.** SPM1D's repeated-measures ANOVA treats subjects as fixed. kbstatpy fits the mixed model at every point: subjects as a random effect, repeated trials as separate rows, unbalanced designs and random slopes allowed. The F curve of a balanced repeated-measures design is the same; the residuals differ, since a random effect shrinks the subject means, and with them the smoothness, by about 1 % in the test case. The denominator df of a mixed model (Kenward-Roger or Satterthwaite) may vary from point to point; the threshold uses the smallest, which is conservative, and Summary.txt reports the range. A between-subject term is tested against the same smoothness, estimated from the within-subject residuals.

**What a cluster does not say.** RFT controls the chance of any false positive on the curve; it says nothing about how large an effect is. CurveMeans and the `Means` sheet show the estimated means with their bands. And the result depends on how the curves were normalised: a shift in timing between groups shows up as a difference in amplitude.

Limits of the current version: normal models only (RFT needs Gaussian residual curves; a GLMM would need permutation tests), no `y_transform`, `split` or outlier removal, and equally spaced points.

### Overdispersed counts: negative binomial

A Poisson model ties the variance of a count to its mean. Counts often vary more than that, because the rate itself differs between trials beyond what the predictors explain, and then Poisson standard errors are too small and its p-values with them. The negative binomial (glmmTMB's `nbinom2`, the parametrisation of `MASS::glm.nb`) adds one parameter: Var = μ + μ²/θ. The extra variance μ²/θ is estimated rather than assumed, and as θ grows the model becomes Poisson again, so `Summary.txt` reports θ. The mean model, the link and the meaning of the post-hoc ratios are those of Poisson, and the two fits are comparable by AIC.

The diagnostics show the need for it. Overdispersion makes the DHARMa histogram wider than its reference curve and bends the Q-Q plot into an S. Excess zeros are a related symptom: many more zero counts than a Poisson with the fitted means allows are often the same heterogeneity, and the negative binomial absorbs much of it.

### Successes out of n: `binomial_n` and beta-binomial (Demo 23)

Many motor and cognitive tests score k successes out of a fixed or varying number n of trials: steps walked of ten, balls caught of eight, items correct. The score is bounded, and in a good group many reach the ceiling n. A normal model of k or of k/n ignores the bound and the variance that shrinks towards it; a Poisson count with `offset(log n)` treats n as an exposure the count could exceed, which fits badly exactly where the scores bunch at the ceiling.

The binomial with n trials is the model for it: `binomial_n = 'n'` (or a number, when n is the same for every row) with `distribution = 'binomial'`, R's `cbind(k, n - k)`. The logit link keeps every estimated proportion inside 0 to 1, a row with more trials carries more information and gets more weight, and the post-hoc ratios are odds ratios. kbstatpy fits it as the proportion k/n with prior weights n, which glmmTMB treats identically to `cbind` (same likelihood, estimates and DHARMa residuals), so the statistics table, the data plots and the fitted values are on the scale of the proportion. The exported data keep the counts.

**When to use the beta-binomial instead.** The binomial assumes every trial in a row has the same success probability, so Var(k) = n p (1 − p). Children differ from attempt to attempt and from day to day, and a random intercept per subject absorbs only the part of this that is constant within a subject. What remains makes the proportions vary more than the binomial allows; its standard errors, and the p-values, are then too small. `Summary.txt` reports the Pearson χ²/df of a binomial fit with `binomial_n`; near 1 is fine, and above 1.2 it suggests `'beta_binomial'` and an AIC comparison. The threshold is lower than the 1.5 often quoted for GLMs, and a prompt to compare the fits rather than a test, because these residuals are conditional on the random effects, which absorb part of the extra variance; on the cbpp data of Demo 23 the ratio is 1.24, while the beta-binomial is better by 6 AIC. The beta-binomial (glmmTMB's `betabinomial`) lets p itself vary between rows as a beta distribution with dispersion φ: Var(k) = n p (1 − p) (1 + (n − 1)/(φ + 1)). The mean model, link and odds ratios are those of the binomial, and the two fits are comparable by AIC. `Summary.txt` reports φ and the correlation 1/(1 + φ) between the trials of one row; a large φ is the binomial again.

With n = 1 (a binary y) the extra variance cannot be told apart from the mean, so the beta-binomial needs `binomial_n` and some n above 1. This is the counterpart of the negative binomial for counts: the right choice when the variance is larger than the simpler family allows, not a correction for a ceiling the mean model ignores.

### Ordered categories: the ordinal model (Demo 24)

Ratings, pain and effort scales and answers such as "never / sometimes / often" have ordered categories and nothing more: the step from 1 to 2 need not equal the step from 4 to 5. A normal model on the codes assumes equal steps and can estimate means off the scale; splitting the scale in two for a binomial throws away the order within each half. `distribution = 'ordinal'` fits a cumulative link model, P(y ≤ j) = F(θ_j − η), with a threshold θ_j between each pair of neighbouring categories and one linear predictor η per observation. It uses `ordinal::clmm` with random effects and `ordinal::clm` without. The default link is the logit; `probit`, `cloglog`, `loglog` and `cauchit` are accepted.

**Proportional odds.** The same η shifts every threshold, so a factor has one effect for the whole scale: warm wine moves the odds of being above *any* category by the same factor. `Summary.txt` tests this per term with `ordinal::nominal_test`, a likelihood-ratio test against category-specific effects. The test runs on the model without random effects, because `nominal_test` supports `clm` only, and it skips interactions. When it rejects, one odds ratio summarises the effect only roughly; `Probabilities.csv` shows where the categories shift.

**Three scales.** The tests are on the latent scale: the ANOVA is a Wald χ² from `emmeans::joint_tests`, and a post-hoc contrast is a log odds ratio, reported as `ratio` (the odds ratio of a higher category) with its CI. The values in tables and plots (`emm`, `diff`) are the expected category, Σ k · P(y = k) (emmeans' `mode = "mean.class"`), on the scale of the codes 1..K. They sit among the data in the plot, but a difference of 0.5 categories is a summary, not a distance. `Probabilities.csv` gives P(y = k) per cell, the most direct reading. Its Wald intervals can reach below 0 for rare categories.

**Effect size.** The latent variable has an SD: the logit fixes its residual variance at π²/3, the probit at 1, and the random effects add theirs. `SMD` is the latent contrast over that SD. Without random effects this is Chinn's (2000) conversion, d = log(OR) · √3 / π. The ICC under *Variance components* is the latent-scale ICC of the ordinal literature, σ²_u / (σ²_u + π²/3).

**Categories.** A numeric y is ordered by value. Text needs the order: `y_levels = 'never, sometimes, often'`, lowest first. y is coded 1..K for the fit; `Data.csv` keeps the labels with the codes beside them, and the plots put the labels on the axis. An ordinal model needs at least three categories; with two it is the binomial.

**Diagnostics.** DHARMa cannot simulate from `clmm`, so kbstatpy draws responses from the fitted category probabilities, with the random effects at their conditional modes. `DHARMa::createDHARMa` turns them into quantile residuals with `integerResponse = TRUE`, so discrete data still give uniform residuals under a correct model. The fitted values are the expected categories.

**Not available for ordinal models:** `offset`, `dispersion`, `y_transform`, outlier removal, `model_comparison`, `profile_across`, `ordered` and `curve`. kbstatpy stops with a message instead of ignoring them. `clmm` fits random slopes with their correlations only, so `slope_correlated = False` is refused as well. There are no finite-sample df either: like the other non-normal models, the tests are asymptotic (df = Inf).

### Randomised pre/post designs: constrained baseline (cLDA) or Time × Group interaction (Demo 27)

A trial that randomises subjects to groups, measures them at baseline and then once or more after the intervention can be analysed in two ways. The usual one fits Time × Group: each group has its own baseline mean, and the treatment effect is the interaction, the difference between the groups' changes. Constrained longitudinal data analysis (cLDA; Liang & Zeger 2000, Liu et al. 2009) fits **one baseline mean for all groups** and lets them differ only at the follow-ups:

    y ~ Time + Time:Group        without a Group difference at Time = baseline

`options.baseline = 'Time: pre'` (or `'pre'`) fits it. Written as a formula it has a rank-deficient design that glmmTMB refuses, so kbstatpy fits the equivalent coding with one factor, `cLDA`, whose levels are `pre`, `post:GroupA`, `post:GroupB`, … It spans the same model: estimates, likelihood and every contrast are identical, which the tests check against the factor coded by hand. Time stays in the data, so a random slope on it (`slope = 'Time'`) still works, as do covariates and every family.

**Why the baseline may be shared.** Randomisation makes the groups equal at baseline *in the population*. A difference in the sample is chance, and a model that estimates it spends a parameter on noise. That is the argument for ANCOVA on the baseline over an analysis of change scores (Senn 2006; Vickers & Altman 2001), and cLDA is its mixed-model form. With complete data and one follow-up the two give nearly the same treatment estimate.

**Regression to the mean.** A group that starts worse by chance has, on average, a baseline that was low partly through measurement noise, and noise does not repeat. Its follow-up therefore moves back towards the mean whatever the treatment does. The interaction compares changes, so it credits that movement to the group: a group that starts bad looks as if it improved, and a group that starts good looks as if it got worse. cLDA compares the groups at follow-up and lets the shared baseline absorb the chance difference, in proportion to how strongly baseline and follow-up are correlated. It is also more precise, since it does not estimate a baseline difference that randomisation says is zero.

**Lord's paradox.** The two analyses answer different questions and can disagree, sometimes in sign (Lord 1967). That is not a contradiction. The interaction asks whether the groups changed by different amounts; cLDA (like ANCOVA) asks whether subjects with the same baseline end up differently. **With randomisation the second question is the causal one**, and both estimate the same treatment effect when the baselines really are equal. **Without randomisation** — intact groups, patients against controls, older against younger — the baseline difference is real and part of what is being compared. Constraining it away then biases the result, and cLDA is the wrong model: use the Time × Group interaction.

**Drop-outs.** A subject measured at baseline only still contributes: to the shared baseline mean, and through the random effects to the precision of the rest. cLDA uses every observation under the assumption that the missing follow-ups are missing at random (MAR) given what was observed, the assumption every likelihood-based mixed model makes. ANCOVA on complete cases drops such subjects and, unless they are missing completely at random, is biased where cLDA is not. `Summary.txt` reports how many subjects have a baseline only.

**What kbstatpy reports.** The ANOVA has two rows. *Time* tests change from the common baseline, with the follow-up means averaged over the groups. *Time:Group* tests the group differences at all follow-ups jointly, on (G − 1) × T degrees of freedom for G groups and T follow-ups: the treatment effect. The post-hoc tables give each group contrast at each follow-up (`Posthoc_Group_by_Time`) and each group's change from the shared baseline (`Posthoc_Time_by_Group`), as ratios with CIs under a log or logit link. Both appear in `Summary.txt`. At baseline there is no group comparison, since there is one estimate, and the plots show that one estimate in both groups beside their own raw data.

**Further factors (strata).** A factor crossed with Time and Group, such as the joint at which a torque was measured, enters as a stratum: `x = 'Time, Group, Joint'`. The baseline is then common to the groups *within* each joint, since randomisation makes them equal there too, and the treatment effect may differ between joints. The model is `y ~ Time*Joint + Time:Group + Time:Group:Joint`, without a Group or Group:Joint term, fitted as one cell factor (`pre:ankle`, …, `post:A:ankle`, …). The ANOVA adds *Joint* (averaged over time and group), *Time:Joint* and *Time:Group:Joint*, which asks whether the treatment effect differs between joints; *Time:Group* is then the effect averaged over the joints. The post-hoc tables are given within each joint. kbstatpy takes as the group the one factor besides Time that never varies within a subject (randomisation assigns a subject to one group; a joint is measured within subjects). If several do, e.g. a randomised Group and Sex, the group must be named, `'Time: pre; group: Group'`, and the other one becomes a stratum: a common baseline within each sex.

**When not to use it.** Without randomisation (above). When the "baseline" is already affected by the intervention, for example a measurement taken after assignment. And when the question really is about change itself, for instance whether a waitlist group improves on its own, which the Time × Group table answers directly.

### Contrast coding: effects coding (`contr.sum`)

Categorical predictors are coded using **effects coding** (sum-to-zero contrasts, `contr.sum` in R).

With effects coding each coefficient represents a deviation from the **grand mean** across all levels. The alternative — treatment coding (`contr.treatment`, R's default) — codes each level as a deviation from a chosen reference level, making all coefficients dependent on that arbitrary choice.

Effects coding is a prerequisite for Type III sums of squares to be well-defined (see [Sums of squares: Type III](#sums-of-squares-type-iii)). With treatment coding, Type III main-effect tests change depending on which level is chosen as the reference — a known pathology. With effects coding the tests are invariant.

### Sums of squares: Type III

The ANOVA table uses **Type III sums of squares**. Each effect is tested conditional on all other effects in the model, including higher-order interactions.

**Type II** tests each main effect after all other main effects but ignoring interactions that contain it. This gives slightly more power when interactions are truly absent, but it becomes inconsistent when interactions are present: the main-effect test no longer corresponds to a meaningful hypothesis.

**Type III** is the correct choice whenever interactions are included in the model (which is the default in kbstatpy). If a model has no interaction terms, Types II and III are identical for every effect — regardless of coding or balance, since each main effect is then tested against the same set of remaining terms either way — so there is no scenario where switching to Type II would be an improvement.

Type III + effects coding is a coherent, principled pair. MATLAB's `fitglme` uses the same combination.

> **Caution:** when an interaction is significant, marginal main-effect estimates from `emmeans` average over the other factor. Main effects should be interpreted cautiously in that case — the interaction result is the primary finding.

### Random effects: variance components, tests and per-group estimates

A mixed model estimates more than its fixed effects. Each random term has a variance, and the question a study is often really about is one of those variances: do subjects respond differently to a treatment, or is what looks like an individual response just the difference between one recording and the next? kbstatpy reports the variances for every mixed model, tests them on request (`random_test`), and gives the per-group estimates behind them (`random_estimates`). Demo 26 goes through all three on a simulated insole study.

#### Variance components

`Summary.txt` (VARIANCE COMPONENTS) and `RandomEffects.csv` give each random term's variance and SD, read from `VarCorr`. For a normal model they are on the scale of y and the residual is σ². For a GLMM they are on the **link scale**: with a log link, a term with SD 0.05 moves the response of a group one SD above average by a factor exp(0.05) = 1.051, i.e. +5.1 % (`SD_percent` = 100 (exp(SD) − 1); one SD below is −4.9 %).

A share of the variance needs a residual on the same scale. Where the family has one that does not depend on the mean, kbstatpy adds it (Nakagawa, Johnson & Schielzeth 2017): for the gamma with log link, the variance of log y around its mean, trigamma(1/σ²), with σ glmmTMB's coefficient of variation (their lognormal approximation log(1 + σ²) is close for small σ); for the binomial, the variance of the latent logistic (π²/3) or normal (1) the link implies. For Poisson, negative binomial, beta-binomial and Tweedie the link-scale residual varies with the mean, and with a dispersion model it varies by cell, so these models get the variances without shares or ICC.

The ICC is given only where the random part is intercepts and its wording fits: nested raters or occasions, crossed raters. A term that crosses the subject with a fixed factor (`subject:condition`) describes individual responses, not a level of measurement, and kbstatpy gives the shares instead.

#### Testing a random term: the boundary problem

`random_test = 'subject:condition'` refits the model without that term and compares the two by likelihood ratio, LR = 2 (logL_full − logL_reduced). The question it answers: **does the grouping factor vary beyond what the other terms already explain?** For `subject:condition`, does each subject's condition effect differ from the population's by more than the recording-to-recording noise (`measurement`, one term per continuous recording) and the stride-to-stride residual would make it appear to?

The reduced model is fitted on the same rows. lmer fits are compared by REML: the fixed part is the same in both models, so the REML likelihoods are comparable, and REML does not bias the variances down the way ML does (`lmerTest::ranova` does the same; `anova(m0, m1, refit = FALSE)` agrees). A model left with no random term is fitted by `lm`, whose REML likelihood is comparable. glmmTMB fits are ML, as they always are.

The null hypothesis, variance = 0, lies on the boundary of the parameter space: a variance cannot be negative. The usual theory, LR ~ χ²(df), assumes the null is inside the space and does not hold. For one variance the LR is 0 in half of the samples under the null (the estimate would have been negative and stops at 0) and χ²₁ in the other half: a 50:50 mixture of χ²₀ and χ²₁ (Self & Liang 1987; Stram & Lee 1994). The correct p is half the naive one. `RandomTest.csv` reports both: `p_naive` from χ²(df), conservative, and `p` from the mixture.

Several terms can be dropped together, `'subject:condition + subject:condition:speed'`, which asks whether subjects respond individually at all, whatever form the response takes. For k variances tested at 0 the null is the chi-bar-square mixture Σ C(k, j) 2⁻ᵏ χ²ⱼ, j = 0 … k: for k = 2, ¼ χ²₀ + ½ χ²₁ + ¼ χ²₂. That is exact when the k variances are estimated independently of each other and an approximation otherwise; the naive χ²(k) p is always conservative. A term with correlation parameters (a correlated random slope) has a more complicated null, mixing boundary and interior parameters; there kbstatpy reports the naive p only and leaves `p` empty.

A significant term does not say how large the individual differences are. The variance does: `share` in the test table, and the SD in VARIANCE COMPONENTS, on the scale of the effect.

#### Per-group estimates: BLUPs and shrinkage

`random_estimates = 'subject:condition'` exports the conditional modes (for a normal model, the BLUPs) of that term: for each subject and condition the best prediction of its random effect given the data, with its conditional SD (`ranef(condVar = TRUE)`) and an interval of ± z SD.

For a term that crosses the subject with fixed factors, kbstatpy also forms each subject's **own contrast**: the fixed contrast plus the difference of that subject's modes, e.g. ps − ws for subject P03 = (fixed ps − ws) + (mode P03:ps − mode P03:ws), plus the `subject:condition:speed` modes and so on wherever the term exists. Factors the contrast interacts with, in the fixed part or in a random term with the subject, become `by` levels (one contrast per speed); others are averaged as in the EMMs. Terms indexed by something else (`measurement`, `subject:date`) are treated as noise around the subject's response and left out. The SE is a prediction-error SE from the joint covariance of the fixed effects and the modes: for glmmTMB TMB's joint precision matrix (the cell values and SEs equal `predict(se.fit = TRUE)`), for lmer Henderson's mixed-model equations at the estimated variances. Both count the uncertainty of the fixed contrast as well as of the subject's deviation from it. Contrasts of each subject are drawn as a forest plot, with the fixed contrast dashed.

Three things to keep in mind when reading them:

- **They are shrunk.** A mode is the data's deviation pulled towards 0, the more strongly the less data the group has and the smaller the term's variance compared with the noise. Their spread is therefore smaller than the true spread of the responses; the variance of the term is the estimate of that spread, not the SD of the modes.
- **An interval that excludes 0 is not a significance test for that subject.** The interval is a prediction interval under the model, which assumes the responses come from a normal distribution with the estimated variance. Counting subjects whose interval excludes 0 neither estimates the number of responders nor tests anything; with 12 subjects and a real variance, some will exclude 0 by chance and some real responders will not.
- **They are only as good as the variance.** If the term's variance is estimated at 0, all its modes are 0, whatever the data say per subject. Whether subjects differ is the test of the variance; the modes describe them once that question is answered.

#### Do individual responses replicate?

`replication = 'date'` asks the question in its most direct form. When the same conditions were measured twice (two sessions, two weeks apart), each subject's contrast (ps / ws) is computed separately in each session and the two are plotted against each other, one dot per subject. If subjects respond individually and stably, a subject with a strong response in the first session has one in the second, and the dots follow the diagonal; if the "responses" are measurement noise, the dots form a shapeless cloud. The Pearson r across subjects (on the log ratios under a log link) measures it, with n = number of subjects, and its p is a valid test of "the individual responses replicate", so it carries significance stars.

Each contrast is formed within one session, so whatever shifts a subject's whole session cancels from it, and the two sessions share no measurement: their noise is independent, and the correlation comes from the stable part of the response only. Under the mixed model, r estimates the reliability of the individual response, var(response) / (var(response) + var(noise of a one-session contrast)). It complements `random_test`, which uses every measurement and is the more powerful test, with a picture that needs no model to read. Pairs measured in one session only (bs in Demo 26) are left out. Its p is not corrected across panels (speeds); the stars are per panel.

#### Why per-subject significance counts on repeated cycles mislead

A common analysis of gait or movement data takes each subject's recording in condition A and in condition B, each with dozens or hundreds of cycles, and runs a t-test per subject on the cycles. "10 of 12 subjects responded significantly." The test compares the difference between two recordings with the scatter of cycles **within** a recording. But two recordings differ by more than their cycles' scatter would suggest even without any treatment: the insole is put on again, the sensor sits a little differently, the subject walks a little differently that day. With 100 cycles per recording, the SE of a recording mean is a tenth of the cycle SD, and a recording-to-recording difference of that size is "significant". Demo 26 shows it directly: two recordings of the same insole, two weeks apart, differ "significantly" in about as many subjects as two different insoles do.

The cycles are pseudo-replicates of the recording (see [Several trials per condition](#several-trials-per-condition-pseudo-replication)). The unit of replication for a subject's response is the recording, and a design that answers the question has repeated recordings per condition. The mixed model separates the levels: stride (residual), measurement (`measurement`, one continuous recording), subject-by-day (`subject:date`), and the individual response (`subject:condition`). The individual responses exist if their variance exceeds 0 beyond the recording noise, which is what `random_test` tests, and their size is that variance.

### Model structure, and why kbstatpy will not pick one for you

`options.x = 'group, eyes, limb'` fits every interaction among those factors that the design can support, because `options.interaction` defaults to `'auto'`. The alternative, `interaction = ''`, fits an **additive** model, and that is emphatically not a neutral choice: it asserts that each factor's effect is the same at every level of the others, and the post-hoc contrasts then come out identical in every cell because the model forbids them from differing. `Summary.txt` names the structure under MODEL INFORMATION, and the post-hoc table blanks the repeated values and says why.

Additive was the default up to version 1.21.0, and the reason it is not any more is worth stating, because it is the same reason the caution above exists. On a three-factor dataset from a real study, the additive fit reported the group difference as `p = 1.5 × 10⁻⁸` and identical in all four cells of limb × eyes. Fitting the interactions the design supports showed a significant `group:eyes` interaction (`p = .0095`) and four cells that differ substantially, one of them with no group difference at all (`p = .20`). The additive model had not merely lost power; it had reported a uniform effect that the data contradict. An untested assumption of no interaction is still an assumption, and making it silently is worse than testing it.

What `'auto'` does *not* do is choose between structures by fit. It fits every interaction the design can estimate and nothing more, which is a decision about the design, not about the response — see [Describing the structure instead of listing the terms](#describing-the-structure-instead-of-listing-the-terms). Which structure is best supported by the data is a separate question, and `options.model_comparison` will report maximum-likelihood AIC and BIC for a ladder of them (additive, all two-way, full factorial), with the random effects held fixed so only the fixed effects vary. With `formula` the fitted model is refitted by maximum likelihood beside the ladder and matched to it by likelihood rather than by the formula's text. That matters because R does not read formulas literally: `a + a:b` is coded as `b` nested within `a`, which spans the same columns as `a * b` and gives the same fit, so it is marked as the full-factorial rung ("same fit"). A fixed part equal to none of the rungs, such as `a * b + c`, is listed as its own row, *your formula*, so the comparison always contains the model actually fitted. Demo 22 shows all of these cases on ToothGrowth and npk. Covariates (`options.covariate`) and an offset enter every rung unchanged.

The cost of the richer default is degrees of freedom, and it grows quickly with the number of factors (see the table below). Where an interaction is genuinely implausible or the sample is too small to carry it, say so explicitly with `interaction = ''` or an order limit such as `interaction = 2`, and `Summary.txt` will record the structure you chose.

#### Describing the structure instead of listing the terms

`options.interaction` also accepts a description of the structure, which kbstatpy expands into terms: an integer `n` for every interaction up to that order (R's `(A+B+C)^n`), `'all'` for the full factorial, `'auto'` for every interaction the design can support. `'all'` and an order cross the covariates with the factors, since asking for them is asking for the full structure. `'auto'` crosses the factors only: a covariate is often a nuisance adjustment, and the ANCOVA convention keeps it additive unless an interaction is asked for. Generated terms such as the z² of `z^2` stay additive under every keyword; the plain z is crossed. Covariates are centred by default (`scale_covariates`), so their main effects in such a model are slopes at the mean of the others. The number of terms grows quickly, which is why the order is a number rather than a set of words:

| factors | additive | ≤ 2-way | ≤ 3-way | ≤ 4-way | full factorial |
|---|---|---|---|---|---|
| 3 | 3 | 6 | 7 | | 7 |
| 4 | 4 | 10 | 14 | 15 | 15 |
| 5 | 5 | 15 | 25 | 30 | 31 |
| 6 | 6 | 21 | 41 | 56 | 63 |

**`'auto'` is not model selection, and the distinction is worth being precise about.** Whether a term is estimable depends on *which cells were observed* — a property of the design matrix — and never on the response values. A term whose cells are empty cannot be estimated whatever the data say, so leaving it out is forced rather than chosen, and no p-value is affected by the decision. That is categorically different from choosing a structure by AIC, which consults the likelihood and therefore the response; `options.model_comparison` does that, and consequently reports rather than chooses — see the section it sits in, [Model structure, and why kbstatpy will not pick one for you](#model-structure-and-why-kbstatpy-will-not-pick-one-for-you).

Nothing is being dropped that would otherwise have been fitted, either. Given an unestimable term, `lme4` already removes it — `fixed-effect model matrix is rank deficient so dropping 1 column / coefficient` — and before this option existed the fit then succeeded while the ANOVA died inside R with a message about mismatched column counts, naming neither the term nor the cells. The choice is between dropping the term deliberately and reporting it, or having it dropped silently and crashing afterwards.

**Only wholly unestimable terms go.** A term's estimable degrees of freedom are the rank the model matrix gains by adding it; its nominal degrees of freedom are the columns it adds. Where the two differ the term is *partially* estimable, and it is kept:

| design | A:B nominal df | estimable df | |
|---|---|---|---|
| 2 × 2, one empty cell | 1 | 0 | wholly unestimable — dropped |
| 3 × 3, one empty cell | 4 | 3 | partially estimable — kept |
| 3 × 3, two empty cells | 4 | 2 | partially estimable — kept |

In the 3 × 3 case the interaction still carries three testable contrasts. Removing the whole term to tidy away one aliased column would discard estimable information that nothing requires us to lose, so the term stays, R drops the redundant column, and `emmeans` marks the unreachable cells non-estimable.

A partially estimable term leaves two marks in the ANOVA table, both from `emmeans::joint_tests` and both easy to misread as faults. A term whose df1 was reduced because some of its contrasts are not estimable is flagged `e` in the note column: its F-test is a valid test of the contrasts that remain, on the df shown, but not of the full term a complete design would give. And degrees of freedom that are testable yet belong to no single term appear in a row labelled `(confounded)` — effects the design cannot separate. That row is not a test of any interpretable hypothesis and is normally not reported; it is shown so the degrees of freedom account for themselves. `Summary.txt` explains both whenever they appear, because emmeans' own one-line legend does not survive into the table.

`Summary.txt` reports the structure requested, the terms actually fitted, and every term dropped with the empty cells responsible. In a multi-`y` run different dependent variables can legitimately end up with different structures, because their missing-value patterns differ — which is exactly why the fitted structure is stated per outcome rather than left to be inferred from an absent ANOVA row.


It stops at reporting, deliberately. Selecting a structure by AIC and then quoting the selected model's p-values, confidence intervals and effect sizes treats a model chosen *from* the data as though it had been specified in advance, and the inference is no longer valid. Simulated 300 times on data containing no interaction whatsoever: a pre-specified test of a given interaction was significant 5.0% of the time, exactly nominal, while a search over this ladder retained an interaction 30.7% of the time and reported it at p < 0.05 in 13.0% of runs. Selection also biases the retained term's effect size upward, and an AIC gap below about 2 is noise being read as a decision.

The table is followed by a reading of itself, because the error people make with an AIC column is treating any gap as a result. Structures within 2 AIC of the best are reported as indistinguishable (Burnham & Anderson's rule of thumb), and among those the smallest is named -- parsimony, not a verdict. Where that is the structure already fitted, the note says there is nothing to change; where it is not, the recommendation carries the caveat that p-values from a structure chosen this way are optimistic and that the choice should be disclosed.

For a factorial design the question usually needs no search at all: fit the full model and read its interaction tests, which are pre-specified and correctly calibrated.

### Information criteria are computed by maximum likelihood

Gaussian LMMs are fitted by REML, which is what the Kenward-Roger and Satterthwaite machinery above is derived for, and which estimates the variance components with less bias. But a REML likelihood is computed on residual contrasts that depend on the fixed-effect design matrix, so **REML AIC, BIC and logLik cannot be compared between models with different fixed effects** — which is exactly the comparison anyone running two variants of an analysis will make. On one real dataset the REML values read -820.6 for the additive model against -780.5 for the full factorial, an apparently decisive win, where the honest maximum-likelihood values are -857.1 and -857.3: a tie.

kbstatpy therefore reports AIC, BIC and logLik from a maximum-likelihood refit, and says so beside them, while every estimate, standard error and test still comes from the REML fit. Switching the fit itself to ML is not an option: `pbkrtest` refuses outright ("Kenward-Roger's method is only available for REML model fits"). GLMMs are unaffected, since `glmmTMB` already fits by maximum likelihood.

### Degrees of freedom: Kenward-Roger and Satterthwaite

The denominator degrees of freedom for the fixed-effect tests are controlled by the `df_method` option (default `'auto'`). The **same method is used for the omnibus ANOVA F-tests and the post-hoc contrasts alike**, so the two strata are always consistent, and the method actually used is reported in `Summary.txt` (under MODEL INFORMATION and beside the ANOVA and post-hoc tables).

#### Linear mixed models (LMMs, `distribution = 'normal'`)

With `df_method = 'auto'` an LMM uses the **Kenward-Roger** method when the R package `pbkrtest` is installed, and **Satterthwaite** otherwise. Both yield finite, data-adaptive df that account for the random-effects structure. Kenward-Roger additionally inflates the fixed-effect covariance matrix to reflect the uncertainty in the estimated variance components, which makes it better calibrated at small sample sizes and **exact on balanced classical designs**: it reproduces the integer df and F-statistic of the corresponding ANOVA / t-test (see Demos 2 and 4). Satterthwaite shares that exactness for single-error-stratum balanced cases but is otherwise an approximation. Both are implemented via R's `lmerTest`, `pbkrtest`, and `emmeans`.

You can override the choice with `df_method = 'kenward-roger'`, `'satterthwaite'`, or `'asymptotic'` (Wald z, `df = Inf`). A request that is not available for the fitted model or dataset — Kenward-Roger without `pbkrtest`, a small-sample method on a GLMM, or a KR computation that fails on a degenerate fit — emits a warning and falls back, recommending valid alternatives (including `'auto'`).

##### Large fits

`emmeans` will not compute finite-sample df above its own observation caps (`pbkrtest.limit` and `lmerTest.limit`, both 3000 by default): past that size it silently returns asymptotic `df = Inf` instead. kbstatpy raises both caps to the size of the fit, so an LMM of any size is tested by the method it reports. Before kbstatpy 1.16.0 it did not, and **every Gaussian LMM fitted on more than 3000 rows was tested by Wald z while `Summary.txt` reported Kenward-Roger or Satterthwaite** — see the changelog for what to re-run.

Kenward-Roger is the expensive one. Its cost grows as roughly `n^2.5` where Satterthwaite's is flat, and its small-sample correction has less and less left to correct as the variance components become precisely estimated. On a 12-subject, three-factor repeated-measures design (a random intercept, the full factorial) the two methods compare as follows:

| observations | Kenward-Roger | Satterthwaite | largest relative difference in p |
| --- | --- | --- | --- |
| 500 | 0.18 s | 0.07 s | 1.1 × 10⁻¹ |
| 1 000 | 0.12 s | 0.06 s | 5.6 × 10⁻⁴ |
| 3 000 | 0.84 s | 0.06 s | 3.0 × 10⁻⁴ |
| 5 000 | 2.6 s | 0.06 s | 9.0 × 10⁻⁵ |
| 12 000 | 23 s | 0.06 s | 1.2 × 10⁻⁴ |
| 18 589 | 80 s | 0.07 s | 1.1 × 10⁻⁴ |

So the methods part company below about a thousand observations, which is where Kenward-Roger earns its reputation, and are interchangeable for practical purposes above it. That convergence is not merely a matter of the denominator df being large: in the same data a purely **between-subject** factor, whose df stay at 10 however many rows are added, still receives identical df and p from both methods at `n` = 18 589, because 18 589 rows pin down the random-intercept variance whether or not they inform that particular contrast. The hardest case tested, a **random slope** `(1 + condition | subject)` at `n` = 8 000, is where they differ most at scale, and even there it is 11.10 df against 11.16 and p-values 2.4 % apart, which is well short of changing an inference.

`kr_max_obs` is therefore a **cost threshold, not a statistical one**: its default of 5000 sits at the knee of the cost curve (2.6 s there against 23 s at 12 000 and 80 s at 18 589, multiplied by every dependent variable in the run) and keeps a wide margin above the size at which the two methods converge, so `'auto'` errs towards the more conservative method wherever that is cheap. `Summary.txt` names whichever was used. An explicit `df_method = 'kenward-roger'` is honoured at any size, with a warning about the cost, and `kr_max_obs = 0` removes the cap for `'auto'` as well.

These timings are from one machine and one model family; a fit with a heavier random-effect structure will sit higher on the curve. `kr_max_obs` exists so that the trade-off can be moved rather than argued about.

#### Choosing between the positive-continuous families

Gamma, inverse Gaussian and Tweedie all suit a positive, right-skewed outcome, and they differ in how fast the variance grows with the mean: Var ∝ μ² for gamma, μ³ for inverse Gaussian, and μ^p with *p* estimated for Tweedie. An outcome whose spread grows faster than the mean but slower than the mean squared — a range or an amplitude often behaves this way — sits between the fixed rungs, and both neighbours misfit it in opposite directions: Gaussian leaves the fan in residuals-versus-fitted, gamma over-corrects it. `'tweedie'` estimates *p* rather than assuming it, and `Summary.txt` reports the estimate, because a *p* landing next to a neighbour says the simpler family would have served.

A variance-stabilising transform is the alternative, and often the cleaner one: for Var ∝ μ^p the transform is y^(1 − p/2), so `options.y_transform = 'y**0.4'` suits p ≈ 1.2. It flattens the residual plot exactly, at the cost of reporting on a scale harder to describe than a log. (`^` is accepted for exponentiation in `y_transform`, as in R.)

Note also that `glmmTMB` defines no deviance residuals for Tweedie, so the structure diagnostic panels use Pearson residuals instead; `Summary.txt` says which were used.

#### Generalised linear mixed models (GLMMs, any other distribution)

The Kenward-Roger and Satterthwaite machinery is **only defined for LMMs**. It is derived for the Gaussian LMM, where an exact t-reference distribution for fixed-effect contrasts is available; GLMMs have no exact small-sample t-distribution for their contrasts. For GLMMs, `emmeans` therefore falls back to **asymptotic (Wald) inference**, which yields `df = Inf` and chi-square tests, regardless of `df_method` (requesting a small-sample method on a GLMM warns and uses asymptotic inference).

This is mathematically correct behaviour, not a software error.

For comparison: MATLAB's `fitglme` also does not support these small-sample methods for GLMMs. Instead it uses the finite approximation `df2 = n − p`, where `n` is the number of observations and `p` is the number of fixed-effect columns. Both are approximations; the asymptotic `df = Inf` method used in kbstatpy is the more principled one because the Wald statistic for a GLMM contrast is asymptotically chi-square — its natural reference distribution — whereas `n − p` is a finite-sample fudge factor with no exact justification for non-Gaussian likelihoods.

There is one place the `df = Inf` cannot be used directly: the **standardized effect sizes** of a GLMM. On the link scale there is no residual SD to standardise by, so the pairwise SMD and the partial η² are derived from the contrast's `F = t²` via `d = 2·√(F/df)` and `η² = F/(F + df)`, and both need a *finite* df — at `df = Inf` they collapse (`d → 0`, `η²` undefined), which is uninformative. kbstatpy therefore computes the asymptotic post-hoc effect sizes with the residual df `n − p` in the denominator, exactly the `fitglme` convention above, so they are non-zero and comparable to the preceding MATLAB analyses (for a Gaussian model the SMD is Cohen's d proper, see [Effect size and CI of the difference](#effect-size-and-ci-of-the-difference), and only η² needs a df). This affects only the descriptive effect-size columns; the tests themselves still use the principled asymptotic `df = Inf`. Because `n − p` treats the repeated within-subject observations as independent it overstates the degrees of freedom, so these effect sizes are somewhat **liberal** (approximate upper bounds) and should be read as rough magnitudes. `Summary.txt` flags this beside the post-hoc table.

#### Effect-size labels

The **verbal effect-size labels** in the `effectSize` columns translate partial η², Cohen's d and the correlation coefficients (Pearson r, Spearman ρ) into words, against Cohen's small / medium / large values: η² 0.01 / 0.06 / 0.14, d 0.2 / 0.5 / 0.8, r and ρ 0.1 / 0.3 / 0.5. The ANOVA table is labelled from partial η², the post-hoc table from d (from η² for a GLMM, whose d is the liberal approximation above). The two can disagree for a within-subject factor: its partial η² leaves the between-subject variance out of the denominator, so it runs higher than for the same difference between groups (0.65 on the paired sleep data, against d = 0.83). Labels apply to the absolute value, a range includes its lower bound, and `Summary.txt` repeats the ranges for the measures it uses. `options.effect_labels` chooses between two readings of Cohen's values.

**`effect_labels = 'cohen'`** (default). The values are lower thresholds, as in most of the literature and in R's `effectsize` and `effsize` packages:

| Label | partial η² | Cohen's d | r, ρ |
|---|---|---|---|
| negligible | < 0.01 | < 0.2 | < 0.1 |
| small | 0.01 to 0.06 | 0.2 to 0.5 | 0.1 to 0.3 |
| medium | 0.06 to 0.14 | 0.5 to 0.8 | 0.3 to 0.5 |
| large | ≥ 0.14 | ≥ 0.8 | ≥ 0.5 |

**`effect_labels = 'centred'`**. Seven bins centred on the values, reproducing the MATLAB kbstat `effprint` scheme, and kbstatpy's only scheme up to version 1.48. "Small to medium" and "medium to large" sit at the midpoints between the values, each edge lies halfway between neighbouring centres, and the last halfway between "large" and 1:

| Label | partial η² | Cohen's d | r, ρ |
|---|---|---|---|
| very small | < 0.005 | < 0.1 | < 0.05 |
| small | 0.005 to 0.0225 | 0.1 to 0.275 | 0.05 to 0.15 |
| small to medium | 0.0225 to 0.0475 | 0.275 to 0.425 | 0.15 to 0.25 |
| medium | 0.0475 to 0.08 | 0.425 to 0.575 | 0.25 to 0.35 |
| medium to large | 0.08 to 0.12 | 0.575 to 0.725 | 0.35 to 0.45 |
| large | 0.12 to 0.57 | 0.725 to 0.9 | 0.45 to 0.75 |
| very large | ≥ 0.57 | ≥ 0.9 | ≥ 0.75 |

The centred scheme gives finer words, but they do not mean what a reader who knows Cohen's thresholds expects: d = 0.45 is already "medium" and d = 0.55 still is. Its top bins are also wide by construction: placing the last edge halfway to 1 suits η² and r, which cannot exceed 1, but makes "large" η² span 0.12 to 0.57; for d, which can exceed 1, the edge at 0.9 is a convention. Either way, a report that quotes the labels should name the scheme, or quote the numbers.

### GLMM engine: `glmmTMB` (not `glmer`)

All non-Gaussian GLMMs are fitted with `glmmTMB`, not `lme4::glmer`. This matters because the Wald inference above (and the `emmeans` post-hoc below) are only as good as the model's fixed-effect covariance matrix.

`glmer` is built around binomial and Poisson likelihoods, which have **no free dispersion parameter** (dispersion is fixed at 1). For the continuous families that *do* carry a dispersion — **Gamma and inverse Gaussian** — `glmer`'s profiled-deviance machinery estimates the dispersion poorly and returns a **mis-scaled covariance matrix**. The point estimates and the log-likelihood are correct, but the standard errors can collapse to a small fraction of their true size. Because every Wald quantity is built from those SEs, the result is silently catastrophic: omnibus chi-squares in the thousands, partial η² ≈ 1, and post-hoc p-values of essentially zero — for effects that are not actually significant. (We observed exactly this: a Gamma fit with a true `p ≈ 0.27` reported `p ≈ 0` with SEs ~100× too small, while a likelihood-ratio test — which never touches the covariance — gave the correct answer. The fit also tripped a convergence warning.)

`glmmTMB` estimates the dispersion as an **explicit parameter** and computes the covariance from a proper (automatic-differentiation) Hessian, so the standard errors are correct and the Wald omnibus, the post-hoc comparisons, and the EMM confidence intervals are all reliable **and mutually coherent** (the omnibus and the pairwise tests agree). It supports every family kbstatpy exposes (binomial, Poisson, Gamma, inverse Gaussian) and handles random slopes natively. For binomial and Poisson the two engines agree (no dispersion to misestimate); the switch is what makes the continuous-dispersion families trustworthy. Gaussian LMMs are unaffected — they continue to use `lmer`/`lmerTest` so the Kenward-Roger / Satterthwaite degrees of freedom above are preserved.

**Non-convergence.** When glmmTMB's optimizer stops without converging, or its Hessian is not positive definite, the standard errors and every test built on them cannot be trusted. Since 1.59.2 `Summary.txt` then opens, right after the formula, with `WARNING: THE MODEL DID NOT CONVERGE` and the reason; before, only a console warning said so. A common cause is a dispersion formula that the data cannot support, such as `dispersion` by condition with one value per subject and condition: one condition's spread collapses to zero and the random intercept fits its values exactly.

### Post-hoc comparisons: `emmeans`

Post-hoc pairwise comparisons are computed via R's `emmeans` package (estimated marginal means). This correctly averages over the random-effects structure and accounts for unbalanced designs.

By default comparisons are run on the first fixed-effect factor. `options.posthoc_compare` selects one or more factors to compare instead (each gets its own `DataPlots_<var>` and `Posthoc_<var>`). These comparisons are **conditional (per cell)**: a factor's levels are compared *within each combination of the other factors* rather than marginally, so each facet panel carries its own brackets and the result can differ across panels (e.g. two doses may differ significantly under one supplement but not another). Per-cell p-values are corrected within the cell by default; `options.posthoc_family` widens that family (see below). This is the kind of within-cell contrast a significant interaction calls for — see the caution above about interpreting marginal main effects when an interaction is present. For reference, `Posthoc_<var>.csv` also includes a **marginal block** (every conditioning column set to `any`) giving the comparison averaged over the conditioning factors; this appears in the table only — the plot brackets stay per-cell.

P-value adjustment defaults to **Holm's step-down method** (`posthoc_correction = 'holm'`), which controls the family-wise error rate and is uniformly more powerful than Bonferroni.

#### What counts as a family (`posthoc_family`)

A family-wise correction controls the probability of at least one false positive *within a family*. The method says how to correct once the family is fixed; it does not say what the family is. That has never had a formal definition — it is a judgement about which tests jointly support one conclusion — so kbstatpy makes it an explicit option rather than an inherited default.

`posthoc_family = 'cell'` (the default) treats each cell as its own family, matching `emmeans`, whose documentation states that the adjustment "always is applied *separately* to each table or sub-table that you see in the printed output". **This has a consequence that reads like a bug.** When the compared factor has two levels there is one contrast per cell, a family of one admits no adjustment, and `pCorr` comes back equal to `p` in every row — while the conditional cells, which are several distinct tests shown side by side, are not corrected for one another at all. The numbers are right for the family that was defined; the family was just narrower than the table looks. `Summary.txt` therefore reports the family scope and the number of comparisons in each family, so a correction that could not act says so rather than being inferred from the method name.

The two wider scopes:

| `posthoc_family` | Family | Use when |
|---|---|---|
| `'cell'` (default) | Each cell separately | Simple effects read one at a time; gated by a significant interaction |
| `'pooled'` | All conditional contrasts as one | The same question asked in each cell, read jointly |
| `'cross'` | Within each cell, then Bonferroni across cells | `posthoc_correction` is an exact within-family method |

`'cross'` exists because `'tukey'`, `'mvt'`, `'dunnettx'` and `'scheffe'` are defined relative to the structure of one family (the number of means in it, the correlations among its contrasts) and have no pooled form. Holding each of *k* cells to α / *k* controls the union at α by a Bonferroni argument over families — which, unlike `emmeans`' own `cross.adjust`, needs no assumption that the cells are the same size. `'pooled'` requires a poolable correction (an R `p.adjust` method); asking for it with an exact method warns and falls back to `'cross'`.

Which of the two is stronger depends on the family size, not on taste:

- **One contrast per cell** (a two-level factor): the within-cell stage of `'cross'` is the identity, so `'cross'` degenerates to a plain Bonferroni over the cells. Step-down Holm on the pooled family beats it at the same family-wise level, so `'pooled'` is *uniformly* at least as powerful and kbstatpy warns if `'cross'` is chosen here.
- **Two or more contrasts per cell**: neither dominates. `'cross'` is stronger when the effects concentrate in one cell (that cell's own step-down does the work, then one fixed factor *k*), `'pooled'` when they spread across cells (the global step-down loosens fastest). No advice is offered, because none is correct in general.

The marginal (`any`) block is excluded from every family. It is the same test as that factor's ANOVA term, not an additional comparison, so correcting it against the cells would penalise a test twice for being reported twice.

A caveat that no setting can address from inside one model: this corrects within a single dependent variable. When several are tested in one run, `options.y_correction` corrects across them (see below), and `Summary.txt` states which of the two layers is in force.

For LMMs, `emmeans` reports t-ratios with Kenward-Roger or Satterthwaite degrees of freedom (per `df_method`, matching the omnibus). For GLMMs it reports z-ratios (asymptotic), which kbstatpy detects automatically.

For a single factor with only two levels there is exactly one pairwise comparison, so the post-hoc *test* is redundant with the omnibus: F = t², the same df and p-value, and the multiple-comparison correction is a no-op (see `posthoc_family` above, which decides whether the *conditional* comparisons are nonetheless corrected for one another). kbstatpy still reports it, because the post-hoc table is the only place the **effect estimate** appears — the between-group difference with its direction and 95 % confidence interval (and, under a log or logit link, the back-transformed ratio: a rate ratio, an odds ratio), and the SMD. The ANOVA says *whether* there is an effect and *how much variance it accounts for* (partial η²); the post-hoc says *by how much, in which direction, on the response scale* — usually the number one actually reports. So the redundancy is confined to the hypothesis test, not the information.

#### Effect size and CI of the difference

`SMD` is Cohen's d: the contrast estimate divided by the SD of y around the fixed effects, i.e. the square root of every variance component plus the residual, averaged over the observations (with a random slope the variance differs between cells). For a plain linear model that is the residual SD. The denominator is the same whether the comparison is between or within subjects, so the same difference gives the same d paired or unpaired; pairing shows up in the CI and the p-value, where it belongs. This holds for any number of levels and any random structure, and matches the d already given for the test of the mean.

Up to 1.40.0 the SMD was `2·|t|/√df`, which is d only for two independent groups. For a within-subject contrast df is about n − 1, so it came out near twice d_z: 2.71 on the paired sleep data, where d = 0.83. The ANOVA table showed the same number and no longer has an SMD column: a term with several levels is not one difference.

`diffCI` is the 95 % CI of the difference, from emmeans (in general the 1 − `alpha` CI, so with `alpha = 0.10` a 90 % CI that excludes 0 exactly when `p` < 0.10). It is **unadjusted**, and so goes with `p`, not `pCorr`. Holm, the default correction, has no compatible interval (emmeans substitutes Bonferroni without saying so), and `posthoc_family` re-corrects the p-values after emmeans, which its adjusted interval would not reflect. Under a log or logit link the contrast is a log ratio, and the table gives `ratio` (emm_1 / emm_2, or the odds ratio) with `ratioCI` instead. Under any other non-identity link, or with `y_transform`, the CI would be on a different scale from `diff` and none is given.

#### Confidence intervals of the ANOVA effects

A test says whether the data are compatible with no effect; it does not say how large an effect they are still compatible with. A non-significant interaction is therefore not evidence that there is none, and the output now gives an interval for every tested effect, so that this can be read off rather than inferred.

**Partial η² of every ANOVA term.** `Anova.csv` has `etaSqp_CI95_lower` and `etaSqp_CI95_upper` (at 1 − `alpha`, named accordingly). The interval inverts the noncentral F distribution: its bounds are the noncentrality parameters λ under which the observed F is the upper and the lower 2.5 % quantile, with the term's own df1 and df2, mapped to η² as λ / (λ + df2). This is `effectsize::F_to_eta2(..., alternative = "two.sided")` in R and works for any df1, so multi-df main effects and interactions included. Where the test is asymptotic (df2 = Inf), df2 is replaced by the number of observations, as for the point estimate, and the interval is as approximate as that is. Three things to know when reading it:

- It is two-sided, so the upper bound is the largest effect the data still allow. effectsize defaults to the one-sided interval [lower, 1], which matches the test but has no upper bound to report.
- A two-sided 95 % interval excludes 0 only when p < .025. A term with .025 ≤ p < .05 is significant while its interval reaches 0; the 90 % interval would match the test, and some authors report that instead.
- With F near or below 1 the interval can lie below the point estimate: η² is biased upwards in small samples, the interval is not. Such a term has an effect close to 0.

**Interaction contrasts.** η² says how much variance an interaction accounts for, not what it is. For every two-way interaction of factors, `Posthoc_interaction.csv` gives the interaction contrasts: for each pair of levels of A and each pair of levels of B, (a₁ − a₂ at b₂) − (a₁ − a₂ at b₁), the change in the A difference from b₁ to b₂, so that a positive value is an increase. The A difference keeps the direction of the other post-hoc tables; the `contrast` column writes each one out, e.g. `(restricted - normal)@D4 - (restricted - normal)@D1`. With SE, df, CI, t, p and `pCorr`, this is `emmeans::contrast(emmeans(m, ~ A * B), interaction = c("pairwise", "revpairwise"))`. Other factors are averaged over, as in the A:B row of the ANOVA, so for 2 × 2 levels the one contrast is that row's test (t² = F, same p) and its CI is the CI of the interaction effect in the units of y. Each term's contrasts form one family for `posthoc_correction`; the CI is unadjusted and goes with `p`, as `diffCI` does. Under a log or logit link the contrast is a log ratio of ratios and the table gives `ratio` and `ratioCI`, with `estimate` and `SE` on the link scale; `diff` is then the difference of differences of the response-scale means, which has no interval of its own.

Three-way and higher interactions are not broken down. Their contrasts are differences of differences of differences, which few readers can interpret, and the alternative, the A:B contrasts within each level of C, would not be the test of any ANOVA row. The three-way term has its η² interval in the ANOVA table; to look inside it, `split` by the third factor. With `baseline` (cLDA) there is no Time × Group interaction to contrast, and no table is written.

### Why estimated marginal means?

A **raw group mean** is the arithmetic average of all observations in that group. It is easy to compute and straightforward to interpret — but it is sensitive to every source of variation in the data, including imbalances that have nothing to do with the factor of interest.

An **estimated marginal mean (EMM)** is the group mean as predicted by the fitted model, after marginalising over (averaging out) all other terms in the model. Concretely, it is the model-predicted response for a given level of the factor of interest, evaluated at the mean of all covariates and with the random effects held at their mean (zero).

**When EMMs equal raw means.** In the simplest case — a balanced design, no covariates, no random effects, no transformation, identity link — the EMM for each group equals the raw group mean exactly. This is why Demos 1–4, which use fully balanced datasets with no covariates, show the EMM dot sitting in the centre of the violin.

**When EMMs diverge from raw means.** Any of the following causes a divergence:

- **Unbalanced cell sizes.** If one group has more observations than another, the raw grand mean is dominated by the larger group. The EMM weights each group equally regardless of sample size, giving the estimate that represents the population contrast rather than the sample composition.
- **Covariates.** If a numeric covariate is in the model and its distribution differs across groups, raw group means conflate the factor effect with the covariate effect. The EMM is evaluated at the covariate mean, isolating the factor effect at a common reference point.
- **Random effects.** The random effects are held at their mean (zero), so the EMM is the population-level fixed-effect prediction rather than a value tied to the particular subjects sampled. For an identity link this coincides with the marginal mean; for a non-linear link (see below) it is the value for a *typical* subject, not the population-averaged mean — `emmeans` does not integrate over the random-effect distribution unless bias adjustment is explicitly requested.
- **Non-linear link functions (GLMMs).** With a log link, the model works on the log scale. Back-transforming `exp(mean of log-scale estimates)` is not the same as taking the mean on the response scale — Jensen's inequality guarantees they differ whenever the transformation is non-linear. The EMM applies the inverse link to the model's linear prediction, whereas the raw mean ignores the transformation entirely; note that the back-transformed value is a typical-subject (median-like) quantity rather than the population-averaged mean.
- **Data transformation (`y_transform`).** Analogous to the link function case: the EMM is computed in the transformed space and then back-transformed, whereas the raw mean is computed directly on the original values.

**Why this matters for inference.** Post-hoc pairwise tests compare EMMs, not raw means, for exactly these reasons: EMMs represent the factor contrast that the model is actually testing, unconfounded by covariate distribution, imbalance, or link-function non-linearity. Reporting raw group means alongside model-derived p-values is potentially misleading — the p-value corresponds to the EMM contrast, not the raw mean difference.

**Visible in the data plots.** The white dot and CI bar in each panel show the EMM; the violin (or bar) shows the raw data distribution. A visible gap between the two is not an error — it signals that the model is adjusting for structure in the data that a simple group mean would ignore. See the [data plots section](#data-plots-violin-or-bar-plot) for the layer-by-layer description.

**Two CIs in `Statistics.csv`.** The table gives both estimates, each followed by its own 95% CI (1 − `alpha` in general, the columns then named by the level, e.g. `mean_CI90_lower`): `mean`, `mean_CI95_lower`, `mean_CI95_upper` is the raw mean with the normal-theory interval mean ± 1.96·SE (descriptive: no covariates, no model, symmetric even for skewed data); `emm`, `emm_CI95_lower`, `emm_CI95_upper` is the EMM with the model's interval, back-transformed to the response scale and therefore usually asymmetric. Report an EMM with its own CI. Before 1.50.0 the table had a single `CI95_lower`/`CI95_upper` pair placed after `emm`, but it was the raw mean's CI; an EMM quoted with it could lie outside its "interval".

### VIF and multicollinearity

**Variance Inflation Factor (VIF)** measures how much the variance of a regression coefficient is inflated due to collinearity with other predictors. For predictor *j*:

```
VIF_j = 1 / (1 − R²_j)
```

where R²_j is the coefficient of determination of a linear regression of predictor *j* on all remaining predictors. A VIF of 1 means no collinearity; values above 5 are generally considered concerning, and values above 10 indicate severe collinearity.

**Why it matters:** highly correlated independent variables do not violate any formal assumption of linear regression, but they do inflate standard errors, widen confidence intervals, and destabilise coefficient estimates — making it hard to interpret individual predictor effects. VIF flags this before it becomes a problem.

**When kbstatpy computes VIF:** for every fit with two or more numeric covariates. That means `options.covariate` in practice, since `options.x` is cast to factors before fitting and a factor's contrasts have no single variance to inflate — a numeric variable placed in `x` becomes a grouping factor with one level per distinct value, not a continuous predictor. `options.scale_covariates`, on by default, centres and scales those covariates. It changes nothing about the VIF, which is scale-invariant, and nothing about any test: a covariate that is not in an interaction has its coefficient and its standard error divided by the same number, and estimated marginal means are evaluated at the covariate means either way. What it changes is the conditioning of the optimisation, which matters only where an ill-scaled model would otherwise struggle to converge — it does not improve the fit in any statistical sense, the likelihood being identical. `Data.csv` keeps each covariate in its own units and adds the fitted z-scores beside it as `<name>_scaled`. Up to version 1.23.2 the calculation sat inside the correlation analysis and so ran only when `options.correlation` was set, which meant a model with severely collinear covariates could be reported without a word about it.

**Thresholds used:**

| VIF | Verdict | SE inflated by |
|---|---|---|
| < 5 | OK | < 2.2× |
| 5 – 10 | concerning | 2.2 – 3.2× |
| > 10 | severe | > 3.2× |

These are the conventional rules of thumb and have no distributional basis; O'Brien (2007) is the standard caution against applying them mechanically. The second column is the more useful reading, since the VIF is on the variance scale while inference happens on the standard-error scale: at a VIF of 5 the confidence interval is already more than twice as wide as it would be without the collinearity.

**Read it together with the sample size.** For an ordinary least-squares fit the standard error of a coefficient is exactly

```
SE(β̂_j) = (σ / s_j) · √( VIF_j / (n − 1) )
```

where `s_j` is the predictor's own standard deviation. Collinearity and sample size therefore enter the precision together, and the VIF alone cannot say whether a term is estimated well enough — that is why the reported table carries `n` beside it. Combining the two into a single index would not help: a large value could mean overlapping predictors, which calls for dropping one, or too little data, which calls for more of it, and the separate numbers distinguish the two.

The relevant count is not always the number of rows. A predictor that is constant within each subject is estimated from the subjects however many rows the data have, so the table reports the number of **independent** units next to `n`, along with whether the predictor varies within or between the grouping factor. In a repeated-measures design the difference is routinely an order of magnitude, and it is the difference between a collinear term that is still well determined and one that is not.

Every predictor is listed, worst first, in `Summary.txt` and in `VIF.csv`. The diagnostics figure has no room for a table and names only the flagged terms and the worst of them; a term in the severe band also raises a warning. A visual summary is embedded in the correlation scatter grid when `options.correlation` overlaps with the numeric predictors.

---

### Polynomial covariates: centring and lower-order terms

`covariate = 'z^2'` fits z + z², not z² alone, and builds the powers from z centred at its mean. Two separate reasons:

**The lower terms make the model independent of the zero point of the scale.** y = β₀ + β₂z² can only describe parabolas with their vertex at z = 0. For cadence in rpm that is a point far outside the data; for temperature it depends on whether the column is in °C or K, so the same measurements would give different fits and p-values. With z included, any shifted parabola is representable, since (z − c)² = z² − 2cz + c², and the fit no longer depends on the origin. The same holds for z³, which needs z² and z. It is the principle that keeps the main effects in a model with their interaction. Where theory really puts the vertex at zero (energy ∝ v²), `I(z^2)` fits the single term.

**Centring changes what the lower coefficients mean, not the model.** Predictions, residuals, the overall fit and the test of the highest power are identical with and without it. The coefficient of z, however, is the slope where the other powers vanish: at z = 0 uncentred, at the mean centred. On a simulated inverted U in cadence (peak at the mean, 85 rpm) the linear term's F was 1238 uncentred, the slope at 0 rpm, and 0.2 centred, the slope at the peak; both are correct, but only the second answers a question anyone asks, and the ANOVA table reports it. Centring also removes most of the correlation between z and z², which for z far from zero is near 1 and inflates the standard errors of the lower terms. The VIF of a power is computed against the predictors outside its own polynomial, since the correlation inside it is there by construction.

Transforms such as log, sqrt and fractional powers are applied to the raw values, which must be in their domain, and scaled afterwards; centring before them would take the log of negative numbers. Orthogonal polynomials (R's `poly()`) would be a third parametrisation, with uncorrelated terms but coefficients without a direct reading, and are not offered.

Estimated marginal means hold each term column at its mean. For a factor's EMMs in a model with a polynomial covariate this averages the curvature over the sample instead of evaluating it at the mean of z; differences between factor levels are unaffected unless the factor interacts with the polynomial, which kbstatpy does not support.

### Trend components of an ordered factor

`ordered = 'dose'` asks how the means of an ordered factor change along its levels without giving up the factor. Its k−1 degrees of freedom are split into orthogonal polynomial contrasts on the estimated marginal means, with R's `contr.poly(k, scores = positions)`: the positions are the labels' numeric values when they all parse as numbers, so unequal spacing is honoured, and ranks in `x_order` order otherwise. The linear contrast is rescaled to (p − p̄) / Σ(p − p̄)², which changes no test and makes its estimate the slope per unit of position; quadratic and cubic keep the orthonormal weights, whose estimates have no unit worth reading. Beyond the cubic the remaining components are tested jointly, since a quartic in five dose steps is rarely interpretable.

The decomposition is exact: in a balanced additive model the squared t of the components plus df × F of the remainder add up to (k − 1) times the factor's omnibus F, and with equal spacing the tests equal emmeans' own `"poly"` contrasts (both checked in `tests/test_ordered_trend.py`). The components answer focused 1-df questions and can be significant where the omnibus is not, for the same reason as the trend in [level-wise profile analysis](#level-wise-profile-analysis-demo-16). They are planned and orthogonal, so their p-values are not corrected.

This is not the same as entering the factor as a numeric covariate with `z^2`. That fits a curve and nothing else, two parameters instead of k−1, and gives up the per-level means and post-hoc comparisons; the trend components keep the means free and only read their pattern. With an interaction, the marginal trend averages over the levels of the partner factor, and the trend within each of its levels is reported beside it. For a GLMM the contrasts are on the link scale.

## Technical aspects

Implementation details and design decisions behind kbstatpy's data handling, visualisation, and output.

### Long vs. wide data format

kbstatpy fits data in **long format** (also called *tidy* format); wide data can be reshaped on reading with `options.wide2long` (below). Understanding the distinction is important because research data are often collected or stored in wide format, and importing wide-format data without reshaping it is a common source of errors.

**Wide format** encodes a categorical factor by spreading its levels across columns rather than storing them as values in a single column. This pattern appears in several common data collection scenarios:

- **Repeated measurements over time** — one column per time point:

  | Subject | Week_0 | Week_2 | Week_4 |
  |---|---|---|---|
  | S01 | 142 | 138 | 125 |
  | S02 | 155 | 160 | 148 |

- **Experimental conditions or groups** — one column per condition, with each subject measured under all of them:

  | Subject | Control | DrugA | DrugB |
  |---|---|---|---|
  | S01 | 12.3 | 9.1 | 8.4 |
  | S02 | 14.0 | 11.2 | 10.5 |

- **Body sides or anatomical locations** — one column per limb or sensor:

  | Subject | Left_knee | Right_knee |
  |---|---|---|
  | S01 | 142 | 138 |
  | S02 | 155 | 160 |

In every case the structure is the same: what should be a factor level (the time point, the condition, the side) has been promoted to a column name, and the table has one row per subject rather than one row per observation. This is compact and easy to read, but it hides the factor structure from any analysis tool that works on column names.

**Long format** places every observation on its own row, with separate columns for the grouping variables and the response. The first example above becomes:

| Subject | Week | score |
|---|---|---|
| S01 | 0 | 142 |
| S01 | 2 | 138 |
| S01 | 4 | 125 |
| S02 | 0 | 155 |
| S02 | 2 | 160 |
| … | … | … |

Each row is one observation. The variable `Week` is now an explicit column that can appear in `options.x`, be tested in the ANOVA table, and enter the model formula. The response `score` is a single column that can be assigned to `options.y`. The same transformation applies to any of the wide-format examples above: the column-name factor becomes a value in a new grouping column, and all the measurements collapse into one response column.

**Why the model requires long format.** The statistical model operates on individual observations: each row contributes one likelihood term. The model formula `score ~ week + (1 | Subject)` maps column names to model terms — it has no concept of "spread across columns". Wide format has no single response column and no explicit factor column for the grouping dimension, so there is nothing to assign to `options.y` and `options.x`.

**Converting wide to long in Python.** `pandas.melt()` is the standard tool:

```python
import pandas as pd

df_wide = pd.read_csv('data_wide.csv')   # Subject, Week_0, Week_2, Week_4

df_long = df_wide.melt(
    id_vars    = 'Subject',
    var_name   = 'Week',
    value_name = 'score'
)
df_long['Week'] = df_long['Week'].str.replace('Week_', '').astype(int)
df_long.to_csv('data_long.csv', index=False)
```

In R the equivalent is `tidyr::pivot_longer()`.

**Converting in kbstatpy: `wide2long`.** For the common case, kbstatpy does the reshape itself, right after reading the file:

```python
options.y         = 'score'
options.x         = 'Week'
options.wide2long = 'Week = (Week_0, Week_2, Week_4)'
```

The listed columns are stacked into one column named after `options.y`; with `options.y` empty it is called `value`, as in `pandas.melt()` and `tidyr::pivot_longer()`, and the log says so. Set `options.y` to a name that says what was measured, since it labels the y-axis, the tables and the results folder; a formula's left-hand side names it too. The default does not apply when `options.correlation` is set and `options.y` is empty, a run that asks for correlations only: those belong on the wide data, where each unit is one row, so `wide2long` is left out for them, and the run stops saying so. and the new factor `Week` takes the column names as its levels, in the order listed. Every other column (group, covariates) is repeated on each new row. Since the reshape comes first, every later step refers to the long data: `rename` relabels the new levels (`'Week: Week_0 -> 0, …'`), `x_order` orders them by their renamed names, and `constraints` and `split` may filter on them.

Each wide row is one unit measured several times, so the long rows of one unit are not independent. The unit must therefore enter the model as a random effect, or the repeated measurements would count as independent observations and the standard errors would be too small. When `options.id` is empty, kbstatpy creates a column `wide_row`, the row number of the wide file, and uses it as `options.id`. The name says where the grouping came from and does not presume the rows are subjects; a generic name such as `id` could also pick up an unrelated column of the same name. If the data already has a column `wide_row`, the run stops and asks for `options.id`. When `options.id` is set, that column is used, or created as the wide row number if the data does not have it. If the units are not the wide rows, e.g. one row per subject and session, set `options.id` to the column that identifies them (`'subject'`).

In a multi-y run, give one spec per dependent variable as a list, e.g. `['time = (a_pre, a_post)', 'time = (b_pre, b_post)']`; a single spec would stack the same columns for every y and is refused. **Several within-unit factors.** When the column names combine two or more factors, give one entry per factor, separated by `;`, each listing that factor's **levels**:

```python
options.wide2long = 'side = (L, R); time = (pre, post)'
```

| wide column | side | time |
|---|---|---|
| `L_pre` | L | pre |
| `L_post` | L | post |
| `R_pre` | R | pre |
| `R_post` | R | post |

The columns are every combination of the levels, joined by `_` in the order of the entries; for `pre_L` write `'time = (pre, post); side = (L, R)'`. With a single factor this is the same rule: the levels are the column names. The names are built from the levels, not split at `_`, so a level may itself contain one (`'side = (Left_knee, Right_knee); …'` finds `Left_knee_pre`). Each factor's levels are ordered as listed, also when a combination is missing; `x_order` overrides that. A combination without a column is reported with a warning and the design is analysed as incomplete; when none of the combinations is a column, the run stops. Names without a separator (`LeftPre`) or with another one (`L.pre`) are not supported; rename the columns, or reshape with `pandas.melt()` as above.

R users will know the same reshape as `tidyr::pivot_longer(cols, names_to = c("side", "time"), names_sep = "_")`, which splits the column names instead of building them.

### Wilkinson notation for model formulae

kbstatpy uses Wilkinson notation — the same formula syntax as R's `lme4` and `lm` — to specify statistical models. A formula describes the response variable, the fixed effects, and (for mixed models) the random effects.

**Basic structure:**

```
y ~ x1 + x2          # y as a function of two additive fixed effects
y ~ x1 * x2          # main effects of x1 and x2 plus their interaction (x1 + x2 + x1:x2)
y ~ x1 + x1:x2       # main effect of x1 and the x1×x2 interaction, but not the main effect of x2
```

The `*` operator expands to all main effects and their interaction. The `:` operator specifies an interaction term only, without implying the main effects. This makes it straightforward to include partial interactions (Demo 9).

**One departure from R: `^` on a single numeric variable is a power.** In R, `^` caps the order of a crossing, `(a + b + c)^2` being all main effects and two-way interactions, and on a single variable it is a no-op: `z^2` is `z`, so a squared term written that way silently disappears. kbstatpy reads `z^2` as the polynomial z + z² (see [Polynomial covariates](#polynomial-covariates-centring-and-lower-order-terms)), warns that it did so, and reports the formula actually passed to R. `(a + b)^2` keeps its R meaning, and `I(z^2)` its R meaning of exactly z².

**Random effects** are added in parentheses after a `|` separator:

```
y ~ x + (1 | id)          # random intercept per subject: each subject has their own baseline
y ~ x + (1 + x | id)      # random intercept and random slope: each subject has their own baseline and their own response to x
```

The left side of `|` specifies which terms vary by subject; the right side names the grouping variable. A random intercept `(1 | id)` accounts for the fact that repeated measurements from the same subject are correlated. A random slope `(x | id)` additionally allows each subject to respond differently to `x`.

**In kbstatpy**, the formula is assembled automatically from `options.y`, `options.x`, `options.id`, `options.slope`, and `options.interaction`. The `options.formula` field accepts a full Wilkinson formula string and overrides all of these when set, giving full control for non-standard model specifications.

#### Crossed and nested grouping factors

`options.id` takes more than one grouping factor, comma-separated, and reads them as **crossed** — one random intercept each, which is what `(1 | a) + (1 | b)` means in lme4:

```python
options.id = 'subject, session'    # y ~ x + (1 | subject) + (1 | session)
```

Crossed is right when the second factor's levels mean the same thing across the first: the same three test sessions, the same four raters, the same stimuli seen by everyone. It is wrong — and wrong in a way nothing complains about — when the second factor is a **replicate index whose labels are reused inside each subject**. Repetition 1 for subject A has nothing to do with repetition 1 for subject B, but `(1 | repetition)` asserts that it does, pooling every subject's first repetition into a single random effect. This is lme4's classic implicit-nesting trap, and it fits without error.

The nested spelling says what is meant, using lme4's own operators inside the name:

```python
options.id = 'subject/repetition'  # y ~ x + (1 | subject/repetition)
                                   #   = (1 | subject) + (1 | subject:repetition)
options.id = 'subject:repetition'  # that pair alone, no subject-level intercept
```

The same spellings work inside an explicit `options.formula`, as `(1 | subject/repetition)` or as the expanded `(1 | subject) + (1 | subject:repetition)`.

kbstatpy inspects the data and warns when a factor read as crossed has the shape of a nested one — every level of the outer factor containing the same set of inner levels — naming the nested spelling in the warning. It also warns when a crossed grouping factor has fewer than three levels: a variance component estimated from two groups is not estimable in any useful sense, and such a factor almost always belongs in the fixed effects instead.

**Nesting is not automatically the answer** for a replicate index that is not itself a fixed effect. Whether the blocks need a term of their own is an empirical question, and the fit answers it: an unsupported block term comes back as a variance component of exactly zero and a `boundary (singular) fit` warning from lme4, and adding it costs 2 AIC for no gain in likelihood. Where that happens, the single grouping factor is the better model and the inner factor belongs nowhere in the formula. Note also what the block term is *not*: a systematic shift between the repeats, such as learning or fatigue, is a fixed effect and belongs in `options.x`. Random intercepts are mean-zero by construction and cannot represent a consistent drift; `(1 | subject:repetition)` captures only run-to-run variability with no common direction.

Random slopes (`options.slope`) attach to the first grouping factor only. Repeating them on every factor multiplies the variance components and is rarely what a second grouping factor is there for; where it is wanted, `options.formula` writes it out explicitly.

#### Several trials per condition: pseudo-replication

The one case where the nested term is **required**, not an empirical choice: each subject is measured in several conditions (sessions, time points, before and after a treatment), with several trials in each condition, and the condition is the fixed effect of interest.

`(1 | subject)` alone treats the trials as independent repetitions of the condition. The fixed effect is then tested against the trial-to-trial scatter instead of against how much the condition effect varies between subjects, the denominator degrees of freedom grow with the number of trials rather than the number of subjects, and the p-values come out too small. This is pseudo-replication. Give every subject-condition cell its own intercept:

```python
options.x      = 'session'
options.id     = 'subject'
options.nested = 'session'       # y ~ session + (1 | subject/session)
                                 #   = (1 | subject) + (1 | subject:session)
                                 # the same as options.id = 'subject/session'
```

What is nested is the condition, not the trial number: the trials of one cell are its replicates, and their scatter is the residual. With **one** row per subject and condition there is nothing to nest, since a subject-condition intercept would be the residual itself; `id = 'subject'` is then the model (the paired t-test, or the repeated-measures ANOVA), and kbstatpy stops with that explanation rather than fit it. The exception is a Poisson count or a binomial with `binomial_n`: they have no residual variance of their own, so there the cell intercept is identified and absorbs overdispersion.

The condition appears twice, as the fixed effect and inside the grouping term, and that is intended: the fixed effect estimates the mean shift between conditions, the `subject:session` intercepts the subject-specific deviations from it, and those deviations are the error the shift is tested against. With a two-level condition the Kenward-Roger degrees of freedom then come out close to the number of subjects minus one, as in a paired t-test on the subject means. With several trials per cell this is the mixed-model counterpart of the classical `Error(subject/session)` stratum of a repeated-measures ANOVA (see [Demo 4](#repeated-measures-anova-demo-4)).

**Nesting or a random slope?** `slope = 'session'`, i.e. `(1 + session | subject)`, does the same inferential job. Both give each subject its own condition effect, the nested model as a separate offset per subject-session cell, the slope model as a per-subject slope over the condition, and both then test the fixed effect against how much these individual effects scatter between subjects. They differ in the covariance they allow among a subject's condition means:

| | `id = 'subject/session'` | `slope = 'session'` |
|---|---|---|
| Covariance of the condition means | compound symmetry: equal variance in every condition, one common covariance | unstructured: each condition its own variance, each pair its own covariance |
| Variance parameters, *k* conditions | 2 | *k(k+1)/2* (3 for two conditions, 6 for three) |
| Relation | the constrained special case | the general model |

In practice the nested term is the safer default: it stays at two parameters however many conditions there are, and it works in mixed designs where some subjects are measured in one condition only (a single-level slope cannot be estimated for them). The slope is worth its extra parameters when there are enough subjects and the conditions plausibly differ in spread, for example patients who are more heterogeneous after a treatment than before. With few subjects its correlation parameter is poorly determined and the fit tends to be singular; see [`slope_correlated`](#random-slopes-in-glmms) for how kbstatpy handles that. With two conditions and similar spread the two give practically the same test.

For illustration, from a study with 16 patients and 2 to 4 trials in each of two sessions: `(1 | subject)` gave about 50 denominator df and p = 6e-5 for the session effect; `(1 | subject/session)` gave 15 df and p = 0.02.

Unlike the replicate-block term in the previous section, keep this term even when its variance is estimated as zero: the model then reduces to the subject intercept by itself, but only after the data have had the chance to show otherwise. The same applies to designs mixing groups measured once and groups measured repeatedly (controls once, patients before and after): `id = 'subject/session'` gives each patient-session its own intercept, and for subjects with a single session the term coincides with the subject intercept.

### Data filtering: `constraints`

`options.constraints` (also spelled `options.constraint`) accepts a Python expression string that is passed directly to `pandas.DataFrame.query()`. The filter is applied before model fitting and before any correlation or VIF analysis — it is equivalent to manually subsetting the data before passing it to kbstatpy.

```python
options.constraints = 'Year > 1950'                  # numeric comparison
options.constraints = 'Species != "setosa"'           # categorical exclusion
options.constraints = 'Year > 1950 & GNP < 500'      # combined condition
```

Supported operators: `==` `!=` `<` `>` `<=` `>=`; combine with `&` (and) / `|` (or).

The filter sees each column as it is in the file. A factor coded by numbers (condition 1, 2, 3) is compared as a number, `code != 2`, although kbstatpy passes its levels to R as text; a level changed by `rename` is compared by its new name, quoted. A comparison with a literal of the wrong kind, `code != "2"` on numbers or `group == 1` on text, is never true, so it would keep every row or none without an error from pandas. kbstatpy stops with a message instead. Before 1.59.2 the filter saw the factor's text and `code != 2` silently kept every row.

In a multi-y run a list gives each dependent variable its own filter, matched by position; `''` means no filter. Each model is then fitted to its own rows, and `y_correction` combines p-values from samples that differ in size.

When a categorical column is filtered, kbstatpy removes the excluded level from the column's `Categorical` dtype (via `cat.remove_unused_categories()`). This prevents the excluded level from appearing as a phantom tick on plot axes or as a spurious empty group in post-hoc tables.

### Variable display labels: `rename`

`options.rename` provides two related but distinct operations in a single option:

1. **Level rename** — replaces a factor level value before the model is fitted:
   ```python
   options.rename = 'supp: OJ -> orange_juice, VC -> vitamin_c'
   ```
   The substitution happens in-place in the data so that the model, contrasts, and all table entries see the new value.

2. **Variable display label** — maps an internal column name to a human-readable label used in plot axes and table headers:
   ```python
   options.rename = 'mpg -> Consumption; cyl -> Cylinders'
   ```
   The internal column name is unchanged; only the display output is affected.

Both can be combined in the same string. The separator between variables is `;`; a `->` without a preceding `:` signals a variable label; a `variable: old -> new` signals a level rename. Several levels of one variable go in one entry, `'g: 0 -> Young, 1 -> Old'`, or in several, `'g: 0 -> Young; g: 1 -> Old'`, which are merged (before 1.59.2 only the last was kept). Numbers in level names are preserved as-is.

Display labels propagate to child `Kbstat` instances in multi-y runs, so a single `rename` entry in the parent covers all per-variable subdirectory outputs.

### Data plots: violin or bar plot

The plot style is selected via `options.plot_style` (`'violin'`, `'bar'`, or `'auto'`). Both styles share the same model-based overlay layers; they differ in how the raw data are summarised.

**Violin style** (default for continuous outcomes):

1. **Violin** — kernel density estimate of the marginal distribution, drawn with `seaborn.violinplot`. `cut=0.3` extends the KDE slightly beyond the data range to avoid hard edges. Alpha is set to 0.5 to keep the violin from obscuring the individual points behind it.

2. **Jittered scatter** — each raw observation is placed at its y-value with a random horizontal offset. The offset is drawn from a uniform distribution whose half-width is a fraction of the violin's local half-width at that y-value, keeping every dot inside the violin body. The random seed is fixed (`numpy.random.default_rng(0)`) for reproducibility. The dots are **density-adaptive**: as the number of points in a panel grows, the marker size and opacity both taper with 1/√n (size from 7 down to a floor of 1.5, alpha from 0.4 down to a floor of 0.08) so that dense panels stay legible instead of saturating to a solid black mass. The jitter fraction is tied to the marker size in turn — fat dots (few points) spread over 75 % of the half-width to keep a margin and avoid spilling over the edge, while small dots (many points) spread over up to 95 %, filling the violin body more naturally.

   > Seaborn's own `swarmplot` was not used here because seaborn computes beeswarm positions lazily on every redraw event (`tight_layout`, `show`, `savefig`). Any post-hoc modification of dot positions via `set_offsets()` is silently overwritten before the figure is saved. The manual scatter approach avoids this entirely.

**Bar style** (default for binary outcomes):

1. **Observed mean bar** — a filled bar whose height is the arithmetic mean of the raw data in that group (i.e. the observed proportion for binary outcomes). The bar colour matches the group colour; a thin black border improves legibility. An `n=` label is placed just above the CI bar top.

**Shared overlay layers** (both styles):

2. **95 % CI bar** — a thick vertical line (linewidth 4) from the lower to the upper 95 % confidence limit of the model's estimated marginal mean, drawn in dark grey (`'0.2'`). CIs come from `emmeans` and are always on the original response scale (see the back-transformation section). If no model has been fitted (correlation-only runs), this falls back to the raw IQR.

3. **Estimated marginal mean (EMM)** — a white dot with a dark grey edge, placed at the model's back-transformed EMM. For simple models this is close to the arithmetic mean; for GLMMs or transformed models it reflects the model-estimated central tendency on the original scale.

**Why the EMM dot may not align with the centre of the violin or bar.** The violin/bar shows the *raw data distribution*; the EMM dot and CI bar show the *model's estimate* after adjusting for covariates, random effects, and the link function. A visible gap is informative — it signals the model is doing real work. See [Why estimated marginal means?](#why-estimated-marginal-means) for the full explanation.

Significance brackets are drawn above the panel using the post-hoc p-values (Holm-corrected).

### Diagnostic plots

`Diagnostics.pdf/.png` contains six panels that together check the key assumptions of the fitted model. They should be inspected after every run before drawing conclusions from the ANOVA or post-hoc tables. The **distribution panels** (residual histogram and Normal Q-Q plot) use **DHARMa simulation-based quantile residuals** transformed to the normal scale. Under a correctly specified model these are distributed ~N(0, 1) for *any* family (gaussian, gamma, binomial, Poisson, …) — unlike Pearson residuals, which are right-skewed for non-Gaussian families even when the model is correct and would make the histogram and Q-Q plot look misspecified when they are not. This makes those two panels honest normality checks across all model types. The **structure panels** (residuals vs. fitted, lagged residuals, scale-location) use **deviance residuals** instead: quantile residuals cap any observation that falls beyond every simulated draw at ±7, which forms spurious edge-lines in a scatter plot, whereas deviance residuals are unbounded, free of that artifact, and are the appropriate residual for checking structure, autocorrelation, and homoscedasticity. If the DHARMa R package is unavailable, the distribution panels fall back to deviance residuals (more symmetric than Pearson for GLMs), then Pearson as a last resort; the residual types actually used are recorded in `Summary.txt`.

The number of simulations sets the **resolution** of these residuals, and is worth understanding before reading their tails. A quantile residual is the observation's position in the empirical CDF of the simulated datasets, so it can only take the values `k/n_sim`: the most extreme value expressible is `qnorm(1/n_sim)`, and every observation beyond it lands either on that value or in the capped pile. At DHARMa's own default of 250 simulations that limit is z = ±2.65, which on a few thousand rows appears as **horizontal rows of points at the ends of the Q-Q plot** — the grid running out, not ties in the data. It also inflates the capped count, which is therefore not a property of the fit alone: one real gamma GLMM on 6603 observations reported 1.44% capped at 250 simulations and 0.20% at 3028, same model, same data. Two things follow from that discreteness. First, kbstatpy draws the residual from **within** its grid interval rather than snapping it to the edge: under the null an observation lying between simulation order statistics *k* and *k+1* has a true quantile uniform on `(k/n, (k+1)/n)`, so the randomised (Dunn–Smyth) value is the exact one and the rung edge is the approximation. The randomised residual is exactly Uniform(0, 1), hence exactly N(0, 1), under a correct model, where the snapped one is only approximately so. It is seeded, so figures reproduce. Second, the simulation count still governs how far the tails can reach, so it is worth setting well.

`options.diagnostic_sims` controls this; `'auto'` (the default) asks for 2 × n_obs, the resolution needed to express the most extreme order statistic of an n_obs sample, bounded to [1000, 5000] and then held under a memory budget, since DHARMa retains an n_obs × n_sim matrix of simulated responses. `Summary.txt` reports the count used and the resolution limit it implies.

Because the quantile residuals cap any out-of-envelope observation at z = ±7, such points pile up as an edge spike in the histogram and a horizontal band at the extremes of the Q-Q. These are DHARMa's **outliers** — observations more extreme than every simulated dataset, a model-vs-data misfit / heavy-tail signal, and a distinct concept from the interquartile-range data outliers removed before fitting (see `data_outliers`). These points are **never drawn**: ±7 is where DHARMa parks anything off the simulated scale, so a marker there would invent a value that does not exist, and it would compress the rest of the panel into a fraction of its axis. They are dropped from the histogram and the Q-Q, and `Summary.txt` records how many there were.

The count is bookkeeping about the plot, not a diagnostic, and it is deliberately not stamped on the figure. It barely separates a sound model from a broken one — on one real dataset the model actually used gave 9× the null rate of `2/(n_sim+1)` against 20× for the wrong distribution family, while the full residual distribution separated the same two by seventy orders of magnitude in a KS test. It also moves with the simulation count and with which rows are in the model frame (including 497 already-flagged outlier rows tripled it). Whatever it has to say about tail misfit, the Q-Q beside it says better; what it uniquely records is that some observations are missing from those two panels, and that belongs in the text.

One thing worth being explicit about: **the simulations serve the diagnostic panels only.** The model fit, the ANOVA, the post-hoc contrasts and the estimated marginal means are all computed from the observed data; no simulated value enters any reported estimate, statistic or p-value. Either way the Normal reference curve on the histogram is computed from the non-capped residuals, so the ±7 pile never inflates its spread. A non-trivial fraction of capped points is worth heeding: DHARMa's own `testOutliers()` formally tests whether there are more of them than the simulation rate would predict.

**Why plots rather than formal tests?** A natural alternative is to test assumptions with statistical tests — Kolmogorov–Smirnov or Shapiro–Wilk for normality, Levene's test for equal variance, Durbin–Watson for autocorrelation. These tests have a fundamental problem in the context of LM and GLMM: their sensitivity scales with sample size in the wrong direction. With small samples (n < 30), where assumption violations genuinely threaten the validity of the analysis, formal tests have low power and will almost never reject — giving false reassurance. With large samples (n > 200), the same tests become so sensitive that they reject for trivial deviations — a residual distribution that is practically indistinguishable from normal will still produce a significant Shapiro–Wilk p-value, triggering unnecessary concern about a model that is perfectly adequate.

Diagnostic plots do not have this problem. A Q-Q plot with 20 points and one with 500 points both show the same thing: whether the residuals follow the reference distribution closely enough to trust the inference. The researcher's eye integrates the severity and pattern of the deviation — a few points drifting slightly off the diagonal near the tails is not the same as a systematic S-curve across the full range, even if a formal test treats both as equally "significant" at large n. The same logic applies to heteroscedasticity: a funnel that doubles the spread across the fitted range matters; random scatter that a Levene test flags at n = 300 probably does not.

There is also a conceptual mismatch: formal normality tests apply to the raw data, whereas the relevant assumption for LM is normality of the *residuals* — the variation left over after the model has removed the systematic group effects and random structure. Testing the raw outcome for normality before fitting confuses the two. The diagnostic plots work directly on the residuals and therefore test the right quantity.

**1. Histogram of residuals.**
A histogram of the Pearson residuals with a KDE overlay. For a Gaussian LMM the distribution should be approximately bell-shaped and centred on zero. Strong skew or multimodality suggests a distributional mismatch — consider switching to a gamma or binomial GLMM as appropriate. For GLMMs the histogram reflects the Pearson residuals after the link transformation, so mild deviation from normality is expected and acceptable.

**2. Normal Q-Q plot.**
Quantiles of the Pearson residuals are plotted against the theoretical quantiles of the standard normal. Points should fall close to the diagonal reference line. Systematic deviation in the tails indicates a heavier-tailed distribution (S-curve curling outward) or lighter-tailed distribution (curling inward) than assumed. The Q-Q and histogram together give a more complete picture than either alone: the histogram shows the overall shape; the Q-Q is more sensitive to tail behaviour.

**3. Residuals vs. fitted values.**
Pearson residuals plotted against the model's fitted values, with a horizontal reference line at zero. Look for a flat, horizontal band of roughly constant width. A U-shape or arc indicates a missing non-linear term in the model. A funnel (variance growing with the fitted value) indicates heteroscedasticity — if present in a Gaussian LMM, consider a log transform (`y_transform`) or a gamma GLMM.

**4. Lagged residuals.**
Residual at observation *i* plotted against residual at observation *i+1*. This tests for serial autocorrelation: if consecutive residuals are independent the cloud should be an **unstructured, isotropic scatter centred at (0, 0)** — no tilt, no pattern. A circular cloud is the expected appearance.

- **Positive slope (tilted up-right):** positive autocorrelation — consecutive residuals tend to share the same sign. Common in repeated-measures designs where the random intercept does not fully absorb within-subject correlation. Consider adding a random slope.
- **Negative slope (tilted down-right):** negative autocorrelation — residuals alternate in sign. Less common; can occur in oscillatory processes.
- **Fan shape along the diagonal:** variance of consecutive pairs grows, indicating heteroscedasticity in the time domain.

This panel is only informative when observations have a natural ordering (time series, repeated measures with a defined sequence). For purely cross-sectional data the ordering is arbitrary and any apparent tilt is not a model violation.

**5. Fitted vs. response.**
Model-fitted values on the x-axis, actual raw observations on the y-axis, with an identity line (slope = 1, intercept = 0) as reference. Points should scatter symmetrically around the identity line. A systematic bow above or below the line indicates that the model is biased in a particular range of the response — a signal that a transformation or a different distribution family may be needed. The spread around the line reflects residual variance; the overall correlation reflects model fit.

**6. Cook's distance.**
A bar chart of Cook's distance for each observation, with a dashed reference line at the conventional threshold 4/n (where n is the number of observations). Cook's D measures how much the vector of all fitted values would change if observation *i* were removed — it combines leverage (how unusual the predictor values are) with residual magnitude into a single influence statistic. Bars coloured red exceed the 4/n threshold and warrant investigation.

A high-leverage observation is one with unusual predictor values; by itself that is not a problem. A large residual is one the model fits poorly; by itself that may just reflect noise. A large Cook's D means both are true simultaneously — the observation sits far from the main predictor cloud *and* the model fits it badly, so it is actively pulling the fitted surface towards itself. These are the observations most likely to distort coefficient estimates and should be examined carefully.

**Influence is not the same as error.** A red bar does not mean the observation should be removed. There are several legitimate reasons for high influence:

- **Extreme but valid data** — a subject who genuinely had an unusually strong response. Removing them would bias the model towards the less extreme majority and misrepresent the true population variability.
- **High leverage from predictor values** — an observation at the edge of the design space (e.g. the highest dose combined with the lowest response) is naturally influential without being wrong.
- **Small group sizes** — with few observations per cell, any single point carries more weight. The 4/n threshold can be conservative in mixed models with sparse cells.

The recommended workflow when red bars appear is: (1) identify the flagged observations by index in `Data.csv`; (2) check whether the values are plausible given the measurement context; (3) remove only if there is a concrete justification — a data entry error, a recording artifact, or a known protocol violation. If the value looks extreme but genuine, keep it, or run the model with and without it and report both results.

For this reason, kbstatpy's automatic outlier removal (`remove_outliers_prefit`, `remove_outliers_postfit`) is based on IQR and residual z-scores rather than Cook's D. Automating removal based on influence alone would silently discard valid extreme observations, which is statistically unjustifiable.

### Back-transformation of EMM and CI

Estimated marginal means and their confidence intervals are always reported and plotted on the **original response scale**, regardless of model type.

Two separate `emmeans` calls are made internally:

1. **Link-scale** (`type` default) — feeds `pairs()` to produce pairwise contrasts. On this scale the test statistics (t/z ratio), degrees of freedom, and p-values are correctly computed. For a GLMM with log link this is the log scale; for an LMM with `y_transform = 'log(y)'` this is the log-transformed scale.

2. **Response-scale** (`type = 'response'`) — feeds the EMM display columns in the posthoc table (`emm_1`, `emm_2`) and the CI bar / EMM dot in the data plot. For GLMMs, R's emmeans applies the inverse link function automatically. For LMMs with `y_transform`, the Python-side `_inverse_fn` (derived symbolically via sympy) is applied on top.

This separation is necessary because requesting `type = 'response'` from `pairs()` returns ratios (multiplicative contrasts) with integer-coded contrast labels, breaking the named-level matching used to build the posthoc table.

**What this means in practice:**

| Model type | EMM display | CI display | t/z, p |
|---|---|---|---|
| LMM, no transform | raw scale | raw scale | linear scale |
| LMM + `y_transform = 'log(y)'` | original scale (exp applied) | original scale | log scale |
| GLMM, log link | original scale (exp applied by R) | original scale | log scale |
| GLMM, logit link | original scale (probability) | original scale | logit scale |

### Random slopes in GLMMs

GLMMs are fitted with `glmmTMB` (see "GLMM engine" above), which handles random slopes (e.g. `(A + B | id)`) natively through its own rpy2 wrapper (`kbstatpy/_glmmtmb.py`) — no special-casing is needed, and the same engine serves both the random-intercept and random-slope cases.

Historical note: earlier versions used `lme4::glmer` through `pymer4`, whose 0.9.x `broom.tidy()` layer crashed on GLMM random slopes (it built a `data.frame` from two objects with mismatched row counts). That required a separate `GlmerDirect` rpy2 wrapper. Moving the GLMM engine to `glmmTMB` resolved both the random-slope crash and the mis-scaled Gamma/inverse-Gaussian standard errors, so the old workaround is gone.

Random slopes in LMMs (`distribution = 'normal'`) use `lmer`/`lmerTest` and are unaffected.

**Correlated vs uncorrelated slopes (`slope_correlated`).** The *correlated* random-effect structure `(1 + s | id)` estimates the full covariance among the random intercept and every random slope — the intercept-slope and slope-slope correlations included. For a slope on a categorical factor with *k* levels this covariance has *k(k+1)/2* parameters, and with modest per-subject data the data rarely pin all of them down. When they cannot, the estimated random-effect correlation matrix collapses toward a rank-deficient (all-±1) form: glmmTMB then reports a **non-positive-definite Hessian** and returns a **NaN marginal likelihood** (so AIC/BIC/logLik are NaN), while lme4 refuses the fit outright once the random effects outnumber the observations. The commonest case is a paired design with one value per subject and condition: an own baseline and an own effect per subject leave nothing to estimate the residual from. kbstatpy then stops with `UnidentifiableRandomEffects`, a plain message saying so, and does not try the diagonal structure, which has at least as many random effects and fails the same check. In the glmmTMB case the fixed-effect Wald tests and the EMMs from the same fit remain valid even though the likelihood is NaN. The *uncorrelated* (diagonal) structure keeps a separate random variance for the intercept and for each slope but forces their correlations to zero, dropping the off-diagonal parameters that cause the singularity — glmmTMB `diag(1 + s | id)` for the non-gaussian families, lme4's `(1 + s || id)` for gaussian LMMs. It still lets each subject have their own per-level deviation (the scientific point of the random slope), converges cleanly, and typically wins on AIC over an intercept-only model, so it is the right reduction when the correlated slope is singular rather than dropping the random slope altogether. Dropping the intercept, `(0 + s | id)`, does *not* help: it is the same correlated covariance re-parameterised, so it stays singular — the fix is the diagonal structure, not the intercept.

The `slope_correlated` option chooses between these. The default, **`'auto'`**, fits the correlated structure first and refits with the diagonal one *only* when the correlated fit is singular (non-positive-definite Hessian, boundary correlation, non-finite likelihood, or an outright lme4 fit failure). This keeps the richer, R-conventional model whenever the data support it and falls back to the diagonal structure only when they don't, so you get a usable fit without having to pre-diagnose the singularity. **`True`** always keeps the correlated structure and, if it comes back singular, warns and points you at `'auto'`/`False` rather than silently returning a NaN-likelihood fit. **`False`** always fits the diagonal structure. Whichever structure is used is stated in `Summary.txt` (the "Random-slope structure" line) and, when it is not the plain correlated default, in the diagnostics-plot footer; an `'auto'` fallback is flagged as auto-selected. The choice is ignored when an explicit `formula` is supplied, since that string already specifies the random-effect term verbatim.

**A diagonal slope on a factor depends on its coding.** The correlated structure spans the same space whatever contrasts code the factor, so its fit is the same under effects and treatment coding. The diagonal one is not: it sets the correlations *between the coded columns* to zero, and which columns those are is a coding choice. With effects coding, `diag(1 + Time | id)` makes the random variance equal at every level of Time; with treatment dummies the variance grows from the first level, and the fixed-effect tests move with it (on one real data set 1.818, p = .0064, against 1.764, p = .020). This holds for two levels as well as more. In kbstatpy every slope variable is a factor, so every diagonal slope — `slope_correlated = False` or the `'auto'` fallback — is affected, and kbstatpy says so in a warning and in `Summary.txt`. Prefer the correlated structure where it fits, and otherwise `slope_by`, whose coding is chosen for its meaning.

**A slope variance per group (`slope_by`).** `slope = 'Time', slope_by = 'Group'` fits `(1 | id) + diag(0 + Time_t1_A + Time_t1_B + … | id)`: one random intercept, and for each later level of Time one random deviation per subject with a **variance of its own in each group**. Each column is 1 for the rows of that group at that level, so the slopes are change from the first level of Time (with `baseline`, from the baseline); with two levels this is the only coding there is. It is the analogue for the slope of `dispersion = 'Group'` for the residual: when an intervention makes subjects respond more differently from one another than a control condition does, one pooled slope variance misstates the precision of each group's change. It costs a variance per group and level, and small groups may put some at zero, so it is opt-in: compare its AIC with the shared variance (`slope_by = ''`) before relying on it. The columns are numeric, so the structure is fully diagonal for normal models too (separate lme4 terms), which also covers the corner described next.

One caveat for gaussian LMMs: lme4's `||` decorrelates the intercept from the slope and decorrelates *distinct* slope terms, but it does **not** decorrelate the individual levels *within* a single categorical slope term (it expands to `(1 | id) + (0 + factor | id)`, and that second block is still a correlated covariance over the factor's levels). glmmTMB's `diag()` decorrelates fully, including within a categorical slope, so the diagonal benefit for a many-level factor slope is realised cleanly for the non-gaussian families; for a gaussian LMM with a categorical random slope, achieving a fully diagonal structure requires expanding the factor into indicator terms (e.g. `afex::mixed(expand_re = TRUE)`), which kbstatpy does not do automatically. This is a narrow corner (numeric slopes are already decorrelated by `||`, and the non-gaussian families are handled by `diag()`), so it is left as possible future work: either the indicator expansion, or a small option to fit a gaussian model through glmmTMB — which would gain the correct `diag()` at the cost of lme4's Kenward-Roger / Satterthwaite denominator df. Until then, if a gaussian model genuinely needs a diagonal categorical slope, refit it as a glmmTMB family (accepting the asymptotic Wald df).
