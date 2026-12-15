"""All Gemini (LLM) calls live here, behind simple functions.

Design rule: the model never writes or runs code. It only returns JSON that
must validate against a pydantic schema in schema.py. Invalid output gets
ONE automatic retry with the validation error fed back; then we give up with
a friendly message.

Public functions:
    interpret_strategy()  plain English -> Strategy        (Phase 2)
    critique_backtest()   results -> verdict + suggestions (Phase 3)
    tweak_strategy()      chat message -> edited Strategy  (Phase 3)

To switch AI providers later, only this file needs to change.
"""

from __future__ import annotations

import datetime as dt
import json
import math
import re
from dataclasses import dataclass
from typing import Callable, TypeVar

import streamlit as st
from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from pydantic import BaseModel, ValidationError

from schema import Critique, InterpretResult, Strategy, TweakResult

# Change the model here. Flash Lite: free tier allows 500 requests/day (Flash only 20).
MODEL = "gemini-3.5-flash-lite"
MAX_STRATEGY_TEXT = 1500     # characters
MAX_CHAT_TEXT = 500
REQUEST_TIMEOUT_SECONDS = 60  # give up on a single Gemini call after this long
EARLIEST_DATE = dt.date(1990, 1, 1)
MAX_AI_CALLS_PER_SESSION = 30  # usage guard: protects the shared free quota on the public app
USAGE_LIMIT_MESSAGE = (
    f"You've reached this session's limit of {MAX_AI_CALLS_PER_SESSION} AI requests. This keeps the free "
    "AI quota available for everyone. Everything else still works: presets, backtests, the Multi-ticker "
    "and Compare tabs. Reload the page later to start a new session."
)

T = TypeVar("T", bound=BaseModel)


class AIError(Exception):
    """A friendly, user-facing problem talking to the AI."""


# ---------------------------------------------------------------------------
# Prompts
# ---------------------------------------------------------------------------

# Shared description of what the engine can express (used by every prompt that writes strategies).
ENGINE_CAPABILITIES = """\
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
  ("sell after 10 days")."""

INTERPRET_SYSTEM_PROMPT = f"""\
You translate a user's plain-English trading strategy into JSON for a backtesting engine.
You never write code. You only fill in the JSON schema you are given.

{ENGINE_CAPABILITIES}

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
- If part of the request is unsupported and a reasonable approximation exists, use it and
  explain it in assumptions; otherwise leave that part out and say so in assumptions.
- If the text is not a trading strategy, or nothing meaningful can be built from it, set
  understood=false and write a short friendly message saying what you need, with an example.
  Never invent a strategy the user didn't describe.
"""

CRITIC_SYSTEM_PROMPT = f"""\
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

{ENGINE_CAPABILITIES}
"""

