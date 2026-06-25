# stress_test.py — Wealthy Coward survivability test across real crisis windows.
#
# Reuses the EXACT scoring + iron-condor model from backtest.py, but runs it over
# famous high-volatility periods instead of the calm last-60-days window. For each
# window it compares the FILTERED strategy (only trade GREEN/YELLOW days) against a
# NAIVE baseline (trade every single day, no filter) on a $10k account.
#
# The point: in a crash, VIX is elevated -> the filter says NO TRADE almost every
# day -> it preserves capital while the naive premium-seller gets run over.
#
# MODELED, not live fills. Same caveats as the 60-day backtest apply.

import json
import math
from datetime import datetime, timedelta

import yfinance as yf

import backtest as bt  # reuse decide_day, model_iron_condor, constants


# Real crisis / high-vol windows (start inclusive, end exclusive-ish per yfinance).
WINDOWS = [
    {"key": "covid_2020",   "label": "COVID Crash (Feb-Apr 2020)",        "start": "2020-02-18", "end": "2020-05-01"},
    {"key": "bear_2022",    "label": "2022 Bear Market (full year)",       "start": "2022-01-03", "end": "2022-12-31"},
    {"key": "svb_2023",     "label": "Regional Bank Crisis (Mar 2023)",    "start": "2023-03-01", "end": "2023-04-01"},
    {"key": "carry_2024",   "label": "Yen Carry Unwind (Aug 2024)",        "start": "2024-07-25", "end": "2024-08-23"},
]


def _col(df, field):
    if isinstance(df.columns, __import__("pandas").MultiIndex):
        return df[field].iloc[:, 0]
    return df[field]


def load_window(start, end):
    """Load SPY+VIX daily for a window, padding the start so day 1 has a prior."""
    pad_start = (datetime.strptime(start, "%Y-%m-%d") - timedelta(days=12)).strftime("%Y-%m-%d")
    spy = yf.download("SPY", start=pad_start, end=end, interval="1d", auto_adjust=False, progress=False)
    vix = yf.download("^VIX", start=pad_start, end=end, interval="1d", auto_adjust=False, progress=False)
    if spy is None or spy.empty or vix is None or vix.empty:
        raise RuntimeError("No data for window %s..%s" % (start, end))

    spy_open, spy_close = _col(spy, "Open"), _col(spy, "Close")
    spy_high, spy_low = _col(spy, "High"), _col(spy, "Low")
    vix_close = _col(vix, "Close")
    vix_by_date = {ts.strftime("%Y-%m-%d"): float(v) for ts, v in vix_close.items()}

    rows, prior_close, prior_date = [], None, None
    for ts in spy.index:
        ds = ts.strftime("%Y-%m-%d")
        rows.append({
            "date": ds,
            "open": float(spy_open.loc[ts]),
            "high": float(spy_high.loc[ts]),
            "low": float(spy_low.loc[ts]),
            "close": float(spy_close.loc[ts]),
            "prior_close": prior_close,
            "prior_date": prior_date,
        })
        prior_close, prior_date = float(spy_close.loc[ts]), ds

    rows = [r for r in rows if r["prior_close"] is not None and r["date"] >= start]
    for r in rows:
        r["prior_vix"] = vix_by_date.get(r["prior_date"])
    return [r for r in rows if r["prior_vix"] is not None]


