#!/usr/bin/env Rscript
# Export standard R datasets to CSV for kbstatpy demos.
# Run once from the repo root: Rscript export_datasets.R

suppressMessages(library(lme4))
suppressMessages(library(nlme))

dir.create("demos/data", showWarnings = FALSE)

# --- Demos 1 & 2: sleep (unpaired and paired t-test) ---
# extra: increase in hours of sleep; group: drug 1 or 2; ID: patient
write.csv(sleep, "demos/data/sleep.csv", row.names = FALSE)
cat("Exported sleep.csv\n")

# --- Demo 3: ToothGrowth (two-way ANOVA) ---
# len: tooth length (mm); supp: supplement type; dose: low/medium/high
tg <- ToothGrowth
tg$dose <- factor(tg$dose, levels = c(0.5, 1, 2), labels = c("low", "medium", "high"))
write.csv(tg, "demos/data/toothgrowth.csv", row.names = FALSE)
cat("Exported toothgrowth.csv\n")

# --- Demo 4: ergoStool (one-way repeated-measures ANOVA via LMM) ---
# effort: perceived effort to arise (Borg scale); Type: stool type T1-T4 (within-subject factor);
# Subject: 9 subjects, exactly one measurement per subject per stool type (balanced, no replication)
es <- as.data.frame(ergoStool)
es$Subject <- factor(as.character(es$Subject))   # drop the ordered-factor ordering
write.csv(es, "demos/data/ergostool.csv", row.names = FALSE)
cat("Exported ergostool.csv\n")

# --- Demos 6 & 7: sleepstudy (random slopes; log-transformed LMM) ---
# Reaction: reaction time (ms); Days binned into Period factor; Subject: ID
ss <- as.data.frame(sleepstudy)
ss$Period <- factor(ifelse(ss$Days < 5, "rested", "deprived"),
                    levels = c("rested", "deprived"))
write.csv(ss, "demos/data/sleepstudy.csv", row.names = FALSE)
cat("Exported sleepstudy.csv\n")

# --- Demo 8: Oats (GLMM gamma) ---
# yield: oat yield (qt/plot); Variety: 3 varieties;
# Nitrogen: 4 levels; Block: 6 blocks
oats <- as.data.frame(nlme::Oats)
oats$Nitrogen <- factor(oats$nitro,
                        levels = c(0, 0.2, 0.4, 0.6),
                        labels = c("0.0", "0.2", "0.4", "0.6"))
oats$nitro <- NULL
write.csv(oats, "demos/data/oats.csv", row.names = FALSE)
cat("Exported oats.csv\n")

# --- Demo 9: npk (LMM with partial interaction) ---
# yield: pea yield (lb/plot); N/P/K: binary treatment factors; block: 6 blocks
write.csv(npk, "demos/data/npk.csv", row.names = FALSE)
cat("Exported npk.csv\n")

# --- Demo 12: iris (multi-y GLMM + correlation) ---
# Sepal.Length/Width, Petal.Length/Width (cm); Species: 3 species
write.csv(iris, "demos/data/iris.csv", row.names = FALSE)
cat("Exported iris.csv\n")

# --- Demo 13: mtcars (VIF with mixed predictors) ---
# mpg, cyl, hp, wt and other continuous/categorical car performance variables
write.csv(mtcars, "demos/data/mtcars.csv", row.names = TRUE)
cat("Exported mtcars.csv\n")

# --- Demo 5: longley (standalone correlation) ---
# GNP.deflator, GNP, Unemployed, Armed.Forces, Population, Year, Employed
# Classic high-multicollinearity dataset (Longley, 1967)
write.csv(longley, "demos/data/longley.csv", row.names = FALSE)
cat("Exported longley.csv\n")

# --- Demo 10: stackloss (LM with outliers) ---
# stack.loss: percentage of ammonia lost; Air.Flow, Water.Temp, Acid.Conc: process variables
# Observations 1, 3, 4, 21 are documented outliers (Brownlee, 1965)
write.csv(stackloss, "demos/data/stackloss.csv", row.names = FALSE)
cat("Exported stackloss.csv\n")

