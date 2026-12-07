"""Tell a notebook user when a newer kbstatpy has been released, and update it.

An installation on a JupyterHub stays at the version it was installed with;
nothing updates it. In a course that means students on different versions,
and a fix released after their installation never reaches them. So, in a
notebook only, kbstatpy looks up the newest version while R starts and, if it
is newer than the one running, says so and how to update.

The lookup reads `__version__` from the master branch on raw.githubusercontent.com
rather than asking the GitHub API: the API allows 60 unauthenticated requests
an hour per IP address, and a whole class on a university network shares one.
It runs in a background thread with a short timeout, and every failure (no
network, a proxy, a certificate problem) ends in silence: an update notice is
never worth an error message or a delay.

KBSTATPY_NO_UPDATE_CHECK=1 switches it off, as does KBSTATPY_QUIET=1.
KBSTATPY_VERSION_URL points it elsewhere (the tests use a local file).

update() does what the notice asks for, from a notebook cell or a script; see
its docstring.
"""
import os
import re
import subprocess
import sys
import tempfile
import threading
import urllib.request

RAW_URL = 'https://raw.githubusercontent.com/kimbostroem/kbstatpy/master/'
VERSION_URL = RAW_URL + 'kbstatpy/__init__.py'
REPO_URL = 'git+https://github.com/kimbostroem/kbstatpy.git'
INSTALL_DOC = 'https://github.com/kimbostroem/kbstatpy/blob/master/INSTALL.md'
PKG_DIR = os.path.dirname(os.path.abspath(__file__))
TIMEOUT = 2.0


def _as_tuple(version):
    return tuple(int(p) for p in re.findall(r'\d+', version)[:3])


def latest_version(url=None, timeout=TIMEOUT):
    """The newest released version, read from master on GitHub; None when it
    cannot be read (no network, a proxy, a certificate problem)."""
    url = url or os.environ.get('KBSTATPY_VERSION_URL') or VERSION_URL
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            text = r.read(65536).decode('utf-8', 'replace')
        m = re.search(r'^__version__\s*=\s*["\']([^"\']+)["\']', text, re.M)
        return m.group(1) if m else None
    except Exception:
        return None


class UpdateCheck:
    """Look up the newest version in the background; ask for the notice later."""

    def __init__(self):
        self.latest = None
        url = os.environ.get('KBSTATPY_VERSION_URL') or VERSION_URL
        self._thread = threading.Thread(target=self._fetch, args=(url,), daemon=True)
        self._thread.start()

    def _fetch(self, url):
        self.latest = latest_version(url, TIMEOUT)

    def notice(self, installed, wait=1.0):
        """The update notice, or '' when up to date, unknown, or still waiting."""
        self._thread.join(wait)
        if not self.latest:
            return ''
        try:
            if _as_tuple(self.latest) <= _as_tuple(installed):
                return ''
        except ValueError:
            return ''
        how = ('To update: run kbstatpy.update() in a cell, then '
               'Kernel > Restart Kernel.')
        return f'kbstatpy {self.latest} is available (this is {installed}). {how}'


def start():
    """An UpdateCheck, or None where checking is switched off."""
    if os.environ.get('KBSTATPY_NO_UPDATE_CHECK') or os.environ.get('KBSTATPY_QUIET'):
        return None
    return UpdateCheck()


# ---------------------------------------------------------------------------
# update()
# ---------------------------------------------------------------------------
# Three kinds of installation, each updated its own way:
#   clone  a git checkout installed with `pip install -e` (install_mac_linux.sh,
#          install_windows.ps1): `git pull`, but only a clean checkout of master;
#          a development checkout is left to its owner.
#   pip    installed from GitHub with pip (install_jupyterhub.sh): pip again.
#   colab  installed afresh in every session: nothing to do.
# The Python code is then the new release. Its kbstatpy/r_requirements.txt says
# which R packages it needs and how new; R is asked in a separate process (the
# session's own R has the old packages loaded), and if anything is missing or
# too old, the platform's installer runs, again in a separate process. Loaded R
# packages are never replaced from inside the session: that can crash R, and on
# Windows the files are locked.


def _run(cmd, capture=False, env=None, cwd=None):
    """Run a command; return (exit code, output). Streams the output to the
    cell unless capture is set; a program that cannot be started gives 127."""
    try:
        if capture:
            r = subprocess.run(cmd, capture_output=True, text=True, env=env, cwd=cwd)
            return r.returncode, r.stdout
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             text=True, env=env, cwd=cwd, bufsize=1)
        for line in p.stdout:
            print(line, end='', flush=True)
        return p.wait(), ''
    except OSError as exc:
        return 127, str(exc)


