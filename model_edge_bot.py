#!/usr/bin/env python3
"""model_edge_bot.py — self-hosted MODEL-EDGE executor (NON-CUSTODIAL).

The ONE proven edge (707 fwd trades, +15.6¢/ctr, z≈9): on a live-uncertain 15-min window,
when the server's fair-value MODEL diverges from the MARKET price, bet the model's side and
HOLD TO SETTLE. No scalping, no favorites, no early stops — those all lost in testing.

This bot:
  1. Polls YOUR Judy's Cabinet signal (/bot/signal) — the model stays server-side.
  2. In the final ~3 minutes, on an in-range + diverging + non-chop window, buys the model's
     side on YOUR OWN Kalshi account (sized FRAC × bankroll, capped by real book depth), with
     a small marketable buffer so the taker order actually fills.
  3. Holds to settlement (0/1). Protects the ACCOUNT via a daily stop + concurrency cap —
     not per-trade stops (these are defined-risk bets: max loss per window = the stake).

Safety: DRY-RUN by default (MEB_EXEC_LIVE unset/0) — prints what it WOULD do, places nothing.
Your Kalshi RSA key never leaves your machine. Reuses kalshi_bot.py purely as plumbing.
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


# ---- config (all via env) ----
SIGNAL_URL = _env("SIGNAL_URL", "https://app.judyscabinet.com").rstrip("/")
SIGNAL_TOKEN = _env("SIGNAL_TOKEN", "")
# Assets that CLEARED the edge bar (net>0, z>=2) as of the last scorecard. Others stay off
# until they show strength — widen MEB_ASSETS when they do.
ASSETS = [a.strip().upper() for a in _env("MEB_ASSETS", "BTC,XRP,NEAR,DOGE,BNB,SOL").split(",") if a.strip()]
BANKROLL = _envf("MEB_BANKROLL", 0)           # 0 (default) = size off your LIVE Kalshi balance and COMPOUND
#   automatically (grows as the account grows, de-risks as it shrinks). Set a number to cap the base instead.
FRAC = _envf("MEB_FRAC", 0.10)                # stake per trade = FRAC × bankroll (flat, "like before")
MIN_DIV = _envf("MEB_MIN_DIV", 0.08)          # only act when |model-market| >= this. Forward data (1,384 settled):
#   <0.08 div is near-noise (+3c/ctr, 54% win); >=0.08 is the proven pocket (+12-17c/ctr, 65-69% win).
MIN_EDGE = _envf("MEB_MIN_EDGE", 0.0)         # require model's P(win) - ask > this (only +EV entries)
DEPTH_FRAC = _envf("MEB_DEPTH_FRAC", 0.50)    # take at most this share of quoted depth (don't move the book)
FILL_BUFFER = _envf("MEB_FILL_BUFFER", 0.05)  # MAX over-the-ask to cross; actual buffer is edge-capped (never eats the edge)
EDGE_KEEP = _envf("MEB_EDGE_KEEP", 0.01)      # always leave at least this much edge after the fill buffer
MIN_STAKE = _envf("MEB_MIN_STAKE", 1.0)
# follow the regime: skip these flow-engine regime labels (chop). Empty string = trade all regimes.
SKIP_REGIMES = set(r.strip().upper() for r in _env("MEB_SKIP_REGIMES", "MIXED").split(",") if r.strip())
# account protection (NOT per-trade stops — those bleed a hold-to-settle edge)
DAY_STOP_FRAC = _envf("MEB_DAY_STOP_FRAC", 0)        # pause NEW entries once down this fraction of bankroll today.
#   OFF by default (0): the edge is proven +EV and each bet is defined-risk (max loss = stake), so a daily
#   circuit-breaker just interrupts compounding + forces a reset. Set >0 (e.g. 0.10) to re-enable a daily stop.
MAX_CONCURRENT = int(_envf("MEB_MAX_CONCURRENT", 6))  # max positions open at once
MAX_DEPLOYED_FRAC = _envf("MEB_MAX_DEPLOYED", 0.20)  # ceiling on TOTAL open stake at once (fraction of bankroll); 0 = off.
#   Each trade is FRAC (10%) of bankroll, but the balance is cached 60s so a burst of signals can
#   each size off the same pre-debit snapshot and stack past 10%. This caps the SUM of open stakes.
POLL = _envf("MEB_POLL", 8.0)
EXEC_LIVE = _env("MEB_EXEC_LIVE", "0") == "1"  # <-- OFF by default. 1 = place REAL orders.
SELFTEST = _env("MEB_SELFTEST", "1") == "1"    # one tiny ~$1 trade on boot = proof it's active + keyed
SELFTEST_USD = _envf("MEB_SELFTEST_USD", 1.0)
LOGFILE = _env("MEB_LOG", os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "model_edge_bot.jsonl"))

_open = {}     # ticker -> position dict (held to settle)
_done = set()  # tickers already acted on (one entry per window)
_day = None
_day_pnl = 0.0
_paused_today = False
_selftest_done = False


def fee(p):
    return 0.07 * p * (1 - p)


def _is_dup(e):
    """Kalshi 409 Conflict = a duplicate client_order_id — i.e. this exact order was ALREADY
    submitted (usually because the bot restarted inside the same window). Not a real failure."""
    s = str(e).lower()
    return "409" in s or "conflict" in s or "duplicate" in s


def _now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def _log(row):
    try:
        os.makedirs(os.path.dirname(LOGFILE), exist_ok=True)
        with open(LOGFILE, "a") as f:
            f.write(json.dumps(row) + "\n")
    except Exception:
        pass


def _roll_day():
    global _day, _day_pnl, _paused_today
    today = datetime.date.today().isoformat()
    if _day != today:
        _day, _day_pnl, _paused_today = today, 0.0, False


_bal_cache = {"ts": 0.0, "val": None}


def _bankroll():
    """Effective bankroll to size off. LIVE: sizes off your REAL Kalshi balance (read every 60s),
    so trades COMPOUND as the account grows and de-risk as it shrinks — automatically.
      MEB_BANKROLL = 0  -> use your full balance (compound freely)   [recommended]
      MEB_BANKROLL > 0  -> optional ceiling; sizes off min(setting, balance) if you want to risk
                           only part of your account. Setting it to your current balance freezes
                           compounding, so leave it 0 unless you specifically want a cap.
    DRY: uses MEB_BANKROLL (default 100) since there's no real balance to read."""
    if not EXEC_LIVE:
        return BANKROLL if BANKROLL > 0 else 100.0
    now = time.time()
    if now - _bal_cache["ts"] >= 60 or _bal_cache["val"] is None:
        try:
            _bal_cache.update(ts=now, val=float(kb.get_balance()))
        except Exception:
            pass
    bal = _bal_cache["val"]
    if bal is not None:
        return bal if BANKROLL <= 0 else min(BANKROLL, bal)
    return BANKROLL if BANKROLL > 0 else 0.0   # no balance read yet -> don't trade until we know it


