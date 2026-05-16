#!/usr/bin/env python3
"""
Decay World Monitor
Checks https://decayworldsbbkk.netlify.app/ every minute and sends a Discord
webhook alert when a world has 10 minutes or less remaining before decay.
"""

import os
import re
import time
import json
import logging
from datetime import datetime, timezone

import requests

SITE_URL = "https://decayworldsbbkk.netlify.app/"
DISCORD_WEBHOOK_URL = os.environ.get("DISCORD_WEBHOOK_URL")
DISCORD_ROLE_ID = os.environ.get("DISCORD_ROLE_ID")
CHECK_INTERVAL = 60
ALERT_THRESHOLD_MINUTES = 10
ALERT_THRESHOLD_MS = ALERT_THRESHOLD_MINUTES * 60 * 1000

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger(__name__)

# Track which worlds we've already alerted for so we don't spam
alerted_worlds: set[str] = set()


def fetch_worlds() -> list[dict]:
    """Scrape the WORLDS array from the site HTML."""
    resp = requests.get(SITE_URL, timeout=15)
    resp.raise_for_status()
    html = resp.text

    match = re.search(r"const WORLDS\s*=\s*(\[.*?\]);", html, re.DOTALL)
    if not match:
        raise ValueError("Could not find WORLDS data in page HTML")

    worlds = json.loads(match.group(1))
    return worlds


def send_discord_alert(worlds_near_decay: list[dict]) -> None:
    """Send a Discord webhook message listing worlds close to decay."""
    if not DISCORD_WEBHOOK_URL:
        log.warning("DISCORD_WEBHOOK_URL not set — skipping alert")
        return

    now = datetime.now(timezone.utc)

    lines = []
    for w in worlds_near_decay:
        decay_dt = datetime.fromisoformat(w["d"].replace("Z", "+00:00"))
        diff_sec = max(0, int((decay_dt - now).total_seconds()))
        mins = diff_sec // 60
        secs = diff_sec % 60
        decay_unix = int(decay_dt.timestamp())
        lines.append(
            f"**{w['n']}**\n"
            f"🕐 <t:{decay_unix}:R> — <t:{decay_unix}:F>"
        )

    body = "\n\n".join(lines)
    role_ping = f"<@&{DISCORD_ROLE_ID}>" if DISCORD_ROLE_ID else ""

    payload = {
        "username": "Decay Tracker",
        "content": role_ping or None,
        "embeds": [
            {
                "title": "⚠️ World Decaying ⚠️",
                "description": body,
                "color": 0xFF4B4B,
                "footer": {
                    "text": "Charon Decay Tracker",
                },
                "timestamp": now.isoformat(),
            }
        ],
    }

    resp = requests.post(DISCORD_WEBHOOK_URL, json=payload, timeout=10)
    resp.raise_for_status()
    log.info("Discord alert sent for: %s", [w["n"] for w in worlds_near_decay])


def check_once() -> None:
    now_ms = time.time() * 1000
    worlds = fetch_worlds()

    newly_alerting = []
    for world in worlds:
        decay_ms = datetime.fromisoformat(world["d"].replace("Z", "+00:00")).timestamp() * 1000
        diff_ms = decay_ms - now_ms

        if 0 < diff_ms <= ALERT_THRESHOLD_MS:
            key = f"{world['n']}_{world['d']}"
            if key not in alerted_worlds:
                newly_alerting.append(world)
                alerted_worlds.add(key)
        elif diff_ms <= 0:
            # World has decayed — remove from alerted set so it can re-trigger if it ever reappears
            key = f"{world['n']}_{world['d']}"
            alerted_worlds.discard(key)

    if newly_alerting:
        send_discord_alert(newly_alerting)
    else:
        log.info("Checked %d worlds — none within %dm threshold", len(worlds), ALERT_THRESHOLD_MINUTES)


def send_test_alert() -> None:
    """Send a fake alert to verify the Discord webhook is working."""
    fake_world = {"n": "TEST", "d": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
    log.info("Sending test alert to Discord...")
    send_discord_alert([fake_world])
    log.info("Test alert sent! Check your Discord channel.")


def main() -> None:
    import sys

    if not DISCORD_WEBHOOK_URL:
        log.error("DISCORD_WEBHOOK_URL environment variable is not set. Exiting.")
        raise SystemExit(1)

    if "--test" in sys.argv:
        send_test_alert()
        return

    log.info("Decay monitor started. Checking every %ds, alerting at ≤%dm.", CHECK_INTERVAL, ALERT_THRESHOLD_MINUTES)

    while True:
        try:
            check_once()
        except Exception as exc:
            log.error("Error during check: %s", exc)
        time.sleep(CHECK_INTERVAL)


if __name__ == "__main__":
    main()
