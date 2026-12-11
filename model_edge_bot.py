#!/usr/bin/env python3
"""model_edge_bot.py — self-hosted MODEL-EDGE executor (NON-CUSTODIAL).

What it does:
  1. Polls YOUR Judy's Cabinet signal endpoint (/bot/signal) — the SERVER computes the
     model-vs-market edge; this bot never sees the model, just the actionable signal.
  2. When a tradeable signal fires (model diverges from the market on a live-uncertain
     window), it sizes the bet with FRACTIONAL KELLY, capped by the real book depth and a
     per-window ceiling, and buys the model's side on YOUR OWN Kalshi account.
  3. Holds to settlement (the model-edge is a hold-to-settle edge — never scalps).

Safety: DRY_RUN by default (MEB_EXEC_LIVE unset/0) — it prints exactly what it WOULD do and
places NO orders. Flip MEB_EXEC_LIVE=1 only after you've watched a few dry windows and
hand-tested one small order. Your Kalshi RSA key never leaves your machine.

Reuses kalshi_bot.py purely as plumbing (Kalshi auth / market data / order placement).
"""
import datetime
import json
import os
import time
import urllib.parse
import urllib.request

import kalshi_bot as kb   # plumbing only: current_market, settle_result, place_order_live, RSA auth


def _env(k, d=None):
    return os.environ.get(k, d)


def _envf(k, d):
    try:
        return float(os.environ.get(k, d))
    except Exception:
        return float(d)


# ---- config (all via env; sane + SAFE defaults) ----
SIGNAL_URL = _env("SIGNAL_URL", "https://app.judyscabinet.com").rstrip("/")
SIGNAL_TOKEN = _env("SIGNAL_TOKEN", "")
ASSETS = [a.strip().upper() for a in _env("MEB_ASSETS", "BTC").split(",") if a.strip()]
BANKROLL = _envf("MEB_BANKROLL", 100.0)       # your working bankroll (sizing is % of this)
KELLY_FRAC = _envf("MEB_KELLY_FRAC", 0.25)    # fraction of full Kelly (model_p is an estimate -> stay well under 1)
MIN_DIV = _envf("MEB_MIN_DIV", 0.05)          # only act when |model-market| >= this (edge grows with divergence)
MAX_WINDOW_FRAC = _envf("MEB_MAX_WINDOW_FRAC", 0.10)   # never stake >this fraction of bankroll on one window
DEPTH_FRAC = _envf("MEB_DEPTH_FRAC", 0.50)    # take at most this share of the quoted depth (don't move the book)
MIN_STAKE = _envf("MEB_MIN_STAKE", 1.0)       # skip sub-$1 fills
# --- account-level protection (the right "stop loss" for a hold-to-settle binary edge) ---
# These stop ENTERING on a bad run; they never dump open positions early (that would bleed the
# edge — 15m binaries are defined-risk, max loss per window = the stake). Per-trade stops are
# deliberately absent; risk is capped by position sizing + these circuit breakers.
DAY_STOP_FRAC = _envf("MEB_DAY_STOP_FRAC", 0.20)   # pause NEW entries once down this fraction of bankroll today
MAX_CONCURRENT = int(_envf("MEB_MAX_CONCURRENT", 4))  # cap simultaneous open positions
POLL = _envf("MEB_POLL", 10.0)
EXEC_LIVE = _env("MEB_EXEC_LIVE", "0") == "1"  # <-- OFF by default. 1 = place REAL orders.
SELFTEST = _env("MEB_SELFTEST", "1") == "1"    # one tiny ~$1 trade on boot = proof it's active + keyed
SELFTEST_USD = _envf("MEB_SELFTEST_USD", 1.0)
LOGFILE = _env("MEB_LOG", os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "model_edge_bot.jsonl"))

_open = {}     # ticker -> position dict (held to settle)
_done = set()  # tickers already acted on (one entry per window)
_day = None          # YYYY-MM-DD of the current trading day
_day_pnl = 0.0       # realized P&L booked today (for the daily circuit breaker)
_paused_today = False


def _roll_day():
    """Reset the day's realized P&L at each new calendar day."""
    global _day, _day_pnl, _paused_today
    today = datetime.date.today().isoformat()
    if _day != today:
        _day, _day_pnl, _paused_today = today, 0.0, False


def fee(p):
    return 0.07 * p * (1 - p)


def _now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def _log(row):
    try:
        os.makedirs(os.path.dirname(LOGFILE), exist_ok=True)
        with open(LOGFILE, "a") as f:
            f.write(json.dumps(row) + "\n")
    except Exception:
        pass


