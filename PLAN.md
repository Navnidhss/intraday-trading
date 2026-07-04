# PLAN.md — Design Specification: Interval-Agnostic Intraday VWAP-Reversion Strategy on SPY

**Status:** v1.1 — approved design, ready for implementation.
**Date written:** 2026-07-04 (Saturday; last completed US trading day = Thursday 2026-07-02). v1.1 same day: window dates changed from pinned calendar values to a pre-registered derivation rule resolved at fetch time, because the user deferred the implementation start past the original fetch deadline — see `HANDOFF.md` D-016.
**Audience:** an implementer model and a reviewer model with **zero access** to the design conversation. This file is the source of truth. Architectural decisions and their history live in `HANDOFF.md`. Transferable lessons live in `memory [FABLE ONLY]/` (indexed by `MEMORYSYSTEM.md`).
**Scope:** design only. This document contains no implementation code and pre-registers every evaluation decision so that results cannot be quietly reshaped after the fact.

---

## 0. Glossary — terms as used in THIS design

Read these first; every later section depends on them.

- **Session / RTH:** one regular-trading-hours day for US equities, 09:30:00–16:00:00 America/New_York. Pre/post-market data is excluded everywhere (`prepost=False`).
- **Session close:** the official 16:00 ET close (earlier on half-days; see §5.4). Where a rule says "session close," it means *that day's actual* close, inferred from data, never a hard-coded 16:00.
- **Bar:** one OHLCV candle. yfinance intraday timestamps are the bar **start** time, timezone-aware. A bar with start `s` and actual duration `Δ` **closes** at `s+Δ`. US-equity 1h bars are anchored to the 09:30 open: starts 09:30, 10:30, …, 15:30 — 7 bars per regular session, and **the last "1h" bar (15:30) is only 30 minutes long**. 5m bars: starts 09:30, 09:35, …, 15:55 — 78 per regular session. All duration math MUST use actual `Δ`, never the nominal interval.
- **Decision time `T`:** the close time of a just-completed bar. All signals are computed at decision times, using only bars fully completed at `T`.
- **Wall-clock parameter:** a parameter whose value is a duration or time-of-day (e.g. "2 hours", "session close − 60 min"), never a bar count. At runtime each wall-clock value resolves to a different number of bars per interval (2h = 2 bars at 1h, 24 bars at 5m). This is the mechanism that lets one strategy definition run unchanged on both test intervals.
- **Armed:** a decision time `T` is *armed* when the current session already contains at least the warm-up amount (2h) of completed same-session bars, with none missing (§4.2). Entries may only fire at armed decision times.
- **Warm-up:** the span at the start of each session during which decision times are not armed because the lookback is not yet satisfied by same-session data. Here: the first 2 hours → the first armed decision time is 11:30 ET on **both** intervals.
- **Round trip:** one entry fill followed by the fill that returns the position to flat (position size is all-in/all-out, so every trade is exactly one entry fill + one exit fill).
- **Hold-out (a.k.a. OOS slice):** a calendar segment of data used **exactly once**, at final evaluation, with parameters already frozen. Never used for tuning, gating, plotting, or "just checking."
- **Disjoint hold-out:** the requirement that Test A's hold-out and Test B's entire window cover **non-overlapping calendar periods**, so the two tests are evidence about different days, not the same days at two resolutions.
- **Walk-forward validation:** parameter selection inside the training segment performed so that each evaluation block is scored by parameters chosen only from earlier blocks (§7.2). In this design it simplifies legitimately because the strategy holds no cross-day state.
- **Net:** after transaction costs (§6.3). Every reported performance number in this project is net unless explicitly labeled gross.
- **MOC:** market-on-close — an order committed before the close that fills at the official closing print.
- **B&H:** buy-and-hold benchmark — long SPY continuously across the same evaluation window, net of costs, dividends included (§8.4).
- **bp:** basis point, 0.01%.
- **td:** trading day(s).

---

## 1. Strategy Overview & Rationale

### 1.1 One-paragraph summary

**"VWAP Reversion":** a symmetric intraday mean-reversion strategy on SPY. At each completed bar after a 2-hour same-session warm-up, compute how far price is stretched from the session's volume-weighted average price, normalized by recent realized volatility expressed in per-√hour units (a *z-score in hourly sigmas*). When the stretch crosses beyond a threshold, fade it (buy when stretched down, sell short when stretched up) at the next bar's open. Exit when price crosses back through VWAP, or at a volatility-scaled stop, or — unconditionally — flat at the session close via MOC. No overnight positions, ever.

### 1.2 Why mean reversion (and not momentum / breakout)

1. **The pre-registered power floor forces it.** §8.2 requires ≥ 30 out-of-sample round trips per test. Test B's hold-out is only ~18–20 trading days (a hard consequence of yfinance's 60-day cap on 5m data; exact count fixed by the §3.2 resolution). A one-signal-per-day family — opening-range breakout, first-hours momentum — tops out around 10–18 OOS trades there and would be INCONCLUSIVE *by construction*. A multi-opportunity-per-day family is the only way both tests can reach statistical adequacy. This constraint was checked **before** choosing the family, not fitted afterward.
2. **Evidence base.** Short-horizon intraday reversal on broad index ETFs is among the better-documented intraday regularities (index products mean-revert intraday more than single names, partly due to basket/arbitrage flows). Opening-range-breakout evidence concentrates in high-momentum single names and leveraged products, not SPY.
3. **Structural fit with the mandates.** The natural mean-reversion anchor — session VWAP — is **parameter-free** and **resets each session by construction**. That directly serves both the wall-clock mandate (§2) and the no-overnight-gap-spanning mandate (§5) without any extra machinery.

### 1.3 Why SPY (single symbol, stated scope)

- **Survivorship-safe by construction:** a broad-index ETF cannot quietly drop out of the sample the way single names can; no constituent-level survivorship applies to the strategy's own data.
- **Deepest liquidity in US markets** → the cost/slippage model (§6.3) is credible at ~1-cent spreads.
- **Best free-data quality** on yfinance among intraday-liquid instruments.
- **Benchmark coherence:** the mandated benchmark is buy-and-hold of the same symbol; SPY B&H is a meaningful economic alternative.
- **Scope limitation (explicit):** results are evidence about SPY only. Nothing here demonstrates generalization to other symbols. QQQ is the designated drop-in alternative if the user prefers; a QQQ replication is a listed future extension (§11), not part of v1.

### 1.4 Directionality

Long **and** short, fully symmetric (same thresholds both sides). Reasons: doubles trade opportunities (helps the power floor), removes any "side" parameter that could be overfit, and intraday shorts of SPY carry no overnight borrow cost. Per-side statistics are reported as diagnostics only (§8.3); sides cannot be individually enabled/disabled — that would be a hidden parameter.

---

## 2. Parameter Table (wall-clock → bars per interval)

### 2.1 The interval-agnostic mandate, operationalized

Every parameter is defined in wall-clock time, time-of-day, or unitless form. **No parameter is a bar count.** At runtime, wall-clock windows resolve to bars via `bars(W, Δ) = W / Δ` using **actual** bar durations Δ (the 15:30 hourly bar is 0.5h — see §0). Volatility is normalized to **per-√hour** units so thresholds mean the same thing at every interval (§4.1). The identical strategy definition, config included, runs unchanged on 1h and 5m data.

