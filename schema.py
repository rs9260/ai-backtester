"""The strategy "contract": the only shape of data the AI is ever allowed to produce.

Gemini (from Phase 2) must output JSON that validates against `Strategy`.
The backtest engine only ever executes a validated `Strategy`; it never runs
anything the model writes.
"""

from __future__ import annotations

from datetime import date
from typing import Literal, Optional, Union

from pydantic import BaseModel, Field, field_validator, model_validator

IndicatorType = Literal[
    "SMA", "EMA", "RSI", "MACD", "BOLLINGER", "PRICE", "VOLUME", "HIGHEST", "LOWEST"
]
PriceField = Literal["open", "high", "low", "close", "volume"]
Operator = Literal[">", "<", ">=", "<=", "crosses_above", "crosses_below"]
OutputLine = Literal["macd", "signal", "histogram", "upper", "middle", "lower"]


class Indicator(BaseModel):
    """One time series the rules can refer to by its `id`."""

    id: str = Field(
        pattern=r"^[A-Za-z][A-Za-z0-9_]{0,31}$",
        description="Short unique name used in rules, e.g. 'sma50' or 'rsi14'.",
    )
    type: IndicatorType = Field(
        description=(
            "SMA/EMA = moving averages; RSI = relative strength index (0-100); "
            "MACD and BOLLINGER need `output` to pick a line; PRICE = raw price; "
            "VOLUME = shares traded; HIGHEST/LOWEST = highest/lowest value over the "
            "PREVIOUS `period` days (today excluded), used for breakouts."
        )
    )
    period: Optional[int] = Field(None, ge=1, le=500, description="Lookback in trading days.")
    source: PriceField = Field(
        "close",
        description="Which daily series the indicator uses. 'volume' allows e.g. a 20-day SMA of volume.",
    )
    fast: Optional[int] = Field(None, ge=1, le=200, description="MACD fast EMA length.")
    slow: Optional[int] = Field(None, ge=2, le=400, description="MACD slow EMA length.")
    signal: Optional[int] = Field(None, ge=1, le=100, description="MACD signal-line length.")
    std_dev: Optional[float] = Field(None, gt=0, le=5, description="Bollinger band width in std devs.")
    output: Optional[OutputLine] = Field(
        None,
        description="MACD: macd | signal | histogram. BOLLINGER: upper | middle | lower.",
    )

    @model_validator(mode="after")
    def _check_and_fill_defaults(self) -> "Indicator":
        t = self.type
        if t in ("SMA", "EMA", "HIGHEST", "LOWEST") and self.period is None:
            raise ValueError(f"{t} indicator '{self.id}' needs a `period`.")
        if t == "RSI" and self.period is None:
            self.period = 14
        if t == "MACD":
            self.fast = self.fast or 12
            self.slow = self.slow or 26
            self.signal = self.signal or 9
            self.output = self.output or "macd"
            if self.fast >= self.slow:
                raise ValueError(f"MACD '{self.id}': `fast` must be smaller than `slow`.")
            if self.output not in ("macd", "signal", "histogram"):
                raise ValueError(f"MACD '{self.id}': output must be macd, signal or histogram.")
        if t == "BOLLINGER":
            self.period = self.period or 20
            self.std_dev = self.std_dev or 2.0
            self.output = self.output or "middle"
            if self.output not in ("upper", "middle", "lower"):
                raise ValueError(f"BOLLINGER '{self.id}': output must be upper, middle or lower.")
        return self


class Condition(BaseModel):
    """`left` OPERATOR `right`, e.g. sma50 crosses_above sma200, or rsi14 < 30."""

    left: str = Field(description="An indicator id.")
    operator: Operator
    right: Union[float, str] = Field(description="An indicator id or a plain number.")


class RuleGroup(BaseModel):
    """Several conditions joined by AND (all must be true) or OR (any is enough)."""

    logic: Literal["AND", "OR"] = "AND"
    conditions: list[Condition] = Field(default_factory=list)


