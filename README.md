# Python Website Monitor

**Detect WHAT changed on any website — not just if it's up.**  
Sends an instant Telegram alert with the exact changed lines highlighted.  
As seen on [@BotTomLineOps](https://youtube.com/@BotTomLineOps).

---

## The problem

UptimeRobot tells you a site is **down**.  
This script tells you a competitor **changed their pricing** — before their customers notice.

```
Visualping:  $10/month   ← tells you what changed
UptimeRobot: $7/month    ← only tells you if it's up
This script: $0          ← does both + Telegram alert
```

---

## Quick start

```bash
pip install requests beautifulsoup4
git clone https://github.com/YOUR_USERNAME/python-website-monitor
cd python-website-monitor

# Step 1 — save baseline snapshot
python website_monitor.py https://competitor.com/pricing

# Step 2 — check for changes
python website_monitor.py https://competitor.com/pricing --check

# Step 3 — run every hour automatically
python website_monitor.py https://competitor.com/pricing --schedule 60
```

---

## Telegram alerts setup (2 minutes)

```bash
# 1. Message @BotFather on Telegram → create bot → copy token
# 2. Message @userinfobot → copy your chat ID

export TELEGRAM_TOKEN="1234567890:ABCdef..."
export TELEGRAM_CHAT_ID="987654321"

# Now every change sends you a message like this:
# 🔔 CHANGE DETECTED
# 🌐 competitor.com
# 🕐 2025-05-10 14:32 UTC
# ➕ 2 lines added  ➖ 1 line removed
# - $49/month
# + $79/month
```

---

## Demo output

```
[*] Checking: https://competitor.com/pricing
  [wait] 2.3s

============================================================
CHANGE DETECTED
https://competitor.com/pricing
2025-05-10 14:32:18 UTC
============================================================
@@ -12,7 +12,7 @@
 Professional Plan
-  $49 per month
+  $79 per month
 Includes unlimited users
============================================================

  [+] Telegram alert sent
```

---

## Usage

```
python website_monitor.py [URL] [OPTIONS]

Options:
  --batch FILE        File with one URL per line
  --check             Check for changes vs saved baseline
  --schedule MINUTES  Run continuously every N minutes
  --history           Show change history for URL
  --no-alert          Disable Telegram alerts
  --quiet             Suppress output
```

---

## Use cases

| Use case | How |
|----------|-----|
| Competitor pricing changes | `--schedule 60` on pricing pages |
| Job listing appears | `--schedule 30` on careers pages |
| Stock back in stock | `--schedule 15` on product pages |
| News article updated | `--schedule 120` on news pages |
| SaaS plan changes | `--schedule 60` on features/plans pages |

---

## Project structure

```
python-website-monitor/
├── website_monitor.py          # Main module
├── requirements.txt
├── urls.txt                    # Sample URL list
├── examples/
│   ├── monitor_competitor.py   # Competitor pricing monitor
│   └── schedule_monitor.py     # 24/7 scheduled monitor
└── docs/
    └── how_it_works.md
```

---

## How it works

1. **Fetch** — stealth headers, random delay, retry logic
2. **Clean** — strips scripts, ads, dynamic elements (no false positives)
3. **Hash** — SHA256 of cleaned text → instant change detection
4. **Diff** — `difflib.unified_diff` shows exactly what changed
5. **Alert** — Telegram message with highlighted diff
6. **Store** — SQLite history of every change ever detected

---

## Deploy 24/7 on a VPS

```bash
# DigitalOcean / Hostinger / any Linux VPS
nohup python website_monitor.py --batch urls.txt --schedule 60 &
```

---

## Related projects

- [Sovereign Lead Engine](https://github.com/YOUR_USERNAME/sovereign-lead-engine)
- [Python Stealth Scraper](https://github.com/YOUR_USERNAME/python-stealth-scraper)
- [Python Google Scraper](https://github.com/YOUR_USERNAME/python-google-scraper)

---

## License

MIT — free to use, modify, and distribute.

---

**[youtube.com/@BotTomLineOps](https://youtube.com/@BotTomLineOps)** — 1 free Python tool every week.
