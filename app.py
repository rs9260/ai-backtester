"""AI Strategy Backtester: Streamlit UI.

Flow: describe a strategy in English -> Gemini turns it into validated JSON ->
"Here's what I understood" preview -> Run backtest -> results vs benchmarks.
"""

from __future__ import annotations

import datetime as dt
import math

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from ai import AIError, interpret_strategy
from data import DataError, load_prices
from engine import PRICE_SCALE_TYPES, buy_and_hold, compute_metrics, run_backtest, warmup_calendar_days
from examples import EXAMPLE_PROMPTS
from schema import Strategy, describe_indicator, describe_strategy

st.set_page_config(page_title="AI Strategy Backtester", page_icon="📈", layout="wide")

COLORS = {"strategy": "#2E86DE", "bh": "#F39C12", "spy": "#8E8E93", "buy": "#27AE60", "sell": "#E74C3C"}
today = dt.date.today()


# ---------------------------------------------------------------------------
# Formatting helpers
# ---------------------------------------------------------------------------

def is_missing(x) -> bool:
    return x is None or (isinstance(x, float) and math.isnan(x))


def pct(x, digits: int = 1) -> str:
    return "—" if is_missing(x) else f"{x * 100:.{digits}f}%"


def num(x, digits: int = 2) -> str:
    return "—" if is_missing(x) else f"{x:.{digits}f}"


def money(x) -> str:
    return "—" if is_missing(x) else f"${x:,.0f}"


def pp_delta(a, b) -> str | None:
    """Difference in percentage points, for st.metric deltas."""
    return None if is_missing(a) or is_missing(b) else f"{(a - b) * 100:+.1f} pp"


# ---------------------------------------------------------------------------
# Session state
# ---------------------------------------------------------------------------

ss = st.session_state
ss.setdefault("ticker", "QQQ")
ss.setdefault("start", dt.date(2010, 1, 1))
ss.setdefault("end", today)
ss.setdefault("strategy_text", "")

# After an interpretation, copy the AI's ticker/dates into the sidebar widgets.
# This must happen before the widgets are drawn, hence the "pending" handoff + rerun.
if "pending_sidebar" in ss:
    ss["ticker"], ss["start"], ss["end"] = ss.pop("pending_sidebar")


def use_example(text: str) -> None:
    ss["strategy_text"] = text


# ---------------------------------------------------------------------------
# Sidebar
# ---------------------------------------------------------------------------

with st.sidebar:
    st.header("⚙️ Settings")
    st.caption("Ticker and dates are filled in from your description. You can still change them here.")
    ticker = st.text_input("Ticker", key="ticker", help="Any Yahoo Finance symbol, e.g. AAPL, SPY, QQQ.").strip().upper()
    start = st.date_input("Start date", key="start", min_value=dt.date(1990, 1, 1), max_value=today)
    end = st.date_input("End date", key="end", min_value=dt.date(1990, 1, 2), max_value=today)
    capital = st.number_input("Starting capital ($)", min_value=1_000, max_value=10_000_000, value=10_000, step=1_000)
    commission = st.number_input("Commission per trade ($)", min_value=0.0, max_value=100.0, value=0.0, step=0.5)
    slippage = st.number_input(
        "Slippage per trade (%)", min_value=0.0, max_value=2.0, value=0.05, step=0.01, format="%.2f",
        help="How much worse than the quoted price each buy/sell fills. 0.05% is typical for liquid ETFs.",
    )
    st.divider()
    st.caption("Educational only, not investment advice.")


# ---------------------------------------------------------------------------
# Step 1: describe the strategy
# ---------------------------------------------------------------------------

st.title("📈 AI Strategy Backtester")
st.markdown(
    "**1.** Describe a trading strategy in plain English  →  **2.** check what the AI understood  →  "
    "**3.** run the backtest and compare it with simply buying and holding."
)

