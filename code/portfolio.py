# portfolio.py — $10,000 forward paper-trading ledger for The Wealthy Coward.
#
# Reuses the EXACT scoring + honest iron-condor model from backtest.py, but instead of
# replaying history it advances a persistent $10k paper account ONE REAL DAY AT A TIME,
# forward only (no backfill). Each completed trading day after the start date is scored;
# on cleared days a paper condor is opened/settled with real SPY+VIX and the day's real
# high/low/close. State lives in paper_portfolio.json.
#
# MODELED option premiums (Black-Scholes) until a real options feed is wired in.
# Paper money only. Not advice.

import json
import os
from datetime import datetime

import backtest as bt

LEDGER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "paper_portfolio.json")
START_EQUITY = 10000.0
START_DATE = "2026-06-09"   # forward-only: only days AFTER this are processed


def _today():
    return datetime.now().strftime("%Y-%m-%d")


def load_ledger():
    if os.path.exists(LEDGER):
        try:
            with open(LEDGER, "r") as f:
                return json.load(f)
        except Exception:
            pass
    # fresh ledger
    return {
        "start_equity": START_EQUITY,
        "equity": START_EQUITY,
        "start_date": START_DATE,
        "last_processed_date": START_DATE,
        "created_at": _today(),
        "trades": [],          # closed paper trades
        "days": [],            # every processed day (trade or skip)
        "equity_curve": [{"date": START_DATE, "equity": START_EQUITY}],
        "modeled": True,
    }


def save_ledger(led):
    with open(LEDGER, "w") as f:
        json.dump(led, f, indent=2)


def advance():
    """Process every COMPLETED trading day after last_processed_date (and before today),
    appending decisions + paper P&L to the ledger. Forward-only, no lookahead."""
    led = load_ledger()
    rows = bt.load_data()  # last ~60 completed trading days, with high/low + prior_vix
    today = _today()
    last = led["last_processed_date"]

    processed = 0
    for row in rows:
        d = row["date"]
        if d <= last or d >= today:
            continue  # already done, or not a completed session yet

        decision = bt.decide_day(row)
        daily_move = (row["close"] - row["open"]) / row["open"] * 100.0
        rec = {
            "date": d,
            "vix": round(decision["vix"], 2) if decision["vix"] is not None else None,
            "score": decision["score"],
            "category": decision["category"],
            "decision": decision["decision"],
            "skip_reason": decision["skip_reason"],
            "hard_events": decision["hard_events"],
            "daily_move_pct": round(daily_move, 3),
            "trade_pnl": None,
            "contracts": None,
            "equity_after": None,
        }

        if decision["decision"] == "TRADE":
            ic = bt.model_iron_condor(row, decision["vix"])
            risk_budget = bt.RISK_FRACTION * led["equity"]
            mlpc = ic["max_loss_per_contract"]
            contracts = max(1, int(risk_budget // mlpc)) if mlpc > 0 else 1
            pnl = round(contracts * ic["pnl_per_contract"], 2)
            led["equity"] = round(led["equity"] + pnl, 2)
            rec["trade_pnl"] = pnl
            rec["contracts"] = contracts
            rec["breached"] = ic["breached"]
            rec["credit_per_share"] = round(ic["credit"], 3)
            led["trades"].append(rec)

        rec["equity_after"] = led["equity"]
        led["days"].append(rec)
        led["equity_curve"].append({"date": d, "equity": led["equity"]})
        led["last_processed_date"] = d
        processed += 1

    save_ledger(led)
    return led, processed


def summary(led=None):
    led = led or load_ledger()
    trades = led["trades"]
    wins = [t for t in trades if (t.get("trade_pnl") or 0) > 0]
    losses = [t for t in trades if (t.get("trade_pnl") or 0) < 0]
    days = led["days"]
    skips = [x for x in days if x["decision"] == "SKIP"]

    # max drawdown vs start
    peak = led["start_equity"]
    max_dd = 0.0
    for pt in led["equity_curve"]:
        peak = max(peak, pt["equity"])
        dd = (pt["equity"] - peak) / peak * 100.0
        max_dd = min(max_dd, dd)

    return {
        "start_equity": led["start_equity"],
        "equity": led["equity"],
        "return_pct": round((led["equity"] / led["start_equity"] - 1) * 100, 2),
        "start_date": led["start_date"],
        "last_processed_date": led["last_processed_date"],
        "days_processed": len(days),
        "trade_days": len(trades),
        "skip_days": len(skips),
        "wins": len(wins),
        "losses": len(losses),
        "win_rate_pct": round(len(wins) / len(trades) * 100, 1) if trades else None,
        "max_drawdown_pct": round(max_dd, 2),
        "modeled": led.get("modeled", True),
        "equity_curve": led["equity_curve"],
        "recent": list(reversed(days[-15:])),
    }


if __name__ == "__main__":
    led, n = advance()
    s = summary(led)
    print("Wealthy Coward — $10k Paper Portfolio")
    print("  Equity: $%.2f (%+.2f%%)" % (s["equity"], s["return_pct"]))
    print("  Days processed: %d | trades: %d | skips: %d | win rate: %s"
          % (s["days_processed"], s["trade_days"], s["skip_days"], str(s["win_rate_pct"])))
    print("  Newly processed this run: %d" % n)
    print("  Wrote", LEDGER)
