"""
examples/monitor_competitor.py
===============================
Real-world use case: monitor a competitor's pricing page
and get a Telegram alert the moment anything changes.

Setup:
    export TELEGRAM_TOKEN="your_bot_token"
    export TELEGRAM_CHAT_ID="your_chat_id"

Run:
    python examples/monitor_competitor.py
"""

import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from website_monitor import MonitorDB, check_url

# URLs to watch — replace with your actual targets
URLS = [
    "https://httpbin.org/html",   # safe test URL
    # "https://competitor.com/pricing",
    # "https://competitor.com/plans",
]

with MonitorDB(db_name="competitor_monitor.db") as db:
    for url in URLS:
        print(f"\nChecking: {url}")
        result = check_url(url, db, verbose=True, alert=True)
        print(f"Status: {result.summary()}")