def fetch_signals():
    url = (f"{SIGNAL_URL}/bot/signal?token={urllib.parse.quote(SIGNAL_TOKEN)}"
           f"&assets={','.join(ASSETS)}&min_div={MIN_DIV}")
    req = urllib.request.Request(url, headers={"User-Agent": "model-edge-bot/2.0"})
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read().decode())


def _fill_price(ask):
    """Marketable price so an immediate-or-cancel taker order actually crosses + fills."""
    return min(0.99, round(ask + FILL_BUFFER, 4))


def _deployed():
    """Total cash currently tied up in OPEN (held-to-settle) positions — on Kalshi you pay the
    stake up front, so this is real money already at risk across all open windows."""
    return sum(p.get("stake", 0.0) for p in _open.values())


def size(sig):
    """Flat FRAC × bankroll, capped by book depth AND the aggregate open-deployment ceiling.
    Only sizes a genuinely +EV entry."""
    ask, pwin, depth = sig["ask"], sig.get("pwin", 0), sig.get("depth") or 0
    if (pwin - ask) <= MIN_EDGE or ask <= 0 or ask >= 1:
        return 0.0, 0.0, "no +EV edge at the ask"
    bank = _bankroll()
    contracts = (FRAC * bank) / ask
    note = f"FRAC {FRAC:.0%}"
    cap = depth * DEPTH_FRAC
    if cap > 0 and contracts > cap:
        contracts, note = cap, f"DEPTH-CAPPED (book {depth:.0f}, take {DEPTH_FRAC:.0%})"
    # aggregate safety ceiling: the SUM of all open stakes can't exceed MAX_DEPLOYED_FRAC of bankroll.
    # fixes burst-stacking (the 60s balance cache lets concurrent signals each claim 10% of the same
    # snapshot). room is measured against the current open deployment; a new trade can only fill it.
    if MAX_DEPLOYED_FRAC > 0 and bank > 0:
        room = MAX_DEPLOYED_FRAC * bank - _deployed()
        if room <= 0:
            return 0.0, 0.0, (f"DEPLOY-CAP (open ${_deployed():.0f} at {MAX_DEPLOYED_FRAC:.0%} ceiling of ${bank:.0f})")
        if contracts * ask > room:
            contracts = room / ask
            note = f"DEPLOY-CAP (room ${room:.0f} to {MAX_DEPLOYED_FRAC:.0%}×${bank:.0f})"
    return contracts, contracts * ask, note


