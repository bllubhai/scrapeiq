#!/bin/bash
# start.sh — Run ScrapeIQ locally
# Usage: bash start.sh

echo ""
echo "  ┌─────────────────────────────────┐"
echo "  │  ScrapeIQ — Starting up...      │"
echo "  └─────────────────────────────────┘"
echo ""

# Check Python
if ! command -v python3 &> /dev/null; then
    echo "  Python3 not found. Install from python.org"
    exit 1
fi

# Install deps if needed
pip3 install -r requirements.txt -q --break-system-packages

echo "  Server starting at http://localhost:8000"
echo "  Open your browser → http://localhost:8000"
echo "  Press Ctrl+C to stop"
echo ""

# Start server
python3 -m uvicorn main:app --host 0.0.0.0 --port 8000
