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

---

## Phase 3: AI critic, improver, conversational tweaks

### Key prompts I gave the AI (summarized)
- "Start Phase 3": after each run, send metrics and the strategy JSON (no raw prices) to Gemini for an honest verdict with flagged issues. Get 2–3 suggested modifications, each with an **Apply** button that updates the strategy and reruns. Add a chat box for tweaks like "change RSI to 25", with the conversation kept in `st.session_state`.

### What the AI built
- **`review.py`: automatic checks ("flags") calculated in plain Python, not by the AI.** These are too few trades (<30), lost to buy-and-hold, lost to SPY, big drawdown (worse than -25%), short test window (<5 years), sensitivity to costs, and overfitting risk. There are also positive checks (beat the benchmarks, smaller drawdown, holds up with higher costs). The hard facts can't be made up or softened by the AI; it writes its verdict *around* them.
- **Cost stress test:** every run is repeated with much higher slippage (0.25% per trade, or 4× your setting). If the yearly return drops more than 1 percentage point, or the strategy stops beating buy-and-hold, it's flagged as cost-sensitive.
- **Overfitting check:** the app counts the strategy's adjustable numbers (indicator periods, thresholds, stop and take-profit levels) and flags 6 or more, or 4 or more with fewer than 30 trades.
- **Critic + improver in one Gemini call (`critique_backtest`)**, to save AI quota. It returns a rating (promising/mixed/weak), a 2–4 sentence verdict, extra observations, and 2–3 suggestions. Each suggestion is a **complete, validated strategy**, so Apply can run it directly. Our code forces the suggestions onto the same ticker and dates so the comparison stays fair.
- **"What changes" in each suggestion** is calculated by our code by comparing the two strategies' plain-English descriptions. It isn't the AI's own description of its change.
- **Chat tweaks (`tweak_strategy`)** edit the current strategy JSON and rerun it. Questions ("why did it lose?") get an answer instead of a change. Unsupported requests ("make it short the stock") are declined with an alternative. The conversation lives in `st.session_state["chat"]`.
- **`tests/test_review.py`** (5 tests) for the flags, and **`tests/test_app.py`**, which clicks through the *whole app* with Streamlit's test runner: interpret → preview → run → review → Apply → chat. Gemini and Yahoo are replaced by fakes, so it uses no quota or internet. It also checks that the critic receives metrics and flags but never raw prices. There are **30 tests** in total.

### Real results from the critic
On the golden cross (QQQ, 2010–2026) the critic rated it **🔴 Weak**: "returning 686% compared to 1496% for buy-and-hold… only 9 trades… too small to draw reliable conclusions". It also noted the smaller drawdown as a real benefit. Its suggestions were backtested right away: removing the 8% stop improved the return to 830%, while a faster 20/50 crossover gave more trades (38–41) but a lower return. That's exactly the kind of honest trade-off the critic is meant to surface.

### System prompts in `ai.py` (current versions)
The engine description is shared by all three prompts, so the AI always has the same picture of what the engine can do.

**Shared engine description (`ENGINE_CAPABILITIES`)**
```text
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
  not wanted.
- position_size_pct: percent of the portfolio per trade, default 100.
- NOT supported: short selling, options, leverage, intraday timing, fundamentals (P/E,
  earnings), news/sentiment, several tickers at once, trailing stops, time-based exits
  ("sell after 10 days").
```

**Interpreter (`INTERPRET_SYSTEM_PROMPT`)**: same rules as Phase 2. The engine section now comes from the shared block above.