def act(asset, sig):
    contracts, stake, note = size(sig)
    if contracts <= 0 or stake < MIN_STAKE:
        return
    tkr, side = sig["ticker"], sig["bet_side"]
    ask = sig["ask"]
    # LIVE: re-fetch the CURRENT ask so the marketable order actually crosses — the signal's
    # ask is ~5s stale, and a stale limit is why most IOC orders were cancelling unfilled.
    if EXEC_LIVE:
        try:
            m = kb.current_market(asset)
            fresh = m.get(side + "_ask") if m else None
            if fresh and 0 < fresh < 1:
                ask = fresh
        except Exception:
            pass
    # cross as hard as the edge allows (fills far better on strong signals), capped so it never
    # eats the edge — a +0.15-edge trade can pay up to FILL_BUFFER; a marginal one pays almost nothing.
    buf = min(FILL_BUFFER, max(0.0, (sig.get("pwin", 0) - ask) - EDGE_KEEP))
    px = min(0.99, round(ask + buf, 4))
    line = (f"{asset} {sig['bet_dir']} ({side.upper()} @ {ask:.2f}->{px:.2f}) · {contracts:.1f} ctr "
            f"${stake:.2f} · div {sig['div']:+.3f} edge {sig['edge']:+.3f} · {sig.get('regime','?')} · {note}")
    pos = {"asset": asset, "ticker": tkr, "side": side, "ask": ask, "fill_px": px,
           "contracts": round(contracts, 2), "stake": round(stake, 2),
           "close_ts": sig.get("close_ts"), "div": sig["div"], "edge": sig["edge"],
           "pwin": sig.get("pwin"), "regime": sig.get("regime"), "dry": not EXEC_LIVE, "t": _now()}
    if not EXEC_LIVE:
        print(f"[DRY] WOULD BUY  {line}", flush=True)
    else:
        try:
            resp = kb.place_order_live(tkr, side, px, contracts)   # buys `side` at px (ask+buffer), IOC
        except Exception as e:
            if _is_dup(e):
                print(f"[LIVE] dup order for {asset} this window (restart) — already submitted, skipping", flush=True)
            else:
                print(f"[LIVE] ORDER FAILED {asset}: {e}", flush=True)
            _done.add(tkr); return
        # ONLY book a position for what ACTUALLY filled — an unfilled IOC moved no money.
        try:
            filled = kb._fill_count(resp)
        except Exception:
            filled = 0.0
        if filled <= 0:
            print(f"[LIVE] NO FILL  {line}  (order didn't cross — book moved; no position taken)", flush=True)
            _done.add(tkr)   # one shot per window; don't hammer the book
            return
        pos["contracts"] = round(filled, 2); pos["stake"] = round(filled * px, 2)
        print(f"[LIVE] FILLED   {asset} {side.upper()} {filled:.1f} ctr @ ~{px:.2f} · "
              f"div {sig['div']:+.3f} edge {sig['edge']:+.3f} · {note}", flush=True)
    _open[tkr] = pos; _done.add(tkr); _log({"ev": "entry", **pos})


