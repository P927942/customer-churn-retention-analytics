"""Stage 10 - decide WHO to contact, with WHICH offer, inside a fixed budget.

Money logic for one customer (all values cover the next 12 months):
  value_if_kept        = expected revenue if the customer orders again in the next 90 days
  value_if_lapsed      = what a lapsed customer still spends later (some come back alone)
  revenue at risk      = churn probability x (value_if_kept - value_if_lapsed)
  expected revenue saved = revenue at risk x churn reduction of the offer
  net benefit          = revenue saved x gross margin - campaign cost
  ROI                  = net benefit / campaign cost

IMPORTANT: churn reduction and gross margin are ASSUMPTIONS from config.py, not measured effects.
"""
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from statsmodels.stats.power import NormalIndPower
from statsmodels.stats.proportion import proportion_effectsize

from src import config, plot_style as style
from src.sql_layer import query
from src.utils import get_logger, load_parquet, save_metrics, save_parquet, save_table

log = get_logger("optimizer")
INTERVENTIONS = pd.DataFrame(config.INTERVENTIONS)


def measure_lapsed_value_ratio(order_days):
    """How much do lapsed customers still spend, compared with customers who stayed? (REAL data)

    We take customers active on 9 Dec 2010 and see who ordered in the next 90 days. Then we
    compare spending over the whole following year, relative to spending in the year before.
    """
    cutoff = config.FULL_YEAR_BACKTEST_CUTOFF
    days_after = (order_days["order_date"] - cutoff).dt.days
    before = order_days[days_after.between(-364, 0)].groupby("customer_id")["revenue"].sum()
    last_order = order_days[days_after <= 0].groupby("customer_id")["order_date"].max()
    active = last_order[(cutoff - last_order).dt.days <= config.CHURN_DAYS].index
    table = pd.DataFrame({"spend_before": before.reindex(active)})
    after = order_days[days_after.between(1, 365)].groupby("customer_id")["revenue"].sum()
    stayed = order_days.loc[days_after.between(1, config.CHURN_DAYS), "customer_id"].unique()
    table["spend_after"] = after.reindex(active).fillna(0)
    table["status"] = np.where(table.index.isin(stayed), "kept", "lapsed")
    table["value_band"] = pd.qcut(table["spend_before"], 3, labels=["Low", "Medium", "High"]).astype(str)
    result = table.groupby(["value_band", "status"])[["spend_before", "spend_after"]].sum()
    result["spend_ratio"] = result["spend_after"] / result["spend_before"]
    ratios = result["spend_ratio"].unstack()
    ratios["lapsed_value_ratio"] = ratios["lapsed"] / ratios["kept"]
    return ratios.reset_index()


def build_customer_values(churn_scores, clv, lapsed_ratios):
    """Join risk and value, then calculate revenue at risk for each active customer."""
    table = churn_scores[["customer_id", "churn_probability", "recency_days", "order_days", "revenue"]].merge(
        clv[["customer_id", "expected_revenue_12m", "discounted_revenue_12m", "expected_order_value",
             "clv_12m_margin"]], on="customer_id", validate="one_to_one")
    table["value_band"] = pd.qcut(table["expected_revenue_12m"], 3, labels=["Low", "Medium", "High"]).astype(str)
    ratio = table["value_band"].map(lapsed_ratios.set_index("value_band")["lapsed_value_ratio"])
    churn = table["churn_probability"]
    # The CLV forecast is an average over both futures: (1-p) x kept + p x lapsed.
    # Solving for "kept" avoids subtracting churn twice.
    table["value_if_kept"] = table["discounted_revenue_12m"] / (1 - churn * (1 - ratio))
    table["value_if_lapsed"] = table["value_if_kept"] * ratio
    table["revenue_at_risk"] = churn * (table["value_if_kept"] - table["value_if_lapsed"])
    table["retention_probability_before"] = 1 - churn
    table["risk_band"] = np.select([churn >= 0.6, churn >= 0.3], ["High", "Medium"], "Low")
    return table


