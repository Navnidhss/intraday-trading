# IMPLEMENTATION_PLAN.md — Build Plan for the VWAP-Reversion Backtest

**Status:** v1.0, 2026-07-04. Written against `PLAN.md` v1.1 (the design spec) and `HANDOFF.md` D-001–D-018.
**Audience:** the coding model that will implement this. You have no access to any prior conversation. Everything you need is in this file plus `PLAN.md`. **Do not write application code from `PLAN.md` alone — this document pre-resolves code-level decisions the spec leaves open.**

**Precedence rule:** `PLAN.md` wins on *what* the strategy/validation does (semantics); this document wins on *how* it is built (structure, contracts, code rules). If you find a genuine contradiction: **stop, append a `HANDOFF.md` entry describing it, and resolve in favor of `PLAN.md` semantics.** Do not silently pick one.

**Prime directive:** the dangerous bugs in this project are silent (a bar-timing off-by-one that leaks the future, a split that bleeds the hold-out, costs on the wrong side). Every such rule below is labeled **R#** and has a named test **T#** that proves it. Implement the rule exactly; do not improvise around it.

---

## 1. Stack, environment, dependencies

- **Python ≥ 3.11** (3.11 or 3.12; use what `py -3.11` / `py -3.12` provides on this Windows machine).
- **Virtual environment** at repo root:
  - Create: `py -3.11 -m venv .venv`
  - Activate (PowerShell): `.venv\Scripts\Activate.ps1` · (Git Bash): `source .venv/Scripts/activate`
  - Install: `python -m pip install -U pip`, then `python -m pip install -r requirements.txt`
- **`requirements.txt` (exact contents, pinned):**

```
yfinance==0.2.65
pandas==2.2.3
numpy==2.1.3
pyarrow==18.1.0
matplotlib==3.9.3
pytest==8.3.4
tzdata==2024.2
```

  If a pinned version is unavailable on PyPI at install time, install the **nearest newer patch/minor release**, update `requirements.txt`, and append the substitution to `HANDOFF.md`. No other unpinned installs.
- No other third-party packages. No `scipy` (the bootstrap is plain numpy), no calendar libraries (session boundaries are data-driven per spec §5.5), no `ta`/indicator libraries (indicators are ~10 lines each and must match the spec formulas exactly).
- **Timezones:** do all session logic in `America/New_York` via pandas (`.tz_convert`). `tzdata` is pinned because Windows has no system tz database.

## 2. Git protocol

The repo is **not yet a git repository**. Milestone 0 initializes it. Rules:

1. `git init` at repo root. If `git config user.email` is unset globally, set locally: `git config user.name "navnidh"`, `git config user.email "sabharwal.cd@gmail.com"`.
2. First commit **on `main`**: the pre-existing docs (`PLAN.md`, `HANDOFF.md`, `IMPLEMENTATION_PLAN.md`, `MEMORYSYSTEM.md`, `memory [FABLE ONLY]/`) plus `.gitignore` — message: `M0a: spec baseline (design v1.1 + implementation plan)`.
3. Then create and work on branch **`feature/backtest-impl`**. Never commit application code to `main`; `main` is merged into only when the build is complete and reviewed.
4. **One commit per completed milestone** (§10), after its Definition of Done is met. Message format: `M<k>: <module> — <what> (<n> tests)`, e.g. `M4: engine — event loop, next-open fills, resting stops, MOC, costs (11 tests)`. Fix-up commits within a milestone are allowed but must state what they fix.
5. **`.gitignore` (exact contents):**

```
.venv/
__pycache__/
*.pyc
.pytest_cache/
*.egg-info/
.ipynb_checkpoints/
.env
data/clean/
data/holdout/
reports/figures/
```

6. **What IS committed on purpose** (decision, see HANDOFF D-017): `data/raw/*.parquet`, `data/raw/FETCH_MANIFEST.json`, and `data/raw/resolved_windows.json` are **committed** — they are tiny (≈3k rows/leg, ≪1 MB) and they ARE the reproducibility record (spec §3.2: frozen-at-fetch is the anchor; yfinance cannot re-produce them later). `data/clean/` and `data/holdout/` are derived deterministically from raw, hence ignored. `reports/*.json`/`*.md` are committed (deliverables); large figures ignored.

## 3. Repo layout

```
vwaprev/                  # the package (flat; no subpackages)
  __init__.py
  config.py               # every constant (§5). Nothing else defines a number.
  contracts.py            # schema asserts for the data contracts (§6)
  fetch.py                # ONLY module that imports yfinance
  resolve.py              # windows/splits from frozen raw → resolved_windows.json
  clean.py                # raw → clean bars + session table
  loader.py               # segment loading; hold-out quarantine
  indicators.py           # VWAP, Parkinson σ̂, z (pure, per-session)
  engine.py               # event loop, signals, fills, stops, MOC, costs, equity
  benchmark.py            # buy-and-hold series from adjusted daily data
  metrics.py              # metric computations from daily returns + trades
  walkforward.py          # stage-1 grid, selection rule, honesty curve, gates
  final_eval.py           # frozen params, one-shot hold-out, verdicts
  report.py               # side-by-side tables, n-beside-Sharpe, verdict lattice
scripts/                  # thin entrypoints, run in numeric order
  01_fetch.py  02_resolve_and_split.py  03_walkforward.py
  04_final_eval.py  05_report.py
tests/
  factories.py            # synthetic session/bar builders (no network anywhere in tests)
  test_config_contracts.py test_indicators.py test_engine_timing.py
  test_engine_exits.py    test_engine_risk.py  test_costs.py
  test_clean_sessions.py  test_resolve_splits.py test_loader_quarantine.py
  test_metrics.py         test_benchmark.py    test_walkforward.py
  test_final_eval.py      test_fetch_smoke.py  (network-marked, skipped by default)
data/raw/  data/clean/  data/holdout/  reports/
```