def fetch_signals():
    url = (f"{SIGNAL_URL}/bot/signal?token={urllib.parse.quote(SIGNAL_TOKEN)}"
           f"&assets={','.join(ASSETS)}&min_div={MIN_DIV}")
    req = urllib.request.Request(url, headers={"User-Agent": "model-edge-bot/1.0"})
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read().decode())


def size(sig):
    """Quarter-Kelly, capped by book depth and the per-window ceiling.
    Kelly fraction for a 0/1 contract bought at `ask` with win-prob `pwin` is (pwin-ask)/(1-ask)."""
    ask = sig["ask"]; pwin = sig["pwin"]; depth = sig.get("depth") or 0
    edge = pwin - ask
    if edge <= 0 or ask <= 0 or ask >= 1:
        return 0.0, 0.0, "no positive edge at the ask"
    kelly = edge / (1 - ask)
    frac = max(0.0, min(KELLY_FRAC * kelly, MAX_WINDOW_FRAC))
    contracts = (frac * BANKROLL) / ask
    note = "kelly"
    cap = depth * DEPTH_FRAC
    if cap > 0 and contracts > cap:
        contracts, note = cap, f"DEPTH-CAPPED (book {depth:.0f}, take {DEPTH_FRAC:.0%})"
    return contracts, contracts * ask, note


def act(asset, sig):
    contracts, stake, note = size(sig)
    if contracts <= 0 or stake < MIN_STAKE:
        return
    tkr, side, ask = sig["ticker"], sig["bet_side"], sig["ask"]
    line = (f"{asset} {sig['bet_dir']} ({side.upper()} @ {ask:.2f}) · {contracts:.1f} ctr "
            f"${stake:.2f} · div {sig['div']:+.3f} edge {sig['edge']:+.3f} · {note}")
    pos = {"asset": asset, "ticker": tkr, "side": side, "ask": ask,
           "contracts": round(contracts, 2), "stake": round(stake, 2),
           "close_ts": sig.get("close_ts"), "div": sig["div"], "edge": sig["edge"],
           "pwin": sig["pwin"], "dry": not EXEC_LIVE, "t": _now()}
    if not EXEC_LIVE:
        print(f"[DRY] WOULD BUY  {line}", flush=True)
    else:
        try:
            resp = kb.place_order_live(tkr, side, ask, contracts)   # buys `side` @ ask, IOC (reuses your key)
            pos["resp"] = str(resp)[:200]
            print(f"[LIVE] BUY      {line}  -> {str(resp)[:100]}", flush=True)
        except Exception as e:
            print(f"[LIVE] ORDER FAILED {asset}: {e}", flush=True)
            return
    _open[tkr] = pos; _done.add(tkr); _log({"ev": "entry", **pos})


def check_settles():
    for tkr in list(_open):
        p = _open[tkr]
        if p.get("close_ts") and time.time() <= p["close_ts"] + 5:
            continue
        res = None
        try:
            res = kb.settle_result(tkr)
        except Exception:
            pass
        if res in ("yes", "no"):
            win = 1 if res == p["side"] else 0
            pnl = (win - p["ask"]) * p["contracts"] - fee(p["ask"]) * p["contracts"]
            tag = "DRY" if p.get("dry") else "LIVE"
            global _day_pnl
            _roll_day(); _day_pnl += pnl
            print(f"[{tag}] SETTLE   {p['asset']} -> {res.upper()} · {'WIN ✓' if win else 'loss ✗'} "
                  f"${pnl:+.2f}  (today {_day_pnl:+.2f})", flush=True)
            _log({"ev": "settle", **p, "result": res, "win": win, "pnl": round(pnl, 2), "day_pnl": round(_day_pnl, 2)})
            _open.pop(tkr, None)
        elif p.get("close_ts") and time.time() > p["close_ts"] + 900:
            _open.pop(tkr, None)   # stop tracking an unresolved window


