"""
=============================================================================
PYTHON WEBSITE MONITOR
Detect WHAT changed on any website — not just if it's up.
Sends instant Telegram alert with the exact change highlighted.
=============================================================================

As seen on @BotTomLineOps YouTube channel.

The problem:
    UptimeRobot tells you if a site is DOWN.     Cost: $7/month.
    Visualping tells you WHAT changed.            Cost: $10/month.
    Competitors change prices without warning.    Cost: losing deals.
    This script detects the EXACT change.         Cost: $0.

What it does:
    - Fetches any page and stores a clean text snapshot
    - On next run, diffs the new version against the snapshot
    - Highlights EXACTLY what changed (added/removed lines)
    - Sends a Telegram message with the diff in real time
    - Runs on a schedule — every N minutes/hours
    - SQLite history — see every change over time

Usage:
    # First run — creates baseline snapshot
    python website_monitor.py https://competitor.com/pricing

    # Check for changes (run again or via scheduler)
    python website_monitor.py https://competitor.com/pricing --check

    # Monitor multiple sites from file
    python website_monitor.py --batch urls.txt --check

    # Run on schedule (every 60 minutes)
    python website_monitor.py https://competitor.com/pricing --schedule 60

GitHub:  https://github.com/YOUR_USERNAME/python-website-monitor
Channel: https://youtube.com/@BotTomLineOps
License: MIT
=============================================================================
"""

from __future__ import annotations

import argparse
import difflib
import hashlib
import logging
import os
import random
import re
import sqlite3
import time
from dataclasses import dataclass
from datetime import datetime
from typing import List, Optional, Tuple
from urllib.parse import urlparse

try:
    import requests
    from bs4 import BeautifulSoup
except ImportError as e:
    raise SystemExit(
        f"\n[ERROR] Missing dependency: {e}\n"
        "Run:  pip install requests beautifulsoup4\n"
    )

# Optional — Telegram alerts
try:
    import telegram  # pip install python-telegram-bot
    HAS_TELEGRAM = True
except ImportError:
    HAS_TELEGRAM = False

# ---------------------------------------------------------------------------
# CONFIG — edit these or set as environment variables
# ---------------------------------------------------------------------------

TELEGRAM_TOKEN   = os.getenv("TELEGRAM_TOKEN", "")    # BotFather token
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "")  # your chat ID
DB_NAME          = os.getenv("MONITOR_DB", "monitor.db")
REQUEST_TIMEOUT  = 15
DELAY_MIN        = 1.5
DELAY_MAX        = 3.5
RETRIES          = 3
MAX_DIFF_LINES   = 20   # max lines to include in Telegram message

USER_AGENTS: List[str] = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_5) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/17.4 Safari/605.1.15",
    "Mozilla/5.0 (X11; Linux x86_64; rv:128.0) Gecko/20100101 Firefox/128.0",
]

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# DATA MODEL
# ---------------------------------------------------------------------------

@dataclass
class ChangeResult:
    """Result of a single monitoring check."""
    url:        str
    changed:    bool
    old_hash:   str
    new_hash:   str
    diff_lines: List[str]
    checked_at: str
    error:      Optional[str] = None

    def summary(self) -> str:
        if self.error:
            return f"ERROR: {self.error}"
        if not self.changed:
            return "No change detected"
        added   = sum(1 for l in self.diff_lines if l.startswith("+"))
        removed = sum(1 for l in self.diff_lines if l.startswith("-"))
        return f"CHANGED — {added} lines added, {removed} lines removed"


# ---------------------------------------------------------------------------
# DATABASE
# ---------------------------------------------------------------------------

