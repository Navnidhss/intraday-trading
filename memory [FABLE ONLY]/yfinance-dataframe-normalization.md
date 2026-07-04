yfinance frames need explicit normalization at the fetch boundary — MultiIndex columns, version-dependent auto_adjust defaults, timezone, and the in-progress last bar all vary silently.

**Lesson.** Never pass a `yf.download()` result directly into analysis code. Normalize at the fetch boundary, once, behind a contract assert:
1. **Columns may be a MultiIndex** (`('Open','SPY')`) depending on version/arguments — flatten with `get_level_values(0)`, lower-case, and select exactly `open, high, low, close, volume` (drop `Adj Close`/`Dividends`/`Stock Splits` if present), cast float64.
2. **`auto_adjust`'s default flipped to `True` in newer yfinance versions** — never rely on the default; pass it explicitly per leg (this project: False for intraday strategy legs, True for the daily benchmark — the asymmetry is load-bearing, see `benchmark-dividends-asymmetry`).
3. **Timezone:** intraday indexes are usually tz-aware exchange time, but treat that as unverified — always `tz_convert("America/New_York")`; if the index arrives tz-naive, **raise** rather than localize by guess (a wrong guess shifts every session boundary). On Windows, pin the `tzdata` package or zoneinfo lookups fail.
4. **A fetch during market hours returns an in-progress final bar** (partial OHLCV that will change) — drop it, or fetch outside market hours so the rule is a no-op.

**Why it mattered.** Each of these fails silently: MultiIndex columns produce KeyErrors *later* (or worse, positional-column bugs), the auto_adjust flip rescales all history between environments, a mis-localized index shifts the 09:30 open to 13:30/14:30, and a partial last bar makes the newest data point irreproducible. All four are one-line fixes at the boundary and unfixable heisenbugs downstream.
