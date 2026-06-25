# app.py — Flask app for The Wealthy Coward.
#
# Serves the dashboard at "/" and the JSON API:
#   GET  /api/score?events=FOMC,CPI&earnings=true&wait=40
#   GET  /api/journal
#   POST /api/journal   (body: {date, decision, category, pop, note})
#   GET  /api/streak
#
# Screening only. NEVER places trades. Educational / paper only.

import json
import os
import subprocess
import sys
import time

from flask import Flask, jsonify, render_template, request

import data
import journal
import scoring

app = Flask(__name__, static_folder="static", template_folder="templates")

# ---------------------------------------------------------------------------
# Tiny in-memory cache for live market data to respect Yahoo rate limits.
# We poll no more than once every CACHE_TTL seconds.
# ---------------------------------------------------------------------------
CACHE_TTL = 60  # seconds
_market_cache = {"ts": 0.0, "wait": None, "payload": None}


def _pull_market(wait_minutes):
    """Pull (cached) live market data. Cache keyed on wait_minutes so changing
    the wait window forces a fresh opening-behavior read."""
    now = time.time()
    if (
        _market_cache["payload"] is not None
        and _market_cache["wait"] == wait_minutes
        and (now - _market_cache["ts"]) < CACHE_TTL
    ):
        return _market_cache["payload"], True  # cached

    vix = data.get_vix()
    overnight = data.get_overnight_move()
    opening = data.get_opening_behavior(wait_minutes)

    payload = {"vix": vix, "overnight": overnight, "opening": opening}
    _market_cache.update({"ts": now, "wait": wait_minutes, "payload": payload})
    return payload, False


def _parse_events(raw):
    """Parse the comma-separated events query param into a clean list."""
    if not raw:
        return []
    return [e.strip() for e in raw.split(",") if e.strip()]


def _parse_bool(raw):
    return str(raw).strip().lower() in ("true", "1", "yes", "on")


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------
@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/score")
def api_score():
    """Pull live data, run the scoring engine, return the full result.

    Query params:
      events   : comma-separated macro events (e.g. FOMC,CPI)
      earnings : true/false mega-cap earnings flag
      wait     : opening-behavior window in minutes (default 40)
    """
    try:
        events = _parse_events(request.args.get("events", ""))
        earnings_flag = _parse_bool(request.args.get("earnings", "false"))
        try:
            wait_minutes = int(request.args.get("wait", 40))
        except (TypeError, ValueError):
            wait_minutes = 40
        if wait_minutes <= 0:
            wait_minutes = 40

        market, from_cache = _pull_market(wait_minutes)

        vix_d = market["vix"]
        overnight_d = market["overnight"]
        opening_d = market["opening"]

        score_inputs = {
            "vix": vix_d.get("vix") if vix_d.get("ok") else None,
            "overnight_move_pct": overnight_d.get("overnight_pct")
            if overnight_d.get("ok")
            else None,
            "opening_behavior": opening_d.get("classification", "unknown"),
            "macro_events": events,
            "earnings_flag": earnings_flag,
        }

        result = scoring.compute_score(score_inputs)

        # Attach the raw data feeds + their ok/error status for transparency.
        result["data"] = {
            "vix": vix_d,
            "overnight": overnight_d,
            "opening": opening_d,
            "from_cache": from_cache,
        }
        result["ok"] = True
        return jsonify(result)
    except Exception as e:
        # Never crash the API — return ok:false with the error message.
        return jsonify({"ok": False, "error": str(e)}), 200


@app.route("/api/journal", methods=["GET"])
def api_journal_list():
    try:
        return jsonify({"ok": True, "entries": journal.load_entries()})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e), "entries": []}), 200


@app.route("/api/journal", methods=["POST"])
def api_journal_add():
    try:
        body = request.get_json(silent=True) or {}
        entry = journal.add_entry(
            {
                "date": body.get("date"),
                "decision": body.get("decision"),
                "category": body.get("category"),
                "pop": body.get("pop"),
                "note": body.get("note"),
            }
        )
        return jsonify({"ok": True, "entry": entry})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 200


