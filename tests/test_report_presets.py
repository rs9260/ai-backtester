"""Presets load and run; exports contain what they should."""

import datetime as dt

import numpy as np
import pandas as pd
import pytest

from engine import buy_and_hold, compute_metrics, run_backtest, warmup_calendar_days
from examples import PRESETS, preset_strategy
from report import summary_html, trades_csv
from review import Flag
from schema import Critique, Suggestion


def wavy_prices(start, end):
    idx = pd.bdate_range(start, end)
    t = np.arange(len(idx))
    close = 100 + 0.05 * t + 10 * np.sin(t / 15) + 3 * np.sin(t / 3)
    return pd.DataFrame({"Open": close, "High": close * 1.01, "Low": close * 0.99, "Close": close,
                         "Volume": 1e6}, index=idx)


def test_there_are_six_presets_with_the_required_ideas():
    assert len(PRESETS) == 6
    names = " ".join(PRESETS).lower()
    for idea in ("sma", "rsi", "macd", "bollinger", "52-week", "bad"):
        assert idea in names


@pytest.mark.parametrize("label", list(PRESETS))
def test_every_preset_validates_and_runs(label):
    s = preset_strategy(label)
    prices = wavy_prices(s.start_date - dt.timedelta(days=warmup_calendar_days(s)), s.end_date)
    result = run_backtest(prices, s, 10_000, 0, 0.05, s.start_date, s.end_date)
    assert result.equity.notna().all()
    assert PRESETS[label]["text"]  # a plain-English description goes in the text box


def test_bad_preset_trades_far_more_than_the_crossover():
    bad, good = preset_strategy("🙈 Deliberately bad"), preset_strategy("📈 SMA crossover")
    prices = wavy_prices(dt.date(2008, 1, 1), dt.date(2015, 12, 31))
    n_bad = run_backtest(prices, bad, start=dt.date(2010, 1, 1), end=dt.date(2015, 12, 31)).metrics["num_trades"]
    n_good = run_backtest(prices, good, start=dt.date(2010, 1, 1), end=dt.date(2015, 12, 31)).metrics["num_trades"]
    assert n_bad > 4 * max(n_good, 1)


def test_trades_csv_and_summary_html():
    s = preset_strategy("📈 SMA crossover")
    prices = wavy_prices(dt.date(2008, 1, 1), dt.date(2015, 12, 31))
    result = run_backtest(prices, s, start=dt.date(2010, 1, 1), end=dt.date(2015, 12, 31))
    csv = trades_csv(result.trades).decode()
    assert csv.splitlines()[0].startswith("entry_date,entry_price")
    assert len(csv.splitlines()) == len(result.trades) + 1

    bh = compute_metrics(buy_and_hold(result.prices), 10_000)
    critique = Critique(rating="weak", verdict="Lost to <holding>.", issues=["Few trades."],
                        suggestions=[Suggestion(title="Tighter stop", rationale="Less risk.", strategy=s)])
    page = summary_html(s, {"Strategy": result.metrics, "Buy & hold QQQ": bh},
                        [Flag("warning", "x", "Too few trades", "Only a handful.")],
                        (dt.date(2010, 1, 1), dt.date(2015, 12, 31)), {"Starting capital": "$10,000"},
                        critique=critique, generated=dt.date(2026, 1, 1))
    assert page.startswith("<!DOCTYPE html>")
    for text in ("SMA 50/200 crossover", "Buy &amp; hold QQQ", "Too few trades", "Weak", "Tighter stop",
                 "Educational only", "<b>Buy</b>"):
        assert text in page, text
    assert "Lost to &lt;holding&gt;." in page  # AI text is escaped, never injected as HTML
