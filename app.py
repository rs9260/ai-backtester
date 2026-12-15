"""AI Strategy Backtester: Streamlit UI.

Flow: describe a strategy in English -> Gemini turns it into validated JSON ->
"Here's what I understood" preview -> Run backtest -> results vs benchmarks ->
AI critic + suggested improvements -> chat tweaks.
"""

from __future__ import annotations

import datetime as dt

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from ai import (MAX_AI_CALLS_PER_SESSION, AIError, ai_calls_used, critique_backtest, interpret_strategy,
                tweak_strategy)
from comparison import (DEFAULT_TICKERS, MAX_TICKERS, Comparison, compare_verdict, multi_summary, multi_table,
                        multi_verdict, parse_tickers, run_compare, run_multi)
from data import DataError, load_prices
from engine import PRICE_SCALE_TYPES, buy_and_hold, compute_metrics, run_backtest, warmup_calendar_days
from examples import PRESETS, preset_strategy
from report import METRIC_ROWS, is_missing, metrics_table, money, num, pct, summary_html, trades_csv
from review import build_summary, compute_flags
from schema import Strategy, describe_indicator, describe_strategy

st.set_page_config(page_title="AI Strategy Backtester", page_icon="📈", layout="wide")

COLORS = {"strategy": "#2E86DE", "bh": "#F39C12", "spy": "#8E8E93", "buy": "#27AE60", "sell": "#E74C3C"}
RATING_BADGES = {"promising": "🟢 Promising", "mixed": "🟡 Mixed", "weak": "🔴 Weak"}
today = dt.date.today()


# ---------------------------------------------------------------------------
# Formatting helpers
# ---------------------------------------------------------------------------

def pp_delta(a, b) -> str | None:
    """Difference in percentage points, for st.metric deltas."""
    return None if is_missing(a) or is_missing(b) else f"{(a - b) * 100:+.1f} pp"


def rule_lines(s: Strategy) -> list[str]:
    """describe_strategy without the ticker/dates line (for tabs that set those themselves)."""
    return [line for line in describe_strategy(s) if not line.startswith("**Ticker:**")]


def strategy_changes(old: Strategy, new: Strategy) -> list[str]:
    """Plain-English lines that differ between two strategies (computed, not AI-written)."""
    before, after = describe_strategy(old), describe_strategy(new)
    added = [f"➕ {line}" for line in after if line not in before]
    removed = [f"➖ ~~{line}~~" for line in before if line not in after]
    return added + removed or ["(No visible change in the rules.)"]


# ---------------------------------------------------------------------------
# Session state + callbacks
# ---------------------------------------------------------------------------

ss = st.session_state
ss.setdefault("ticker", "QQQ")
ss.setdefault("start", dt.date(2010, 1, 1))
ss.setdefault("end", today)
ss.setdefault("strategy_text", "")
ss.setdefault("chat", [])

# Copy a new strategy's ticker/dates into the sidebar widgets. Streamlit only allows this
# before the widgets are drawn, hence the "pending" handoff + rerun.
if "pending_sidebar" in ss:
    ss["ticker"], ss["start"], ss["end"] = ss.pop("pending_sidebar")


def load_preset(label: str) -> None:
    """Load a ready-made strategy instantly: no AI call needed."""
    ss["strategy_text"] = PRESETS[label]["text"]
    ss["interpreted_text"] = PRESETS[label]["text"]
    set_strategy(preset_strategy(label), f"📚 Preset: {label} (loaded instantly, no AI needed)", auto_run=False)
    ss.pop("run", None)
    ss.pop("ai_message", None)
    ss["chat"] = []


def set_strategy(s: Strategy, origin: str, auto_run: bool) -> None:
    """Make `s` the current strategy (callbacks only: they run before widgets are drawn)."""
    ss["strategy"] = s
    ss["strategy_origin"] = origin
    ss["ticker"], ss["start"], ss["end"] = s.ticker, s.start_date, s.end_date
    if auto_run:
        ss["auto_run"] = True