TWEAK_SYSTEM_PROMPT = f"""\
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

{ENGINE_CAPABILITIES}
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
    # The SDK normally retries rate-limit errors quietly with long waits, which makes the app
    # look frozen. Allow ONE quick retry, then show our friendly "AI is busy" message instead.
    return genai.Client(api_key=api_key, http_options=types.HttpOptions(
        timeout=REQUEST_TIMEOUT_SECONDS * 1000,
        retry_options=types.HttpRetryOptions(attempts=2, initial_delay=2.0, max_delay=5.0),
    ))


def _get_client() -> genai.Client:
    try:
        key = st.secrets["GEMINI_API_KEY"]
    except Exception:
        key = ""
    if not key or key == "paste-your-key-here":
        raise AIError("No Gemini API key found. Add GEMINI_API_KEY to .streamlit/secrets.toml.")
    return _client(key)


_fallback_usage: dict = {}  # used when there is no Streamlit session (plain scripts)


def _usage_store():
    try:
        st.session_state.get("ai_calls")  # raises outside a running Streamlit app in some versions
        return st.session_state
    except Exception:
        return _fallback_usage


def ai_calls_used() -> int:
    """How many Gemini requests this browser session has made (retries count too)."""
    return int(_usage_store().get("ai_calls", 0))


def _spend_ai_call() -> None:
    """Usage guard: count one request, or refuse once the session limit is reached."""
    store = _usage_store()
    used = int(store.get("ai_calls", 0))
    if used >= MAX_AI_CALLS_PER_SESSION:
        raise AIError(USAGE_LIMIT_MESSAGE)
    store["ai_calls"] = used + 1


def _generate(contents: list, system_prompt: str, schema: dict, temperature: float = 0.1,
              think: bool = False) -> str:
    """One Gemini call in JSON mode. Returns the raw JSON text.

    think=False keeps Gemini's "thinking" step to a minimum: translating a strategy doesn't
    need it, and it answers much faster. The critic uses a little thinking (think=True).
    (Flash Lite rejects thinking_budget=0, so we use thinking levels instead.)
    """
    _spend_ai_call()
    config = types.GenerateContentConfig(
        system_instruction=system_prompt,
        response_mime_type="application/json",
        response_json_schema=schema,
        temperature=temperature,
        thinking_config=types.ThinkingConfig(thinking_level="LOW" if think else "MINIMAL"),
    )
    try:
        response = _get_client().models.generate_content(model=MODEL, contents=contents, config=config)
    except genai_errors.APIError as exc:
        code = getattr(exc, "code", None)
        if code == 429:
            raise AIError(_rate_limit_message(str(exc))) from exc
        if code in (401, 403):
            raise AIError("Gemini rejected the API key. Check GEMINI_API_KEY in your secrets.") from exc
        if code == 404:
            raise AIError(f"The Gemini model '{MODEL}' wasn't found. Update MODEL in ai.py.") from exc
        if code is not None and code >= 500:
            raise AIError("Gemini is having trouble right now. Please try again in a minute.") from exc
        raise AIError(f"The Gemini request failed (error {code}). Please try again.") from exc
    except AIError:
        raise
    except Exception as exc:  # timeouts, network problems etc.
        if "timeout" in type(exc).__name__.lower() or "timed out" in str(exc).lower():
            raise AIError(f"The AI took longer than {REQUEST_TIMEOUT_SECONDS} seconds to answer. "
                          "Please try again.") from exc
        raise AIError("Couldn't reach Gemini. Check your internet connection and try again.") from exc
    return response.text or ""


def _rate_limit_message(error_text: str) -> str:
    """Per-minute limits pass quickly; the free tier's per-DAY limit does not. Say which."""
    if "per day" in error_text.lower() or "PerDay" in error_text:
        wait = re.search(r"retry in (?:(\d+)h)?(?:(\d+)m)?", error_text)
        when = ""
        if wait and (wait.group(1) or wait.group(2)):
            hours, minutes = int(wait.group(1) or 0), int(wait.group(2) or 0)
            when = f" It resets in about {hours}h {minutes}m." if hours else f" It resets in about {minutes} minutes."
        return ("The app has used up today's free Gemini quota for this model." + when +
                " Presets, backtests and the Multi-ticker and Compare tabs still work without the AI. "
                "(Developer: switch MODEL in ai.py or enable billing in Google AI Studio for more.)")
    return "The AI is busy right now (rate limit reached). Please try again in a minute."


def _user_turn(text: str) -> dict:
    return {"role": "user", "parts": [{"text": text}]}


def _model_turn(text: str) -> dict:
    return {"role": "model", "parts": [{"text": text}]}


def _short_error(exc: ValidationError) -> str:
    """Compact, model-friendly description of what was wrong."""
    parts = []
    for err in exc.errors()[:8]:
        loc = ".".join(str(p) for p in err.get("loc", ())) or "(top level)"
        parts.append(f"- {loc}: {err.get('msg')}")
    return "\n".join(parts)


