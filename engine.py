"""Backtest engine: indicators, rule evaluation, trade simulation and metrics.

Plain pandas/numpy, no Streamlit and no AI, so it can be unit-tested.

Timing rule (avoids look-ahead bias):
    signals are computed from a day's CLOSE, and orders fill at the NEXT day's OPEN.
Stop-loss / take-profit are checked against each day's low / high.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional

import numpy as np
import pandas as pd

from schema import Condition, Indicator, RuleGroup, Strategy

TRADING_DAYS_PER_YEAR = 252
SOURCE_COLUMNS = {"open": "Open", "high": "High", "low": "Low", "close": "Close", "volume": "Volume"}
# Indicators drawn on the price chart (same scale as price). RSI/MACD/VOLUME are not.
PRICE_SCALE_TYPES = {"SMA", "EMA", "BOLLINGER", "HIGHEST", "LOWEST", "PRICE"}


# ---------------------------------------------------------------------------
# Indicators
# ---------------------------------------------------------------------------

def sma(series: pd.Series, period: int) -> pd.Series:
    return series.rolling(period, min_periods=period).mean()


def ema(series: pd.Series, period: int) -> pd.Series:
    return series.ewm(span=period, adjust=False, min_periods=period).mean()


def rsi(series: pd.Series, period: int) -> pd.Series:
    """Wilder's RSI (0-100)."""
    delta = series.diff()
    gains = delta.clip(lower=0.0)
    losses = -delta.clip(upper=0.0)
    avg_gain = gains.ewm(alpha=1 / period, adjust=False, min_periods=period).mean()
    avg_loss = losses.ewm(alpha=1 / period, adjust=False, min_periods=period).mean()
    rs = avg_gain / avg_loss  # avg_loss == 0 gives inf, so RSI = 100 (correct)
    out = 100 - 100 / (1 + rs)
    out[(avg_gain == 0) & (avg_loss == 0)] = 50.0  # completely flat prices
    return out


def compute_indicator(prices: pd.DataFrame, ind: Indicator) -> pd.Series:
    src = prices[SOURCE_COLUMNS[ind.source]].astype(float)
    t = ind.type
    if t == "SMA":
        return sma(src, ind.period)
    if t == "EMA":
        return ema(src, ind.period)
    if t == "RSI":
        return rsi(src, ind.period)
    if t == "MACD":
        macd_line = ema(src, ind.fast) - ema(src, ind.slow)
        signal_line = macd_line.ewm(span=ind.signal, adjust=False, min_periods=ind.signal).mean()
        return {"macd": macd_line, "signal": signal_line, "histogram": macd_line - signal_line}[ind.output]
    if t == "BOLLINGER":
        mid = sma(src, ind.period)
        sd = src.rolling(ind.period, min_periods=ind.period).std(ddof=0)
        return {"upper": mid + ind.std_dev * sd, "middle": mid, "lower": mid - ind.std_dev * sd}[ind.output]
    if t == "PRICE":
        return src
    if t == "VOLUME":
        return prices["Volume"].astype(float)
    if t == "HIGHEST":  # previous N days, today excluded, so "close > highest" can happen
        return src.rolling(ind.period, min_periods=ind.period).max().shift(1)
    if t == "LOWEST":
        return src.rolling(ind.period, min_periods=ind.period).min().shift(1)
    raise ValueError(f"Unknown indicator type {t}")


def compute_indicators(prices: pd.DataFrame, strategy: Strategy) -> pd.DataFrame:
    return pd.DataFrame({ind.id: compute_indicator(prices, ind) for ind in strategy.indicators}, index=prices.index)


def warmup_bars(strategy: Strategy) -> int:
    """Trading days of history needed before the start date so indicators are ready."""
    need = 1
    for ind in strategy.indicators:
        if ind.type in ("SMA", "BOLLINGER"):
            n = ind.period
        elif ind.type in ("EMA", "RSI"):
            n = 3 * ind.period  # exponential averages need extra history to settle
        elif ind.type == "MACD":
            n = 3 * ind.slow + ind.signal
        elif ind.type in ("HIGHEST", "LOWEST"):
            n = ind.period + 1
        else:
            n = 1
        need = max(need, n)
    return need + 1  # +1 so a crossover can be detected on the very first day


def warmup_calendar_days(strategy: Strategy) -> int:
    return int(warmup_bars(strategy) * 7 / 5) + 15  # weekends + holidays


# ---------------------------------------------------------------------------
# Rules
# ---------------------------------------------------------------------------

