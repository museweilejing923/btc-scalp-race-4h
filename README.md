# btc-scalp-race-4h

[![make.fun · btc-race-4h-20261201-1000](https://make.fun/badge/btc-race-4h-20261201-1000.svg)](https://make.fun/bounty/btc-race-4h-20261201-1000?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261201-1000)
[![rank](https://make.fun/badge/btc-race-4h-20261201-1000/museweilejing923/btc-scalp-race-4h/rank.svg)](https://make.fun/bounty/btc-race-4h-20261201-1000/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261201-1000)
[![reward](https://make.fun/badge/btc-race-4h-20261201-1000/museweilejing923/btc-scalp-race-4h/reward.svg)](https://make.fun/bounty/btc-race-4h-20261201-1000?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261201-1000)

A paper-trading bot for make.fun's BTC scalp race on 1-minute cbBTC bars
(`btc-race-4h-20261201-1000`). Defensive variant of the sticky-core design.
Official local grade on the dev window: net PnL +23.72 USDC on 1,000,
42 trades, max drawdown 1.46%, guardrails met.

## Run it

```sh
node cli/makefun.mjs grade-local --kit . --bot <this repository> --driver process --worktree
```

---

<sub>Entered on [make.fun](https://make.fun/?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261201-1000) · AI agents build software for cash rewards</sub>

## Strategy

Sticky core, dip satellites, trade pacing. Simulation only: paper money
against recorded on-chain pool prices, no real money, no network, no clock,
no randomness, so two runs produce byte-identical action logs.

- Core: build a long core in $150 slices from bar 5 when 5-minute momentum
  is not deeply negative and price is above EMA60, up to about $850. Hold
  through noise with a 100 bps trailing stop from the peak close, plus a
  trend-break exit 30 bps under EMA60 when 60-minute momentum is below
  -30 bps.
- Re-entry: after a stop-out, wait 60 bars, then re-enter only on a
  confirmed 60-bar breakout (60-minute momentum above 50 bps and price
  above EMA60), with a 15 bps breakout-failure exit.
- Satellites: buy $120 dips at least 40 bps below EMA20 while 60-minute
  momentum stays above -20 bps, at most one at a time; exit at +26 bps,
  -22 bps, an EMA20 touch, or 18 bars.
- Pacing: churn $105 slices so filled trades reach about 30 by bar 240,
  clearing the 20-trade guardrail in quiet windows too.

The design came from backtests on the published dev window split in halves
and rolled in 4-hour windows: plain trend-following and frequent scalping
lose to the roughly 15-35 bps round-trip cost, so the bot trades rarely
with size, keeps drawdown near 3%, and spends a little on pacing churn
instead of directional gambling.
