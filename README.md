# Model-Edge Bot — self-hosted, non-custodial

[![Deploy on Railway](https://railway.com/button.svg)](https://railway.com/deploy/judy-agency-v2)

> ### 👉 New here? Click **Deploy on Railway** above, then follow **[QUICKSTART.md](QUICKSTART.md)** — ~10 min, no coding.
> The rest of this page is background detail.


A tiny bot you run on **your own Railway**, trading on **your own Kalshi account** with
**your own API key**. It follows one proven edge and nothing else.

## The edge (honest)

Judy's Cabinet runs a parameter-free fair-value model on the Kalshi 15-minute crypto
markets: `p_up = Φ((price − strike) / (vol·√t·price))`. On **live-uncertain** windows it
**out-calibrates the market** — forward-tested over 700+ graded windows at **+15.6¢/contract,
z≈9**, holding to settlement. The bigger the model-vs-market divergence, the bigger the edge.

Your bot reads that signal from the server (the model stays server-side), sizes the bet, and
buys the model's side **on your account**, then **holds to settle**. That's it. No scalping
(selling the spike loses — we tested it), no late-favorite lotto.

## Which assets

Only the markets that have **proven the edge** (net>0, z≥2 in forward testing):
`BTC, XRP, NEAR, DOGE, BNB, SOL`. The others stay off until they show strength — widen
`MEB_ASSETS` when they do. (Capacity note: BTC has by far the deepest book; the thinner
alts fill fewer users per window, so first-in gets the most edge.)

## Sizing & timing

- **Flat `FRAC` of bankroll per trade** (default 10%), hard-capped by the live book depth.
- Entries only in the **final ~3 minutes**, when the market is still uncertain (0.20–0.80),
  the model **diverges** from it, and the **regime isn't chop**.
- **Hold to settle** — no scalping, no per-trade stops (those bleed the edge).
- Orders cross with a small **fill buffer** so the taker order actually fills.

## Deploy (≈5 min)

1. **Fork / upload** this folder to a GitHub repo (or use Railway's "Deploy from repo").
2. On [Railway](https://railway.app): **New Project → Deploy** this repo.
3. Set **Variables** (see `.env.example`):
   - `SIGNAL_URL=https://app.judyscabinet.com`
   - `SIGNAL_TOKEN=` your token from **app.judyscabinet.com/setup**
   - `MEB_ASSETS=BTC,XRP,NEAR,DOGE,BNB,SOL`, `MEB_BANKROLL=100`, `MEB_FRAC=0.10` (your numbers)
   - Leave `MEB_EXEC_LIVE` **unset or 0** for now.
4. Deploy. Open the logs — you'll see `🟢 DRY-RUN`, a `✅ bot is ACTIVE and ON`, and lines like:
   `[DRY] WOULD BUY  BTC DOWN (NO @ 0.41->0.43) · 12.0 ctr $4.90 · div -0.080 edge +0.06 · TRENDING · FRAC 10%`

## Going live (only when you're ready)

1. Watch a few **dry** windows — confirm the calls look sane.
2. Add your Kalshi key: `KALSHI_API_KEY_ID` + `KALSHI_PRIVATE_KEY_PEM` (full PEM text).
3. **Hand-test one small order** on Kalshi first so you know the key works.
4. Set `MEB_EXEC_LIVE=1`. The startup banner warns you it's live, and the `$1 activation test`
   becomes a real trade on the first live BTC window — your proof it's on.

## Env vars

| var | default | meaning |
|-----|---------|---------|
| `SIGNAL_URL` / `SIGNAL_TOKEN` | — | the read-only signal feed + your token |
| `MEB_ASSETS` | `BTC,XRP,NEAR,DOGE,BNB,SOL` | proven-edge markets; widen as others prove out |
| `MEB_MIN_DIV` | `0.08` | only act when \|model−market\| ≥ this. <0.08 is near-noise in forward data; ≥0.08 is the proven +12–17¢/ctr pocket. |
| `MEB_SKIP_REGIMES` | `MIXED` | skip these regimes (chop); blank = trade all |
| `MEB_BANKROLL` | `100` | sizing is a % of this |
| `MEB_FRAC` | `0.10` | stake per trade = this fraction of bankroll |
| `MEB_DEPTH_FRAC` | `0.50` | max share of quoted book depth |
| `MEB_FILL_BUFFER` | `0.02` | pay up to this over the ask so the order fills |
| `MEB_DAY_STOP_FRAC` | `0` (off) | pause new entries once down this much on the day. Off by default — the edge is +EV and each bet is defined-risk, so the daily stop just interrupts compounding. Set e.g. `0.10` to re-enable. |
| `MEB_MAX_CONCURRENT` | `6` | max open positions at once |
| `MEB_MAX_DEPLOYED` | `0.20` | ceiling on **total** open stake at once (fraction of bankroll); `0` = off. Stops a burst of signals from stacking past this even though each trade is only 10%. |
| `MEB_EXEC_LIVE` | `0` | **1 = place real orders** |
| `KALSHI_API_KEY_ID` / `KALSHI_PRIVATE_KEY_PEM` | — | your Kalshi RSA key (live only) |

## Honest disclaimer

Educational tool. The edge is real in forward testing but **small per-bet and noisy** — expect
losing windows and drawdowns; variance plays out over many bets. Past forward performance is not
a guarantee. You run the bot, you hold your own keys and funds, you place your own trades. Only
risk what you can afford to lose.
