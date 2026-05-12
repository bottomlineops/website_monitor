"""
examples/schedule_monitor.py
=============================
Run the monitor on a schedule — checks every N minutes,
sends Telegram alert when anything changes.

Best run on a VPS (DigitalOcean, Hostinger) for 24/7 coverage.

Run:
    python examples/schedule_monitor.py
"""

import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from website_monitor import MonitorDB, monitor_loop

URLS = [
    "https://httpbin.org/html",
    # Add your competitor URLs here
]

INTERVAL_MINUTES = 60   # check every hour

with MonitorDB() as db:
    monitor_loop(URLS, db, interval=INTERVAL_MINUTES, verbose=True)
