"""CLV formulas against published results for the CDNOW data (a standard benchmark).

BG/NBD values: Fader, Hardie & Lee (2005). Gamma-Gamma values: Fader & Hardie (2013).
"""
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from src import clv


@pytest.fixture(scope="module")
def cdnow():
    return pd.read_csv(Path(__file__).parent / "fixtures" / "cdnow_summary.csv")


def test_bgnbd_matches_published_parameters(cdnow):
    fitted = clv.fit_bgnbd(cdnow["x"], cdnow["t_x"], cdnow["T"])
    for name, published in {"r": 0.243, "alpha": 4.414, "a": 0.793, "b": 2.426}.items():
        assert fitted[name] == pytest.approx(published, rel=0.01)


def test_gamma_gamma_matches_published_parameters(cdnow):
    repeat = cdnow[cdnow["x"] > 0]
    fitted = clv.fit_gamma_gamma(repeat["x"], repeat["zbar"])
    for name, published in {"p": 6.25, "q": 3.74, "v": 15.44}.items():
        assert fitted[name] == pytest.approx(published, rel=0.02)


def test_published_customer_forecast():
    # The paper's example: x=2, t_x=30.43, T=38.86 gives 1.226 expected purchases in 39 weeks.
    parameters = {"r": 0.243, "alpha": 4.414, "a": 0.793, "b": 2.426, "extra_chance": 0}
    result = clv.expected_orders(parameters, 39, np.array([2.0]), np.array([30.43]), np.array([38.86]))
    assert result[0] == pytest.approx(1.226, abs=0.002)


@pytest.mark.parametrize("extra_chance", [0, 1])
def test_probabilities_and_forecasts_are_sensible(cdnow, extra_chance):
    history = (cdnow["x"], cdnow["t_x"], cdnow["T"])
    parameters = clv.fit_bgnbd(*history, extra_chance)
    alive = clv.probability_alive(parameters, *history)
    assert ((alive >= 0) & (alive <= 1)).all()
    assert (clv.expected_orders(parameters, 52, *history) >= clv.expected_orders(parameters, 26, *history)).all()


def test_order_value_is_between_own_and_overall_average():
    parameters = {"p": 2.0, "q": 3.0, "v": 100.0}  # overall average = 2 x 100 / (3 - 1) = 100
    few, many = clv.expected_order_value(parameters, np.array([1, 50]), np.array([200.0, 200.0]))
    assert 100 < few < many < 200