def evaluate_all_offers(customers, gross_margin=config.GROSS_MARGIN, effect_column="effect_base"):
    """Create one row per customer x intervention with every financial number."""
    options = customers.merge(INTERVENTIONS, how="cross")
    effect = options[effect_column]
    options["retention_probability_after"] = 1 - options["churn_probability"] * (1 - effect)
    options["expected_revenue_saved"] = options["revenue_at_risk"] * effect
    # A voucher is paid for EVERY customer who orders, including those who would order anyway.
    cost_if_used = options["discount_rate"] * options["expected_order_value"] + options["redeemed_cost"]
    options["campaign_cost"] = options["fixed_cost"] + cost_if_used * options["retention_probability_after"]
    options["margin_saved"] = options["expected_revenue_saved"] * gross_margin
    options["net_benefit"] = options["margin_saved"] - options["campaign_cost"]
    options["roi"] = options["net_benefit"] / options["campaign_cost"]
    return options


def list_upgrades(options):
    """For each customer, list useful offers from cheap to expensive as 'upgrade' steps.

    Example: a 1 GBP email gains 5 GBP and a 15 GBP call gains 12 GBP. The upgrade from email to
    call costs 14 GBP more and gains 7 GBP more, so its efficiency is 0.5.
    Only steps with falling efficiency are kept, which makes the greedy method valid.
    """
    upgrades = []
    profitable = options[options["net_benefit"] > 0].sort_values(["customer_id", "campaign_cost"])
    for customer_id, group in profitable.groupby("customer_id"):
        chosen = [(0.0, 0.0, None)]  # (cost, net benefit, intervention): start from "do nothing"
        for cost, net, name in zip(group["campaign_cost"], group["net_benefit"], group["intervention"]):
            if net <= chosen[-1][1]:
                continue  # costs more but gains less than an offer we already have
            # Remove earlier offers that are less efficient than jumping straight to this one.
            while len(chosen) > 1:
                last_cost, last_net, _ = chosen[-1]
                earlier_cost, earlier_net, _ = chosen[-2]
                last_efficiency = (last_net - earlier_net) / (last_cost - earlier_cost)
                if (net - last_net) / (cost - last_cost) <= last_efficiency:
                    break
                chosen.pop()
            chosen.append((cost, net, name))
        for previous, current in zip(chosen, chosen[1:]):
            extra_cost, extra_net = current[0] - previous[0], current[1] - previous[1]
            upgrades.append((customer_id, current[2], extra_cost, extra_net, extra_net / extra_cost))
    return pd.DataFrame(upgrades, columns=["customer_id", "intervention", "extra_cost", "extra_net", "efficiency"]
                        ).sort_values(["efficiency", "customer_id"], ascending=[False, True])


def choose_offers(upgrades, budget):
    """Buy the most efficient upgrades first until the budget is used.

    Returns the chosen offer per customer and an upper limit no plan could beat. The limit lets
    us prove how close this simple greedy method is to the true optimum.
    """
    money_left, net_total, upper_limit, plan, blocked = budget, 0.0, None, {}, set()
    for customer_id, name, extra_cost, extra_net, _ in upgrades.itertuples(index=False):
        if customer_id in blocked:
            continue  # an earlier step was too expensive, so later steps are not reachable
        if extra_cost <= money_left:
            money_left -= extra_cost
            net_total += extra_net
            plan[customer_id] = name
        else:
            if upper_limit is None:  # buying a fraction of this step gives the theoretical limit
                upper_limit = net_total + extra_net * money_left / extra_cost
            blocked.add(customer_id)
    return plan, upper_limit if upper_limit is not None else net_total


def rows_for_plan(options, plan):
    """Select the customer x intervention rows that belong to a plan {customer_id: intervention}."""
    return options[options["customer_id"].map(plan) == options["intervention"]].copy()


def summarise_plan(rows):
    """Total money numbers for a set of chosen rows."""
    cost, net = rows["campaign_cost"].sum(), rows["net_benefit"].sum()
    return {"customers": len(rows), "revenue_at_risk": rows["revenue_at_risk"].sum(),
            "expected_revenue_saved": rows["expected_revenue_saved"].sum(),
            "margin_saved": rows["margin_saved"].sum(), "campaign_cost": cost, "net_benefit": net,
            "roi": net / cost if cost else 0.0}


