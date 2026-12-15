# 📈 AI Strategy Backtester

Describe a trading strategy in plain English. The app turns it into strict, checkable rules,
backtests them on real daily price data, compares the result with simply buying and holding,
and has an AI give an honest review with ideas to try next.

**Live app: https://ai-backtester-rs.streamlit.app**

> Built for BYU IS 111 (Generative AI final project). Educational only, not investment advice.

![Backtest results](docs/screenshots/1_backtest.jpg)

## What it does

1. **Describe** a strategy in your own words, e.g. *"Buy QQQ when the 50-day SMA crosses above the 200-day SMA,
   sell when it crosses below, 8% stop-loss"*. You can also click one of the six ready-made presets.
2. **Check** the "Here's what I understood" preview: the exact rules in plain English, plus the JSON the engine
   will run. Nothing runs until you click **Run backtest**.
3. **See the results**: total return, CAGR, volatility, Sharpe ratio, max drawdown, trades, win rate and
   time invested. Each is compared with **buy-and-hold of the same ticker** and of **SPY**, with charts and a
   trade list.
4. **Read the AI review**: a rating (Promising / Mixed / Weak), automatic checks calculated by the app (too few
   trades, lost to buy-and-hold, cost sensitivity, overfitting risk…), and 2–3 ideas you can apply with one click.
   You can also chat to tweak it (*"change the stop-loss to 5%"*).
5. **Stress-test it**: the **Multi-ticker** tab runs the same rules on 8 stocks and ETFs and counts how many it
   beats. The **Compare** tab puts two strategies head to head.
6. **Download** a one-page summary (HTML, prints to PDF) and the trade list (CSV).

| AI review | Multi-ticker test | Compare |
|---|---|---|
| ![AI review](docs/screenshots/2_ai_review.jpg) | ![Multi-ticker](docs/screenshots/3_multi_ticker.jpg) | ![Compare](docs/screenshots/4_compare.jpg) |

## How it works

**Core design rule: the AI never writes or runs code.** Gemini only returns JSON, which must pass a strict schema
(pydantic). If the JSON is invalid, the error is sent back to the model for **one** automatic retry. If it fails
again, the user sees a friendly message. A plain, deterministic Python engine then executes the rules. All numbers
come from the engine; the AI only translates and reviews.

```mermaid
flowchart LR
    U([You]) -->|plain English| I[ai.py<br/>interpret_strategy]
    I -->|JSON| V{schema.py<br/>pydantic validation}
    V -->|invalid: 1 retry<br/>with the error| I
    V -->|valid Strategy| P[Preview:<br/>Here's what I understood]
    PR[examples.py<br/>6 presets] -->|valid Strategy, no AI| P
    P -->|Run backtest| E[engine.py<br/>backtest engine]
    D[(data.py<br/>Yahoo Finance prices)] --> E
    E --> M[Metrics + benchmarks<br/>buy & hold ticker and SPY]
    M --> R[review.py<br/>automatic checks]
    R -->|numbers only, no prices| C[ai.py<br/>critique_backtest]
    C -->|validated JSON| S[Verdict + suggestions<br/>Apply & rerun]
    S --> P
    M --> X[comparison.py<br/>Multi-ticker + Compare]
    M --> Q[report.py<br/>HTML summary + CSV]
```

### Backtest rules (no cheating)
- Daily bars. Signals are checked on each day's **close**, and trades happen at the **next day's open**,
  so there's no look-ahead.
- Long only, one position at a time. Idle cash earns 0%.
- Costs on every buy and sell: commission (default $0) and slippage (default 0.05%), both adjustable.
- Stop-loss and take-profit are checked against each day's low and high. If both could trigger on the same day,
  the engine assumes the stop came first (the cautious choice).
- Prices are adjusted for splits and dividends. Sharpe ratio uses a 0% risk-free rate.

### Files
| File | What it does |
|---|---|
| `app.py` | Streamlit user interface: three tabs, sidebar settings, charts |
| `schema.py` | The fixed JSON schema (pydantic) and plain-English descriptions of rules |
| `ai.py` | **All** Gemini calls and system prompts, the retry logic and the usage guard |
| `engine.py` | Indicators (SMA, EMA, RSI, MACD, Bollinger, highest/lowest, price, volume), backtest, metrics |
| `data.py` | Cached price downloads from Yahoo Finance (yfinance) |
| `review.py` | Automatic checks and the numbers-only summary sent to the AI critic |
| `comparison.py` | Multi-ticker test and two-strategy comparison |
| `report.py` | One-page HTML summary and trades CSV |
| `examples.py` | The six presets |
| `tests/` | 49 pytest tests on tiny hand-made price series, plus click-through tests with fake AI |
| `PROMPT_LOG.md` | How the app was built with AI: key prompts, system prompts, problems and fixes |

### Safety and limits
- The API key is read from Streamlit secrets and is never committed, printed or logged.
- **Usage guard:** each browser session can make at most 30 AI requests. Rate-limit and quota errors show a clear
  message instead of freezing.
- Uses `gemini-3.5-flash-lite` (free tier: about 500 requests a day). The model is set in one place: `MODEL` in `ai.py`.

## Run it on your computer

You need Python 3.11+ and a free Gemini API key from [Google AI Studio](https://aistudio.google.com/apikey).

```bash
git clone https://github.com/rs9260/ai-backtester.git
cd ai-backtester
python -m venv .venv
```

Then install and run. On Windows:
```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m streamlit run app.py
```
On Mac/Linux:
```bash
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m streamlit run app.py
```

Before the first run, create `.streamlit/secrets.toml` (it is git-ignored) containing:
```toml
GEMINI_API_KEY = "your-key-here"
```

Run the tests with `python -m pytest` (using the same `.venv` Python). They use fake AI and fake prices, so they
need no key and no internet.

## Deploy (Streamlit Community Cloud)
1. Push this repository to GitHub.
2. Go to [share.streamlit.io](https://share.streamlit.io), sign in with GitHub, click **Create app**, and pick
   this repository, branch `main` and file `app.py`.
3. Under **Advanced settings → Secrets**, paste `GEMINI_API_KEY = "your-key-here"`.
4. Click **Deploy**.

## Disclaimer
Backtests describe the past, not the future. A rule that looks great on historical data can fail with real money,
especially if it was tuned to fit that data (overfitting). This project is for learning only and is **not
investment advice**.
