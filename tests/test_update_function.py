#!/usr/bin/env python3
"""Tests for kbstatpy.update() and the R minimum versions the installers honour.

update() pulls or reinstalls kbstatpy, asks R which packages it has, and runs
the platform's installer when one is missing or too old. None of that may
happen for real in a test, so every command goes through a fake runner that
records it and answers like git, pip and Rscript would. The installation is a
fake package folder (an __init__.py with a version and an r_requirements.txt),
a git checkout when a .git folder sits beside it.

What is guarded:
  * a clean checkout of master is pulled; a checkout on another branch, or with
    local changes, is left alone (a development checkout, like the author's);
  * a pip installation is reinstalled from GitHub, with and without its
    dependencies;
  * R is asked in a separate process, and only a missing or too old package
    starts the installer: on a hub the hub installer for this very environment,
    in a checkout install_mac_linux.sh with this kernel's python3 first on PATH;
  * where no installer can run from inside the session, it says what to do;
  * without a connection to GitHub it says so and runs nothing; with the newest
    release installed it skips the reinstall but still checks R;
  * the three installers list exactly the packages of r_requirements.txt, and
    the R and bash code that applies the minimum versions does so.

The installer checks at the end use R and bash, not the network.

Run:  python3 tests/test_update_function.py
"""
import importlib.util
import os
import re
import shutil
import subprocess
import sys
import tempfile
import types
from contextlib import redirect_stdout
from io import StringIO

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REQS = os.path.join(ROOT, 'kbstatpy', 'r_requirements.txt')


def _load():
    """kbstatpy/_update.py on its own, without importing kbstatpy (and R)."""
    spec = importlib.util.spec_from_file_location(
        'kb_update_under_test', os.path.join(ROOT, 'kbstatpy', '_update.py'))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _fake_install(version='1.0.0', reqs='glmmTMB >= 1.1.10\nemmeans\n', git=True):
    root = tempfile.mkdtemp(prefix='kbstatpy_update_')
    pkg = os.path.join(root, 'kbstatpy')
    os.makedirs(pkg)
    with open(os.path.join(pkg, '__init__.py'), 'w') as fh:
        fh.write(f'__version__ = "{version}"\n')
    with open(os.path.join(pkg, 'r_requirements.txt'), 'w') as fh:
        fh.write('# test\n' + reqs)
    if git:
        os.makedirs(os.path.join(root, '.git'))
    return root, pkg


class Runner:
    """Records commands and answers them: branch, dirty, R versions, and an
    optional new version written by `git pull` / pip."""

    def __init__(self, pkg, branch='master', dirty='', r_out='glmmTMB 1.1.14\nemmeans 2.0.3\n',
                 r_status=0, new_version=None, fail=()):
        self.pkg, self.branch, self.dirty = pkg, branch, dirty
        self.r_out, self.r_status, self.new_version, self.fail = r_out, r_status, new_version, fail
        self.calls = []

    def __call__(self, cmd, capture=False, env=None, cwd=None):
        self.calls.append((cmd, env))
        text = ' '.join(cmd)
        if any(f in text for f in self.fail):
            return 1, ''
        if 'rev-parse' in cmd:
            return 0, self.branch + '\n'
        if 'status' in cmd and '--porcelain' in cmd:
            return 0, self.dirty
        if cmd[0].endswith('Rscript'):
            return self.r_status, self.r_out
        if ('pull' in cmd or 'install' in cmd) and self.new_version:
            with open(os.path.join(self.pkg, '__init__.py'), 'w') as fh:
                fh.write(f'__version__ = "{self.new_version}"\n')
        return 0, ''

    def ran(self, word):
        return [c for c, _ in self.calls if any(word in part for part in c)]


def _update(mod, pkg, runner, hub=False, colab=False, latest='9.0.0'):
    mod.PKG_DIR = pkg
    mod.latest_version = lambda url=None, timeout=None: latest
    mod._rscript = lambda: 'Rscript'
    saved = {k: os.environ.get(k) for k in ('JUPYTERHUB_USER',)}
    os.environ.pop('JUPYTERHUB_USER', None)
    if hub:
        os.environ['JUPYTERHUB_USER'] = 'student'
    if colab:
        sys.modules['google.colab'] = types.ModuleType('google.colab')
    out = StringIO()
    try:
        with redirect_stdout(out):
            ok = mod.update(run=runner)
    finally:
        sys.modules.pop('google.colab', None)
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    return ok, out.getvalue()