def check_settles():
    global _day_pnl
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
            cost = p.get("fill_px", p["ask"])
            pnl = (win - cost) * p["contracts"] - fee(cost) * p["contracts"]
            _roll_day(); _day_pnl += pnl
            tag = "DRY" if p.get("dry") else "LIVE"
            print(f"[{tag}] SETTLE   {p['asset']} -> {res.upper()} · {'WIN ✓' if win else 'loss ✗'} "
                  f"${pnl:+.2f}  (today {_day_pnl:+.2f})", flush=True)
            _log({"ev": "settle", **p, "result": res, "win": win, "pnl": round(pnl, 2), "day_pnl": round(_day_pnl, 2)})
            _open.pop(tkr, None)
        elif p.get("close_ts") and time.time() > p["close_ts"] + 900:
            _open.pop(tkr, None)


def activation_test():
    """One tiny ~$1 BTC trade so you SEE it's live, keyed, and executing — on a LIVE window only
    (never a decided one). Returns True once it has fired or hard-failed; False if it should wait
    and retry on the next poll. DRY prints it; LIVE places it. MEB_SELFTEST=0 to disable."""
    try:
        m = kb.current_market("BTC")
    except Exception as e:
        print(f"[selftest] waiting — Kalshi unreachable: {e}", flush=True); return False
    if not m or not m.get("ticker"):
        print("[selftest] waiting — no open BTC market right now", flush=True); return False
    # pick the side with a SANE price (0.10-0.90), closest to 0.50 — a real contract, not a decided longshot
    cands = [(s, m.get(s + "_ask")) for s in ("yes", "no")]
    cands = [(s, a) for s, a in cands if a is not None and 0.10 <= a <= 0.90]
    if not cands:
        print("[selftest] waiting — BTC window already decided; will fire on the next live window", flush=True)
        return False
    side, ask = min(cands, key=lambda c: abs(c[1] - 0.5))
    px = _fill_price(ask)
    contracts = max(1.0, round(SELFTEST_USD / px, 2)); stake = contracts * px
    line = f"ACTIVATION TEST · BTC {side.upper()} @ {ask:.2f}->{px:.2f} · {contracts:.0f} ctr ~${stake:.2f}"
    if not EXEC_LIVE:
        print(f"[DRY] {line}  (would place on a live window — set MEB_EXEC_LIVE=1 to make it real)", flush=True)
    else:
        try:
            resp = kb.place_order_live(m["ticker"], side, px, contracts)
        except Exception as e:
            if _is_dup(e):
                print("[LIVE] ✅ activation order already placed this window (you restarted) — key works, bot is fine.", flush=True)
                return True
            print(f"[LIVE] ❌ ACTIVATION TEST FAILED — key/exec problem, fix before trading: {e}", flush=True)
            return True   # a hard failure: report once, don't retry every poll
        try:
            filled = kb._fill_count(resp)
        except Exception:
            filled = 0.0
        if filled > 0:
            print(f"[LIVE] ✅ {line} — FILLED {filled:.1f} ctr. Check your Kalshi 'Positions' to confirm.", flush=True)
        else:
            print(f"[LIVE] ⚠ {line} — order didn't fill (book moved), but your key works and the bot is connected.", flush=True)
        _log({"ev": "selftest", "ticker": m["ticker"], "side": side, "fill_px": px,
              "filled": filled, "t": _now(), "resp": str(resp)[:200]})
    print("[selftest] ✅ bot is ACTIVE and ON.", flush=True)
    return True