def _validated_call(prompt: str, system_prompt: str, model_cls: type[T], failure_hint: str,
                    temperature: float = 0.1, think: bool = False) -> tuple[T, int, str]:
    """Ask Gemini for JSON matching model_cls; one retry with the error fed back.

    Returns (parsed object, attempts used, raw JSON).
    """
    contents = [_user_turn(prompt)]
    schema = model_cls.model_json_schema()
    last_error = ""
    for attempt in (1, 2):
        raw = _generate(contents, system_prompt, schema, temperature, think)
        try:
            return model_cls.model_validate_json(raw), attempt, raw
        except ValidationError as exc:
            last_error = _short_error(exc)
            contents += [_model_turn(raw or "(empty)"), _user_turn(RETRY_PROMPT.format(error=last_error))]
    raise AIError(f"{failure_hint} (Technical detail: {last_error})")


def _clean_numbers(obj):
    """Round floats and turn NaN into None so the JSON we send is small and valid."""
    if isinstance(obj, float):
        return None if math.isnan(obj) or math.isinf(obj) else round(obj, 4)
    if isinstance(obj, dict):
        return {k: _clean_numbers(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_clean_numbers(v) for v in obj]
    return obj


def _clamp_dates(s: Strategy, today: dt.date) -> Strategy:
    """Keep dates inside what the app can test, and tell the user if we moved them."""
    start, end = max(s.start_date, EARLIEST_DATE), min(s.end_date, today)
    if (start, end) == (s.start_date, s.end_date) or start >= end:
        return s
    note = f"Dates were adjusted to {start:%b %d, %Y} to {end:%b %d, %Y} (the range this app can test)."
    return s.model_copy(update={"start_date": start, "end_date": end, "assumptions": [*s.assumptions, note]})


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
    result, attempts, raw = _validated_call(
        prompt, INTERPRET_SYSTEM_PROMPT, InterpretResult,
        "Sorry, the AI couldn't turn that into a valid strategy (even after a retry). Try rephrasing it "
        "more simply, e.g. 'Buy SPY when RSI(14) drops below 30, sell when it rises above 70'.",
    )
    if result.strategy is not None:
        result.strategy = _clamp_dates(result.strategy, today)
    return Interpretation(result, attempts, raw)


def critique_backtest(strategy: Strategy, summary: dict) -> Critique:
    """Results summary (metrics, benchmarks, flags; never raw prices) -> verdict + suggestions."""
    payload = {"strategy": strategy.model_dump(mode="json"), **_clean_numbers(summary)}
    prompt = "Review this backtest:\n" + json.dumps(payload, indent=1, default=str)
    critique, _, _ = _validated_call(
        prompt, CRITIC_SYSTEM_PROMPT, Critique,
        "Sorry, the AI review came back in an unexpected format (even after a retry).",
        temperature=0.3, think=True,
    )
    # Suggestions must be tested on the same ticker and dates to be comparable.
    for s in critique.suggestions:
        s.strategy = s.strategy.model_copy(update={
            "ticker": strategy.ticker, "start_date": strategy.start_date, "end_date": strategy.end_date,
        })
    return critique


def tweak_strategy(strategy: Strategy, message: str, history: list[dict],
                   results_summary: dict | None = None, today: dt.date | None = None) -> TweakResult:
    """Chat message -> TweakResult with the complete edited strategy (or a reply)."""
    message = message.strip()
    if not message:
        raise AIError("Please type a change, e.g. 'add a 10% stop-loss'.")
    if len(message) > MAX_CHAT_TEXT:
        raise AIError(f"Please keep chat messages under {MAX_CHAT_TEXT} characters.")
    today = today or dt.date.today()

    recent = "\n".join(f"{m['role']}: {m['content']}" for m in history[-6:]) or "(none)"
    parts = [
        f"Today's date: {today.isoformat()}",
        "Current strategy JSON:\n" + strategy.model_dump_json(indent=1),
    ]
    if results_summary:
        parts.append("Latest backtest results:\n" + json.dumps(_clean_numbers(results_summary), default=str))
    parts += [f"Recent conversation:\n{recent}", f'User\'s new message:\n"""\n{message}\n"""']

    result, _, _ = _validated_call(
        "\n\n".join(parts), TWEAK_SYSTEM_PROMPT, TweakResult,
        "Sorry, the AI couldn't apply that change (even after a retry). Try saying it more simply.",
    )
    if result.strategy is not None:
        result.strategy = _clamp_dates(result.strategy, today)
    return result
