"""Example strategies, written as the same JSON the AI will produce.

Phase 1 uses only the SMA crossover; Phase 5 grows this into a full preset library.
"""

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