class Strategy(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    ticker: str = Field(min_length=1, max_length=12)
    start_date: date
    end_date: date
    indicators: list[Indicator] = Field(min_length=1)
    entry_rules: RuleGroup
    exit_rules: RuleGroup = Field(default_factory=RuleGroup)
    stop_loss_pct: Optional[float] = Field(None, gt=0, lt=100, description="Exit if price falls this % below entry.")
    take_profit_pct: Optional[float] = Field(None, gt=0, le=1000, description="Exit if price rises this % above entry.")
    position_size_pct: float = Field(100.0, gt=0, le=100, description="% of the portfolio to invest per trade.")
    assumptions: list[str] = Field(default_factory=list, description="Anything the AI had to assume.")

    @field_validator("ticker")
    @classmethod
    def _upper_ticker(cls, v: str) -> str:
        return v.strip().upper()

    @model_validator(mode="after")
    def _check_references(self) -> "Strategy":
        if self.start_date >= self.end_date:
            raise ValueError("start_date must be before end_date.")
        ids = [ind.id for ind in self.indicators]
        dupes = {i for i in ids if ids.count(i) > 1}
        if dupes:
            raise ValueError(f"Indicator ids must be unique; repeated: {sorted(dupes)}.")
        if not self.entry_rules.conditions:
            raise ValueError("entry_rules needs at least one condition.")
        known = set(ids)
        for group_name, group in (("entry_rules", self.entry_rules), ("exit_rules", self.exit_rules)):
            for c in group.conditions:
                refs = [c.left] + ([c.right] if isinstance(c.right, str) else [])
                for ref in refs:
                    if ref not in known:
                        raise ValueError(
                            f"{group_name} refers to '{ref}', which is not one of the "
                            f"defined indicator ids {sorted(known)}."
                        )
        return self


class InterpretResult(BaseModel):
    """What Gemini returns when translating English into a strategy.

    Either `understood` is true and `strategy` is filled in, or `understood` is
    false and `message` asks the user to clarify (e.g. not a trading strategy, or
    something this app can't express at all).
    """

    understood: bool = Field(description="True if the text could be turned into a strategy.")
    message: str = Field(
        "",
        description="If understood is false: a short, friendly explanation or question for the user. "
        "If true: leave empty.",
    )
    strategy: Optional[Strategy] = Field(None, description="The strategy. Required when understood is true.")

    @model_validator(mode="after")
    def _strategy_when_understood(self) -> "InterpretResult":
        if self.understood and self.strategy is None:
            raise ValueError("understood is true, so `strategy` must be provided.")
        if not self.understood and not self.message.strip():
            raise ValueError("understood is false, so `message` must explain why.")
        return self


class TweakResult(BaseModel):
    """Gemini's answer to a chat message asking to change the current strategy."""

    understood: bool = Field(description="True if the message asked for a change the engine can make.")
    message: str = Field(
        min_length=1,
        description="One short, friendly sentence: confirm the change, or explain why it can't be done / "
        "answer the question.",
    )
    strategy: Optional[Strategy] = Field(None, description="The COMPLETE updated strategy when understood is true.")

    @model_validator(mode="after")
    def _strategy_when_understood(self) -> "TweakResult":
        if self.understood and self.strategy is None:
            raise ValueError("understood is true, so `strategy` must be provided.")
        return self


class Suggestion(BaseModel):
    title: str = Field(min_length=1, max_length=80, description="Short title, at most 8 words.")
    rationale: str = Field(min_length=1, description="1-2 sentences tying the idea to the results.")
    strategy: Strategy = Field(description="The COMPLETE modified strategy.")


class Critique(BaseModel):
    """The AI critic's review of a backtest, plus suggested modifications."""

    rating: Literal["promising", "mixed", "weak"]
    verdict: str = Field(min_length=1, description="2-4 honest, plain-English sentences.")
    issues: list[str] = Field(default_factory=list, max_length=4,
                              description="Extra observations not already covered by the automatic flags.")
    suggestions: list[Suggestion] = Field(min_length=1, max_length=3)


# ---------------------------------------------------------------------------
# Plain-English description, built deterministically from the JSON (no AI),
# so what the user reads is exactly what the engine will execute.
# ---------------------------------------------------------------------------

_OP_WORDS = {
    ">": "is above",
    "<": "is below",
    ">=": "is at or above",
    "<=": "is at or below",
    "crosses_above": "crosses above",
    "crosses_below": "crosses below",
}


def describe_indicator(ind: Indicator) -> str:
    src = ind.source
    t = ind.type
    if t == "SMA":
        return f"{ind.period}-day simple moving average of the {src}"
    if t == "EMA":
        return f"{ind.period}-day exponential moving average of the {src}"
    if t == "RSI":
        return f"{ind.period}-day RSI"
    if t == "MACD":
        line = {"macd": "MACD line", "signal": "MACD signal line", "histogram": "MACD histogram"}[ind.output]
        return f"{line} ({ind.fast}/{ind.slow}/{ind.signal})"
    if t == "BOLLINGER":
        band = {"upper": "upper", "middle": "middle", "lower": "lower"}[ind.output]
        return f"{band} Bollinger Band ({ind.period}-day, {ind.std_dev:g} std dev)"
    if t == "PRICE":
        return "daily volume" if src == "volume" else f"daily {src} price"
    if t == "VOLUME":
        return "daily volume"
    if t == "HIGHEST":
        return f"highest {src} of the previous {ind.period} days"
    if t == "LOWEST":
        return f"lowest {src} of the previous {ind.period} days"
    return ind.id


def describe_condition(c: Condition, lookup: dict[str, Indicator]) -> str:
    left = describe_indicator(lookup[c.left])
    right = describe_indicator(lookup[c.right]) if isinstance(c.right, str) else f"{c.right:g}"
    return f"the {left} {_OP_WORDS[c.operator]} {'the ' if isinstance(c.right, str) else ''}{right}"


def describe_rules(group: RuleGroup, lookup: dict[str, Indicator]) -> str:
    joiner = " **AND** " if group.logic == "AND" else " **OR** "
    return joiner.join(describe_condition(c, lookup) for c in group.conditions)


def describe_strategy(s: Strategy) -> list[str]:
    """Return a list of Markdown bullet lines describing the strategy."""
    lookup = {ind.id: ind for ind in s.indicators}
    lines = [
        f"**Ticker:** {s.ticker}, from {s.start_date:%b %d, %Y} to {s.end_date:%b %d, %Y}",
        f"**Buy** (at the next day's open) when {describe_rules(s.entry_rules, lookup)}.",
    ]
    if s.exit_rules.conditions:
        lines.append(f"**Sell** (at the next day's open) when {describe_rules(s.exit_rules, lookup)}.")
    else:
        lines.append("**Sell rule:** none. Exits only via stop-loss/take-profit, or the position stays open.")
    if s.stop_loss_pct:
        lines.append(f"**Stop-loss:** sell if the price falls {s.stop_loss_pct:g}% below the entry price.")
    if s.take_profit_pct:
        lines.append(f"**Take-profit:** sell if the price rises {s.take_profit_pct:g}% above the entry price.")
    lines.append(f"**Position size:** {s.position_size_pct:g}% of the portfolio per trade (long only).")
    return lines
