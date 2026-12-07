import os as _os
import sys as _sys
import time as _time

# In a notebook, say that R is starting before it does: the first import loads
# R and its packages, which takes seconds on a laptop and up to a minute on a
# small cloud share (a JupyterHub, Colab), and until now the cell sat there
# without a word, which looked like a hang. Only in a notebook kernel
# (ipykernel); a script's output stays as it was, since tools read it.
# KBSTATPY_QUIET=1 silences it there too.
_ANNOUNCE = 'ipykernel' in _sys.modules and not _os.environ.get('KBSTATPY_QUIET')
_t0 = _time.monotonic()
_update_check = None
if _ANNOUNCE:
    print('kbstatpy: starting R and loading its packages '
          '(the first time in a session this can take up to a minute) ...', flush=True)
    # While R starts, look up whether a newer kbstatpy has been released
    # (notebooks only, in the background, silent on any failure: _update.py).
    from ._update import start as _start_update_check
    _update_check = _start_update_check()

from ._windows import prepare_r_dll_path, silence_r_cmd_config  # noqa: E402

# Before any import that reaches rpy2, and hence before R starts: on Windows R
# only finds its own DLLs once its bin folder is on the process search path
# (see _windows.py). A no-op elsewhere.
prepare_r_dll_path()

# Also before rpy2: on Windows rpy2 probes `R CMD config`, which needs `sh`
# from Rtools and otherwise prints a shell error to the console on every
# import. The failure is already handled by rpy2; only the noise is new.
silence_r_cmd_config()

# rpy2 first tries its compiled "API mode" and, where that does not match the
# installed R (seen with python.org builds on macOS), falls back to "ABI mode",
# which works. It reports the fallback as two warnings that read like a
# failure. Hide just those; a real failure of both modes still logs an error
# and raises.
import logging as _logging  # noqa: E402
_openrlib_log = _logging.getLogger('rpy2.rinterface_lib.openrlib')
_level = _openrlib_log.level
_openrlib_log.setLevel(_logging.ERROR)

from ._scriptdir import chdir, script_dir  # noqa: E402
from .options import KbstatOptions   # noqa: E402
from .kbstat import Kbstat           # noqa: E402
from ._update import update          # noqa: E402
from ._info import info              # noqa: E402

_openrlib_log.setLevel(_level)

__version__ = "1.63.0"
__release_date__ = "2026-12-07"    # bumped with __version__ at every release
# Private copies, taken before any user code runs. Reports (Summary.txt) read
# these, so assigning to kbstatpy.version or kbstatpy.__version__ changes only
# that name, never the version a report says ran. The literals above stay the
# source: the build and the update notice of every installation read them.
_VERSION, _RELEASE_DATE = __version__, __release_date__
version = __version__              # the running version, for people
__all__ = ["Kbstat", "KbstatOptions", "chdir", "script_dir", "update", "info",
           "version", "__version__", "__release_date__"]

if _ANNOUNCE:
    print(f'kbstatpy {__version__} ready ({_time.monotonic() - _t0:.0f} s).', flush=True)
    if _update_check is not None:
        _notice = _update_check.notice(__version__)
        if _notice:
            print(_notice, flush=True)