def _trade_pnl(row, equity):
    """Model one iron-condor trade with 2%-risk sizing. Returns (pnl, contracts)."""
    ic = bt.model_iron_condor(row, row["prior_vix"])
    maxloss = ic["max_loss_per_contract"]
    budget = bt.RISK_FRACTION * equity
    contracts = max(1, int(budget // maxloss)) if maxloss > 0 else 1
    return contracts * ic["pnl_per_contract"], contracts


def simulate(rows):
    """Run filtered strategy vs naive 'trade every day' over the rows."""
    filt_eq = bt.START_EQUITY
    naive_eq = bt.START_EQUITY
    filt_min = filt_eq
    naive_min = naive_eq

    trade_days = skip_days = wins = losses = 0
    skip_moves = []          # |daily move| on days we SKIPPED
    trade_moves = []         # |daily move| on days we TRADED
    big_down_days = 0        # days SPY moved < -2% (open->close)
    big_down_traded = 0      # of those, how many a naive trader was exposed to (all) vs filter traded
    big_down_filter_traded = 0
    worst_naive_day = 0.0
    worst_filt_day = 0.0

    for r in rows:
        d = bt.decide_day(r)
        move = (r["close"] - r["open"]) / r["open"] * 100.0
        amove = abs(move)

        # naive: always trade
        npnl, _ = _trade_pnl(r, naive_eq)
        naive_eq += npnl
        naive_min = min(naive_min, naive_eq)
        worst_naive_day = min(worst_naive_day, npnl)

        if move < -2.0:
            big_down_days += 1

        if d["decision"] == "TRADE":
            trade_days += 1
            trade_moves.append(amove)
            fpnl, _ = _trade_pnl(r, filt_eq)
            filt_eq += fpnl
            filt_min = min(filt_min, filt_eq)
            worst_filt_day = min(worst_filt_day, fpnl)
            if fpnl > 0:
                wins += 1
            elif fpnl < 0:
                losses += 1
            if move < -2.0:
                big_down_filter_traded += 1
        else:
            skip_days += 1
            skip_moves.append(amove)

    n = len(rows)
    return {
        "trading_days": n,
        "trade_days": trade_days,
        "skip_days": skip_days,
        "pct_days_skipped": round(skip_days / n * 100, 1) if n else 0,
        "win_rate_pct": round(wins / trade_days * 100, 1) if trade_days else None,
        "wins": wins, "losses": losses,
        "filtered_final": round(filt_eq, 2),
        "filtered_return_pct": round((filt_eq / bt.START_EQUITY - 1) * 100, 2),
        "filtered_min_equity": round(filt_min, 2),
        "filtered_max_drawdown_pct": round((filt_min / bt.START_EQUITY - 1) * 100, 2),
        "naive_final": round(naive_eq, 2),
        "naive_return_pct": round((naive_eq / bt.START_EQUITY - 1) * 100, 2),
        "naive_min_equity": round(naive_min, 2),
        "naive_max_drawdown_pct": round((naive_min / bt.START_EQUITY - 1) * 100, 2),
        "mean_abs_move_trade_pct": round(sum(trade_moves) / len(trade_moves), 3) if trade_moves else None,
        "mean_abs_move_skip_pct": round(sum(skip_moves) / len(skip_moves), 3) if skip_moves else None,
        "big_down_days_lt_minus2pct": big_down_days,
        "big_down_days_filter_traded": big_down_filter_traded,
        "worst_naive_single_day_pnl": round(worst_naive_day, 2),
        "worst_filtered_single_day_pnl": round(worst_filt_day, 2),
    }


def main():
    out = {
        "generated_at": datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
        "model": "wealthy_coward_stress_v1",
        "note": "Historical windows use VIX + overnight-gap filter only; no macro-event "
                "calendar for these dates, so real skips would be even higher. MODELED option prices.",
        "windows": [],
    }
    print("=" * 70)
    print("THE WEALTHY COWARD — SURVIVABILITY STRESS TEST")
    print("Filtered strategy vs. naive 'trade every day'  ·  $10,000 start each")
    print("=" * 70)

    for w in WINDOWS:
        try:
            rows = load_window(w["start"], w["end"])
            res = simulate(rows)
        except Exception as e:
            print("\n%s — FAILED: %s" % (w["label"], e))
            out["windows"].append({**w, "error": str(e)})
            continue

        res.update({"key": w["key"], "label": w["label"], "start": w["start"], "end": w["end"]})
        out["windows"].append(res)

        print("\n" + "-" * 70)
        print(w["label"] + "   (" + w["start"] + " → " + w["end"] + ")")
        print("-" * 70)
        print("  Trading days: %d   |   SKIPPED: %d (%.1f%%)   TRADED: %d"
              % (res["trading_days"], res["skip_days"], res["pct_days_skipped"], res["trade_days"]))
        print("  Big down days (<-2%%): %d   |   filter traded into only %d of them"
              % (res["big_down_days_lt_minus2pct"], res["big_down_days_filter_traded"]))
        print("  FILTERED : $%s  (%+.2f%%)   worst drawdown %.2f%%"
              % (f"{res['filtered_final']:,.0f}", res["filtered_return_pct"], res["filtered_max_drawdown_pct"]))
        print("  NAIVE    : $%s  (%+.2f%%)   worst drawdown %.2f%%"
              % (f"{res['naive_final']:,.0f}", res["naive_return_pct"], res["naive_max_drawdown_pct"]))
        edge = res["filtered_return_pct"] - res["naive_return_pct"]
        print("  >> Filter saved %+.2f pts vs trading blind." % edge)

    with open("stress_results.json", "w") as f:
        json.dump(out, f, indent=2)
    print("\nWrote stress_results.json")
    return out


if __name__ == "__main__":
    main()