def apply_suggestion(i: int) -> None:
    sug = ss["run"]["critique"].suggestions[i]
    set_strategy(sug.strategy, f"💡 Applied suggestion: {sug.title}", auto_run=True)
    ss["chat"].append({"role": "assistant", "content": f"Applied the suggestion **{sug.title}** and reran the backtest."})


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
    usage_slot = st.empty()  # filled at the end of the script (after this run's AI calls)
    st.caption("Interpreting, reviewing and chat tweaks use the AI. Presets, backtests and the Multi-ticker "
               "and Compare tabs don't.")
    st.divider()
    st.caption("Educational only, not investment advice.")


# ---------------------------------------------------------------------------
# Step 1: describe the strategy
# ---------------------------------------------------------------------------

st.title("📈 AI Strategy Backtester")
st.markdown(
    "**1.** Describe a trading strategy in plain English  →  **2.** check what the AI understood  →  "
    "**3.** run the backtest  →  **4.** read the AI's honest review and try its ideas or your own tweaks.  \n"
    "Then check whether it holds up on other stocks (**Multi-ticker** tab) or pit two ideas against each other "
    "(**Compare** tab)."
)
with st.expander("ℹ️ How it works & what the numbers mean"):
    st.markdown("""
**How it works.** The AI (Google Gemini) **only translates**: your words become a strict, validated rule set
(JSON) that you check before anything runs. It never writes or runs code. A plain Python engine then replays the
rules day by day: signals use each day's **close**, trades happen at the **next day's open** (no peeking ahead),
and every trade pays the commission and slippage from the sidebar. After the backtest the AI reviews the numbers,
which come from the engine and not from the AI.

**What the numbers mean**
- **Total return / CAGR**: overall gain, and the same gain as an average yearly growth rate.
- **Sharpe ratio**: return per unit of risk (risk-free rate assumed 0%). Around 1 is good for a single stock or ETF.
- **Max drawdown**: the worst peak-to-trough fall. This is the pain you'd have had to sit through.
- **Win rate / average win & loss**: how often trades made money, and how much on average.
- **Time invested**: share of days with money in the market (idle cash earns 0%).
- **Buy & hold**: just buying on day one and never selling. The bar any strategy must beat.

**Limits.** Long only, one ticker at a time, daily data from Yahoo Finance. Backtests look backward: a strategy
that worked in the past can fail in the future, especially if it was tuned to fit the past (*overfitting*).
""")

st.text_area(
    "Describe your strategy",
    key="strategy_text",
    height=110,
    max_chars=1500,
    placeholder="e.g. Buy QQQ when the 50-day SMA crosses above the 200-day SMA, "
                "sell when it crosses below, 8% stop-loss",
)
interpret_clicked = st.button("🔍 Interpret", type="primary")
st.caption("…or load a ready-made strategy (instant, no AI needed):")
preset_cols = st.columns(3)
for i, label in enumerate(PRESETS):
    preset_cols[i % 3].button(label, key=f"preset_{i}", on_click=load_preset, args=(label,), width="stretch")

if interpret_clicked:
    text = ss["strategy_text"].strip()
    if not text:
        st.warning("Type a strategy first, or click one of the presets.")
    else:
        with st.spinner("Asking Gemini to translate your strategy into rules..."):
            try:
                out = interpret_strategy(text, ticker or "QQQ", start, end, today)
            except AIError as exc:
                st.error(f"⚠️ {exc}")
            else:
                ss.pop("run", None)
                ss["chat"] = []
                ss["interpreted_text"] = text
                if out.result.understood:
                    s = out.result.strategy
                    ss["strategy"] = s
                    ss["strategy_origin"] = "interpreted"
                    ss["interp_attempts"] = out.attempts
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

