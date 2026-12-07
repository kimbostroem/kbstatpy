#!/usr/bin/env bash
# ---------------------------------------------------------------------------
# kbstatpy — one-shot setup on a JupyterHub (e.g. JupyterHub.nrw), for people
# without a Google account or who prefer their university's servers.
#
# Run once, in a terminal on the hub or from the template's setup cell:
#
#   curl -sSL https://raw.githubusercontent.com/kimbostroem/kbstatpy/master/install_jupyterhub.sh | bash
#
# It creates a conda environment in the home folder with Python, R and every R
# package kbstatpy needs, installs kbstatpy into it, and registers it as the
# Jupyter kernel "kbstatpy". The home folder persists on a hub, so this is a
# one-off (unlike Colab). Running it again updates kbstatpy and leaves the rest.
#
# Three things a plain `conda create` gets wrong on such hubs, all hit on
# JupyterHub.nrw:
#   - the system conda may ask for the libmamba solver without having it
#     ("non-default solver backend (libmamba) ... not recognized"): use mamba,
#     or fetch micromamba when there is no mamba;
#   - the system envs folder is read-only: create the env by path in $HOME;
#   - the hub has its own R (for RStudio), which rpy2 picks up instead of the
#     env's R, so R packages "are not installed": register the kernel with
#     R_HOME pointing at the env's R.
# ---------------------------------------------------------------------------
# No `set -e`: every step runs, and step 5 decides whether it all worked, so
# the run always ends with a clear message instead of stopping mid-way.

ENV="${KBSTATPY_ENV:-$HOME/envs/kbstat}"
REPO_URL="git+https://github.com/kimbostroem/kbstatpy.git"

# R and the R packages come from conda-forge as matching binaries: nothing is
# compiled, and rpy2 is built against exactly this R. The list is the one in
# demos/colab_setup.sh.
PKGS="python=3.12 pip ipykernel rpy2 r-base r-lme4 r-lmertest r-glmmtmb r-emmeans
      r-pbkrtest r-dharma r-tibble r-broom r-broom.mixed r-report r-see r-parameters
      r-performance r-effectsize r-insight r-datawizard r-bayestestr r-ordinal"

# Minimum R package versions of the newest release, from kbstatpy/r_requirements.txt:
# "glmmTMB >= 1.1.10" turns "r-glmmtmb" into "r-glmmtmb>=1.1.10" (conda writes
# R's 1.1-37 as 1.1_37), so running this again also updates an R package that
# has become too old. KBSTATPY_R_REQUIREMENTS names a local file instead (the
# tests use one); without either, the list stays as it is.
REQ_URL="https://raw.githubusercontent.com/kimbostroem/kbstatpy/master/kbstatpy/r_requirements.txt"
apply_r_minimums() {
    local reqs name op ver pkg
    if [ -n "${KBSTATPY_R_REQUIREMENTS:-}" ]; then
        reqs=$(cat "$KBSTATPY_R_REQUIREMENTS" 2>/dev/null)
    else
        reqs=$(curl -fsSL "$REQ_URL" 2>/dev/null)
    fi
    # shellcheck disable=SC2086  # collapse the list to single spaces on purpose
    PKGS=" $(echo $PKGS) "
    while read -r name op ver _; do
        case "$name" in ''|\#*) continue ;; esac
        [ "$op" = ">=" ] && [ -n "$ver" ] || continue
        pkg="r-$(echo "$name" | tr '[:upper:]' '[:lower:]')"
        PKGS="${PKGS/ $pkg / $pkg>=${ver//-/_} }"
    done <<< "$(echo "$reqs" | sed 's/#.*//')"
    PKGS="${PKGS# }"; PKGS="${PKGS% }"
}
apply_r_minimums

START=$(date +%s)
step() { echo; echo "==> [$1/5] $2"; }
echo "=================================================================="
echo " Installing kbstatpy. This takes a few minutes the first time."
echo " It is finished when you see 'kbstatpy is installed' below and the"
echo " input line (ending in \$) is back. Until then, leave this tab open."
echo "=================================================================="

# 1. A solver that works without touching the system installation.
step 1 "Finding a package manager"
if command -v mamba >/dev/null 2>&1; then
    SOLVER="mamba"
elif command -v micromamba >/dev/null 2>&1; then
    SOLVER="micromamba"
else
    echo "No mamba found: fetching micromamba into ~/bin ..."
    mkdir -p "$HOME/bin"
    curl -Ls https://micro.mamba.pm/api/micromamba/linux-64/latest | tar -xj -C "$HOME" bin/micromamba
    SOLVER="$HOME/bin/micromamba"
fi
echo "    using $SOLVER"

