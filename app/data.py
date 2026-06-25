# data.py — Market data via yfinance.
#
# Each public function returns a dict that always includes an "ok" key so the
# UI/API degrades gracefully if a feed fails. We NEVER let a yfinance error
# bubble up as an unhandled exception.
#
# Confirmed methods (see SPEC.md):
#   VIX:       Ticker("^VIX").fast_info["lastPrice"], fallback history(period="5d")
#   Overnight: SPY daily Close anchor (NOT fast_info["previousClose"])
#   Intraday:  SPY 1m bars, derive session date from m.index[-1].date()

import warnings

# Filter the harmless LibreSSL/urllib3 NotOpenSSLWarning that prints on import.
warnings.filterwarnings("ignore", message=".*OpenSSL.*")
warnings.filterwarnings("ignore", message=".*LibreSSL.*")

try:
    import yfinance as yf
except Exception as _imp_err:  # pragma: no cover - import guard
    yf = None
    _YF_IMPORT_ERROR = str(_imp_err)
else:
    _YF_IMPORT_ERROR = None


def _yf_ready():
    """Return an error string if yfinance is unusable, else None."""
    if yf is None:
        return "yfinance not available: %s" % _YF_IMPORT_ERROR
    return None


# ---------------------------------------------------------------------------
# VIX
# ---------------------------------------------------------------------------
def get_vix():
    """Latest VIX level.

    Returns: {"ok": bool, "vix": float|None, "source": str|None, "error": str|None}
    """
    err = _yf_ready()
    if err:
        return {"ok": False, "vix": None, "source": None, "error": err}

    try:
        vix = yf.Ticker("^VIX")
        # Preferred: fast_info lastPrice (intraday-aware, confirmed accurate).
        try:
            level = vix.fast_info["lastPrice"]
            if level is not None:
                return {
                    "ok": True,
                    "vix": float(level),
                    "source": "fast_info",
                    "error": None,
                }
        except Exception:
            pass  # fall through to history fallback

        # Fallback: daily Close (always present; 5d cushions non-trading days).
        hist = vix.history(period="5d", interval="1d")
        if hist is None or hist.empty:
            return {
                "ok": False,
                "vix": None,
                "source": None,
                "error": "VIX history returned no rows",
            }
        level = float(hist["Close"].iloc[-1])
        return {"ok": True, "vix": level, "source": "history", "error": None}
    except Exception as e:
        return {"ok": False, "vix": None, "source": None, "error": str(e)}


# ---------------------------------------------------------------------------
# Overnight move
# ---------------------------------------------------------------------------
def get_overnight_move():
    """SPY % change of latest price vs the PRIOR session's official close.

    Anchors on the daily history Close (fast_info["previousClose"] is lagged).

    Returns: {
        "ok": bool, "overnight_pct": float|None,
        "prior_close": float|None, "latest_price": float|None,
        "source": str|None, "error": str|None
    }
    """
    err = _yf_ready()
    if err:
        return {
            "ok": False,
            "overnight_pct": None,
            "prior_close": None,
            "latest_price": None,
            "source": None,
            "error": err,
        }

    try:
        spy = yf.Ticker("SPY")
        d = spy.history(period="5d", interval="1d")
        if d is None or d.empty:
            return {
                "ok": False,
                "overnight_pct": None,
                "prior_close": None,
                "latest_price": None,
                "source": None,
                "error": "SPY daily history returned no rows",
            }

        closes = d["Close"]

        # Try to get a truly live latest price first.
        latest_price = None
        try:
            lp = spy.fast_info["lastPrice"]
            if lp is not None:
                latest_price = float(lp)
        except Exception:
            latest_price = None

        # We need at least 2 daily rows to establish a prior completed session.
        if len(closes) < 2:
            return {
                "ok": False,
                "overnight_pct": None,
                "prior_close": None,
                "latest_price": latest_price,
                "source": None,
                "error": "Not enough daily rows to establish a prior session "
                "(need >=2, got %d)" % len(closes),
            }

        latest_close = float(closes.iloc[-1])

        if latest_price is not None:
            # Live price available: anchor on prior completed session (iloc[-2]).
            prior_close = float(closes.iloc[-2])
            numerator = latest_price
            source = "fast_info_vs_prior_close"
        else:
            # No live price: compare last completed close vs the one before it.
            prior_close = float(closes.iloc[-2])
            numerator = latest_close
            latest_price = latest_close
            source = "daily_close_vs_prior_close"

        if prior_close == 0:
            return {
                "ok": False,
                "overnight_pct": None,
                "prior_close": prior_close,
                "latest_price": numerator,
                "source": source,
                "error": "Prior close is zero",
            }

        overnight_pct = (numerator / prior_close - 1.0) * 100.0
        return {
            "ok": True,
            "overnight_pct": float(overnight_pct),
            "prior_close": prior_close,
            "latest_price": float(numerator),
            "source": source,
            "error": None,
        }
    except Exception as e:
        return {
            "ok": False,
            "overnight_pct": None,
            "prior_close": None,
            "latest_price": None,
            "source": None,
            "error": str(e),
        }


