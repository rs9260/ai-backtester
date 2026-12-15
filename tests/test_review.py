"""Tests for the rule-based review flags."""

from review import compute_flags, count_knobs
from schema import Strategy

STRATEGY = Strategy.model_validate({
    "name": "t", "ticker": "QQQ", "start_date": "2010-01-01", "end_date": "2020-01-01",
    "indicators": [{"id": "rsi", "type": "RSI", "period": 14}],
    "entry_rules": {"conditions": [{"left": "rsi", "operator": "<", "right": 30}]},
    "exit_rules": {"conditions": [{"left": "rsi", "operator": ">", "right": 70}]},
    "stop_loss_pct": 8,
})


def metrics(total, cagr=0.08, dd=-0.20, trades=40):
    return {"total_return": total, "cagr": cagr, "max_drawdown": dd, "num_trades": trades}


def codes(flags):
    return {f.code for f in flags}


def test_knob_count():
    assert count_knobs(STRATEGY) == 4  # RSI period + two thresholds + stop-loss


def test_lost_to_everything():
    flags = compute_flags(STRATEGY, metrics(0.5, dd=-0.4, trades=12), metrics(2.0, dd=-0.3), metrics(1.5),
                          years=3, stress_m=None, stress_slippage_pct=None)
    assert {"too_few_trades", "lost_to_buy_hold", "lost_to_spy", "high_drawdown",
            "short_window", "overfitting_risk"} <= codes(flags)
    assert all(f.kind == "warning" for f in flags)


def test_good_strategy_gets_good_flags():
    flags = compute_flags(STRATEGY, metrics(3.0, cagr=0.12, dd=-0.15, trades=60), metrics(2.0, dd=-0.35),
                          metrics(1.5), years=10, stress_m=metrics(2.9, cagr=0.115), stress_slippage_pct=0.25)
    assert {"beat_buy_hold", "beat_spy", "smaller_drawdown", "cost_robust"} <= codes(flags)
    assert not any(f.kind == "warning" for f in flags)


def test_cost_sensitivity_detected_when_edge_disappears():
    flags = compute_flags(STRATEGY, metrics(2.1, cagr=0.12, trades=200), metrics(2.0), None,
                          years=10, stress_m=metrics(1.8, cagr=0.115), stress_slippage_pct=0.25)
    assert "cost_sensitive" in codes(flags)  # beat buy-and-hold only before the higher costs


def test_no_trades():
    flags = compute_flags(STRATEGY, metrics(0.0, cagr=0.0, dd=0.0, trades=0), metrics(1.0), None,
                          years=10, stress_m=metrics(0.0, cagr=0.0), stress_slippage_pct=0.25)
    assert "no_trades" in codes(flags) and "cost_robust" not in codes(flags)
