# 🚀 Quick Start — get the bot running in ~10 minutes

No coding. You'll copy/paste a few values into a web dashboard. That's it.
Start in **dry-run** (watches and prints, spends nothing). Go live later when you're ready.

Gary will send you **two things** — keep them handy:
- a **repo invite** (GitHub)
- your **SIGNAL_TOKEN** (a long code)

---

## Step 1 — Accept the GitHub invite (1 min)

1. Open your email (or https://github.com/notifications) for an invite to **yakyak-boxbox/model-edge-bot**.
2. Click **Accept invitation**.
   - No GitHub account? Make a free one at https://github.com/signup first, tell Gary your username, and he'll re-send.

---

## Step 2 — Create a Railway account (2 min)

1. Go to **https://railway.app** → **Login** → **Login with GitHub** (easiest — it links everything).
2. Railway may ask for a card to run a bot 24/7 (it's usage-based, a dollar or two a month). Add one when it asks.

---

## Step 3 — Deploy the bot (3 min)

**Fastest (if the repo page shows a "Deploy on Railway" button):** click it, and skip to Step 4.

Otherwise, deploy from the repo manually:

1. Click **New Project** → **Deploy from GitHub repo**.
2. If it's your first time: click **Configure GitHub App**, and give Railway access to the **model-edge-bot** repo (you can pick "only select repositories").
3. Back on Railway, choose **model-edge-bot** from the list.
4. Railway starts building automatically. Let it finish (you'll see a green check). It will probably **crash once** — that's fine, it just needs its settings, which you add next.

---

## Step 4 — Paste the settings (3 min)

1. Click the **service box** (the tile named *model-edge-bot*).
2. Open the **Variables** tab → click **Raw Editor** (or "+ New Variable").
3. Paste this block, then **swap in your token** on the `SIGNAL_TOKEN` line:

```
SIGNAL_URL=https://app.judyscabinet.com
SIGNAL_TOKEN=PASTE_THE_TOKEN_GARY_SENT_YOU
MEB_ASSETS=BTC,XRP,NEAR,DOGE,BNB,SOL
MEB_BANKROLL=0
MEB_FRAC=0.10
MEB_DAY_STOP_FRAC=0
MEB_EXEC_LIVE=0
```

> - `MEB_ASSETS` — the markets that have proven the edge. Leave as-is; we'll add more as they prove out.
> - `MEB_BANKROLL=0` — sizes off your **real Kalshi balance** (so it compounds as you grow). Set a number only if you want to cap how much of your account it uses.
> - `MEB_FRAC=0.10` — each trade risks 10% of your (real) bankroll.
> - `MEB_DAY_STOP_FRAC=0` — daily circuit-breaker **off** (no need to reset each day). The edge is +EV and every bet is defined-risk, so it just keeps compounding. Set `0.10` if you'd rather it pause after a 10%-down day.

4. Click **Save / Deploy**. Leave `MEB_EXEC_LIVE=0` for now — that's **safe dry-run mode** (no real trades).

> `MEB_BANKROLL=100` is just the number the bot sizes against — set it to whatever you'd eventually trade with. It doesn't move money in dry-run.

---

## Step 5 — Watch it work ✅

1. On the service, open the **Deployments** tab → **View Logs**.
2. Within a few seconds you should see:

```
MODEL-EDGE BOT — self-hosted, non-custodial
  mode        : 🟢 DRY-RUN (no orders; prints only)
[ok] signal endpoint reachable ...
[ok] Kalshi reachable ...
[DRY] ACTIVATION TEST · BTC YES @ 0.xx · 1 ctr ~$1.00  (would place this on boot ...)
[selftest] ✅ bot is ACTIVE and ON.
```

3. Then, every so often (when the model and the market disagree on a BTC window), you'll see:

```
[DRY] WOULD BUY  BTC DOWN (NO @ 0.41) · 12.0 ctr $4.90 · div -0.080 edge +0.06 · kelly
```

That's the bot saying *"if I were live, I'd place this."* **This is success — leave it running a few days and watch the calls.**

---

## Step 6 — Go LIVE (only when you're ready, and after telling Gary)

Dry-run never touches money. To trade for real:

1. **Get a Kalshi API key:** kalshi.com → **Settings → API** → create a key. Download the **private key** file and copy its full text.
2. Add these two variables in Railway (same Variables tab):
   ```
   KALSHI_API_KEY_ID=<the key id Kalshi shows you>
   KALSHI_PRIVATE_KEY_PEM=<paste the ENTIRE private key text, the -----BEGIN...END----- block>
   ```
3. **Hand-test first:** place one tiny trade yourself on kalshi.com so you know the account works.
4. Flip the switch: set `MEB_EXEC_LIVE=1` and Save.
5. On the next boot the **$1 activation trade becomes real** — you'll see `[LIVE] ✅ ACTIVATION TEST …` in the logs. That's your proof it's truly on. From there it trades BTC automatically and holds to settlement.

Start small. Only risk what you're fine losing.

---

## If something looks wrong

| You see… | Do this |
|---|---|
| `token: MISSING` or `signal endpoint unreachable` | The `SIGNAL_TOKEN` is blank or wrong — re-paste the exact code from Gary. |
| `Kalshi unreachable` (only matters in LIVE) | Re-check `KALSHI_API_KEY_ID` + the full `KALSHI_PRIVATE_KEY_PEM` text. |
| No `WOULD BUY` lines for a while | Normal — the bot only acts when BTC's model and the market actually diverge near a window's close. Some quiet stretches are expected. |
| `🛑 DAY STOP` in the logs | Built-in safety: if the day's losses hit 20% of your bankroll, it **stops placing new trades until tomorrow** (open trades still finish). Working as intended. |
| Bot keeps restarting | Open the logs, read the last red line, send it to Gary. |

**Questions? Screenshot your logs and send them to Gary.** You can't break anything in dry-run.
