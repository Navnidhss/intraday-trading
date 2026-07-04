"""Single source of every runtime constant in the codebase (IMPLEMENTATION_PLAN §5).

No magic numbers live anywhere else — if another module needs a value, it imports it from
here, cited to the spec section that fixes it. Deliberately NO as-of/end-date constant: yfinance
windows slide daily, so pinned dates would rot (HANDOFF D-016); reproducibility is anchored by
fetch-once + frozen committed files + resolved_windows.json instead (IMPLEMENTATION_PLAN §4).
"""

from dataclasses import dataclass
from datetime import time, timedelta

# --- Instrument / data source (PLAN §1.3, §3.1-§3.2) ---
TICKER = "SPY"                                   # PLAN §1.3 (D-002)
TZ = "America/New_York"                          # PLAN §3.5.1 — all session logic in ET
INTERVAL_A, INTERVAL_B = "1h", "5m"              # PLAN §3.1 (Test A / Test B)
FETCH_PERIODS = {"1h": "730d", "5m": "60d", "1d": "3y"}   # PLAN §3.2 fetch table (period-maximal)
AUTO_ADJUST = {"1h": False, "5m": False, "1d": True}      # PLAN §3.2 (D-011): raw intraday, adjusted benchmark

# --- Session geometry (PLAN §0) ---
SESSION_OPEN = time(9, 30)                       # PLAN §0 (ET regular open)
REGULAR_CLOSE = time(16, 0)                      # PLAN §0
HALF_DAY_CLOSE = time(13, 0)                     # PLAN §5.4 (early-close sessions)
NOMINAL = {"1h": timedelta(hours=1), "5m": timedelta(minutes=5)}  # nominal bar spans (actual Δ may be shorter — §0)

# --- Strategy fixed parameters (PLAN §2.3 F1-F12) ---
VOL_LOOKBACK = timedelta(hours=2)                # F1: σ̂ window, same-session only
WARMUP = timedelta(hours=2)                      # F2: first armed decision 11:30 ET (== VOL_LOOKBACK by design)
ENTRY_CUTOFF_BEFORE_CLOSE = timedelta(hours=1)   # F4: no entry fill later than close − 60 min
MIN_SIGMA_OBS = 2                                # PLAN §4.2 cond.2: σ̂ needs ≥2 bars in W(T)
VOL_FLOOR_HOURLY = 0.0003                        # F10: 0.03%/√h, return units — gates entries only (D-018b)
MAX_DAILY_LOSS_FRAC = -0.015                     # F7: −1.5% realized vs session-open equity (D-018e)
MAX_ENTRIES_PER_SESSION = 4                      # F8
INITIAL_EQUITY = 100_000.0                       # PLAN §6.4 (USD, nominal — results scale-free)

# --- Tunable grid (PLAN §2.2 T1/T2) — the ONLY things the tuning procedure may select ---
K_ENTRY_GRID = (1.00, 1.25, 1.50, 2.00)          # T1: entry threshold in hourly sigmas
K_STOP_GRID = (2.0, 3.0)                         # T2: stop distance in hourly sigmas

# --- Cost model (PLAN §6.3 F12) — all reported metrics net ---
COST_PER_SIDE_BPS = 1.0                          # F12 base case (bp of traded notional per side)
COST_SENSITIVITY_BPS = (0.5, 2.0)               # PLAN §6.3 sensitivity rows (verdicts judged at base only)

# --- Windows / splits (PLAN §3.2 step 2; HANDOFF D-016, D-018i) ---
HOLDOUT_FRACTION_A = 0.20                         # PLAN §3.2: Test A hold-out = last round(20%) sessions
N_BLOCKS_A, N_BLOCKS_B = 5, 3                     # PLAN §3.2 training-block counts
MIN_SESSIONS_A, MIN_SESSIONS_B = 250, 20         # resolve sanity aborts (D-018i)
SESSION_MISSING_EXCLUDE_FRAC = 0.20              # PLAN §3.5.7: >20% missing ⇒ session excluded from trading

# --- Walk-forward selection + gates + power floor (PLAN §7.2, §7.3, §8.2) ---
ELIG_MIN_TRADES_PER_BLOCK = 10                   # PLAN §7.2 selection eligibility
ELIG_MIN_TRADE_RATE_PER_TD = 0.25               # PLAN §7.2 selection eligibility
GATE_MIN_WF_SHARPE = 0.0                         # PLAN §7.3 gate (a): honesty-curve net Sharpe > 0
GATE_MIN_TRADE_RATE_PER_TD = 0.25               # PLAN §7.3 gate (b): ≥0.25 round trips/td
POWER_FLOOR_TRADES = 30                          # PLAN §8.2: <30 hold-out round trips ⇒ INCONCLUSIVE

# --- Metrics / accounting (PLAN §6.4, §8.1, §8.5) ---
TRADING_DAYS_PER_YEAR = 252                      # PLAN §8.1 annualization
RISK_FREE = 0.0                                  # PLAN §6.4 (rf=0, conservative in the strategy-vs-B&H comparison)
BOOTSTRAP_N = 2000                               # PLAN §8.5 optional stationary-bootstrap CI
BOOTSTRAP_MEAN_BLOCK_DAYS = 5                    # PLAN §8.5 mean block length
SEED = 42                                        # the ONLY RNG seed in the codebase (bootstrap CI only — R12)

# --- Paths / filenames (IMPLEMENTATION_PLAN §5, §2, D-018l) ---
DATA_RAW = "data/raw"
DATA_CLEAN = "data/clean"
DATA_HOLDOUT = "data/holdout"
REPORTS = "reports"
MANIFEST_PATH = "data/raw/FETCH_MANIFEST.json"
RESOLVED_WINDOWS_PATH = "data/raw/resolved_windows.json"
FROZEN_PARAMS_TMPL = "reports/frozen_params_test{test}.json"
FINAL_RESULT_TMPL = "reports/final_eval_test{test}.json"   # existence = one-shot hold-out marker (D-018h)


@dataclass(frozen=True)
class Params:
    """A tunable-parameter combination (PLAN §2.2). The only per-test tuning output."""

    k_entry: float
    k_stop: float