# --- Demo 11: bacteria (GLMM binomial) ---
# present: bacteria presence (1) / absence (0); trt: placebo/drug/drug+
# week: time point (factor); ID: child ID (random effect)
bact <- MASS::bacteria
bact$present <- as.integer(bact$y == "y")
bact$week    <- factor(bact$week)
bact <- bact[, c("ID", "trt", "week", "present")]
write.csv(bact, "demos/data/bacteria.csv", row.names = FALSE)
cat("Exported bacteria.csv\n")

# --- Demo 19: PBG in wide format (wide2long with two within-rabbit factors) ---
# deltaBP: change in blood pressure (mmHg) after phenylbiguanide; each of 5
# rabbits got all 6 doses (micrograms) under both treatments (placebo, the
# 5-HT3 antagonist MDL 72222). Written one row per rabbit, one column per
# treatment x dose, e.g. MDL_6.25, as such data often come from a spreadsheet.
pbg <- as.data.frame(nlme::PBG)
pbg$Treatment <- ifelse(pbg$Treatment == "Placebo", "Placebo", "MDL")
pbg$col <- paste(pbg$Treatment, pbg$dose, sep = "_")
pbg_wide <- reshape(pbg[, c("Rabbit", "col", "deltaBP")], idvar = "Rabbit",
                    timevar = "col", direction = "wide")
names(pbg_wide) <- sub("^deltaBP\\.", "", names(pbg_wide))
pbg_wide$Rabbit <- as.character(pbg_wide$Rabbit)
pbg_wide <- pbg_wide[order(as.integer(pbg_wide$Rabbit)), ]
write.csv(pbg_wide, "demos/data/pbg_wide.csv", row.names = FALSE)
cat("Exported pbg_wide.csv\n")

# --- Demo 20: sleepstudy as one file per subject (several input files) ---
# The same data as sleepstudy.csv, split the way a lab often stores them: one
# file per subject, named after it, with no subject column inside.
dir.create("demos/data/sleepstudy_subjects", showWarnings = FALSE)
for (s in unique(as.character(ss$Subject))) {
  rows <- ss[ss$Subject == s, c("Reaction", "Days", "Period")]
  write.csv(rows, sprintf("demos/data/sleepstudy_subjects/subject_%s.csv", s),
            row.names = FALSE)
}
cat("Exported sleepstudy_subjects/\n")

# --- Demo 21: CanadianWeather (fda), curves in wide format ---
# Daily mean temperature, averaged over 1960-1994, at 35 Canadian weather
# stations in four climate regions (Ramsay & Silverman 2005, Functional Data
# Analysis). One row per station, one column per day: day_1 ... day_365.
data(CanadianWeather, package = "fda")
cw <- CanadianWeather
temp <- t(cw$dailyAv[, , "Temperature.C"])
colnames(temp) <- paste0("day_", seq_len(ncol(temp)))
weather <- data.frame(Station = cw$place, Region = cw$region, temp,
                      check.names = FALSE, row.names = NULL)
write.csv(weather, "demos/data/canadian_weather.csv", row.names = FALSE)
cat("Exported canadian_weather.csv\n")

# --- Demo 23: cbpp (lme4), successes out of n trials ---
# incidence: new cases of contagious bovine pleuropneumonia among the size
# animals of a herd in one of four periods; 15 herds, so n varies by row.
cb <- as.data.frame(cbpp)
cb$herd <- paste0("H", as.character(cb$herd))
cb$period <- as.character(cb$period)
write.csv(cb, "demos/data/cbpp.csv", row.names = FALSE)
cat("Exported cbpp.csv\n")

