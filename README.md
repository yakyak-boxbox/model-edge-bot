# Model-Edge Bot — self-hosted, non-custodial

> ### 👉 New here? Follow **[QUICKSTART.md](QUICKSTART.md)** — click-by-click, ~10 min, no coding.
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

## Why BTC-anchored

We measured the real book depth at each signal. **BTC is the only market deep enough to put
size into** (~$3.6k at the ask per window — it scales to a crowd). ETH/SOL/XRP take small
size. The thinner alts can't absorb real orders, so the bot leaves them as context only.
Default `MEB_ASSETS=BTC`. First-in gets the most edge; capacity is finite.

## Sizing — built to *grow*, not to bleed

Size is **quarter-Kelly**, scaled by the live divergence and **hard-capped by the book depth**
and a per-window ceiling. For a +EV edge this is the growth-optimal size *and* the one that
won't blow you up — same math. Bet a % of your (growing) bankroll and let it compound.
Oversizing an estimated edge *reduces* long-run growth; that's why Kelly is fractional.

## Deploy (≈5 min)

1. **Fork / upload** this folder to a GitHub repo (or use Railway's "Deploy from repo").
2. On [Railway](https://railway.app): **New Project → Deploy** this repo.
3. Set **Variables** (see `.env.example`):
   - `SIGNAL_URL=https://app.judyscabinet.com`
   - `SIGNAL_TOKEN=` your token from **app.judyscabinet.com/setup**
   - `MEB_ASSETS=BTC`, `MEB_BANKROLL=100` (your numbers)
   - Leave `MEB_EXEC_LIVE` **unset or 0** for now.
4. Deploy. Open the logs — you'll see `🟢 DRY-RUN` and lines like:
   `[DRY] WOULD BUY  BTC DOWN (NO @ 0.41) · 12.0 ctr $4.90 · div -0.080 edge +0.06 · kelly`

## Going live (only when you're ready)

1. Watch a few **dry** windows — confirm the calls look sane.
2. Add your Kalshi key: `KALSHI_API_KEY_ID` + `KALSHI_PRIVATE_KEY_PEM` (full PEM text).
3. **Hand-test one small order** on Kalshi first so you know the key works.
4. Set `MEB_EXEC_LIVE=1`. The startup banner will warn you it's live. Orders are
   immediate-or-cancel at the signal's ask (never chases/overpays).

## Env vars

| var | default | meaning |
|-----|---------|---------|
| `SIGNAL_URL` / `SIGNAL_TOKEN` | — | the read-only signal feed + your token |
| `MEB_ASSETS` | `BTC` | comma list; BTC is the deep one |
| `MEB_MIN_DIV` | `0.05` | only act when \|model−market\| ≥ this |
| `MEB_BANKROLL` | `100` | sizing is a % of this |
| `MEB_KELLY_FRAC` | `0.25` | fraction of full Kelly |
| `MEB_MAX_WINDOW_FRAC` | `0.10` | max bankroll fraction per window |
| `MEB_DEPTH_FRAC` | `0.50` | max share of quoted book depth |
| `MEB_EXEC_LIVE` | `0` | **1 = place real orders** |
| `KALSHI_API_KEY_ID` / `KALSHI_PRIVATE_KEY_PEM` | — | your Kalshi RSA key (live only) |

## Honest disclaimer

Educational tool. The edge is real in forward testing but **small per-bet and noisy** — expect
losing windows and drawdowns; variance plays out over many bets. Past forward performance is not
a guarantee. You run the bot, you hold your own keys and funds, you place your own trades. Only
risk what you can afford to lose.
