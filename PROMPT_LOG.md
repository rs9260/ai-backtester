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