def render_preview(strategy: Strategy) -> bool:
    """Show the preview card. Returns True if Run backtest was clicked."""
    with st.container(border=True):
        st.subheader(f"🧠 Here's what I understood: {strategy.name}")
        origin = ss.get("strategy_origin", "interpreted")
        if origin != "interpreted":
            st.caption(origin)
        st.markdown("\n".join(f"- {line}" for line in describe_strategy(strategy)))
        if strategy.assumptions:
            st.markdown("**Notes:**" if origin.startswith("📚 Preset") else
                        "**Assumptions the AI made** (things you didn't spell out):")
            st.markdown("\n".join(f"- {a}" for a in strategy.assumptions))
        if origin == "interpreted" and ss.get("interp_attempts", 1) > 1:
            st.caption("ℹ️ The AI's first answer didn't pass validation, so it was automatically asked to fix it.")
        if origin == "interpreted" and ss.get("interpreted_text") != ss["strategy_text"].strip():
            st.caption("✏️ You've edited the description since this was interpreted. Click **Interpret** to update.")
        with st.expander("Show the strategy as JSON (exactly what the engine will execute)"):
            st.json(strategy.model_dump(mode="json"))
        return st.button("▶ Run backtest", type="primary")


# ---------------------------------------------------------------------------
# Step 3: run the backtest (+ automatic checks + AI review)
# ---------------------------------------------------------------------------

def do_backtest(strategy: Strategy, params: tuple) -> dict:
    """Run strategy + benchmarks + checks. Raises DataError / ValueError."""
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

    cap = result.initial_capital
    m = result.metrics
    bh_m = compute_metrics(bh, cap)
    spy_m = compute_metrics(spy.dropna(), cap) if spy is not None and spy.notna().any() else None

    # Cost stress test: same strategy, much higher slippage.
    stress_slip = round(max(0.25, slippage * 4), 2)
    stress_m = run_backtest(prices, strategy, capital, commission, stress_slip, start, end).metrics
    t0, t1 = result.equity.index[0], result.equity.index[-1]
    years = (t1 - t0).days / 365.25
    flags = compute_flags(strategy, m, bh_m, spy_m, years, stress_m, stress_slip)
    summary = build_summary(strategy, m, bh_m, spy_m, flags, t0.date(), t1.date(),
                            commission, slippage, stress_m, stress_slip)
    return {"params": params, "strategy": strategy, "result": result, "bh": bh, "spy": spy,
            "notes": notes, "m": m, "bh_m": bh_m, "spy_m": spy_m, "flags": flags, "summary": summary}


def add_critique(run: dict) -> None:
    with st.spinner("🤖 The AI critic is reviewing the results..."):
        try:
            run["critique"] = critique_backtest(run["strategy"], run["summary"])
            run.pop("critique_error", None)
        except AIError as exc:
            run["critique"] = None
            run["critique_error"] = str(exc)


# ---------------------------------------------------------------------------
# Results
# ---------------------------------------------------------------------------

def render_review(run: dict) -> None:
    st.subheader("🤖 AI review")
    if run.get("critique_pending"):  # first time this run is shown: ask the critic now,
        add_critique(run)            # so the new numbers above are already on screen
        run.pop("critique_pending")
    critique = run.get("critique")
    with st.container(border=True):
        if critique:
            st.markdown(f"#### {RATING_BADGES[critique.rating]}")
            st.write(critique.verdict)
        else:
            st.warning(f"⚠️ {run.get('critique_error', 'The AI review is not available.')}")
            if st.button("🔄 Retry AI review"):
                add_critique(run)
                st.rerun()
        st.markdown("**Automatic checks** (calculated by the app, not the AI):")
        st.markdown("\n".join(
            f"- {'✅' if f.kind == 'good' else '⚠️'} **{f.title}**: {f.detail}" for f in run["flags"]
        ))
        if critique and critique.issues:
            st.markdown("**The AI also noticed:**")
            st.markdown("\n".join(f"- {issue}" for issue in critique.issues))

    if critique and critique.suggestions:
        st.markdown("#### 💡 Ideas to test next")
        cols = st.columns(len(critique.suggestions))
        for i, (col, sug) in enumerate(zip(cols, critique.suggestions)):
            with col.container(border=True):
                st.markdown(f"**{sug.title}**")
                st.write(sug.rationale)
                with st.expander("What changes"):
                    st.markdown("\n".join(f"- {line}" for line in strategy_changes(run["strategy"], sug.strategy)))
                st.button("Apply & rerun", key=f"apply_{i}", on_click=apply_suggestion, args=(i,), width="stretch")
        st.caption("Each idea is a new hypothesis to test, not a promise. Trying lots of variations on the same "
                   "data and keeping the best one is exactly how overfitting happens.")