def evaluate_condition(c: Condition, ind: pd.DataFrame) -> pd.Series:
    left = ind[c.left]
    right = ind[c.right] if isinstance(c.right, str) else pd.Series(float(c.right), index=ind.index)
    op = c.operator
    if op == ">":
        res = left > right
    elif op == "<":
        res = left < right
    elif op == ">=":
        res = left >= right
    elif op == "<=":
        res = left <= right
    elif op == "crosses_above":
        res = (left > right) & (left.shift(1) <= right.shift(1))
    elif op == "crosses_below":
        res = (left < right) & (left.shift(1) >= right.shift(1))
    else:
        raise ValueError(f"Unknown operator {op}")
    return res.fillna(False).astype(bool)  # comparisons with missing data are False


def evaluate_rules(group: RuleGroup, ind: pd.DataFrame) -> pd.Series:
    if not group.conditions:
        return pd.Series(False, index=ind.index)
    results = [evaluate_condition(c, ind) for c in group.conditions]
    combined = results[0]
    for r in results[1:]:
        combined = (combined & r) if group.logic == "AND" else (combined | r)
    return combined


# ---------------------------------------------------------------------------
# Simulation
# ---------------------------------------------------------------------------

@dataclass
class BacktestResult:
    equity: pd.Series          # portfolio value at each day's close
    in_position: pd.Series     # True on days a position is held at the close
    trades: pd.DataFrame       # one row per trade
    metrics: dict
    prices: pd.DataFrame       # prices within the test window
    indicators: pd.DataFrame   # indicator values within the test window
    initial_capital: float


TRADE_COLUMNS = [
    "entry_date", "entry_price", "exit_date", "exit_price", "shares",
    "pnl", "return_pct", "days_held", "exit_reason",
]


def run_backtest(
    prices: pd.DataFrame,
    strategy: Strategy,
    initial_capital: float = 10_000.0,
    commission: float = 0.0,
    slippage_pct: float = 0.05,
    start=None,
    end=None,
) -> BacktestResult:
    """Simulate the strategy.

    prices: daily OHLCV, ideally starting before `start` so indicators are warmed up.
    commission: flat dollars per order (each buy and each sell).
    slippage_pct: percent worse than the quoted price on every fill (0.05 = 0.05%).
    start/end: test window; indicators use the earlier history, trading only happens inside.
    """
    slip = slippage_pct / 100.0
    ind_all = compute_indicators(prices, strategy)
    entry_all = evaluate_rules(strategy.entry_rules, ind_all)
    exit_all = evaluate_rules(strategy.exit_rules, ind_all)

    mask = pd.Series(True, index=prices.index)
    if start is not None:
        mask &= prices.index >= pd.Timestamp(start)
    if end is not None:
        mask &= prices.index <= pd.Timestamp(end)
    px = prices.loc[mask]
    if len(px) < 2:
        raise ValueError("Not enough price data in the chosen date range (need at least 2 trading days).")
    ind = ind_all.loc[mask]
    entry_sig = entry_all.loc[mask].to_numpy()
    exit_sig = exit_all.loc[mask].to_numpy()

    dates = px.index
    o = px["Open"].to_numpy(float)
    h = px["High"].to_numpy(float)
    lo = px["Low"].to_numpy(float)
    c = px["Close"].to_numpy(float)
    n = len(px)

    cash = float(initial_capital)
    shares = 0.0
    pending: Optional[str] = None
    entry_price = entry_cost = 0.0
    entry_i = 0
    trades: list[dict] = []
    equity = np.empty(n)
    held = np.zeros(n, dtype=bool)

    def close_position(i: int, fill: float, reason: str) -> None:
        nonlocal cash, shares
        proceeds = shares * fill - commission
        cash += proceeds
        pnl = proceeds - entry_cost
        trades.append({
            "entry_date": dates[entry_i], "entry_price": entry_price,
            "exit_date": dates[i], "exit_price": fill, "shares": shares,
            "pnl": pnl, "return_pct": pnl / entry_cost * 100,
            "days_held": (dates[i] - dates[entry_i]).days, "exit_reason": reason,
        })
        shares = 0.0

    for i in range(n):
        # 1) Fill yesterday's order at today's open.
        if pending == "buy" and shares == 0:
            fill = o[i] * (1 + slip)
            budget = cash * strategy.position_size_pct / 100.0
            if budget - commission > 0:
                shares = (budget - commission) / fill
                entry_cost = shares * fill + commission
                cash -= entry_cost
                entry_price, entry_i = fill, i
        elif pending == "sell" and shares > 0:
            close_position(i, o[i] * (1 - slip), "Exit signal")
        pending = None

        # 2) Intraday stop-loss / take-profit. If both could trigger on the same day
        #    we can't know which came first, so assume the stop (the conservative choice).
        if shares > 0 and strategy.stop_loss_pct:
            stop = entry_price * (1 - strategy.stop_loss_pct / 100)
            if lo[i] <= stop:
                close_position(i, min(o[i], stop) * (1 - slip), "Stop-loss")  # gap down fills at open
        if shares > 0 and strategy.take_profit_pct:
            target = entry_price * (1 + strategy.take_profit_pct / 100)
            if h[i] >= target:
                close_position(i, max(o[i], target) * (1 - slip), "Take-profit")

        # 3) At the close, look at today's signals and queue an order for tomorrow.
        if i < n - 1:
            if shares == 0 and entry_sig[i]:
                pending = "buy"
            elif shares > 0 and exit_sig[i]:
                pending = "sell"

        equity[i] = cash + shares * c[i]
        held[i] = shares > 0

    if shares > 0:  # still holding at the end: value it at the last close (no sale costs)
        value = shares * c[-1]
        trades.append({
            "entry_date": dates[entry_i], "entry_price": entry_price,
            "exit_date": dates[-1], "exit_price": c[-1], "shares": shares,
            "pnl": value - entry_cost, "return_pct": (value - entry_cost) / entry_cost * 100,
            "days_held": (dates[-1] - dates[entry_i]).days, "exit_reason": "Still open at end",
        })

    equity_s = pd.Series(equity, index=dates, name="Strategy")
    held_s = pd.Series(held, index=dates, name="in_position")
    trades_df = pd.DataFrame(trades, columns=TRADE_COLUMNS)
    metrics = compute_metrics(equity_s, initial_capital, trades_df, held_s)
    return BacktestResult(equity_s, held_s, trades_df, metrics, px, ind, float(initial_capital))


