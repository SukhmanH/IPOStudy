# Does "Axum ADR V7 — Auction Delta Reversal" work?

Script: https://www.tradingview.com/script/hD8syeta-ADR/ (TombradyXbt). Pre-registered in
[`PREREGISTRATION.md`](PREREGISTRATION.md) (commit `e0caad6`) before any data was downloaded.

## Bottom line

**No.** The author's ±2 SD setup, with the ±1 SD setups turned off as recommended, **loses money on
Bitcoin and Ethereum in every year from 2021 to 2026, even before fees.** After Binance's fees it
loses about 0.1% per trade, with confidence intervals well below zero in both halves of the sample.
The pre-registered verdict is **DOES NOT WORK**.

The author does not claim it works. The page states: "Its profitability has not been established."

![Author's setup](figs/adr_equity.png)

## Results (Binance USDⓈ-M perpetuals, 1-minute bars, 2021-01 to 2026-10)

| BTCUSDT | Trades | Per day | Win rate | Break-even win rate | Avg per trade, before fees | Avg per trade, after fees | 95% CI (after fees) |
|---|---|---|---|---|---|---|---|
| **2 SD + delta, target 1 SD (author's setup)** | 2,830 | 1.3 | 38% | 51% | −0.03% | **−0.11%** | −0.13% to −0.10% |
| …2021–2023 | 1,308 | | 39% | 52% | −0.04% | −0.13% | −0.16% to −0.10% |
| …2024–2026 | 1,522 | | 37% | 51% | −0.01% | −0.10% | −0.12% to −0.08% |
| 2 SD + delta, target VWAP | 2,807 | 1.3 | 26% | 36% | −0.04% | −0.14% | −0.16% to −0.11% |
| 2 SD, **no delta filter** | 16,520 | 7.8 | 33% | 49% | −0.02% | −0.11% | −0.11% to −0.10% |
| 1 SD + delta (the setups the author turns off) | 6,401 | 3.0 | 47% | 57% | −0.02% | −0.11% | −0.13% to −0.09% |

**ETHUSDT replicates it.** The author's setup made 2,740 trades with a 40% win rate (48% needed),
averaging −0.01% before fees and −0.10% after (CI −0.13% to −0.07%). Every year from 2021 to 2026 was
negative for both coins.

What this means:

* **There is no gross edge.** Before fees the entries do no better than chance: the average result
  is about −0.2 to 0 R.
* **Fees then do the damage.** The stop sits a median 0.3% from entry, and a round trip costs
  0.07–0.11%, so fees eat roughly a third of each trade's risk.
* **The delta filter adds nothing.** Without it, the setup trades six times as often with the same
  pre-fee result. Real order-flow divergence did not separate good reversals from bad ones.
* **The 1 SD setups are no worse than the 2 SD ones.** Neither has an edge, so "1 SD is noise,
  2 SD is signal" is not supported.
* **Longs and shorts lose equally** (BTC −0.11% each).
* **The fill assumption doesn't matter.** Assuming the target was hit first whenever a minute bar
  touched both stop and target changed the exit of only 0.1% of trades, and the results stayed the
  same (`results/adr_robustness_generous_fills.csv`).

## How the indicator was reconstructed

The Pine code is hidden, so the rules come from the author's description. All of them were fixed in
the pre-registration.

* **Bands:** daily VWAP anchored at 00:00 UTC, with volume-weighted standard-deviation bands built
  the way TradingView's `ta.vwap` builds them.
* **Delta:** real aggressor delta from Binance's taker-buy volume.
* **Divergence:** a new extreme beyond ±2 SD that delta doesn't confirm.
* **Entry:** a bar that closes back inside the band with opposing aggression (delta against the
  move, at least average volume).
* **Stop and target:** stop at the auction extreme; target ±1 SD (or VWAP), tracked as the band moves.
* **Hours:** 12 AM–4 PM Pacific only, with a time exit at 4 PM.
* **Positions:** one at a time.

The author calls the tool discretionary and lists other confluences (key levels, session highs and
lows, market structure). This test can only judge the mechanical core. That core is what the
indicator's labels flag, and it has no edge on its own.

## Limitations

* **It is a reconstruction.** The author's code may define divergence, aggression or the reclaim
  differently.
* **Markets.** Only BTC and ETH perpetuals on Binance were tested. Stocks and futures with 1-minute
  delta data were not available for free.
* **Fees.** VIP-0 fees were used. Lower fee tiers would shrink the loss, but the edge before fees is
  already about zero or negative.

## Reproduce

```bash
pip install pandas numpy pyarrow requests numba matplotlib
python3 -I adr_test/src/fetch_binance.py   # 140 monthly files, checksum-verified (~3 min)
python3 adr_test/src/adr_backtest.py       # all variants + robustness + figure (~2 min)
```