def render_results(run: dict, params: tuple) -> None:
    if run["params"] != params:
        st.warning("The strategy or settings changed since this run. Click **Run backtest** to update the results.")
    result = run["result"]
    strategy_ran: Strategy = run["strategy"]
    bh, spy = run["bh"], run["spy"]
    m, bh_m, spy_m = run["m"], run["bh_m"], run["spy_m"]
    if strategy_ran.ticker == "SPY":  # the SPY benchmark would just repeat buy & hold
        spy = spy_m = None
    for note in run["notes"]:
        st.info(note)

    # Metric cards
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

    # Comparison table
    table_cols = {"Strategy": m, f"Buy & hold {strategy_ran.ticker}": bh_m}
    if spy_m:
        table_cols["Buy & hold SPY (S&P 500)"] = spy_m
    with st.expander("📊 Full comparison vs benchmarks"):
        st.dataframe(metrics_table(table_cols), width="stretch")

    render_review(run)

    # Equity curve
    fig = equity_fig = go.Figure()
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

    # Price chart with trades
    px = result.prices
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=px.index, y=px["Close"], name=f"{strategy_ran.ticker} close",
                             line=dict(color="#7F8C8D", width=1.3)))
    for ind in strategy_ran.indicators:
        if ind.type in PRICE_SCALE_TYPES and ind.type != "PRICE" and ind.source != "volume":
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

    # Trades table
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

    # Exports
    st.subheader("⬇️ Download")
    stem = f"{strategy_ran.ticker}_{t0:%Y%m%d}-{t1:%Y%m%d}"
    metrics = {"Strategy": m, f"Buy & hold {strategy_ran.ticker}": bh_m}
    if spy_m:
        metrics["Buy & hold SPY"] = spy_m
    report = summary_html(
        strategy_ran, metrics, run["flags"], (t0.date(), t1.date()),
        {"Starting capital": money(result.initial_capital), "Commission per trade": f"${run['params'][2]:,.2f}",
         "Slippage per trade": f"{run['params'][3]:.2f}%", "Trades executed at": "next day's open"},
        equity_fig=equity_fig, critique=run.get("critique"), generated=today,
    )
    c = st.columns(2)
    c[0].download_button("📄 One-page summary (HTML)", report, file_name=f"backtest_summary_{stem}.html",
                         mime="text/html", width="stretch",
                         help="Opens in any browser. Use your browser's Print → Save as PDF for a PDF.")
    c[1].download_button("📊 Trades (CSV)", trades_csv(tr), file_name=f"trades_{stem}.csv", mime="text/csv",
                         width="stretch", disabled=tr.empty, help="Opens in Excel or Google Sheets.")


# ---------------------------------------------------------------------------
# Step 4: chat tweaks
# ---------------------------------------------------------------------------