**Critic + improver (`CRITIC_SYSTEM_PROMPT`)**
```text
You are a skeptical, honest reviewer of trading-strategy backtests for a finance student's app.
You receive: the strategy (JSON), its metrics, the same metrics for buying and holding the
ticker and for buying and holding SPY (S&P 500), a cost stress test, and automatic checks
("flags") computed by the app. You never see raw prices. Returns are decimals (0.25 = 25%).

WRITE
- rating: "promising" ONLY if it beat buy-and-hold of the ticker on risk-adjusted terms
  (higher Sharpe) with at least 30 trades and no serious warning flags. "weak" if it lost to
  buy-and-hold on both total return and Sharpe, or has serious warnings (e.g. fewer than 10
  trades, cost-sensitive edge). Otherwise "mixed".
- verdict: 2-4 plain-English sentences for a beginner. Lead with the most important fact
  (usually: did it beat simply buying and holding, after costs, and at what risk). Be calm and
  honest, never hype. Making money is not the same as beating buy-and-hold. A smaller drawdown
  or less time in the market can be a real benefit; say so when true.
- issues: up to 4 short extra observations NOT already covered by the flags (e.g. win rate
  versus average win/loss size, time in market, what the rules do in strong uptrends).
  Use an empty list if there is nothing useful to add.
- suggestions: 2 or 3 meaningfully different ideas worth testing next, each addressing a
  weakness you found (e.g. add a trend filter, add or widen a stop-loss, loosen thresholds to
  get more trades, simplify to reduce overfitting). Each has a short title (max 8 words), a
  1-2 sentence rationale tied to the results, and the COMPLETE modified strategy JSON: keep the
  same ticker and dates, change only what the suggestion says, update the name, and add one
  line to assumptions describing the change. No tiny curve-fitting tweaks (e.g. RSI 30 -> 29).

RULES
- Use only the numbers you are given; never invent statistics.
- Round numbers the way a person would: percentages to whole numbers or one decimal
  (686%, 12.9%), Sharpe ratios to two decimals (0.79).
- Never promise or predict future returns.

[shared engine description above]
```

**Chat tweaks (`TWEAK_SYSTEM_PROMPT`)**
```text
You edit an existing trading strategy (JSON) based on the user's chat message.
You never write code. You only return JSON matching the schema.

- If the message asks for a change the engine supports: set understood=true and return the
  COMPLETE updated strategy. Change only what was asked; keep everything else identical
  (indicator ids, ticker, dates, other rules) unless the change requires otherwise. Update
  the name if the strategy's idea changed. Keep relevant assumptions and add any new
  assumption you had to make. message = one short sentence confirming the change in plain
  English, e.g. "Changed the RSI buy level from 30 to 25."
- If the change isn't supported, or the message is a question rather than a change: set
  understood=false, leave strategy empty, and answer briefly and helpfully in message
  (suggest a supported alternative when possible). You may use the latest results if given.

[shared engine description above]
```

### Problems and fixes
- **Verdict numbers were too precise** ("685.95%", "Sharpe 0.7867"). We added a rounding rule to the critic prompt, and the next verdict said "686%… 0.79 vs 0.89".
- **The app looked frozen for 40+ seconds.** Investigation showed that Gemini itself answered a tiny request in 1.5 s, but our calls took ~38 s. The real cause was **rate-limit errors (429)**: Google's SDK quietly waits and retries them in the background. The fixes:
  - a **60-second time limit** on every AI call;
  - **only one quick SDK retry** (max 5 s), then our own friendly message;
  - **"thinking" turned off** for translating and chat edits (1.9 s instead of ~37 s, still valid JSON). The critic uses a *low* thinking level (~15 s).
- **The free tier allows only 20 requests per day for this model.** We discovered this from the error details while testing. The old message ("try again in a minute") was wrong for a daily limit, so the app now reads the error and says *"You've used today's free Gemini quota for this model. It resets in about 3h 46m."*
- **Old results were shown while the critic was thinking:** the new numbers and charts now appear immediately, and the AI review fills in its own section afterwards.
- **Testing without burning quota:** after the daily quota ran out, the AI wrote `tests/test_app.py` to verify the Apply and chat flows with fake AI replies instead of real calls.

### Model switch (between Phase 3 and Phase 4)
- **Prompt (summary):** "Check limits, then decide." The AI read the AI Studio rate-limit page: Gemini 3.6 Flash (alias `gemini-3.5-flash`) allows only **20 requests/day** on the free tier; **Gemini 3.5 Flash Lite allows 500/day and 15/minute**. "Yes, switch."
- **Change:** `MODEL = "gemini-3.5-flash-lite"` in ai.py.
- **Problem:** every request failed with error 400. A small probe showed Flash Lite rejects `thinking_budget=0`; it accepts thinking *levels*. **Fix:** use `thinking_level="MINIMAL"` for translating/chat and `"LOW"` for the critic.
- **Quality re-check (live):** golden cross, Apple RSI "last 10 years", MACD + 200-EMA, Bollinger, and "short TSLA" (politely declined) all came back right on the first try in 1–5 s. The critic gave an honest "mixed" verdict with rounded numbers in ~11 s; its suggestions backtested fine. Chat: "change the stop-loss to 5%" worked; "why did it underperform?" got a sensible answer.
- **Note:** firing ~11 calls inside one minute hit the 15-per-minute limit; the app showed the "busy, try again in a minute" message as designed.