def spend_in_order(best_offers, order, budget):
    """Simple targeting rule: go down a ranked list and stop when the budget is used."""
    ranked = best_offers.iloc[order]
    return ranked[ranked["campaign_cost"].cumsum() <= budget]


def compare_with_simple_rules(options, optimized_rows, budget):
    """Give simple rules the same budget, so that the optimized plan has honest competitors.

    Ranking rules: go down a list and give each customer their most profitable offer.
    Blanket rules: send one and the same offer to every active customer (if affordable).
    The best simple rule of ALL of these is the baseline we quote.
    """
    best = options.loc[options.groupby("customer_id")["net_benefit"].idxmax()]
    best = best[best["net_benefit"] > 0].reset_index(drop=True)
    rules = {"Highest lapse risk first": "churn_probability", "Highest past revenue first": "revenue",
             "Highest CLV first": "clv_12m_margin", "Highest revenue at risk first": "revenue_at_risk"}
    rows = [{"strategy": "Optimized plan", **summarise_plan(optimized_rows)}]
    for name, column in rules.items():
        order = np.argsort(-best[column].to_numpy(), kind="stable")
        rows.append({"strategy": name, **summarise_plan(spend_in_order(best, order, budget))})
    for name, group in options.groupby("intervention"):
        if group["campaign_cost"].sum() <= budget:
            rows.append({"strategy": f"{name} to everyone", **summarise_plan(group)})
    random = np.random.default_rng(config.RANDOM_SEED)
    trials = [summarise_plan(spend_in_order(best, random.permutation(len(best)), budget)) for _ in range(300)]
    rows.append({"strategy": "Random customers (average of 300)", **pd.DataFrame(trials).mean().to_dict()})
    return pd.DataFrame(rows).sort_values("net_benefit", ascending=False)


def simulate_uncertainty(plan_rows, draws=10_000):
    """Keep the plan fixed and draw offer effects and margin from their assumed ranges."""
    random = np.random.default_rng(config.RANDOM_SEED)
    margin = random.triangular(*config.GROSS_MARGIN_RANGE, draws)
    net, cost_total, break_even_gain, break_even_cost = np.zeros(draws), np.zeros(draws), 0.0, 0.0
    for offer in INTERVENTIONS.to_dict("records"):
        rows = plan_rows[plan_rows["intervention"] == offer["intervention"]]
        if rows.empty:
            continue
        effect = random.triangular(offer["effect_low"], offer["effect_base"], offer["effect_high"], draws)
        cost_if_used = offer["discount_rate"] * rows["expected_order_value"] + offer["redeemed_cost"]
        # Cost = part that does not depend on the effect + part that grows with it.
        steady_cost = (offer["fixed_cost"] + cost_if_used * (1 - rows["churn_probability"])).sum()
        extra_cost = (cost_if_used * rows["churn_probability"]).sum()
        cost = steady_cost + extra_cost * effect
        net += rows["revenue_at_risk"].sum() * effect * margin - cost
        cost_total += cost
        break_even_cost += steady_cost
        break_even_gain += offer["effect_base"] * (rows["revenue_at_risk"].sum() * config.GROSS_MARGIN - extra_cost)
    return {"net_benefit_p5": np.percentile(net, 5), "net_benefit_median": np.median(net),
            "net_benefit_p95": np.percentile(net, 95), "probability_net_positive": (net > 0).mean(),
            # Share of the assumed effects that must be real for the plan to pay for itself.
            "break_even_share_of_assumed_effect": break_even_cost / break_even_gain}


def run_sensitivity(customers, plan):
    """Recalculate the SAME plan under other margins and effects."""
    rows = []
    for effect_name in ["effect_low", "effect_base", "effect_high"]:
        for margin in config.GROSS_MARGIN_RANGE:
            result = summarise_plan(rows_for_plan(evaluate_all_offers(customers, margin, effect_name), plan))
            rows.append({"effect_scenario": effect_name.replace("effect_", ""), "gross_margin": margin,
                         "campaign_cost": result["campaign_cost"], "net_benefit": result["net_benefit"],
                         "roi": result["roi"]})
    return pd.DataFrame(rows)