# --- the requirements file -------------------------------------------------

def test_requirements_parse():
    mod = _load()
    root, pkg = _fake_install(reqs='glmmTMB >= 1.1.10  # why\nlme4>=1.1-35\nemmeans\n\n')
    reqs = mod.read_r_requirements(os.path.join(pkg, 'r_requirements.txt'))
    assert reqs == [('glmmTMB', '1.1.10'), ('lme4', '1.1-35'), ('emmeans', '')], reqs
    assert mod._version_key('1.1-37') == (1, 1, 37)
    assert mod._version_key('1.1-37') > mod._version_key('1.1.9')


def test_r_shortfalls():
    mod = _load()
    reqs = [('glmmTMB', '1.1.10'), ('emmeans', ''), ('DHARMa', ''), ('lme4', '1.1-35')]
    run = Runner(None, r_out='glmmTMB 1.1.9\nemmeans 2.0.3\nDHARMa NA\nlme4 1.1-37\n')
    short = mod.r_shortfalls(reqs, 'Rscript', run)
    assert short == [('glmmTMB', '1.1.10', '1.1.9'), ('DHARMa', '', None)], short
    assert mod.r_shortfalls(reqs, 'Rscript', Runner(None, r_status=1, r_out='')) is None


def test_installers_list_the_required_packages():
    mod = _load()
    want = sorted(n for n, _ in mod.read_r_requirements(REQS))
    for name in ('install_mac_linux.sh', 'install_windows.ps1'):
        src = open(os.path.join(ROOT, name), encoding='utf-8').read()
        block = re.search(r'pkgs <- c\((.*?)\)', src, re.S).group(1)
        got = sorted(re.findall(r'"([^"]+)"', block))
        assert got == want, (name, got, want)
    hub = open(os.path.join(ROOT, 'install_jupyterhub.sh'), encoding='utf-8').read()
    pkgs = re.search(r'^PKGS="(.*?)"', hub, re.S | re.M).group(1).split()
    got = sorted(p[2:] for p in pkgs if p.startswith('r-') and p != 'r-base')
    assert got == sorted(n.lower() for n in want), (got, want)


# --- update() --------------------------------------------------------------

def test_clean_master_checkout_is_pulled():
    mod = _load()
    root, pkg = _fake_install()
    run = Runner(pkg, new_version='1.1.0')
    ok, out = _update(mod, pkg, run)
    assert ok, out
    assert run.ran('pull') and ['git', '-C', root, 'pull', '--ff-only', 'origin', 'master'] in [c for c, _ in run.calls]
    assert any(c[:3] == [sys.executable, '-m', 'pip'] and '-e' in c for c, _ in run.calls), run.calls
    assert not run.ran('install_mac_linux.sh'), 'installer ran although R is current'
    assert 'updated from 1.0.0 to 1.1.0' in out and 'Restart' in out, out


def test_development_checkout_is_left_alone():
    mod = _load()
    for kw, says in (({'branch': 'develop'}, 'branch develop'),
                     ({'dirty': ' M kbstatpy/kbstat.py\n'}, 'local changes')):
        root, pkg = _fake_install()
        run = Runner(pkg, **kw)
        ok, out = _update(mod, pkg, run)
        assert not ok and says in out, (kw, out)
        assert not run.ran('pull') and not run.ran('Rscript'), (kw, run.calls)


def test_pip_install_is_reinstalled():
    mod = _load()
    root, pkg = _fake_install(git=False)
    run = Runner(pkg, new_version='9.0.0')
    ok, out = _update(mod, pkg, run)
    assert ok, out
    pips = [c for c, _ in run.calls if c[:3] == [sys.executable, '-m', 'pip']]
    assert len(pips) == 2 and all(mod.REPO_URL in c for c in pips), pips
    assert '--no-deps' not in pips[0] and '--no-deps' in pips[1], pips
    assert 'updated from 1.0.0 to 9.0.0' in out, out