Module dependency rule (enforced by review, asserted in tests where cheap): `config` ← everything; `contracts` ← data modules; `indicators`/`engine` import only `config`, `contracts`, pandas/numpy — **never** `fetch`/`loader` (strategy logic is data-source-blind). `fetch` is the only module importing `yfinance`. `final_eval` is the only module allowed to call `loader.load_segment(..., allow_holdout=True)`.

## 4. Reproducibility model (read before touching data code)

Per spec v1.1 (HANDOFF D-016) there is **deliberately no as-of/end-date constant in config**: yfinance windows slide daily, so pinned dates in code would rot. Reproducibility is anchored differently — do not "fix" this by inventing an `END_DATE`:

1. `01_fetch.py` runs **once**, outside US market hours. It **refuses to run if `data/raw/FETCH_MANIFEST.json` already exists** (override only by deleting the file deliberately; that decision must be logged in `HANDOFF.md`).
2. The frozen parquet files + manifest + `resolved_windows.json` are committed to git. Every later step reads only these. A fresh clone reproduces every number **without network access**.
3. All window/split dates live in `resolved_windows.json`, written once by `02_resolve_and_split.py` (§7.3) **before any analysis step may run**, and echoed into a `HANDOFF.md` entry (spec §3.2 step 3 — the binding pre-registration record).
4. The only randomness anywhere is the optional bootstrap CI in `metrics.py`, seeded from `config.SEED`. Nothing else may call an RNG. Determinism rule **R12**: any iteration whose order affects output (dict/set of combos) must iterate in sorted order.

## 5. Config surface — `vwaprev/config.py`

Single flat module of typed constants (plus two frozen dataclasses). **Every number in the codebase lives here, cited to the spec.** No magic numbers in any other module — if you need a value, import it.

```python
from datetime import time, timedelta

TICKER = "SPY"                                  # PLAN §1.3
TZ = "America/New_York"                         # PLAN §3.5.1
INTERVAL_A, INTERVAL_B = "1h", "5m"             # PLAN §3.1
FETCH_PERIODS = {"1h": "730d", "5m": "60d", "1d": "3y"}   # PLAN §3.2 table
AUTO_ADJUST = {"1h": False, "5m": False, "1d": True}      # PLAN §3.2 (D-011)

SESSION_OPEN = time(9, 30)                      # PLAN §0 (ET)
REGULAR_CLOSE = time(16, 0)
HALF_DAY_CLOSE = time(13, 0)
NOMINAL = {"1h": timedelta(hours=1), "5m": timedelta(minutes=5)}

VOL_LOOKBACK = timedelta(hours=2)               # F1
WARMUP = timedelta(hours=2)                     # F2 (== VOL_LOOKBACK by design)
ENTRY_CUTOFF_BEFORE_CLOSE = timedelta(hours=1)  # F4
MIN_SIGMA_OBS = 2                               # PLAN §4.2 cond. 2
VOL_FLOOR_HOURLY = 0.0003                       # F10: 0.03%/√h, return units
MAX_DAILY_LOSS_FRAC = -0.015                    # F7, realized, vs session-open equity (D-018e)
MAX_ENTRIES_PER_SESSION = 4                     # F8
INITIAL_EQUITY = 100_000.0                      # PLAN §6.4, USD

K_ENTRY_GRID = (1.00, 1.25, 1.50, 2.00)         # T1
K_STOP_GRID = (2.0, 3.0)                        # T2

COST_PER_SIDE_BPS = 1.0                         # F12 base case
COST_SENSITIVITY_BPS = (0.5, 2.0)               # PLAN §6.3

HOLDOUT_FRACTION_A = 0.20                       # PLAN §3.2 step 2
N_BLOCKS_A, N_BLOCKS_B = 5, 3
MIN_SESSIONS_A, MIN_SESSIONS_B = 250, 20        # resolve sanity aborts (D-018i)
SESSION_MISSING_EXCLUDE_FRAC = 0.20             # PLAN §3.5.7

ELIG_MIN_TRADES_PER_BLOCK = 10                  # PLAN §7.2 selection rule
ELIG_MIN_TRADE_RATE_PER_TD = 0.25
GATE_MIN_WF_SHARPE = 0.0                        # PLAN §7.3
GATE_MIN_TRADE_RATE_PER_TD = 0.25
POWER_FLOOR_TRADES = 30                         # PLAN §8.2

TRADING_DAYS_PER_YEAR = 252                     # PLAN §8.1
RISK_FREE = 0.0                                 # PLAN §6.4
BOOTSTRAP_N = 2000; BOOTSTRAP_MEAN_BLOCK_DAYS = 5; SEED = 42   # PLAN §8.5 optional CI

DATA_RAW = "data/raw"; DATA_CLEAN = "data/clean"; DATA_HOLDOUT = "data/holdout"
REPORTS = "reports"
MANIFEST_PATH = "data/raw/FETCH_MANIFEST.json"
RESOLVED_WINDOWS_PATH = "data/raw/resolved_windows.json"
FROZEN_PARAMS_TMPL = "reports/frozen_params_test{test}.json"
FINAL_RESULT_TMPL = "reports/final_eval_test{test}.json"   # existence = one-shot marker
```

Plus:

```python
@dataclass(frozen=True)
class Params:
    k_entry: float
    k_stop: float
```

**R9 (wall-clock rule):** the integers 7, 24, 43, 78 (bars-per-anything) must not appear anywhere in `indicators.py`/`engine.py` logic. All window and time logic is **timestamp arithmetic with the timedeltas above**; bar counts are only ever an *output* (`len(window)`), never an input. Test **T-R9** greps the two files for those literals in code (comments excluded) and asserts absence. This is the mechanism that makes one code path serve both intervals (PLAN §2.1).