class MonitorDB:
    """SQLite store for page snapshots and change history."""

    _CREATE = """
        CREATE TABLE IF NOT EXISTS snapshots (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            url        TEXT    NOT NULL,
            hash       TEXT    NOT NULL,
            content    TEXT    NOT NULL,
            created_at TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
        );
        CREATE TABLE IF NOT EXISTS changes (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            url        TEXT    NOT NULL,
            old_hash   TEXT    NOT NULL,
            new_hash   TEXT    NOT NULL,
            diff       TEXT    NOT NULL,
            detected_at TEXT   NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
        );
        CREATE INDEX IF NOT EXISTS idx_snap_url ON snapshots(url);
        CREATE INDEX IF NOT EXISTS idx_chg_url  ON changes(url);
    """

    def __init__(self, db_name: str = DB_NAME) -> None:
        self.conn = sqlite3.connect(db_name, check_same_thread=False)
        self.conn.executescript(self._CREATE)
        self.conn.commit()

    def get_latest(self, url: str) -> Optional[Tuple[str, str]]:
        """Return (hash, content) of the latest snapshot for url."""
        row = self.conn.execute(
            "SELECT hash, content FROM snapshots WHERE url=? "
            "ORDER BY id DESC LIMIT 1",
            (url,)
        ).fetchone()
        return (row[0], row[1]) if row else None

    def save_snapshot(self, url: str, content_hash: str, content: str) -> None:
        """Save a new snapshot."""
        self.conn.execute(
            "INSERT INTO snapshots (url, hash, content) VALUES (?,?,?)",
            (url, content_hash, content)
        )
        self.conn.commit()

    def save_change(self, url: str, old_hash: str,
                    new_hash: str, diff: str) -> None:
        """Record a detected change."""
        self.conn.execute(
            "INSERT INTO changes (url, old_hash, new_hash, diff) VALUES (?,?,?,?)",
            (url, old_hash, new_hash, diff)
        )
        self.conn.commit()

    def change_history(self, url: str, limit: int = 10) -> List[dict]:
        """Return recent change history for a URL."""
        rows = self.conn.execute(
            "SELECT detected_at, diff FROM changes WHERE url=? "
            "ORDER BY id DESC LIMIT ?",
            (url, limit)
        ).fetchall()
        return [{"detected_at": r[0], "diff": r[1]} for r in rows]

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> "MonitorDB":
        return self

    def __exit__(self, *_) -> None:
        self.close()


# ---------------------------------------------------------------------------
# HTTP LAYER
# ---------------------------------------------------------------------------

def _stealth_headers() -> dict:
    return {
        "User-Agent":                random.choice(USER_AGENTS),
        "Accept":                    "text/html,application/xhtml+xml,*/*;q=0.8",
        "Accept-Language":           "en-US,en;q=0.9",
        "Accept-Encoding":           "gzip, deflate, br",
        "Referer":                   "https://www.google.com/",
        "DNT":                       "1",
        "Connection":                "keep-alive",
        "Upgrade-Insecure-Requests": "1",
    }


def _fetch(url: str) -> Optional[str]:
    """Fetch page with stealth headers and retry."""
    for attempt in range(1, RETRIES + 1):
        time.sleep(random.uniform(DELAY_MIN, DELAY_MAX))
        try:
            resp = requests.get(
                url,
                headers=_stealth_headers(),
                timeout=REQUEST_TIMEOUT,
                allow_redirects=True,
            )
            if resp.status_code == 200:
                return resp.text
            if resp.status_code in (403, 404, 410):
                logger.debug("Permanent skip %s (%d)", url, resp.status_code)
                return None
            if resp.status_code == 429:
                time.sleep(15.0 * attempt)
                continue
        except requests.exceptions.RequestException as exc:
            logger.warning("Fetch attempt %d failed: %s", attempt, exc)
    return None


# ---------------------------------------------------------------------------
# TEXT EXTRACTION & HASHING
# ---------------------------------------------------------------------------

