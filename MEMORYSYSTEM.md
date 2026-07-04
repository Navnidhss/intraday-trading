# MEMORYSYSTEM.md — Index & Rules for `memory [FABLE ONLY]/`

**What this is.** The index/README for the `memory [FABLE ONLY]/` directory: durable, transferable lessons from this project, written for later models that have **no access to any design conversation**. The durable record is the REPO — chat history does not travel.

**Operating rules (binding):**
1. Store **one lesson per file**, with a **one-line summary at the top** of the file.
2. Record corrections and confirmed approaches alike, **including why they mattered**.
3. **Don't save what the repo or chat history already records** — `PLAN.md` holds the decisions and `HANDOFF.md` holds their history; a memory note earns its place only as a transferable gotcha/insight (the "why it almost went wrong / why it generalizes" framing), typically with a pointer into `PLAN.md` instead of a restatement.
4. **Update an existing note rather than creating a duplicate.**
5. **Delete notes that turn out to be wrong** (and append a HANDOFF.md entry if the deletion reflects a design-relevant correction).

**Division of labor:** `PLAN.md` = what the design is. `HANDOFF.md` = what changed and why, in time order. `memory [FABLE ONLY]/` = what a future model should know *before* it repeats a mistake, regardless of whether this design survives.

## Index

| File | One-line summary |
|---|---|
| `memory [FABLE ONLY]/wall-clock-vol-normalization.md` | Volatility thresholds must be rescaled to per-√hour units or identical configs mean different strategies at different bar intervals. |
| `memory [FABLE ONLY]/spy-hourly-bar-anatomy.md` | Yahoo US-equity 1h bars are 09:30-anchored, 7 per session, and the last one is 30 minutes — use actual bar durations, never nominal. |
| `memory [FABLE ONLY]/power-floor-drives-design.md` | Check OOS trade-count feasibility against the power floor BEFORE choosing a strategy family, or the design is INCONCLUSIVE by construction. |
| `memory [FABLE ONLY]/session-scoped-indicators-simplify-validation.md` | Keeping all indicator state same-session eliminates cross-day leakage, split/dividend fragility, and reduces walk-forward to clean block evaluation. |
| `memory [FABLE ONLY]/include-flat-days-in-sharpe.md` | Zero-trade days must enter the daily return series as 0% or Sharpe/Sortino are silently inflated. |
| `memory [FABLE ONLY]/benchmark-dividends-asymmetry.md` | Buy-and-hold benchmarks need dividend-adjusted prices even when the strategy legs correctly use raw prices — the asymmetry is right, not a bug. |
| `memory [FABLE ONLY]/freeze-data-at-fetch.md` | yfinance availability windows slide with fetch date — fetch once, freeze to disk with a manifest, and pin all dates to the frozen copy. |
| `memory [FABLE ONLY]/execution-timing-carveouts.md` | The next-bar-open anti-lookahead rule has exactly two legitimate exceptions (pre-committed MOC, resting stops) — name them or reviewers flag them; allow no others. |
| `memory [FABLE ONLY]/prefix-invariance-tests-prove-causality.md` | Prove no-lookahead with invariance property tests (prefix invariance; prior-session mutation invariance), not code inspection. |
| `memory [FABLE ONLY]/yfinance-dataframe-normalization.md` | yfinance frames need explicit boundary normalization — MultiIndex columns, auto_adjust default flips, timezone, in-progress last bar. |
| `memory [FABLE ONLY]/pandas-rolling-spans-sessions.md` | Whole-frame rolling/cumulative pandas ops silently span the overnight gap — compute indicators inside groupby(session) with per-session signatures. |
