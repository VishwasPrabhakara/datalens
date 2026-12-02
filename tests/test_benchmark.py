import pandas as pd

from scripts.run_benchmark import canonical_rows


def test_canonical_rows_ignores_column_and_row_order():
    a = pd.DataFrame({"Genre": ["Rock", "Jazz"], "n": [3, 1]})
    b = pd.DataFrame({"count": [1, 3], "name": ["Jazz", "Rock"]})
    assert canonical_rows(a) == canonical_rows(b)


def test_canonical_rows_tolerates_float_noise_but_not_extra_columns():
    a = pd.DataFrame({"x": [77.24]})
    assert canonical_rows(a) == canonical_rows(pd.DataFrame({"y": [77.23999999999998]}))
    assert canonical_rows(a) != canonical_rows(pd.DataFrame({"y": [77.24], "id": [1]}))


def test_canonical_rows_handles_duplicate_column_names():
    df = pd.DataFrame([["Ann", "Bo"]], columns=["FirstName", "FirstName"])
    assert canonical_rows(df) == [("Ann", "Bo")]
