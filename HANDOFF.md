# HANDOFF.md — Architectural Decision Log

**What this file is.** The running, append-only log of design decisions and changes for this project, written for a reader with **no access to any prior conversation**. `PLAN.md` states the current design; this file records *how it got that way and why*, so later models neither silently re-litigate settled tradeoffs nor miss that a tradeoff existed. If you change the design: update `PLAN.md`, then append an entry here (what changed, why, what it affects downstream). Never rewrite old entries; supersede them.

**Reading order for a cold start:** `PLAN.md` (the spec) → this file (the why-history) → `MEMORYSYSTEM.md` + `memory [FABLE ONLY]/` (transferable lessons).

**Entry format:** `D-nnn · date · title` — Decision / Why / Downstream effects.

---

## D-001 · 2026-07-04 · Repo is the only channel between models

**Decision:** All design intent lives in repo files (`PLAN.md`, this file, `memory [FABLE ONLY]/`). Nothing load-bearing may exist only in a chat.
**Why:** The implementer and reviewer are different models with zero shared conversational context.
**Downstream:** Any implementation-relevant decision made at any later stage must land here in enough detail for a cold reader to act on. "As discussed" is banned vocabulary.

## D-002 · 2026-07-04 · Symbol = SPY (single symbol)

**Decision:** SPY only for v1. QQQ is the designated alternative (open item O1 in PLAN §11).
**Why:** Survivorship-safe by construction (broad-index ETF), deepest US liquidity (makes the 1 bp/side cost model credible), best free intraday data quality, and the mandated benchmark (B&H of the same symbol) is economically meaningful. No symbol search was performed — SPY was fixed at design time, so there is no symbol-selection bias to correct for.
**Downstream:** Fetch step, cost model calibration, and the §1.3 scope disclaimer (results are evidence about SPY only). Swapping to QQQ before the fetch changes nothing else in the design.

## D-003 · 2026-07-04 · Strategy family = intraday mean reversion (session-VWAP fade), not momentum/breakout

**Decision:** Symmetric long/short mean reversion around session VWAP (full rules in PLAN §4).
**Why:** (1) The pre-registered power floor (≥30 OOS round trips per test) is mechanically unreachable on Test B's 18-td hold-out for one-trade-per-day families like opening-range breakout — this was checked **before** picking the family, and it eliminated momentum/ORB designs. (2) Intraday reversal on index ETFs has the stronger evidence base; ORB evidence concentrates in high-momentum single names. (3) Session VWAP is a parameter-free, session-anchored reference — it satisfies the wall-clock mandate and the no-gap-spanning mandate structurally, with zero added parameters.
**Downstream:** Everything in PLAN §4; the expectation that Test B trades ~1–2×/day (power floor feasibility); the cost-drag stress interpretation of Test B.

## D-004 · 2026-07-04 · Interval-agnosticism is implemented via per-√hour volatility units + actual bar durations

**Decision:** All thresholds are in "hourly sigmas": σ̂ is a Parkinson (high-low range) estimator rescaled by each bar's **actual** duration to per-√hour units (PLAN §4.1); entry/stop parameters (k_entry, k_stop) are unitless multiples of σ̂.
**Why:** A raw per-bar return std scales with √(bar length), so any threshold defined against it would silently mean √12 ≈ 3.5× different price stretch on 5m vs 1h bars — the identical config would be two different strategies. Parkinson (not close-to-close std) because the 2h lookback holds only 2 hourly bars = 1 close-to-close return, which cannot yield a std; the range estimator works from a single bar and needs no cross-session prior close. Actual durations (not nominal) because Yahoo's final "1h" bar of each US session (15:30) spans only 30 minutes.
**Downstream:** σ̂ formula, unit sanity anchors (PLAN §2.4), warm-up arithmetic, and the requirement that the data layer expose actual bar spans.

## D-005 · 2026-07-04 · Dates are pinned; data is fetched once and frozen; deadline + re-anchoring rule