def rank_recommendations(plan_rows):
    """Final table: group the plan into actions and rank them by net benefit."""
    keys = ["risk_band", "value_band", "intervention"]
    table = plan_rows.groupby(keys).agg(
        customers=("customer_id", "size"), avg_churn_probability=("churn_probability", "mean"),
        retention_before=("retention_probability_before", "mean"),
        retention_after=("retention_probability_after", "mean"),
        revenue_at_risk=("revenue_at_risk", "sum"), expected_revenue_saved=("expected_revenue_saved", "sum"),
        margin_saved=("margin_saved", "sum"), campaign_cost=("campaign_cost", "sum"),
        net_benefit=("net_benefit", "sum")).reset_index()
    table["roi"] = table["net_benefit"] / table["campaign_cost"]
    table = table.sort_values("net_benefit", ascending=False).reset_index(drop=True)
    table.insert(0, "rank", table.index + 1)
    return table


def compare_interventions(options):
    """Each offer alone: sent to every active customer, and sent only where it makes money."""
    rows = []
    for name, group in options.groupby("intervention"):
        everyone, selected = summarise_plan(group), summarise_plan(group[group["net_benefit"] > 0])
        rows.append({"intervention": name, "net_if_sent_to_all": everyone["net_benefit"],
                     "roi_if_sent_to_all": everyone["roi"], "profitable_customers": selected["customers"],
                     "cost_if_targeted": selected["campaign_cost"],
                     "net_if_targeted": selected["net_benefit"], "roi_if_targeted": selected["roi"]})
    return pd.DataFrame(rows).sort_values("net_if_targeted", ascending=False)


def plan_ab_tests(plan_rows):
    """Customers needed per group to PROVE each assumed effect (5% significance, 80% power)."""
    rows = []
    for name, group in plan_rows.groupby("intervention"):
        before = group["churn_probability"].mean()
        after = 1 - group["retention_probability_after"].mean()
        size = NormalIndPower().solve_power(abs(proportion_effectsize(before, after)), alpha=0.05, power=0.8)
        rows.append({"intervention": name, "churn_without_offer": before, "assumed_churn_with_offer": after,
                     "needed_per_group": int(np.ceil(size)), "customers_in_plan": len(group)})
    return pd.DataFrame(rows)


def plot_results(comparison, budget_curve):
    """Left: optimized plan against simple rules. Right: value of a larger budget."""
    figure, (left, right) = plt.subplots(1, 2, figsize=(13, 4.3))
    ordered = comparison.sort_values("net_benefit")
    colors = [style.BLUE if name == "Optimized plan" else style.GREY for name in ordered["strategy"]]
    bars = left.barh(ordered["strategy"], ordered["net_benefit"] / 1e3, color=colors, height=0.6)
    left.bar_label(bars, fmt="%.1f", padding=3)
    left.set(title=f"Simulated net benefit with GBP {config.CAMPAIGN_BUDGET:,.0f}",
             xlabel="GBP thousand (projection from assumed offer effects)", xlim=(0, ordered["net_benefit"].max() / 1e3 * 1.15))
    left.grid(axis="y", visible=False)
    right.plot(budget_curve["budget"] / 1e3, budget_curve["net_benefit"] / 1e3, color=style.BLUE, marker="o")
    right.set(title="Each extra pound of budget earns less", xlabel="Budget (GBP thousand)",
              ylabel="Simulated net benefit (GBP thousand)", ylim=(0, None))
    style.save_figure(figure, "09_retention_optimization")


