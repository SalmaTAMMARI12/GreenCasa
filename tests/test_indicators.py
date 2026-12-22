import numpy as np, pandas as pd


def test_percent_rank_matches_sql_definition():
    s = pd.Series([5.0, 1.0, 3.0])
    rang = (s.rank(method="min") - 1) / (len(s) - 1)
    assert rang.tolist() == [1.0, 0.0, 0.5]
