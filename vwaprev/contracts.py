"""Schema asserts for the data contracts (IMPLEMENTATION_PLAN §6, contracts C1-C3).

Call these at module boundaries (cheap; the frames are small). Each raises ``ContractError``
with a precise message naming the violated contract, so a wrong-shaped frame fails loudly at
the boundary rather than producing a silent downstream bug. C4-C9 are JSON/dataclass contracts
validated at their own sites; C1-C3 are the DataFrame contracts guarded here.
"""

import numpy as np
import pandas as pd

from vwaprev import config

# Contract column specs (order enforced — producers are our own modules; order documents intent).
RAW_COLS = ["open", "high", "low", "close", "volume"]                        # C1
CLEAN_COLS = RAW_COLS + ["close_time", "duration_hours", "session_date"]     # C2
SESSION_COLS = ["open_time", "close_time", "n_bars", "expected_bars",
                "is_half_day", "is_defective", "tradeable"]                  # C3

_KNOWN_INTERVALS = ("1h", "5m", "1d")


class ContractError(AssertionError):
    """Raised when a DataFrame violates one of the C1-C3 data contracts."""


def _require(cond: bool, msg: str) -> None:
    if not cond:
        raise ContractError(msg)


def _require_tz_aware_et_index(df: pd.DataFrame, contract: str) -> None:
    _require(isinstance(df, pd.DataFrame), f"{contract}: expected a pandas DataFrame, got {type(df)!r}")
    _require(isinstance(df.index, pd.DatetimeIndex),
             f"{contract}: index must be a DatetimeIndex, got {type(df.index).__name__}")
    _require(df.index.tz is not None,
             f"{contract}: index is tz-naive — never localize by guess, fetch must tz_convert to {config.TZ}")
    _require(str(df.index.tz) == config.TZ,
             f"{contract}: index tz must be {config.TZ!r}, got {str(df.index.tz)!r}")
    _require(not df.index.hasnans, f"{contract}: index contains NaT")


def _require_columns(df: pd.DataFrame, expected: list[str], contract: str) -> None:
    got = list(df.columns)
    _require(got == expected, f"{contract}: columns must be exactly {expected} in order, got {got}")


def _require_float64(df: pd.DataFrame, cols: list[str], contract: str) -> None:
    for c in cols:
        _require(df[c].dtype == np.dtype("float64"),
                 f"{contract}: column {c!r} must be float64, got {df[c].dtype}")


def _require_tz_datetime(series: pd.Series, name: str, contract: str) -> None:
    _require(isinstance(series.dtype, pd.DatetimeTZDtype),
             f"{contract}: column {name!r} must be tz-aware datetime, got {series.dtype}")
    _require(str(series.dtype.tz) == config.TZ,
             f"{contract}: column {name!r} tz must be {config.TZ!r}, got {series.dtype.tz}")


def assert_raw_bars(df: pd.DataFrame, interval: str) -> None:
    """C1 — raw bar frame (output of fetch, input to clean).

    tz-aware ET DatetimeIndex (bar START times); columns exactly open/high/low/close/volume,
    all float64. Raw frames may still contain defects (NaN, zero volume, high<low) — those are
    cleaned in clean.py, so structure is validated here, not value integrity.
    """
    _require(interval in _KNOWN_INTERVALS, f"C1: unknown interval {interval!r}")
    _require_tz_aware_et_index(df, "C1")
    _require_columns(df, RAW_COLS, "C1")
    _require_float64(df, RAW_COLS, "C1")


def assert_clean_bars(df: pd.DataFrame, interval: str) -> None:
    """C2 — clean bar frame (output of clean, the strategy's input).

    C1 columns plus close_time (tz-aware ET), duration_hours (float64), session_date (tz-naive
    datetime64[ns], normalized to midnight). Index strictly increasing and unique.
    """
    _require(interval in _KNOWN_INTERVALS, f"C2: unknown interval {interval!r}")
    _require_tz_aware_et_index(df, "C2")
    _require_columns(df, CLEAN_COLS, "C2")
    _require_float64(df, RAW_COLS + ["duration_hours"], "C2")
    _require_tz_datetime(df["close_time"], "close_time", "C2")
    _require(df["session_date"].dtype == np.dtype("datetime64[ns]"),
             f"C2: column 'session_date' must be tz-naive datetime64[ns], got {df['session_date'].dtype}")
    _require((df["session_date"] == df["session_date"].dt.normalize()).all(),
             "C2: 'session_date' must be normalized to midnight (ET calendar date of bar start)")
    _require(df.index.is_monotonic_increasing and df.index.is_unique,
             "C2: index must be strictly increasing (monotonic and unique)")


def assert_session_table(df: pd.DataFrame) -> None:
    """C3 — session table (output of clean, one row per session date).

    Index = session_date (tz-naive, normalized). Columns open_time/close_time (tz-aware ET),
    n_bars/expected_bars (int64), is_half_day/is_defective/tradeable (bool).
    """
    _require(isinstance(df, pd.DataFrame), f"C3: expected a pandas DataFrame, got {type(df)!r}")
    _require(isinstance(df.index, pd.DatetimeIndex),
             f"C3: index must be a DatetimeIndex (session_date), got {type(df.index).__name__}")
    _require(df.index.tz is None,
             "C3: session_date index must be tz-naive (ET calendar date), got tz-aware")
    _require(df.index.dtype == np.dtype("datetime64[ns]"),
             f"C3: session_date index must be datetime64[ns], got {df.index.dtype}")
    _require((df.index == df.index.normalize()).all(),
             "C3: session_date index must be normalized to midnight")
    _require(df.index.is_monotonic_increasing and df.index.is_unique,
             "C3: session_date index must be strictly increasing (monotonic and unique)")
    _require_columns(df, SESSION_COLS, "C3")
    _require_tz_datetime(df["open_time"], "open_time", "C3")
    _require_tz_datetime(df["close_time"], "close_time", "C3")
    for c in ("n_bars", "expected_bars"):
        _require(df[c].dtype == np.dtype("int64"), f"C3: column {c!r} must be int64, got {df[c].dtype}")
    for c in ("is_half_day", "is_defective", "tradeable"):
        _require(df[c].dtype == np.dtype("bool"), f"C3: column {c!r} must be bool, got {df[c].dtype}")
