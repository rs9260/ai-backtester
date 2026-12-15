"""Click through the whole app with Streamlit's test runner.

Gemini and Yahoo Finance are replaced with fakes, so this costs no AI quota and
needs no internet: interpret -> preview -> run -> AI review -> Apply -> chat tweak.
"""

import numpy as np
import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

import ai
import data
from schema import Critique, InterpretResult, Strategy, Suggestion, TweakResult

BASE = Strategy.model_validate({
    "name": "Test SMA cross", "ticker": "TEST", "start_date": "2015-01-01", "end_date": "2020-12-31",
    "indicators": [{"id": "fast", "type": "SMA", "period": 10}, {"id": "slow", "type": "SMA", "period": 30}],
    "entry_rules": {"conditions": [{"left": "fast", "operator": "crosses_above", "right": "slow"}]},
    "exit_rules": {"conditions": [{"left": "fast", "operator": "crosses_below", "right": "slow"}]},
    "assumptions": ["A test assumption."],
})


def fake_prices(ticker, start, end):
    idx = pd.bdate_range(start, end)
    t = np.arange(len(idx))
    close = 100 + 0.03 * t + 8 * np.sin(t / 25)  # gentle uptrend with waves -> regular crossovers
    return pd.DataFrame({"Open": close, "High": close * 1.01, "Low": close * 0.99,
                         "Close": close, "Volume": 1e6}, index=idx)


@pytest.fixture
def app(monkeypatch):
    calls = {"interpret": 0, "critique": 0, "tweak": 0}

    def interpret(text, *args, **kwargs):
        calls["interpret"] += 1
        return ai.Interpretation(InterpretResult(understood=True, strategy=BASE), 1, "{}")

    def critique(strategy, summary):
        calls["critique"] += 1
        assert "metrics" in summary and "flags" in summary  # the critic gets metrics + flags...
        assert "prices" not in summary                       # ...but never raw price data
        return Critique(rating="mixed", verdict="Test verdict.", issues=["Test issue."], suggestions=[
            Suggestion(title="Add a stop", rationale="Limits losses.",
                       strategy=strategy.model_copy(update={"stop_loss_pct": 5.0, "name": "With stop"})),
        ])

    def tweak(strategy, message, history, results=None, today=None):
        calls["tweak"] += 1
        return TweakResult(understood=True, message="Added a 20% take-profit.",
                           strategy=strategy.model_copy(update={"take_profit_pct": 20.0}))

    monkeypatch.setattr(data, "load_prices", fake_prices)
    monkeypatch.setattr(ai, "interpret_strategy", interpret)
    monkeypatch.setattr(ai, "critique_backtest", critique)
    monkeypatch.setattr(ai, "tweak_strategy", tweak)
    at = AppTest.from_file("../app.py", default_timeout=60)  # relative to this test file
    at.run()
    return at, calls


def button(at, label):
    matches = [b for b in at.button if b.label == label]
    assert matches, f"no button labelled {label!r}; have {[b.label for b in at.button]}"
    return matches[0]


def all_text(at):
    return " ".join(str(e.value) for e in [*at.markdown, *at.caption, *at.subheader, *at.info, *at.warning])


def test_full_flow(app):
    at, calls = app
    assert not at.exception
    assert "Run backtest" not in [b.label.strip("▶ ") for b in at.button]  # nothing runs before a preview

    # Interpret -> preview, and the AI's ticker lands in the sidebar.
    at.text_area(key="strategy_text").set_value("buy when the fast average crosses the slow one").run()
    button(at, "🔍 Interpret").click().run()
    assert not at.exception
    assert "Here's what I understood" in all_text(at)
    assert at.text_input(key="ticker").value == "TEST"

    # Run -> results + automatic checks + AI review with a suggestion.
    button(at, "▶ Run backtest").click().run()
    assert not at.exception
    text = all_text(at)
    assert "Results: TEST" in text and "Test verdict." in text and "Automatic checks" in text
    assert calls["critique"] == 1

    # Apply the suggestion -> strategy updated and rerun automatically, with a fresh review.
    button(at, "Apply & rerun").click().run()
    assert not at.exception
    assert at.session_state["run"]["strategy"].stop_loss_pct == 5.0
    assert "Applied suggestion: Add a stop" in all_text(at)
    assert calls["critique"] == 2

    # Chat tweak -> strategy edited and rerun again.
    at.chat_input[0].set_value("add a 20% take profit").run()
    assert not at.exception
    assert at.session_state["run"]["strategy"].take_profit_pct == 20.0
    assert at.session_state["run"]["strategy"].stop_loss_pct == 5.0  # earlier change kept
    assert calls["tweak"] == 1 and calls["critique"] == 3
    assert any("Added a 20% take-profit" in m["content"] for m in at.session_state["chat"])


def test_multi_ticker_tab(app):
    at, calls = app
    at.text_area(key="strategy_text").set_value("fast/slow crossover").run()
    button(at, "🔍 Interpret").click().run()
    assert at.text_input(key="multi_tickers").value.startswith("SPY, QQQ, AAPL")
    at.text_input(key="multi_tickers").set_value("SPY, QQQ, ???").run()
    button(at, "▶ Run on all tickers").click().run()
    assert not at.exception
    runs = at.session_state["multi"]["runs"]
    assert [r.ticker for r in runs] == ["SPY", "QQQ"]  # "???" skipped with a note
    assert "Beat buy-and-hold on" in all_text(at)
    assert any("doesn't look like a ticker" in c.value for c in at.caption)
    assert calls["critique"] == 0  # the multi-ticker test uses no AI calls


def test_compare_tab(app):
    at, calls = app
    at.text_area(key="strategy_text").set_value("fast/slow crossover").run()
    button(at, "🔍 Interpret").click().run()  # the first Interpret button is the main one
    at.text_area(key="cmp_text_a").set_value("fast/slow crossover").run()
    at.button(key="cmp_interp_a").click().run()
    assert at.session_state["cmp_a"].name == "Test SMA cross"
    at.button(key="cmp_use_b").click().run()   # copy the Backtest-tab strategy into slot B
    assert at.session_state["cmp_b"] == at.session_state["strategy"]
    button(at, "▶ Compare").click().run()
    assert not at.exception
    cmp = at.session_state["cmp_run"]["cmp"]
    assert cmp.ok and cmp.ticker == "TEST"
    assert "earned more" in " ".join(i.value for i in at.info)


def test_preset_loads_without_ai_and_offers_downloads(app):
    at, calls = app
    at.button(key="preset_1").click().run()  # RSI mean reversion
    assert not at.exception
    assert calls["interpret"] == 0  # presets never call the AI
    assert at.session_state["strategy"].name == "RSI 30/70 mean reversion"
    assert at.text_input(key="ticker").value == "AAPL"
    assert "Preset" in all_text(at)
    button(at, "▶ Run backtest").click().run()
    assert not at.exception
    labels = [d.proto.label for d in at.get("download_button")]
    assert "📄 One-page summary (HTML)" in labels and "📊 Trades (CSV)" in labels
