r"""Engine tests on tiny hand-made price series where the right answer is known.

Run with:  .\.venv\Scripts\python.exe -m pytest
"""

import math

import pandas as pd
import pytest
from pydantic import ValidationError

from engine import (
    buy_and_hold, compute_indicators, compute_metrics, evaluate_condition, rsi, run_backtest, sma,
)
from schema import Condition, Strategy


def make_prices(closes, opens=None, highs=None, lows=None):
    """Build a daily OHLCV frame. By default open = close, and high/low span open..close."""
    opens = opens if opens is not None else closes
    highs = highs if highs is not None else [max(o, c) for o, c in zip(opens, closes)]
    lows = lows if lows is not None else [min(o, c) for o, c in zip(opens, closes)]
    idx = pd.bdate_range("2020-01-01", periods=len(closes))
    return pd.DataFrame(
        {"Open": opens, "High": highs, "Low": lows, "Close": closes, "Volume": 1000.0}, index=idx
    ).astype(float)


def price_threshold_strategy(buy_above, sell_below=None, stop=None, size=100):
    """Buy when close > buy_above; sell when close < sell_below."""
    exits = [{"left": "close", "operator": "<", "right": sell_below}] if sell_below is not None else []
    return Strategy.model_validate({
        "name": "test", "ticker": "TEST", "start_date": "2020-01-01", "end_date": "2020-12-31",
        "indicators": [{"id": "close", "type": "PRICE"}],
        "entry_rules": {"conditions": [{"left": "close", "operator": ">", "right": buy_above}]},
        "exit_rules": {"conditions": exits},
        "stop_loss_pct": stop,
        "position_size_pct": size,
    })


# --- Indicators -------------------------------------------------------------

def test_sma_known_values():
    out = sma(pd.Series([1.0, 2, 3, 4, 5]), 3)
    assert out.isna().tolist()[:2] == [True, True]
    assert out.tolist()[2:] == [2.0, 3.0, 4.0]


def test_rsi_extremes():
    assert rsi(pd.Series(range(1, 30), dtype=float), 14).iloc[-1] == pytest.approx(100.0)
    assert rsi(pd.Series(range(30, 1, -1), dtype=float), 14).iloc[-1] == pytest.approx(0.0)


def test_crosses_above_fires_only_on_the_cross_day():
    ind = pd.DataFrame({"x": [1.0, 2.0, 3.0, 4.0, 2.0, 3.0]})
    fired = evaluate_condition(Condition(left="x", operator="crosses_above", right=2.5), ind)
    assert fired.tolist() == [False, False, True, False, False, True]


def test_highest_excludes_today_so_breakouts_can_happen():
    s = Strategy.model_validate({
        "name": "t", "ticker": "T", "start_date": "2020-01-01", "end_date": "2020-12-31",
        "indicators": [{"id": "hi3", "type": "HIGHEST", "period": 3}, {"id": "close", "type": "PRICE"}],
        "entry_rules": {"conditions": [{"left": "close", "operator": ">", "right": "hi3"}]},
    })
    ind = compute_indicators(make_prices([5, 6, 7, 10]), s)
    assert ind["hi3"].iloc[3] == 7.0  # max of the previous 3 closes, not including today's 10


# --- Trade timing (no look-ahead) --------------------------------------------

def test_signal_on_close_fills_at_next_open():
    # Day 2 closes at 12 (> 11) -> signal. Must buy at day 3's OPEN (13), not day 2's close.
    prices = make_prices(closes=[10, 10, 12, 12, 12], opens=[10, 10, 10, 13, 12])
    res = run_backtest(prices, price_threshold_strategy(11), 1000, commission=0, slippage_pct=0)
    t = res.trades.iloc[0]
    assert t["entry_date"] == prices.index[3]
    assert t["entry_price"] == 13.0


def test_round_trip_pnl():
    # Buy signal day 1 -> buy day 2 open @ 11. Sell signal day 3 -> sell day 4 open @ 9.
    prices = make_prices(closes=[10, 12, 12, 10, 10, 10], opens=[10, 10, 11, 12, 9, 10])
    res = run_backtest(prices, price_threshold_strategy(11, sell_below=11), 1000, 0, 0)
    assert len(res.trades) == 1
    t = res.trades.iloc[0]
    assert (t["entry_price"], t["exit_price"]) == (11.0, 9.0)
    assert t["return_pct"] == pytest.approx((9 / 11 - 1) * 100)
    assert res.equity.iloc[-1] == pytest.approx(1000 * 9 / 11)
    assert res.metrics["win_rate"] == 0.0