def test_hub_runs_its_installer_for_this_environment():
    mod = _load()
    root, pkg = _fake_install(git=False)

    def fake_retrieve(url, path):
        assert url.endswith('install_jupyterhub.sh'), url
        open(path, 'w').write('#!/bin/bash\n')
    mod.urllib.request.urlretrieve = fake_retrieve
    run = Runner(pkg, r_out='glmmTMB 1.1.9\nemmeans 2.0.3\n')
    ok, out = _update(mod, pkg, run, hub=True)
    assert ok, out
    inst = [(c, e) for c, e in run.calls if c[0] == 'bash']
    assert len(inst) == 1 and inst[0][0][1].endswith('install_jupyterhub.sh'), run.calls
    env = inst[0][1]
    assert env['KBSTATPY_ENV'] == sys.prefix and env['KBSTATPY_NONINTERACTIVE'] == '1', env
    assert 'glmmTMB (have 1.1.9, need 1.1.10)' in out, out


def test_checkout_runs_the_mac_linux_installer_with_this_python():
    if os.name == 'nt':
        return
    mod = _load()
    root, pkg = _fake_install()
    run = Runner(pkg, r_out='glmmTMB 1.1.14\nemmeans NA\n')
    ok, out = _update(mod, pkg, run)
    assert ok, out
    inst = [(c, e) for c, e in run.calls if c[0] == 'bash']
    assert inst and inst[0][0][1] == os.path.join(root, 'install_mac_linux.sh'), run.calls
    first = inst[0][1]['PATH'].split(os.pathsep)[0]
    assert os.path.realpath(os.path.join(first, 'python3')) == os.path.realpath(sys.executable)
    assert 'emmeans (have none)' in out and 'R packages updated' in out, out


def test_no_installer_from_here_says_what_to_do():
    mod = _load()
    root, pkg = _fake_install(git=False)                    # pip, not on a hub
    run = Runner(pkg, r_out='glmmTMB 1.1.9\nemmeans 2.0.3\n')
    ok, out = _update(mod, pkg, run)
    assert not ok and 'Close Python' in out and 'INSTALL.md' in out, out
    assert not [c for c, _ in run.calls if c[0] == 'bash'], run.calls


def test_failures_are_reported():
    mod = _load()
    root, pkg = _fake_install()
    ok, out = _update(mod, pkg, Runner(pkg, fail=('pull',)))
    assert not ok and 'git pull failed' in out, out
    ok, out = _update(mod, pkg, Runner(pkg, r_status=1, r_out=''))
    assert ok and 'R packages not checked' in out, out


def test_offline_changes_nothing():
    mod = _load()
    for git in (True, False):
        root, pkg = _fake_install(git=git)
        run = Runner(pkg)
        ok, out = _update(mod, pkg, run, latest=None)
        assert not ok and 'Could not reach GitHub' in out and 'Nothing was changed' in out, out
        assert not run.calls, run.calls


def test_current_version_skips_the_reinstall():
    mod = _load()
    for git, latest in ((True, '1.0.0'), (False, '1.0.0'), (True, '0.9.0')):
        # 0.9.0: a development checkout ahead of the newest release is current too
        root, pkg = _fake_install(git=git)
        run = Runner(pkg, branch='develop')
        ok, out = _update(mod, pkg, run, latest=latest)
        assert ok, (git, latest, out)
        assert not run.ran('pull') and not run.ran('pip') and not run.ran('rev-parse'), run.calls
        assert run.ran('Rscript'), 'R not checked'
        assert 'kbstatpy 1.0.0 is already the newest release, and its R packages are up to date.' in out, out


def test_current_version_still_updates_r():
    mod = _load()
    root, pkg = _fake_install()
    run = Runner(pkg, r_out='glmmTMB 1.1.9\nemmeans 2.0.3\n')
    ok, out = _update(mod, pkg, run, latest='1.0.0')
    assert ok and not run.ran('pull'), (out, run.calls)
    assert [c for c, _ in run.calls if c[0] == 'bash'], 'installer did not run'
    assert 'already the newest release; R packages updated' in out, out