st.text_area(
    "Describe your strategy",
    key="strategy_text",
    height=110,
    max_chars=1500,
    placeholder="e.g. Buy QQQ when the 50-day SMA crosses above the 200-day SMA, "
                "sell when it crosses below, 8% stop-loss",
)
cols = st.columns([1.2] + [1] * len(EXAMPLE_PROMPTS) + [2])
interpret_clicked = cols[0].button("🔍 Interpret", type="primary", width="stretch")
for col, (label, text) in zip(cols[1:], EXAMPLE_PROMPTS.items()):
    col.button(f"Try: {label}", on_click=use_example, args=(text,), width="stretch")

if interpret_clicked:
    text = ss["strategy_text"].strip()
    if not text:
        st.warning("Type a strategy first, or click one of the examples.")
    else:
        with st.spinner("Asking Gemini to translate your strategy into rules..."):
            try:
                out = interpret_strategy(text, ticker or "QQQ", start, end, today)
            except AIError as exc:
                st.error(f"⚠️ {exc}")
            else:
                ss.pop("run", None)
                ss["interpreted_text"] = text
                if out.result.understood:
                    s = out.result.strategy
                    ss["strategy"] = s
                    ss["interp_attempts"] = out.attempts
                    ss["raw_json"] = out.raw_json
                    ss.pop("ai_message", None)
                    ss["pending_sidebar"] = (s.ticker, s.start_date, s.end_date)
                    st.rerun()
                else:
                    ss.pop("strategy", None)
                    ss["ai_message"] = out.result.message

if "ai_message" in ss:
    st.info(f"🤔 {ss['ai_message']}")


# ---------------------------------------------------------------------------
# Step 2: "Here's what I understood" preview + Run button
# ---------------------------------------------------------------------------

if "strategy" not in ss:
    st.info("👆 Describe a strategy (or click an example), then click **Interpret**. Nothing runs until you've "
            "checked the AI's interpretation.")
    st.stop()

strategy = ss["strategy"].model_copy(update={"ticker": ticker or ss["strategy"].ticker,
                                             "start_date": start, "end_date": end})
with st.container(border=True):
    st.subheader(f"🧠 Here's what I understood: {strategy.name}")
    st.markdown("\n".join(f"- {line}" for line in describe_strategy(strategy)))
    if strategy.assumptions:
        st.markdown("**Assumptions the AI made** (things you didn't spell out):")
        st.markdown("\n".join(f"- {a}" for a in strategy.assumptions))
    if ss.get("interp_attempts", 1) > 1:
        st.caption("ℹ️ The AI's first answer didn't pass validation, so it was automatically asked to fix it.")
    if ss.get("interpreted_text") != ss["strategy_text"].strip():
        st.caption("✏️ You've edited the description since this was interpreted. Click **Interpret** to update.")
    with st.expander("Show the strategy as JSON (exactly what the engine will execute)"):
        st.json(strategy.model_dump(mode="json"))
    run_clicked = st.button("▶ Run backtest", type="primary")

params = (strategy.model_dump_json(), float(capital), float(commission), float(slippage))


# ---------------------------------------------------------------------------
# Step 3: run
# ---------------------------------------------------------------------------

if run_clicked:
    if not ticker:
        st.error("Please enter a ticker symbol in the sidebar.")
    elif start >= end:
        st.error("The start date must be before the end date.")
    else:
        with st.spinner(f"Downloading {ticker} prices and running the backtest..."):
            try:
                fetch_start = start - dt.timedelta(days=warmup_calendar_days(strategy))
                prices = load_prices(ticker, fetch_start, end)
                result = run_backtest(prices, strategy, capital, commission, slippage, start, end)
                bh = buy_and_hold(result.prices, capital, commission, slippage)
                notes = []
                first_day = result.prices.index[0].date()
                if (first_day - start).days > 7:
                    notes.append(f"{ticker} data only starts on {first_day:%b %d, %Y}, so the test begins then.")
                if prices.index[0] > result.prices.index[0] - pd.Timedelta(days=warmup_calendar_days(strategy) - 20):
                    notes.append("There wasn't much history before the start date, so indicators may "
                                 "need some time to 'warm up' before the first signal.")
                try:
                    spy_prices = load_prices("SPY", start, end)
                    spy_window = spy_prices.loc[spy_prices.index >= result.prices.index[0]]
                    spy = buy_and_hold(spy_window, capital, commission, slippage).rename("SPY")
                    spy = spy.reindex(result.equity.index).ffill()
                except DataError:
                    spy = None
                    notes.append("Couldn't load SPY for the S&P 500 benchmark this time.")
                ss["run"] = {
                    "params": params, "strategy": strategy, "result": result,
                    "bh": bh, "spy": spy, "notes": notes,
                }
            except (DataError, ValueError) as exc:
                ss.pop("run", None)
                st.error(f"⚠️ {exc}")

