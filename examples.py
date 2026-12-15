"""Six ready-made strategies, written as the same JSON the AI produces.

Clicking a preset loads it instantly (no AI call): the description fills the text box and
the validated strategy goes straight to the "Here's what I understood" preview.
"""

from __future__ import annotations

from schema import Strategy


def _cond(left, op, right):
    return {"left": left, "operator": op, "right": right}


PRESETS: dict[str, dict] = {
    "📈 SMA crossover": {
        "text": "Buy QQQ when the 50-day SMA crosses above the 200-day SMA (the 'golden cross'), "
                "sell when it crosses back below, with an 8% stop-loss.",
        "strategy": {
            "name": "SMA 50/200 crossover (golden cross)", "ticker": "QQQ",
            "start_date": "2010-01-01", "end_date": "2024-12-31",
            "indicators": [{"id": "sma50", "type": "SMA", "period": 50},
                           {"id": "sma200", "type": "SMA", "period": 200}],
            "entry_rules": {"conditions": [_cond("sma50", "crosses_above", "sma200")]},
            "exit_rules": {"conditions": [_cond("sma50", "crosses_below", "sma200")]},
            "stop_loss_pct": 8,
            "assumptions": ["Classic trend-following rule: be in the market only during uptrends."],
        },
    },
    "🔄 RSI mean reversion": {
        "text": "Buy AAPL when the 14-day RSI drops below 30 (oversold) and sell when it rises above 70 "
                "(overbought), from 2015 to 2024.",
        "strategy": {
            "name": "RSI 30/70 mean reversion", "ticker": "AAPL",
            "start_date": "2015-01-01", "end_date": "2024-12-31",
            "indicators": [{"id": "rsi14", "type": "RSI", "period": 14}],
            "entry_rules": {"conditions": [_cond("rsi14", "<", 30)]},
            "exit_rules": {"conditions": [_cond("rsi14", ">", 70)]},
            "assumptions": ["Bets that sharp drops bounce back (mean reversion)."],
        },
    },
    "🚀 MACD momentum": {
        "text": "Buy SPY when the MACD line crosses above its signal line while the price is above the "
                "200-day EMA; sell when MACD crosses back below the signal line.",
        "strategy": {
            "name": "MACD momentum with 200-day trend filter", "ticker": "SPY",
            "start_date": "2010-01-01", "end_date": "2024-12-31",
            "indicators": [{"id": "macd", "type": "MACD", "output": "macd"},
                           {"id": "macd_signal", "type": "MACD", "output": "signal"},
                           {"id": "price", "type": "PRICE"},
                           {"id": "ema200", "type": "EMA", "period": 200}],
            "entry_rules": {"logic": "AND", "conditions": [_cond("macd", "crosses_above", "macd_signal"),
                                                           _cond("price", ">", "ema200")]},
            "exit_rules": {"conditions": [_cond("macd", "crosses_below", "macd_signal")]},
            "assumptions": ["MACD uses the standard 12/26/9 settings."],
        },
    },
    "🎯 Bollinger bounce": {
        "text": "Buy MSFT when the close falls below the lower Bollinger Band (20-day, 2 standard deviations) "
                "and sell when it closes back above the middle band. 10% stop-loss.",
        "strategy": {
            "name": "Bollinger Band bounce", "ticker": "MSFT",
            "start_date": "2012-01-01", "end_date": "2024-12-31",
            "indicators": [{"id": "price", "type": "PRICE"},
                           {"id": "bb_lower", "type": "BOLLINGER", "output": "lower"},
                           {"id": "bb_middle", "type": "BOLLINGER", "output": "middle"}],
            "entry_rules": {"conditions": [_cond("price", "<", "bb_lower")]},
            "exit_rules": {"conditions": [_cond("price", ">", "bb_middle")]},
            "stop_loss_pct": 10,
            "assumptions": ["Bands use the standard 20 days and 2 standard deviations."],
        },
    },
    "🏔️ 52-week-high breakout": {
        "text": "Buy NVDA when the close breaks above its highest high of the past 52 weeks; sell when it "
                "closes below its lowest low of the past 20 days. 15% stop-loss.",
        "strategy": {
            "name": "52-week-high breakout", "ticker": "NVDA",
            "start_date": "2012-01-01", "end_date": "2024-12-31",
            "indicators": [{"id": "price", "type": "PRICE"},
                           {"id": "high_252", "type": "HIGHEST", "period": 252, "source": "high"},
                           {"id": "low_20", "type": "LOWEST", "period": 20, "source": "low"}],
            "entry_rules": {"conditions": [_cond("price", ">", "high_252")]},
            "exit_rules": {"conditions": [_cond("price", "<", "low_20")]},
            "stop_loss_pct": 15,
            "assumptions": ["52 weeks is treated as 252 trading days.",
                            "The highest high / lowest low exclude today, so a breakout means a new high."],
        },
    },
    "🙈 Deliberately bad": {
        "text": "Buy SPY whenever the close crosses above its 3-day SMA and sell whenever it crosses below. "
                "(A deliberately bad strategy: it reacts to every wiggle.)",
        "strategy": {
            "name": "Chase every wiggle (deliberately bad)", "ticker": "SPY",
            "start_date": "2010-01-01", "end_date": "2024-12-31",
            "indicators": [{"id": "price", "type": "PRICE"},
                           {"id": "sma3", "type": "SMA", "period": 3}],
            "entry_rules": {"conditions": [_cond("price", "crosses_above", "sma3")]},
            "exit_rules": {"conditions": [_cond("price", "crosses_below", "sma3")]},
            "assumptions": ["Included on purpose to show what overtrading looks like: hundreds of trades, "
                            "each paying costs, chasing random noise."],
        },
    },
}


def preset_strategy(label: str) -> Strategy:
    return Strategy.model_validate(PRESETS[label]["strategy"])