# --- Demo 24: wine (ordinal), bitterness ratings 1-5 ---
# rating: bitterness of white wine rated by 9 judges on a 1-5 scale, wines
# made at two temperatures, with or without skin contact (Randall 1989).
library(ordinal)
wn <- as.data.frame(wine)[, c("rating", "temp", "contact", "bottle", "judge")]
wn$rating <- as.integer(as.character(wn$rating))
wn$judge <- paste0("J", as.character(wn$judge))
wn$temp <- as.character(wn$temp); wn$contact <- as.character(wn$contact)
wn$bottle <- as.integer(as.character(wn$bottle))
write.csv(wn, "demos/data/wine.csv", row.names = FALSE)
cat("Exported wine.csv\n")

# --- Demo 25: repeated-measures correlation ---
# bland1995 (rmcorr; Bland & Altman 1995): intramural pH and PaCO2, measured
# 3 to 9 times in each of 8 subjects. The classic case where the correlation
# within subjects (r = -0.51) and between them (r = 0.08) differ.
library(rmcorr)
write.csv(bland1995, "demos/data/bland1995.csv", row.names = FALSE)
cat("Exported bland1995.csv\n")

# gait (SIMULATED): 12 participants walk with three orthoses (none, soft,
# rigid) at two speeds. Each of a participant's 6 measurements is one
# continuous recording, one per orthosis x speed, of 20 gait cycles. Knee
# flexion and the joint contact forces of knee (KCF) and hip (HCF, in body
# weights) are built so that, within a participant, measurements with more
# knee flexion have higher forces, while between participants the
# relation runs the other way; walking fast raises both. Cycle-to-cycle noise
# is autocorrelated (AR(1), phi = 0.6), as consecutive strides are.
set.seed(2026)
ar1 <- function(n, sd, phi = 0.6) {
  e <- numeric(n); e[1] <- rnorm(1, 0, sd)
  for (i in 2:n) e[i] <- phi * e[i - 1] + rnorm(1, 0, sd * sqrt(1 - phi^2))
  e
}
orth_eff <- c(none = 0, soft = -2, rigid = -6)
g <- list()
for (s in 1:12) {
  style <- rnorm(1)
  flex_s <- 55 + 5 * style
  kcf_s <- 2.8 - 0.35 * style + rnorm(1, 0, 0.1)
  hcf_s <- 3.4 - 0.25 * style + rnorm(1, 0, 0.1)
  tr <- 0
  for (o in names(orth_eff)) for (sp in c("slow", "fast")) {
    tr <- tr + 1
    fast <- sp == "fast"
    flex_t <- flex_s + orth_eff[[o]] + 4 * fast + rnorm(1, 0, 1.5)
    kcf_t <- kcf_s + 0.05 * (flex_t - flex_s) + 0.3 * fast + rnorm(1, 0, 0.08)
    hcf_t <- hcf_s + 0.03 * (flex_t - flex_s) + 0.25 * fast + rnorm(1, 0, 0.1)
    stride_t <- 1.15 + 0.25 * fast + 0.04 * style + rnorm(1, 0, 0.03)
    flex <- flex_t + ar1(20, 2)
    g[[length(g) + 1]] <- data.frame(
      subject = sprintf("P%02d", s), orthosis = o, speed = sp, measurement = tr,
      cycle = 1:20,
      stride_length = round(stride_t + ar1(20, 0.03), 3),
      knee_flexion = round(flex, 2),
      KCF = round(kcf_t + 0.01 * (flex - flex_t) + ar1(20, 0.12), 3),
      HCF = round(hcf_t + 0.005 * (flex - flex_t) + ar1(20, 0.12), 3))
  }
}
write.csv(do.call(rbind, g), "demos/data/gait.csv", row.names = FALSE)
cat("Exported gait.csv\n")