def _startup_checks():
    print("=" * 74, flush=True)
    print("MODEL-EDGE BOT — self-hosted, non-custodial", flush=True)
    print(f"  mode        : {'🔴 LIVE (placing REAL orders)' if EXEC_LIVE else '🟢 DRY-RUN (no orders; prints only)'}", flush=True)
    print(f"  assets      : {ASSETS}   (BTC is the deep/crowd-scale market)", flush=True)
    print(f"  bankroll    : ${BANKROLL:.2f}   kelly: {KELLY_FRAC:.2f}x   min div: {MIN_DIV}", flush=True)
    print(f"  caps        : <= {MAX_WINDOW_FRAC:.0%} bankroll/window · <= {DEPTH_FRAC:.0%} of book depth", flush=True)
    print(f"  protection  : day-stop {DAY_STOP_FRAC:.0%} (pause new entries) · max {MAX_CONCURRENT} open at once · hold-to-settle (no early dumps)", flush=True)
    print(f"  signal      : {SIGNAL_URL}/bot/signal   token: {'set' if SIGNAL_TOKEN else 'MISSING'}", flush=True)
    print("=" * 74, flush=True)
    if not SIGNAL_TOKEN:
        print("!! SIGNAL_TOKEN missing — get yours at app.judyscabinet.com/setup and set it in Railway.", flush=True)
    try:
        data = fetch_signals()
        print(f"[ok] signal endpoint reachable ({len(data.get('signals', {}))} assets, "
              f"window {data.get('decision_window_s')}s)", flush=True)
    except Exception as e:
        print(f"!! signal endpoint unreachable: {e}", flush=True)
    try:
        m = kb.current_market(ASSETS[0])
        print(f"[ok] Kalshi reachable ({ASSETS[0]} market: {m.get('ticker') if m else 'none open'})", flush=True)
    except Exception as e:
        print(f"!! Kalshi unreachable (check your RSA key): {e}", flush=True)
    if EXEC_LIVE:
        print(">>> LIVE MODE: real money. Ctrl-C now if you meant to dry-run.", flush=True)


def activation_test():
    """One tiny ~$1 BTC trade on boot so you can SEE the bot is live, keyed, and executing.
    DRY prints what it would do; LIVE places it (held to settle like any trade). MEB_SELFTEST=0 to disable."""
    try:
        m = kb.current_market("BTC")
    except Exception as e:
        print(f"[selftest] skipped — Kalshi unreachable: {e}", flush=True); return
    if not m or not m.get("ticker"):
        print("[selftest] skipped — no open BTC market right now", flush=True); return
    side, ask = "yes", m.get("yes_ask")
    if ask is None or ask <= 0 or ask >= 1:
        side, ask = "no", m.get("no_ask")
    if ask is None or ask <= 0 or ask >= 1:
        print("[selftest] skipped — no valid BTC ask", flush=True); return
    contracts = max(1.0, round(SELFTEST_USD / ask, 2)); stake = contracts * ask
    line = f"ACTIVATION TEST · BTC {side.upper()} @ {ask:.2f} · {contracts:.0f} ctr ~${stake:.2f}"
    if not EXEC_LIVE:
        print(f"[DRY] {line}  (would place this on boot — set MEB_EXEC_LIVE=1 to make it real)", flush=True)
    else:
        try:
            resp = kb.place_order_live(m["ticker"], side, ask, contracts)
            print(f"[LIVE] ✅ {line}  -> {str(resp)[:100]}", flush=True)
            _log({"ev": "selftest", "ticker": m["ticker"], "side": side, "ask": ask,
                  "contracts": contracts, "stake": round(stake, 2), "t": _now(), "resp": str(resp)[:200]})
        except Exception as e:
            print(f"[LIVE] ❌ ACTIVATION TEST FAILED — key/exec problem, fix before trading: {e}", flush=True)
            return
    print("[selftest] ✅ bot is ACTIVE and ON.", flush=True)


def main():
    _startup_checks()
    if SELFTEST:
        activation_test()
    while True:
        try:
            _roll_day()
            data = fetch_signals()
            sigs = data.get("signals", {})
            global _paused_today
            day_stop = _day_pnl <= -DAY_STOP_FRAC * BANKROLL
            if day_stop and not _paused_today:
                print(f"[guard] 🛑 DAY STOP — down {_day_pnl:+.2f} (>= {DAY_STOP_FRAC:.0%} of ${BANKROLL:.0f}); "
                      f"no NEW entries until tomorrow. Open positions still ride to settle.", flush=True)
                _paused_today = True
            for a in ASSETS:
                s = sigs.get(a)
                if not s or not s.get("tradeable"):
                    continue
                if s["ticker"] in _done or abs(s.get("div", 0)) < MIN_DIV:
                    continue
                if day_stop:
                    continue                             # daily circuit breaker tripped
                if len(_open) >= MAX_CONCURRENT:
                    continue                             # concurrency cap
                act(a, s)
            check_settles()
        except Exception as e:
            print(f"[poll err] {e}", flush=True)
        time.sleep(POLL)


if __name__ == "__main__":
    main()
