#!/bin/bash
#
# The Wealthy Coward — one-click launcher for Mac.
# Just double-click this file. First run takes a minute to set up; after that it's fast.
#

# Always work from the folder this file lives in (even when double-clicked).
cd "$(dirname "$0")" || exit 1

PORT=5001
URL="http://127.0.0.1:${PORT}"

clear
echo "============================================"
echo "   THE WEALTHY COWARD"
echo "   Starting up..."
echo "============================================"
echo ""

# 1. Make sure Python 3 is installed.
if ! command -v python3 >/dev/null 2>&1; then
  echo "Python 3 is not installed on this Mac."
  echo ""
  echo "Install it free from: https://www.python.org/downloads/"
  echo "Then double-click this file again."
  echo ""
  read -n 1 -s -r -p "Press any key to close..."
  exit 1
fi

# 2. Create the private environment the first time only.
if [ ! -d "venv" ]; then
  echo "First-time setup (about a minute)..."
  python3 -m venv venv || { echo "Setup failed."; read -n 1 -s -r; exit 1; }
  ./venv/bin/pip install --quiet --upgrade pip
  ./venv/bin/pip install --quiet -r app/requirements.txt || { echo "Install failed."; read -n 1 -s -r; exit 1; }
  echo "Setup done."
  echo ""
fi

# 3. Open the dashboard in the browser a moment after the server starts.
( sleep 3; open "$URL" ) &

echo "Opening in your browser: ${URL}"
echo ""
echo "  >> Keep THIS window open while you use the tool."
echo "  >> To stop it: close this window, or press Control + C."
echo ""
echo "============================================"
echo ""

# 4. Run the app (stays running until the window is closed).
./venv/bin/python app/app.py
