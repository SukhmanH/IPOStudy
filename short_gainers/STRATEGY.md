# Day-2 Opening Fade: trading rules

Written 2026-11-28, before `strategy_backtest.py` was run. The rules come from the earlier
findings:
* skip earnings-day gainers (H2, chosen on 2010–18 and held up on 2019–26);
* require a prior close of $5+ (borrowable names);
* the fade happens at the open (intraday addendum).

The two exits come from different strength of evidence. **A** (cover at the close) has 16 years of
data. **B** (cover at 10:30) was found after looking at the 2023–26 hourly data. Neither backtest
below is new evidence: they replay rules that were partly chosen by looking at the same history. The
forward paper ledger in `live/` is the real test.

## Each evening, after the close (day t)

1. Take the day's **10 biggest gainers** among stocks that:
   * rose at least 10% from the prior close;
   * closed at an actual traded price of $5 or more;
   * traded at least $10M that day;
   * have been listed at least 60 trading days.

   Common shares and ADRs only; no warrants, units, preferreds or funds.
2. Cross off any that **reported earnings** that day or the day before.
3. Cross off any whose **prior close (day t−1) was under $5**.
4. Whatever is left (0 to 10 names) is tomorrow's short list.

## Next morning (day t+1)

5. **Short each name at the 9:30 open.** Skip it if:
   * it opens under $5; or
   * it opens 10% or more below yesterday's close, because the short-sale restriction (Rule 201)
     would be in force.
6. **Size:** 3% of account equity per name. At most 10 names, so at most 30% of the account is
   short.
7. **Cover:**
   * **B (primary):** at 10:30 ET;
   * **A:** at the 4:00 pm close.

   Never hold overnight. That also means no overnight borrow fee.

## Account and costs (Wealthsimple USD margin account)

| Item | Assumption |
|---|---|
| Commission | $0 |
| Currency conversion on trades | none: trades settle in the USD account |
| USD account fee | $10 CAD/month, about US$7.20 (free on Premium and Generation) |
| Funding the USD account | one-time CAD→USD conversion: 1% for $10k–25k (applied to the starting $10,000) |
| SEC fee | $27.80 per $1M sold, on the short sale |
| FINRA trading activity fee | $0.000166 per share sold, max $8.30 |
| Slippage / spread | 0.25% per round trip (sensitivities 0.10% and 0.50%) |
| Borrow fee | none: no position is held overnight |
| Starting equity | US$10,000; results scale with account size until liquidity limits |

**Sensitivities, also fixed now:**
* 2% and 5% per name;
* a +25% disaster buy-stop, filled at +26%;
* starting in 2019 instead of 2010;
* a CAD account, which adds the 1.5% conversion fee on each order (+3% per round trip).

## Not modeled

* Whether Wealthsimple can locate shares to short.
* Trading halts.
* Your actual fill at the open versus the official open.

Record these in the paper ledger, because they decide whether the backtest is achievable.
