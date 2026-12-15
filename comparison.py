"""Phase 4: run one strategy on many tickers, and compare two strategies.

Pure Python on top of engine.py (no Streamlit, no AI), so it is easy to test.
`load` is any function (ticker, start, end) -> OHLCV DataFrame, e.g. data.load_prices.
"""

from __future__ import annotations

import datetime as dt
import math
import re
from dataclasses import dataclass, field
from typing import Callable, Optional

import pandas as pd

from engine import BacktestResult, buy_and_hold, compute_metrics, run_backtest, warmup_calendar_days
from schema import Strategy

DEFAULT_TICKERS = ["SPY", "QQQ", "AAPL", "MSFT", "NVDA", "JPM", "XOM", "KO"]
MAX_TICKERS = 15
TICKER_PATTERN = re.compile(r"^[A-Z0-9][A-Z0-9.\-^=]{0,14}$")

Loader = Callable[[str, dt.date, dt.date], pd.DataFrame]


def parse_tickers(text: str) -> tuple[list[str], list[str]]:
    """Split "spy, qqq aapl" into ["SPY", "QQQ", "AAPL"]. Returns (tickers, problems)."""
    tickers, problems = [], []
    for raw in re.split(r"[,\s;]+", text.upper()):
        if not raw:
            continue
        if not TICKER_PATTERN.match(raw):
            problems.append(f"'{raw}' doesn't look like a ticker symbol, so it was skipped.")
        elif raw not in tickers:
            tickers.append(raw)
    if len(tickers) > MAX_TICKERS:
        problems.append(f"Only the first {MAX_TICKERS} tickers are tested.")
        tickers = tickers[:MAX_TICKERS]
    return tickers, problems


# ---------------------------------------------------------------------------
# One strategy, one ticker
# ---------------------------------------------------------------------------

@dataclass
class TickerRun:
    """The strategy and buy-and-hold on one ticker (or the error that stopped it)."""
    ticker: str
    result: Optional[BacktestResult] = None
    bh: Optional[pd.Series] = None
    metrics: dict = field(default_factory=dict)
    bh_metrics: dict = field(default_factory=dict)
    error: Optional[str] = None

    @property
    def ok(self) -> bool:
        return self.error is None

    @property
    def first_day(self) -> Optional[dt.date]:
        return self.result.equity.index[0].date() if self.result is not None else None

    @property
    def beat_return(self) -> bool:
        return self.ok and self.metrics["total_return"] > self.bh_metrics["total_return"]

    @property
    def beat_sharpe(self) -> bool:
        s, b = self.metrics.get("sharpe", math.nan), self.bh_metrics.get("sharpe", math.nan)
        return self.ok and not (math.isnan(s) or math.isnan(b)) and s > b


def run_on_ticker(strategy: Strategy, ticker: str, start: dt.date, end: dt.date, load: Loader,
                  capital: float, commission: float, slippage: float) -> TickerRun:
    """Backtest `strategy` on `ticker` (its own ticker is ignored). Errors are captured, not raised."""
    s = strategy.model_copy(update={"ticker": ticker, "start_date": start, "end_date": end})
    try:
        prices = load(ticker, start - dt.timedelta(days=warmup_calendar_days(s)), end)
        result = run_backtest(prices, s, capital, commission, slippage, start, end)
    except Exception as exc:  # DataError, ValueError: one bad ticker must not stop the others
        return TickerRun(ticker, error=str(exc))
    bh = buy_and_hold(result.prices, capital, commission, slippage)
    return TickerRun(ticker, result, bh, result.metrics, compute_metrics(bh, capital))


# ---------------------------------------------------------------------------
# Multi-ticker test
# ---------------------------------------------------------------------------

def run_multi(strategy: Strategy, tickers: list[str], start: dt.date, end: dt.date, load: Loader,
              capital: float = 10_000, commission: float = 0.0, slippage: float = 0.05,
              progress: Optional[Callable[[int, str], None]] = None) -> list[TickerRun]:
    runs = []
    for i, t in enumerate(tickers):
        if progress:
            progress(i, t)
        runs.append(run_on_ticker(strategy, t, start, end, load, capital, commission, slippage))
    return runs


def multi_summary(runs: list[TickerRun]) -> dict:
    """Counts for the headline: on how many tickers did the strategy beat its own buy-and-hold?"""
    ok = [r for r in runs if r.ok]
    # CAGR gap (yearly growth rate) is readable even when total returns are in the 1000s of %
    excess = [r.metrics["cagr"] - r.bh_metrics["cagr"] for r in ok]
    earliest = min((r.first_day for r in ok), default=None)
    return {
        "tested": len(ok),
        "failed": len(runs) - len(ok),
        "beat_return": sum(r.beat_return for r in ok),
        "beat_sharpe": sum(r.beat_sharpe for r in ok),
        "smaller_drawdown": sum(r.metrics["max_drawdown"] > r.bh_metrics["max_drawdown"] for r in ok),
        "made_money": sum(r.metrics["total_return"] > 0 for r in ok),
        "median_cagr_gap": float(pd.Series(excess).median()) if excess else math.nan,
        # tickers whose data starts later than the others (e.g. a younger company): shorter test
        "late_start": [r.ticker for r in ok if (r.first_day - earliest).days > 7],
    }