## Phase 4: Multi-ticker test + two-strategy compare

### Key prompts (summarized)
- "Start Phase 4." The AI planned it from the brief: three tabs **Backtest | Multi-ticker | Compare**. The multi-ticker test uses SPY, QQQ, AAPL, MSFT, NVDA, JPM, XOM and KO by default, compares each ticker with buy-and-hold of that same ticker, and counts how many it beats.

### What was built
- **`comparison.py`**: new module, pure Python with no Streamlit or AI.
  - `parse_tickers` cleans the user's list (removes duplicates, skips junk, max 15).
  - `run_on_ticker` / `run_multi` run the same rules on each ticker with the sidebar's dates and costs. One bad ticker is skipped with a note instead of stopping the whole run.
  - `multi_summary` and `multi_verdict` give the counts (higher return, better Sharpe, smaller drawdown, made money) and a plain-English takeaway. These are **computed, not AI-written**.
  - `run_compare` runs strategy A and B on the **same ticker, dates and costs** so the comparison is fair. `better()` knows the direction of each metric: lower volatility is better, and a drawdown closer to 0 is better. `compare_verdict` writes the summary from the numbers.
- **Multi-ticker tab**: an editable ticker list with a Reset button, a progress bar, the headline "Beat buy-and-hold on X of N tickers", 4 count cards, a CAGR bar chart and a full per-ticker table.
- **Compare tab**: two slots. Each slot can interpret its own English description (1 AI call) or copy the Backtest-tab strategy. Results show a side-by-side table with a "Better" column, an equity chart for A, B and buy-and-hold, and a "What's different between the rules" list.
- **The AI is not used for the multi-ticker test or the comparison itself.** It's all the Python engine, so these tabs cost no quota.

### No new system prompts
The Compare tab reuses `INTERPRET_SYSTEM_PROMPT` from Phase 2 unchanged.

### Problems and fixes
- **"Median difference −597 percentage points of total return" was technically right but meaningless**, because returns since 2010 run into the thousands of percent (NVDA +36,452%). The fix was to use the **CAGR** (yearly growth rate) gap instead: "On a typical ticker the strategy grew 6.5 percentage points per year slower than buy-and-hold." The bar chart also uses CAGR for the same reason.
- **A test bug, not an app bug:** the Compare-tab test clicked "Use Backtest-tab strategy" before any strategy existed (the button is correctly disabled then). The test was fixed to interpret a strategy first.

### Real results (live data)
- Golden cross (50/200 SMA, 8% stop), 2010 to today: it **beat buy-and-hold on only 1 of 8 tickers (NVDA)**, but had a **smaller max drawdown on 7 of 8**. That's a clear picture of the trade-off: less risk, much less return.
- Compare on QQQ, golden cross (A) vs RSI 30/70 (B): A earned 675% vs 394%, and the headline measures split 2–2 (A won on return and Sharpe, B on drawdown and volatility). Neither beat holding QQQ (1,474%).

### Tests
38 tests pass. The new ones are `tests/test_comparison.py` (6 tests on tiny hand-made series: rising, falling and flat prices, plus a fake bad ticker) and two click-through tests in `tests/test_app.py` for the new tabs, using fake data and fake AI.


## Phase 5: Polish and launch

### Key prompts (summarized)
- "Start Phase 5." The AI worked through the brief's list: 6 presets, exports, a usage guard of about 30 AI calls,
  catching rate limits, instructions and empty states, a README with screenshots and an architecture diagram,
  and deployment to Streamlit Community Cloud.

### What was built
- **Six presets** (`examples.py`): SMA crossover, RSI mean reversion, MACD momentum (with a 200-day EMA filter),
  Bollinger bounce, 52-week-high breakout, and a **deliberately bad** strategy that chases every wiggle of a 3-day
  SMA. Presets are stored as validated JSON, so they load **instantly with no AI call**. The Compare tab has a
  preset picker in each slot too.