def test_installed_but_not_loaded_says_restart():
    mod = _load()
    root, pkg = _fake_install(version='1.1.0')
    fake = types.ModuleType('kbstatpy')
    fake._VERSION = '1.0.0'
    saved = sys.modules.get('kbstatpy')
    sys.modules['kbstatpy'] = fake
    try:
        ok, out = _update(mod, pkg, Runner(pkg), latest='1.1.0')
    finally:
        if saved is None:
            sys.modules.pop('kbstatpy', None)
        else:
            sys.modules['kbstatpy'] = saved
    assert ok and 'not loaded yet (this session runs 1.0.0)' in out and 'Restart' in out, out


def test_colab_needs_nothing():
    mod = _load()
    root, pkg = _fake_install()
    run = Runner(pkg)
    ok, out = _update(mod, pkg, run, colab=True)
    assert ok and 'Colab' in out and not run.calls, (out, run.calls)


# --- the installers apply the minimums -------------------------------------

def _req_file(text):
    path = os.path.join(tempfile.mkdtemp(), 'r_requirements.txt')
    open(path, 'w').write(text)
    return path


def test_hub_installer_turns_minimums_into_conda_specs():
    if not shutil.which('bash'):
        return
    src = open(os.path.join(ROOT, 'install_jupyterhub.sh'), encoding='utf-8').read()
    block = src[src.index('PKGS="python'):src.index('\napply_r_minimums\n') + len('\napply_r_minimums\n')]
    req = _req_file('# x\nglmmTMB >= 1.1.10\nlme4 >= 1.1-35  # note\nemmeans\n')
    out = subprocess.run(['bash', '-c', block + 'echo "$PKGS"'], capture_output=True, text=True,
                         env=dict(os.environ, KBSTATPY_R_REQUIREMENTS=req)).stdout.split()
    assert 'r-glmmtmb>=1.1.10' in out and 'r-lme4>=1.1_35' in out, out
    assert 'r-glmmtmb' not in out and 'r-emmeans' in out and 'python=3.12' in out, out


def _r_step(installer, start, end):
    src = open(os.path.join(ROOT, installer), encoding='utf-8').read()
    i = src.index(start) + len(start)
    code = src[i:src.index(end, i)]
    return re.sub(r'install\.packages\(todo[^)]*\)', 'cat("WOULD INSTALL:", todo, "\\\\n")', code)


def test_installer_r_steps_update_too_old_packages():
    if not shutil.which('Rscript'):
        return
    req = _req_file('glmmTMB >= 99.0\nemmeans >= 1.0  # met\nlme4 >= 1.1-30\nDHARMa\n')
    for installer, start, end in (('install_mac_linux.sh', "Rscript -e '", "\n' || {"),
                                  ('install_windows.ps1', "$rCode = @'\n", "\n'@")):
        code = _r_step(installer, start, end)
        path = os.path.join(tempfile.mkdtemp(), 'step.R')
        open(path, 'w').write(code)
        r = subprocess.run(['Rscript', path], capture_output=True, text=True,
                           env=dict(os.environ, KBSTATPY_R_REQUIREMENTS=req))
        assert 'WOULD INSTALL: glmmTMB \n' in r.stdout, (installer, r.stdout, r.stderr[-800:])
        assert 'older than kbstatpy needs: glmmTMB' in r.stdout, (installer, r.stdout)


if __name__ == '__main__':
    failures = 0
    for name, fn in sorted(globals().items()):
        if name.startswith('test_') and callable(fn):
            try:
                fn()
                print('PASS  ' + name)
            except AssertionError as e:
                failures += 1
                print('FAIL  ' + name + '\n      ' + str(e)[:800])
            except Exception as e:
                failures += 1
                print('ERROR ' + name + '\n      ' + type(e).__name__ + ': ' + str(e)[:800])
    print('\n' + ('all tests passed' if not failures
                  else str(failures) + ' test(s) FAILED'))
    sys.exit(1 if failures else 0)
