# scoring.py — Pure scoring engine (no I/O).
#
# compute_score(inputs) -> {score, category, pop, pop_label, wait_time,
#                           verdict, breakdown, inputs_echo}
#
# Philosophy: survivability over optimization. Penalties are ADDITIVE.
# Every penalty is recorded in `breakdown` for full transparency.

# Hard macro events: if any is checked, it forces NO TRADE regardless of score.
HARD_EVENTS = ["FOMC", "CPI", "PCE", "Jobs Report / NFP", "Powell Speech"]

# Penalty applied per HARD event in the breakdown (transparency). The NO-TRADE
# override is what actually matters, but we still show the cost.
HARD_EVENT_POINTS = 25

# Lighter / other events each add this many points (no auto NO-TRADE).
LIGHT_EVENT_POINTS = 10

EARNINGS_POINTS = 10


def _vix_penalty(vix):
    """VIX (v2, escalating so a crash can't score as merely YELLOW):
    <14 ->0 | 14-18 ->+8 | 18-22 ->+18 | 22-26 ->+30 | 26-30 ->+45 | >30 ->+60.
    >=26 forces ORANGE/RED (auto-skip); >30 is an extreme hard no-trade level."""
    if vix is None:
        # No data — small uncertainty penalty, flagged in the reason.
        return 5, "VIX data unavailable (uncertainty penalty)"
    if vix < 14:
        return 0, "VIX %.2f (<14): calm volatility" % vix
    if vix < 18:
        return 8, "VIX %.2f (14-18): mildly elevated" % vix
    if vix <= 22:
        return 18, "VIX %.2f (18-22): elevated volatility" % vix
    if vix <= 26:
        return 30, "VIX %.2f (22-26): high volatility" % vix
    if vix <= 30:
        return 45, "VIX %.2f (26-30): very high vol — auto-skip territory" % vix
    return 60, "VIX %.2f (>30): extreme vol — hard NO TRADE" % vix


def _overnight_penalty(move_pct):
    """Overnight |move|: <0.3% -> 0 | 0.3-0.6% -> +8 | >0.6% -> +18."""
    if move_pct is None:
        return 5, "Overnight move unavailable (uncertainty penalty)"
    a = abs(move_pct)
    if a < 0.3:
        return 0, "Overnight move %.2f%% (<0.3%%): quiet gap" % move_pct
    if a <= 0.6:
        return 8, "Overnight move %.2f%% (0.3-0.6%%): moderate gap" % move_pct
    return 18, "Overnight move %.2f%% (>0.6%%): large gap" % move_pct


def _opening_penalty(behavior):
    """Opening: calm 0 | unknown +5 | trend +12 | whipsaw +18 | disorderly +25."""
    table = {
        "calm": (0, "Opening calm: orderly, quiet tape"),
        "unknown": (5, "Opening unknown: no/insufficient intraday data"),
        "trend": (12, "Opening trending: directional move"),
        "whipsaw": (18, "Opening whipsaw: choppy back-and-forth"),
        "disorderly": (25, "Opening disorderly: violent, unstable tape"),
    }
    if behavior not in table:
        return table["unknown"]
    return table[behavior]


def _categorize(score):
    """0-20 GREEN | 21-30 YELLOW | 31-40 ORANGE | 41+ RED."""
    if score <= 20:
        return "GREEN"
    if score <= 30:
        return "YELLOW"
    if score <= 40:
        return "ORANGE"
    return "RED"


def _pop_label(pop):
    """>=80 Very favorable | 70-79 Acceptable | 60-69 Fragile | <60 Avoid."""
    if pop >= 80:
        return "Very favorable"
    if pop >= 70:
        return "Acceptable"
    if pop >= 60:
        return "Fragile"
    return "Avoid"


