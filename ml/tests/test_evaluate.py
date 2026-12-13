import pathlib, sys
sys.path.insert(0, str(pathlib.Path(__file__).parents[1]))
import numpy as np
from evaluate import ece, fpr95, hierarchy, predict

def test_fpr95():
    k = np.linspace(0, 1, 101)
    assert fpr95(k, np.zeros(10)) == 0 and fpr95(k, np.ones(10)) == 1 and abs(fpr95(k, k) - .95) < .02

def test_ece():
    assert ece(np.ones(10), np.ones(10)) == 0 and abs(ece(np.full(10, .75), np.r_[np.ones(5), np.zeros(5)]) - .25) < 1e-9

def test_hierarchy_levels():
    n = ["toyota-land-cruiser-j70", "toyota-land-cruiser-j80", "toyota-camry-xv40", "ferrari-458"]
    p = np.array([[.1, .6, .2, .1], [.3, .25, .05, .4]]); h = hierarchy(p, np.array([0, 1]), n)  # wrong generation; wrong class but the right make has more mass
    assert h["generation"]["accuracy"] == 0 and h["model"]["accuracy"] == 1 and h["manufacturer"]["accuracy"] == 1 and h["generation_given_model"] == {"accuracy": 0, "n": 1}

def test_other_mass_lowers_confidence():
    p, c = predict(np.array([[2., 0., 3.]]), 1.0, True); assert p.shape == (1, 2) and c[0] < .3 and p.argmax() == 0
