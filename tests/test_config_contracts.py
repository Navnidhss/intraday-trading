"""M1 tests: config constants, C1-C3 contract asserts, and the R9 wall-clock source scan."""

import ast
import dataclasses
import tokenize
from datetime import timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from vwaprev import config
from vwaprev.contracts import (
    ContractError,
    assert_clean_bars,
    assert_raw_bars,
    assert_session_table,
)

TZ = "America/New_York"
REPO = Path(__file__).resolve().parents[1]


# --------------------------------------------------------------------------------------
# Minimal in-line frame builders (factories.py arrives in M2; M1 tests stay self-contained)
# --------------------------------------------------------------------------------------
def _raw(n: int = 2) -> pd.DataFrame:
    idx = pd.date_range("2026-01-05 09:30", periods=n, freq="60min", tz=TZ)
    base = np.arange(n, dtype="float64")
    return pd.DataFrame(
        {
            "open": base + 1.0,
            "high": base + 2.0,
            "low": base + 0.5,
            "close": base + 1.5,
            "volume": (base + 1.0) * 100.0,
        },
        index=idx,
    )


def _clean() -> pd.DataFrame:
    df = _raw(2).copy()
    df["close_time"] = df.index + pd.Timedelta(hours=1)  # tz-aware ET column
    df["duration_hours"] = np.array([1.0, 1.0], dtype="float64")
    df["session_date"] = pd.to_datetime(["2026-01-05", "2026-01-05"])  # tz-naive, midnight
    return df


def _sessions() -> pd.DataFrame:
    idx = pd.to_datetime(["2026-01-05"])
    idx.name = "session_date"
    df = pd.DataFrame(index=idx)
    df["open_time"] = pd.to_datetime(["2026-01-05 09:30"]).tz_localize(TZ)
    df["close_time"] = pd.to_datetime(["2026-01-05 16:00"]).tz_localize(TZ)
    df["n_bars"] = np.array([7], dtype="int64")
    df["expected_bars"] = np.array([7], dtype="int64")
    df["is_half_day"] = np.array([False])
    df["is_defective"] = np.array([False])
    df["tradeable"] = np.array([True])
    return df


# --------------------------------------------------------------------------------------
# config.py
# --------------------------------------------------------------------------------------
def test_config_key_constants():
    assert config.TICKER == "SPY"
    assert config.TZ == TZ
    assert config.VOL_LOOKBACK == timedelta(hours=2)
    assert config.WARMUP == config.VOL_LOOKBACK          # F2 == F1 by design
    assert config.ENTRY_CUTOFF_BEFORE_CLOSE == timedelta(hours=1)
    assert config.COST_PER_SIDE_BPS == 1.0
    assert config.COST_SENSITIVITY_BPS == (0.5, 2.0)
    assert config.POWER_FLOOR_TRADES == 30
    assert config.K_ENTRY_GRID == (1.00, 1.25, 1.50, 2.00)
    assert config.K_STOP_GRID == (2.0, 3.0)
    assert config.MAX_DAILY_LOSS_FRAC == -0.015
    assert config.MAX_ENTRIES_PER_SESSION == 4
    assert config.VOL_FLOOR_HOURLY == 0.0003
    assert (config.N_BLOCKS_A, config.N_BLOCKS_B) == (5, 3)
    assert config.HOLDOUT_FRACTION_A == 0.20
    assert config.SEED == 42


def test_params_is_frozen_dataclass():
    p = config.Params(k_entry=1.25, k_stop=2.0)
    assert p.k_entry == 1.25 and p.k_stop == 2.0
    with pytest.raises(dataclasses.FrozenInstanceError):
        p.k_entry = 2.0  # type: ignore[misc]


# --------------------------------------------------------------------------------------
# C1 — raw bars
# --------------------------------------------------------------------------------------
def test_assert_raw_bars_accepts_valid():
    assert_raw_bars(_raw(), "1h")  # must not raise


def test_assert_raw_bars_rejects_naive_tz():
    df = _raw()
    df.index = df.index.tz_localize(None)  # strip tz
    with pytest.raises(ContractError, match="tz-naive"):
        assert_raw_bars(df, "1h")


def test_assert_raw_bars_rejects_wrong_columns():
    df = _raw().drop(columns=["volume"])
    with pytest.raises(ContractError, match="columns must be exactly"):
        assert_raw_bars(df, "1h")


def test_assert_raw_bars_rejects_non_float_prices():
    df = _raw()
    df["close"] = df["close"].astype("float32")
    with pytest.raises(ContractError, match="must be float64"):
        assert_raw_bars(df, "1h")


# --------------------------------------------------------------------------------------
# C2 — clean bars
# --------------------------------------------------------------------------------------
def test_assert_clean_bars_accepts_valid():
    assert_clean_bars(_clean(), "1h")  # must not raise


def test_assert_clean_bars_rejects_non_monotonic():
    df = _clean().iloc[::-1]  # reverse rows → index no longer increasing
    with pytest.raises(ContractError, match="strictly increasing"):
        assert_clean_bars(df, "1h")


def test_assert_clean_bars_rejects_tz_aware_session_date():
    df = _clean()
    df["session_date"] = df["session_date"].dt.tz_localize(TZ)
    with pytest.raises(ContractError, match="session_date"):
        assert_clean_bars(df, "1h")


# --------------------------------------------------------------------------------------
# C3 — session table
# --------------------------------------------------------------------------------------
def test_assert_session_table_accepts_valid():
    assert_session_table(_sessions())  # must not raise


def test_assert_session_table_rejects_tz_aware_index():
    df = _sessions()
    df.index = df.index.tz_localize(TZ)
    with pytest.raises(ContractError, match="tz-naive"):
        assert_session_table(df)


def test_assert_session_table_rejects_non_int_counts():
    df = _sessions()
    df["n_bars"] = df["n_bars"].astype("int32")
    with pytest.raises(ContractError, match="must be int64"):
        assert_session_table(df)


# --------------------------------------------------------------------------------------
# R9 — no bar-count literals in strategy code (T-R9)
# --------------------------------------------------------------------------------------
FORBIDDEN_BAR_COUNTS = {7, 24, 43, 78}
STRATEGY_FILES = ["vwaprev/indicators.py", "vwaprev/engine.py"]


def _number_literals(path: Path):
    """Yield NUMBER-token strings; tokenizer excludes comments, strings, and docstrings."""
    with tokenize.open(str(path)) as f:
        for tok in tokenize.generate_tokens(f.readline):
            if tok.type == tokenize.NUMBER:
                yield tok.string


def test_no_bar_count_literals_in_strategy_code():
    offenders = []
    for rel in STRATEGY_FILES:
        path = REPO / rel
        for lit in _number_literals(path):
            try:
                val = ast.literal_eval(lit)
            except Exception:  # pragma: no cover - non-evaluable token
                continue
            if isinstance(val, int) and val in FORBIDDEN_BAR_COUNTS:
                offenders.append((rel, lit))
    assert not offenders, (
        f"bar-count literals {sorted(FORBIDDEN_BAR_COUNTS)} must not appear in strategy code (R9); "
        f"found {offenders}. Use timestamp arithmetic with config timedeltas instead."
    )
