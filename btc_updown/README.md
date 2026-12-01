# HAR + Student-t on Polymarket BTC 15-minute Up/Down — backtest

Test of a strategy circulated online: forecast remaining-window BTC variance with a HAR model
(`ln v_τ = β0 + β1 ln RV1 + β5 ln RV5 + β15 ln RV15`), value "Up" with a Student-t
(`p_up = 1 − T_ν((ln(K/S) − μ)/s_τ)`), buy when modeled edge after fees clears a threshold,
hold to settlement. The post cites the trader `antsaslyku`.

## Data (Jun 1 – Nov 30 2026)
- 17,558 Polymarket BTC 15m markets: actual resolution + 1-minute price-history snapshots (book midpoint).
- Binance BTCUSDT 1-second closes (data.binance.vision) and Coinbase 1-minute candles.
- One live window (Dec 1, 18:30–18:45 UTC) of the real order book at 1 Hz alongside Coinbase BTC.
- antsaslyku's last 30 days of activity (49k trades) + lifetime leaderboard stats.

Costs: buy at mid + 0.5c (live median spread = 1.0c) plus taker fee **0.07·p·(1−p)** per share
(verified exactly against fees charged on antsaslyku's fills). HAR and ν (= 4.2) fit on
Jun 1 – Jul 15 only; all results below are out-of-sample.

## Things the post leaves out
1. **The settlement rule changed on Aug 7 2026.** Before: end spot ≥ start spot. After: Chainlink
   "TWAP". Outcomes match *60-second TWAP over the final minute ≥ 60-second TWAP before the start*
   98.4% of the time (a full-window average matches only 82.7%). The posted model is a terminal-price
   digital and is mis-specified for today's markets; `twap-adj` models the verified rule.
2. **Fees are large**: 1.75c per share at 50c. Most of a "5c edge" is spread + fee.
3. **Polymarket's price-history timestamps lag the book by ~10 s.** Live recording: the real book
   follows BTC within ~1 s; each snapshot matches the live mid from ~10 s before its stamp
   (`results/live_1796149800.txt`, `results/quote_timing.txt`). So "model BTC price at stamp − 10 s"
   is the zero-latency, same-instant comparison. Using BTC at stamp − 2 s is look-ahead.

## Results (OOS, one entry per market, 5c threshold; P&L per $1 contract, cents)

| BTC info used vs snapshot stamp | −2 s (look-ahead) | **−10 s (same instant)** | −30 s | −60 s |
|---|---|---|---|---|
| End-rule markets (Jul 15–Aug 6), model as posted | +2.5 | **−1.6** | −0.7 | −0.6 |
| TWAP markets (Aug 7–Nov 30), model as posted | +3.8 | **+1.1** (t 2.3) | −2.5 | −2.2 |
| TWAP markets, TWAP-adjusted HAR+t | +5.7 | **+2.3** (t 4.7, CI 1.4–3.3) | −2.3 | −2.1 |
| TWAP markets, constant-vol normal baseline | +2.4 | **−0.3** | −2.6 | −2.1 |

Forecast accuracy (Brier, lower is better) at the same instant: Polymarket mid 0.1606, TWAP-adjusted
model 0.1614, model as posted 0.1660, constant-vol 0.1688. The market price is at least as accurate
as the model; the model adds a little information when blended at zero latency, none at 30 s.

Modeled edge is badly overstated: across all quotes, buckets with 5–10c modeled edge realize about
−0.5 to −2.6c.

## Verdict
- As posted (terminal-price model), it does not make money after fees on the old markets and is
  marginal (+1c, t≈2) on today's TWAP markets even with zero latency.
- Corrected for the TWAP rule, HAR + Student-t beats a naive volatility model and shows ~+2c per
  contract **only if orders land at the same instant BTC moves**. With ~20 s of staleness it loses
  ~2c per contract. This is a speed game against other bots, not a valuation edge.
- Capacity is small: median $326 at the best ask, ~$2.7k within 3c; ~70 qualifying markets/day.
- antsaslyku: lifetime +$111k on $17.9M volume (≈0.6%). Last 30 days: 49k buys, median $5, mostly
  BTC 5-minute markets; ≈ −$5.9k on $275k deployed if all fills were taker (+$2.7k before fees);
  10 of 31 days positive. The quoted "top trades" are hand-picked tails.

Caveats: one live window for the timestamp offset; mid-history is a 1-minute snapshot, not full
depth; fills assume size available at the top of book; thresholds were swept (results are
monotone in threshold, so multiple-testing risk is modest).

## Reproduce
```
python src/fetch_btc.py 1780185600 1796148000 data/btc_1m.csv
python src/fetch_binance_1s.py 1780185600 1796083200 data/btc_1s.npy
python src/fetch_pm.py 1780272000 1796083200 data/pm_all.jsonl
python src/backtest_1s.py 10          # LAG seconds; also run 2 30 60
python src/quote_timing.py
python src/fetch_trader.py <wallet> data/trader_activity.json 1793491200 && python src/analyze_trader.py
python src/live_record.py && python src/live_analyze.py <window_ts>
```
`src/backtest.py` is the first minute-grid version (superseded by `backtest_1s.py`).
