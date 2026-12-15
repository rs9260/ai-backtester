"""Exports: the trades table as CSV and a one-page HTML summary of a backtest.

No Streamlit here, so it's easy to test. The HTML opens in any browser and prints to PDF.
"""

from __future__ import annotations

import datetime as dt
import html
import math
from typing import Optional

import pandas as pd
import plotly.graph_objects as go

from schema import Critique, Strategy, describe_strategy

# ---------------------------------------------------------------------------
# Number formatting (shared with the app)
# ---------------------------------------------------------------------------


def is_missing(x) -> bool:
    return x is None or (isinstance(x, float) and math.isnan(x))


def pct(x, digits: int = 1) -> str:
    return "—" if is_missing(x) else f"{x * 100:.{digits}f}%"


def num(x, digits: int = 2) -> str:
    return "—" if is_missing(x) else f"{x:.{digits}f}"


def money(x) -> str:
    return "—" if is_missing(x) else f"${x:,.0f}"


METRIC_ROWS = [  # (label, metrics key, formatter)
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


def metrics_table(columns: dict[str, dict]) -> pd.DataFrame:
    """Side-by-side formatted metrics: {column name: metrics dict}."""
    return pd.DataFrame(
        {name: [fmt(metrics[key]) for _, key, fmt in METRIC_ROWS] for name, metrics in columns.items()},
        index=[label for label, _, _ in METRIC_ROWS],
    )


# ---------------------------------------------------------------------------
# Trades CSV
# ---------------------------------------------------------------------------

def trades_csv(trades: pd.DataFrame) -> bytes:
    """The trades table as CSV bytes (opens in Excel / Google Sheets)."""
    out = trades.copy()
    for col in ("entry_date", "exit_date"):
        if col in out:
            out[col] = pd.to_datetime(out[col]).dt.date
    return out.round(4).to_csv(index=False).encode("utf-8")


# ---------------------------------------------------------------------------
# One-page HTML summary
# ---------------------------------------------------------------------------

def _md_to_html(line: str) -> str:
    """describe_strategy lines use **bold**; turn that into <b> after escaping."""
    parts = html.escape(line).split("**")
    return "".join(f"<b>{p}</b>" if i % 2 else p for i, p in enumerate(parts))


def summary_html(strategy: Strategy, metrics: dict[str, dict], flags: list, period: tuple[dt.date, dt.date],
                 settings: dict, equity_fig: Optional[go.Figure] = None,
                 critique: Optional[Critique] = None, generated: Optional[dt.date] = None) -> str:
    """A printable one-page report.

    metrics: {"Strategy": m, "Buy & hold X": bh_m, ...}; flags: review.Flag objects;
    settings: {"Starting capital": "$10,000", ...}.
    """
    esc = html.escape
    t0, t1 = period
    rules = "".join(f"<li>{_md_to_html(line)}</li>" for line in describe_strategy(strategy))
    assumptions = "".join(f"<li>{esc(a)}</li>" for a in strategy.assumptions)
    table = metrics_table(metrics).to_html(classes="metrics", border=0, escape=True)
    checks = "".join(
        f"<li>{'✅' if f.kind == 'good' else '⚠️'} <b>{esc(f.title)}</b>: {esc(f.detail)}</li>" for f in flags
    )
    review = ""
    if critique is not None:
        issues = "".join(f"<li>{esc(i)}</li>" for i in critique.issues)
        ideas = "".join(f"<li><b>{esc(s.title)}</b>: {esc(s.rationale)}</li>" for s in critique.suggestions)
        review = (f"<h2>AI review: {esc(critique.rating.capitalize())}</h2><p>{esc(critique.verdict)}</p>"
                  + (f"<ul>{issues}</ul>" if issues else "")
                  + (f"<h3>Ideas to test next</h3><ul>{ideas}</ul>" if ideas else ""))
    chart = ""
    if equity_fig is not None:
        fig = go.Figure(equity_fig)
        fig.update_layout(template="plotly_white", height=320, margin=dict(t=40, b=30, l=50, r=20))
        chart = fig.to_html(full_html=False, include_plotlyjs="cdn", config={"displayModeBar": False})
    setting_rows = "".join(f"<tr><td>{esc(k)}</td><td>{esc(str(v))}</td></tr>" for k, v in settings.items())

    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<title>Backtest summary: {esc(strategy.name)}</title>
<style>
  body {{ font-family: -apple-system, Segoe UI, Roboto, Arial, sans-serif; max-width: 860px; margin: 24px auto;
          color: #222; font-size: 14px; line-height: 1.45; padding: 0 16px; }}
  h1 {{ font-size: 22px; margin-bottom: 2px; }} h2 {{ font-size: 17px; margin: 18px 0 6px; }}
  h3 {{ font-size: 15px; margin: 10px 0 4px; }} .sub {{ color: #666; margin-top: 0; }}
  table {{ border-collapse: collapse; }} td, th {{ padding: 3px 10px; border-bottom: 1px solid #eee; text-align: left; }}
  table.metrics th {{ background: #f5f7fa; }} ul {{ margin: 4px 0 4px 18px; padding: 0; }}
  .grid {{ display: grid; grid-template-columns: 1fr 1fr; gap: 0 24px; }}
  .foot {{ color: #777; font-size: 12px; border-top: 1px solid #ddd; margin-top: 20px; padding-top: 8px; }}
  @media print {{ body {{ margin: 0 auto; font-size: 12px; }} }}
</style></head><body>
<h1>📈 {esc(strategy.name)}</h1>
<p class="sub">{esc(strategy.ticker)}, {t0:%b %d, %Y} to {t1:%b %d, %Y}. Generated by AI Strategy Backtester
on {(generated or dt.date.today()):%b %d, %Y}.</p>
<div class="grid">
  <div><h2>Rules</h2><ul>{rules}</ul>{f"<h3>Assumptions</h3><ul>{assumptions}</ul>" if assumptions else ""}</div>
  <div><h2>Settings</h2><table>{setting_rows}</table></div>
</div>
<h2>Results vs benchmarks</h2>
{table}
{chart}
<h2>Automatic checks</h2><ul>{checks or "<li>None.</li>"}</ul>
{review}
<p class="foot">Signals use each day's close; trades happen at the next day's open. Prices are adjusted for splits
and dividends. Long only; idle cash earns 0%. Sharpe ratio assumes a 0% risk-free rate. Past performance does not
predict future results. <b>Educational only, not investment advice.</b></p>
</body></html>"""