# --- Demo 26: random effects ---
# insoles (SIMULATED): 12 participants walk with three insoles (ws, ps, bs) at
# two speeds; ws and ps are each recorded twice, two weeks apart (date d1, d2),
# bs once. Every measurement (one continuous recording) holds 40 strides of peak plantar pressure
# (kPa), gamma-distributed around the recording's mean (CV 8 %). On the log
# scale the mean is the sum of: the insole and speed effects (ps 4 % lower,
# bs 2 % lower, fast 10 % higher), a subject level (SD 0.15), a subject-by-
# speed and a subject-by-date offset (SD 0.03 each), the subject's own insole
# response (subject:condition, SD 0.03; subject:condition:speed, SD 0.01), and
# the measurement itself (SD 0.035), which is what a second recording of
# the same insole on another day differs by.
set.seed(2612)
ins <- list()
cond_eff <- c(ws = 0, ps = log(0.96), bs = log(0.98))
for (s in sprintf("P%02d", 1:12)) {
  u_s <- rnorm(1, 0, 0.15)
  u_sp <- setNames(rnorm(2, 0, 0.03), c("slow", "fast"))
  u_d <- setNames(rnorm(2, 0, 0.03), c("d1", "d2"))
  u_c <- setNames(rnorm(3, 0, 0.03), names(cond_eff))
  for (cn in names(cond_eff)) for (sp in c("slow", "fast")) {
    u_cs <- rnorm(1, 0, 0.01)
    for (dt in if (cn == "bs") "d1" else c("d1", "d2")) {
      mu <- exp(log(180) + cond_eff[[cn]] + 0.1 * (sp == "fast") + u_s + u_sp[[sp]] +
                u_d[[dt]] + u_c[[cn]] + u_cs + rnorm(1, 0, 0.035))
      ins[[length(ins) + 1]] <- data.frame(
        subject = s, condition = cn, speed = sp, date = dt,
        measurement = paste(s, cn, sp, dt, sep = "_"), stride = 1:40,
        pressure = round(rgamma(40, shape = 1 / 0.08^2, rate = 1 / 0.08^2 / mu), 2))
    }
  }
}
write.csv(do.call(rbind, ins), "demos/data/insoles.csv", row.names = FALSE)
cat("Exported insoles.csv\n")

# --- Demo 27: constrained baseline (cLDA) ---
# training_rct (SIMULATED): a randomised trial, 40 children assigned 20/20 to
# a training or a waitlist group, reaction time (ms) measured before and after,
# six trials per session, gamma-distributed around the session mean (CV 20 %).
# On the log scale the session mean is the sum of: the child's level (SD
# 0.15), the session's own deviation (SD 0.10, which is what makes a group that
# starts slow by chance look faster afterwards: regression to the mean), a
# general retest gain at post (3 %) and the training effect (10 % faster). Four
# children drop out after the baseline. The seed is one where randomisation
# left the waitlist group 13 % slower at baseline.
gen_rct <- function(seed) {
  set.seed(seed)
  out <- list()
  ids <- sprintf("C%02d", 1:40)
  grp <- sample(rep(c("Waitlist", "Training"), 20))
  drop <- sample(ids, 4)                 # measured at pre only
  for (i in seq_along(ids)) {
    u_s <- rnorm(1, 0, 0.15)
    for (tm in c("pre", "post")) {
      if (tm == "post" && ids[i] %in% drop) next
      eff <- if (tm == "post") log(0.97) + (grp[i] == "Training") * log(0.90) else 0
      mu <- exp(log(650) + u_s + eff + rnorm(1, 0, 0.10))
      out[[length(out) + 1]] <- data.frame(
        child = ids[i], group = grp[i], time = tm, trial = 1:6,
        rt = round(rgamma(6, shape = 1 / 0.2^2, rate = 1 / 0.2^2 / mu)))
    }
  }
  do.call(rbind, out)
}
write.csv(gen_rct(25), "demos/data/training_rct.csv", row.names = FALSE)
cat("Exported training_rct.csv\n")

# --- Demo 28: Machines (within factor with repeats per cell; x_within) ---
mach <- as.data.frame(nlme::Machines)
mach$Worker <- as.character(mach$Worker)
mach$Machine <- as.character(mach$Machine)
write.csv(mach, "demos/data/machines.csv", row.names = FALSE)
cat("Exported machines.csv\n")

cat("\nDone. All datasets written to demos/data/\n")
