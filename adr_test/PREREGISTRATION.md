# Pre-registration: testing "Axum ADR V7 — Auction Delta Reversal"

**Written 2026-11-29, before any data was downloaded.** Committed to git before the backtest runs.

## What is being tested

The script is TradingView "ADR" by TombradyXbt: https://www.tradingview.com/script/hD8syeta-ADR/
The author's description, paraphrased:

* daily-VWAP standard-deviation bands;
* "Secondary Delta": a new high or low that volume delta does not confirm;
* a **short** on rejection of the +2 SD band after bearish delta divergence, and a **long** on a
  reclaim of −2 SD after bullish divergence;
* target ±1 SD or VWAP; invalidation at the auction high or low;
* 1-minute chart, 1 SD setups OFF, 2 SD setups ON, trading 12 AM–4 PM Pacific.

The author makes **no performance claim** and writes that profitability "has not been established".
The user's question is whether the 2 SD setups work with the 1 SD setups disabled.

**The Pine source is not visible**, so the rules below are a mechanical reconstruction of the
description. The author calls the tool discretionary, so the test can only judge the mechanical core.

## Data

* Binance USDⓈ-M perpetual futures, 1-minute klines, from data.binance.vision.
* **BTCUSDT is primary; ETHUSDT is the replication.**
* Window: 2021-01 to 2026-10, complete months. Monthly files are checksum-verified.
* Real order flow: each bar carries `taker_buy_volume`, so bar delta = 2 × taker_buy_volume − volume.
  This is the actual aggressor imbalance, not a tick-rule estimate.

## Indicator (reconstruction, fixed now)

* **Session:** a daily VWAP anchored at 00:00 UTC, TradingView's session anchor for Binance.
* **Prices:** source = hlc3 of each 1-minute bar.
  * VWAP = Σ(v·hlc3) / Σv since the anchor.
  * SD = √(Σ(v·hlc3²) / Σv − VWAP²), the volume-weighted deviation TradingView's `ta.vwap` bands use.
  * Bands are VWAP ± 1·SD and VWAP ± 2·SD.
* **Excursion (the "auction") above +2 SD:** starts at the first bar whose high exceeds the +2 SD
  band and lasts until a signal fires or price returns to VWAP. The auction high is the highest high
  inside it.
* **Bearish divergence:** inside the excursion, a bar sets a new auction high while its own delta is
  ≤ 0 (buyers did not drive the new high).
* **SHORT signal**, all on the same closed bar, inside the trading window:
  * a bearish divergence has occurred earlier in this excursion;
  * the bar **closes back below +2 SD** (rejection);
  * **opposing aggression**: bar delta < 0, and bar volume ≥ the average of the prior 20 bars.
* **LONG signal:** the exact mirror, using the −2 SD excursion, the auction low, a bullish divergence
  (new low with delta ≥ 0), a close back above −2 SD, and delta > 0.

## Trade rules

* **Entry:** at the signal bar's close.
* **Stop:** the auction extreme (high for shorts, low for longs).
* **Target (primary):** the ±1 SD band, re-evaluated every bar as the band moves. A short exits when
  a bar's low reaches the current +1 SD band.
* **Time exit:** the end of the trading window (4 PM Pacific). The VWAP resets at 00:00 UTC.
* **Fills:**
  * If a bar touches both stop and target, the **stop is assumed first**.
  * Stops fill at the stop price plus 0.01% slippage.
  * Targets fill at the band.
* **Positions:** one at a time per symbol. Signals while a trade is open are ignored.
* **Window:** signals only between 12:00 AM and 4:00 PM America/Los_Angeles (DST-aware).

## Costs (Binance USDⓈ-M, VIP 0)

| Leg | Fee |
|---|---|
| Entry (market) | taker 0.05% |
| Target exit (limit) | maker 0.02% |
| Stop or time exit (market) | taker 0.05% |

Results are also reported gross of fees.

## Variants (fixed now; all reported)

| Variant | Description |
|---|---|
| **V0 (primary)** | The author's 2 SD setup as above, target ±1 SD |
| V0-VWAP | Same, target VWAP |
| V1 | 2 SD reclaim **without** the delta conditions (no divergence, no aggression filter), target ±1 SD: does order flow add anything? |
| V2 | **1 SD setups** (excursion beyond ±1 SD, reclaim of ±1 SD, same delta conditions, target VWAP): the setups the author says to turn off |

## Decision rule (verbatim)

**V0 on BTCUSDT "works" iff its mean net return per trade is positive with a 95% day-clustered
bootstrap CI excluding zero in BOTH halves: 2021-01 to 2023-12, and 2024-01 to 2026-10.**
Otherwise the honest conclusion is that the mechanical 2 SD delta-reversal setup has no edge after
fees.

ETHUSDT and the other variants are reported as replication and context, never promoted. Also
reported:
* win rate and the break-even win rate implied by the actual reward:risk;
* average R;
* longs versus shorts;
* per-year results;
* trades per day.