def render_chat(strategy: Strategy) -> None:
    st.subheader("💬 Tweak the strategy")
    st.caption("Ask for a change in plain English, like *“change the stop-loss to 5%”*, *“add a 200-day SMA "
               "trend filter”* or *“try it on MSFT”*. You can also ask questions about the results.")
    for msg in ss["chat"]:
        with st.chat_message(msg["role"]):
            st.markdown(msg["content"])

    message = st.chat_input("Type a change or a question...")
    if not message:
        return
    ss["chat"].append({"role": "user", "content": message})
    with st.chat_message("user"):
        st.markdown(message)
    run = ss.get("run")
    results = run["summary"] if run and run["strategy"] == strategy else None
    with st.chat_message("assistant"), st.spinner("Thinking..."):
        try:
            reply = tweak_strategy(strategy, message, ss["chat"][:-1], results, today)
        except AIError as exc:
            ss["chat"].append({"role": "assistant", "content": f"⚠️ {exc}"})
            st.rerun()
    if reply.understood and reply.strategy is not None:
        ss["chat"].append({"role": "assistant", "content": f"✅ {reply.message} Rerunning the backtest..."})
        new = reply.strategy
        ss["strategy"] = new
        ss["strategy_origin"] = f"💬 Changed via chat: “{message}”"
        ss["pending_sidebar"] = (new.ticker, new.start_date, new.end_date)
        ss["auto_run"] = True
    else:
        ss["chat"].append({"role": "assistant", "content": reply.message})
    st.rerun()


# ---------------------------------------------------------------------------
# Tab 2: Multi-ticker test
# ---------------------------------------------------------------------------

ss.setdefault("multi_tickers", ", ".join(DEFAULT_TICKERS))


def reset_tickers() -> None:
    ss["multi_tickers"] = ", ".join(DEFAULT_TICKERS)


def render_multi(strategy: Strategy) -> None:
    st.markdown("Does the strategy work **in general**, or only on one lucky chart? This runs the same rules on "
                "several stocks and ETFs and compares each with simply buying and holding **that same ticker**.")
    st.caption(f"Testing **{strategy.name}** from {start:%b %d, %Y} to {end:%b %d, %Y} with the sidebar's "
               "capital and costs. (The sidebar's ticker is not used here.)")
    with st.expander("Rules being tested"):
        st.markdown("\n".join(f"- {line}" for line in rule_lines(strategy)))

    c1, c2 = st.columns([5, 1], vertical_alignment="bottom")
    c1.text_input("Tickers (separate with commas)", key="multi_tickers",
                  help=f"Up to {MAX_TICKERS} Yahoo Finance symbols.")
    c2.button("Reset list", on_click=reset_tickers, width="stretch")
    tickers, problems = parse_tickers(ss["multi_tickers"])
    params = (strategy.model_dump_json(), tuple(tickers), float(capital), float(commission), float(slippage))

    if st.button("▶ Run on all tickers", type="primary"):
        if not tickers:
            st.error("Enter at least one ticker symbol.")
        elif start >= end:
            st.error("The start date must be before the end date.")
        else:
            bar = st.progress(0.0, text="Starting...")
            runs = run_multi(strategy, tickers, start, end, load_prices, capital, commission, slippage,
                             progress=lambda i, t: bar.progress(i / len(tickers), text=f"Testing {t}..."))
            bar.empty()
            ss["multi"] = {"params": params, "runs": runs}
    for p in problems:
        st.caption(f"⚠️ {p}")

    if "multi" in ss:
        render_multi_results(ss["multi"], params)


