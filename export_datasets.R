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

cat("\nDone. All datasets written to demos/data/\n")