def plot_risk_value_matrix(customers):
    """Heatmap of revenue at risk by risk band and value band."""
    bands = ["Low", "Medium", "High"]
    money = customers.pivot_table(index="risk_band", columns="value_band", values="revenue_at_risk",
                                  aggfunc="sum", fill_value=0).reindex(index=bands[::-1], columns=bands, fill_value=0)
    count = customers.pivot_table(index="risk_band", columns="value_band", values="customer_id",
                                  aggfunc="size", fill_value=0).reindex(index=bands[::-1], columns=bands, fill_value=0)
    figure, axis = plt.subplots(figsize=(6.5, 4.5))
    axis.imshow(money, cmap=style.BLUE_SCALE, aspect="auto")
    for row, column in np.ndindex(3, 3):
        dark = money.iat[row, column] > money.to_numpy().max() * 0.5
        axis.text(column, row, f"£{money.iat[row, column] / 1e3:,.0f}k\n{count.iat[row, column]} customers",
                  ha="center", va="center", color="white" if dark else style.TEXT)
    axis.set_xticks(range(3), bands)
    axis.set_yticks(range(3), bands[::-1])
    axis.set(title="12-month revenue at risk", xlabel="Customer value", ylabel="Lapse risk")
    axis.grid(False)
    style.save_figure(figure, "10_risk_value_matrix")


def run():
    """Build the retention plan and save every supporting table."""
    order_days = query("SELECT * FROM order_days")
    churn_scores = load_parquet(config.PROCESSED_DIR / "churn_scores.parquet")
    clv = load_parquet(config.PROCESSED_DIR / "clv.parquet")
    lapsed_ratios = measure_lapsed_value_ratio(order_days)
    customers = build_customer_values(churn_scores, clv, lapsed_ratios)
    options = evaluate_all_offers(customers)
    upgrades = list_upgrades(options)

    plan, upper_limit = choose_offers(upgrades, config.CAMPAIGN_BUDGET)
    plan_rows = rows_for_plan(options, plan)
    comparison = compare_with_simple_rules(options, plan_rows, config.CAMPAIGN_BUDGET)
    budgets = [1_000, 2_500, 5_000, 10_000, 20_000, upgrades["extra_cost"].sum() + 1]
    budget_curve = pd.DataFrame([{"budget": budget, **summarise_plan(rows_for_plan(
        options, choose_offers(upgrades, budget)[0]))} for budget in budgets])
    uncertainty = simulate_uncertainty(plan_rows)
    ab_tests = plan_ab_tests(plan_rows)

    for table, name in [
        (lapsed_ratios, "retention_lapsed_value_ratio"), (rank_recommendations(plan_rows), "retention_recommendations"),
        (compare_interventions(options), "retention_intervention_comparison"),
        (comparison, "retention_strategy_comparison"), (budget_curve, "retention_budget_curve"),
        (run_sensitivity(customers, plan), "retention_sensitivity"), (ab_tests, "retention_ab_test_plan"),
        (INTERVENTIONS, "retention_assumptions"),
        (plan_rows.sort_values("net_benefit", ascending=False)[[
            "customer_id", "risk_band", "value_band", "intervention", "churn_probability",
            "retention_probability_after", "revenue_at_risk", "expected_revenue_saved", "margin_saved",
            "campaign_cost", "net_benefit", "roi"]], "retention_customer_action_list")]:
        save_table(table, name)
    save_parquet(customers, config.PROCESSED_DIR / "customer_risk_value.parquet")
    plot_results(comparison, budget_curve)
    plot_risk_value_matrix(customers)

    totals = summarise_plan(plan_rows)
    best_simple = comparison[comparison["strategy"] != "Optimized plan"].iloc[0]
    by_name = comparison.set_index("strategy")["net_benefit"]
    save_metrics({"active_customers": len(customers), "expected_revenue_12m_active": customers["expected_revenue_12m"].sum(),
                  "total_revenue_at_risk": customers["revenue_at_risk"].sum(), "budget": config.CAMPAIGN_BUDGET,
                  "plan": totals, "upper_limit_net_benefit": upper_limit,
                  "gap_to_upper_limit_pct": 100 * (1 - totals["net_benefit"] / upper_limit),
                  "best_simple_rule": best_simple["strategy"],
                  "uplift_vs_best_simple_rule_pct": 100 * (totals["net_benefit"] / best_simple["net_benefit"] - 1),
                  "uplift_vs_churn_risk_rule_pct": 100 * (totals["net_benefit"] / by_name["Highest lapse risk first"] - 1),
                  "uncertainty": uncertainty}, "retention")
    log.info("Plan: %d customers, cost %.0f, net benefit %.0f GBP (simulated effects)",
             totals["customers"], totals["campaign_cost"], totals["net_benefit"])