run = ss.get("run")
if run is None:
    st.stop()

if run["params"] != params:
    st.warning("The strategy or settings changed since this run. Click **Run backtest** to update the results.")

result = run["result"]
strategy_ran: Strategy = run["strategy"]
bh: pd.Series = run["bh"]
spy: pd.Series | None = run["spy"]
cap = result.initial_capital
for note in run["notes"]:
    st.info(note)

# ---------------------------------------------------------------------------
# Metric cards
# ---------------------------------------------------------------------------

m = result.metrics
bh_m = compute_metrics(bh, cap)
spy_m = compute_metrics(spy.dropna(), cap) if spy is not None and spy.notna().any() else None
t0, t1 = result.equity.index[0], result.equity.index[-1]

st.subheader(f"Results: {strategy_ran.ticker}, {t0:%b %d, %Y} to {t1:%b %d, %Y}")
st.caption(f"Small colored numbers compare the strategy with buying and holding {strategy_ran.ticker} "
           "(pp = percentage points; green = better).")
c = st.columns(4)
c[0].metric("Total return", pct(m["total_return"]), pp_delta(m["total_return"], bh_m["total_return"]), border=True)
c[1].metric("CAGR", pct(m["cagr"]), pp_delta(m["cagr"], bh_m["cagr"]), border=True)
c[2].metric("Sharpe ratio", num(m["sharpe"]),
            None if is_missing(m["sharpe"]) else f"{m['sharpe'] - bh_m['sharpe']:+.2f}",
            border=True, help="Return per unit of risk, annualized. Risk-free rate assumed to be 0%.")
c[3].metric("Max drawdown", pct(m["max_drawdown"]), pp_delta(m["max_drawdown"], bh_m["max_drawdown"]),
            border=True, help="Biggest peak-to-trough fall in portfolio value.")
c = st.columns(4)
c[0].metric("Trades", f"{m['num_trades']}", border=True)
c[1].metric("Win rate", pct(m["win_rate"], 0), border=True)
c[2].metric("Time invested", pct(m["exposure"], 0), border=True,
            help="Share of trading days with money in the market. Idle cash earns 0%.")
c[3].metric("Volatility", pct(m["volatility"]),
            pp_delta(m["volatility"], bh_m["volatility"]), delta_color="inverse", border=True)


# ---------------------------------------------------------------------------
# Comparison table
# ---------------------------------------------------------------------------

rows = [
    ("Final value", "final_equity", money),
    ("Total return", "total_return", pct),
    ("CAGR", "cagr", pct),
    ("Annualized volatility", "volatility", pct),
    ("Sharpe ratio (risk-free = 0%)", "sharpe", num),
    ("Max drawdown", "max_drawdown", pct),
    ("Number of trades", "num_trades", lambda x: f"{x}"),
    ("Win rate", "win_rate", pct),
    ("Average winning trade", "avg_win", pct),
    ("Average losing trade", "avg_loss", pct),
    ("Time invested", "exposure", lambda x: pct(x, 0)),
]
cols = {"Strategy": m, f"Buy & hold {strategy_ran.ticker}": bh_m}
if spy_m:
    cols["Buy & hold SPY (S&P 500)"] = spy_m
table = pd.DataFrame(
    {name: [fmt(metrics[key]) for _, key, fmt in rows] for name, metrics in cols.items()},
    index=[label for label, _, _ in rows],
)
with st.expander("📊 Full comparison vs benchmarks", expanded=True):
    st.dataframe(table, width="stretch")


