#!/usr/bin/env python3
"""Result tables are written as .csv by default; options.table_out chooses.

The guarded failure mode: the result tables were written only as .xlsx, and
JupyterLab cannot open .xlsx at all. It has no viewer for the format, falls back
to its text editor and reports the file as "not UTF-8 encoded", so on the
JupyterHub a student could open Summary.txt and Data.csv but none of the tables.
Nothing in the package failed, which is why it went unnoticed until a class tried.

Checked here: by default each table is a .csv and no .xlsx is written;
table_out = 'xlsx' gives the old .xlsx only; 'csv, xlsx' gives both, with the
same columns and values; an unknown format raises instead of writing no tables;
a sheet of a multi-sheet table gets its own file, named after the table and the
sheet.

Needs R.

Run:  python3 tests/test_table_out.py
"""
import os
import shutil
import sys
import warnings

import matplotlib
matplotlib.use('Agg')

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from kbstatpy.kbstat import Kbstat            # noqa: E402
from kbstatpy.options import KbstatOptions    # noqa: E402

OUT = '/tmp/kbstatpy_table_out'
TABLES = ('Anova', 'Posthoc_group', 'Statistics', 'ModelComparison')


def toy(n_subj=10, seed=1):
    rng = np.random.default_rng(seed)
    rows = []
    for s in range(n_subj):
        re_ = rng.normal(scale=0.3)
        for g in ('a', 'b'):
            for c in ('x', 'y'):
                for _ in range(3):
                    mu = 2 + re_ + (0.5 if g == 'b' else 0) + (0.3 if c == 'y' else 0)
                    rows.append({'score': mu + rng.normal(scale=0.4), 'group': g,
                                 'condition': c, 'subject': f's{s}'})
    return pd.DataFrame(rows)


def run(name, **kw):
    out = os.path.join(OUT, name)
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(out)
    csv = os.path.join(out, 'toy.csv')
    toy().to_csv(csv, index=False)
    o = KbstatOptions()
    o.in_file, o.out_dir, o.figure_display = csv, out, 'save_only'
    o.formula = 'score ~ group * condition + (1|subject)'
    o.model_comparison = True
    o.save_script = False
    for k_, v in kw.items():
        setattr(o, k_, v)
    with warnings.catch_warnings():
        warnings.simplefilter('ignore')
        Kbstat(o).run_save()
    return os.path.join(out, 'score')


def has(d, stem, ext):
    return os.path.exists(os.path.join(d, f'{stem}.{ext}'))


def test_default_is_csv_only():
    d = run('default')
    for stem in TABLES:
        assert has(d, stem, 'csv'), f'{stem}.csv missing'
        assert not has(d, stem, 'xlsx'), f'{stem}.xlsx written although the default is csv'


def test_xlsx_gives_the_workbooks_only():
    d = run('xlsx', table_out='xlsx')
    for stem in TABLES:
        assert has(d, stem, 'xlsx'), f'{stem}.xlsx missing'
        assert not has(d, stem, 'csv'), f'{stem}.csv written although table_out is xlsx'
    assert os.path.exists(os.path.join(d, 'Data.csv')), 'Data.csv is not a result table and must stay'


def test_both_formats_carry_the_same_table():
    d = run('both', table_out='csv, xlsx')
    for stem in TABLES:
        pd.testing.assert_frame_equal(pd.read_excel(os.path.join(d, f'{stem}.xlsx')),
                                      pd.read_csv(os.path.join(d, f'{stem}.csv')),
                                      check_dtype=False, rtol=1e-9)


def test_an_unknown_format_raises():
    try:
        Kbstat._table_formats('xslx')
    except ValueError as e:
        assert 'table_out' in str(e), e
    else:
        raise AssertionError("table_out='xslx' was accepted; it would write no tables")
    assert Kbstat._table_formats('') == ['csv']
    assert Kbstat._table_formats(['xlsx', 'CSV']) == ['csv', 'xlsx']
    assert Kbstat._table_formats('both') == ['csv', 'xlsx']


def test_a_sheet_gets_its_own_file():
    d = os.path.join(OUT, 'sheet')
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d)
    tbl = pd.DataFrame({'from': [1, 4], 'to': [3, 9]})
    Kbstat(KbstatOptions())._write_table(None, d, 'Curve', sheets=[('Clusters', tbl)])
    assert os.path.exists(os.path.join(d, 'Curve_Clusters.csv')), os.listdir(d)
    pd.testing.assert_frame_equal(pd.read_csv(os.path.join(d, 'Curve_Clusters.csv')), tbl)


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
    print(f'\n{"all tests passed" if not failures else f"{failures} test(s) FAILED"}')
    sys.exit(1 if failures else 0)
