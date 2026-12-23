"""Financial logic against hand calculations and a brute-force optimum."""
import itertools

import numpy as np
import pandas as pd
import pytest

from src import config
from src import retention_optimizer as optimizer


def one_customer():
    churn = pd.DataFrame({"customer_id": [1], "churn_probability": [0.5], "recency_days": [10],
                          "order_days": [3], "revenue": [900.0]})
    clv = pd.DataFrame({"customer_id": [1], "expected_revenue_12m": [700.0], "discounted_revenue_12m": [700.0],
                        "expected_order_value": [100.0], "clv_12m_margin": [245.0]})
    return churn, clv


def test_revenue_at_risk_by_hand(monkeypatch):
    # One customer cannot be cut into 3 value bands, so we set the band directly.
    monkeypatch.setattr(optimizer.pd, "qcut", lambda values, *_, **__: pd.Series(["High"] * len(values)))
    ratios = pd.DataFrame({"value_band": ["High"], "lapsed_value_ratio": [0.4]})
    row = optimizer.build_customer_values(*one_customer(), ratios).iloc[0]
    # 700 = 0.5 x kept + 0.5 x 0.4 x kept  ->  kept = 1000, lapsed = 400, at risk = 0.5 x 600 = 300
    assert row["value_if_kept"] == pytest.approx(1000)
    assert row["value_if_lapsed"] == pytest.approx(400)
    assert row["revenue_at_risk"] == pytest.approx(300)


def test_offer_money_by_hand():
    customer = pd.DataFrame({"customer_id": [1], "churn_probability": [0.5], "revenue_at_risk": [300.0],
                             "expected_order_value": [100.0]})
    row = optimizer.evaluate_all_offers(customer, 0.35).set_index("intervention").loc["10% voucher on next order"]
    kept = 1 - 0.5 * (1 - 0.11)                         # 0.555
    assert row["retention_probability_after"] == pytest.approx(kept)
    assert row["expected_revenue_saved"] == pytest.approx(33.0)          # 300 x 0.11
    assert row["campaign_cost"] == pytest.approx(1 + 10 * kept)          # 6.55
    assert row["net_benefit"] == pytest.approx(33 * 0.35 - (1 + 10 * kept))
    assert row["roi"] == pytest.approx(row["net_benefit"] / row["campaign_cost"])


@pytest.mark.parametrize("seed", range(5))
def test_plan_is_close_to_brute_force_optimum(seed):
    random = np.random.default_rng(seed)
    customers = pd.DataFrame({"customer_id": range(5), "churn_probability": random.uniform(0.2, 0.9, 5),
                              "revenue_at_risk": random.uniform(100, 1500, 5),
                              "expected_order_value": random.uniform(50, 500, 5)})
    options, budget = optimizer.evaluate_all_offers(customers), 40.0
    plan, upper_limit = optimizer.choose_offers(optimizer.list_upgrades(options), budget)
    result = optimizer.summarise_plan(optimizer.rows_for_plan(options, plan))
    choices = [[(0.0, 0.0)] + list(zip(group["campaign_cost"], group["net_benefit"]))
               for _, group in options.groupby("customer_id")]
    best = max(sum(net for _, net in combination) for combination in itertools.product(*choices)
               if sum(cost for cost, _ in combination) <= budget)
    largest_step = optimizer.list_upgrades(options)["extra_net"].max()
    assert result["campaign_cost"] <= budget
    assert result["net_benefit"] <= best + 1e-9 <= upper_limit + 1e-6
    assert result["net_benefit"] >= best - largest_step  # theory: greedy loses at most one step


def test_every_effect_assumption_is_ordered():
    for offer in config.INTERVENTIONS:
        assert 0 <= offer["effect_low"] <= offer["effect_base"] <= offer["effect_high"] < 1
