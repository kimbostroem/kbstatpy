#!/usr/bin/env python3
"""A misspelt option name warns, naming the option probably meant.

The guarded failure mode: KbstatOptions is a dataclass, which accepts any
attribute, so options.interations = 2 or options.distributon = 'poisson' was
stored without a word and the analysis ran with the default -- a typo became
a different model, and nothing in the output said so. Also guarded: no
warning for the real options, for private attributes, for a deepcopy (every
multi-y run copies the options), or anywhere in an ordinary run, where a
spurious warning would teach people to ignore it.

Needs R (kbstatpy imports it).

Run:  python3 tests/test_unknown_option.py
"""
import copy
import os
import shutil
import sys
import warnings

import matplotlib
matplotlib.use('Agg')

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from kbstatpy.kbstat import Kbstat                 # noqa: E402
from kbstatpy.options import KbstatOptions         # noqa: E402

OUT = '/tmp/kbstatpy_unknown_option'


def caught(fn):
    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter('always')
        fn()
    return [str(x.message) for x in w if 'not a kbstatpy option' in str(x.message)]


def test_typo_warns_with_suggestion():
    o = KbstatOptions()
    msgs = caught(lambda: setattr(o, 'distributon', 'poisson'))
    assert msgs and 'did you mean options.distribution?' in msgs[0], msgs
    msgs = caught(lambda: setattr(o, 'trial', 'rep'))
    assert msgs and 'options.nested' in msgs[0], msgs
    msgs = caught(lambda: setattr(o, 'qwertz', 1))
    assert msgs and 'did you mean' not in msgs[0], msgs


def test_real_options_private_names_and_copies_are_silent():
    o = KbstatOptions()

    def setall():
        o.y, o.x, o.id, o.nested, o.binomial_n = 'y', 'g', 's', 'c', 10
        o.constraint = 'g != "a"'        # a documented synonym
        o._private = 1
        copy.deepcopy(o)
    assert caught(setall) == []


def test_an_ordinary_run_is_silent():
    if os.path.isdir(OUT):
        shutil.rmtree(OUT)
    o = KbstatOptions()
    o.in_file = os.path.join(o.demo_dir, 'data', 'sleepstudy.csv')
    o.out_dir, o.figure_display, o.save_script = OUT, 'save_only', False
    o.y, o.x, o.id, o.nested = 'Reaction', 'Period', 'Subject', 'Period'
    assert caught(lambda: Kbstat(o).run_save()) == []


if __name__ == '__main__':
    failures = 0
    for name, fn in sorted(globals().items()):
        if name.startswith('test_') and callable(fn):
            try:
                fn()
                print(f'PASS  {name}')
            except AssertionError as e:
                failures += 1
                print(f'FAIL  {name}\n      {e}')
            except Exception as e:                      # noqa: BLE001
                failures += 1
                print(f'ERROR {name}\n      {type(e).__name__}: {e}')
    if failures:
        print(f'\n{failures} test(s) FAILED')
        sys.exit(1)
    print('\nall tests passed')