# ---------------------------------------------------------------------------
# Opening behavior
# ---------------------------------------------------------------------------
def _classify_opening(opening_bars):
    """Classify the opening window from a DataFrame of 1m bars.

    Returns (classification, metrics_dict).

    Heuristic metrics:
      - opening_range_pct : (high - low) / first_open * 100  (window volatility)
      - net_move_pct      : signed close-to-close move over the window
      - total_path_pct    : sum of |bar-to-bar moves| (how much it traveled)
      - trendiness        : |net move| / total path in [0,1] (1 = pure trend)
      - flips             : number of close-to-close direction changes
    """
    metrics = {
        "bars": int(len(opening_bars)) if opening_bars is not None else 0,
        "opening_range_pct": None,
        "net_move_pct": None,
        "total_path_pct": None,
        "trendiness": None,
        "flips": None,
    }

    if opening_bars is None or opening_bars.empty or len(opening_bars) < 2:
        return "unknown", metrics

    closes = opening_bars["Close"].astype(float).tolist()
    highs = opening_bars["High"].astype(float).tolist()
    lows = opening_bars["Low"].astype(float).tolist()
    first_open = float(opening_bars["Open"].iloc[0])
    if first_open == 0:
        return "unknown", metrics

    win_high = max(highs)
    win_low = min(lows)
    opening_range_pct = (win_high - win_low) / first_open * 100.0

    net_move = closes[-1] - closes[0]
    net_move_pct = net_move / first_open * 100.0

    # Total path = sum of absolute bar-to-bar moves; flips = direction changes.
    total_path = 0.0
    flips = 0
    prev_dir = 0
    for i in range(1, len(closes)):
        step = closes[i] - closes[i - 1]
        total_path += abs(step)
        if step > 0:
            cur_dir = 1
        elif step < 0:
            cur_dir = -1
        else:
            cur_dir = 0
        if cur_dir != 0 and prev_dir != 0 and cur_dir != prev_dir:
            flips += 1
        if cur_dir != 0:
            prev_dir = cur_dir

    total_path_pct = total_path / first_open * 100.0
    trendiness = (abs(net_move) / total_path) if total_path > 0 else 0.0

    metrics.update(
        {
            "opening_range_pct": round(opening_range_pct, 4),
            "net_move_pct": round(net_move_pct, 4),
            "total_path_pct": round(total_path_pct, 4),
            "trendiness": round(trendiness, 4),
            "flips": int(flips),
        }
    )

    # ----- Classification logic (tunable thresholds) -----
    # Disorderly: violently wide range / huge total path (unstable tape).
    if opening_range_pct >= 0.9 or total_path_pct >= 1.8:
        return "disorderly", metrics

    # Calm: quiet tape — tight range and small total path.
    if opening_range_pct < 0.25 and total_path_pct < 0.6:
        return "calm", metrics

    # Trend: strongly directional with a real net move.
    if trendiness >= 0.45 and abs(net_move_pct) >= 0.2:
        return "trend", metrics

    # Whipsaw: choppy — many flips and weak directionality.
    if flips >= 6 and trendiness < 0.35:
        return "whipsaw", metrics

    # Soft fallbacks for the middle ground.
    if trendiness >= 0.35:
        return "trend", metrics
    if flips >= 4:
        return "whipsaw", metrics

    return "calm", metrics


def get_opening_behavior(wait_minutes):
    """Classify SPY's opening behavior over the first `wait_minutes` of RTH.

    Uses 1m intraday bars starting at the official 09:30 ET open.

    Returns: {
        "ok": bool,
        "classification": "calm"|"trend"|"whipsaw"|"disorderly"|"unknown",
        "metrics": {...},
        "session_date": str|None,
        "wait_minutes": int,
        "error": str|None
    }
    """
    try:
        wait_minutes = int(wait_minutes)
    except (TypeError, ValueError):
        wait_minutes = 30
    if wait_minutes <= 0:
        wait_minutes = 30

    base = {
        "ok": False,
        "classification": "unknown",
        "metrics": {},
        "session_date": None,
        "wait_minutes": wait_minutes,
        "error": None,
    }

    err = _yf_ready()
    if err:
        base["error"] = err
        return base

    try:
        spy = yf.Ticker("SPY")
        m = spy.history(period="1d", interval="1m")

        if m is None or m.empty:
            # Pre-open with no prints yet — genuinely no intraday data.
            base["error"] = "No intraday data yet (market likely not open)"
            base["classification"] = "unknown"
            base["ok"] = True  # feed worked; just nothing to classify
            return base

        # Derive the session date from the data (handles weekends/holidays).
        last_day = m.index[-1].date()
        today_bars = m[m.index.map(lambda ts: ts.date()) == last_day]
        base["session_date"] = str(last_day)

        if today_bars is None or today_bars.empty:
            base["error"] = "No bars for the most recent session"
            base["classification"] = "unknown"
            base["ok"] = True
            return base

        # Opening window = first `wait_minutes` from 09:30 ET.
        end_total = (9 * 60 + 30) + wait_minutes
        end_hh = end_total // 60
        end_mm = end_total % 60
        end_str = "%02d:%02d" % (end_hh, end_mm)
        opening = None
        try:
            opening = today_bars.between_time("09:30", end_str)
        except Exception:
            opening = None

        if opening is None or opening.empty:
            # Fall back to the first N bars of the session.
            opening = today_bars.iloc[:wait_minutes]

        classification, metrics = _classify_opening(opening)
        base["ok"] = True
        base["classification"] = classification
        base["metrics"] = metrics
        return base
    except Exception as e:
        base["error"] = str(e)
        base["classification"] = "unknown"
        base["ok"] = False
        return base


if __name__ == "__main__":
    import json

    print("VIX:", json.dumps(get_vix(), indent=2))
    print("Overnight:", json.dumps(get_overnight_move(), indent=2))
    print("Opening(30):", json.dumps(get_opening_behavior(30), indent=2))
