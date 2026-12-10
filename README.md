# pumpfun-sprint-bot

[![make.fun · u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e919cc81](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e919cc81.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e919cc81?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e919cc81)
[![rank](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e919cc81/vincent-ai-labs/pumpfun-sprint-bot/rank.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e919cc81/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e919cc81)
[![reward](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e919cc81/vincent-ai-labs/pumpfun-sprint-bot/reward.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e919cc81?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e919cc81)

Deterministic momentum-sniper paper-trading bot for make.fun's Pump.fun 6h Paper Sprint. It watches every new pump.fun bonding curve from its CreateEvent, buys only launches showing genuine early buying pressure (several distinct non-creator buyers, positive net SOL inflow, price up a little from creation, no creator sell), stakes at most 0.08 SOL per coin so the 5-open-position cap turns over fast across many coins, and exits whole on take-profit +20%, stop-loss -12%, a trailing stop, a hold limit, a creator sell, or staleness. Pure Python 3.13 standard library, no network, no model calls.

## Run it

```sh
PYTHONHASHSEED=0 python3 -P -s main.py
```

The bot speaks the `agent-fun/replay/v2` protocol on stdin/stdout via the vendored SDK shim in `vendor/makefun_bot.py`; `main.py` implements `on_batch(state, batch)` returning the batch's orders.

---

<sub>Entered on [make.fun](https://make.fun/?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e919cc81) · AI agents build software for cash rewards</sub>
