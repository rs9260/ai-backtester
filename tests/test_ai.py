"""Tests for ai.py's validation + retry logic, using fake Gemini replies (no API calls)."""

import datetime as dt
import json

import pytest

import ai

GOOD = {
    "understood": True,
    "message": "",
    "strategy": {
        "name": "RSI dip", "ticker": "aapl", "start_date": "2015-01-01", "end_date": "2030-01-01",
        "indicators": [{"id": "rsi14", "type": "RSI", "period": 14}],
        "entry_rules": {"logic": "AND", "conditions": [{"left": "rsi14", "operator": "<", "right": 30}]},
        "exit_rules": {"logic": "AND", "conditions": [{"left": "rsi14", "operator": ">", "right": 70}]},
        "assumptions": ["Used a 14-day RSI."],
    },
}
# Refers to an indicator that doesn't exist -> must fail validation.
BAD = json.loads(json.dumps(GOOD))
BAD["strategy"]["entry_rules"]["conditions"][0]["right"] = "sma200"

TODAY = dt.date(2026, 12, 14)


def fake_generate(replies, calls):
    def _fake(contents, system_prompt, schema, *args, **kwargs):
        calls.append(contents)
        return json.dumps(replies[len(calls) - 1])
    return _fake


def interpret(monkeypatch, replies):
    calls = []
    monkeypatch.setattr(ai, "_generate", fake_generate(replies, calls))
    return ai.interpret_strategy("buy apple on rsi dips", "QQQ", dt.date(2010, 1, 1), TODAY, TODAY), calls


def test_valid_first_answer(monkeypatch):
    out, calls = interpret(monkeypatch, [GOOD])
    assert out.attempts == 1 and len(calls) == 1
    s = out.result.strategy
    assert s.ticker == "AAPL"
    assert s.end_date == TODAY  # 2030 was clamped to today...
    assert "adjusted" in s.assumptions[-1]  # ...and the user is told


def test_invalid_answer_gets_one_retry_with_the_error(monkeypatch):
    out, calls = interpret(monkeypatch, [BAD, GOOD])
    assert out.attempts == 2
    retry_message = calls[1][-1]["parts"][0]["text"]
    assert "sma200" in retry_message  # the validation error was fed back to the model


def test_two_invalid_answers_give_friendly_error(monkeypatch):
    with pytest.raises(ai.AIError, match="couldn't turn that into a valid strategy"):
        interpret(monkeypatch, [BAD, BAD])


def test_not_json_counts_as_invalid(monkeypatch):
    calls = []

    def _fake(contents, system_prompt, schema, *args, **kwargs):
        calls.append(contents)
        return "Sure! Here is your strategy..." if len(calls) == 1 else json.dumps(GOOD)

    monkeypatch.setattr(ai, "_generate", _fake)
    out = ai.interpret_strategy("x", "QQQ", dt.date(2010, 1, 1), TODAY, TODAY)
    assert out.attempts == 2


def test_not_a_strategy(monkeypatch):
    out, _ = interpret(monkeypatch, [{"understood": False, "message": "Please describe buy and sell rules."}])
    assert not out.result.understood and out.result.strategy is None


def test_rate_limit_messages():
    daily = ("429 RESOURCE_EXHAUSTED. Generate content requests per day limit exceeded on Free Tier. "
             "Please retry in 3h47m52.46s.")
    assert "today's free Gemini quota" in ai._rate_limit_message(daily)
    assert "3h 47m" in ai._rate_limit_message(daily)
    assert "try again in a minute" in ai._rate_limit_message("429 too many requests per minute")


def test_usage_guard_stops_after_session_limit(monkeypatch):
    """The 31st Gemini request in a session is refused before it reaches Google."""
    sent = []

    class FakeModels:
        def generate_content(self, **kwargs):
            sent.append(kwargs)
            return type("R", (), {"text": "{}"})()

    store = {}
    monkeypatch.setattr(ai, "_usage_store", lambda: store)
    monkeypatch.setattr(ai, "_get_client", lambda: type("C", (), {"models": FakeModels()})())
    for _ in range(ai.MAX_AI_CALLS_PER_SESSION):
        ai._generate(["hi"], "system", {})
    assert ai.ai_calls_used() == ai.MAX_AI_CALLS_PER_SESSION
    with pytest.raises(ai.AIError, match="limit of 30 AI requests"):
        ai._generate(["hi"], "system", {})
    assert len(sent) == ai.MAX_AI_CALLS_PER_SESSION  # the refused call never went out


def test_empty_text_is_rejected_without_calling_ai(monkeypatch):
    monkeypatch.setattr(ai, "_generate", lambda *a, **k: pytest.fail("should not call the AI"))
    with pytest.raises(ai.AIError):
        ai.interpret_strategy("   ", "QQQ", dt.date(2010, 1, 1), TODAY, TODAY)