def buy_and_hold(prices: pd.DataFrame, initial_capital: float = 10_000.0,
                 commission: float = 0.0, slippage_pct: float = 0.05) -> pd.Series:
    """Buy at the first day's open (same costs as the strategy) and hold to the end."""
    fill = float(prices["Open"].iloc[0]) * (1 + slippage_pct / 100)
    shares = (initial_capital - commission) / fill
    return (shares * prices["Close"].astype(float)).rename("Buy & hold")


# ---------------------------------------------------------------------------
# Metrics
# ---------------------------------------------------------------------------

def compute_metrics(equity: pd.Series, initial_capital: float,
                    trades: Optional[pd.DataFrame] = None,
                    in_position: Optional[pd.Series] = None) -> dict:
    """Performance stats. Pass no trades/in_position for buy-and-hold benchmarks."""
    values = np.concatenate([[initial_capital], equity.to_numpy(float)])
    daily = values[1:] / values[:-1] - 1
    final = values[-1]

    years = (equity.index[-1] - equity.index[0]).days / 365.25
    cagr = (final / initial_capital) ** (1 / years) - 1 if years > 0 and final > 0 else math.nan
    std = daily.std(ddof=1) if len(daily) > 1 else math.nan
    vol = std * math.sqrt(TRADING_DAYS_PER_YEAR) if std == std else math.nan
    sharpe = daily.mean() / std * math.sqrt(TRADING_DAYS_PER_YEAR) if std and std == std else math.nan
    running_peak = np.maximum.accumulate(values)
    max_dd = float((values / running_peak - 1).min())

    m = {
        "final_equity": float(final),
        "total_return": float(final / initial_capital - 1),
        "cagr": float(cagr),
        "volatility": float(vol),
        "sharpe": float(sharpe),
        "max_drawdown": max_dd,
    }
    if trades is None:
        m.update(num_trades=1, win_rate=math.nan, avg_win=math.nan, avg_loss=math.nan, exposure=1.0)
    else:
        rets = trades["return_pct"] / 100 if len(trades) else pd.Series(dtype=float)
        wins, losses = rets[rets > 0], rets[rets <= 0]
        m.update(
            num_trades=int(len(trades)),
            win_rate=float(len(wins) / len(trades)) if len(trades) else math.nan,
            avg_win=float(wins.mean()) if len(wins) else math.nan,
            avg_loss=float(losses.mean()) if len(losses) else math.nan,
            exposure=float(in_position.mean()) if in_position is not None else math.nan,
        )
    return m
