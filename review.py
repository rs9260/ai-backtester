"""Automatic, rule-based checks on a backtest ("flags").

These are computed by plain Python, not the AI, so the hard facts in the review
(too few trades, lost to buy-and-hold, ...) can't be hallucinated or softened.
The AI critic receives these flags and writes the verdict around them.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass

from schema import Strategy

MIN_TRADES = 30
HIGH_DRAWDOWN = -0.25          # worse than -25% peak-to-trough
SHORT_WINDOW_YEARS = 5
COST_SENSITIVE_CAGR_DROP = 0.01  # 1 percentage point per year


@dataclass
class Flag:
    kind: str    # "good" or "warning"
    code: str
    title: str
    detail: str

    def to_dict(self) -> dict:
        return asdict(self)


def _pct(x: float) -> str:
    return "n/a" if x is None or (isinstance(x, float) and math.isnan(x)) else f"{x * 100:.1f}%"


METRIC_KEYS = ["total_return", "cagr", "volatility", "sharpe", "max_drawdown",
               "num_trades", "win_rate", "avg_win", "avg_loss", "exposure"]


def build_summary(strategy: Strategy, m: dict, bh_m: dict, spy_m: dict | None, flags: list[Flag],
                  first_day, last_day, commission: float, slippage_pct: float,
                  stress_m: dict | None, stress_slippage_pct: float | None) -> dict:
    """Everything the AI critic gets to see: metrics and flags only, never raw price data."""
    pick = lambda d: {k: d[k] for k in METRIC_KEYS if k in d}  # noqa: E731
    metrics = {"strategy": pick(m), f"buy_and_hold_{strategy.ticker}": pick(bh_m)}
    if spy_m is not None:
        metrics["buy_and_hold_SPY"] = pick(spy_m)
    summary = {
        "test_window": {"first_day": str(first_day), "last_day": str(last_day),
                        "years": round((last_day - first_day).days / 365.25, 1)},
        "costs": {"commission_per_trade_usd": commission, "slippage_pct_per_trade": slippage_pct},
        "metrics": metrics,
        "flags": [f.to_dict() for f in flags],
        "adjustable_settings_count": count_knobs(strategy),
        "notes": "Long only; idle cash earns 0%; Sharpe uses a 0% risk-free rate.",
    }
    if stress_m is not None:
        summary["cost_stress_test"] = {"slippage_pct_per_trade": stress_slippage_pct,
                                       "total_return": stress_m["total_return"], "cagr": stress_m["cagr"]}
    return summary


def count_knobs(strategy: Strategy) -> int:
    """How many adjustable numbers the strategy has (more knobs = easier to overfit)."""
    per_type = {"SMA": 1, "EMA": 1, "RSI": 1, "HIGHEST": 1, "LOWEST": 1, "MACD": 3, "BOLLINGER": 2}
    knobs = sum(per_type.get(ind.type, 0) for ind in strategy.indicators)
    for group in (strategy.entry_rules, strategy.exit_rules):
        knobs += sum(1 for c in group.conditions if not isinstance(c.right, str))
    knobs += bool(strategy.stop_loss_pct) + bool(strategy.take_profit_pct)
    return knobs


def compute_flags(strategy: Strategy, m: dict, bh_m: dict, spy_m: dict | None,
                  years: float, stress_m: dict | None, stress_slippage_pct: float | None) -> list[Flag]:
    flags: list[Flag] = []
    n = m["num_trades"]
    ticker = strategy.ticker

    if n == 0:
        flags.append(Flag("warning", "no_trades", "Never traded",
                          "The buy rule never triggered, so the money sat in cash the whole time."))
    elif n < MIN_TRADES:
        flags.append(Flag("warning", "too_few_trades", f"Only {n} trades",
                          f"With fewer than {MIN_TRADES} trades, a good or bad result can easily be luck."))

    if m["total_return"] < bh_m["total_return"]:
        flags.append(Flag("warning", "lost_to_buy_hold", f"Lost to buy-and-hold {ticker}",
                          f"Returned {_pct(m['total_return'])} vs {_pct(bh_m['total_return'])} "
                          f"for simply holding {ticker}."))
    else:
        flags.append(Flag("good", "beat_buy_hold", f"Beat buy-and-hold {ticker}",
                          f"Returned {_pct(m['total_return'])} vs {_pct(bh_m['total_return'])}."))

    if spy_m is not None and ticker != "SPY":
        if m["total_return"] < spy_m["total_return"]:
            flags.append(Flag("warning", "lost_to_spy", "Lost to the S&P 500 (SPY)",
                              f"Returned {_pct(m['total_return'])} vs {_pct(spy_m['total_return'])} "
                              "for an S&P 500 index fund."))
        else:
            flags.append(Flag("good", "beat_spy", "Beat the S&P 500 (SPY)",
                              f"Returned {_pct(m['total_return'])} vs {_pct(spy_m['total_return'])}."))

    if m["max_drawdown"] < HIGH_DRAWDOWN:
        flags.append(Flag("warning", "high_drawdown", f"Big drawdown ({_pct(m['max_drawdown'])})",
                          "At its worst the portfolio fell this far from its peak. Many people would "
                          "abandon a strategy during a drop that big."))
    if n > 0 and m["max_drawdown"] > bh_m["max_drawdown"] + 0.05:
        flags.append(Flag("good", "smaller_drawdown", "Smaller drawdown than buy-and-hold",
                          f"Worst fall {_pct(m['max_drawdown'])} vs {_pct(bh_m['max_drawdown'])} "
                          f"for holding {ticker}."))

    if years < SHORT_WINDOW_YEARS:
        flags.append(Flag("warning", "short_window", f"Short test ({years:.1f} years)",
                          f"Less than {SHORT_WINDOW_YEARS} years may not include both bull and bear markets."))

    if stress_m is not None and n > 0:
        drop = m["cagr"] - stress_m["cagr"]
        flipped = m["total_return"] >= bh_m["total_return"] > stress_m["total_return"]
        if drop > COST_SENSITIVE_CAGR_DROP or flipped:
            flags.append(Flag("warning", "cost_sensitive", "Sensitive to trading costs",
                              f"With {stress_slippage_pct:g}% slippage per trade, the yearly return falls "
                              f"from {_pct(m['cagr'])} to {_pct(stress_m['cagr'])}"
                              + (", and it no longer beats buy-and-hold." if flipped else ".")))
        else:
            flags.append(Flag("good", "cost_robust", "Holds up with higher costs",
                              f"With {stress_slippage_pct:g}% slippage per trade the yearly return only moves "
                              f"from {_pct(m['cagr'])} to {_pct(stress_m['cagr'])}."))

    knobs = count_knobs(strategy)
    if knobs >= 6 or (n < MIN_TRADES and knobs >= 4):
        flags.append(Flag("warning", "overfitting_risk", "Overfitting risk",
                          f"{knobs} adjustable settings for {n} trades. The more knobs you tune to the past, "
                          "the less likely the result repeats in the future."))
    return flags
