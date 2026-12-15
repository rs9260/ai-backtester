# Prompt Log: AI Strategy Backtester

Evidence of how generative AI (Claude Code) was used to build this project, for BYU IS 111.

---

## Phase 0: Setup

### Key prompts I gave the AI (summarized)
- Gave Claude Code a full project brief: a Streamlit web app that turns plain-English trading strategies into validated JSON rules (via Gemini), runs a deterministic Python backtest, and uses Gemini to critique the results. I asked it to work in phases, explain things in plain language, and stop after each phase for my OK.
- Confirmed I'm on Windows and asked for the project to live in a new `ai-backtester` folder on my Desktop.

### What the AI did
- Checked what was already installed: Python 3.15 and git were present, VS Code was not.
- Created the project folder, a `.gitignore` (with `.streamlit/secrets.toml` excluded **before** the first commit), a `.venv` virtual environment, and `requirements.txt`.
- Installed Streamlit, yfinance, pandas, numpy, Plotly, pydantic, google-genai and pytest, then pinned the exact working versions in `requirements.txt` so the deployed app matches my machine.
- Wrote a "hello world" `app.py` that also checks whether the Gemini key is set up, without ever displaying the key.

### System prompts in `ai.py`
- None yet (no AI calls until Phase 2).

### Problems and fixes
- **Brand-new Python version (3.15):** there was a risk that libraries wouldn't install yet on such a new Python. We tested before committing to it, and everything installed, so no downgrade was needed.
- **Secrets file encoding:** Windows PowerShell's default way of writing files adds an invisible "BOM" character that can break TOML parsing. The AI rewrote `secrets.toml` as plain UTF-8 to avoid this. Later the BOM came back after the file was saved in an editor, and the app crashed with "Invalid statement (at line 1, column 1)". The AI found the 3 hidden bytes (`EF BB BF`) without ever printing the key, and removed them.
- **"Running scripts is disabled":** Windows blocked the virtual environment's `Activate.ps1` script. Instead of changing a Windows security setting, we run the project's own Python directly: `.\.venv\Scripts\python.exe -m streamlit run app.py`.
- **Testing:** I asked the AI to test the app for me. It started the app and checked the page in a built-in browser.
- **Verifying the API key:** my key didn't start with the usual `AIza` prefix, so the AI made one free "list models" call to Gemini to prove it worked (12 Flash models available, including `gemini-3.5-flash`). The key was never printed. The page then showed the green "key found" check.

---

## Phase 1: Engine + core screen (no AI yet)

### Key prompts I gave the AI (summarized)
- "Start Phase 1": build the backtest engine and results screen from the brief. That covers the sidebar (ticker, dates, commission, slippage), a hard-coded SMA crossover, metric cards, an equity curve against buy-and-hold and SPY, a price chart with buy/sell markers, a trades table, cached downloads, and friendly errors for bad tickers.

### What the AI built
- **`schema.py`**: the strategy "contract" as pydantic models. This is the only data shape the AI will be allowed to produce from Phase 2 on. It checks things like "every rule refers to an indicator that exists" and "start date is before end date". It also includes a plain-English describer that writes the summary straight from the JSON with no AI involved, so what the user reads is exactly what runs.
- **`engine.py`**: the indicators (SMA, EMA, Wilder RSI, MACD, Bollinger, price, volume, N-day highest/lowest), the rule evaluator (`>`, `<`, `>=`, `<=`, `crosses_above`, `crosses_below`, AND/OR), a day-by-day trade simulator, the buy-and-hold benchmark, and the metrics.
- **`data.py`**: Yahoo Finance download, adjusted for splits and dividends, cached for 6 hours, with friendly `DataError` messages.
- **`examples.py`**: the SMA 50/200 crossover written as JSON, the same format Gemini will produce later.
- **`app.py`**: sidebar, strategy summary with a raw-JSON view, 8 metric cards, a benchmark comparison table, an equity chart, a price chart with markers, and a trades table.
- **`tests/test_engine.py`**: 17 tests on tiny hand-made price series where the right answer can be worked out by hand.