**Decision:** Exact calendar windows are pre-registered (PLAN §3.3). The fetch runs once, outside market hours, and writes immutable raw files + a manifest; all analysis reads only frozen files. Pinned dates require fetching by 2026-07-08 (hard limit 2026-07-10, set by Test B's 60-day window). If missed, a deterministic re-anchoring rule (PLAN §3.2) recomputes all windows and MUST be logged here before any run.
**Why:** yfinance availability windows slide daily with fetch time; without freezing, the dataset itself is a function of when someone runs the code, and pre-registered dates rot. Freezing also mitigates Yahoo's silent historical revisions within the project.
**Downstream:** Repo layout (`data/raw/` read-only, `FETCH_MANIFEST.json`), ingestion asserts, and reproducibility of every result.

## D-006 · 2026-07-04 · Test independence: Test A's data ENDS (2026-05-08) before Test B's begins (2026-05-11)

**Decision:** Fully disjoint calendars for the two tests' **entire datasets** — not merely disjoint hold-outs. Test A: 2024-08-01→2026-05-08 (1h). Test B: 2026-05-11→2026-07-02 (5m). Enforced at fetch (`end=2026-05-09` on Leg A) and by ingestion asserts.
**Why:** Both pulls reach the present, so without a carve, Test B's 60 days would sit inside Test A's timeline — the same events at two resolutions presented as two confirmations. The carve makes the two tests evidence about different periods. Going beyond the brief's minimum (disjoint hold-outs) to fully disjoint datasets also keeps Test B's *training* untouched by anything Test A saw, closing the subtler leak.
**Downstream:** Test A sacrifices its most recent ~2 months (the carve is the binding trim on Test A's span); no down-weighting disclaimer is needed for Test B; the "two confirmations" claim is legitimate.

## D-007 · 2026-07-04 · Split boundaries (exact) and Test B's deliberate ~50/50 split

**Decision:** Test A: train 2024-08-01→2025-12-31 (5 pinned blocks, PLAN §3.3), hold-out 2026-01-02→2026-05-08 (~88 td). Test B: train 2026-05-11→2026-06-05 (19 td, 3 blocks), hold-out 2026-06-08→2026-07-02 (18 td).
**Why:** Test A's hold-out (~88 td) balances regime variety in training against enough OOS days to clear the 30-trade floor at plausible trade rates. Test B deviates from a conventional 70/30 toward ~50/50 because the floor dominates: an 11–12 td hold-out would make INCONCLUSIVE near-certain, while the tiny tuning task (choosing among 8 grid combos) survives a 19-td training segment.
**Downstream:** Walk-forward block definitions, gate arithmetic, and the power-floor feasibility statement in PLAN §8.2.

## D-008 · 2026-07-04 · Primary metric = net annualized Sharpe, plus a net-return>0 guard

**Decision:** "Beat buy-and-hold on the primary metric" is judged on net annualized Sharpe of daily returns (flat days included, rf=0), with the additional requirement that strategy net total return > 0. Total return and all other metrics are reported side by side but do not decide verdicts.
**Why:** An intraday-only strategy is structurally flat overnight, forgoing the close-to-open drift where much of long-run equity return accrues; raw-return comparison would measure exposure, not edge. Sharpe normalizes for that. The return>0 guard prevents crowning a strategy that merely lost less than a collapsing benchmark.
**Downstream:** Verdict table (PLAN §8.5), report layout, and the fairness note in PLAN §8.3 (do not "fix" the total-return gap later — it is expected).

## D-009 · 2026-07-04 · Execution timing: next-bar-open master rule with exactly two sanctioned exceptions

**Decision:** Signals computed at a bar's close fill at the next bar's open — the anti-lookahead master rule. Exactly two exceptions, both standing orders rather than signals: (a) the forced MOC exit at session close (time-triggered, committed in advance); (b) resting stop-loss orders (intra-bar trigger, fill at stop or worse, gap-through at the open).
**Why:** Same-bar-close execution is the classic lookahead bug. But a blanket rule would mismodel two instruments that genuinely execute without using the bar's information: MOC orders and resting stops. Naming them as the *only* exceptions turns any other same-bar fill found in code review into a definitional bug rather than a judgment call. Take-profit at VWAP deliberately does NOT get an intra-bar exception (bar data can't locate intra-bar VWAP crossings without lookahead), so it is close-evaluated/next-open-filled — the slightly worse, honest fill.
**Downstream:** Backtest event loop (PLAN §6.1), stop fill model (§4.4.1), reviewer checklist (§10.1).

## D-010 · 2026-07-04 · "Same strategy" across tests = rules + pre-registered tuning procedure; tuning is per-test

**Decision:** Each test tunes (k_entry, k_stop) independently, on its own training segment, by the same deterministic walk-forward selection rule (PLAN §7.2). The two tests may select different combos; both are reported. Cross-test parameter replay is quarantined to a post-verdict, exploratory-only appendix.
**Why:** The brief mandates per-test splits and bans tune-on-one/confirm-on-the-other. Defining the strategy as rules+procedure (parameters as outputs) keeps "identical strategy definition" true while honoring that ban. Alternative rejected: tuning once on Test A and applying frozen params to Test B — superficially stricter, but it makes Test B's result contingent on Test A's data (an information flow between tests) and was explicitly named a leakage channel in the brief.
**Downstream:** Two frozen-parameter files (one per test); reporting of both selected combos side by side; Appendix C constraints in PLAN.

## D-011 · 2026-07-04 · Benchmark uses dividend-adjusted daily prices; strategy legs use raw intraday prices

**Decision:** B&H benchmark computed from auto-adjusted daily closes (dividends included, ~1.2–1.5%/yr for SPY); strategy backtests run on unadjusted intraday prices.
**Why:** Excluding dividends would understate the benchmark — an error in the strategy's favor, the wrong direction. Raw prices on the strategy side keep bp-costs meaningful against real traded levels, and are safe **only because** no indicator or position ever spans a session boundary, so overnight adjustment events can never touch an open calculation. The asymmetry is deliberate, conservative, and documented so a reviewer doesn't "harmonize" it into a bug.
**Downstream:** Fetch table (two different `auto_adjust` settings), benchmark construction (PLAN §8.3).

## D-012 · 2026-07-04 · One power floor (N=30) for both tests; Test B may honestly land INCONCLUSIVE

**Decision:** N_min = 30 hold-out round trips for both tests; below it, a test's verdict is INCONCLUSIVE regardless of metrics; n is printed beside every risk-adjusted number.
**Why:** A bespoke lower bar for the test most likely to miss it (B) is how underpowered results get laundered into confirmations. The floor is a reporting-integrity rule, not a tunable. Test B needs ~1.7 trades/day to clear it — plausible, not guaranteed; the verdict lattice (PLAN §8.5) has an explicit honest cell for that outcome (PRIMARY POSITIVE, UNCONFIRMED).
**Downstream:** Verdict lattice; report formatting rule; Test B's split geometry (D-007).

## D-013 · 2026-07-04 · Costs: flat 1.0 bp/side base case, sensitivity at 0.5/2.0 bp, verdicts at base only

**Decision:** As stated. All reported metrics net; shorts carry no borrow cost (intraday only).
**Why:** yfinance provides no quote data, so spread/slippage must be assumed; 1 bp/side is ~2–5× realistic all-in cost for retail-size SPY market orders — conservative per the brief. Judging verdicts only at the base case prevents sensitivity rows from becoming a menu of favorable assumptions.
**Downstream:** Engine cost hooks, sensitivity rows in reports, Test B's cost-drag interpretation.

## D-014 · 2026-07-04 · Gates before the hold-out; hold-outs are one-shot and demote permanently

**Decision:** A test's hold-out may be opened only if its walk-forward honesty curve has net Sharpe > 0 and ≥ 0.25 round trips/td (PLAN §7.3). Hold-outs run once, on frozen parameters; any post-hoc change permanently demotes later results on that hold-out to "exploratory."
**Why:** The hold-outs are non-renewable (the free data is exhausted — 730d/60d caps). Spending one on a strategy already failing in-sample buys nothing; re-running one after changes is self-deception with extra steps. In-sample iteration remains allowed, but every iteration must be appended here — the audit trail is the defense against garden-of-forking-paths tuning.
**Downstream:** Final-eval step preconditions (frozen-params file must exist; `data/holdout/` readable only by that step); the honest "gates never passed" project outcome.

## D-015 · 2026-07-04 · Half-day sessions excluded from trading; session boundaries inferred from data

**Decision:** Early-close sessions (e.g., 2024-11-29, 2024-12-24, 2025-07-03, 2025-11-28, 2025-12-24 — all in Test A's training segment; none in either hold-out or Test B) generate no trades. Detection is data-driven (last bar ends before 16:00), not a hard-coded holiday list. All time-of-day rules key off each session's *actual* close.
**Why:** A 13:00 close compresses the tradable window (arm 11:30 → cutoff 12:00) to a sliver for ~4–5 sessions/year of negligible opportunity; excluding them removes an edge-case family for free. Data-driven detection survives calendar surprises and half-day schedule changes.
**Downstream:** Cleaning rules (PLAN §3.5.7), F11, warm-up/cutoff logic keying off actual session close.

## D-016 · 2026-07-04 · Implementation deferred ⇒ window dates become a pre-registered derivation rule, resolved and logged at fetch time (PLAN v1.0 → v1.1)

**Decision:** The user confirmed implementation will start **after** v1.0's fetch deadline (2026-07-08, hard limit 2026-07-10), making the pinned calendar windows unobtainable. PLAN v1.1 therefore promotes the former "re-anchoring contingency" to the **canonical** path, generalized and tightened (PLAN §3.2):
- Fetch with **period-maximal requests** (5m `period="60d"`, 1h `period="730d"`, 1d `period="3y"`) — no boundary-date arithmetic against Yahoo's sliding caps, no risk of boundary errors, maximal data by construction.
- Derive windows **from the frozen data**: Test B = all complete regular sessions in the 5m pull; Test A end = last session strictly before Test B's start (carve preserved); Test A = all complete sessions up to that end.
- Derive splits by **fixed proportions**: Test A hold-out = last round(20%) of sessions, training in 5 equal contiguous blocks; Test B hold-out = last ⌊half⌋, training = first ⌈half⌉ in 3 equal contiguous blocks. (Proportions chosen to reproduce v1.0's worked-example geometry: ~88/18 td hold-outs.)
- **Mandatory pre-analysis log:** all resolved calendar dates go into `FETCH_MANIFEST.json` and a new HANDOFF.md entry **before any analysis step may run**. That log is the binding exact-date pre-registration record.
The v1.0 pinned dates remain in PLAN §3.3 as a clearly labeled worked example (hypothetical 2026-07-06 fetch).

**Why:** yfinance availability windows are measured backward from fetch time; with the fetch date unknown, exact-date pre-registration in the spec is impossible. But pre-registration's *purpose* — zero degrees of freedom after results are visible — survives unchanged by fixing the **rule** now and the **dates** at fetch, both strictly before the first backtest number exists. The rule is deterministic given the frozen data, so the implementer cannot window-shop.

**Supersedes (in part):** D-005 (fetch deadline and pinned-date scheme — freeze-at-fetch and manifest requirements unchanged); D-006 (enforcement mechanism only: the carve moves from a fetch-time `end` parameter to the resolution step + ingestion truncation and asserts — the disjointness *guarantee* is unchanged); D-007 (specific calendar boundaries → proportions; the split geometry and its power-floor reasoning are unchanged).

**Downstream:** Fetch step (period-based requests; new resolution + logging step; analysis blocked until the log exists); ingestion asserts (`max(Leg A clean) < min(Leg B)` at the logged bounds); PLAN §§1.2, 2.2, 3.2–3.4, 7.1, 7.2, 8.2, 11 updated; `memory [FABLE ONLY]/freeze-data-at-fetch.md` updated. One side effect: Test A no longer trims its start (v1.0 gave up ~4 weeks for deadline headroom; derive-at-fetch makes that unnecessary), so Test A gains ~4 weeks of history relative to v1.0.

## D-017 · 2026-07-04 · IMPLEMENTATION_PLAN.md created — architecture, stack, git protocol

**Decision:** The build plan for the coding model now lives in `IMPLEMENTATION_PLAN.md` (v1.0). Key architectural choices made there, recorded here for cold readers:
1. **Stack:** Python ≥3.11, venv at repo root, pinned `requirements.txt` (yfinance 0.2.65, pandas 2.2.3, numpy 2.1.3, pyarrow 18.1.0, matplotlib 3.9.3, pytest 8.3.4, tzdata 2024.2) with a log-the-substitution escape hatch if a pin is unavailable. No scipy, no calendar libs (sessions are data-driven per PLAN §5.5), no indicator libs (formulas must match PLAN §4.1 exactly).
2. **Module architecture:** flat package `vwaprev/` — config / contracts / fetch / resolve / clean / loader / indicators / engine / benchmark / metrics / walkforward / final_eval / report, plus `scripts/01–05` entrypoints and a synthetic-only test suite. Signals and execution deliberately share one module (`engine.py`): they are one state machine (position, z_prev, halt, entry counter interact); splitting them invites double-bookkeeping bugs in a literal implementer.
3. **Git protocol:** init now; spec docs baselined on `main`; all implementation on `feature/backtest-impl`; one commit per milestone (M0–M10, each with a Definition of Done); prescribed `.gitignore`.
4. **Committed data (deliberate exception to "don't commit data"):** `data/raw/*.parquet` + `FETCH_MANIFEST.json` + `resolved_windows.json` ARE committed — they are tiny (≪1 MB total) and constitute the reproducibility record itself; yfinance cannot regenerate them (no point-in-time guarantee, sliding windows). Derived `data/clean/` and `data/holdout/` are gitignored and rebuilt deterministically from raw.
5. **Reproducibility model:** deliberately NO as-of/end-date constant in config (would rot — see D-016); the anchor is fetch-once (manifest existence blocks refetch) + frozen committed files + `resolved_windows.json` + single seeded RNG (bootstrap CI only).
6. **Testing:** leakage-critical rules are numbered (R1–R12) and each mapped to named pytest tests (IMPLEMENTATION_PLAN §9), including two property tests worth highlighting: *prefix invariance* (indicators computed on `bars[:i+1]` must equal row i of full-session computation — catches any accidental future dependence) and *prior-session mutation invariance* (today's indicators bit-identical when yesterday is mutated/deleted — catches gap leakage). Build order puts these tests before any data plumbing exists.

**Why:** The implementer is a literal coding model; every judgment call left open becomes a silent plausible guess, and in backtesting those guesses are the dangerous kind. The plan therefore specifies signatures, data contracts (C1–C9), phase-ordered event loop, and edge-behavior tables rather than principles.
**Downstream:** All implementation work; reviewers should check code against IMPLEMENTATION_PLAN §7–9 contracts and PLAN.md semantics (precedence rule stated in IMPLEMENTATION_PLAN header: PLAN.md wins on what, IMPLEMENTATION_PLAN wins on how; conflicts must be logged here, not silently resolved).

## D-018 · 2026-07-04 · Spec ambiguities resolved during implementation planning

**Decision:** Twelve points where PLAN.md admits two readings (or is silent) were pre-resolved so the coder cannot guess. Authoritative statements live in IMPLEMENTATION_PLAN §13 and inline at the cited sections; summary with reasoning:

- **(a) "Missing bar inside a decision time's lookback" (PLAN §3.5.6) includes the session-to-date VWAP window**, not just the 2h σ̂ window. Consequence: a data hole un-arms every later decision that session (VWAP never heals intra-session). Chosen because it is the causal reading — decisions at T depend only on data ≤ T, and entries before a later hole remain valid (retroactively deleting them would itself be lookahead-flavored). Exits degrade gracefully: take-profit checks are skipped while z is uncomputable; stop and MOC always protect an open position.
- **(b) The σ̂ floor (F10) gates entries only; z remains defined below it and `z_prev` updates.** Otherwise one glitch bar would reset crossing state and re-enable level entries mid-session, i.e., a data glitch could *create* trades.
- **(c) Honesty-curve prefix with no eligible combo ⇒ that block contributes flat (0%) returns, flagged** — the honest "the procedure would not have traded," rather than skipping the block (which would bias the curve toward blocks where selection worked).
- **(d) Selection tie-breaks gain a final term: lower `k_stop`.** PLAN §7.2's list (median, min, turnover, k_entry) can still tie in principle; determinism requires a total order.
- **(e) Daily-loss halt (F7): base = equity at session open; realized (closed-trade) P&L only.** Unrealized risk is already bounded by the per-trade stop; marking-to-market would make the halt double-count the open position.
- **(f) Session close derivation: 16:00 if any bar starts ≥ 13:00, else 13:00**; bar `close_time = min(start + nominal, session close)`. Exactly right on all tradeable (full regular) sessions — the only place durations matter; best-effort on defective sessions, which are never traded.
- **(g/h/i/j/k/l)** Committed frozen data (see D-017.4); one-shot hold-out enforced by result-file marker + `allow_holdout` loader flag + frozen-params precondition; resolve-time sanity floors (≥250 A / ≥20 B tradeable sessions, abort below); benchmark day-1 entry at adjusted open with one-side cost each end; signals+execution merged into `engine.py`; stable raw filenames with resolved dates recorded in manifest/resolved-windows rather than filenames (satisfying PLAN §3.6's intent — the record — without unstable config paths).

**Why:** Each is the reading that preserves causality, determinism, or conservatism; none changes PLAN.md's semantics where PLAN.md actually speaks.
**Downstream:** `indicators.py` (a, b), `engine.py` (a, b, e), `walkforward.py` (c, d), `clean.py` (f), repo/git layout (g, l), `loader.py`/`final_eval.py` (h), `resolve.py` (i), `benchmark.py` (j), module map (k). If any of these later proves wrong, supersede here — do not silently diverge from IMPLEMENTATION_PLAN.

---

*(Append new entries below. Do not edit or delete entries above; to reverse a decision, append a superseding entry that references it.)*