- **Exports** (`report.py`): a one-page HTML summary (rules, settings, metrics vs benchmarks, chart, automatic
  checks, AI verdict, disclaimer) that prints to PDF, and the trades as CSV. The Multi-ticker table can be
  downloaded as CSV too.
- **Usage guard** (`ai.py`): a maximum of 30 Gemini requests per browser session, counted at the single place every
  request goes through, including retries. The 31st is refused before it reaches Google, with a friendly message.
  The sidebar shows "AI requests this session: n / 30".
- **Public-facing quota message:** the daily-quota error now speaks to visitors ("the app has used up today's free
  Gemini quota… presets, backtests and the other tabs still work").
- **Polish:** a "How it works & what the numbers mean" guide, clearer empty states, and preset notes labelled
  "Notes" (not "Assumptions the AI made", because presets involve no AI).
- **README** with screenshots, a Mermaid architecture diagram, setup steps for Windows and Mac, and deployment steps.

### No new system prompts
The Phase 2 and 3 prompts are unchanged.

### Problems and fixes
- **SPY showed up twice:** when the ticker itself is SPY, the "Buy & hold SPY" benchmark repeated buy-and-hold (two
  identical lines in the chart and a duplicate column). It's now hidden in that case.
- **Wrong label on presets:** "Assumptions the AI made" appeared for presets, which never touch the AI. It now
  reads "Notes" for presets.
- **The usage counter lagged one step behind,** because the sidebar is drawn before the AI critic runs. Fix: the
  sidebar keeps an empty slot that is filled at the very end of each run.
- **Report costs:** the summary now shows the commission and slippage the run actually used, not the current
  sidebar values (they can differ if you change a setting after running).
- Two of the AI's own test mistakes (one test pasted into the middle of another, and a "10× more trades" threshold
  that was too strict for synthetic data) were caught by running the tests and then fixed.

### Real results (presets, 2010–2024)
All six presets **lost to buy-and-hold** in this strong bull market, which is an honest and useful lesson. The
deliberately bad one made **673 trades** and returned +30% vs +587% for holding SPY. The AI critic rated it 🔴 Weak
and named the overtrading and the cost sensitivity.

### Tests
49 tests pass (new: presets, exports, the usage guard, and preset and download click-throughs).

### Deployment
- The user deployed to Streamlit Community Cloud following the AI's step-by-step guide: sign in with GitHub,
  Create app for `rs9260/ai-backtester`, branch `main`, file `app.py`, newest Python, and `GEMINI_API_KEY` pasted
  into the app's Secrets (never into the chat or the repo).
- **Live URL: https://ai-backtester-rs.streamlit.app**
- Smoke test on the live site: the SMA crossover preset gave the same numbers as locally (+629.8%), the AI
  review worked (so the key in Secrets is correct), and the Multi-ticker test downloaded all 8 tickers from the
  cloud server.


## Phase 6: Video prep

### Key prompts (summarized)
- "Start Phase 6." The AI wrote a demo script of 10 minutes or less in the order the brief asks for (intro → live demo → how GenAI was
  used, with prompts and architecture → challenges → reflection), pulling the challenges from this log.

### What was made
- **`VIDEO_SCRIPT.md`**: a timed script (about 9½ minutes) with what to show and what to say for each part, a
  pre-recording checklist (wake the app, fresh session, tabs to open, zoom), and a backup plan (rate limits,
  AI wording that differs, running long). Personal parts are marked ✏️.
- **The demo sentence was tested with real Gemini calls before it went in the script:** "Buy Microsoft when the
  14-day RSI drops below 35 while the price is above its 200-day moving average…". Gemini mapped "Microsoft" to MSFT
  by itself and listed that as an assumption. The backtest gave +37% vs +1,911% for buy-and-hold, and the critic
  rated it 🔴 Weak. Its suggestion ("loosen the RSI entry") improved it to +179% with 40 trades, still far behind
  holding. That makes it a good on-camera moment about not over-tweaking.
- The chat guardrail used in the demo ("make it short the stock instead") was also checked live. It's declined
  with "Short selling is not supported by this engine".

### No new system prompts
The Phase 2 and 3 prompts are unchanged.
