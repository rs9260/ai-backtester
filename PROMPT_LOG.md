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
- **Secrets file encoding:** Windows PowerShell's default way of writing files adds an invisible "BOM" character that can break TOML parsing. The AI rewrote `secrets.toml` as plain UTF-8 to avoid this.