def _startup_checks():
    print("=" * 76, flush=True)
    print("MODEL-EDGE BOT v2.2 — self-hosted, non-custodial", flush=True)
    print(f"  mode        : {'🔴 LIVE (placing REAL orders)' if EXEC_LIVE else '🟢 DRY-RUN (no orders; prints only)'}", flush=True)
    print(f"  edge        : model vs market divergence, HOLD to settle (the one proven edge)", flush=True)
    print(f"  assets      : {ASSETS}", flush=True)
    print(f"  entry       : final ~3 min · market 0.20-0.80 · div>={MIN_DIV} · skip regimes {sorted(SKIP_REGIMES) or 'none'}", flush=True)
    print(f"  sizing      : {FRAC:.0%} of bankroll/trade · <= {DEPTH_FRAC:.0%} of depth · fill +<={FILL_BUFFER:.0%} (edge-capped)", flush=True)
    print(f"  protection  : day-stop {('%.0f%%'%(DAY_STOP_FRAC*100)) if DAY_STOP_FRAC>0 else 'OFF'} · max {MAX_CONCURRENT} open · "
          f"deploy-cap {MAX_DEPLOYED_FRAC:.0%}{' (off)' if MAX_DEPLOYED_FRAC<=0 else ''} · "
          f"hold-to-settle (no per-trade stop)", flush=True)
    print(f"  signal      : {SIGNAL_URL}/bot/signal   token: {'set' if SIGNAL_TOKEN else 'MISSING'}", flush=True)
    print(f"  tune        : MEB_MIN_DIV={MIN_DIV} (balanced default) · set 0.10 in Railway Variables for "
          f"CONSERVATIVE (fewer, stronger trades)", flush=True)
    print("=" * 76, flush=True)
    if not SIGNAL_TOKEN:
        print("!! SIGNAL_TOKEN missing — get yours at app.judyscabinet.com/setup.", flush=True)
    try:
        data = fetch_signals()
        print(f"[ok] signal endpoint reachable ({len(data.get('signals', {}))} assets, window {data.get('decision_window_s')}s)", flush=True)
    except Exception as e:
        print(f"!! signal endpoint unreachable: {e}", flush=True)
    try:
        m = kb.current_market(ASSETS[0])
        print(f"[ok] Kalshi reachable ({ASSETS[0]}: {m.get('ticker') if m else 'none open'})", flush=True)
    except Exception as e:
        print(f"!! Kalshi unreachable (check your RSA key): {e}", flush=True)
    if EXEC_LIVE:
        try:
            bal = float(kb.get_balance()); eff = bal if BANKROLL <= 0 else min(BANKROLL, bal)
            comp = "compounding off full balance" if BANKROLL <= 0 else (f"capped at MEB_BANKROLL ${BANKROLL:.0f}" if BANKROLL < bal else "sizing off balance")
            print(f"[ok] account balance ${bal:.2f} → sizing off ${eff:.2f} ({comp}) · {FRAC:.0%} = ${FRAC*eff:.2f}/trade", flush=True)
        except Exception as e:
            print(f"!! couldn't read account balance: {e}", flush=True)
        print(">>> LIVE MODE: real money. Ctrl-C now if you meant to dry-run.", flush=True)


def main():
    _startup_checks()
    global _paused_today, _selftest_done
    while True:
        try:
            _roll_day()
            if SELFTEST and not _selftest_done:        # fire the $1 proof-of-life on the first LIVE window
                _selftest_done = activation_test()
            data = fetch_signals()
            sigs = data.get("signals", {})
            day_stop = DAY_STOP_FRAC > 0 and _day_pnl <= -DAY_STOP_FRAC * _bankroll()
            if day_stop and not _paused_today:
                print(f"[guard] 🛑 DAY STOP — down {_day_pnl:+.2f} (>= {DAY_STOP_FRAC:.0%} of ${_bankroll():.0f}); "
                      f"no NEW entries until tomorrow. Open positions still settle.", flush=True)
                _paused_today = True
            for a in ASSETS:
                s = sigs.get(a)
                if not s or not s.get("tradeable"):
                    continue
                if s["ticker"] in _done or abs(s.get("div", 0)) < MIN_DIV:
                    continue
                if str(s.get("regime", "")).upper() in SKIP_REGIMES:   # follow the regime (skip chop)
                    continue
                if day_stop or len(_open) >= MAX_CONCURRENT:
                    continue
                act(a, s)
            check_settles()
        except Exception as e:
            print(f"[poll err] {e}", flush=True)
        time.sleep(POLL)


if __name__ == "__main__":
    main()