# 2. The environment, by path in the home folder. An existing env is
#    completed rather than skipped, so a run that was interrupted (closed tab,
#    lost connection) is repaired by simply running this again.
#    mamba's progress bars do not overwrite themselves in the hub's terminal:
#    every redraw became a new line, hundreds of lines of "━━━━", which looks
#    like an error. So: no progress bars (and their lines filtered, should any
#    come through), and a heartbeat every 20 s as the sign of life instead.
heartbeat() {
    while sleep 20; do
        e=$(( $(date +%s) - START ))
        printf '    ... still working (%d:%02d)\n' $((e / 60)) $((e % 60))
    done
}
if [ -x "$ENV/bin/python" ]; then
    step 2 "Checking the environment in $ENV (installs only what is missing)"
    ACTION="install"
else
    step 2 "Creating the environment in $ENV: Python, R and R packages (the long step)"
    ACTION="create"
fi
heartbeat & HEARTBEAT=$!
# shellcheck disable=SC2086  # PKGS is a word list on purpose
MAMBA_NO_PROGRESS_BARS=1 "$SOLVER" "$ACTION" -y -p "$ENV" -c conda-forge $PKGS 2>&1 \
    | grep --line-buffered -v '━'
kill "$HEARTBEAT" 2>/dev/null; wait "$HEARTBEAT" 2>/dev/null

# glmmTMB is compiled against one TMB version, but conda-forge's r-glmmtmb
# asks only for r-tmb >= 1.9.0, so the solver pairs it with the newest TMB.
# glmmTMB then warns on every load ("package version mismatch") and does not
# guarantee its results. Install the TMB it was built with. Checked on every
# run, so running the installer again also repairs an existing environment.
#
# The hub sets R_HOME for its own R, and the env's Rscript then prints
# "WARNING: ignoring environment value of R_HOME" on stdout. Read as the two
# versions, that line made the installer ask for "r-tmb=WARNING:" (libmamba:
# 'Empty package name'). So R_HOME is dropped for this call, and only a line of
# two version numbers is taken; anything else skips the check with a note.
tmb_versions() {
    env -u R_HOME "$ENV/bin/Rscript" -e 'cat(as.character(suppressWarnings(glmmTMB:::.TMB.build.version)),
                               as.character(packageVersion("TMB")), "\n")' 2>/dev/null \
        | grep -E '^[0-9]+(\.[0-9]+)+ [0-9]+(\.[0-9]+)+ *$' | tail -1
}
read -r TMB_BUILT TMB_HAVE <<< "$(tmb_versions)"
if [ -z "$TMB_HAVE" ]; then
    echo "    (could not read the TMB versions from R; skipping the TMB check)"
elif [ "$TMB_BUILT" != "$TMB_HAVE" ]; then
    echo "    glmmTMB was built with TMB $TMB_BUILT, found $TMB_HAVE: installing TMB $TMB_BUILT"
    MAMBA_NO_PROGRESS_BARS=1 "$SOLVER" install -y -p "$ENV" -c conda-forge "r-tmb=$TMB_BUILT" 2>&1 \
        | grep --line-buffered -v '━' | tail -3
    read -r TMB_BUILT TMB_HAVE <<< "$(tmb_versions)"
    if [ "$TMB_BUILT" != "$TMB_HAVE" ]; then
        echo "    TMB $TMB_BUILT is not available; glmmTMB will warn about the version"
        echo "    mismatch. Results are usually unaffected, but not guaranteed."
    fi
fi

# 3. kbstatpy itself, always the newest from GitHub. The first call brings the
#    Python dependencies; the second replaces kbstatpy even when the version
#    number has not changed since the last run.
step 3 "Installing kbstatpy from GitHub (about a minute)"
"$ENV/bin/pip" install "$REPO_URL" 2>&1 | grep -E "^(Collecting|Successfully|ERROR)" || true
"$ENV/bin/pip" install -q --force-reinstall --no-deps "$REPO_URL"

# 4. The kernel, with R_HOME pinned to the env's R.
step 4 "Registering the Jupyter kernel 'kbstatpy'"
"$ENV/bin/python" -m ipykernel install --user --name kbstat --display-name "kbstatpy" \
    --env R_HOME "$ENV/lib/R"

# 5. Load it the way the kernel will, R included, so a broken installation is
#    reported here and not in the first notebook cell.
step 5 "Checking that kbstatpy loads (starts R once)"
VERSION=$(R_HOME="$ENV/lib/R" "$ENV/bin/python" -c \
    "import IPython, stack_data, kbstatpy; print(kbstatpy.__version__)" 2>/dev/null | tail -1) || true
MIN=$(( ($(date +%s) - START + 59) / 60 ))
echo
echo "=================================================================="
if [ -n "$VERSION" ]; then
    echo " kbstatpy is installed (version $VERSION, took about $MIN min)."
    echo
    echo " Next: reload this page in the browser (F5, or Cmd+R on a Mac)."
    echo " The Launcher then has a 'kbstatpy' tile under Notebook. In a"
    echo " notebook that is already open: Kernel > Change Kernel > kbstatpy."
    echo " You can close this terminal now."
else
    echo " Something went wrong: kbstatpy does not load yet."
    echo " Run the same command once more; it completes what is missing."
    echo " If this message comes again, copy the lines above it and ask for help."
fi
echo "=================================================================="
[ -n "$VERSION" ]
