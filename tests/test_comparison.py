"""Multi-ticker test and strategy comparison, on tiny hand-made price series."""

import datetime as dt
import math

import pandas as pd
import pytest

from comparison import (better, compare_verdict, multi_summary, multi_table, multi_verdict, parse_tickers,
                        run_compare, run_multi)
from data import DataError
from schema import Strategy

START, END = dt.date(2020, 1, 1), dt.date(2020, 3, 31)


def strat(**kw) -> Strategy:
    base = {
        "name": "Above SMA", "ticker": "ZZZ", "start_date": "2019-01-01", "end_date": "2019-06-30",
        "indicators": [{"id": "px", "type": "PRICE"}, {"id": "s3", "type": "SMA", "period": 3}],
        "entry_rules": {"conditions": [{"left": "px", "operator": ">", "right": "s3"}]},
        "exit_rules": {"conditions": [{"left": "px", "operator": "<", "right": "s3"}]},
        "position_size_pct": 100,
    }
    base.update(kw)
    return Strategy.model_validate(base)


def frame(close) -> pd.DataFrame:
    idx = pd.bdate_range("2019-12-02", periods=len(close))
    s = pd.Series(close, index=idx, dtype=float)
    return pd.DataFrame({"Open": s, "High": s, "Low": s, "Close": s, "Volume": 1e6})


N = 110
SERIES = {
    "UP": [100 + i for i in range(N)],                       # steady rise: holding wins (strategy enters late)
    "DOWN": [200 - i for i in range(N)],                     # steady fall: strategy stays out, beats holding
    "FLAT": [100.0] * N,
}


def fake_load(ticker, start, end):
    if ticker not in SERIES:
        raise DataError(f"No price data found for '{ticker}'.")
    df = frame(SERIES[ticker])
    return df.loc[(df.index >= pd.Timestamp(start)) & (df.index <= pd.Timestamp(end))]


def test_parse_tickers_cleans_dedupes_and_flags():
    tickers, problems = parse_tickers(" spy, QQQ;aapl  spy brk-b ??? ")
    assert tickers == ["SPY", "QQQ", "AAPL", "BRK-B"]
    assert len(problems) == 1 and "???" in problems[0]
    many, problems = parse_tickers(",".join(f"T{i}" for i in range(20)))
    assert len(many) == 15 and any("first 15" in p for p in problems)


def test_multi_runs_each_ticker_and_skips_bad_ones():
    seen = []
    runs = run_multi(strat(), ["UP", "DOWN", "NOPE"], START, END, fake_load, slippage=0.0,
                     progress=lambda i, t: seen.append(t))
    assert seen == ["UP", "DOWN", "NOPE"]
    up, down, nope = runs
    assert up.ok and down.ok and not nope.ok and "NOPE" in nope.error
    # the strategy's own ticker/dates are replaced by the tested ticker and window
    assert up.result.equity.index[0] >= pd.Timestamp(START) and up.result.equity.index[-1] <= pd.Timestamp(END)
    assert not up.beat_return                   # rising market: holding from day 1 wins
    assert down.beat_return                     # falling market: staying in cash beats holding
    assert down.metrics["num_trades"] == 0

    s = multi_summary(runs)
    assert (s["tested"], s["failed"], s["beat_return"]) == (2, 1, 1)
    assert "1 of 2" in multi_verdict(s)

    table = multi_table(runs)
    assert list(table["Ticker"]) == ["UP", "DOWN", "NOPE"]
    assert table.loc[2, "Beat buy & hold?"] == "⚠️ Skipped"
    assert table.loc[1, "Difference (pp)"] > 0


def test_multi_verdict_extremes():
    assert "all 4" in multi_verdict({"tested": 4, "beat_return": 0})
    assert "encouraging" in multi_verdict({"tested": 4, "beat_return": 4})
    assert multi_verdict({"tested": 0, "beat_return": 0}) == "No ticker could be tested."


def test_better_respects_direction():
    assert better("total_return", 0.5, 0.2) == "A"
    assert better("volatility", 0.1, 0.2) == "A"          # lower volatility is better
    assert better("max_drawdown", -0.30, -0.10) == "B"    # -10% is a smaller fall than -30%
    assert better("sharpe", 1.0, 1.0) == "tie"
    assert better("win_rate", math.nan, 0.5) == "—"
    assert better("num_trades", 3, 5) == "—"              # not better or worse by itself


def test_compare_runs_both_on_same_ticker_and_window():
    a = strat(name="Above SMA")
    b = strat(name="Always out", entry_rules={"conditions": [{"left": "px", "operator": "<", "right": 0}]})
    cmp = run_compare(a, b, "UP", START, END, fake_load, slippage=0.0)
    assert cmp.ok and cmp.ticker == "UP"
    assert cmp.a.result.equity.index.equals(cmp.b.result.equity.index)
    assert cmp.b.metrics["total_return"] == pytest.approx(0.0)  # never bought
    w = cmp.winners()
    assert w["total_return"] == "A" and w["volatility"] == "B"
    text = compare_verdict(cmp)
    assert "Strategy A earned more" in text and "fewer than 30 trades" in text


def test_compare_reports_data_errors():
    cmp = run_compare(strat(), strat(), "NOPE", START, END, fake_load)
    assert not cmp.ok and "NOPE" in cmp.a.error