### Design decisions (refining the starting schema)
- **Flat indicator fields instead of a free-form `params` dict:** `period`, `fast`, `slow`, `signal`, `std_dev`, `source`, `output`. Each field has a type and limits, so pydantic (and, later, Gemini's structured-output mode) can reject nonsense like a negative period.
- **MACD and Bollinger produce one line each, chosen with `output`** (e.g. MACD `signal` line, Bollinger `lower` band). Every indicator id then means exactly one series, which keeps rules simple.
- **Added `HIGHEST` / `LOWEST`** for the "breakout to 52-week high" preset in Phase 5. They look at the *previous* N days, excluding today. Otherwise "close > highest close" could never be true, because today's close is part of today's high.

### Correctness rules built into the engine
- **No look-ahead bias:** signals use the day's close, and orders fill at the next day's open. A test checks this: the signal fires when the close is 12, and the test makes sure the buy happens at the next open of 13, not at 12.
- **A signal on the last day is ignored**, because there's no next open to trade at.
- **Stop-loss is checked against the day's low.** If the price gaps below the stop overnight, the sale happens at the (worse) open, not the stop price. Both cases are tested.
- **If a stop-loss and a take-profit could both trigger on the same day**, the engine assumes the stop came first. Daily data can't show the order, so it takes the conservative choice.
- **Indicator warm-up:** extra history is downloaded before the start date, so a 200-day average is ready on day one instead of wasting the first ~10 months.
- **Slippage is applied to every fill**, and to the buy-and-hold benchmarks too, so the comparison is fair.

### System prompts in `ai.py`
- None yet (AI calls start in Phase 2).

### Problems and fixes
- **Garbled emoji:** a quick text replacement run through Windows PowerShell 5.1 read `app.py` with the wrong encoding, and the emoji turned into "ðŸ“ˆ". The AI spotted it while testing in the browser, reversed the double-encoding, and switched to safer editing tools.
- **Cut-off metric cards:** in a narrow window the long labels ("-798.5 pp vs buy & hold") were cut off. The AI shortened them and added a one-line legend above the cards.
- **Testing done by the AI in the browser:** QQQ 2010–today (9 trades), a fake ticker `ZZZZQX` (friendly "no price data found" message), and SNOW, which only started trading in 2020 (the app explains that the test starts at the first available date, and the SPY benchmark lines up with it).

---

## Phase 2: English → rules + preview

### Key prompts I gave the AI (summarized)
- "Start Phase 2": add a text box and an **Interpret** button that sends my plain-English strategy to Gemini, get back JSON that passes validation, show a "Here's what I understood" preview with the assumptions and the raw JSON, and only offer **Run backtest** after the preview.

### What the AI built
- **`ai.py`**: every Gemini call lives here (model `gemini-3.5-flash`, set in one `MODEL` constant). It uses Gemini's JSON mode with `response_json_schema`, generated straight from the pydantic models, so the model is constrained to the exact schema. Every reply is then validated again by pydantic, because some rules (like "every rule must refer to an indicator that exists") can't be expressed in a JSON schema.
- **One automatic retry:** if the reply fails validation (or isn't JSON at all), the exact validation error is sent back to Gemini along with its previous answer, and it gets one chance to fix it. A second failure shows a friendly message with a simpler example to try.
- **`InterpretResult` envelope** in `schema.py`: Gemini answers either `understood=true` with a strategy, or `understood=false` with a short message asking for clarification. That way it can say "I can't build that" instead of inventing a strategy.
- **Preview card in `app.py`**: a plain-English summary built from the JSON by our own code, not written by the AI, so it always matches what will run. It lists the AI's assumptions, has an expandable JSON view, and has the Run backtest button. The AI's ticker and dates are copied into the sidebar so there's one place to see and change them.
- **Example buttons** fill the text box with sample strategies (no AI call until you click Interpret).
- **Friendly errors:** rate limit ("The AI is busy right now… try again in a minute"), bad API key, model not found, Gemini outages and network problems. The API key is never printed or logged.
- **Volume averages:** indicators can now use `source: "volume"`, so "volume above its 20-day average" can be expressed.
- **`tests/test_ai.py`**: 6 tests with fake Gemini replies, so they're free and repeatable. They cover a valid first answer, the retry with the error fed back, two bad answers ending in a friendly error, non-JSON replies, "not a strategy" replies, and empty input. There are 23 tests in total now.

### Testing the real model
I had the AI run 6 descriptions through the real Gemini API. All 6 came back valid on the first attempt:
| Input | Result |
|---|---|
| Golden cross on QQQ with 8% stop | Two SMAs, crosses_above / crosses_below, stop_loss_pct 8 |
| "Buy Apple when RSI drops below 30… last 10 years" | AAPL, 14-day RSI, dates 2016-12-14 to 2026-12-14 |
| MACD crosses its signal line on SPY | Correctly used **two** MACD indicators (macd line + signal line) |
| Bollinger lower band entry, middle band exit, 5% take-profit | Price, lower band, middle band, take_profit_pct 5 |
| "Short TSLA… sell after 10 days" | `understood=false`: explained that shorting and time-based exits aren't supported and suggested a long-only version |
| "what's the weather like?" | `understood=false`: politely asked for a trading strategy |

### System prompt: interpreter (current version, from `ai.py`)
```text
You translate a user's plain-English trading strategy into JSON for a backtesting engine.
You never write code. You only fill in the JSON schema you are given.

WHAT THE ENGINE CAN DO
- One ticker, daily bars, long only (buy, then sell; no short selling).
- Signals are checked on each day's close; trades happen at the next day's open.
- Indicators (each gets a short unique id, like "sma50" or "rsi14", that rules refer to):
  * SMA, EMA: need `period`. `source` can be close (default), open, high, low or volume.
  * RSI: `period` (default 14). Values run 0-100.
  * MACD: fast/slow/signal (defaults 12/26/9) and `output` = macd | signal | histogram.
    One indicator is ONE line, so "MACD crosses above its signal line" needs TWO MACD
    indicators (one with output macd, one with output signal).
  * BOLLINGER: `period` (default 20), `std_dev` (default 2), `output` = upper | middle | lower.
    One band per indicator.
  * PRICE: the raw daily price (`source` close by default). Needed whenever a rule talks
    about "the price" or "the close".
  * VOLUME: daily volume.
  * HIGHEST / LOWEST: the highest/lowest `source` value over the PREVIOUS `period` days
    (today excluded). "New 52-week high" = PRICE close > HIGHEST(close, 252).
- entry_rules (when to buy) and exit_rules (when to sell): a list of conditions joined by one
  logic word, AND or OR. A condition is {left: indicator id, operator, right: indicator id OR
  a plain number}. Operators: > < >= <= crosses_above crosses_below.
- stop_loss_pct / take_profit_pct: percent from the entry price ("8% stop" -> 8). Use null if
  the user didn't ask for one.
- position_size_pct: percent of the portfolio per trade, default 100.

HOW TO TRANSLATE
- "Golden cross" = 50-day SMA crosses above the 200-day SMA; "death cross" = crosses below.
- Use crosses_above / crosses_below for events ("crosses", "breaks above", "goes above").
  Use > < >= <= for states ("is above", "while", "stays below").
- Time: 1 week = 5 trading days, 1 month = 21, 1 year = 252.
- If the user gives an entry but no exit, add a sensible opposite exit (e.g. the reverse cross,
  or RSI back above 50) and say so in assumptions.
- Ticker: use the one the user names, as an uppercase symbol. Map well-known names
  ("Apple" -> AAPL, "the S&P 500" -> SPY, "the Nasdaq 100" -> QQQ, "Bitcoin" -> BTC-USD).
  If none is named, use the default ticker given in the message.
- Dates: use the dates the user gives, resolving relative phrases ("last 10 years") from
  today's date. Otherwise use the default dates given in the message. Never after today.
- name: a short descriptive title, at most 6 words.
- assumptions: list EVERY choice the user did not state (defaults, ticker or date choices,
  indicator settings, added exits, approximations), in plain English for a beginner.

WHEN SOMETHING CAN'T BE EXPRESSED
- Unsupported: short selling, options, leverage, intraday timing, fundamentals (P/E,
  earnings), news/sentiment, several tickers at once, trailing stops, time-based exits
  ("sell after 10 days"). If a reasonable approximation exists, use it and explain it in
  assumptions; otherwise leave that part out and say so in assumptions.
- If the text is not a trading strategy, or nothing meaningful can be built from it, set
  understood=false and write a short friendly message saying what you need, with an example.
  Never invent a strategy the user didn't describe.
```

### Retry prompt (sent only when validation fails)
```text
Your previous answer was rejected by the validator with this error:

{error}

Return a corrected JSON object that fixes the problem and follows the schema exactly.
```

### Problems and fixes
- **Free-form AI output can't be trusted:** we use two layers of protection. Gemini's schema-constrained JSON mode is layer 1, and pydantic validation with one retry is layer 2. Cross-field rules (unknown indicator ids, start date after end date) only layer 2 can catch.
- **Unsupported requests:** without the `understood=false` option, the model would have to make up *something* for requests like "short TSLA". The envelope lets it decline honestly.
- **Dates in the future:** the AI's dates are clamped to 1990–today, and a note is added to the assumptions so the user knows.
- **Sidebar vs. AI ticker:** Streamlit won't let you change a widget's value after it has been drawn. The fix stores the AI's ticker and dates as "pending", reruns the page, and fills the sidebar before it is drawn.
