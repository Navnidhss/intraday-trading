"""Synthetic session/bar builders for the test suite — NO network anywhere (IMPLEMENTATION_PLAN §9).

These build frames that match exactly what ``clean.py`` will later produce from real data, so
indicator/engine tests can run before the data-plumbing milestones exist:

  * ``make_session`` — one session's C2 clean-bar frame on the exact expected-start grid
    (7 bars @1h / 78 @5m regular; 4 / 42 half-day; the 15:30 hourly bar is 30 minutes).
    Holes (missing grid points) and half-days are supported.
  * ``make_dataset`` — concatenate sessions into (Bars, Sessions) with a C3 session table whose
    ``tradeable`` flags follow the contract (full complement AND not half-day AND not defective).

Bar geometry is derived from timestamp arithmetic and the NOMINAL step — never hard-coded
counts — so the same code yields 7/78/4/42 without embedding those numbers (mirrors R9).
"""

from __future__ import annotations

from datetime import datetime
from typing import Iterable, Sequence

import numpy as np
import pandas as pd

from vwaprev import config

TZ = config.TZ
_HOUR = pd.Timedelta(hours=1)


def _et(naive: datetime) -> pd.Timestamp:
    """Localize a naive ET wall-clock datetime to America/New_York (unambiguous within RTH)."""
    return pd.Timestamp(naive).tz_localize(TZ)


def _start_grid(date, interval: str, half_day: bool):
    """Return (starts, open_dt, session_close_dt) for the expected-start grid of one session."""
    d = pd.Timestamp(date).date()
    open_dt = _et(datetime.combine(d, config.SESSION_OPEN))
    close_t = config.HALF_DAY_CLOSE if half_day else config.REGULAR_CLOSE
    close_dt = _et(datetime.combine(d, close_t))
    step = pd.Timedelta(config.NOMINAL[interval])
    starts = []
    t = open_dt
    while t < close_dt:                       # start strictly before session close (§8.1)
        starts.append(t)
        t = t + step
    return starts, open_dt, close_dt


def _as_array(val, n: int, name: str, default) -> np.ndarray:
    if val is None:
        val = default
    if np.isscalar(val):
        return np.full(n, float(val), dtype="float64")
    arr = np.asarray(val, dtype="float64")
    if arr.shape != (n,):
        raise ValueError(f"{name} must have length {n} (the full expected grid), got {arr.shape}")
    return arr


def make_session(
    date,
    interval: str,
    *,
    closes: Sequence[float] | float | None = None,
    opens: Sequence[float] | float | None = None,
    highs: Sequence[float] | float | None = None,
    lows: Sequence[float] | float | None = None,
    volumes: Sequence[float] | float | None = None,
    half_day: bool = False,
    holes: Iterable[int] = (),
    price: float = 100.0,
    rng: float = 0.0,
) -> pd.DataFrame:
    """Build one session's C2 clean-bar frame.

    Arrays (closes/opens/highs/lows/volumes) are specified over the FULL expected grid
    (length = expected_bars); ``holes`` (integer grid positions) are punched afterwards, so a
    hole is a genuinely missing grid point (a start-to-start gap), exactly as a real missing bar.

    Defaults: flat ``price`` with per-bar high/low widened by ``rng`` fraction (rng>0 gives a
    nonzero Parkinson σ̂); opens default to closes; volumes default to 1000.
    """
    if interval not in config.NOMINAL:
        raise ValueError(f"unknown interval {interval!r}")
    starts, open_dt, close_dt = _start_grid(date, interval, half_day)
    expected = len(starts)

    c = _as_array(closes, expected, "closes", price)
    o = _as_array(opens, expected, "opens", c)
    hi = _as_array(highs, expected, "highs", np.maximum(o, c) * (1.0 + rng))
    lo = _as_array(lows, expected, "lows", np.minimum(o, c) * (1.0 - rng))
    v = _as_array(volumes, expected, "volumes", 1000.0)

    step = pd.Timedelta(config.NOMINAL[interval])
    close_times = [min(s + step, close_dt) for s in starts]
    durations = np.array([(ct - s) / _HOUR for ct, s in zip(close_times, starts)], dtype="float64")

    keep = [i for i in range(expected) if i not in set(holes)]
    idx = pd.DatetimeIndex([starts[i] for i in keep], name="start")
    sd = pd.Timestamp(pd.Timestamp(date).date())  # tz-naive midnight

    df = pd.DataFrame(
        {
            "open": o[keep],
            "high": hi[keep],
            "low": lo[keep],
            "close": c[keep],
            "volume": v[keep],
            "close_time": pd.DatetimeIndex([close_times[i] for i in keep]),
            "duration_hours": durations[keep],
            "session_date": pd.Series([sd] * len(keep), dtype="datetime64[ns]").to_numpy(),
        },
        index=idx,
    )
    df.attrs["expected_bars"] = expected
    df.attrs["is_half_day"] = half_day
    df.attrs["open_time"] = open_dt
    df.attrs["session_close_time"] = close_dt
    df.attrs["interval"] = interval
    return df


def make_dataset(session_frames: Sequence[pd.DataFrame]) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Concatenate per-session frames into (Bars C2, Sessions C3).

    ``tradeable`` = full expected complement present AND not half-day AND not defective
    (>SESSION_MISSING_EXCLUDE_FRAC of bars missing), per contract C3.
    """
    bars = pd.concat(list(session_frames)).sort_index()

    rows = []
    for f in session_frames:
        expected = f.attrs["expected_bars"]
        is_half = bool(f.attrs["is_half_day"])
        n = len(f)
        missing_frac = 1.0 - n / expected
        is_def = (not is_half) and (missing_frac > config.SESSION_MISSING_EXCLUDE_FRAC)
        tradeable = (n == expected) and (not is_half) and (not is_def)
        rows.append(
            {
                "session_date": pd.Timestamp(f["session_date"].iloc[0]),
                "open_time": f.attrs["open_time"],
                "close_time": f.attrs["session_close_time"],
                "n_bars": n,
                "expected_bars": expected,
                "is_half_day": is_half,
                "is_defective": is_def,
                "tradeable": tradeable,
            }
        )
    sess = pd.DataFrame(rows).set_index("session_date").sort_index()
    sess.index.name = "session_date"
    sess["n_bars"] = sess["n_bars"].astype("int64")
    sess["expected_bars"] = sess["expected_bars"].astype("int64")
    for col in ("is_half_day", "is_defective", "tradeable"):
        sess[col] = sess[col].astype("bool")
    return bars, sess