def _install_kind(pkg_dir=None):
    pkg_dir = pkg_dir or PKG_DIR
    if 'google.colab' in sys.modules:
        return 'colab'
    if os.path.isdir(os.path.join(os.path.dirname(pkg_dir), '.git')):
        return 'clone'
    return 'pip'


def read_r_requirements(path):
    """[(package, minimum version or '')] from an r_requirements.txt."""
    reqs = []
    with open(path, encoding='utf-8') as fh:
        for line in fh:
            line = line.split('#', 1)[0].strip()
            m = re.match(r'^([A-Za-z0-9.]+)(?:\s*>=\s*([0-9][0-9.-]*))?$', line)
            if m:
                reqs.append((m.group(1), m.group(2) or ''))
    return reqs


def _version_key(version):
    """'1.1-37' -> (1, 1, 37), the way R compares package versions."""
    return tuple(int(p) for p in re.findall(r'\d+', version))


def _rscript():
    """Path of the Rscript that belongs to the session's R."""
    home = os.environ.get('R_HOME')
    if not home:
        try:
            import rpy2.robjects as ro
            home = str(ro.r('R.home()')[0])
        except Exception:
            home = ''
    exe = 'Rscript.exe' if os.name == 'nt' else 'Rscript'
    if home and os.path.exists(os.path.join(home, 'bin', exe)):
        return os.path.join(home, 'bin', exe)
    return exe


def r_shortfalls(reqs, rscript, run=_run):
    """[(package, needed, installed or None)] for every package that is missing
    or older than its minimum; None when R could not be asked."""
    names = ', '.join(f'"{n}"' for n, _ in reqs)
    code = (f'for (p in c({names})) cat(p, tryCatch(as.character(packageVersion(p)), '
            'error = function(e) "NA"), "\\n")')
    status, out = run([rscript, '-e', code], capture=True)
    have = dict(re.findall(r'^(\S+) (\S+)\s*$', out or '', re.M))
    if status != 0 or not have:
        return None
    short = []
    for name, need in reqs:
        got = have.get(name, 'NA')
        if got == 'NA':
            short.append((name, need, None))
        elif need and _version_key(got) < _version_key(need):
            short.append((name, need, got))
    return short


def _read_version(pkg_dir):
    try:
        with open(os.path.join(pkg_dir, '__init__.py'), encoding='utf-8') as fh:
            m = re.search(r'^__version__\s*=\s*["\']([^"\']+)', fh.read(), re.M)
        return m.group(1) if m else '?'
    except OSError:
        return '?'


def _update_clone(clone, run):
    """git pull a clean checkout of master; False, with the reason, otherwise."""
    _, branch = run(['git', '-C', clone, 'rev-parse', '--abbrev-ref', 'HEAD'], capture=True)
    branch = (branch or '').strip()
    if branch != 'master':
        print(f'kbstatpy runs from a git checkout on branch {branch or "?"}, not master:\n'
              f'  {clone}\nThat is a development checkout; update it with git yourself.')
        return False
    _, dirty = run(['git', '-C', clone, 'status', '--porcelain', '--untracked-files=no'],
                   capture=True)
    if (dirty or '').strip():
        print(f'The git checkout has local changes, which an update could overwrite:\n'
              f'  {clone}\nCommit or discard them, then run kbstatpy.update() again.')
        return False
    print('Updating the git checkout ...')
    if run(['git', '-C', clone, 'pull', '--ff-only', 'origin', 'master'])[0] != 0:
        print('git pull failed (see above).')
        return False
    # New Python dependencies, if the release has any; the code itself is the
    # checkout, already current.
    if run([sys.executable, '-m', 'pip', 'install', '-q', '-e', clone])[0] != 0:
        print('pip could not install the dependencies (see above).')
        return False
    return True


def _update_pip(run):
    print('Installing the newest kbstatpy from GitHub ...')
    pip = [sys.executable, '-m', 'pip', 'install', '-q']
    # The first call brings new Python dependencies; the second replaces
    # kbstatpy even when its version number has not changed.
    if (run(pip + [REPO_URL])[0] != 0
            or run(pip + ['--force-reinstall', '--no-deps', REPO_URL])[0] != 0):
        print('pip could not install kbstatpy (see above).')
        return False
    return True


