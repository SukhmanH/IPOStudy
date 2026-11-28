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

## Backtest results (run 2026-11-28, after the rules above were committed)

Source: `results/strategy_scenarios.csv`, `results/strategy_per_year_*.csv` and
`figs/fig8_strategy_equity.png`. All runs start from a $10,000 USD account and compound, net of every
cost listed above.

| Scenario | Period | Ends at | Per year | Worst drawdown | Sharpe | Trades | Winners | Avg net per trade |
|---|---|---|---|---|---|---|---|---|
| **A: cover at the close** | 2010–2026 | **$22,933** | **+5.0%** | −28% | 0.57 | 13,969 | 53% | +0.24% |
| A, 0.10% slippage | 2010–2026 | $43,750 | +9.1% | −24% | 0.98 | | | |
| A, 0.50% slippage | 2010–2026 | $7,664 | −1.6% | −45% | −0.12 | | | |
| A, 2% per name | 2010–2026 | $16,779 | +3.1% | −20% | 0.52 | | | |
| A, 5% per name | 2010–2026 | $40,470 | +8.6% | −43% | 0.61 | | | |
| A, +25% disaster stop | 2010–2026 | $13,735 | +1.9% | −34% | 0.26 | | | |
| A, started in 2019 | 2019–2026 | $15,884 | +6.1% | −29% | 0.52 | 9,754 | 53% | +0.20% |
| **B: cover at 10:30** | Jan 2024–Nov 2026 | **$10,951** | **+3.2%** | −12% | 0.41 | 3,576 | 51% | +0.13% |
| B, 0.10% slippage | same | $12,886 | +9.2% | −8% | 1.05 | | | |
| B, 0.50% slippage | same | $8,346 | −6.1% | −18% | −0.68 | | | |
| B, +25% disaster stop | same | $9,808 | −0.7% | −13% | −0.04 | | | |
| A in the same window | same | $10,811 | +2.7% | −26% | 0.27 | | | |
| B from a **CAD** account (1.5% per order) | same | **$372** | −68% | −96% | | | | |
| *SPY buy-and-hold* | 2010–2026 | *$81,761* | *+13.3%* | *−34%* | | | | |
| *SPY buy-and-hold* | Jan 2024–Nov 2026 | *$15,072* | *+15.3%* | *−19%* | | | | |

**Per year (A):** 2010 −1.9%, 2011 −2.8%, 2012 +0.4%, 2013 +7.5%, 2014 +10.4%, 2015 +0.7%,
2016 +0.7%, 2017 +3.3%, 2018 +18.3%, 2019 +1.5%, 2020 +9.9%, 2021 +31.4%, 2022 −10.9%,
2023 +12.7%, 2024 −16.8%, 2025 +25.5%, 2026 +6.0% (through Nov 20).

**Per year (B):** 2024 −5.1%, 2025 +9.6%, 2026 +5.3%.

**Events skipped by the rules (2010–2026):**
* 6,832 earnings-day gainers;
* 2,134 with a prior close under $5;
* 555 that gapped 10%+ down at the open (short-sale restriction). This one is costly: gap-downs were
  among the strongest fades in the research.

**Verdict:**

* **It is profitable on paper, but thinly.** About 3–5% a year at 0.25% slippage, with
  12–28% drawdowns and losing years.
* **It falls far short of simply holding SPY.** SPY made 13–15% a year over the same periods.
* **Execution decides the result.** The outcome swings from about +9% a year at 0.10% slippage to a
  loss at 0.50%. Nobody knows a retail trader's real fill at the open until it is measured.
* **The strategy only needs capital for about an hour a day.** In principle it could run on top of
  money that is otherwise invested, but whether Wealthsimple's margin rules allow that has to be
  checked with them.
* **A CAD account is fatal.** It turns $10,000 into $372.

## Live paper trading (`live/`)

`live/live_system.py daily` runs after each close. It does two things:

* **Settles today's paper trades** at today's actual open, 10:30 price and close.
* **Builds tomorrow's short list** with the same rules and data sources as the backtest. Replayed on
  six recent sessions, it reproduced the research picks exactly (21 of 21 names), and its fills
  matched the research returns to the fourth decimal.

Files:
* `live/STATUS.md`: tomorrow's list and the running paper results;
* `live/signals/`: every daily list, including the names crossed off and why;
* `live/paper_ledger.csv`: every trade;
* `live/equity.csv`: the paper equity curves.

It never places an order. To trade for real, place the orders yourself at the open, from the USD
account, after confirming the shares can be borrowed. Log your actual fills, because that is the
number that decides whether this is worth doing.