### 2.2 Tunable parameters — exactly 2 (cap: 3)

| # | Parameter | Meaning | Grid (pre-registered) | Units |
|---|-----------|---------|----------------------|-------|
| T1 | `k_entry` | Entry threshold: stretch from VWAP required to fade | {1.00, 1.25, 1.50, 2.00} | hourly sigmas (unitless; no bar mapping needed) |
| T2 | `k_stop` | Stop distance from entry fill | {2.0, 3.0} | hourly sigmas (unitless) |

Grid size = 4 × 2 = **8 combinations**, total. The tuning procedure (§7.2) may select only from this grid.

**Overfitting cap and its justification (mandated call-out):** the cap is **3 tunable parameters; this design uses 2.** Test A's training segment is ~350–370 td; at the expected ≥ 0.25 trades/day floor every combo is scored on ≥ 90 trades (typically several hundred), so an 8-point grid carries low selection risk. Every additional tunable multiplies the grid, thins per-cell evidence, and adds a dimension along which the walk-forward can hallucinate an edge. Few robust parameters over many fragile ones, per the brief.

### 2.3 Fixed parameters (design constants — never tuned)

| # | Parameter | Wall-clock value | @1h bars | @5m bars | Rationale |
|---|-----------|-----------------|----------|----------|-----------|
| F1 | Volatility lookback `L_σ` | 2 hours (same-session only) | 2 bars | 24 bars | Long enough to stabilize the Parkinson estimate, short enough to arm by late morning. Fixed to keep the tunable count at 2. |
| F2 | Warm-up | 2 hours from session open (= `L_σ`) | first decision after 2 bars | after 24 bars | First armed decision time = **11:30 ET on both intervals** (identical wall-clock behavior by construction). |
| F3 | VWAP anchor | session open (09:30 ET) | session-to-date | session-to-date | Parameter-free anchor; resets daily. |
| F4 | Entry cutoff | no entry fill later than session_close − 60 min | last possible entry fill 14:30 | last fill 15:00 | A new position needs time to work; entries in the last hour mostly buy cost drag. (1h's earlier effective cutoff is a resolution consequence, not a parameter difference: the last decision time before the cutoff differs by interval.) |
| F5 | Forced flat | MOC at session close | 16:00 | 16:00 | The no-overnight rule (§5.3). |
| F6 | Take-profit | close crosses session VWAP (z through 0) | — | — | Parameter-free target; see §4.4. |
| F7 | Max daily loss halt | −1.5% of equity, realized, per day → no new entries that day | — | — | ≈ 2–3 consecutive stop-outs. Existing position still managed normally. |
| F8 | Max entries per session | 4 | — | — | Bounds worst-case daily cost churn at 8 bp; rarely binding. |
| F9 | Position size | 100% of current equity, one position at a time, no leverage, fractional shares | — | — | §9.1. |
| F10 | Volatility floor | skip signals when σ̂ < 0.03%/√h | — | — | Data-glitch guard; real SPY hourly vol is ~5–15× this floor. Prevents divide-by-near-zero z-scores. |
| F11 | Half-day sessions | no trading at all | — | — | §5.4. |
| F12 | Transaction cost | 1.0 bp per side (base case) | — | — | §6.3; sensitivity at 0.5 / 2.0 bp. |

**Judgment-call flags for the implementer:** F7, F8, F10 values are safety rails chosen by reasoned judgment, not optimization — do **not** tune them, and do not remove them. If one binds so often that it dominates results (> 5% of sessions), stop and log the anomaly in `HANDOFF.md` instead of adjusting silently.

### 2.4 Unit sanity anchors (for implementer self-checks)

SPY annualized vol of 13–20% ⇒ per-√hour vol ≈ annualized / √(252 × 6.5) ≈ annualized / 40.5 ⇒ **σ̂ typically 0.25–0.55%/√h**. If computed σ̂ lands near 0.04% (per-√5-minutes scale) or near 2–3% (per-√day scale), the Δ rescaling is wrong. A worked z-score example: VWAP = 600.00, close = 597.60 ⇒ dev = −0.40%; σ̂ = 0.32%/√h ⇒ z = −1.25 ⇒ long entry at `k_entry` = 1.25.

---

## 3. Data Pipeline (fetch → freeze → clean → split), with exact dates

### 3.1 Source and hard limits (yfinance free tier — design within them)

| Interval | yfinance lookback cap | Used for | Notes |
|----------|----------------------|----------|-------|
| 1h ("1h"/"60m") | ~730 calendar days back from fetch time | Test A | 09:30-anchored bars; final bar 30 min. |
| 5m | ~60 calendar days back from fetch time | Test B | 78 bars/session. |
| 1m | ~7 days | **NOT USED** | Explicitly excluded per brief — 7 days cannot support any split. |
| 1d | unlimited (for our purposes) | Benchmark | auto-adjusted closes (dividends in). |

Things the free tier **cannot** provide, with the design consequence for each, are listed in Appendix B. Chief among them: no bid/ask or tick data (hence the *assumed* spread/slippage model in §6.3) and a hard 730-day history ceiling (Test A's regime coverage can never be extended further back — this is the maximum obtainable free dataset).

### 3.2 Fetch-and-freeze policy (mandatory)

yfinance windows are measured backward from *fetch time*, so the available date range **slides every day**. Therefore:

1. Fetch **once**, via a single fetch step, outside US market hours.
2. Immediately write raw, untouched frames to `data/raw/` (Parquet), plus `data/raw/FETCH_MANIFEST.json` recording: fetch timestamp (UTC and ET), yfinance version, ticker, interval, requested period, rows returned, first/last timestamp per file — and, once resolved (see procedure below), every resolved window/split date.
3. **All downstream work reads only the frozen files.** No step other than the fetch step may call yfinance. This pins the dataset regardless of when analysis runs, and mitigates (within this project) Yahoo's lack of point-in-time guarantees.

**Fetch parameter table** (spec-level; exact API calls are the implementer's concern). Requests are **period-maximal** — Yahoo returns its largest allowed window relative to fetch time, avoiding boundary-date errors entirely; exact calendar windows are then *derived from the returned data* by the resolution procedure below:

| Leg | ticker | interval | request | auto_adjust | prepost | repair |
|-----|--------|----------|---------|-------------|---------|--------|
| A (strategy) | SPY | 1h | period = "730d" (max) | **False** | False | False |
| B (strategy) | SPY | 5m | period = "60d" (max) | **False** | False | False |
| Bench | SPY | 1d | period = "3y" | **True** | False | False |

- `auto_adjust=False` on strategy legs: raw traded prices, so bp-denominated costs and spreads refer to real price levels. This is *safe* here only because no indicator or position ever spans a session boundary (§5), so overnight dividend/split adjustments can never touch an open calculation. **Do not reuse this choice in designs with cross-day state.**
- `auto_adjust=True` on the benchmark: B&H must include dividends (SPY yields ~1.2–1.5%/yr; excluding them would *understate the benchmark*, i.e., flatter the strategy — the wrong direction to err). This raw-vs-adjusted asymmetry is deliberate; see §8.4.
- `repair=False` everywhere: no silent data mutation by the library. Anomalies are handled by the explicit rules in §3.5 and logged.
- Leg A's raw pull runs to the present; the **independence carve (§3.4) is applied at ingestion**: Leg A's *clean* dataset is truncated at Test A's resolved end date before anything else reads it (the raw file keeps Yahoo's full return, for the manifest record only).

**Window resolution procedure (canonical — dates are derived by rule, then logged, then frozen):** the implementation start date is deliberately unspecified (user decision, 2026-07-04 — see `HANDOFF.md` D-016), and yfinance windows slide daily with fetch time, so this spec cannot pin final calendar dates in advance. It instead pre-registers a **deterministic derivation rule** with zero degrees of freedom; the exact dates it produces are computed once at fetch time and logged **before any analysis runs**. Pre-registration's purpose — nothing left to choose after results are visible — is fully preserved: rule fixed now, dates fixed at fetch, both fixed before the first backtest number exists.

Steps (one session, in order, outside US market hours):

1. Fetch all three legs per the table above; freeze raw files immediately (§3.2 items 1–3).
2. **Resolve windows from the frozen data** (`F` = fetch date; a "complete regular session" is one passing §3.5 integrity checks and not a half-day):
   - **Test B window** = all complete regular sessions in the 5m file, first through last.
   - **Test A end** = the last 1h session date **strictly before** Test B's start (the §3.4 carve). **Test A window** = all complete regular sessions in the 1h file up to Test A end.
   - **Splits** (`n` = complete regular sessions in the window): **Test A** hold-out = last round(0.20·n_A) sessions; training = the rest, partitioned into **5** contiguous blocks with session counts as equal as possible (earlier blocks absorb any remainder). **Test B** training = first ⌈n_B/2⌉ sessions; hold-out = last ⌊n_B/2⌋ sessions; training partitioned into **3** contiguous blocks likewise.
3. Write every resolved calendar date (window bounds, all split and block boundaries, per-segment session counts) into `FETCH_MANIFEST.json` **and** append them as a `HANDOFF.md` entry. **This log is the binding pre-registration record; no analysis step may run until it exists.**
4. Ingestion asserts (fail loudly, never auto-fix): Leg A clean data ends ≤ Test A end < Test B start ≤ Leg B's first bar; all bars within 09:30–16:00 ET; resolved windows match the logged dates exactly.

Fetching earlier or later simply slides both windows together — earlier fetch, earlier data. Nothing else in the design varies with `F`. (For orientation: Test A always spans ~2 years ending ~2 months before fetch; Test B the ~2 months before fetch; hold-outs ≈ 88–92 td and ≈ 18–20 td respectively.)

### 3.3 Windows and splits — worked example of the §3.2 resolution rules

**The §3.2 step-2 rules are canonical; the tables below are a worked example** showing what they resolve to for a hypothetical fetch on 2026-07-06 (the earliest realistic date when this spec was written). They fix the *geometry, proportions, and magnitudes* the implementer should expect; the actual resolved dates will differ with the real fetch date and are pre-registered via the §3.2 step-3 log. All dates inclusive, ET trading days.

**Test A — 1h bars (primary validation: robustness across regimes)**

| Segment | Start | End | ≈ td | Role |
|---------|-------|-----|------|------|
| Full window | 2024-08-01 | 2026-05-08 | ~444 | everything Test A may ever touch |
| Training segment | 2024-08-01 | 2025-12-31 | ~356 | walk-forward parameter selection (§7.2) |
| — block A1 | 2024-08-01 | 2024-11-14 | ~74 | walk-forward block |
| — block A2 | 2024-11-15 | 2025-02-28 | ~70 | walk-forward block |
| — block A3 | 2025-03-01 | 2025-06-13 | ~73 | walk-forward block |
| — block A4 | 2025-06-14 | 2025-09-26 | ~72 | walk-forward block |
| — block A5 | 2025-09-27 | 2025-12-31 | ~66 | walk-forward block |
| **Hold-out** | **2026-01-02** | **2026-05-08** | **~88** | final OOS evaluation, used exactly once |

**Test B — 5m bars (stress test: resolution + cost drag)**

| Segment | Start | End | ≈ td | Role |
|---------|-------|-----|------|------|
| Full window | 2026-05-11 | 2026-07-02 | ~37 | everything Test B may ever touch |
| Training segment | 2026-05-11 | 2026-06-05 | 19 | walk-forward parameter selection |
| — block B1 | 2026-05-11 | 2026-05-19 | 7 | walk-forward block |
| — block B2 | 2026-05-20 | 2026-05-28 | 6 | walk-forward block (contains Memorial Day 05-25) |
| — block B3 | 2026-05-29 | 2026-06-05 | 6 | walk-forward block |
| **Hold-out** | **2026-06-08** | **2026-07-02** | **18** | final OOS evaluation, used exactly once (contains Juneteenth 06-19) |

Notes on these choices (decision + reasoning, so they are not re-litigated):

- **Terminology mapping to the brief's "train/test/hold-out":** *train* = the training segment; *test* = the walk-forward validation blocks **inside** the training segment (each block is scored by parameters chosen without it — §7.2); *hold-out* = the final OOS slice. There is no third slice hiding anywhere.
- **Test A's start** = the oldest complete session Yahoo's 730-day window returns — the full available history, per the brief's mandate, with no manual trim. (The worked example shows a slightly conservative 2024-08-01 start inherited from spec v1.0's pinned-date scheme; under the canonical rule that fetch date would start ~4 weeks earlier, ~2024-07-07. The difference is immaterial to the design.)
- **Test A's end is NOT the present.** It stops at the last session before Test B begins — the **test-independence carve** (§3.4): the most recent ~2 months are ceded entirely to Test B. This is the one deliberate trim of Test A's span, and it is load-bearing.
- **Test A's split is 80% train / 20% hold-out** (worked example: ~356/~88 td). ~88–92 hold-out days balances regime variety in training against enough OOS days to clear the §8.2 power floor at plausible trade rates (needs ≥ ~0.35 round trips/day).
- **Test B's split is ⌈half⌉ train / ⌊half⌋ hold-out** (worked example: 19/18 td) — roughly 50/50 rather than the usual 70/30. Reason: the §8.2 power floor needs ≥ 30 round trips in the hold-out; at a plausible 1–2 trades/day, ~18–20 td gives it a fighting chance while 11–12 td would make INCONCLUSIVE near-certain. The training side stays workable because the tuning task is tiny (selecting among 8 grid points).
- **Trading-day counts are approximate (±2)** where marked "~" (NYSE calendar). Holidays and half-days need no manual calendar work: session integrity and early-close detection are data-driven (§3.5.7, F11). For the worked-example window specifically: full-market holidays in 2026 include New Year 01-01, MLK 01-19, Presidents 02-16, Good Friday 04-03, Memorial 05-25, Juneteenth 06-19; half-days in the Test A training segment were 2024-11-29, 2024-12-24, 2025-07-03, 2025-11-28, 2025-12-24 (all excluded from trading per F11).

### 3.4 Test independence (mandated) — how the two tests are kept disjoint

Both yfinance pulls reach the present, so naively Test B's 60-day window would sit *inside* Test A's timeline: same symbol, same events, same regime at two resolutions — two confirmations that are really one, counted twice. **Fix adopted:** Test A's data ends at the last session **strictly before** Test B's first session (worked example: A ends 2026-05-08, B begins 2026-05-11, adjacent trading days). The two tests therefore evaluate **fully disjoint calendar periods** — not just disjoint hold-outs: *no date appears in both tests' data at all*, so Test B's training is also untouched by anything Test A saw. No overlap is retained, so no down-weighting disclaimer is needed.

Enforcement is structural, not aspirational: the §3.2 resolution step *defines* Test A's end as the last session before Test B's start; ingestion truncates Leg A's clean data there and asserts `max(Leg A clean timestamp) < min(Leg B timestamp)` — with both bounds equal to the logged resolved dates — failing loudly otherwise. Post-carve bars physically never enter any dataset Test A's pipeline can read.

### 3.5 Cleaning rules (applied identically to both strategy legs)

1. Localize all timestamps to **America/New_York** and do all session logic in ET wall-clock. Never use UTC for session logic (DST transitions 2024-11-03, 2025-03-09, 2025-11-02, 2026-03-08 fall inside the data).
2. Drop any bar outside 09:30–16:00 ET.
3. De-duplicate timestamps (keep last occurrence); assert strictly increasing timestamps per session afterward.
4. Drop an in-progress final bar if the fetch ran during a session (recommended fetch time: outside market hours, making this a no-op).
5. Treat a bar with NaN/zero volume or NaN prices, or with high < low, as **missing**.
6. **Never forward-fill or synthesize bars.** A missing bar inside a decision time's lookback ⇒ that decision time is simply *not armed* (signal skipped). Fabricated bars would inject synthetic zero-volatility information into σ̂.
7. Session-level integrity: a regular session missing > 20% of expected bars (expected: 7 @1h, 78 @5m) is excluded from trading entirely and logged. A session whose last bar ends before 16:00 is a half-day ⇒ excluded (F11).
8. Anomaly scan (report, don't auto-fix): flag |bar close-to-close return| > 5%, or bar range > 10× the session's median range. Any flagged bar is inspected by a human/implementer decision and the disposition logged in `HANDOFF.md`. (`repair=False` means Yahoo's occasional 100×-price glitches are *our* job to catch, visibly.)
9. Assert no stock split inside the windows (SPY: none expected; a split would break raw-price continuity across days — harmless to session-scoped indicators, but the assert documents the assumption).

### 3.6 Repo layout & data governance

```
data/raw/       spy_1h_<resolved-start>_<resolved-end>.parquet   (frozen at fetch; read-only forever)
                spy_5m_<resolved-start>_<resolved-end>.parquet   (dates per the §3.2 resolution log)
                spy_1d_benchmark.parquet
                FETCH_MANIFEST.json
data/clean/     cleaned per §3.5 (deterministically derived from raw)
data/holdout/   testA_holdout.parquet, testB_holdout.parquet
                — written once by the split step; readable ONLY by the final-evaluation step
reports/        walk-forward reports, final evaluation report
PLAN.md  HANDOFF.md  MEMORYSYSTEM.md  memory [FABLE ONLY]/
```

The hold-out quarantine is enforced by convention plus one mechanical rule: **no code path other than the final-evaluation step may open `data/holdout/`**, and the final-evaluation step refuses to run unless a frozen-parameters file (§7.4) already exists. This is lightweight but auditable.

---

## 4. Signal Generation & Execution Rules

All quantities below are computed **only from completed bars of the current session** (never from a prior session, never from a bar still forming).

### 4.1 Indicator definitions

Let bars of the current session be indexed in time order; bar *i* has OHLCV (Oᵢ, Hᵢ, Lᵢ, Cᵢ, Vᵢ), start time sᵢ, actual duration Δᵢ (hours), close time sᵢ+Δᵢ.

**Session VWAP at decision time T** (T = close time of bar t):

    VWAP_T = Σᵢ₌₁..ₜ (TPᵢ × Vᵢ) / Σᵢ₌₁..ₜ Vᵢ ,   TPᵢ = (Hᵢ + Lᵢ + Cᵢ) / 3

Anchored at the session open; includes the just-closed bar t; resets to empty at each new session.

**Hourly-scaled Parkinson volatility at T:** with window W(T) = all completed same-session bars b satisfying `start_b ≥ max(session_open, T − 2h)` and `close_b ≤ T` (n = |W(T)|):

    σ̂_T = sqrt( (1/n) × Σ_{b∈W(T)} [ln(H_b / L_b)]² / (4·ln2 · Δ_b) )

Units: **per-√hour return volatility** (the ÷Δ_b rescales each bar's range contribution to a 1-hour-equivalent variance). This normalization is the linchpin of interval-agnosticism: without it, a threshold of "1.5 sigmas" silently means √12 ≈ 3.5× less price stretch on 5m bars than on 1h bars. Why Parkinson rather than close-to-close std: at 1h resolution the 2h window holds only 2 bars = 1 close-to-close return, so a std is undefined; the range-based estimator produces a usable, more statistically efficient estimate from as little as one bar, and needs no cross-session prior close. Why ÷Δ_b per bar and not one nominal Δ: the 15:30 hourly bar spans 30 minutes, not 60 (§0).

**Stretch z-score at T:**

    z_T = ( (C_t − VWAP_T) / VWAP_T ) / σ̂_T        [unitless: "hourly sigmas of stretch"]

`z_prev` denotes z at the immediately preceding decision time **of the same session** at which z was defined; at the first armed decision time of a session, `z_prev` is undefined.

### 4.2 Arming conditions (all must hold for entries at T)

1. `T − session_open ≥ 2h` (warm-up satisfied — first armed T is 11:30 ET at every interval, because arming depends on wall-clock elapsed time, not bar count);
2. W(T) contains its full expected complement of bars (no missing bars — §3.5.6) and n ≥ 2;
3. σ̂_T ≥ 0.03%/√h (F10);
4. the session is a regular full session (F11);
5. entry-specific gates: no open position; entries so far today < 4 (F8); daily-loss halt not tripped (F7); the would-be fill time ≤ session_close − 60 min (F4).

### 4.3 Entry rules (crossing semantics)

- **LONG entry signal at T:** `z_T ≤ −k_entry` AND (`z_prev > −k_entry` OR `z_prev` undefined).
- **SHORT entry signal at T:** `z_T ≥ +k_entry` AND (`z_prev < +k_entry` OR `z_prev` undefined).
- Execution: **at the open of the next bar** (the bar starting at T), as a market order (§6.2). On both intervals the earliest possible entry fill of a session is therefore 11:30:00 ET.

Why *crossing* rather than *level* semantics: a level rule re-fires on every bar while price sits beyond the band — on 5m data that means up to 12 re-entry attempts per hour after a stop-out, i.e. churn that a 1h backtest can never exhibit. Crossing requires z to come back inside the band before a new same-direction entry, which also acts as a natural post-stop cool-down with **zero added parameters**. The `z_prev`-undefined branch permits a level entry at the session's first armed decision time only (otherwise a session that opens already-stretched could never be entered); this is interval-consistent because the first armed T is 11:30 on both intervals.

- **Exit/entry collision rule:** if an exit (of an existing position) and an opposite-direction entry signal would both schedule fills at the same next-bar open (possible when z jumps across both 0 and ∓k_entry in one bar), **the exit executes and the entry is discarded** (not queued). One action per bar-open; no same-instant position flips. The discarded signal does not re-fire until a fresh crossing occurs.

### 4.4 Exit rules (three, in fixed precedence)

1. **Stop-loss (resting order, intra-bar).** At entry fill price P_e with the σ̂ from the entry's signal bar (σ̂_entry):
   - LONG: stop price P_stop = P_e × (1 − k_stop·σ̂_entry). During any subsequent bar (including the entry bar itself, after the open): if the bar **opens** at or below P_stop ⇒ fill at the open (gap-through: fill at stop *or worse*); else if the bar's low ≤ P_stop ⇒ fill at P_stop.
   - SHORT: mirrored with P_stop = P_e × (1 + k_stop·σ̂_entry), triggered by open/high ≥ P_stop.
   - Rationale for intra-bar stops: a resting stop order genuinely executes when price touches it; evaluating stops only at bar closes would let a single adverse 1h bar blow far through the intended risk limit. This is one of exactly two sanctioned exceptions to the next-bar-open rule (§10.1) — it is a *standing order*, not a signal, and it never fills at a better price than the stop.
2. **Take-profit at VWAP (close-evaluated, next-open executed).** At any decision time T while a position is open: LONG exits if `z_T ≥ 0`; SHORT exits if `z_T ≤ 0`. Fill at the next bar's open. Deliberately *not* modeled as an intra-bar limit at running VWAP: bar data cannot locate intra-bar VWAP crossings without lookahead, so the design takes the slightly worse, honest fill.
3. **Forced flat at session close (MOC).** Any position open at the session's final decision point is closed at the official closing print (the final bar's close price), modeling a market-on-close order committed in advance (§5.3, §6.2). Costs apply as on any fill.

Precedence note: within a bar, a pending next-open exit executes *at the open*, before any intra-bar stop logic on that bar can trigger; the resting stop remains live only while the position is open. There is no intra-bar take-profit, so no stop-vs-target intra-bar ambiguity exists.

### 4.5 What happens on each interval (worked example of interval-agnosticism)

| Wall-clock event | @1h data | @5m data |
|---|---|---|
| Decision times (regular day) | 10:30, 11:30, 12:30, 13:30, 14:30, 15:30, 16:00 | 09:35, 09:40, …, 16:00 |
| First armed decision (2h warm-up) | 11:30 (after bars 09:30, 10:30) | 11:30 (after bars 09:30…11:25) |
| Earliest entry fill | 11:30:00 | 11:30:00 |
| σ̂ window content | 2 bars | 24 bars |
| Last permissible entry fill (F4) | 14:30 (15:30 fill would breach 15:00 cutoff) | 15:00 |
| Distinct entry opportunities/day | 4 | 43 |
| Forced flat | 16:00 MOC | 16:00 MOC |

The *rules and thresholds are identical*; only the decision grid density differs. Consequently trade counts and fill precision will legitimately differ by interval — that difference is precisely what Test B measures (does the edge survive being sampled finer, traded more, and charged more?).

---

## 5. Session & Overnight-Gap Handling (first-class design decisions)

1. **Windows NEVER span the overnight gap.** VWAP anchors at each session's open (§4.1). The σ̂ window W(T) admits only same-session bars by definition. z is undefined until warm-up completes. **No feature, at any point, reads any bar from a prior session.** This is the recommended default from the brief, adopted absolutely: v1 contains *zero* cross-day features (no gap features, no prior-day levels, no multi-day volatility scaling), so overnight information cannot leak into same-day decisions even by accident.
2. **Per-session warm-up:** the first 2 hours of each session are signal-dead (§4.2). First armed decision and earliest fill: 11:30 ET, both intervals.
3. **Forced end-of-day flat:** every position is closed at that session's close via MOC (§4.4.3). Exact cutoff: the official session close — 16:00 ET on regular days, the actual earlier close on half-days (moot under F11, which bans trading half-days entirely; the rule still keys off *actual* session close so nothing breaks if F11 is ever revisited). **No position may ever exist outside 09:30–16:00 ET. Zero overnight holds, no exceptions.**
4. **Half-days (early closes):** excluded from trading entirely (F11) — detected from data (last bar ends before 16:00), not from a hard-coded holiday list. Rationale: compressed sessions distort the warm-up-to-close trading window into a sliver (arm 11:30, cutoff 12:00 on a 13:00 close), for ~4–5 sessions/year of negligible opportunity. Their bars stay in the dataset (for completeness) but generate no trades in either backtest.
5. **Session boundaries are data-driven:** a session = all bars sharing an ET calendar date; session open/close = first bar start / last bar end of that date (asserted against 09:30/16:00 on regular days). DST is handled by doing everything in ET (§3.5.1).

Why this is first-class: with wall-clock parameters, the single most dangerous silent bug is a "2-hour lookback" that grabs the last 2 bars at 1h resolution and thereby reaches through the overnight gap into yesterday (e.g., at the 10:30 decision, bars 15:30-yesterday + 09:30-today). That imports overnight information into a same-day strategy and makes the 1h and 5m runs semantically different strategies. The same-session constraint in W(T)'s definition, plus the arming rule, forecloses it.

---

## 6. Backtest Engine Assumptions (costs, fills, timing)

### 6.1 Event loop (per bar, in this exact order)

1. **At bar open:** execute pending market orders scheduled at the previous decision time (entries and take-profit/collision exits), at the bar's open price.
2. **Intra-bar:** resting stop, if a position is open (trigger/fill rules in §4.4.1).
3. **At bar close (= decision time T):** mark position to market; update VWAP, σ̂, z; evaluate exit signal then entry signal (collision rule §4.3); schedule any resulting order for the next bar's open.
4. **At session close:** MOC-close any open position; record end-of-day equity; reset all session state (VWAP accumulator, σ̂ window, z_prev, entry counter, daily-loss tracker).

### 6.2 Fill model

- Market fills at the bar's **open price exactly**; MOC fills at the final bar's **close price exactly**; stop fills per §4.4.1 (at stop or worse, never better). All price frictions live in the cost model below — they are not double-counted as price adjustments.
- No partial fills, no order rejections, no latency modeling (defensible at retail size in SPY, the most liquid equity instrument in the world; and the strategy decides on completed bars, so intra-bar latency is immaterial at both intervals).
- Fractional shares allowed (modeling simplification; at SPY ≈ $600/share and $100k equity the integer-rounding error is < 1 bp of notional — negligible against the 1 bp/side cost).

### 6.3 Cost model (conservative by intent; all reported metrics are net)

**Base case: 1.0 bp of traded notional per side** (2.0 bp per round trip), covering commission ($0 at most retail brokers), regulatory fees (SEC/TAF, < 0.1 bp), half-spread (SPY quotes ~1 cent ≈ 0.17 bp wide ⇒ half-spread ≈ 0.08 bp), and slippage/adverse selection on market orders. True all-in cost for retail-size SPY market orders is ≈ 0.2–0.5 bp/side; the base case is deliberately ~2–5× that, per the brief's instruction to be conservative — an edge that only survives at 0.2 bp is not an edge worth shipping.

**Sensitivity (pre-registered, reported alongside base case):** rerun final evaluations at 0.5 bp/side and 2.0 bp/side. Success criteria (§8.5) are judged **at the 1.0 bp base case**; the sensitivity rows exist to show the edge's cost fragility, not to offer a menu.

Shorts: intraday only ⇒ no overnight borrow fee, no margin interest; short-side regulatory fees sit inside the 1 bp. No dividend risk on shorts (never held over an ex-div date, which is an overnight event).

Costs scale with turnover by construction, so the 5m test — with up to ~43 entry opportunities/day vs 4 — automatically carries the heavier cost drag the brief wants stress-tested.

### 6.4 Accounting

- Initial equity: $100,000 (nominal; results are scale-free at these assumptions).
- Equity compounds; position notional = 100% of *current* equity at entry.
- Equity marked to market at every bar close; the **daily** equity series (used for all ratio metrics, §8.1) is sampled at session closes. Days with no trades contribute a 0% daily return and **are included** in the series — omitting flat days silently deflates measured vol and inflates Sharpe.
- Risk-free rate = 0 for all Sharpe/Sortino computations, both strategy and benchmark. Simplification, flagged: with T-bills near 4–5% in-window, crediting idle cash would *help* the strategy (flat overnight and often intraday) relative to B&H — so rf=0 is conservative in the strategy-vs-benchmark comparison, which is the safe direction.

---

## 7. Validation Methodology

### 7.1 Structure: two independent tests of one strategy definition

- **Test A (1h; ~2 years ending ~2 months before fetch — worked example 2024-08-01 → 2026-05-08, ~444 td):** primary validation — the maximum regime variety the free tier allows.
- **Test B (5m; the ~2 months before fetch — worked example 2026-05-11 → 2026-07-02, ~37 td):** stress test — higher resolution, denser decisions, heavier cost drag, disjoint calendar (§3.4).
- **Independence guarantees:** disjoint calendars for *all* data (not just hold-outs); each test tunes **only** on its own training segment; no parameter, threshold, or design tweak may flow from one test's results to the other's evaluation. What "same strategy" means across tests: **the strategy is the rule set (§4) plus the pre-registered tuning procedure (§7.2)** — parameters are *outputs* of that procedure applied to each test's own training data. The two tests may therefore legitimately select different (k_entry, k_stop); the selected combos are reported side by side, and disagreement between them is itself diagnostic information (§8.3).
- One sanctioned cross-test diagnostic exists (Appendix C): replaying Test A's chosen parameters on Test B's window, **clearly labeled exploratory, run only after both verdicts are locked, and barred from changing any verdict.** It exists because it is cheap evidence about parameter transferability; it is not a third test.

### 7.2 Walk-forward validation on the training segment (and why it simplifies here)

**Honest simplification, stated up front:** classic walk-forward refits indicators/models whose *state* accumulates over time, so each fold needs its own preceding warm-up span. This strategy has **no cross-day state** (§5.1) — every session is self-contained — so "fitting" reduces to *selecting one of 8 grid combos*, and any set of whole sessions can be evaluated under any combo independently. Walk-forward therefore degenerates, legitimately, into contiguous-block evaluation plus a forward-chained selection check. Both stages below are pre-registered.

**Stage 1 — per-block grid evaluation.** For each of the 8 combos × each training block (A1–A5 / B1–B3): run the full backtest on that block's sessions; record net Sharpe (from that block's daily returns), round-trip count, avg net trade, turnover.

**Stage 2 — forward-chained selection check ("honesty curve").** For each block i ≥ 2: apply the selection rule (below) to blocks 1..i−1 only ⇒ combo c_i; record c_i's daily returns on block i. Concatenating these out-of-block returns (blocks A2–A5 ≈ 280–295 td; blocks B2–B3 ≈ 12–13 td) yields the **walk-forward curve** — the realistic estimate of how the *selection procedure* performs on data it hasn't seen. This curve, not any single combo's full-training-segment backtest, is the headline training-period result. (A best-combo-in-sample curve overstates by exactly the selection bias we're trying not to eat.)

**Selection rule (deterministic, no discretion):**
1. Eligibility filter: a combo must have ≥ 10 round trips in *every* block considered and an average ≥ 0.25 round trips/td across them (below that, its Sharpe is noise and its selection would be a power failure waiting to happen).
2. Among eligible combos, pick **max median block net-Sharpe**; tie-breaks in order: higher minimum block net-Sharpe, then lower turnover, then lower k_entry.
3. If *no* combo is eligible ⇒ the strategy family fails in-sample ⇒ **stop; do not touch any hold-out** (see gates).

**Final parameter selection:** the same rule applied to **all** training blocks (A1–A5 / B1–B3). The winning combo is frozen (§7.4) and is the only thing the hold-out ever sees.

### 7.3 Pre-registered gates — the hold-out is spent only if training earns it

Proceed to a test's hold-out **only if** its Stage-2 walk-forward curve has (a) net Sharpe > 0 and (b) ≥ 0.25 round trips/td. Rationale: the hold-out is a one-shot resource (there is no second untouched slice — the data is exhausted); burning it on a strategy already failing in-sample converts it from confirmation into noise. If gates fail: iteration is permitted **within the training segments only** (e.g., revisiting grid bounds), every iteration logged in `HANDOFF.md` (the anti-forking-paths audit trail), and the hold-outs stay virgin. If gates never pass, the project's honest result is "no in-sample edge; hold-outs never consumed."

### 7.4 Hold-out discipline (one shot, frozen everything)

Before any hold-out run: write a frozen-parameters file (per test: selected combo, all fixed parameters, all dates, cost model, engine version/config hash) and log it in `HANDOFF.md`. Then run the hold-out **once** per test. Any change to strategy logic, parameters, costs, or data handling after a hold-out has been opened permanently demotes all subsequent results on that hold-out to **exploratory** — reportable only under that label, never as confirmation. There is no mechanism to "re-run the hold-out properly later"; that is the point of a hold-out.

---

## 8. Metrics, Power Floor & Benchmark-Relative Success Thresholds

### 8.1 Metric definitions (all net of costs; all computed identically for strategy and benchmark)

Daily return series: r_d = E_d / E_{d−1} − 1 over **all** trading days in the evaluation window (flat days included as 0%), E_d = equity at session close (§6.4).

| Metric | Definition |
|---|---|
| Total net return | E_end / E_start − 1 over the window |
| Sharpe (annualized) | mean(r) / std(r, sample) × √252, rf = 0 |
| Sortino (annualized) | mean(r) / √(mean(min(r,0)²)) × √252 (downside deviation vs 0, computed over all days) |
| Max drawdown | min over days of (E_d / cummax(E_d) − 1), on end-of-day equity |
| Win rate | share of round trips with net P&L > 0 |
| Average trade | mean net round-trip P&L in bp of entry notional (median also reported) |
| Turnover | mean daily (entry notional + exit notional) / equity |
| Number of trades | count of round trips in the window |
| Exposure | share of RTH minutes with a nonzero position |

Secondary diagnostics (reported, not judged): per-side (long/short) trade count & avg trade; intraday max drawdown from bar-close marks; sensitivity-cost rows (§6.3); the two tests' selected combos side by side.

### 8.2 Statistical power floor (pre-registered)

**N_min = 30 round trips in the hold-out, per test.** If a test's hold-out produces < 30 round trips, that test's outcome is **INCONCLUSIVE** — regardless of how good or bad its metrics look. It is neither pass nor fail; it is "not enough evidence," and it is reported in exactly that word. The floor check is mechanical (a trade count) and is evaluated before any performance judgment.

**Reporting rule (mandated):** the OOS round-trip count is printed **immediately beside every risk-adjusted metric**, in every table and summary — e.g. `Sharpe 1.10 [n=41 round trips]`. A Sharpe with a hidden n is how underpowered results masquerade as findings.

**Known risk, stated plainly:** Test B's ~18–20 td hold-out needs ~1.5–1.7 round trips/day to clear the floor. Plausible for this strategy at k_entry ∈ {1.00, 1.25} on 5m data, but not guaranteed; if it lands INCONCLUSIVE, that is the honest result and the design accepts it (single N=30 standard for both tests — see the rejected-alternative note in §11.5).

### 8.3 Benchmark: buy-and-hold SPY, same window, net of costs, dividends included

Per test, over exactly the evaluation window (walk-forward curve for context; hold-out for verdicts): B&H enters at the window's first session open, exits at the last session close, paying 1.0 bp per side (once each). Computed from **auto-adjusted daily prices** so dividends are included (§3.2); the strategy's own intraday legs are unadjusted raw — an asymmetry that is deliberate and conservative, since unadjusted B&H would understate the benchmark. Same daily-return construction, same rf = 0, same formulas — strategy and benchmark reported **side by side on every metric in §8.1**.

Fairness note, recorded so nobody "fixes" it later: an intraday-only strategy structurally forgoes the overnight close-to-open drift, where a large share of long-horizon equity returns accrues. It is therefore *expected* to trail B&H on total return in bull windows while (if the edge is real) winning on risk-adjusted return with far smaller drawdowns and ~0 overnight exposure. This is exactly why the primary metric is risk-adjusted (§8.4).

### 8.4 Primary metric (the "edge survived" yardstick): net annualized Sharpe

**Decision:** the primary metric is **net annualized Sharpe (daily returns)**, with a supplementary absolute-return guard (§8.5). **Reasoning:** total return conflates edge with exposure — B&H is exposed ~24/7 including every overnight gap, the strategy a few hours/day with zero overnight risk; comparing raw returns across such different risk profiles measures leverage, not skill. Sharpe is the standard exposure-normalized comparison, computable identically for both sides at daily frequency. Total return is still reported side by side (§8.1); it just isn't the verdict variable. **Guard:** "beat B&H on Sharpe" alone could crown a strategy that merely *lost less* in a window where B&H collapsed (e.g., B&H Sharpe −0.8, strategy −0.1). "Edge survived" must mean the strategy made money net — hence the > 0 net-total-return condition below.

### 8.5 Verdict rules (pre-registered; no post-hoc reinterpretation)

Per test, on its hold-out, at the 1.0 bp base cost:

| Verdict | Conditions (all required) |
|---|---|
| **PASS** | round trips ≥ 30; net Sharpe(strategy) > net Sharpe(B&H); net total return(strategy) > 0 |
| **FAIL** | round trips ≥ 30; and either condition above not met |
| **INCONCLUSIVE** | round trips < 30 (performance not judged) |

Overall project verdict:

| Test A | Test B | Overall |
|---|---|---|
| PASS | PASS | **EDGE CONFIRMED** (the only "edge survived" outcome — per the brief, each test must clear its bar) |
| PASS | INCONCLUSIVE | PRIMARY POSITIVE, UNCONFIRMED — reported exactly so; never upgraded |
| PASS | FAIL | NOT CONFIRMED — the edge did not survive resolution/cost stress |
| INCONCLUSIVE | any | UNDERPOWERED PRIMARY — overall INCONCLUSIVE |
| FAIL | any | **FAIL** |

Optional (recommended, non-binding): a stationary-bootstrap 90% CI on the hold-out Sharpe difference (strategy − B&H), reported for context; verdicts remain the point rules above.

---

## 9. Risk Controls

| Control | Rule | Where defined |
|---|---|---|
| Per-trade stop-loss | k_stop·σ̂_entry from fill, resting, intra-bar, gap-through at open | §4.4.1 |
| Max position | one position; 100% of equity notional; **no leverage**; no pyramiding/averaging | F9 |
| Max daily loss | realized day P&L ≤ −1.5% of equity ⇒ no new entries that session (open position still managed by stop/target/MOC) | F7 |
| Max entries/session | 4 (bounds worst-case daily cost churn at 8 bp) | F8 |
| Overnight risk | zero, structurally: forced MOC flat every session | §5.3 |
| Late-entry risk | no entry fill after session_close − 60 min | F4 |
| Warm-up | no entries in the first 2h of a session | F2/§4.2 |
| Data-integrity | missing-bar ⇒ not armed; defective/half sessions excluded; vol floor | §3.5, F10, F11 |

Interaction check (so the implementer doesn't re-derive it): worst realistic day ≈ stop-outs at −(k_stop·σ̂ + costs) ≈ −0.6% to −0.95% each; the −1.5% daily halt binds after ~2 consecutive stop-outs, well before the 4-entry cap; the entry cap exists for the *churn* case (repeated ±0 VWAP-cross exits) that the loss halt never sees.

---

## 10. Anti-Leakage Requirements — explicit satisfaction list

1. **Lookahead bias.** Master rule: *a signal computed on a bar may only execute at the NEXT bar's open — never at that bar's close.* Implemented structurally by the event loop (§6.1: decisions at closes, fills at next opens). Indicators use only completed bars (§4.1); nothing is forward-filled (§3.5.6). Exactly **two sanctioned exceptions**, each a standing order rather than a signal, each argued in place: (a) the forced MOC exit — time-triggered, committed in advance, uses zero information from the bar it fills in (§4.4.3); (b) resting stop-loss orders — price-triggered standing orders that fill at the stop *or worse*, exactly as a real resting order would (§4.4.1). Any other same-bar execution found in the implementation is a bug by definition.
2. **Leakage across the two tests.** Disjoint calendars for the tests' *entire datasets* — Test A ends 2026-05-08, Test B begins 2026-05-11 — enforced at fetch time and by ingestion asserts (§3.4). Tuning is per-test, on that test's training segment only (§7.1). No result, parameter, or design adjustment flows from either test into the other's evaluation; the single cross-test diagnostic is quarantined to post-verdict, label-mandatory Appendix C status.
3. **Overfitting guard.** Tunable-parameter cap of 3, actual count 2, grid of 8 pre-registered points (§2.2); deterministic selection rule with eligibility floors (§7.2); forward-chained honesty curve reported instead of best-in-sample curves (§7.2 Stage 2); pre-registered gates so the hold-out is spent at most once and only when earned (§7.3); frozen-parameter file before any hold-out run, one-shot hold-outs, permanent exploratory demotion after any post-hoc change (§7.4); all design iterations logged in `HANDOFF.md`.
4. **Survivorship / single-symbol scope.** SPY — a broad-index ETF that cannot exhibit constituent-style survivorship in its own price history — chosen with reasons stated (§1.3); single-symbol scope and its non-generalization stated in the same section and in the final report template. No symbol was searched over: SPY was fixed at design time, so there is no selection-over-symbols bias to correct.
5. **Session/overnight leakage** (the wall-clock-specific hazard): all windows same-session by definition; warm-up arming; forced flat — §5, treated as first-class design, with the failure mode it forecloses spelled out (§5, closing paragraph).

---

## 11. Open Questions & Resolved Decisions (with reasoning)

Decisions made (defaults stand unless the user overrides before implementation):

1. **SPY over QQQ** — liquidity, survivorship posture, data quality, benchmark coherence (§1.3). QQQ is a clean drop-in if preferred.
2. **Mean reversion over momentum/breakout** — forced substantially by the N≥30 power floor on Test B's short window; supported by the intraday-reversal evidence base for index ETFs (§1.2).
3. **Primary metric = net Sharpe, with return>0 guard** — exposure-normalized comparison; total return conflates edge with exposure (§8.4).
4. **Symmetric long/short** — trade count for power; no side parameter to overfit (§1.4).
5. **Single N=30 floor for both tests** — one standard, no goalpost-lowering for B. *Rejected alternative:* N=20 for Test B on small-window grounds — rejected because a bespoke lower bar for the test most likely to miss it is exactly how INCONCLUSIVE gets laundered into PASS. B landing INCONCLUSIVE is an acceptable, honest outcome (§8.2).
6. **Test A trimmed only at the recent end** — the independence carve cedes the most recent ~2 months to Test B (§3.3–3.4); the start is whatever the 730-day window returns, i.e., full available history per the brief. (v1.0 also trimmed the start for fetch-deadline headroom; v1.1's derive-at-fetch scheme made that trim unnecessary and it was removed — HANDOFF.md D-016.)
7. **Constant z-band, not √(elapsed-session-time)-scaled** — VWAP deviations do accumulate like √t, so a constant band admits relatively more early-session and fewer late-session entries; a √t-scaled band would equalize this at the price of another shape assumption and effectively another parameter. Rejected for v1 in favor of parameter frugality; the 2h warm-up already removes the most distorted early window. Revisit only if walk-forward shows entries clustering pathologically by time of day.
8. **Parkinson (range) vol, not close-to-close** — close-to-close is *undefined* on the 2-bar hourly window (1 return); Parkinson is defined from one bar, more efficient at small n, needs no cross-session prior close, and rescales cleanly by actual bar duration (§4.1).
9. **rf = 0, idle cash uncredited** — simplification; direction of bias is against the strategy in the benchmark comparison, hence acceptable (§6.4).
10. **1.0 bp/side base cost** — ~2–5× realistic for SPY retail size, per the be-conservative instruction; sensitivity at 0.5/2.0 bp reported, verdicts judged at base only (§6.3).
11. **Fixed safety rails (−1.5% daily halt, 4 entries/day, 0.03%/√h vol floor)** — reasoned values, not optimized; tuning safety rails is how backtests quietly become curve-fits (§2.3).
12. **Fractional shares, no latency, no partial fills** — immaterial at SPY liquidity and retail size; each argued in §6.2.

Genuinely open items for the user (none block implementation; defaults apply if unanswered):

- **O1. Symbol confirmation:** SPY (default) vs QQQ — must be settled before the fetch; affects nothing else in the design.
- **O2. Fetch date — RESOLVED (2026-07-04):** the user confirmed implementation starts later than v1.0's fetch deadline, so pinned dates were replaced by the §3.2 derivation-and-log procedure (HANDOFF.md D-016). No deadline remains: fetch whenever implementation begins; the windows slide with the fetch date and the resolved dates are logged before analysis.
- **O3. Capital realism:** $100k nominal is assumed for cost realism; if actual intended size is ≥ $5M per trade, the 1 bp slippage assumption needs revisiting (market-impact term). Below that, no change.
- **O4. Future extension (out of scope v1):** replicate on QQQ as a cross-symbol robustness check; add the √t band refinement if entry-time clustering appears.

---

## Appendix A. Requirement → Section Traceability (for the reviewer model)

| Brief requirement | Where satisfied |
|---|---|
| Design spec only, no implementation code | Entire document; §0 scope note |
| yfinance free tier only; flag unsupported needs | §3.1, Appendix B |
| Wall-clock parameters only; per-interval bar mapping shown | §2 (tables), §4.5 |
| Two OOS tests: A = 1h/730d, B = 5m/60d; full history unless reason stated | §3.1, §3.3 (trim reasons in §3.3 notes & §11.6) |
| Exact dates for all splits (no "~1 year") | §3.2 steps 2–3: deterministic derivation rule + mandatory fetch-time resolution log (the binding exact-date record, written before any analysis); §3.3 worked-example tables with real dates | 
| Own train/test split per test; walk-forward on training | §3.3, §7.2 |
| Hold-out used exactly once, never for tuning | §7.3–7.4 |
| Test independence: disjoint calendars, or acknowledged down-weighting | §3.4 (fully disjoint; no down-weighting needed) |
| Windows don't span overnight gap; same-session arming | §5.1, §4.2 |
| Per-session warm-up specified | §5.2, F2 |
| Forced EOD flat with exact cutoff | §5.3, §4.4.3 |
| Signal on bar t executes at bar t+1 open (stated rule) | §10.1, §6.1 |
| No cross-timeframe tuning/confirmation leakage | §7.1, §10.2 |
| Tunable-parameter cap recommended and justified | §2.2 |
| Survivorship / single-symbol scope stated | §1.3, §10.4 |
| Fees, slippage, spread assumptions; conservative; metrics net | §6.3 |
| Full metric set defined | §8.1 |
| Power floor N ≥ 30 pre-registered; INCONCLUSIVE outcome; n beside every risk-adjusted metric | §8.2 |
| Benchmark = B&H same symbol, same window, net; side-by-side on every metric; must beat on primary metric per test | §8.3–8.5 |
| One concrete strategy with family justification | §1 |
| Entry/exit/sizing/risk rules, timeframe-independent | §4, §9 |
| Deliverable sections 1–11 | This document's structure |
| Decisions + reasoning recorded for the next model | §11, HANDOFF.md |

## Appendix B. What the yfinance free tier cannot support (caught now)

1. **No bid/ask, quote, or tick data** ⇒ spread and slippage must be *assumed*, not measured — hence the deliberately conservative flat 1 bp/side model (§6.3). VWAP is bar-approximated (typical price × volume), not tick-true.
2. **730-day ceiling on 1h data** ⇒ Test A's regime coverage is capped at ~2 years, permanently; no free path to more history exists. The spec uses essentially all of it.
3. **60-day ceiling on 5m data** ⇒ Test B is structurally small; the §8.2 INCONCLUSIVE risk flows directly from this cap.
4. **1m data limited to 7 days** ⇒ excluded by design (cannot support any split).
5. **No point-in-time snapshots** — Yahoo may revise/backfill history silently ⇒ mitigated within-project by fetch-and-freeze (§3.2); *not* mitigated across re-fetches (a re-fetch may not reproduce the frozen files bit-for-bit; the frozen files are the record).
6. **Occasional data defects** (missing bars, glitch prints, in-progress bars) ⇒ handled by explicit cleaning rules (§3.5) rather than trusted upstream repair (`repair=False`).
7. **No SLA** ⇒ fetch step should retry transient failures; if Yahoo rate-limits, back off — total pull here is 3 small requests.

## Appendix C. Sanctioned post-verdict diagnostic (exploratory only)

After both verdicts are locked and reported: replay Test A's selected (k_entry, k_stop) on Test B's full window (and vice versa if desired). Purpose: parameter-transfer evidence for future design rounds. Constraints: labeled **EXPLORATORY** in the report; cannot modify, upgrade, or annotate any verdict; runs only after final reports exist. This quarantine exists because "tune on one timeframe, confirm on the other" is an explicitly named leakage channel in the brief (§10.2).
