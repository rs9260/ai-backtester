"""All Gemini (LLM) calls live here, behind simple functions.

Design rule: the model never writes or runs code. It only returns JSON that
must validate against the pydantic schema in schema.py. Invalid output gets
ONE automatic retry with the validation error fed back; then we give up with
a friendly message.

To switch AI providers later, only this file needs to change.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

import streamlit as st
from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from pydantic import ValidationError

from schema import InterpretResult, Strategy

MODEL = "gemini-3.5-flash"  # change the model here
MAX_STRATEGY_TEXT = 1500     # characters
EARLIEST_DATE = dt.date(1990, 1, 1)


class AIError(Exception):
    """A friendly, user-facing problem talking to the AI."""


# ---------------------------------------------------------------------------
# Prompts
# ---------------------------------------------------------------------------

INTERPRET_SYSTEM_PROMPT = """\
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
"""

RETRY_PROMPT = """\
Your previous answer was rejected by the validator with this error:

{error}

Return a corrected JSON object that fixes the problem and follows the schema exactly."""


# ---------------------------------------------------------------------------
# Plumbing
# ---------------------------------------------------------------------------

@st.cache_resource(show_spinner=False)
def _client(api_key: str) -> genai.Client:
    return genai.Client(api_key=api_key)


def _get_client() -> genai.Client:
    try:
        key = st.secrets["GEMINI_API_KEY"]
    except Exception:
        key = ""
    if not key or key == "paste-your-key-here":
        raise AIError("No Gemini API key found. Add GEMINI_API_KEY to .streamlit/secrets.toml.")
    return _client(key)


def _generate(contents: list, system_prompt: str, schema: dict, temperature: float = 0.1) -> str:
    """One Gemini call in JSON mode. Returns the raw JSON text."""
    config = types.GenerateContentConfig(
        system_instruction=system_prompt,
        response_mime_type="application/json",
        response_json_schema=schema,
        temperature=temperature,
    )
    try:
        response = _get_client().models.generate_content(model=MODEL, contents=contents, config=config)
    except genai_errors.APIError as exc:
        code = getattr(exc, "code", None)
        if code == 429:
            raise AIError("The AI is busy right now (rate limit reached). Please try again in a minute.") from exc
        if code in (401, 403):
            raise AIError("Gemini rejected the API key. Check GEMINI_API_KEY in your secrets.") from exc
        if code == 404:
            raise AIError(f"The Gemini model '{MODEL}' wasn't found. Update MODEL in ai.py.") from exc
        if code is not None and code >= 500:
            raise AIError("Gemini is having trouble right now. Please try again in a minute.") from exc
        raise AIError(f"The Gemini request failed (error {code}). Please try again.") from exc
    except AIError:
        raise
    except Exception as exc:  # network problems etc.
        raise AIError("Couldn't reach Gemini. Check your internet connection and try again.") from exc
    return response.text or ""


def _user_turn(text: str) -> dict:
    return {"role": "user", "parts": [{"text": text}]}


def _model_turn(text: str) -> dict:
    return {"role": "model", "parts": [{"text": text}]}


# ---------------------------------------------------------------------------
# Public functions
# ---------------------------------------------------------------------------

@dataclass
class Interpretation:
    result: InterpretResult
    attempts: int       # 1 = valid first time, 2 = needed the retry
    raw_json: str       # the model's final raw output, for transparency


def interpret_strategy(text: str, default_ticker: str, default_start: dt.date,
                       default_end: dt.date, today: dt.date | None = None) -> Interpretation:
    """Plain English -> validated InterpretResult. Raises AIError on failure."""
    text = text.strip()
    if not text:
        raise AIError("Please describe a strategy first.")
    if len(text) > MAX_STRATEGY_TEXT:
        raise AIError(f"Please keep the description under {MAX_STRATEGY_TEXT} characters.")
    today = today or dt.date.today()

    prompt = (
        f"Today's date: {today.isoformat()}\n"
        f"Default ticker (if the user names none): {default_ticker}\n"
        f"Default dates (if the user gives none): {default_start.isoformat()} to {default_end.isoformat()}\n\n"
        f'User\'s strategy:\n"""\n{text}\n"""'
    )
    contents = [_user_turn(prompt)]
    schema = InterpretResult.model_json_schema()

    raw = ""
    last_error = ""
    for attempt in (1, 2):
        raw = _generate(contents, INTERPRET_SYSTEM_PROMPT, schema)
        try:
            result = InterpretResult.model_validate_json(raw)
            if result.strategy is not None:
                result.strategy = _clamp_dates(result.strategy, today)
            return Interpretation(result, attempt, raw)
        except ValidationError as exc:
            last_error = _short_error(exc)
            contents += [_model_turn(raw or "(empty)"), _user_turn(RETRY_PROMPT.format(error=last_error))]

    raise AIError(
        "Sorry, the AI couldn't turn that into a valid strategy (even after a retry). "
        "Try rephrasing it more simply, e.g. 'Buy SPY when RSI(14) drops below 30, sell when it rises above 70'. "
        f"(Technical detail: {last_error})"
    )


def _short_error(exc: ValidationError) -> str:
    """Compact, model-friendly description of what was wrong."""
    parts = []
    for err in exc.errors()[:8]:
        loc = ".".join(str(p) for p in err.get("loc", ())) or "(top level)"
        parts.append(f"- {loc}: {err.get('msg')}")
    return "\n".join(parts)


def _clamp_dates(s: Strategy, today: dt.date) -> Strategy:
    """Keep dates inside what the app can test, and tell the user if we moved them."""
    start, end = max(s.start_date, EARLIEST_DATE), min(s.end_date, today)
    if (start, end) == (s.start_date, s.end_date) or start >= end:
        return s
    note = f"Dates were adjusted to {start:%b %d, %Y} to {end:%b %d, %Y} (the range this app can test)."
    return s.model_copy(update={"start_date": start, "end_date": end, "assumptions": [*s.assumptions, note]})