def compute_score(inputs):
    """Run the scoring engine.

    inputs = {
        vix: float|None,
        overnight_move_pct: float|None,
        opening_behavior: str,                # calm/trend/whipsaw/disorderly/unknown
        macro_events: [str, ...],             # events the user checked
        earnings_flag: bool,
    }
    """
    inputs = inputs or {}
    vix = inputs.get("vix")
    overnight = inputs.get("overnight_move_pct")
    opening = inputs.get("opening_behavior", "unknown")
    macro_events = inputs.get("macro_events") or []
    earnings_flag = bool(inputs.get("earnings_flag", False))

    # Normalize numeric inputs.
    try:
        vix = float(vix) if vix is not None else None
    except (TypeError, ValueError):
        vix = None
    try:
        overnight = float(overnight) if overnight is not None else None
    except (TypeError, ValueError):
        overnight = None
    if opening not in ("calm", "trend", "whipsaw", "disorderly", "unknown"):
        opening = "unknown"

    breakdown = []
    score = 0

    # --- VIX ---
    pts, reason = _vix_penalty(vix)
    score += pts
    breakdown.append({"factor": "VIX", "points": pts, "reason": reason})

    # --- Overnight ---
    pts, reason = _overnight_penalty(overnight)
    score += pts
    breakdown.append({"factor": "Overnight Move", "points": pts, "reason": reason})

    # --- Opening behavior ---
    pts, reason = _opening_penalty(opening)
    score += pts
    breakdown.append({"factor": "Opening Behavior", "points": pts, "reason": reason})

    # --- Earnings flag ---
    if earnings_flag:
        score += EARNINGS_POINTS
        breakdown.append(
            {
                "factor": "Mega-cap Earnings",
                "points": EARNINGS_POINTS,
                "reason": "Mega-cap earnings day flagged",
            }
        )

    # --- Macro events ---
    hard_event_present = False
    for ev in macro_events:
        if ev in HARD_EVENTS:
            hard_event_present = True
            score += HARD_EVENT_POINTS
            breakdown.append(
                {
                    "factor": "Macro Event: %s" % ev,
                    "points": HARD_EVENT_POINTS,
                    "reason": "%s is a HARD event -> auto NO TRADE" % ev,
                }
            )
        else:
            score += LIGHT_EVENT_POINTS
            breakdown.append(
                {
                    "factor": "Macro Event: %s" % ev,
                    "points": LIGHT_EVENT_POINTS,
                    "reason": "%s: lighter event penalty" % ev,
                }
            )

    # Clamp score to [0, 100].
    if score < 0:
        score = 0
    if score > 100:
        score = 100

    category = _categorize(score)

    # --- Wait time: 40 default; 50 if VIX>18 OR |overnight|>0.5% ---
    wait_time = 40
    wait_reason_hits = []
    if vix is not None and vix > 18:
        wait_reason_hits.append("VIX>18")
    if overnight is not None and abs(overnight) > 0.5:
        wait_reason_hits.append("|overnight|>0.5%")
    if wait_reason_hits:
        wait_time = 50

    # --- Probability of profit ---
    pop = round(90 - score * 0.62)
    if pop < 50:
        pop = 50
    if pop > 90:
        pop = 90
    if hard_event_present:
        pop = min(pop, 55)
    pop_label = _pop_label(pop)

    # --- Verdict ---
    if hard_event_present or category == "RED":
        verdict = "NO TRADE — Survivability Takes Priority"
    elif category in ("GREEN", "YELLOW") and pop >= 70:
        verdict = "Favorable Wealthy Coward Day"
    else:
        verdict = "Marginal — Lean toward skipping"

    return {
        "score": int(score),
        "category": category,
        "pop": int(pop),
        "pop_label": pop_label,
        "wait_time": int(wait_time),
        "verdict": verdict,
        "breakdown": breakdown,
        "inputs_echo": {
            "vix": vix,
            "overnight_move_pct": overnight,
            "opening_behavior": opening,
            "macro_events": list(macro_events),
            "earnings_flag": earnings_flag,
            "hard_event_present": hard_event_present,
            "wait_triggers": wait_reason_hits,
        },
    }


if __name__ == "__main__":
    import json

    demo = {
        "vix": 21.51,
        "overnight_move_pct": -2.581,
        "opening_behavior": "whipsaw",
        "macro_events": ["CPI"],
        "earnings_flag": True,
    }
    print(json.dumps(compute_score(demo), indent=2))