def multi_verdict(summary: dict) -> str:
    """One plain-English takeaway, computed (not AI-written)."""
    n, k = summary["tested"], summary["beat_return"]
    if n == 0:
        return "No ticker could be tested."
    share = k / n
    if share >= 0.75:
        return (f"Beat buy-and-hold on {k} of {n} tickers. That consistency is encouraging, "
                "but still check the risk numbers and the trade counts.")
    if share >= 0.5:
        return (f"Beat buy-and-hold on {k} of {n} tickers: mixed. The edge seems to depend on which "
                "stock you pick, which is a warning sign.")
    if k == 0:
        return (f"Lost to buy-and-hold on all {n} tickers. On this evidence the rules don't add value "
                "over simply holding.")
    return (f"Beat buy-and-hold on only {k} of {n} tickers. If it worked on your original ticker, "
            "that result may have been luck or a fit to that one chart.")


def multi_table(runs: list[TickerRun]) -> pd.DataFrame:
    """One row per ticker, raw numbers (formatting happens in the UI)."""
    rows = []
    for r in runs:
        if r.ok:
            m, b = r.metrics, r.bh_metrics
            rows.append({
                "Ticker": r.ticker,
                "Beat buy & hold?": "✅ Yes" if r.beat_return else "❌ No",
                "Strategy return": m["total_return"] * 100,
                "Buy & hold return": b["total_return"] * 100,
                "Difference (pp)": (m["total_return"] - b["total_return"]) * 100,
                "Strategy CAGR": m["cagr"] * 100,
                "Buy & hold CAGR": b["cagr"] * 100,
                "Strategy Sharpe": m["sharpe"],
                "Buy & hold Sharpe": b["sharpe"],
                "Strategy max drawdown": m["max_drawdown"] * 100,
                "Buy & hold max drawdown": b["max_drawdown"] * 100,
                "Trades": m["num_trades"],
                "Time invested": m["exposure"] * 100,
                "Test starts": r.first_day,
                "Note": "",
            })
        else:
            rows.append({"Ticker": r.ticker, "Beat buy & hold?": "⚠️ Skipped", "Note": r.error})
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# Compare two strategies
# ---------------------------------------------------------------------------

# For each metric: is a higher number better? (max_drawdown is negative, so higher = smaller fall)
HIGHER_IS_BETTER = {
    "final_equity": True, "total_return": True, "cagr": True, "volatility": False, "sharpe": True,
    "max_drawdown": True, "win_rate": True, "avg_win": True, "avg_loss": True,
}


def better(metric: str, a: float, b: float, tol: float = 1e-9) -> str:
    """'A', 'B' or 'tie' for one metric ('—' when either side is missing or it's not judgeable)."""
    if metric not in HIGHER_IS_BETTER or a is None or b is None or math.isnan(a) or math.isnan(b):
        return "—"
    if abs(a - b) <= tol:
        return "tie"
    return "A" if (a > b) == HIGHER_IS_BETTER[metric] else "B"


@dataclass
class Comparison:
    a: TickerRun
    b: TickerRun
    ticker: str

    @property
    def ok(self) -> bool:
        return self.a.ok and self.b.ok

    def winners(self) -> dict[str, str]:
        return {k: better(k, self.a.metrics[k], self.b.metrics[k]) for k in HIGHER_IS_BETTER}

    def score(self) -> tuple[int, int]:
        """How many of the headline metrics each strategy wins."""
        w = self.winners()
        keys = ["total_return", "sharpe", "max_drawdown", "volatility"]
        return sum(w[k] == "A" for k in keys), sum(w[k] == "B" for k in keys)


def run_compare(a: Strategy, b: Strategy, ticker: str, start: dt.date, end: dt.date, load: Loader,
                capital: float = 10_000, commission: float = 0.0, slippage: float = 0.05) -> Comparison:
    """Run both strategies on the same ticker, dates and costs, so the comparison is fair."""
    return Comparison(
        run_on_ticker(a, ticker, start, end, load, capital, commission, slippage),
        run_on_ticker(b, ticker, start, end, load, capital, commission, slippage),
        ticker,
    )


def compare_verdict(c: Comparison) -> str:
    """Plain-English summary of a comparison, computed from the numbers."""
    ma, mb = c.a.metrics, c.b.metrics
    ra, rb = ma["total_return"], mb["total_return"]
    wa, wb = c.score()
    lead = "A" if ra > rb else "B"
    parts = [f"Strategy {lead} earned more ({ra * 100:,.0f}% vs {rb * 100:,.0f}% total return)."]
    if wa != wb:
        parts.append(f"On the four headline measures (return, Sharpe, drawdown, volatility) "
                     f"Strategy {'A' if wa > wb else 'B'} wins {max(wa, wb)} of 4.")
    else:
        parts.append(f"On the four headline measures (return, Sharpe, drawdown, volatility) it's a "
                     f"{wa}–{wb} split, so it's a trade-off between return and risk.")
    bh_ret = c.a.bh_metrics["total_return"]
    beaten = [n for n, r in (("A", ra), ("B", rb)) if r > bh_ret]
    if not beaten:
        parts.append(f"Neither beat simply buying and holding {c.ticker} ({bh_ret * 100:,.0f}%).")
    elif len(beaten) == 1:
        parts.append(f"Only Strategy {beaten[0]} beat buying and holding {c.ticker} ({bh_ret * 100:,.0f}%).")
    else:
        parts.append(f"Both beat buying and holding {c.ticker} ({bh_ret * 100:,.0f}%).")
    if min(ma["num_trades"], mb["num_trades"]) < 30:
        parts.append("With fewer than 30 trades on at least one side, treat the difference with caution.")
    return " ".join(parts)