def _clean_text(html: str) -> str:
    """
    Extract stable, comparable text from HTML.

    Strips scripts, styles, ads, and dynamic elements that change
    on every load (timestamps, session tokens, ad IDs) to avoid
    false positives on irrelevant changes.
    """
    soup = BeautifulSoup(html, "html.parser")

    # Remove noise elements
    for tag in soup(["script", "style", "noscript", "header",
                      "footer", "nav", "aside", "iframe"]):
        tag.decompose()

    # Remove elements with dynamic IDs / tracking attributes
    for tag in soup.find_all(attrs={"data-ad": True}):
        tag.decompose()

    text = soup.get_text(separator="\n", strip=True)

    # Normalise whitespace
    lines = [line.strip() for line in text.splitlines()]
    lines = [l for l in lines if len(l) > 2]  # drop near-empty lines

    return "\n".join(lines)


def _hash_content(text: str) -> str:
    """SHA256 hash of normalised page text."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# DIFF ENGINE
# ---------------------------------------------------------------------------

def _compute_diff(old: str, new: str) -> List[str]:
    """
    Compute a human-readable unified diff between two text versions.

    Returns only the changed lines (+ added, - removed).
    Context lines (no prefix) are excluded for brevity.
    """
    old_lines = old.splitlines(keepends=True)
    new_lines = new.splitlines(keepends=True)

    diff = list(difflib.unified_diff(
        old_lines, new_lines,
        fromfile="before",
        tofile="after",
        lineterm="",
        n=2,  # 2 lines of context
    ))

    # Filter to only meaningful change lines
    result = []
    for line in diff:
        if line.startswith(("---", "+++", "@@")):
            result.append(line)
        elif line.startswith(("+", "-")):
            result.append(line.rstrip())

    return result[:MAX_DIFF_LINES * 3]  # cap output


def _format_diff_for_display(diff_lines: List[str], url: str) -> str:
    """Format diff for terminal display with colors (ANSI)."""
    RESET  = "\033[0m"
    GREEN  = "\033[32m"
    RED    = "\033[31m"
    CYAN   = "\033[36m"
    YELLOW = "\033[33m"

    lines = [
        f"{YELLOW}{'='*60}{RESET}",
        f"{YELLOW}CHANGE DETECTED{RESET}",
        f"{CYAN}{url}{RESET}",
        f"{CYAN}{datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S UTC')}{RESET}",
        f"{YELLOW}{'='*60}{RESET}",
    ]
    for line in diff_lines:
        if line.startswith("+"):
            lines.append(f"{GREEN}{line}{RESET}")
        elif line.startswith("-"):
            lines.append(f"{RED}{line}{RESET}")
        elif line.startswith("@@"):
            lines.append(f"{CYAN}{line}{RESET}")
        else:
            lines.append(line)
    return "\n".join(lines)


def _format_diff_for_telegram(diff_lines: List[str], url: str) -> str:
    """Format diff for Telegram message (no ANSI, Markdown friendly)."""
    domain  = urlparse(url).netloc.replace("www.", "")
    ts      = datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")
    added   = sum(1 for l in diff_lines if l.startswith("+"))
    removed = sum(1 for l in diff_lines if l.startswith("-"))

    lines = [
        f"🔔 *CHANGE DETECTED*",
        f"🌐 `{domain}`",
        f"🕐 {ts}",
        f"➕ {added} lines added  ➖ {removed} lines removed",
        "",
        "```diff",
    ]

    shown = 0
    for line in diff_lines:
        if line.startswith(("@@", "---", "+++")):
            continue
        lines.append(line[:120])  # cap line length
        shown += 1
        if shown >= MAX_DIFF_LINES:
            lines.append(f"... ({len(diff_lines) - shown} more lines)")
            break

    lines += ["```", "", f"[View page]({url})"]
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# TELEGRAM ALERT
# ---------------------------------------------------------------------------

def send_telegram_alert(message: str, verbose: bool = True) -> bool:
    """
    Send a Telegram message via Bot API.

    Requires:
        TELEGRAM_TOKEN   — from BotFather
        TELEGRAM_CHAT_ID — your personal chat ID or group ID

    Returns:
        True if sent successfully, False otherwise.
    """
    if not TELEGRAM_TOKEN or not TELEGRAM_CHAT_ID:
        if verbose:
            print("  [!] Telegram not configured — set TELEGRAM_TOKEN and TELEGRAM_CHAT_ID")
        return False

    try:
        url  = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
        resp = requests.post(url, json={
            "chat_id":    TELEGRAM_CHAT_ID,
            "text":       message,
            "parse_mode": "Markdown",
            "disable_web_page_preview": True,
        }, timeout=10)
        if resp.status_code == 200:
            if verbose:
                print("  [+] Telegram alert sent")
            return True
        else:
            logger.warning("Telegram API error: %s", resp.text)
    except Exception as exc:
        logger.warning("Telegram send failed: %s", exc)
    return False


# ---------------------------------------------------------------------------
# CORE MONITOR
# ---------------------------------------------------------------------------

def check_url(
    url:     str,
    db:      MonitorDB,
    verbose: bool = True,
    alert:   bool = True,
) -> ChangeResult:
    """
    Check a single URL for changes.

    - First run: saves baseline snapshot, reports no change.
    - Subsequent runs: compares to baseline, reports diff if changed.

    Args:
        url:     URL to monitor.
        db:      MonitorDB instance.
        verbose: Print progress.
        alert:   Send Telegram alert on change.

    Returns:
        ChangeResult with change status and diff.
    """
    now = datetime.utcnow().isoformat() + "Z"

    if verbose:
        print(f"\n[*] Checking: {url}")

    html = _fetch(url)
    if not html:
        return ChangeResult(
            url=url, changed=False,
            old_hash="", new_hash="",
            diff_lines=[], checked_at=now,
            error="Failed to fetch page",
        )

    new_text = _clean_text(html)
    new_hash = _hash_content(new_text)

    latest = db.get_latest(url)

    if latest is None:
        # First run — save baseline
        db.save_snapshot(url, new_hash, new_text)
        if verbose:
            print(f"  [+] Baseline saved ({len(new_text):,} chars)")
        return ChangeResult(
            url=url, changed=False,
            old_hash=new_hash, new_hash=new_hash,
            diff_lines=[], checked_at=now,
        )

    old_hash, old_text = latest

    if old_hash == new_hash:
        if verbose:
            print("  [=] No change detected")
        return ChangeResult(
            url=url, changed=False,
            old_hash=old_hash, new_hash=new_hash,
            diff_lines=[], checked_at=now,
        )

    # Change detected
    diff_lines = _compute_diff(old_text, new_text)

    if verbose:
        print(_format_diff_for_display(diff_lines, url))

    # Save new snapshot and record change
    db.save_snapshot(url, new_hash, new_text)
    db.save_change(url, old_hash, new_hash, "\n".join(diff_lines))

    # Send Telegram alert
    if alert and (TELEGRAM_TOKEN and TELEGRAM_CHAT_ID):
        msg = _format_diff_for_telegram(diff_lines, url)
        send_telegram_alert(msg, verbose=verbose)
    elif verbose and not (TELEGRAM_TOKEN and TELEGRAM_CHAT_ID):
        print("  [!] Set TELEGRAM_TOKEN + TELEGRAM_CHAT_ID to enable alerts")

    return ChangeResult(
        url=url, changed=True,
        old_hash=old_hash, new_hash=new_hash,
        diff_lines=diff_lines, checked_at=now,
    )


def monitor_loop(
    urls:     List[str],
    db:       MonitorDB,
    interval: int   = 60,
    verbose:  bool  = True,
) -> None:
    """
    Run continuous monitoring loop.

    Args:
        urls:     List of URLs to monitor.
        db:       MonitorDB instance.
        interval: Minutes between checks.
        verbose:  Print progress.
    """
    print(f"\n[*] Monitoring {len(urls)} URL(s) every {interval} minute(s)")
    print(f"[*] Press Ctrl+C to stop\n")

    run = 0
    while True:
        run += 1
        print(f"\n{'='*52}")
        print(f"  Run #{run} — {datetime.utcnow().strftime('%Y-%m-%d %H:%M UTC')}")
        print(f"{'='*52}")

        changed_count = 0
        for url in urls:
            result = check_url(url, db, verbose=verbose)
            if result.changed:
                changed_count += 1

        print(f"\n[*] Run #{run} complete — {changed_count}/{len(urls)} changed")
        print(f"[*] Next check in {interval} minute(s)...")

        time.sleep(interval * 60)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Python Website Monitor — detect WHAT changed, not just if site is up",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
setup (Telegram alerts):
  export TELEGRAM_TOKEN="your_bot_token"      # from BotFather
  export TELEGRAM_CHAT_ID="your_chat_id"      # from @userinfobot

examples:
  # Save baseline (first run)
  python website_monitor.py https://competitor.com/pricing

  # Check for changes
  python website_monitor.py https://competitor.com/pricing --check

  # Monitor multiple sites from file
  python website_monitor.py --batch urls.txt --check

  # Run continuously every 60 minutes
  python website_monitor.py https://competitor.com/pricing --schedule 60

  # View change history
  python website_monitor.py https://competitor.com/pricing --history
        """,
    )
    parser.add_argument("url",        nargs="?", help="URL to monitor")
    parser.add_argument("--batch",              help="File with one URL per line")
    parser.add_argument("--check",    action="store_true",
                        help="Check for changes (default: save baseline)")
    parser.add_argument("--schedule", type=int, metavar="MINUTES",
                        help="Run continuously every N minutes")
    parser.add_argument("--history",  action="store_true",
                        help="Show change history for URL")
    parser.add_argument("--no-alert", action="store_true",
                        help="Disable Telegram alerts")
    parser.add_argument("--quiet",    action="store_true")
    parser.add_argument("--log-level", default="WARNING",
                        choices=["DEBUG", "INFO", "WARNING", "ERROR"])
    return parser


