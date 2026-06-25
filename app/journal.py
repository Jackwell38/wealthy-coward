# journal.py — Read/write journal.json (trade/skip log).
#
# Stores a flat JSON list of entries:
#   {date, decision ("traded"|"skipped"), category, pop, note, created_at}
#
# Also computes the consecutive no-trade-day streak (the discipline counter).

import json
import os
from datetime import datetime

_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
JOURNAL_PATH = os.path.join(_THIS_DIR, "journal.json")


def _ensure_file():
    """Create journal.json as an empty list if it doesn't exist."""
    if not os.path.exists(JOURNAL_PATH):
        try:
            with open(JOURNAL_PATH, "w") as f:
                json.dump([], f)
        except Exception:
            pass


def load_entries():
    """Return the list of journal entries (newest-first as stored). Robust to a
    missing or corrupt file — returns [] rather than raising."""
    _ensure_file()
    try:
        with open(JOURNAL_PATH, "r") as f:
            data = json.load(f)
        if isinstance(data, list):
            return data
        return []
    except Exception:
        return []


def _save_entries(entries):
    with open(JOURNAL_PATH, "w") as f:
        json.dump(entries, f, indent=2)


def add_entry(entry):
    """Append a journal entry. Returns the normalized entry that was stored.

    Expected keys: date, decision, category, pop, note.
    Missing keys are defaulted; decision is normalized to traded/skipped.
    """
    entry = entry or {}

    decision = str(entry.get("decision", "")).strip().lower()
    if decision not in ("traded", "skipped"):
        # Default to "skipped" — the safe, survivability-first assumption.
        decision = "skipped"

    date = entry.get("date")
    if not date:
        date = datetime.now().strftime("%Y-%m-%d")

    pop = entry.get("pop")
    try:
        pop = int(pop) if pop is not None and pop != "" else None
    except (TypeError, ValueError):
        pop = None

    normalized = {
        "date": str(date),
        "decision": decision,
        "category": entry.get("category"),
        "pop": pop,
        "note": entry.get("note", ""),
        "created_at": datetime.now().isoformat(timespec="seconds"),
    }

    entries = load_entries()
    # Store newest-first so the UI list and streak walk are intuitive.
    entries.insert(0, normalized)
    _save_entries(entries)
    return normalized


def _entry_sort_key(e):
    """Sort key: prefer created_at, fall back to date."""
    return (e.get("created_at") or "", e.get("date") or "")


def get_streak():
    """Compute the current consecutive no-trade-day streak.

    Walks entries newest-first. Counts leading "skipped" entries until a
    "traded" entry breaks the streak.

    Returns: {"streak": int, "total_entries": int}
    """
    entries = load_entries()
    if not entries:
        return {"streak": 0, "total_entries": 0}

    # Ensure newest-first ordering regardless of how the file was written.
    ordered = sorted(entries, key=_entry_sort_key, reverse=True)

    streak = 0
    for e in ordered:
        decision = str(e.get("decision", "")).strip().lower()
        if decision == "skipped":
            streak += 1
        else:
            break

    return {"streak": streak, "total_entries": len(entries)}


if __name__ == "__main__":
    print("Entries:", load_entries())
    print("Streak:", get_streak())
