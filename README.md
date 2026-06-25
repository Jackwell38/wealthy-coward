# The Wealthy Coward

A SPY 0DTE day-screening dashboard that runs 100% locally on your Mac. It pulls free
market data (VIX, overnight gap, opening behavior), runs a transparent additive-penalty
risk score, and tells you whether today is the kind of day worth trading — or one to skip.

**Screening only. It NEVER places trades. Educational / paper use.**

## The Survivability Philosophy (in 2 lines)

The edge is AVOIDING bad days, not finding the perfect trade.
A coward who sits out the chaos days gets rich by not blowing up.

## How To Run

Three copy-paste commands from inside the `13 Wealthy Coward/` folder:

```bash
python3 -m venv venv
./venv/bin/pip install -r app/requirements.txt
./venv/bin/python app/app.py
```

Then open **http://127.0.0.1:5000** in your browser.

To stop the server, press `Ctrl+C` in the terminal where it's running.

> **macOS port 5000 note:** macOS "AirPlay Receiver" (ControlCenter) also listens on
> port 5000 and will return a `403`. If the page won't load, turn off AirPlay Receiver
> under System Settings → General → AirDrop & Handoff, or edit the last line of
> `app/app.py` to use another port (e.g. `port=5001`) and open `http://127.0.0.1:5001`.

## What You're Looking At

- **Risk Score (0–100):** additive penalties — calm = low, chaos = high. Color-coded
  GREEN / YELLOW / ORANGE / RED.
- **Probability of Profit:** a *model estimate derived from the risk score* — see caveat below.
- **Wait Before Entry:** 40 min default, 50 min on elevated days. Let the open settle.
- **Morning Checklist:** toggle macro events (FOMC, CPI, PCE, Jobs/NFP, Powell) and
  mega-cap earnings. Toggling re-scores live. Hard events force an automatic NO TRADE.
- **Factor Breakdown:** exactly which factors added points and why (full transparency).
- **Journal tab:** log traded/skipped + a note; tracks your consecutive no-trade
  "discipline streak."

## Free-Data Caveats (read these)

- **Events are a manual morning checklist.** The app does NOT auto-detect FOMC/CPI/earnings.
  You check them off each morning from your own economic-calendar glance. If you forget to
  toggle a hard event, the score won't know it's a NO-TRADE day.
- **Probability of Profit is a MODEL estimate, not Greeks-based.** It is computed from the
  risk score (`pop = 90 - score*0.62`, clamped), not from real option deltas, implied
  volatility, or a proper probability-of-profit calc. Treat it as a relative risk gauge,
  not a true statistical probability.
- **Data is free and delayed ~15 minutes** (Yahoo via yfinance). It is unofficial and
  rate-limited; the app caches market pulls for ~60s. On weekends/holidays it shows the
  last completed trading session.
- **Opening behavior needs the market open.** Before 09:30 ET with no prints, opening
  behavior reads "unknown" (a small uncertainty penalty), which is expected.

## Disclaimer

Educational / paper screening only. **Not financial advice.** This tool never places trades.
Market data is delayed and provided by an unofficial free source with no guarantee of
accuracy. You alone are responsible for any trading decisions. Trading options, especially
0DTE, can result in the rapid and total loss of capital.
</content>
</invoke>
