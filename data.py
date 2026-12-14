"""Daily price data from Yahoo Finance (yfinance), cached so repeat runs are instant."""

from __future__ import annotations

import datetime as dt

import pandas as pd
import streamlit as st
import yfinance as yf

COLUMNS = ["Open", "High", "Low", "Close", "Volume"]


class DataError(Exception):
    """A friendly, user-facing problem with price data (bad ticker, no data, network)."""


@st.cache_data(ttl=6 * 60 * 60, show_spinner=False)
def load_prices(ticker: str, start: dt.date, end: dt.date) -> pd.DataFrame:
    """Daily OHLCV from start to end (inclusive), adjusted for splits and dividends."""
    ticker = ticker.strip().upper()
    try:
        df = yf.download(
            ticker,
            start=start,
            end=end + dt.timedelta(days=1),  # yfinance's end date is exclusive
            auto_adjust=True,                # adjust for splits & dividends (total return)
            progress=False,
            threads=False,
        )
    except Exception as exc:  # network trouble, Yahoo hiccups, etc.
        raise DataError(f"Couldn't download data for {ticker}. Please try again in a moment. ({exc})") from exc

    if df is None or df.empty:
        raise DataError(
            f"No price data found for '{ticker}' in that date range. "
            "Check the ticker symbol (e.g. AAPL, QQQ, SPY) and the dates."
        )
    if isinstance(df.columns, pd.MultiIndex):  # yfinance may return (field, ticker) columns
        df.columns = df.columns.get_level_values(0)
    missing = [c for c in COLUMNS if c not in df.columns]
    if missing:
        raise DataError(f"Price data for {ticker} is missing columns {missing}.")

    df = df[COLUMNS].dropna(subset=["Open", "High", "Low", "Close"]).copy()
    df.index = pd.to_datetime(df.index)
    if df.index.tz is not None:
        df.index = df.index.tz_localize(None)
    df = df[~df.index.duplicated()].sort_index()
    if df.empty:
        raise DataError(f"No usable price data for '{ticker}'.")
    return df
