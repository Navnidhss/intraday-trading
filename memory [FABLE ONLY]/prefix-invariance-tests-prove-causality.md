Prove no-lookahead with invariance property tests: prefix invariance (indicators) and prior-session mutation invariance (gap isolation) — not by code inspection.

**Lesson.** Two cheap property tests mechanically catch the silent leakage bugs that code review routinely misses:
1. **Prefix invariance:** for every row i of a synthetic session, `indicators(bars[:i+1]).iloc[i]` must equal `indicators(bars).iloc[i]` exactly. Any accidental future dependence — a `.shift(-1)`, a centered rolling window, a full-frame normalization — breaks the equality immediately, whatever its cause.
2. **Prior-session mutation invariance:** today's indicators/decisions must be bit-identical when yesterday's session is deleted or replaced with 10× volatility data. This catches overnight-gap leakage (e.g., a rolling window computed over a concatenated multi-day frame) without needing to know where it crept in.

Both run on synthetic frames in milliseconds and assert *properties*, so they keep protecting the code through refactors. In this project they are tests T-prefix and T-gap (IMPLEMENTATION_PLAN.md §7.5, §9), scheduled before any data plumbing exists.

**Why it mattered.** Lookahead and gap leakage are the two bug classes that produce beautiful backtests and worthless strategies, and they are invisible in output (nothing crashes; Sharpe just quietly inflates). Point-wise example tests ("z at 11:30 == −1.25") verify formulas but not causality; only invariance tests verify causality itself.
