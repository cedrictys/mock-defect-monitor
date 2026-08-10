#!/usr/bin/env python3
"""Post the defect report to a Slack channel via an incoming webhook.

    uv run python scripts/post_to_slack.py

Required env var:
    SLACK_WEBHOOK_URL   — Incoming webhook URL for your Slack channel

Plus the dashboard config used by the MCP server (see .env.example / README).
Pair with scripts/com.example.defect-dashboard.plist to post automatically on a
schedule.
"""
import os
import sys

import httpx

# Allow running from the repo root.
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from defect_dashboard_mcp import dashboard_client as dc  # noqa: E402

SLACK_WEBHOOK_URL = os.environ.get("SLACK_WEBHOOK_URL", "")


def post_to_slack(report: str) -> None:
    if not SLACK_WEBHOOK_URL:
        raise RuntimeError(
            "SLACK_WEBHOOK_URL is not set. Create one at "
            "https://api.slack.com/apps -> Incoming Webhooks."
        )
    with httpx.Client(timeout=15) as c:
        r = c.post(SLACK_WEBHOOK_URL, json={"text": report})
        r.raise_for_status()


def main() -> None:
    print("Fetching defect report...")
    try:
        report = dc.format_report(dc.fetch_report_data())
    except Exception as e:
        print(f"ERROR fetching report: {e}", file=sys.stderr)
        sys.exit(1)

    print(report)
    print("\nPosting to Slack...")
    try:
        post_to_slack(report)
        print("Posted successfully.")
    except Exception as e:
        print(f"ERROR posting to Slack: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