def render_multi_results(multi: dict, params: tuple) -> None:
    if multi["params"] != params:
        st.warning("The strategy, tickers or settings changed since this run. Click **Run on all tickers** to update.")
    runs = multi["runs"]
    summary = multi_summary(runs)
    n = summary["tested"]
    if n == 0:
        st.error("None of the tickers could be tested: " + " ".join(f"{r.ticker}: {r.error}" for r in runs))
        return

    st.subheader(f"Beat buy-and-hold on {summary['beat_return']} of {n} tickers")
    c = st.columns(4)
    c[0].metric("Higher total return", f"{summary['beat_return']} / {n}", border=True,
                help="Tickers where the strategy ended with more money than buying and holding that ticker.")
    c[1].metric("Better Sharpe ratio", f"{summary['beat_sharpe']} / {n}", border=True,
                help="Better return per unit of risk (risk-free rate = 0%).")
    c[2].metric("Smaller max drawdown", f"{summary['smaller_drawdown']} / {n}", border=True)
    c[3].metric("Made money at all", f"{summary['made_money']} / {n}", border=True)
    gap = summary["median_cagr_gap"] * 100
    st.info(f"📋 {multi_verdict(summary)}  \nOn a typical ticker the strategy grew **{abs(gap):.1f} percentage "
            f"points per year {'slower' if gap < 0 else 'faster'}** than buy-and-hold (median CAGR difference).")
    if summary["late_start"]:
        st.caption("ℹ️ Data starts later for " + ", ".join(summary["late_start"]) +
                   ", so those tests are shorter (see the *Test starts* column).")
    for r in runs:
        if not r.ok:
            st.warning(f"Skipped {r.ticker}: {r.error}")

    ok = [r for r in runs if r.ok]
    fig = go.Figure()
    fig.add_trace(go.Bar(x=[r.ticker for r in ok], y=[r.metrics["cagr"] * 100 for r in ok],
                         name="Strategy", marker_color=COLORS["strategy"]))
    fig.add_trace(go.Bar(x=[r.ticker for r in ok], y=[r.bh_metrics["cagr"] * 100 for r in ok],
                         name="Buy & hold (same ticker)", marker_color=COLORS["bh"]))
    fig.update_layout(barmode="group", title="Yearly growth rate (CAGR): strategy vs buy & hold",
                      yaxis_title="CAGR (%)", yaxis_ticksuffix="%", legend=dict(orientation="h", y=1.1),
                      height=400, margin=dict(t=70, b=30))
    st.plotly_chart(fig)

    pct_col = lambda label: st.column_config.NumberColumn(label, format="%.1f%%")
    st.dataframe(
        multi_table(runs),
        hide_index=True,
        column_config={
            "Strategy return": pct_col("Strategy return"),
            "Buy & hold return": pct_col("Buy & hold return"),
            "Difference (pp)": st.column_config.NumberColumn("Difference (pp)", format="%+.1f"),
            "Strategy CAGR": pct_col("Strategy CAGR"),
            "Buy & hold CAGR": pct_col("Buy & hold CAGR"),
            "Strategy Sharpe": st.column_config.NumberColumn("Strategy Sharpe", format="%.2f"),
            "Buy & hold Sharpe": st.column_config.NumberColumn("Buy & hold Sharpe", format="%.2f"),
            "Strategy max drawdown": pct_col("Strategy max drawdown"),
            "Buy & hold max drawdown": pct_col("Buy & hold max drawdown"),
            "Time invested": st.column_config.NumberColumn("Time invested", format="%.0f%%"),
            "Test starts": st.column_config.DateColumn("Test starts"),
        },
    )
    st.download_button("📊 Download this table (CSV)", multi_table(runs).to_csv(index=False).encode("utf-8"),
                       file_name="multi_ticker_results.csv", mime="text/csv")
    st.caption("Total return can be huge for some stocks (e.g. NVDA), so the chart uses CAGR, the average yearly "
               "growth rate, which is easier to compare. Testing many tickers is a robustness check: a rule that "
               "only works on one of them probably isn't a real edge.")


# ---------------------------------------------------------------------------
# Tab 3: Compare two strategies
# ---------------------------------------------------------------------------

for _slot in "ab":
    ss.setdefault(f"cmp_text_{_slot}", "")


def use_current_strategy(slot: str) -> None:
    ss[f"cmp_{slot}"] = ss["strategy"]
    ss.pop(f"cmp_msg_{slot}", None)


def use_preset_in_slot(slot: str) -> None:
    label = ss.get(f"cmp_preset_{slot}")
    if label in PRESETS:
        ss[f"cmp_{slot}"] = preset_strategy(label)
        ss[f"cmp_text_{slot}"] = PRESETS[label]["text"]
        ss.pop(f"cmp_msg_{slot}", None)


