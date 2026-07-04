"""M2 self-tests: the synthetic factories build exact expected grids and contract-valid frames."""

import numpy as np
import pandas as pd
import pytest

from factories import make_dataset, make_session
from vwaprev import config
from vwaprev.contracts import assert_clean_bars, assert_session_table

TZ = config.TZ


def _ts(s: str) -> pd.Timestamp:
    return pd.Timestamp(s, tz=TZ)


# --------------------------------------------------------------------------------------
# Regular-session grids
# --------------------------------------------------------------------------------------
def test_1h_regular_grid():
    s = make_session("2026-01-05", "1h")
    exp_starts = pd.date_range("2026-01-05 09:30", "2026-01-05 15:30", freq="60min", tz=TZ)
    assert len(s) == 7
    assert s.index.equals(exp_starts)
    assert list(s["duration_hours"]) == [1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 0.5]  # 15:30 bar is 30 min
    assert s["close_time"].iloc[-1] == _ts("2026-01-05 16:00")
    assert s.attrs["expected_bars"] == 7 and s.attrs["is_half_day"] is False


def test_5m_regular_grid():
    s = make_session("2026-01-05", "5m")
    assert len(s) == 78
    assert s.index[0] == _ts("2026-01-05 09:30")
    assert s.index[-1] == _ts("2026-01-05 15:55")
    assert s["close_time"].iloc[-1] == _ts("2026-01-05 16:00")
    # every 5m bar spans a full 5 minutes (incl. the 15:55 bar → 16:00)
    assert np.allclose(s["duration_hours"].to_numpy(), 5.0 / 60.0)


# --------------------------------------------------------------------------------------
# Half-day grids (4 @1h / 42 @5m; last bar closes 13:00)
# --------------------------------------------------------------------------------------
def test_1h_half_day_grid():
    h = make_session("2026-01-05", "1h", half_day=True)
    assert len(h) == 4
    assert h.index[-1] == _ts("2026-01-05 12:30")
    assert h["close_time"].iloc[-1] == _ts("2026-01-05 13:00")
    assert h["duration_hours"].iloc[-1] == 0.5


def test_5m_half_day_grid():
    h = make_session("2026-01-05", "5m", half_day=True)
    assert len(h) == 42
    assert h.index[-1] == _ts("2026-01-05 12:55")
    assert h["close_time"].iloc[-1] == _ts("2026-01-05 13:00")


# --------------------------------------------------------------------------------------
# Holes = genuinely missing grid points (a start-to-start gap)
# --------------------------------------------------------------------------------------
def test_hole_creates_start_gap():
    s = make_session("2026-01-05", "1h", holes=[3])  # drop 12:30
    assert len(s) == 6
    assert _ts("2026-01-05 12:30") not in s.index
    diffs = s.index.to_series().diff().dropna()
    assert (diffs == pd.Timedelta(hours=2)).sum() == 1  # exactly one 2h gap where 12:30 was


def test_array_length_validation():
    with pytest.raises(ValueError, match="length 7"):
        make_session("2026-01-05", "1h", closes=[1.0, 2.0, 3.0])  # wrong length


# --------------------------------------------------------------------------------------
# make_dataset → contract-valid (Bars, Sessions) with correct tradeable flags
# --------------------------------------------------------------------------------------
def test_make_dataset_contracts_and_tradeable():
    reg = make_session("2026-01-05", "1h", rng=0.01)              # tradeable
    half = make_session("2026-01-06", "1h", half_day=True)        # not tradeable (half-day)
    holed = make_session("2026-01-07", "1h", holes=[3])           # not tradeable (1 hole), not defective
    defective = make_session("2026-01-08", "1h", holes=[2, 3])    # 2/7 ≈ 29% missing → defective
    bars, sess = make_dataset([reg, half, holed, defective])

    assert_clean_bars(bars, "1h")
    assert_session_table(sess)

    def _d(day):
        return pd.Timestamp(day)

    assert bool(sess.loc[_d("2026-01-05"), "tradeable"]) is True
    assert bool(sess.loc[_d("2026-01-06"), "is_half_day"]) is True
    assert bool(sess.loc[_d("2026-01-06"), "tradeable"]) is False
    assert bool(sess.loc[_d("2026-01-07"), "tradeable"]) is False
    assert bool(sess.loc[_d("2026-01-07"), "is_defective"]) is False
    assert bool(sess.loc[_d("2026-01-08"), "is_defective"]) is True
    assert bool(sess.loc[_d("2026-01-08"), "tradeable"]) is False
    assert list(sess["expected_bars"]) == [7, 4, 7, 7]  # half-day (01-06) expects only 4 bars
    assert list(sess["n_bars"]) == [7, 4, 6, 5]


def test_make_dataset_multi_session_index_sorted_unique():
    a = make_session("2026-01-05", "5m", rng=0.005)
    b = make_session("2026-01-06", "5m", rng=0.005)
    bars, sess = make_dataset([b, a])  # deliberately out of order
    assert bars.index.is_monotonic_increasing and bars.index.is_unique
    assert list(sess.index) == [pd.Timestamp("2026-01-05"), pd.Timestamp("2026-01-06")]