# Project root = parent of this app/ folder. The scripts + their results live in code/.
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_CODE_DIR = os.path.join(_PROJECT_ROOT, "code")
_BACKTEST_SCRIPT = os.path.join(_CODE_DIR, "backtest.py")
_BACKTEST_RESULTS = os.path.join(_CODE_DIR, "backtest_results.json")
_STRESS_SCRIPT = os.path.join(_CODE_DIR, "stress_test.py")
_STRESS_RESULTS = os.path.join(_CODE_DIR, "stress_results.json")


@app.route("/api/backtest")
def api_backtest():
    """Return the 60-day backtest results.

    Query params:
      refresh : true -> re-run backtest.py live (pulls fresh data, ~10-60s).
                false/absent -> return the last saved backtest_results.json instantly.
    """
    try:
        refresh = _parse_bool(request.args.get("refresh", "false"))

        if refresh or not os.path.exists(_BACKTEST_RESULTS):
            # Run the backtest as an isolated subprocess so a failure here can
            # never take down the dashboard. Same interpreter, project cwd.
            proc = subprocess.run(
                [sys.executable, _BACKTEST_SCRIPT],
                cwd=_PROJECT_ROOT,
                capture_output=True,
                text=True,
                timeout=180,
            )
            if proc.returncode != 0 and not os.path.exists(_BACKTEST_RESULTS):
                return jsonify({
                    "ok": False,
                    "error": "Backtest run failed: " + (proc.stderr or "unknown error")[-500:],
                }), 200

        with open(_BACKTEST_RESULTS, "r") as f:
            results = json.load(f)

        return jsonify({"ok": True, "results": results, "refreshed": refresh})
    except subprocess.TimeoutExpired:
        return jsonify({"ok": False, "error": "Backtest timed out (data feed slow). Try again."}), 200
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 200


@app.route("/api/stress")
def api_stress():
    """Return the survivability stress-test results (filter vs trade-everything).

    Query params:
      refresh : true -> re-run stress_test.py live (pulls crisis-window data, slow).
                false/absent -> return the last saved stress_results.json instantly.
    """
    try:
        refresh = _parse_bool(request.args.get("refresh", "false"))

        if refresh or not os.path.exists(_STRESS_RESULTS):
            proc = subprocess.run(
                [sys.executable, _STRESS_SCRIPT],
                cwd=_PROJECT_ROOT,
                capture_output=True,
                text=True,
                timeout=300,
            )
            if proc.returncode != 0 and not os.path.exists(_STRESS_RESULTS):
                return jsonify({
                    "ok": False,
                    "error": "Stress run failed: " + (proc.stderr or "unknown error")[-500:],
                }), 200

        with open(_STRESS_RESULTS, "r") as f:
            results = json.load(f)

        return jsonify({"ok": True, "results": results, "refreshed": refresh})
    except subprocess.TimeoutExpired:
        return jsonify({"ok": False, "error": "Stress test timed out. Try again."}), 200
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 200


@app.route("/api/portfolio")
def api_portfolio():
    """Return the $10k paper-portfolio summary. ?advance=true processes any newly
    completed trading days first."""
    try:
        advance = _parse_bool(request.args.get("advance", "false"))
        if advance:
            proc = subprocess.run(
                [sys.executable, os.path.join(_PROJECT_ROOT, "portfolio.py")],
                cwd=_PROJECT_ROOT, capture_output=True, text=True, timeout=180,
            )
            if proc.returncode != 0:
                return jsonify({"ok": False, "error": (proc.stderr or "advance failed")[-500:]}), 200
        sys.path.insert(0, _PROJECT_ROOT)
        import portfolio
        return jsonify({"ok": True, "summary": portfolio.summary(), "advanced": advance})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 200


@app.route("/api/streak")
def api_streak():
    try:
        s = journal.get_streak()
        s["ok"] = True
        return jsonify(s)
    except Exception as e:
        return jsonify({"ok": False, "error": str(e), "streak": 0}), 200


if __name__ == "__main__":
    # Local-only screening tool. Debug off by default; flip if you need it.
    app.run(host="127.0.0.1", port=5001, debug=False)