def _installer_command(kind, clone):
    """(command, environment) of the installer that brings R up to date, or
    None where it cannot run from here."""
    env = dict(os.environ, KBSTATPY_NONINTERACTIVE='1')
    if kind == 'pip' and os.environ.get('JUPYTERHUB_USER'):
        script = os.path.join(tempfile.mkdtemp(), 'install_jupyterhub.sh')
        try:
            urllib.request.urlretrieve(RAW_URL + 'install_jupyterhub.sh', script)
        except Exception:
            return None
        # Update the environment this kernel runs in, wherever it was created.
        env['KBSTATPY_ENV'] = sys.prefix
        return ['bash', script], env
    if kind == 'clone' and os.name != 'nt':
        # The installer calls python3 and Rscript: make them this kernel's.
        shim = tempfile.mkdtemp()
        os.symlink(sys.executable, os.path.join(shim, 'python3'))
        r_bin = os.path.dirname(_rscript())
        env['PATH'] = os.pathsep.join(p for p in (shim, r_bin, env.get('PATH', '')) if p)
        return ['bash', os.path.join(clone, 'install_mac_linux.sh')], env
    return None


def update(run=_run):
    """Update kbstatpy to the newest release, and its R packages where needed.

    Run it in a notebook cell (or a script), then restart the kernel: the
    running session keeps the old code until then.

    - A git checkout of master is updated with `git pull`. A checkout on another
      branch, or with local changes, is left alone, with a message.
    - An installation from GitHub with pip (as on a JupyterHub) is reinstalled.
    - On Colab nothing is needed: every session installs the newest release.

    It first asks GitHub for the newest version. Without a connection it says
    so and changes nothing; with that version already installed it skips the
    reinstall and only checks the R packages.

    The new release then says which R packages it needs (r_requirements.txt).
    If one is missing or too old, the installer for this platform runs in a
    separate process, which takes a few minutes. On Windows, R packages cannot
    be replaced while R has them loaded, so there it says what to run instead.

    Returns True when kbstatpy and its R packages are up to date.
    """
    kind = _install_kind()
    if kind == 'colab':
        print('On Colab every session installs the newest kbstatpy: nothing to update.')
        return True
    before = _read_version(PKG_DIR)
    clone = os.path.dirname(PKG_DIR)
    # Ask GitHub first: without a connection nothing can be updated, and that
    # is said plainly rather than in git's or pip's words; with the newest
    # release already installed, the reinstall is skipped (every commit on
    # master is a release with a new number, so equal numbers mean equal code).
    latest = latest_version(timeout=10)
    if latest is None:
        print('Could not reach GitHub (no internet connection?). Nothing was changed.')
        return False
    try:
        current = _as_tuple(latest) <= _as_tuple(before)
    except ValueError:
        current = False
    if not current:
        ok = _update_clone(clone, run) if kind == 'clone' else _update_pip(run)
        if not ok:
            return False
    after = _read_version(PKG_DIR)

    reqs = read_r_requirements(os.path.join(PKG_DIR, 'r_requirements.txt'))
    short = r_shortfalls(reqs, _rscript(), run)
    if short is None:
        print('Could not ask R which packages are installed; R packages not checked.')
    elif short:
        print('R packages to install or update: ' + ', '.join(
            f'{n} (have {have or "none"}' + (f', need {need})' if need else ')')
            for n, need, have in short))
        cmd = _installer_command(kind, clone)
        if cmd is None:
            print('They cannot be updated from inside this session. Close Python, '
                  f'then run the installer again, as described in\n  {INSTALL_DOC}')
            return False
        print('Running the installer; this takes a few minutes ...')
        if run(cmd[0], env=cmd[1])[0] != 0:
            print('The installer did not finish (see above).')
            return False

    # The version this session runs, when kbstatpy is imported: an update
    # installed earlier but not loaded yet still needs the restart.
    running = getattr(sys.modules.get('kbstatpy'), '_VERSION', None)
    restart = 'Restart the kernel (Kernel > Restart Kernel) to use it.'
    if after != before:
        print(f'\nkbstatpy updated from {before} to {after}. {restart}')
    else:
        msg = f'\nkbstatpy {after} is already the newest release'
        if short:
            msg += f'; R packages updated. {restart}'
        elif running and running != after:
            msg += (f', installed but not loaded yet (this session runs {running}). '
                    f'{restart}')
        else:
            msg += ', and its R packages are up to date.'
        print(msg)
    return True