# ---------------------------------------------------------------------------
# Charts
# ---------------------------------------------------------------------------

fig = go.Figure()
fig.add_trace(go.Scatter(x=result.equity.index, y=result.equity, name="Strategy",
                         line=dict(color=COLORS["strategy"], width=2.5)))
fig.add_trace(go.Scatter(x=bh.index, y=bh, name=f"Buy & hold {strategy_ran.ticker}",
                         line=dict(color=COLORS["bh"], width=1.5)))
if spy is not None:
    fig.add_trace(go.Scatter(x=spy.index, y=spy, name="Buy & hold SPY",
                             line=dict(color=COLORS["spy"], width=1.5, dash="dot")))
fig.update_layout(title="Growth of your portfolio", yaxis_title="Portfolio value ($)", yaxis_tickprefix="$",
                  hovermode="x unified", legend=dict(orientation="h", y=1.08), height=420,
                  margin=dict(t=70, b=30))
st.plotly_chart(fig)

px = result.prices
fig = go.Figure()
fig.add_trace(go.Scatter(x=px.index, y=px["Close"], name=f"{strategy_ran.ticker} close",
                         line=dict(color="#7F8C8D", width=1.3)))
for ind in strategy_ran.indicators:
    if ind.type in PRICE_SCALE_TYPES and ind.type != "PRICE":
        fig.add_trace(go.Scatter(x=px.index, y=result.indicators[ind.id], name=describe_indicator(ind),
                                 line=dict(width=1.2)))
tr = result.trades
if not tr.empty:
    fig.add_trace(go.Scatter(x=tr["entry_date"], y=tr["entry_price"], mode="markers", name="Buy",
                             marker=dict(symbol="triangle-up", size=12, color=COLORS["buy"],
                                         line=dict(width=1, color="white"))))
    closed = tr[tr["exit_reason"] != "Still open at end"]
    fig.add_trace(go.Scatter(x=closed["exit_date"], y=closed["exit_price"], mode="markers", name="Sell",
                             text=closed["exit_reason"], hovertemplate="%{text}: $%{y:.2f}<extra></extra>",
                             marker=dict(symbol="triangle-down", size=12, color=COLORS["sell"],
                                         line=dict(width=1, color="white"))))
fig.update_layout(title="Price with buy & sell points", yaxis_title="Price ($)", yaxis_tickprefix="$",
                  hovermode="x unified", legend=dict(orientation="h", y=1.08), height=420,
                  margin=dict(t=70, b=30))
st.plotly_chart(fig)


# ---------------------------------------------------------------------------
# Trades table
# ---------------------------------------------------------------------------

st.subheader(f"Trades ({len(tr)})")
if tr.empty:
    st.info("The strategy never bought during this period, so the money stayed in cash.")
else:
    show = tr.copy()
    show["entry_date"] = show["entry_date"].dt.date
    show["exit_date"] = show["exit_date"].dt.date
    st.dataframe(
        show,
        hide_index=True,
        column_config={
            "entry_date": st.column_config.DateColumn("Entry date"),
            "entry_price": st.column_config.NumberColumn("Entry price", format="$%.2f"),
            "exit_date": st.column_config.DateColumn("Exit date"),
            "exit_price": st.column_config.NumberColumn("Exit price", format="$%.2f"),
            "shares": st.column_config.NumberColumn("Shares", format="%.2f"),
            "pnl": st.column_config.NumberColumn("Profit / loss", format="$%.2f"),
            "return_pct": st.column_config.NumberColumn("Return", format="%.2f%%"),
            "days_held": st.column_config.NumberColumn("Days held"),
            "exit_reason": st.column_config.TextColumn("Exit reason"),
        },
    )

st.caption(
    "How it works: signals use each day's closing price, and trades happen at the **next day's open** "
    "(no peeking into the future). Prices are adjusted for splits and dividends. Long only; idle cash earns 0%. "
    "Sharpe ratio assumes a 0% risk-free rate. A position still open at the end is valued at the last close. "
    "**Educational only, not investment advice.**"
)
