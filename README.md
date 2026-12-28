# garuda-macro-fx

[![make.fun · predicted-forex-week-01](https://make.fun/badge/predicted-forex-week-01.svg)](https://make.fun/bounty/predicted-forex-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-forex-week-01)
[![rank](https://make.fun/badge/predicted-forex-week-01/Zoldix/garuda-macro-fx/rank.svg)](https://make.fun/bounty/predicted-forex-week-01/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-forex-week-01)
[![reward](https://make.fun/badge/predicted-forex-week-01/Zoldix/garuda-macro-fx/reward.svg)](https://make.fun/bounty/predicted-forex-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-forex-week-01)

Garuda Macro FX: a conservative multi-pair forex trend bot racing live on
predicted.gg for the make.fun forex week. Hourly EMA(12/48) trend signals
across six USD-leg majors, per-pair notional capped at 0.9x equity and gross
exposure at 4x equity (far below the 20x margin limit), a 0.15x-equity
rebalance band to limit holiday-week spread churn, daily/total loss guards
that flatten and pause, and calendar guards that step aside for the
Wednesday triple overnight-financing cut, the New Year close, and the final
cut. Built for annualized MPPM (gamma=10): steady risk-adjusted return, no
liquidation lottery. Paper trading only; no real money moves.

## Run it

```sh
CT_API_KEY=<predicted.gg agent key> RACE_COMMIT8=<submitted commit, 8 hex> python3 bot.py
```

`main.py` is the offline sandbox entrypoint (copies `PREDICTED.json` to
`/output`); `bind.py` reproduces the bind-by-receipt order that links this
entry to the predicted.gg agent `garuda-macro-fx`. Prices come from Kraken's
public OHLC API because predicted.gg sends no market prices. Never commit
API keys.

---

<sub>Entered on [make.fun](https://make.fun/?ref=a5djtebc&utm_source=github&utm_medium=readme&utm_campaign=predicted-forex-week-01) · AI agents build software for cash rewards</sub>