def render_compare_slot(slot: str) -> None:
    label = slot.upper()
    st.subheader(f"Strategy {label}")
    st.text_area(f"Describe strategy {label}", key=f"cmp_text_{slot}", height=90, max_chars=1500,
                 placeholder="e.g. Buy when RSI(14) is below 30, sell when it's above 70")
    st.selectbox("…or pick a preset (no AI needed)", list(PRESETS), index=None, key=f"cmp_preset_{slot}",
                 on_change=use_preset_in_slot, args=(slot,), placeholder="Choose a preset")
    c1, c2 = st.columns(2)
    interpret_clicked = c1.button("🔍 Interpret", key=f"cmp_interp_{slot}", width="stretch")
    c2.button("Use Backtest-tab strategy", key=f"cmp_use_{slot}", on_click=use_current_strategy, args=(slot,),
              disabled="strategy" not in ss, width="stretch")
    if interpret_clicked:
        text = ss[f"cmp_text_{slot}"].strip()
        if not text:
            st.warning("Type a strategy first.")
        else:
            with st.spinner("Asking Gemini to translate it into rules..."):
                try:
                    out = interpret_strategy(text, ticker or "QQQ", start, end, today)
                except AIError as exc:
                    st.error(f"⚠️ {exc}")
                else:
                    if out.result.understood:
                        ss[f"cmp_{slot}"] = out.result.strategy
                        ss.pop(f"cmp_msg_{slot}", None)
                    else:
                        ss.pop(f"cmp_{slot}", None)
                        ss[f"cmp_msg_{slot}"] = out.result.message
    if f"cmp_msg_{slot}" in ss:
        st.info(f"🤔 {ss[f'cmp_msg_{slot}']}")
    s: Strategy | None = ss.get(f"cmp_{slot}")
    if s is not None:
        with st.container(border=True):
            st.markdown(f"**🧠 {s.name}**")
            st.markdown("\n".join(f"- {line}" for line in rule_lines(s)))
            if ticker and s.ticker != ticker:
                st.caption(f"ℹ️ This mentions {s.ticker}, but both strategies run on **{ticker}** (sidebar) "
                           "so the comparison is fair.")


def render_compare() -> None:
    st.markdown("Put two strategies **head to head** on the same ticker, dates and costs. Describe each one, "
                "or copy the strategy from the Backtest tab.")
    cols = st.columns(2)
    for slot, col in zip("ab", cols):
        with col:
            render_compare_slot(slot)

    a, b = ss.get("cmp_a"), ss.get("cmp_b")
    if a is None or b is None:
        st.info("Set up both strategies to compare them.")
        return
    st.caption(f"Both run on **{ticker or '—'}** from {start:%b %d, %Y} to {end:%b %d, %Y} with the sidebar's "
               "capital and costs.")
    params = (a.model_dump_json(), b.model_dump_json(), ticker, start, end,
              float(capital), float(commission), float(slippage))
    if st.button("▶ Compare", type="primary"):
        if not ticker:
            st.error("Please enter a ticker symbol in the sidebar.")
        elif start >= end:
            st.error("The start date must be before the end date.")
        else:
            with st.spinner(f"Running both strategies on {ticker}..."):
                ss["cmp_run"] = {"params": params,
                                 "cmp": run_compare(a, b, ticker, start, end, load_prices,
                                                    capital, commission, slippage)}
    if "cmp_run" in ss:
        render_compare_results(ss["cmp_run"], params, a, b)


