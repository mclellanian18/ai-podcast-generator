#!/bin/bash
echo ""
echo "  =========================================="
echo "   The Daily Byte - Auto-Podcast Server"
echo "  =========================================="
echo ""

# Check Python
if ! command -v python3 &> /dev/null; then
    echo "  ERROR: Python 3 is not installed."
    exit 1
fi

# Install dependencies
echo "  Checking dependencies..."
pip3 install -q feedparser requests beautifulsoup4 gTTS PyYAML flask 2>/dev/null

echo "  Starting server..."
echo "  Open your browser to: http://localhost:5000"
echo ""
echo "  Press Ctrl+C to stop."
echo ""

cd "$(dirname "$0")"
python3 server.py
