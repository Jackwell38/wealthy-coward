/* ============================================================
   The Wealthy Coward — frontend logic (vanilla JS)
   Consumes: GET /api/score, GET/POST /api/journal, GET /api/streak
   ============================================================ */

(function () {
  "use strict";

  // Checklist definition. `hard` events force NO TRADE (per SPEC).
  // `earnings` is a special toggle that maps to the &earnings= param, not &events=.
  var CHECKLIST = [
    { key: "FOMC",              label: "FOMC",                  hard: true,  kind: "event" },
    { key: "CPI",               label: "CPI",                   hard: true,  kind: "event" },
    { key: "PCE",               label: "PCE",                   hard: true,  kind: "event" },
    { key: "Jobs Report / NFP", label: "Jobs Report / NFP",     hard: true,  kind: "event" },
    { key: "Powell Speech",     label: "Powell Speech",         hard: true,  kind: "event" },
    { key: "__earnings__",      label: "Mega-cap earnings",     hard: false, kind: "earnings" }
  ];

  var state = {
    checked: {},          // key -> bool
    lastScore: null,      // last /api/score payload
    countdownTimer: null,
    countdownEnd: null,
    backtestLoaded: false // load saved backtest once on first tab open
  };

  // ---- tiny DOM helpers ----
  function $(id) { return document.getElementById(id); }
  function el(tag, cls, txt) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (txt != null) e.textContent = txt;
    return e;
  }
  function catColorClass(category) {
    switch ((category || "").toUpperCase()) {
      case "GREEN":  return "c-green";
      case "YELLOW": return "c-yellow";
      case "ORANGE": return "c-orange";
      case "RED":    return "c-red";
      default:       return "c-green";
    }
  }

  // ================= Checklist =================
  function buildChecklist() {
    var wrap = $("checklist");
    wrap.innerHTML = "";
    CHECKLIST.forEach(function (item) {
      state.checked[item.key] = false;
      var row = el("div", "toggle-row" + (item.hard ? " hard" : ""));
      row.setAttribute("role", "switch");
      row.setAttribute("aria-checked", "false");
      row.dataset.key = item.key;

      var label = el("div", "toggle-label");
      label.appendChild(el("span", null, item.label));
      if (item.hard) label.appendChild(el("span", "hard-tag", "NO-TRADE"));

      var sw = el("div", "switch");

      row.appendChild(label);
      row.appendChild(sw);
      row.addEventListener("click", function () { toggle(item.key, row); });
      wrap.appendChild(row);
    });
  }

  function toggle(key, row) {
    state.checked[key] = !state.checked[key];
    row.classList.toggle("on", state.checked[key]);
    row.setAttribute("aria-checked", state.checked[key] ? "true" : "false");
    fetchScore(false); // re-query without re-pulling? endpoint always pulls; this re-scores live
  }

  function selectedEvents() {
    return CHECKLIST
      .filter(function (i) { return i.kind === "event" && state.checked[i.key]; })
      .map(function (i) { return i.key; });
  }
  function earningsFlag() {
    return !!state.checked["__earnings__"];
  }

  // ================= Score =================
  function fetchScore(isRecheck) {
    var events = selectedEvents();
    var params = new URLSearchParams();
    if (events.length) params.set("events", events.join(","));
    params.set("earnings", earningsFlag() ? "true" : "false");

    var status = $("recheck-status");
    status.className = "recheck-status";
    status.textContent = isRecheck ? "Pulling fresh market data…" : "Re-scoring…";

    var btn = $("recheck-btn");
    btn.disabled = true;

    fetch("/api/score?" + params.toString())
      .then(function (r) {
        if (!r.ok) throw new Error("HTTP " + r.status);
        return r.json();
      })
      .then(function (data) {
        state.lastScore = data;
        renderScore(data);
        status.className = "recheck-status ok";
        status.textContent = "Updated " + new Date().toLocaleTimeString();
      })
      .catch(function (err) {
        status.className = "recheck-status err";
        status.textContent = "Score unavailable — " + err.message;
        renderScoreError();
      })
      .finally(function () { btn.disabled = false; });
  }

  function renderScore(d) {
    // ----- score -----
    var sv = $("score-value");
    sv.textContent = (d.score != null) ? d.score : "--";
    sv.className = "score-value " + catColorClass(d.category);

    var sc = $("score-category");
    sc.textContent = d.category || "—";
    sc.className = "score-category " + catColorClass(d.category);

    // ----- PoP -----
    $("pop-value").innerHTML = (d.pop != null ? d.pop : "--") + '<span class="pct">%</span>';
    var pl = $("pop-label");
    pl.textContent = d.pop_label || "—";
    pl.className = "pop-label " + popColor(d.pop);

    // ----- wait -----
    var wt = (d.wait_time != null) ? d.wait_time : "--";
    $("wait-badge").textContent = wt + " min";

    // ----- verdict banner -----
    renderVerdict(d);

    // ----- breakdown -----
    renderBreakdown(d.breakdown);

    // ----- live inputs echo -----
    renderInputs(d);
  }

  function popColor(pop) {
    if (pop == null) return "";
    if (pop >= 80) return "c-green";
    if (pop >= 70) return "c-yellow";
    if (pop >= 60) return "c-orange";
    return "c-red";
  }

  function renderVerdict(d) {
    var banner = $("verdict-banner");
    var txt = $("verdict-text");
    txt.textContent = d.verdict || "—";
    var v = (d.verdict || "").toLowerCase();
    var cat = (d.category || "").toUpperCase();
    banner.className = "verdict-banner";
    if (v.indexOf("no trade") !== -1 || cat === "RED") {
      banner.classList.add("notrade");
    } else if (v.indexOf("favorable") !== -1) {
      banner.classList.add("go");
    } else {
      banner.classList.add("marginal");
    }
  }

  function renderBreakdown(breakdown) {
    var body = $("breakdown-body");
    body.innerHTML = "";
    if (!breakdown || !breakdown.length) {
      body.appendChild(rowSpan(3, "No factors contributed points."));
      return;
    }
    breakdown.forEach(function (b) {
      var tr = el("tr");
      tr.appendChild(tdCls("factor-name", b.factor != null ? b.factor : "—"));
      var pts = (b.points != null) ? b.points : 0;
      var ptsTd = el("td", "num " + (pts > 0 ? "pts-pos" : "pts-zero"),
        (pts > 0 ? "+" : "") + pts);
      tr.appendChild(ptsTd);
      tr.appendChild(tdCls("reason-cell", b.reason != null ? b.reason : ""));
      body.appendChild(tr);
    });
  }

  function renderInputs(d) {
    var ie = d.inputs_echo || {};
    setText("in-vix", fmt(ie.vix));
    setText("in-overnight", ie.overnight_move_pct != null
      ? (Number(ie.overnight_move_pct) >= 0 ? "+" : "") + Number(ie.overnight_move_pct).toFixed(2) + "%"
      : "—");
    setText("in-opening", ie.opening_behavior != null ? String(ie.opening_behavior).toUpperCase() : "—");
    setText("in-earnings", ie.earnings_flag ? "YES" : "no");

    // surface any data-feed warning if backend included one
    var warn = $("data-warning");
    var msg = d.data_warning || d.warning || (ie.data_unavailable ? "Some live data unavailable — degraded estimate." : "");
    warn.textContent = msg || "";
  }

  function renderScoreError() {
    $("score-value").textContent = "--";
    $("pop-value").innerHTML = '--<span class="pct">%</span>';
    $("wait-badge").textContent = "-- min";
    var banner = $("verdict-banner");
    banner.className = "verdict-banner loading";
    $("verdict-text").textContent = "Data unavailable — check the backend / market feed.";
    $("breakdown-body").innerHTML = "";
    $("breakdown-body").appendChild(rowSpan(3, "No data."));
  }

  function fmt(n) { return (n == null) ? "—" : (typeof n === "number" ? n.toFixed(2) : String(n)); }
  function setText(id, t) { var e = $(id); if (e) e.textContent = t; }
  function tdCls(cls, txt) { var t = el("td", cls); t.textContent = txt; return t; }
  function rowSpan(cols, txt) {
    var tr = el("tr"); var td = el("td", "muted", txt);
    td.colSpan = cols; tr.appendChild(td); return tr;
  }

  // ================= Re-check =================
  function setupRecheck() {
    var btn = $("recheck-btn");
    if (btn) btn.addEventListener("click", function () { fetchScore(true); });
  }

  // ================= Countdown =================
  function setupCountdown() {
    $("countdown-btn").addEventListener("click", function () {
      if (state.countdownTimer) { stopCountdown(); return; }
      var mins = state.lastScore && state.lastScore.wait_time ? state.lastScore.wait_time : 40;
      startCountdown(mins);
    });
  }
  function startCountdown(mins) {
    state.countdownEnd = Date.now() + mins * 60 * 1000;
    $("countdown-btn").textContent = "STOP";
    $("countdown").classList.add("running");
    tickCountdown();
    state.countdownTimer = setInterval(tickCountdown, 1000);
  }
  function tickCountdown() {
    var remain = Math.max(0, Math.round((state.countdownEnd - Date.now()) / 1000));
    var m = Math.floor(remain / 60), s = remain % 60;
    $("countdown").textContent = pad(m) + ":" + pad(s);
    if (remain <= 0) {
      clearInterval(state.countdownTimer);
      state.countdownTimer = null;
      var cd = $("countdown");
      cd.classList.remove("running"); cd.classList.add("done");
      cd.textContent = "OPEN SETTLED";
      $("countdown-btn").textContent = "RESTART";
    }
  }
  function stopCountdown() {
    clearInterval(state.countdownTimer);
    state.countdownTimer = null;
    $("countdown").classList.remove("running", "done");
    $("countdown").textContent = "--:--";
    $("countdown-btn").textContent = "START COUNTDOWN";
  }
  function pad(n) { return (n < 10 ? "0" : "") + n; }

  // ================= Tabs =================
  function setupTabs() {
    var tabs = document.querySelectorAll(".tab");
    tabs.forEach(function (t) {
      t.addEventListener("click", function () {
        tabs.forEach(function (x) { x.classList.remove("active"); });
        t.classList.add("active");
        document.querySelectorAll(".tab-panel").forEach(function (p) { p.classList.remove("active"); });
        $("tab-" + t.dataset.tab).classList.add("active");
        if (t.dataset.tab === "journal") { loadJournal(); loadStreak(); }
        if (t.dataset.tab === "backtest" && !state.backtestLoaded) { loadBacktest(false); loadStress(false); }
        if (t.dataset.tab === "portfolio") { loadPortfolio(false); }
      });
    });
  }

  // ================= Journal =================
  function setupJournal() {
    // default date = today
    var dt = $("log-date");
    dt.value = new Date().toISOString().slice(0, 10);

    // decision segmented control
    var decision = "skipped";
    document.querySelectorAll(".seg-btn").forEach(function (b) {
      b.addEventListener("click", function () {
        document.querySelectorAll(".seg-btn").forEach(function (x) { x.classList.remove("active"); });
        b.classList.add("active");
        decision = b.dataset.decision;
      });
    });

    $("log-btn").addEventListener("click", function () {
      var status = $("log-status");
      var s = state.lastScore || {};
      var payload = {
        date: $("log-date").value || new Date().toISOString().slice(0, 10),
        decision: decision,
        category: s.category || null,
        pop: (s.pop != null) ? s.pop : null,
        note: $("log-note").value.trim()
      };
      status.className = "recheck-status";
      status.textContent = "Saving…";
      $("log-btn").disabled = true;

      fetch("/api/journal", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload)
      })
        .then(function (r) { if (!r.ok) throw new Error("HTTP " + r.status); return r.json().catch(function () { return {}; }); })
        .then(function () {
          status.className = "recheck-status ok";
          status.textContent = "Saved.";
          $("log-note").value = "";
          loadJournal();
          loadStreak();
        })
        .catch(function (err) {
          status.className = "recheck-status err";
          status.textContent = "Save failed — " + err.message;
        })
        .finally(function () { $("log-btn").disabled = false; });
    });
  }

  function loadJournal() {
    fetch("/api/journal")
      .then(function (r) { if (!r.ok) throw new Error("HTTP " + r.status); return r.json(); })
      .then(function (data) {
        // Backend returns {ok, entries:[...]}; tolerate a bare array too.
        var entries = (data && Array.isArray(data.entries)) ? data.entries
                    : (Array.isArray(data) ? data : []);
        renderHistory(entries);
      })
      .catch(function () {
        $("history-body").innerHTML = "";
        $("history-body").appendChild(rowSpan(5, "History unavailable."));
      });
  }

  function renderHistory(entries) {
    var body = $("history-body");
    body.innerHTML = "";
    if (!entries || !entries.length) {
      body.appendChild(rowSpan(5, "No entries yet."));
      return;
    }
    // newest first
    entries.slice().reverse().forEach(function (e) {
      var tr = el("tr");
      tr.appendChild(tdCls("", e.date || "—"));

      var dTd = el("td");
      var dec = (e.decision || "").toLowerCase();
      var pill = el("span", "pill " + (dec === "traded" ? "traded" : "skipped"),
        (e.decision || "—").toUpperCase());
      dTd.appendChild(pill);
      tr.appendChild(dTd);

      var cTd = el("td");
      cTd.appendChild(el("span", "cat-tag " + catColorClass(e.category), e.category || "—"));
      tr.appendChild(cTd);

      tr.appendChild(el("td", "num", e.pop != null ? e.pop + "%" : "—"));
      tr.appendChild(tdCls("reason-cell", e.note || ""));
      body.appendChild(tr);
    });
  }

  function loadStreak() {
    fetch("/api/streak")
      .then(function (r) { if (!r.ok) throw new Error("HTTP " + r.status); return r.json(); })
      .then(function (d) {
        var v = (d && typeof d.streak === "number") ? d.streak
              : (typeof d === "number" ? d : (d && d.count) || 0);
        $("streak-value").textContent = v;
      })
      .catch(function () { $("streak-value").textContent = "--"; });
  }

  // ================= Backtest =================
  function setupBacktest() {
    var btn = $("bt-run-btn");
    if (btn) btn.addEventListener("click", function () { loadBacktest(true); });
  }

  function loadBacktest(refresh) {
    var status = $("bt-status");
    var btn = $("bt-run-btn");
    status.className = "recheck-status";
    status.textContent = refresh
      ? "Running fresh backtest — pulling 60 days of data, this can take up to a minute…"
      : "Loading saved results…";
    if (btn) btn.disabled = true;

    fetch("/api/backtest?refresh=" + (refresh ? "true" : "false"))
      .then(function (r) { if (!r.ok) throw new Error("HTTP " + r.status); return r.json(); })
      .then(function (resp) {
        if (!resp.ok) throw new Error(resp.error || "backtest failed");
        state.backtestLoaded = true;
        renderBacktest(resp.results);
        status.className = "recheck-status ok";
        status.textContent = (resp.refreshed ? "Fresh run complete · " : "Loaded saved run · ")
          + new Date().toLocaleTimeString();
      })
      .catch(function (err) {
        status.className = "recheck-status err";
        status.textContent = "Backtest unavailable — " + err.message;
      })
      .finally(function () { if (btn) btn.disabled = false; });
  }

  function renderBacktest(d) {
    if (!d) return;
    var dec = d.decisions || {};
    var ts = d.trade_stats || {};
    var eq = d.modeled_equity || {};
    var av = d.avoidance_proof || {};
    var vd = d.verdict || {};

    // ----- generated / window -----
    var win = d.window || {};
    setText("bt-generated",
      (win.start && win.end ? win.start + " → " + win.end : "") +
      (d.generated_at ? "  ·  run " + d.generated_at.replace("T", " ").slice(0, 16) : ""));

    // ----- headline cards -----
    var wr = (ts.win_rate_pct != null) ? ts.win_rate_pct : null;
    setText("bt-winrate", wr != null ? wr.toFixed(1) + "%" : "--");
    $("bt-winrate").className = "bt-stat " + (wr != null && wr >= 60 ? "c-green" : "c-yellow");
    setText("bt-winrate-sub", (ts.wins != null ? ts.wins : "—") + " W / " + (ts.losses != null ? ts.losses : "—") + " L");

    var ret = (eq.total_return_pct != null) ? eq.total_return_pct : null;
    setText("bt-return", ret != null ? (ret >= 0 ? "+" : "") + ret.toFixed(2) + "%" : "--");
    $("bt-return").className = "bt-stat " + (ret != null && ret >= 0 ? "c-green" : "c-red");
    setText("bt-equity-sub", "$" + fmtMoney(eq.start_equity) + " → $" + fmtMoney(eq.final_equity));

    setText("bt-tradedays", dec.trade_days != null ? dec.trade_days : "--");
    setText("bt-skipdays", dec.skip_days != null ? dec.skip_days : "--");
    setText("bt-skip-sub",
      (dec.skips_hard_event != null ? dec.skips_hard_event : "—") + " event · " +
      (dec.skips_vol_gap != null ? dec.skips_vol_gap : "—") + " vol/gap");

    // ----- equity curve -----
    renderEquityChart(eq.equity_curve || [], eq.start_equity);

    // ----- avoidance -----
    setText("bt-move-trade", av.mean_abs_move_trade_pct != null ? av.mean_abs_move_trade_pct.toFixed(2) + "%" : "--");
    setText("bt-move-skip", av.mean_abs_move_skip_pct != null ? av.mean_abs_move_skip_pct.toFixed(2) + "%" : "--");
    setText("bt-big-skipped", (av.biggest_moves_skipped != null ? av.biggest_moves_skipped : "--") + " / 5");

    var bb = $("bt-biggest-body");
    bb.innerHTML = "";
    var moves = av.biggest_moves || [];
    if (!moves.length) { bb.appendChild(rowSpan(4, "No data.")); }
    moves.forEach(function (m) {
      var tr = el("tr");
      tr.appendChild(tdCls("factor-name", m.date || "—"));
      var mv = (m.daily_move_pct != null) ? m.daily_move_pct : 0;
      tr.appendChild(el("td", "num " + (mv >= 0 ? "c-green" : "c-red"), (mv >= 0 ? "+" : "") + mv.toFixed(2) + "%"));
      var decTd = el("td");
      var isSkip = (m.decision || "").toUpperCase() === "SKIP";
      decTd.appendChild(el("span", "pill " + (isSkip ? "skipped" : "traded"), m.decision || "—"));
      tr.appendChild(decTd);
      tr.appendChild(tdCls("reason-cell",
        (m.skip_reason ? m.skip_reason.replace("_", " ") : "") +
        (m.hard_events && m.hard_events.length ? " (" + m.hard_events.join(", ") + ")" : "")));
      bb.appendChild(tr);
    });

    // ----- verdict + caveats -----
    fillList("bt-verdict", vd.notes || [], false);
    fillList("bt-caveats", d.caveats || [], true);

    // ----- per-day -----
    var pb = $("bt-perday-body");
    pb.innerHTML = "";
    var perday = d.per_day || [];
    if (!perday.length) { pb.appendChild(rowSpan(6, "No data.")); }
    perday.forEach(function (p) {
      var tr = el("tr");
      tr.appendChild(tdCls("", p.date || "—"));
      tr.appendChild(el("td", "num", p.vix != null ? Number(p.vix).toFixed(1) : "—"));
      tr.appendChild(el("td", "num", p.score != null ? p.score : "—"));
      tr.appendChild(el("td", "cat-tag " + catColorClass(p.category), p.category || "—"));
      var decTd = el("td");
      var isSkip = (p.decision || "").toUpperCase() === "SKIP";
      decTd.appendChild(el("span", "pill " + (isSkip ? "skipped" : "traded"), p.decision || "—"));
      tr.appendChild(decTd);
      tr.appendChild(el("td", "num " + (p.trade_pnl != null && p.trade_pnl >= 0 ? "c-green" : ""),
        p.trade_pnl != null ? "$" + p.trade_pnl.toFixed(2) : "—"));
      pb.appendChild(tr);
    });
  }

  function renderEquityChartInto(boxId, curve, startEquity) {
    renderEquityChart(curve, startEquity, boxId);
  }

  function renderEquityChart(curve, startEquity, boxId) {
    var box = $(boxId || "bt-chart");
    box.innerHTML = "";
    if (!curve || curve.length < 2) {
      box.appendChild(el("span", "muted", "Not enough trade days to chart."));
      return;
    }
    var W = 760, H = 200, padL = 8, padR = 8, padT = 14, padB = 22;
    var vals = curve.map(function (c) { return c.equity; });
    var lo = Math.min.apply(null, vals), hi = Math.max.apply(null, vals);
    if (startEquity != null) lo = Math.min(lo, startEquity);
    var span = (hi - lo) || 1;
    var n = curve.length;
    function x(i) { return padL + (i / (n - 1)) * (W - padL - padR); }
    function y(v) { return padT + (1 - (v - lo) / span) * (H - padT - padB); }

    var ns = "http://www.w3.org/2000/svg";
    var svg = document.createElementNS(ns, "svg");
    svg.setAttribute("viewBox", "0 0 " + W + " " + H);
    svg.setAttribute("class", "bt-svg");

    // baseline (start equity)
    if (startEquity != null) {
      var base = document.createElementNS(ns, "line");
      base.setAttribute("x1", padL); base.setAttribute("x2", W - padR);
      base.setAttribute("y1", y(startEquity)); base.setAttribute("y2", y(startEquity));
      base.setAttribute("class", "bt-baseline");
      svg.appendChild(base);
    }

    var dPath = "", dArea = "";
    curve.forEach(function (c, i) {
      var px = x(i).toFixed(1), py = y(c.equity).toFixed(1);
      dPath += (i === 0 ? "M" : "L") + px + " " + py + " ";
    });
    dArea = dPath + "L" + x(n - 1).toFixed(1) + " " + (H - padB) + " L" + x(0).toFixed(1) + " " + (H - padB) + " Z";

    var area = document.createElementNS(ns, "path");
    area.setAttribute("d", dArea); area.setAttribute("class", "bt-area");
    svg.appendChild(area);

    var line = document.createElementNS(ns, "path");
    line.setAttribute("d", dPath.trim()); line.setAttribute("class", "bt-line");
    svg.appendChild(line);

    box.appendChild(svg);

    var lab = el("div", "bt-chart-labels");
    lab.appendChild(el("span", "muted", curve[0].date + "  ·  $" + fmtMoney(curve[0].equity)));
    lab.appendChild(el("span", "c-green", curve[n - 1].date + "  ·  $" + fmtMoney(curve[n - 1].equity)));
    box.appendChild(lab);
  }

  function fillList(id, items, isCaveat) {
    var ul = $(id);
    ul.innerHTML = "";
    if (!items || !items.length) { ul.appendChild(el("li", "muted", "—")); return; }
    items.forEach(function (t) { ul.appendChild(el("li", isCaveat ? "caveat-li" : null, t)); });
  }

  function fmtMoney(n) {
    if (n == null) return "—";
    return Number(n).toLocaleString(undefined, { minimumFractionDigits: 0, maximumFractionDigits: 0 });
  }

  // ----- Filter vs Trade-Everything risk panel -----
  function loadStress(refresh) {
    var status = $("bt-stress-status");
    if (status) { status.className = "recheck-status"; status.textContent = ""; }
    fetch("/api/stress?refresh=" + (refresh ? "true" : "false"))
      .then(function (r) { if (!r.ok) throw new Error("HTTP " + r.status); return r.json(); })
      .then(function (resp) {
        if (!resp.ok) throw new Error(resp.error || "stress failed");
        renderStress(resp.results);
      })
      .catch(function (err) {
        var body = $("bt-stress-body");
        if (body) { body.innerHTML = ""; body.appendChild(rowSpan(4, "Stress data unavailable — " + err.message)); }
      });
  }

  function renderStress(d) {
    var body = $("bt-stress-body");
    if (!body) return;
    body.innerHTML = "";
    var wins = (d && d.windows) || [];
    if (!wins.length) { body.appendChild(rowSpan(4, "No data.")); return; }
    wins.forEach(function (w) {
      var tr = el("tr");
      if (w.error) {
        tr.appendChild(tdCls("factor-name", w.label || w.key || "—"));
        tr.appendChild(tdCls("reason-cell", "unavailable"));
        tr.appendChild(tdCls("reason-cell", ""));
        tr.appendChild(tdCls("reason-cell", ""));
        body.appendChild(tr);
        return;
      }
      tr.appendChild(tdCls("factor-name", w.label || w.key || "—"));
      tr.appendChild(el("td", "num", (w.pct_days_skipped != null ? w.pct_days_skipped : "—") + "%"));
      tr.appendChild(el("td", "num", retDD(w.filtered_return_pct, w.filtered_max_drawdown_pct)));
      tr.appendChild(el("td", "num", retDD(w.naive_return_pct, w.naive_max_drawdown_pct)));
      body.appendChild(tr);
    });
  }

  function retDD(ret, dd) {
    var r = (ret != null) ? (ret >= 0 ? "+" : "") + ret.toFixed(1) + "%" : "—";
    var d = (dd != null) ? dd.toFixed(1) + "%" : "—";
    return r + "  /  " + d;
  }

  // ================= Paper Portfolio =================
  function setupPortfolio() {
    var btn = $("pf-advance-btn");
    if (btn) btn.addEventListener("click", function () { loadPortfolio(true); });
  }

  function loadPortfolio(advance) {
    var status = $("pf-status");
    var btn = $("pf-advance-btn");
    if (status) { status.className = "recheck-status"; status.textContent = advance ? "Processing new completed days…" : "Loading portfolio…"; }
    if (btn) btn.disabled = true;
    fetch("/api/portfolio?advance=" + (advance ? "true" : "false"))
      .then(function (r) { if (!r.ok) throw new Error("HTTP " + r.status); return r.json(); })
      .then(function (resp) {
        if (!resp.ok) throw new Error(resp.error || "portfolio failed");
        renderPortfolio(resp.summary);
        if (status) { status.className = "recheck-status ok"; status.textContent = "Updated " + new Date().toLocaleTimeString(); }
      })
      .catch(function (err) {
        if (status) { status.className = "recheck-status err"; status.textContent = "Portfolio unavailable — " + err.message; }
      })
      .finally(function () { if (btn) btn.disabled = false; });
  }

  function renderPortfolio(s) {
    if (!s) return;
    setText("pf-dates", (s.start_date || "") + " → " + (s.last_processed_date || "") + (s.modeled ? "  ·  modeled premiums" : ""));

    setText("pf-equity", "$" + fmtMoney(s.equity));
    var ret = s.return_pct;
    var rEl = $("pf-return");
    rEl.textContent = "$" + fmtMoney(s.start_equity) + "  ·  " + (ret >= 0 ? "+" : "") + (ret != null ? ret.toFixed(2) : "—") + "%";
    $("pf-equity").className = "bt-stat " + (ret != null && ret >= 0 ? "c-green" : (ret < 0 ? "c-red" : ""));

    setText("pf-dd", (s.max_drawdown_pct != null ? s.max_drawdown_pct.toFixed(2) + "%" : "--"));
    $("pf-dd").className = "bt-stat " + (s.max_drawdown_pct != null && s.max_drawdown_pct < 0 ? "c-red" : "c-green");

    setText("pf-tradeskip", (s.trade_days != null ? s.trade_days : "--") + " / " + (s.skip_days != null ? s.skip_days : "--"));
    setText("pf-winrate", "win rate " + (s.win_rate_pct != null ? s.win_rate_pct + "%" : "—"));
    setText("pf-days", s.days_processed != null ? s.days_processed : "--");

    // equity curve (reuse the chart renderer); needs >=2 points
    var box = $("pf-chart");
    if (s.equity_curve && s.equity_curve.length >= 2) {
      // renderEquityChart writes into #bt-chart by id, so render into a temp + move:
      renderEquityChartInto("pf-chart", s.equity_curve, s.start_equity);
    } else {
      box.innerHTML = "";
      box.appendChild(el("span", "muted", "No completed trading days yet — the curve starts after the next close."));
    }

    var body = $("pf-recent-body");
    body.innerHTML = "";
    var recent = s.recent || [];
    if (!recent.length) { body.appendChild(rowSpan(6, "No days processed yet.")); }
    recent.forEach(function (p) {
      var tr = el("tr");
      tr.appendChild(tdCls("", p.date || "—"));
      tr.appendChild(el("td", "num", p.vix != null ? Number(p.vix).toFixed(1) : "—"));
      tr.appendChild(el("td", "cat-tag " + catColorClass(p.category), p.category || "—"));
      var decTd = el("td");
      var isSkip = (p.decision || "").toUpperCase() === "SKIP";
      decTd.appendChild(el("span", "pill " + (isSkip ? "skipped" : "traded"), p.decision || "—"));
      tr.appendChild(decTd);
      tr.appendChild(el("td", "num " + (p.trade_pnl != null && p.trade_pnl >= 0 ? "c-green" : (p.trade_pnl != null && p.trade_pnl < 0 ? "c-red" : "")),
        p.trade_pnl != null ? (p.trade_pnl >= 0 ? "+$" : "-$") + fmtMoney(Math.abs(p.trade_pnl)) : "—"));
      tr.appendChild(el("td", "num", p.equity_after != null ? "$" + fmtMoney(p.equity_after) : "—"));
      body.appendChild(tr);
    });
  }

  // ================= Boot =================
  function init() {
    buildChecklist();
    setupTabs();
    setupRecheck();
    setupCountdown();
    setupJournal();
    setupBacktest();
    setupPortfolio();
    fetchScore(true);   // initial pull
    loadStreak();       // show streak even on screen tab boot
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