## 6. Data contracts (exact; validate with `contracts.py`)

`contracts.py` exposes `assert_raw_bars(df, interval)`, `assert_clean_bars(df, interval)`, `assert_session_table(df)` — each raises `ContractError` with a precise message. Call them at every module boundary (cheap; frames are small).

**C1 — Raw bar frame** (output of `fetch`, input to `clean`):
- `pd.DataFrame`; index `pd.DatetimeIndex`, **tz-aware `America/New_York`**, name irrelevant, timestamps = **bar START**.
- Columns exactly: `open, high, low, close, volume` — all `float64`. Prices USD/share; volume shares.
- Normalization performed by `fetch` before saving (see §7.1): flatten MultiIndex columns, lower-case names, drop `Adj Close`/`Dividends`/`Stock Splits` if present, cast to float64, `tz_convert(TZ)` (if the index is tz-naive: **raise**, never localize by guess).

**C2 — Clean bar frame** (output of `clean`, the strategy's input): C1 plus, in this order:
- `close_time` (`datetime64[ns, America/New_York]`): bar end = `start + NOMINAL[interval]`, clamped to that session's `close_time` from C3 (this gives the 15:30 1h bar its true 30-minute span — PLAN §0).
- `duration_hours` (`float64`): `(close_time − start) / 1h`. Never the nominal constant.
- `session_date` (`datetime64[ns]`, tz-naive, normalized to midnight): the ET calendar date of `start`.
- Index strictly increasing, unique; every row passes the §7.2 validity rules (invalid rows are *dropped*, becoming "missing bars" — never filled, **R4**).

**C3 — Session table** (output of `clean`, one row per session date):
- Index: `session_date` as in C2. Columns:
- `open_time`, `close_time` (tz-aware ET): `open_time` = 09:30 that date. `close_time` = 16:00 if any bar starts ≥ 13:00, else 13:00 (D-018f; on full regular sessions this is exactly right, on defective ones it is best-effort and unused because they are not tradeable).
- `n_bars` (int64), `expected_bars` (int64: count of the expected-start grid, §8.1), `is_half_day` (bool: bar starts match the half-day grid exactly), `is_defective` (bool: not half-day and missing > `SESSION_MISSING_EXCLUDE_FRAC` of expected), `tradeable` (bool) = **full regular complement present AND not half-day AND not defective**. (Sessions with a few missing bars remain in the data and are handled causally per **R2b**; `tradeable=False` sessions are never entered at all.)

**C4 — `resolved_windows.json`** (written once by `resolve`): keys `generated_at_utc`, `raw_file_sha256` (map), and per test (`A`, `B`): `window_start`, `window_end`, `train_start`, `train_end`, `holdout_start`, `holdout_end` (ISO dates, inclusive), `blocks` (list of `{start, end}` — 5 for A, 3 for B), `n_sessions` per segment. All derived by §7.3 rules; nothing hand-entered.

**C5 — `Trade`** (frozen dataclass, `engine.py`): `direction` (+1 long / −1 short), `entry_signal_time`, `entry_time`, `entry_price`, `shares` (float, fractional OK), `entry_notional` (USD), `exit_signal_time` (None for stop/MOC), `exit_time`, `exit_price`, `exit_reason` (`"target" | "stop" | "moc"`), `gross_pnl`, `costs`, `net_pnl` (USD), `session_date`. Invariants: `entry_time > entry_signal_time`; `exit_time ≤ session close`; `costs = (entry_notional + |exit_price·shares|) · cost_bps · 1e-4`.

**C6 — `BacktestResult`** (`engine.py`): `trades: list[Trade]`; `daily: pd.DataFrame` indexed by `session_date` covering **every** session in the input (flat days included — **R10a**) with columns `equity_close` (USD, marked at session close), `ret` (float, `equity_close / prev − 1`, first day vs `INITIAL_EQUITY`), `realized_pnl`, `n_entries` (int), `halted` (bool); `params: Params`; `cost_bps: float`.

**C7 — `MetricRow`**: plain `dict` with keys exactly `total_return, sharpe, sortino, max_drawdown, win_rate, avg_trade_bps, median_trade_bps, turnover, exposure, n_trades, n_days` (floats; `nan` where undefined, e.g. Sharpe with zero variance; `win_rate`/trade stats `nan` when `n_trades == 0`).

**C8 — `frozen_params_test{A|B}.json`**: `params` (`k_entry`, `k_stop`), `selected_at_utc`, `selection_inputs_hash` (sha256 of the walk-forward grid results file), `resolved_windows_hash`, `config_snapshot` (the §5 constants). Written by `walkforward`, read by `final_eval`.

**C9 — `FETCH_MANIFEST.json`**: per leg — `interval`, `requested_period`, `rows`, `first_ts`, `last_ts`, `sha256` of the parquet; plus `fetched_at_utc`, `fetched_at_et`, `yfinance_version`, `pandas_version`.

## 7. Module specifications

Type aliases used below: `Bars = pd.DataFrame` (C2), `Sessions = pd.DataFrame` (C3), `Test = Literal["A","B"]`, `Interval = Literal["1h","5m"]`.

### 7.1 `fetch.py` — the only network module

```python
def download_leg(interval: str) -> pd.DataFrame
    # yf.download(TICKER, interval=interval, period=FETCH_PERIODS[interval],
    #             auto_adjust=AUTO_ADJUST[interval], prepost=False, repair=False,
    #             actions=False, progress=False)
    # then normalize to C1 (C1 lists the steps). Raises FetchError on empty/malformed result.

def fetch_all() -> None
    # Refuses (FileExistsError, clear message) if MANIFEST_PATH exists.  [R6-adjacent: fetch-once]
    # Downloads 5m, 1h, 1d; writes data/raw/spy_{interval}_raw.parquet; writes C9 manifest.
    # Prints row counts + first/last timestamps for the human log.
```

Judgment calls pre-resolved: (a) raw parquet filenames are `spy_5m_raw.parquet`, `spy_1h_raw.parquet`, `spy_1d_raw.parquet` — resolved dates go in the *manifest/resolved-windows*, not filenames (stable paths for config); PLAN §3.6's `<resolved-…>` naming is satisfied by the manifest record. (b) If the 1d frame lacks an `open` column post-normalization, abort — the benchmark needs day-1 open (D-018j). (c) Drop the in-progress last bar: if `fetched_at_et` falls within 09:30–16:00 of the last bar's session date, drop that session's last bar (spec §3.5.4); fetching outside market hours makes this a no-op.

### 7.2 `clean.py`

```python
def clean_leg(raw: pd.DataFrame, interval: Interval) -> tuple[Bars, Sessions]
```

Row-validity rules (apply in order; a failing row is **dropped** and counted per session): timestamp outside 09:30–16:00 ET → drop silently (pre/post remnant); duplicate timestamp → keep last; any of `open/high/low/close/volume` NaN, `volume == 0`, `high < low`, any price ≤ 0 → drop (row becomes a *missing bar*). Then: anomaly scan (|close/close.shift − 1| > 5% within a session, or bar range > 10× session median range) → **do not drop**; write `reports/anomalies_{interval}.csv` and `raise AnomalyError` telling the operator to inspect and record the disposition in `HANDOFF.md` (spec §3.5.8 — a human decision, not code's). Build C3 per §6; derive `close_time`/`duration_hours`/`session_date` per C2. Assert: no split inside the window — daily `close/close.shift` never < −40% (spec §3.5.9).

### 7.3 `resolve.py`

```python
def resolve_windows(bars_5m: Bars, sess_5m: Sessions, bars_1h: Bars, sess_1h: Sessions) -> dict   # C4
def split_and_quarantine(resolved: dict, bars: Bars, sess: Sessions, test: Test) -> None
    # writes data/clean/test{X}_{segment}.parquet for train + per-block,
    # and data/holdout/test{X}_holdout.parquet  (the ONLY writer of data/holdout/)
```

Resolution rules — implement literally (PLAN §3.2 step 2), where "session" below means **complete regular session** (`tradeable == True` in C3):

1. Test B window = first..last tradeable session in the 5m leg. Abort if `n_B < MIN_SESSIONS_B`.
2. Test A end = **last 1h session date strictly before** B's first session date. Test A window = all tradeable 1h sessions ≤ that end. Abort if `n_A < MIN_SESSIONS_A`.
3. Splits over the **ordered list of tradeable sessions** (not calendar days): A hold-out = last `round(HOLDOUT_FRACTION_A · n_A)` sessions; A train = the rest, partitioned into `N_BLOCKS_A` contiguous blocks with sizes as equal as possible, **earlier blocks absorb the remainder** (sizes = `n//K + (1 if i < n%K else 0)`). B train = first `ceil(n_B/2)` sessions; B hold-out = last `floor(n_B/2)`; B train partitioned into `N_BLOCKS_B` blocks by the same rule.
4. Write C4; **print a ready-to-paste `HANDOFF.md` entry** with every resolved date (spec §3.2 step 3 — the operator must append it before running step 03; `walkforward.py` checks `resolved_windows.json` exists and refuses otherwise).

Ingestion asserts (**R5**, fail loudly): `max(testA session_date) < min(testB session_date)`; segments within a test are pairwise disjoint and their union equals the window exactly; every bar written to a segment file has `session_date` inside that segment.

Truncation rule: the 1h *clean* dataset used anywhere downstream is the one ≤ Test A end. `split_and_quarantine` simply never writes post-carve 1h bars to any segment file; `loader` reads only segment files, so post-carve 1h data is unreachable by construction (raw keeps Yahoo's full return, per PLAN §3.2).

### 7.4 `loader.py`

```python
def load_segment(test: Test, segment: str, *, allow_holdout: bool = False) -> tuple[Bars, Sessions]
    # segment ∈ {"train", "block:1".."block:K", "holdout"}
    # segment == "holdout" and not allow_holdout  →  raise HoldoutQuarantineError   [R6]
def load_benchmark_daily() -> pd.DataFrame     # adjusted 1d frame, C1-normalized
```

Only `final_eval.py` passes `allow_holdout=True`, and only after its own preconditions (§7.9). The session table returned is filtered to the segment's dates.

### 7.5 `indicators.py` — pure, per-session

```python
def add_indicators(session_bars: Bars) -> pd.DataFrame
    # input: ONE session's rows (caller groups by session_date — R3).
    # returns a copy with added columns:
    #   vwap        float64, USD   — cumulative Σ(tp·vol)/Σ(vol), tp=(high+low+close)/3, includes current row
    #   sigma_hr    float64        — per-√hour Parkinson vol over W(T) (below); NaN if not computable
    #   z           float64        — ((close − vwap)/vwap) / sigma_hr; NaN if sigma_hr is NaN or 0
    #   data_ok     bool           — warm-up satisfied AND session complete through this bar (R2b)
```

Formulas, exactly (PLAN §4.1): at row t with `T = close_time[t]`, `W(T)` = rows `b` with `start_b ≥ max(session_open, T − VOL_LOOKBACK)` **and** `close_time_b ≤ T`. `sigma_hr = sqrt( mean_b( ln(high_b/low_b)² / (4·ln2 · duration_hours_b) ) )` over `W(T)`, defined only when `len(W) ≥ MIN_SIGMA_OBS`. `data_ok[t]` = (`T − open_time ≥ WARMUP`) AND (every expected-grid start from session open through `t` is present — §8.1). `z` is computed whenever `sigma_hr` is defined and > 0 — **including when `sigma_hr < VOL_FLOOR_HOURLY`** (the floor gates *entries*, not z; otherwise a glitch bar would reset crossing state — D-018b).

**R2 (no lookahead in indicators):** every column at row t is a function of rows `0..t` only. No `.shift(-1)`, no whole-frame ops that see the future. Proven by **T-prefix**: for a synthetic session, `add_indicators(bars.iloc[:i+1]).iloc[i]` equals `add_indicators(bars).iloc[i]` for every i (exact equality; this property test catches any accidental future dependence).
**R3 (session isolation):** `add_indicators` receives one session and must not accept/reference anything else. Callers use `bars.groupby("session_date")`. Proven by **T-gap**: indicators for session D are bit-identical whether or not session D−1 exists in the source frame, even when D−1 has 10× volatility.

### 7.6 `engine.py` — the state machine (signals + execution together, by design)

Signal rules and execution state share one state machine on purpose (position, `z_prev`, entry counter, halt flag interact); splitting them into two modules invites double-bookkeeping bugs. Public surface:

```python
def run_backtest(bars: Bars, sessions: Sessions, params: Params,
                 cost_bps_per_side: float = COST_PER_SIDE_BPS,
                 initial_equity: float = INITIAL_EQUITY) -> BacktestResult
```

Per session (skip `tradeable == False` sessions entirely — they still produce a flat `daily` row), iterate bars `i = 0..n−1` in **exactly this phase order** (PLAN §6.1):

1. **Open phase** (at `bars.open[i]`): execute the pending order scheduled at the previous close, if any — entry (buy/sell `shares = equity_now / open_price`) or exit (`reason="target"`). Fill price = the open, costs applied per **R7**.
2. **Stop phase** (within bar i, only if a position is open — including one opened in phase 1 of this same bar): LONG — if `open[i] ≤ stop_price`: fill at `open[i]`; elif `low[i] ≤ stop_price`: fill at `stop_price`. SHORT mirrored with `open/high ≥`. `stop_price = entry_price · (1 − direction · k_stop · sigma_entry)` where `sigma_entry` is `sigma_hr` **from the entry's signal row**, not recomputed (D-018 note). Stops never fill better than the stop price (**R8**).
3. **Close phase** (at `close_time[i]`, the decision time T):
   - If `i == n−1`: MOC — close any open position at `close[i]`, `reason="moc"`; compute nothing further this session. (MOC is a sanctioned same-bar fill: time-triggered, pre-committed — **R8**.)
   - Else, with `row = indicators[i]`:
     a. **Exit check** (position open, `z` defined): LONG exits if `z ≥ 0`, SHORT if `z ≤ 0` → schedule exit for bar i+1's open. If `z` is NaN (data hole / σ̂ undefined), skip the check — stop and MOC still protect the position (D-018a).
     b. **Entry check** (only if: no position open **and no exit was just scheduled** — collision rule, exits take precedence and the entry signal is *discarded*, PLAN §4.3): entry signal = crossing per §4.3 using `z_prev` = most recent *defined* z earlier this session (`None` → level entry allowed). Gates, all must pass: `data_ok[i]`; `sigma_hr ≥ VOL_FLOOR_HOURLY`; `entries_today < MAX_ENTRIES_PER_SESSION`; not `halted`; and **cutoff**: `bars.index[i+1] ≤ session_close − ENTRY_CUTOFF_BEFORE_CLOSE` (the *fill* time is what's constrained — F4).
     c. Update `z_prev` if `z` is defined; update `halted` = (realized session P&L ≤ `MAX_DAILY_LOSS_FRAC · equity_at_session_open`) (D-018e).
4. **Session end:** record `equity_close`, reset all per-session state (`z_prev`, counters, halt, pending orders — a pending order at session end is impossible by construction since the last decision is MOC, but assert it).

Accounting: equity compounds across sessions and blocks *within one `run_backtest` call*; every evaluation run (each block run, each hold-out run) is a **fresh call starting at `INITIAL_EQUITY`** — concatenate *returns*, never equity, across runs (**R10b**, PLAN §7.2 note). `shares = equity_now / fill_price` (100% notional, F9). `net_pnl = direction · (exit − entry) · shares − costs`.

**R1 (the master timing rule):** the only fills at a bar's own close are MOC; every other fill happens at a *later* bar's open (entries/targets) or intra-bar at a pre-set stop price. `run_backtest` ends with a ledger self-check asserting: for every trade, `entry_time == some bar start > entry_signal_time`; `exit_reason != "moc"` implies `exit_time > entry_time` and (`"target"` → exit_time is a bar start strictly after the exit signal's close). Tests **T1–T5** (§9) prove each clause on synthetic sessions.

### 7.7 `benchmark.py`

```python
def buy_and_hold(daily_adj: pd.DataFrame, session_dates: pd.DatetimeIndex,
                 cost_bps_per_side: float, initial_equity: float) -> pd.DataFrame
    # returns DataFrame indexed by session_date with columns equity_close, ret
```

Construction (D-018j, from the auto-adjusted 1d frame — dividends included, PLAN §8.3): entry on the first session date at that day's **adjusted open**, paying `cost_bps` once: `E(d0) = initial · (1 − c) · adj_close(d0)/adj_open(d0)`; thereafter `E(d) = E(d−1) · adj_close(d)/adj_close(d−1)`; on the final date apply `(1 − c)` once more. `ret` from the same path (day 0's return is vs `initial`). If any strategy session date is missing from the daily frame: **raise** (data defect, never interpolate).

### 7.8 `metrics.py`

```python
def compute_metrics(daily: pd.DataFrame, trades: list[Trade] | None,
                    sessions: Sessions | None) -> dict          # C7
def sharpe_diff_ci(strat_ret: pd.Series, bench_ret: pd.Series,
                   n: int = BOOTSTRAP_N, seed: int = SEED) -> tuple[float, float]  # optional, stationary bootstrap, 90% CI
```

Formulas exactly as PLAN §8.1 (they are restated there with definitions — implement literally): Sharpe `mean/std(ddof=1)·√252` (NaN if std==0 or n<2); Sortino `mean/√(mean(min(r,0)²))·√252`; MDD `min(E/cummax(E) − 1)`; `avg_trade_bps = net_pnl/entry_notional · 1e4` averaged; turnover = mean over days of `(entry+exit notional that day)/equity at session open`; exposure = Σ(held bar durations)/Σ(session durations) over the window (from trades + session table). **R10a:** the input `daily` must cover every session in the window (engine guarantees it); `compute_metrics` asserts `n_days == len(sessions)` when sessions are provided — flat days count (memory: `include-flat-days-in-sharpe`).

### 7.9 `walkforward.py` and `final_eval.py`

```python
# walkforward.py
def evaluate_grid(test: Test) -> pd.DataFrame
    # rows = combo × block; cols: k_entry, k_stop, block, sharpe, n_trades,
    # trades_per_td, avg_trade_bps, turnover; plus per-(combo,block) daily returns cached to parquet
def select_params(grid: pd.DataFrame, blocks: list[int]) -> Params | None
    # eligibility: n_trades ≥ ELIG_MIN_TRADES_PER_BLOCK in EVERY listed block
    #              AND mean trades_per_td ≥ ELIG_MIN_TRADE_RATE_PER_TD
    # choose by sort key (ascending):
    #   (−median_sharpe, −min_sharpe, mean_turnover, k_entry, k_stop)   ← k_stop is D-018d
    # returns None if nothing eligible
def honesty_curve(test: Test) -> tuple[pd.Series, dict]
    # for block i ≥ 2: params_i = select_params(grid, blocks 1..i−1);
    # if None → contribute ZERO returns for block i and flag it (D-018c);
    # else append cached daily returns of params_i on block i.  Concatenated series + per-block log.
def run_walkforward(test: Test) -> None
    # requires resolved_windows.json; runs grid; honesty curve; gates
    # (curve sharpe > GATE_MIN_WF_SHARPE and trade rate ≥ GATE_MIN_TRADE_RATE_PER_TD);
    # if gates pass: final selection over ALL blocks → writes C8 frozen params;
    # if not: writes reports/walkforward_test{X}.md with GATES FAILED and does NOT write frozen params.
```

```python
# final_eval.py
def run_final_eval(test: Test, *, exploratory: bool = False) -> None
```
Preconditions, in order, each aborting with a precise message: `resolved_windows.json` exists; frozen params C8 exists (else "gates not passed — hold-out stays sealed"); `FINAL_RESULT_TMPL` does **not** exist (else "hold-out already spent — one-shot" — rerun only with `exploratory=True`, which writes a separate file whose every heading says `EXPLORATORY`, per PLAN §7.4). Then: `load_segment(test, "holdout", allow_holdout=True)`; one `run_backtest` at base cost + one at each sensitivity cost; benchmark over the same dates; metrics; verdict:

```python
def verdict(strat: dict, bench: dict) -> str
    # "INCONCLUSIVE" if strat["n_trades"] < POWER_FLOOR_TRADES  (checked FIRST, mechanically)
    # "PASS" if sharpe > bench sharpe AND total_return > 0
    # else "FAIL"                                   (PLAN §8.5, judged at base cost only)
```

### 7.10 `report.py`

`side_by_side(strat: dict, bench: dict) -> pd.DataFrame` (rows = C7 metrics, cols = strategy/benchmark); formatting rule: **every risk-adjusted number renders with its n** — `f"{sharpe:.2f} [n={n_trades}]"` (PLAN §8.2 reporting rule). `overall_verdict(a: str, b: str) -> str` implements the PLAN §8.5 lattice verbatim. Writes `reports/final_report.md` with: per-test tables (base + sensitivity rows), selected params of both tests side by side, verdicts, and the walk-forward context tables.

## 8. Session/timeframe handling — code-level rules

1. **Expected-start grid** (used for completeness checks and C3): starts = `09:30 + k·NOMINAL[interval]` for `k = 0,1,2,…` while `start < session_end_candidate`, where the candidate is 16:00 (regular) or 13:00 (half-day). One formula yields 7/78 (regular) and 4/42 (half-day) starts for 1h/5m — do not hard-code those counts (**R9**).
2. **Durations:** `close_time = min(start + NOMINAL, session close_time)`; `duration_hours` from timestamps. The 15:30 1h bar gets 0.5h; σ̂ divides by *actual* duration (memory: `spy-hourly-bar-anatomy`).
3. **Warm-up:** armed only when `close_time[t] − 09:30 ≥ 2h` — i.e. first possible decision 11:30 ET *at any interval*, first possible entry **fill** 11:30 (the next bar starts 11:30 at both intervals). Test **T6** asserts this equality across intervals.
4. **Overnight gap:** nothing spans it — guaranteed by R3 (per-session groupby) plus the W(T) definition clipping at `session_open`. There is no "previous close", no gap feature, no cross-day rolling anywhere. Any pandas `rolling`/`cumsum` call outside a single-session frame is a bug (memory lesson `pandas-rolling-spans-sessions`).
5. **End of day:** MOC at the final bar's close (= official close). Assert after every session: position is None. Assert globally: no `Trade` has `exit_time` on a different `session_date` than `entry_time`.
6. **Entry cutoff:** compare the *next bar's start* (the would-be fill time) against `session close_time − 1h`, using C3's per-session close (handles any future half-day policy change for free; today half-days are excluded anyway).

## 9. Leakage-critical rules → the tests that prove them

Test files live in `tests/`; **all use `factories.py` synthetic sessions — no network**. Factories: `make_session(date, interval, prices=..., vols=..., holes=[...]) -> Bars` and `make_dataset(sessions) -> (Bars, Sessions)` building exact expected grids.

| Rule | Spec source | Test (file::name) | What it asserts |
|---|---|---|---|
| R1 next-open execution | PLAN §10.1 | `test_engine_timing.py::test_signal_bar_n_fills_bar_n1_open` | plant a crossing at bar k; the fill's time == start of bar k+1 and price == open[k+1] |
| R1 no same-bar close fills | §10.1 | `::test_no_fill_at_signal_close_except_moc` | ledger scan on a busy synthetic session: only `moc` trades fill at a bar close |
| R1/R8 MOC correctness | §4.4.3 | `::test_moc_final_close_no_overnight` | forced flat at last close; no trade spans sessions; MOC price == final close |
| R8 stops intra-bar | §4.4.1 | `test_engine_exits.py::test_stop_fills_at_stop_price` / `::test_gap_through_fills_at_open` / `::test_stop_never_better_than_stop` | the three stop clauses, long and short |
| R8 target next-open | §4.4.2 | `::test_target_zcross_exits_next_open` | z crosses 0 at bar k ⇒ exit at open[k+1], reason "target" |
| collision | §4.3 | `::test_exit_precedence_entry_discarded` | z jumps across 0 and −k in one bar: exit executes, entry does NOT queue |
| R2 indicator causality | §10.1 | `test_indicators.py::test_prefix_invariance` | per-row equality between prefix-computed and full-session indicators |
| R3 gap isolation | §5.1 | `test_indicators.py::test_prior_session_cannot_affect_today` | delete/mutate session D−1 → session D indicators bit-identical |
| warm-up | §4.2/F2 | `test_engine_timing.py::test_first_entry_fill_1130_both_intervals` | earliest fill timestamp == 11:30 ET on 1h AND on 5m for the same price pattern |
| R2b missing bars | §3.5.6 | `test_indicators.py::test_hole_unarms_from_hole_onward` | hole at 10:15 ⇒ `data_ok` False for all later bars that session; earlier bars unaffected |
| vol units | §4.1 | `test_indicators.py::test_parkinson_hourly_scale_interval_invariant` + `::test_1530_bar_uses_half_hour` | same wall-clock vol ⇒ same σ̂ scale at 1h and 5m; Δ=0.5 for the 15:30 bar |
| z worked example | §2.4 | `test_indicators.py::test_z_worked_example` | VWAP 600.00, close 597.60, σ̂ 0.0032 ⇒ z == −1.25 |
| crossing semantics | §4.3 | `test_engine_timing.py::test_crossing_no_refire_and_level_first_armed` | level entry only when z_prev undefined; no re-entry while z stays beyond −k |
| cutoff | F4 | `::test_entry_cutoff_blocks_1530_fill_on_1h` | 1h signal at 15:30 close is not filled; 14:30 fill is |
| R5 split boundaries | §3.4 | `test_resolve_splits.py::test_A_end_strictly_before_B_start` / `::test_segments_disjoint_and_cover` / `::test_proportions_odd_even` | carve; partition exact; `round/ceil/floor` block math incl. odd n |
| R6 quarantine | §7.4 | `test_loader_quarantine.py::test_holdout_requires_flag` + `test_final_eval.py::test_refuses_without_frozen_params` / `::test_one_shot_marker` / `::test_exploratory_label` | the governance mechanics, mechanically |
| R7 costs | §6.3 | `test_costs.py::test_cost_per_side_on_notional_long_and_short` | net == gross − 1bp·(entry+exit notional); sign correct for shorts; sensitivity reruns differ only by costs |
| R10a flat days | §6.4 | `test_metrics.py::test_flat_days_included_as_zero` | adding a no-trade session changes n_days and Sharpe denominator |
| R10b fresh equity | §7.2 | `test_walkforward.py::test_blocks_start_fresh_concat_returns` | block 2's result independent of block 1's P&L |
| benchmark | §8.3 | `test_benchmark.py::test_costs_both_ends_and_dividend_series` | entry at adj open with cost, exit cost at end; missing date raises |
| selection rule | §7.2 | `test_walkforward.py::test_selection_deterministic_tiebreaks` | fixtures forcing each tiebreak level incl. k_stop |
| honesty curve | §7.2 | `::test_prefix_only_selection` | a combo dominant only in block i is never chosen *for* block i |
| risk rails | F7/F8 | `test_engine_risk.py::test_daily_halt_blocks_entries_not_exits` / `::test_max_entries_per_session` | halt semantics (realized, vs session-open equity); cap==4 |
| R9 wall-clock | §2.1 | `test_config_contracts.py::test_no_bar_count_literals_in_strategy_code` | source scan of indicators.py/engine.py |

## 10. Build order — milestones, each one commit, each independently testable

Leakage-critical logic is built and tested **before** anything that could hide it (data plumbing, orchestration). Network comes second-to-last.

| M | Content | Definition of Done (all must hold before commit) |
|---|---|---|
| M0 | git init + `main` baseline commit of docs + `.gitignore`; branch `feature/backtest-impl`; venv; `requirements.txt`; package skeleton with empty modules; `pytest -q` runs (0 tests) | repo on branch; `pip freeze` matches pins; committed |
| M1 | `config.py`, `contracts.py` | contract asserts raise on: naive tz, wrong columns, non-monotonic index; `test_config_contracts.py` passes incl. T-R9 scan (trivially, files near-empty) |
| M2 | `tests/factories.py` | factories build exact expected grids for 1h/5m, regular + half-day + holes; factory self-tests pass |
| M3 | `indicators.py` | T-prefix, T-gap, vol-units, worked-example, hole tests pass |
| M4 | `engine.py` | all `test_engine_*` + `test_costs.py` pass (the heart of the build — do not proceed with any failure or any `xfail`) |
| M5 | `metrics.py`, `benchmark.py` | `test_metrics.py`, `test_benchmark.py` pass |
| M6 | `clean.py`, `resolve.py`, `loader.py` | `test_clean_sessions.py`, `test_resolve_splits.py`, `test_loader_quarantine.py` pass — all on synthetic frames |
| M7 | `fetch.py` + `scripts/01_fetch.py`, `scripts/02_resolve_and_split.py` | `test_fetch_smoke.py` (marked `@pytest.mark.network`, run manually once) passes; **operator runs 01 then 02 once**, commits `data/raw/*` + manifest + resolved windows + the HANDOFF entry with resolved dates |
| M8 | `walkforward.py` + `scripts/03_walkforward.py` | `test_walkforward.py` passes on synthetic blocks; then run for real: Test A, Test B; commit reports + (if gates pass) frozen params |
| M9 | `final_eval.py`, `report.py` + scripts 04–05 | `test_final_eval.py` passes on synthetic; then run **once per test** for real; commit `reports/` |
| M10 | end-to-end synthetic integration test (`test_e2e_synthetic.py`: 30 fabricated sessions through resolve→split→walkforward→final_eval with known planted edge) + `README.md` (runbook: venv, pytest, scripts 01–05 in order, what each writes) | full suite green in one `pytest -q`; README complete |

Global DoD applying to every milestone: no TODOs; no module imports from a later milestone; every public function has the docstring contract from §7; new constants only in `config.py`.

## 11. Error / edge handling (required behavior, exhaustive)

| Condition | Required behavior |
|---|---|
| yfinance returns empty/malformed frame | `FetchError`, nothing written, manifest untouched |
| fetch attempted when manifest exists | refuse with message; no overwrite path except manual deletion (logged in HANDOFF) |
| tz-naive index anywhere | raise `ContractError` — never guess a localization |
| duplicate timestamps | keep last (spec §3.5.3), then assert strictly increasing |
| NaN / zero-volume / high<low / price≤0 row | drop row ⇒ becomes missing bar; never ffill (**R4**) |
| missing bar(s) in a session | session stays; `data_ok` False from the hole onward that session (entries blocked); take-profit checks skipped while z undefined; stop + MOC always live (D-018a) |
| session missing > 20% of expected bars | `tradeable=False`, logged; excluded from trading; still a flat day in `daily` |
| half-day session | `tradeable=False` (F11), detected from data (13:00-grid match), never from a holiday list |
| anomaly scan hit (§7.2) | write CSV, raise; operator inspects, logs disposition in HANDOFF, adjusts nothing silently |
| benchmark daily frame missing a strategy session date | raise (defect); never interpolate |
| `n_A < 250` or `n_B < 20` tradeable sessions at resolve | abort resolve with message (sanity floor, D-018i) |
| no combo eligible in final selection | walk-forward reports **GATES FAILED / family fails in-sample**; frozen params NOT written; hold-out stays sealed (PLAN §7.2 rule 3) |
| no combo eligible on an honesty-curve prefix | contribute zero returns for that block + flag in report (D-018c) |
| hold-out result file already exists | refuse; `--exploratory` writes separately, labeled EXPLORATORY everywhere (PLAN §7.4) |
| hold-out n_trades < 30 | verdict INCONCLUSIVE — a normal outcome, not an error (PLAN §8.2) |
| σ̂ == 0 (flat window) | z undefined ⇒ no entry signal; floor comparison unreachable — natural handling |
| whole dataset yields zero tradeable sessions | abort with message at clean/resolve |

## 12. Runbook (for the operator, after M10)

```
.venv\Scripts\Activate.ps1
python -m pytest -q                       # must be fully green
python scripts\01_fetch.py                # ONCE, outside 09:30–16:00 ET
python scripts\02_resolve_and_split.py    # prints HANDOFF entry → append it to HANDOFF.md, commit
python scripts\03_walkforward.py --test A
python scripts\03_walkforward.py --test B # commit reports (+ frozen params if gates pass)
python scripts\04_final_eval.py --test A  # ONCE; only if frozen params exist
python scripts\04_final_eval.py --test B  # ONCE
python scripts\05_report.py               # reports/final_report.md; commit
```

## 13. Spec ambiguities resolved here (details in HANDOFF.md D-018)

a. "Missing bar in the lookback" includes the **VWAP window** (session-to-date), so a hole un-arms every later decision that session; exits degrade gracefully (target skipped while z undefined; stop/MOC always active).
b. The vol floor gates **entries only**; z stays defined and `z_prev` updates (a glitch bar must not reset crossing state).
c. Honesty-curve prefix with no eligible combo contributes **flat (zero) returns** for that block, flagged.
d. Selection tie-break extended with a final `k_stop` ascending term (spec's list could still tie).
e. Daily-loss halt base = **equity at session open**, realized P&L only.
f. `close_time` derivation: 16:00 unless no bar starts ≥ 13:00, then 13:00; durations clamp to it.
g. Frozen raw parquet + manifest + resolved windows are **committed to git** (they are the reproducibility record).
h. One-shot hold-out enforced mechanically: result-file marker + loader flag + frozen-params precondition.
i. Resolve sanity floors: ≥250 (A) / ≥20 (B) tradeable sessions, else abort.
j. Benchmark day-1 entry at the **adjusted open** with one-side cost; final day one-side cost.
k. Signals and execution live in **one module** (`engine.py`) — one state machine, one source of truth.
l. Raw files use stable names (`spy_1h_raw.parquet`); resolved dates live in the manifest/resolved-windows, not filenames.
