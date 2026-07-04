"""vwaprev — interval-agnostic intraday VWAP-reversion backtest on SPY.

Flat package (no subpackages) implementing PLAN.md v1.1 per IMPLEMENTATION_PLAN.md v1.0.
Module dependency rule (IMPLEMENTATION_PLAN §3): config <- everything; contracts <- data
modules; indicators/engine import only config, contracts, pandas/numpy (never fetch/loader);
fetch is the only module importing yfinance; final_eval is the only module allowed to call
loader.load_segment(..., allow_holdout=True).
"""

__version__ = "1.0.0"