def main() -> None:
    parser = _build_parser()
    args   = parser.parse_args()
    verbose = not args.quiet

    logging.basicConfig(
        level=getattr(logging, args.log_level),
        format="%(levelname)s %(message)s",
    )

    # Determine URLs
    urls: List[str] = []
    if args.batch:
        try:
            with open(args.batch, encoding="utf-8") as fh:
                urls = [l.strip() for l in fh
                        if l.strip() and not l.startswith("#")]
        except FileNotFoundError:
            raise SystemExit(f"[ERROR] File not found: {args.batch}")
    elif args.url:
        urls = [args.url]
    else:
        parser.print_help()
        return

    with MonitorDB() as db:

        # History mode
        if args.history:
            url = urls[0]
            history = db.change_history(url)
            if not history:
                print(f"No changes recorded for {url}")
            else:
                print(f"\nChange history for {url}:")
                for entry in history:
                    print(f"\n  {entry['detected_at']}")
                    for line in entry["diff"].splitlines()[:10]:
                        print(f"    {line}")
            return

        # Schedule mode
        if args.schedule:
            # Save baselines first
            for url in urls:
                if not db.get_latest(url):
                    check_url(url, db, verbose=verbose, alert=False)
            monitor_loop(urls, db, interval=args.schedule, verbose=verbose)
            return

        # Single check or baseline
        changed = 0
        for url in urls:
            result = check_url(
                url, db,
                verbose=verbose,
                alert=not args.no_alert,
            )
            if verbose and not result.error:
                print(f"  [{url}] {result.summary()}")
            if result.changed:
                changed += 1

        # Summary
        if len(urls) > 1:
            print(f"\n{'='*52}")
            print(f"  URLs checked : {len(urls)}")
            print(f"  Changed      : {changed}")
            print(f"  Cost         : $0.00")
            print(f"{'='*52}\n")


if __name__ == "__main__":
    main()