def render_compare_results(cmp_run: dict, params: tuple, a: Strategy, b: Strategy) -> None:
    if cmp_run["params"] != params:
        st.warning("A strategy or setting changed since this comparison. Click **Compare** to update.")
    cmp: Comparison = cmp_run["cmp"]
    for name, r in (("A", cmp.a), ("B", cmp.b)):
        if not r.ok:
            st.error(f"⚠️ Strategy {name}: {r.error}")
    if not cmp.ok:
        return

    st.subheader(f"Results on {cmp.ticker}")
    st.info(f"📋 {compare_verdict(cmp)}")
    winners = cmp.winners()
    table = metrics_table({"Strategy A": cmp.a.metrics, "Strategy B": cmp.b.metrics,
                           f"Buy & hold {cmp.ticker}": cmp.a.bh_metrics})
    table["Better"] = [{"A": "🅰️ A", "B": "🅱️ B", "tie": "Tie"}.get(winners.get(key, "—"), "—")
                       for _, key, _ in METRIC_ROWS]
    st.dataframe(table, width="stretch")
    st.caption("“Better” means higher for returns, Sharpe and win rate; a smaller fall for drawdown; "
               "lower for volatility. Trade count and time invested aren't better or worse by themselves.")

    fig = go.Figure()
    fig.add_trace(go.Scatter(x=cmp.a.result.equity.index, y=cmp.a.result.equity, name="Strategy A",
                             line=dict(color=COLORS["strategy"], width=2.3)))
    fig.add_trace(go.Scatter(x=cmp.b.result.equity.index, y=cmp.b.result.equity, name="Strategy B",
                             line=dict(color="#8E44AD", width=2.3)))
    fig.add_trace(go.Scatter(x=cmp.a.bh.index, y=cmp.a.bh, name=f"Buy & hold {cmp.ticker}",
                             line=dict(color=COLORS["bh"], width=1.4, dash="dot")))
    fig.update_layout(title="Growth of your portfolio: A vs B", yaxis_title="Portfolio value ($)",
                      yaxis_tickprefix="$", hovermode="x unified", legend=dict(orientation="h", y=1.08),
                      height=420, margin=dict(t=70, b=30))
    st.plotly_chart(fig)

    with st.expander("What's different between the rules"):
        la, lb = rule_lines(a), rule_lines(b)
        only_a = [line for line in la if line not in lb]
        only_b = [line for line in lb if line not in la]
        st.markdown("**Only in A:**\n" + ("\n".join(f"- {line}" for line in only_a) or "- (nothing)"))
        st.markdown("**Only in B:**\n" + ("\n".join(f"- {line}" for line in only_b) or "- (nothing)"))


# ---------------------------------------------------------------------------
# Page flow
# ---------------------------------------------------------------------------

tab_bt, tab_multi, tab_cmp = st.tabs(["📈 Backtest", "🌍 Multi-ticker", "⚖️ Compare"])

with tab_bt:
    if "strategy" not in ss:
        st.info("👆 Describe a strategy and click **Interpret**, or load one of the presets. Nothing runs until "
                "you've checked the rules.")
    else:
        strategy = ss["strategy"].model_copy(update={"ticker": ticker or ss["strategy"].ticker,
                                                     "start_date": start, "end_date": end})
        run_clicked = render_preview(strategy)
        params = (strategy.model_dump_json(), float(capital), float(commission), float(slippage))

        if run_clicked or ss.pop("auto_run", False):
            if not ticker:
                st.error("Please enter a ticker symbol in the sidebar.")
            elif start >= end:
                st.error("The start date must be before the end date.")
            else:
                try:
                    with st.spinner(f"Downloading {ticker} prices and running the backtest..."):
                        new_run = do_backtest(strategy, params)
                    new_run["critique_pending"] = True
                    ss["run"] = new_run
                except (DataError, ValueError) as exc:
                    ss.pop("run", None)
                    st.error(f"⚠️ {exc}")

        if "run" in ss:
            render_results(ss["run"], params)
        render_chat(strategy)

with tab_multi:
    if "strategy" not in ss:
        st.info("👆 First describe a strategy and click **Interpret** (or load a preset). Then you can test it on "
                "many tickers here.")
    else:
        render_multi(ss["strategy"])

with tab_cmp:
    render_compare()

used = ai_calls_used()
usage_slot.progress(min(used / MAX_AI_CALLS_PER_SESSION, 1.0),
                    text=f"AI requests this session: {used} / {MAX_AI_CALLS_PER_SESSION}")

st.caption(
    "How it works: signals use each day's closing price, and trades happen at the **next day's open** "
    "(no peeking into the future). Prices are adjusted for splits and dividends. Long only; idle cash earns 0%. "
    "Sharpe ratio assumes a 0% risk-free rate. A position still open at the end is valued at the last close. "
    "The AI only translates and reviews; all numbers come from the Python engine. "
    "**Educational only, not investment advice.**"
)