def test_last_day_signal_is_not_traded():
    prices = make_prices(closes=[10, 10, 10, 12])  # signal on the final day: no next open exists
    res = run_backtest(prices, price_threshold_strategy(11), 1000, 0, 0)
    assert res.trades.empty
    assert res.metrics["exposure"] == 0.0


def test_open_position_is_marked_at_final_close():
    prices = make_prices(closes=[10, 12, 12, 15], opens=[10, 10, 12, 14])
    res = run_backtest(prices, price_threshold_strategy(11), 1000, 0, 0)
    t = res.trades.iloc[0]
    assert t["exit_reason"] == "Still open at end"
    assert res.equity.iloc[-1] == pytest.approx(1000 / 12 * 15)


# --- Stops and costs ---------------------------------------------------------

def test_stop_loss_fills_at_stop_level():
    # Buy day 2 @ 100 with an 8% stop (92). Day 3 opens 98 and trades down to 90 -> out at 92.
    prices = make_prices(closes=[100, 101, 100, 95], opens=[100, 100, 100, 98], lows=[100, 100, 100, 90])
    res = run_backtest(prices, price_threshold_strategy(100.5, stop=8), 1000, 0, 0)
    t = res.trades.iloc[0]
    assert t["exit_reason"] == "Stop-loss"
    assert t["exit_price"] == pytest.approx(92.0)
    assert t["return_pct"] == pytest.approx(-8.0)


def test_stop_loss_gap_down_fills_at_open():
    # Price gaps straight through the stop: we can only sell at the (worse) open of 85.
    prices = make_prices(closes=[100, 101, 100, 86], opens=[100, 100, 100, 85], lows=[100, 100, 100, 84])
    res = run_backtest(prices, price_threshold_strategy(100.5, stop=8), 1000, 0, 0)
    assert res.trades.iloc[0]["exit_price"] == pytest.approx(85.0)


def test_slippage_and_commission_are_charged():
    prices = make_prices(closes=[10, 12, 12], opens=[10, 10, 10])
    res = run_backtest(prices, price_threshold_strategy(11), 1000, commission=5, slippage_pct=0.1)
    t = res.trades.iloc[0]
    assert t["entry_price"] == pytest.approx(10 * 1.001)
    assert t["shares"] == pytest.approx((1000 - 5) / (10 * 1.001))


def test_position_size_keeps_rest_in_cash():
    prices = make_prices(closes=[10, 12, 12, 20], opens=[10, 10, 10, 20])
    res = run_backtest(prices, price_threshold_strategy(11, size=50), 1000, 0, 0)
    # 500 invested at 10 -> 50 shares worth 1000 at close 20, plus 500 cash.
    assert res.equity.iloc[-1] == pytest.approx(1500.0)


# --- Benchmarks and metrics --------------------------------------------------

def test_buy_and_hold_without_costs():
    prices = make_prices(closes=[11, 12, 15], opens=[10, 11, 12])
    eq = buy_and_hold(prices, 1000, commission=0, slippage_pct=0)
    assert eq.tolist() == pytest.approx([1100, 1200, 1500])


def test_metrics_drawdown_and_return():
    idx = pd.bdate_range("2020-01-01", periods=3)
    eq = pd.Series([120.0, 90.0, 110.0], index=idx)
    m = compute_metrics(eq, initial_capital=100)
    assert m["max_drawdown"] == pytest.approx(-0.25)  # 120 -> 90
    assert m["total_return"] == pytest.approx(0.10)
    assert m["exposure"] == 1.0


def test_flat_equity_has_no_sharpe():
    idx = pd.bdate_range("2020-01-01", periods=5)
    m = compute_metrics(pd.Series(100.0, index=idx), 100)
    assert math.isnan(m["sharpe"])
    assert m["max_drawdown"] == 0.0


# --- Schema ------------------------------------------------------------------

def test_schema_rejects_unknown_indicator_reference():
    with pytest.raises(ValidationError, match="not one of the defined indicator ids"):
        Strategy.model_validate({
            "name": "bad", "ticker": "QQQ", "start_date": "2020-01-01", "end_date": "2021-01-01",
            "indicators": [{"id": "sma50", "type": "SMA", "period": 50}],
            "entry_rules": {"conditions": [{"left": "sma50", "operator": ">", "right": "sma200"}]},
        })


def test_schema_fills_macd_defaults():
    s = Strategy.model_validate({
        "name": "m", "ticker": "spy", "start_date": "2020-01-01", "end_date": "2021-01-01",
        "indicators": [{"id": "m", "type": "MACD"}],
        "entry_rules": {"conditions": [{"left": "m", "operator": ">", "right": 0}]},
    })
    assert (s.indicators[0].fast, s.indicators[0].slow, s.indicators[0].signal) == (12, 26, 9)
    assert s.ticker == "SPY"
