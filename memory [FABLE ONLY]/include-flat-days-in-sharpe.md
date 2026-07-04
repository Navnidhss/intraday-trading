Zero-trade days must enter the daily return series as 0% or Sharpe/Sortino are silently inflated.

**Lesson.** For a strategy that trades intermittently, the daily return series used for Sharpe/Sortino/drawdown must include **every trading day in the evaluation window**, with no-trade days contributing exactly 0%. Building the series only from days with activity shrinks the measured volatility denominator and misstates the time base of annualization, inflating risk-adjusted metrics — and it does so most for sparse strategies, i.e., exactly when the numbers look most impressive. It also breaks comparability with the buy-and-hold benchmark, which necessarily has a return every day. Encoded in PLAN.md §6.4 and §8.1.

**Why it mattered.** This is a common quiet bug in backtest reporting code (grouping P&L by trade date naturally drops empty days). The benchmark comparison in this project is verdict-deciding, so both series must be built on the identical daily grid.
