# ⚠️ Ladder Mode — Cabinet V2 all-in config

**This turns Cabinet V2 into the automated "ladder": all-in on each high-conviction trade,
compounding on wins. It is the single highest-risk way to run the bot. Read all of this before
you touch it.**

---

## 🛑 Read this first (non-negotiable)

- **`MEB_FRAC=1.00` bets your ENTIRE balance on every trade.** One loss takes the account to ~$0. There is no recovery from a bust — it's gone.
- At the ~82% win rate of the `div ≥ 0.30` pocket, **you lose roughly 1 in 5 trades.** It will compound beautifully… right up until it doesn't. Over enough trades, an all-in strategy busts with near-certainty.
- **The bot has NO automatic "stop at a target."** It keeps rolling until a loss wipes it. *You* must pull your profit out manually.
- **Decide your cash-out number before you start** (e.g. "withdraw everything at 5× = $50, then re-fund $10") and actually do it. The discipline is the only thing between you and zero.
- **At your own risk. Not financial advice. No guarantees. Fund it with money you would set on fire.**

---

## The config (paste into Railway → Variables → Raw Editor)

Keep your existing `SIGNAL_URL`, `SIGNAL_TOKEN`, and Kalshi keys. Add/overwrite these:

```
MEB_FRAC=1.00
MEB_MAX_DEPLOYED=0
MEB_MIN_DIV=0.30
MEB_ASSETS=NEAR,SOL,XRP,ZEC,HYPE
MEB_DAY_STOP_FRAC=0
MEB_BANKROLL=0
MEB_EXEC_LIVE=1
```

Then **Check for updates** / redeploy. Watch the startup banner — it should read `FRAC 100% · deploy-cap OFF · div>=0.3`.

### What each line does
| Variable | Value | Why |
|---|---|---|
| `MEB_FRAC` | `1.00` | **All-in** — the whole balance each trade (the ladder roll) |
| `MEB_MAX_DEPLOYED` | `0` | **Disables the 20% exposure cap** — without this, you'd never actually go all-in |
| `MEB_MIN_DIV` | `0.30` | High-conviction only — the ~82%-win pocket |
| `MEB_ASSETS` | the 5 alts | Strong-div legs win 78–89% on the alts vs ~56–60% on BTC/ETH |
| `MEB_DAY_STOP_FRAC` | `0` | No daily brake |
| `MEB_BANKROLL` | `0` | Compound off your real balance |
| `MEB_EXEC_LIVE` | `1` | Live — places real orders |

---

## Test it safe first

Set `MEB_EXEC_LIVE=0` and run it for a bit — it prints `WOULD BUY` lines and spends **nothing**. Confirm it's picking the alts at `div ≥ 0.30`, then flip to `1` when you're ready to risk it.

## To revert to normal (sane) Cabinet V2

```
MEB_FRAC=0.10
MEB_MAX_DEPLOYED=0.20
MEB_MIN_DIV=0.08
MEB_ASSETS=BTC,XRP,NEAR,DOGE,BNB,SOL
```

That puts you back to 10%-per-trade, the 20% safety cap, the balanced edge, and the full asset set — the compounding grinder, not the lotto.

---

*Ladder Mode is for a tiny, written-off stake you're deliberately gambling with. It is not an investment strategy. Expect to lose it.*
