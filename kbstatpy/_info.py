"""kbstatpy.info(): what is running, in a form to paste when asking for help."""
import os
import platform
import subprocess
import sys


def _where(kind, pkg_dir):
    root = os.path.dirname(pkg_dir)
    if kind == 'colab':
        return 'Colab'
    if kind == 'clone':
        try:
            branch = subprocess.run(['git', '-C', root, 'rev-parse', '--abbrev-ref', 'HEAD'],
                                    capture_output=True, text=True, timeout=10).stdout.strip()
        except Exception:
            branch = ''
        return 'git checkout' + (f', branch {branch}' if branch else '') + f' ({root})'
    return f'pip ({pkg_dir})'


def _r_home():
    try:
        import rpy2.robjects as ro
        return str(ro.r('R.home()')[0])
    except Exception:
        return 'unknown'


def info():
    """Print the running kbstatpy version and what it runs on.

    The version with its release date, how kbstatpy is installed (git checkout
    with its branch, pip, or Colab), and the Python, R and R packages of this
    session. Paste it when asking for help: it answers the first questions.
    If update() has installed a newer version that the session has not loaded
    yet, it says so.
    """
    import kbstatpy
    from ._update import PKG_DIR, _install_kind, _read_version
    from .kbstat import _r_versions

    lines = [f'kbstatpy {kbstatpy._VERSION} (released {kbstatpy._RELEASE_DATE})']
    on_disk = _read_version(PKG_DIR)
    if on_disk not in ('?', kbstatpy._VERSION):
        lines.append(f'  {"Installed":<15}: {on_disk}, not loaded yet: restart the kernel')
    lines += [
        f'  {"Installed as":<15}: {_where(_install_kind(), PKG_DIR)}',
        f'  {"Python":<15}: {platform.python_version()} ({sys.executable})',
        f'  {"R and packages":<15}: {_r_versions()}',
        f'  {"R home":<15}: {_r_home()}',
        f'  {"Platform":<15}: {platform.platform()}',
    ]
    print('\n'.join(lines))
