import numpy as np
import pytest
from greencasa.audit_p2 import classer, otsu, pourcentages


def test_deux_groupes_et_valeurs_absentes():
    x = np.array([0, 0, 0.1, 0.8, 0.9, 1, np.nan, np.inf])
    assert otsu(x) == pytest.approx(0.1)


@pytest.mark.parametrize("x", [[np.nan], [0.2, 0.2], []])
def test_pas_de_separation_possible(x):
    with pytest.raises(ValueError):
        otsu(x)


def test_seuil_strict_et_precision_du_raster():
    x = np.array([0.29, 0.30, 0.31], dtype="float32")
    assert classer(x, .3).tolist() == [False, False, True]
    assert pourcentages(x, {"s": .3})["s_pct"] == pytest.approx(100 / 3)


def test_minimum_de_variance_par_recherche_exhaustive():
    x = np.random.default_rng(43).normal(size=85).astype("float32").astype(float)
    def cout(s):
        a, b = x[x <= s], x[x > s]
        return a.size * a.var() + b.size * b.var()
    assert otsu(x) == min(np.unique(x)[:-1], key=cout)
