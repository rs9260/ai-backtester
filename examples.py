"""Example strategies, written as the same JSON the AI will produce.

Phase 1 uses only the SMA crossover; Phase 5 grows this into a full preset library.
"""

# Example descriptions users can click to fill the text box (no AI call until "Interpret").
EXAMPLE_PROMPTS = {
    "Golden cross": "Buy QQQ when the 50-day SMA crosses above the 200-day SMA, "
                    "sell when it crosses below, 8% stop-loss",
    "RSI dip-buying": "Buy Apple when the 14-day RSI drops below 30 and sell when it rises above 70, "
                      "over the last 10 years",
    "MACD momentum": "Buy SPY when the MACD line crosses above its signal line, "
                     "sell when it crosses back below",
}

SMA_CROSSOVER = {
    "name": "SMA 50/200 crossover (golden cross)",
    "ticker": "QQQ",
    "start_date": "2010-01-01",
    "end_date": "2024-12-31",
    "indicators": [
        {"id": "sma50", "type": "SMA", "period": 50},
        {"id": "sma200", "type": "SMA", "period": 200},
    ],
    "entry_rules": {
        "logic": "AND",
        "conditions": [{"left": "sma50", "operator": "crosses_above", "right": "sma200"}],
    },
    "exit_rules": {
        "logic": "AND",
        "conditions": [{"left": "sma50", "operator": "crosses_below", "right": "sma200"}],
    },
    "stop_loss_pct": 8,
    "position_size_pct": 100,
    "assumptions": ["Moving averages use daily closing prices."],
}
