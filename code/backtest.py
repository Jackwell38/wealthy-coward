#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
backtest.py — The Wealthy Coward backtest engine.

Simulates The Wealthy Coward "trade vs skip" filter over the last 60 SPY
trading days, then MODELS a 0DTE SPY iron-condor strategy on the TRADE days to
estimate the edge — and, most importantly, tests the core thesis: does the
filter actually dodge the worst (most chaotic) days?

Everything is implemented exactly to the agreed spec so results are
reproducible and defensible. See the printed CAVEATS section for the known
limitations (modeled option prices, omitted opening-behavior factor, BS
approximation, no slippage/commissions, daily data only).

Run:  python backtest.py
Writes a machine-readable summary to  backtest_results.json  next to this file.

Python 3.9 compatible. Only external dep is yfinance (+ its deps). Black-Scholes
is implemented locally with math.erf — no scipy needed.
"""

import json
import math
import os
from datetime import datetime

import yfinance as yf


# --------------------------------------------------------------------------- #
# Macro-event calendar (from the calendar agent — confirmed via web search).
# Any of these dates is a HARD event -> auto SKIP. We key everything off the
# date string "YYYY-MM-DD" so matching against the SPY index is trivial.
# --------------------------------------------------------------------------- #
MACRO_EVENTS = {
    "FOMC": ["2026-03-18", "2026-04-29"],
    "CPI": ["2026-03-11", "2026-04-10", "2026-05-12"],
    "PCE": ["2026-04-09", "2026-04-30", "2026-05-28"],
    "Jobs/NFP": ["2026-04-03", "2026-05-08", "2026-06-05"],
    "Powell": ["2026-03-18", "2026-04-29"],
}


def hard_events_on(date_str):
    """Return the list of hard macro events occurring on a given YYYY-MM-DD."""
    hits = []
    for name, dates in MACRO_EVENTS.items():
        if date_str in dates:
            hits.append(name)
    return hits


# --------------------------------------------------------------------------- #
# Black-Scholes (European) — local implementation, math module only.
# --------------------------------------------------------------------------- #
def _norm_cdf(x):
    """Standard normal CDF via the error function (no scipy needed)."""
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def bs_price(option_type, S, K, sigma, r, T):
    """Black-Scholes price of a European call/put.

    S     spot, K strike, sigma annualized vol (decimal), r risk-free,
    T     time to expiry in YEARS.

    Handles the T->0 / sigma->0 degenerate cases by returning intrinsic value,
    which is exactly what an expiring 0DTE option is worth.
    """
    if T <= 0 or sigma <= 0 or S <= 0:
        if option_type == "call":
            return max(S - K, 0.0)
        return max(K - S, 0.0)

    d1 = (math.log(S / K) + (r + 0.5 * sigma * sigma) * T) / (sigma * math.sqrt(T))
    d2 = d1 - sigma * math.sqrt(T)

    if option_type == "call":
        return S * _norm_cdf(d1) - K * math.exp(-r * T) * _norm_cdf(d2)
    return K * math.exp(-r * T) * _norm_cdf(-d2) - S * _norm_cdf(-d1)


# --------------------------------------------------------------------------- #
# Scoring — identical bands to the live app, MINUS the opening-behavior factor
# (we have no intraday data this far back; that factor is omitted by design).
# --------------------------------------------------------------------------- #
def vix_points(vix):
    """VIX (v2, escalating at the extremes so a crash can't score as merely YELLOW):
    <14 ->0 | 14-18 ->+8 | 18-22 ->+18 | 22-26 ->+30 | 26-30 ->+45 | >30 ->+60.
    Anything >=26 lands ORANGE/RED -> auto-skip; >30 is a hard no-trade level."""
    if vix < 14:
        return 0
    if vix < 18:
        return 8
    if vix <= 22:
        return 18
    if vix <= 26:
        return 30
    if vix <= 30:
        return 45
    return 60


def overnight_points(move_pct):
    """|overnight|: <0.3% ->0 | 0.3-0.6% ->+8 | >0.6% ->+18."""
    a = abs(move_pct)
    if a < 0.3:
        return 0
    if a <= 0.6:
        return 8
    return 18


def categorize(score):
    """0-20 GREEN | 21-30 YELLOW | 31-40 ORANGE | 41+ RED."""
    if score <= 20:
        return "GREEN"
    if score <= 30:
        return "YELLOW"
    if score <= 40:
        return "ORANGE"
    return "RED"


# --------------------------------------------------------------------------- #
# Data loading
# --------------------------------------------------------------------------- #
def load_data():
    """Download SPY daily OHLC and ^VIX daily Close, return last 60 SPY rows.

    Returns a list of per-day dicts (oldest -> newest) with the fields needed
    by the simulation. We attach the PRIOR day's data on each row so every
    decision is computable strictly from information known at that day's open.
    """
    spy = yf.download("SPY", period="4mo", interval="1d",
                      auto_adjust=False, progress=False)
    vix = yf.download("^VIX", period="4mo", interval="1d",
                      auto_adjust=False, progress=False)

    if spy is None or spy.empty:
        raise RuntimeError("No SPY data returned from yfinance.")
    if vix is None or vix.empty:
        raise RuntimeError("No ^VIX data returned from yfinance.")

    # yfinance can return MultiIndex columns (when given a single ticker in
    # recent versions). Flatten to plain field names for robust access.
    def col(df, field):
        if isinstance(df.columns, __import__("pandas").MultiIndex):
            return df[field].iloc[:, 0]
        return df[field]

    spy_open = col(spy, "Open")
    spy_high = col(spy, "High")
    spy_low = col(spy, "Low")
    spy_close = col(spy, "Close")
    vix_close = col(vix, "Close")

    # Build a date-indexed lookup for the VIX close.
    vix_by_date = {}
    for ts, val in vix_close.items():
        vix_by_date[ts.strftime("%Y-%m-%d")] = float(val)

    # Assemble full SPY series with prior-close carried forward.
    rows = []
    prior_close = None
    prior_date = None
    for ts in spy.index:
        date_str = ts.strftime("%Y-%m-%d")
        rows.append({
            "date": date_str,
            "open": float(spy_open.loc[ts]),
            "high": float(spy_high.loc[ts]),
            "low": float(spy_low.loc[ts]),
            "close": float(spy_close.loc[ts]),
            "prior_close": prior_close,
            "prior_date": prior_date,
        })
        prior_close = float(spy_close.loc[ts])
        prior_date = date_str

    # Keep only rows that have a prior close (needed for overnight + prior VIX),
    # then take the last 60 of those.
    rows = [r for r in rows if r["prior_close"] is not None]
    rows = rows[-60:]

    # Attach prior-day VIX close (the VIX we'd actually know at the open).
    for r in rows:
        r["prior_vix"] = vix_by_date.get(r["prior_date"])

    return rows


# --------------------------------------------------------------------------- #
# Per-day decision + (on TRADE days) the modeled iron-condor trade
# --------------------------------------------------------------------------- #
R = 0.04                 # risk-free rate
T_ONE_DAY = 1.0 / 252.0  # one trading day in years (0DTE-at-open approximation)
START_EQUITY = 10000.0
RISK_FRACTION = 0.02     # risk up to 2% of current equity per trade
STOP_MULT = 2.0          # exit a breached condor at STOP_MULT x credit loss (like a real seller)


def decide_day(row):
    """Compute the Wealthy Coward decision for one day (known at the open)."""
    vix = row["prior_vix"]
    prior_close = row["prior_close"]
    open_today = row["open"]
    date_str = row["date"]

    overnight_move_pct = (open_today - prior_close) / prior_close * 100.0

    events = hard_events_on(date_str)
    hard_event = len(events) > 0

    # If VIX is missing for some reason, treat it as unavailable -> no vol pts
    # but flag it. (In practice VIX is present for every SPY trading day.)
    vp = vix_points(vix) if vix is not None else 0
    op = overnight_points(overnight_move_pct)
    score = vp + op
    category = categorize(score)

    # DECISION: TRADE only if GREEN/YELLOW category AND no hard event.
    trade = (category in ("GREEN", "YELLOW")) and (not hard_event)

    if hard_event:
        skip_reason = "hard_event"
    elif not trade:
        skip_reason = "vol_gap"   # category ORANGE/RED from VIX/overnight
    else:
        skip_reason = None

    return {
        "date": date_str,
        "vix": vix,
        "overnight_move_pct": overnight_move_pct,
        "vix_points": vp,
        "overnight_points": op,
        "score": score,
        "category": category,
        "hard_events": events,
        "hard_event": hard_event,
        "decision": "TRADE" if trade else "SKIP",
        "skip_reason": skip_reason,
    }


def model_iron_condor(row, vix):
    """Model a 0DTE SPY iron condor opened at the day's open.

    HONEST DOWNSIDE MODEL (v2): instead of only checking the closing print, we use
    the day's intraday HIGH and LOW to detect whether a short strike was breached at
    ANY point in the session. A breach = you'd have managed/stopped out at a loss,
    even if SPY closed back inside. This is how a real 0DTE premium seller gets hurt.

    Settlement rule:
      - If the day's high stays below the short call AND the low stays above the short
        put -> both shorts never threatened -> keep the FULL credit.
      - If either short strike is touched intraday -> the trade is stopped out at a loss
        of STOP_MULT x credit, capped at the wing width (the condor's structural max).

    Returns strikes, credit, P&L per contract, max loss per contract, breach flag.
    All prices are per-share (x100 = one contract).
    """
    S = row["open"]
    high = row.get("high", row["close"])
    low = row.get("low", row["close"])
    sigma = vix / 100.0                      # VIX is annualized vol in %; /100 -> decimal

    # Expected one-day move (1 sigma) in dollars.
    expected_move = S * sigma * math.sqrt(1.0 / 252.0)

    # Short strikes at +/-1.2 EM, long protective wings at +/-1.7 EM.
    short_call_K = S + 1.2 * expected_move
    short_put_K = S - 1.2 * expected_move
    long_call_K = S + 1.7 * expected_move
    long_put_K = S - 1.7 * expected_move

    # Price each leg with Black-Scholes (sigma = vix in decimal, one trading day).
    sc = bs_price("call", S, short_call_K, sigma, R, T_ONE_DAY)
    sp = bs_price("put", S, short_put_K, sigma, R, T_ONE_DAY)
    lc = bs_price("call", S, long_call_K, sigma, R, T_ONE_DAY)
    lp = bs_price("put", S, long_put_K, sigma, R, T_ONE_DAY)

    # Credit received = shorts sold minus long wings bought (per share).
    credit = (sc + sp) - (lc + lp)

    wing_width = (1.7 - 1.2) * expected_move          # structural max loss (per share)
    stop_loss = min(STOP_MULT * credit, wing_width)   # we bail at 2x credit, capped at wing

    # Intraday breach detection using the day's high/low.
    breached = (high >= short_call_K) or (low <= short_put_K)

    if breached:
        pnl_per_contract = -stop_loss * 100.0
    else:
        pnl_per_contract = credit * 100.0

    # Risk per contract for position sizing = the realistic stop loss.
    max_loss_per_contract = stop_loss * 100.0

    return {
        "S": S,
        "high": high,
        "low": low,
        "expected_move": expected_move,
        "short_call_K": short_call_K,
        "short_put_K": short_put_K,
        "long_call_K": long_call_K,
        "long_put_K": long_put_K,
        "credit": credit,
        "breached": breached,
        "pnl_per_contract": pnl_per_contract,
        "max_loss_per_contract": max_loss_per_contract,
    }


# --------------------------------------------------------------------------- #
# Main simulation
# --------------------------------------------------------------------------- #
def run():
    rows = load_data()
    n_days = len(rows)

    decisions = []
    equity = START_EQUITY
    equity_curve = []          # equity AFTER each TRADE day, in order
    trade_records = []         # detailed records for TRADE days

    for row in rows:
        d = decide_day(row)

        # Actual realized SPY daily move (open->close) — used for the
        # avoidance proof. This is the "chaos" we are trying to dodge.
        daily_move_pct = (row["close"] - row["open"]) / row["open"] * 100.0
        d["daily_move_pct"] = daily_move_pct
        d["abs_daily_move_pct"] = abs(daily_move_pct)

        if d["decision"] == "TRADE":
            ic = model_iron_condor(row, d["vix"])

            # Position sizing: risk up to 2% of CURRENT equity per trade.
            risk_budget = RISK_FRACTION * equity            # dollars
            mlpc = ic["max_loss_per_contract"]
            if mlpc <= 0:
                # Degenerate (credit >= wing width). Shouldn't happen, but be
                # safe: treat as a single contract with no defined risk budget.
                contracts = 1
            else:
                contracts = max(1, int(math.floor(risk_budget / mlpc)))

            trade_pnl = contracts * ic["pnl_per_contract"]
            equity += trade_pnl

            rec = {
                "date": d["date"],
                "vix": d["vix"],
                "overnight_move_pct": d["overnight_move_pct"],
                "score": d["score"],
                "category": d["category"],
                "credit_per_share": ic["credit"],
                "pnl_per_contract": ic["pnl_per_contract"],
                "max_loss_per_contract": ic["max_loss_per_contract"],
                "contracts": contracts,
                "trade_pnl": trade_pnl,
                "win": ic["pnl_per_contract"] > 0,
                "equity_after": equity,
                "daily_move_pct": daily_move_pct,
            }
            trade_records.append(rec)
            equity_curve.append({"date": d["date"], "equity": round(equity, 2)})
            d["trade"] = rec

        decisions.append(d)

    # ----------------------------------------------------------------------- #
    # Aggregate stats
    # ----------------------------------------------------------------------- #
    trade_days = [d for d in decisions if d["decision"] == "TRADE"]
    skip_days = [d for d in decisions if d["decision"] == "SKIP"]
    skips_hard = [d for d in skip_days if d["skip_reason"] == "hard_event"]
    skips_volgap = [d for d in skip_days if d["skip_reason"] == "vol_gap"]

    n_trade = len(trade_days)
    n_skip = len(skip_days)

    wins = [r for r in trade_records if r["win"]]
    losses = [r for r in trade_records if not r["win"]]
    win_rate = (len(wins) / n_trade * 100.0) if n_trade else 0.0

    avg_credit = (sum(r["credit_per_share"] for r in trade_records) / n_trade
                  if n_trade else 0.0)
    avg_win = (sum(r["trade_pnl"] for r in wins) / len(wins)) if wins else 0.0
    avg_loss = (sum(r["trade_pnl"] for r in losses) / len(losses)) if losses else 0.0
    worst_single_day = (min(r["trade_pnl"] for r in trade_records)
                        if trade_records else 0.0)

    total_return_pct = (equity - START_EQUITY) / START_EQUITY * 100.0

    # ----------------------------------------------------------------------- #
    # Avoidance proof
    # ----------------------------------------------------------------------- #
    def mean_abs_move(day_list):
        if not day_list:
            return 0.0
        return sum(d["abs_daily_move_pct"] for d in day_list) / len(day_list)

    mean_abs_trade = mean_abs_move(trade_days)
    mean_abs_skip = mean_abs_move(skip_days)

    # 5 biggest |move| days in the window and whether we traded or skipped.
    biggest = sorted(decisions, key=lambda d: d["abs_daily_move_pct"],
                     reverse=True)[:5]
    biggest_moves = [{
        "date": d["date"],
        "abs_daily_move_pct": round(d["abs_daily_move_pct"], 3),
        "daily_move_pct": round(d["daily_move_pct"], 3),
        "decision": d["decision"],
        "skip_reason": d["skip_reason"],
        "hard_events": d["hard_events"],
    } for d in biggest]

    biggest_skipped = sum(1 for b in biggest_moves if b["decision"] == "SKIP")

    # ----------------------------------------------------------------------- #
    # Plain-English verdict
    # ----------------------------------------------------------------------- #
    avoided_worst = mean_abs_skip > mean_abs_trade
    edge_positive = total_return_pct > 0

    verdict_lines = []
    if avoided_worst:
        verdict_lines.append(
            "FILTER WORKS: average |daily move| on SKIP days (%.3f%%) is LARGER "
            "than on TRADE days (%.3f%%) — the filter steered into calmer tape."
            % (mean_abs_skip, mean_abs_trade))
    else:
        verdict_lines.append(
            "FILTER WEAK: SKIP days were NOT calmer than TRADE days "
            "(skip %.3f%% vs trade %.3f%%) — the filter did not dodge chaos "
            "in this window." % (mean_abs_skip, mean_abs_trade))
    verdict_lines.append(
        "Of the 5 biggest move days, the strategy SKIPPED %d/5."
        % biggest_skipped)
    if edge_positive:
        verdict_lines.append(
            "MODELED EDGE POSITIVE: $10,000 -> $%.2f (%.2f%%). "
            "Remember this is a MODELED result on modeled option prices."
            % (equity, total_return_pct))
    else:
        verdict_lines.append(
            "MODELED EDGE NEGATIVE/FLAT: $10,000 -> $%.2f (%.2f%%). "
            "The modeled condor did not profit in this window."
            % (equity, total_return_pct))

    # ----------------------------------------------------------------------- #
    # PRINT REPORT
    # ----------------------------------------------------------------------- #
    line = "=" * 70
    print(line)
    print("THE WEALTHY COWARD — 60-DAY BACKTEST (MODELED)")
    print(line)
    print("Generated: %s" % datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    print()
    print("WINDOW")
    print("  Dates:          %s  ->  %s" % (rows[0]["date"], rows[-1]["date"]))
    print("  Trading days:   %d" % n_days)
    print("  TRADE days:     %d" % n_trade)
    print("  SKIP days:      %d  (hard-event: %d | vol/gap: %d)"
          % (n_skip, len(skips_hard), len(skips_volgap)))
    print()
    print("TRADE-DAY STATS (modeled 0DTE SPY iron condor)")
    print("  Win rate:       %.1f%%  (%d wins / %d losses)"
          % (win_rate, len(wins), len(losses)))
    print("  Avg credit:     $%.3f per share  ($%.1f per contract)"
          % (avg_credit, avg_credit * 100.0))
    print("  Avg win:        $%.2f per trade-day (after sizing)" % avg_win)
    print("  Avg loss:       $%.2f per trade-day (after sizing)" % avg_loss)
    print("  Worst day:      $%.2f" % worst_single_day)
    print()
    print("MODELED EQUITY  (LABEL: MODELED — not live results)")
    print("  Start equity:   $%.2f" % START_EQUITY)
    print("  Final equity:   $%.2f" % equity)
    print("  Total return:   %.2f%%  (MODELED)" % total_return_pct)
    print("  Equity curve (after each trade day):")
    for pt in equity_curve:
        print("    %s   $%.2f" % (pt["date"], pt["equity"]))
    print()
    print("AVOIDANCE PROOF (the core thesis: did it dodge the chaos?)")
    print("  Mean |daily move| TRADE days: %.3f%%" % mean_abs_trade)
    print("  Mean |daily move| SKIP days:  %.3f%%" % mean_abs_skip)
    print("  5 biggest |move| days in window:")
    for b in biggest_moves:
        ev = (",".join(b["hard_events"]) if b["hard_events"] else "-")
        print("    %s  move %+7.3f%%  ->  %-5s  (reason: %s | events: %s)"
              % (b["date"], b["daily_move_pct"], b["decision"],
                 b["skip_reason"] or "traded", ev))
    print()
    print("VERDICT")
    for vl in verdict_lines:
        print("  - %s" % vl)
    print()
    print("CAVEATS")
    print("  - MODELED option prices: no free historical 0DTE data, so credits")
    print("    and P&L come from Black-Scholes, not real fills.")
    print("  - OMITS the live tool's 'opening behavior' factor (yfinance 1-min")
    print("    intraday only goes back ~30 days; this backtest uses DAILY data).")
    print("  - Black-Scholes is an APPROXIMATION (lognormal, constant vol, no")
    print("    skew); 0DTE pricing near expiry is especially rough.")
    print("  - No slippage and no commissions are modeled.")
    print("  - Settlement uses the regular-session close, not true PM/AM cash")
    print("    settlement; index vs ETF settlement nuances are ignored.")
    print(line)

    # ----------------------------------------------------------------------- #
    # WRITE MACHINE-READABLE SUMMARY
    # ----------------------------------------------------------------------- #
    summary = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "model": "wealthy_coward_backtest_v2_intraday_stop",
        "window": {
            "start": rows[0]["date"],
            "end": rows[-1]["date"],
            "trading_days": n_days,
        },
        "decisions": {
            "trade_days": n_trade,
            "skip_days": n_skip,
            "skips_hard_event": len(skips_hard),
            "skips_vol_gap": len(skips_volgap),
        },
        "trade_stats": {
            "win_rate_pct": round(win_rate, 2),
            "wins": len(wins),
            "losses": len(losses),
            "avg_credit_per_share": round(avg_credit, 4),
            "avg_win_per_tradeday": round(avg_win, 2),
            "avg_loss_per_tradeday": round(avg_loss, 2),
            "worst_single_day": round(worst_single_day, 2),
        },
        "modeled_equity": {
            "label": "MODELED — not live results",
            "start_equity": START_EQUITY,
            "final_equity": round(equity, 2),
            "total_return_pct": round(total_return_pct, 2),
            "equity_curve": equity_curve,
        },
        "avoidance_proof": {
            "mean_abs_move_trade_pct": round(mean_abs_trade, 3),
            "mean_abs_move_skip_pct": round(mean_abs_skip, 3),
            "biggest_moves": biggest_moves,
            "biggest_moves_skipped": biggest_skipped,
        },
        "verdict": {
            "avoided_worst_days": avoided_worst,
            "modeled_edge_positive": edge_positive,
            "notes": verdict_lines,
        },
        "params": {
            "risk_free_rate": R,
            "T_one_day_years": T_ONE_DAY,
            "start_equity": START_EQUITY,
            "risk_fraction": RISK_FRACTION,
            "short_strike_em_mult": 1.2,
            "long_wing_em_mult": 1.7,
            "macro_events": MACRO_EVENTS,
        },
        "caveats": [
            "Modeled option prices via Black-Scholes (no free historical 0DTE data).",
            "v2 downside model: intraday high/low breach detection + stop-out at 2x credit (capped at wing width).",
            "A short-strike touch is treated as a full stop-loss, even if price recovered by close (conservative).",
            "Omits the live tool's opening-behavior factor (daily data only).",
            "Black-Scholes approximation (lognormal, constant vol, no skew); no slippage or commissions.",
        ],
        "per_day": [
            {
                "date": d["date"],
                "vix": d["vix"],
                "overnight_move_pct": round(d["overnight_move_pct"], 3),
                "score": d["score"],
                "category": d["category"],
                "decision": d["decision"],
                "skip_reason": d["skip_reason"],
                "hard_events": d["hard_events"],
                "daily_move_pct": round(d["daily_move_pct"], 3),
                "trade_pnl": (round(d["trade"]["trade_pnl"], 2)
                              if "trade" in d else None),
                "contracts": (d["trade"]["contracts"] if "trade" in d else None),
            }
            for d in decisions
        ],
    }

    out_path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "backtest_results.json")
    with open(out_path, "w") as f:
        json.dump(summary, f, indent=2)
    print("Wrote machine-readable summary -> %s" % out_path)

    return summary


if __name__ == "__main__":
    run()
