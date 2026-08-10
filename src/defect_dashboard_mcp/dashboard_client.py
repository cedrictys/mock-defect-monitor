"""Client for a defect-tracking dashboard's REST API.

The dashboard exposes a ``board -> tab -> widget`` model. Each widget can be
queried for the underlying incident rows plus a ``meta.total`` count. This
module turns those raw counts into a team defect report.

Everything is configurable via environment variables so the same server works
for any team. Out of the box it points at the bundled mock API
(``scripts/mock_dashboard.py``) so the project runs with no external system.
"""
import os
import ssl
from datetime import datetime, timezone

import httpx


def _csv(env_key: str, default: str) -> list[str]:
    """Read a comma-separated env var into a list, stripping whitespace."""
    return [v.strip() for v in os.environ.get(env_key, default).split(",") if v.strip()]


# ── Connection ────────────────────────────────────────────────────────────────
DASHBOARD_BASE = os.environ.get("DASHBOARD_BASE_URL", "http://127.0.0.1:8765")
DASHBOARD_TOKEN = os.environ.get("DASHBOARD_TOKEN", "demo-token")
DASHBOARD_USER = os.environ.get("DASHBOARD_USER", "demo.user")

# ── Board / tab / widget IDs ────────────────────────────────────────────────
# These identify which dashboard widget each number is read from. The defaults
# match the bundled mock API.
BOARD_ID          = int(os.environ.get("DASHBOARD_BOARD_ID",          "1"))
TAB_MAINLINE      = int(os.environ.get("DASHBOARD_TAB_MAINLINE",      "10"))
TAB_COMPONENTS    = int(os.environ.get("DASHBOARD_TAB_COMPONENTS",    "20"))

# The "release health" summary widget is the authoritative headline count — the
# same number a human sees on the dashboard tile. (An earlier version of this
# tool read a narrower "overview" table by mistake; see the case study in the
# README for how that was diagnosed and fixed.)
WIDGET_SUMMARY    = int(os.environ.get("DASHBOARD_WIDGET_SUMMARY",    "100"))
WIDGET_MODE       = int(os.environ.get("DASHBOARD_WIDGET_MODE",       "300"))
WIDGET_COMPONENTS = int(os.environ.get("DASHBOARD_WIDGET_COMPONENTS", "400"))
WIDGET_UNASSIGNED = int(os.environ.get("DASHBOARD_WIDGET_UNASSIGNED", "500"))
NQUERY_SUMMARY    = int(os.environ.get("DASHBOARD_NQUERY_SUMMARY",    "0"))
NQUERY_COMPONENTS = int(os.environ.get("DASHBOARD_NQUERY_COMPONENTS", "1"))

# ── Team identity ─────────────────────────────────────────────────────────────
TEAM_NAMES      = _csv("TEAM_NAMES", "Aurora,Borealis")
TEAM_CATEGORIES = set(_csv("TEAM_CATEGORIES", "AURORA,BOREALIS"))
TEAM_MANAGERS   = set(_csv("TEAM_MANAGER", "amanager"))

# ── Component-area config ─────────────────────────────────────────────────────
COMPONENTS_THRESHOLD = int(os.environ.get("COMPONENTS_DM_THRESHOLD", "15"))
AREAS_SHOW = _csv("AREAS_SHOW", "Ingest,Query,Storage,API")

# States considered "unresolved".
STATES = "UNASSIGNED,OPEN,WAITING,WORKING,REOPEN,FAILED,BUILD"

# Component -> area grouping used by the New/Unassigned section.
COMP_TO_AREA: dict[str, str] = {
    "svc-ingest":   "Ingest",
    "svc-parser":   "Ingest",
    "svc-query":    "Query",
    "svc-index":    "Query",
    "svc-storage":  "Storage",
    "svc-compact":  "Storage",
    "svc-api":      "API",
    "svc-web":      "Web",
}
AREA_ORDER = ["Ingest", "Query", "Storage", "API", "Web", "Other"]


# ── HTTP helpers ──────────────────────────────────────────────────────────────

def _ssl_context() -> ssl.SSLContext:
    return ssl.create_default_context()


def _headers() -> dict:
    return {
        "Authorization": f"Token {DASHBOARD_USER}:{DASHBOARD_TOKEN}",
        "Accept": "application/json",
    }


def _client() -> httpx.Client:
    verify = _ssl_context() if DASHBOARD_BASE.startswith("https") else False
    return httpx.Client(verify=verify, timeout=60.0, follow_redirects=True)


def _widget_incidents(client: httpx.Client, widget_id: int, nquery: int | None,
                      tab_id: int, extra: dict | None = None) -> dict:
    """Fetch a widget's incident data. Returns the raw JSON (``meta`` + ``rows``)."""
    base = f"{DASHBOARD_BASE}/api/v1/widget/{widget_id}"
    path = f"/query/{nquery}/data/incidents/" if nquery is not None else "/data/incidents/"
    params = {"state": STATES, "tabId": tab_id, "limit": 5000}
    if extra:
        params.update(extra)
    r = client.get(f"{base}{path}", headers=_headers(), params=params)
    r.raise_for_status()
    return r.json()


# ── Report data fetcher ───────────────────────────────────────────────────────

def fetch_report_data() -> dict:
    """Fetch everything the report needs. Returns a structured dict."""
    with _client() as c:
        # 1. Mainline total — the authoritative "release health" summary widget.
        #    Full rows are reused for the team-assigned count in step 3.
        d_main = _widget_incidents(c, WIDGET_SUMMARY, NQUERY_SUMMARY, TAB_MAINLINE)
        mainline_total = d_main["meta"]["total"]
        mainline_rows = d_main["rows"]

        # 2. Open > 3 weeks — same widget, filtered to items open longer than 21 days.
        d_gt3w = _widget_incidents(c, WIDGET_SUMMARY, NQUERY_SUMMARY, TAB_MAINLINE,
                                   extra={"open_defects_older_no_days": 21, "limit": 1})
        gt3w_count = d_gt3w["meta"]["total"]

        # 3. Team assigned — team-category rows within the full mainline population.
        team_count = sum(1 for r in mainline_rows
                         if r.get("category") in TEAM_CATEGORIES)

        # 4. Mainline mode text — read the threshold tile's live count + settings.
        tabs = c.get(f"{DASHBOARD_BASE}/api/v1/board/{BOARD_ID}/tabs/",
                     headers=_headers())
        tabs.raise_for_status()
        tab = next(t for t in tabs.json() if t["id"] == TAB_MAINLINE)
        widget = next(w for w in tab["widgets"] if w["id"] == WIDGET_MODE)
        settings = widget.get("settings", {})

        d_mode = _widget_incidents(c, WIDGET_MODE, None, TAB_MAINLINE, extra={"limit": 1})
        mode_count = d_mode["meta"]["total"]

        upper = settings.get("upper", 200)
        middle = settings.get("middle", 50)
        if mode_count >= upper:
            mainline_mode = settings.get("critical_description", "Defect Mode.")
        elif mode_count >= middle:
            mainline_mode = settings.get("warning_description", "Normal Mode.")
        else:
            mainline_mode = settings.get("all_clear_description", "Normal Mode.")

        # 5. Component-area total (a separate "are we in defect mode?" gauge).
        d_comp = _widget_incidents(c, WIDGET_COMPONENTS, NQUERY_COMPONENTS,
                                   TAB_COMPONENTS, extra={"limit": 1})
        components_total = d_comp["meta"]["total"]
        components_mode = ("Defect Mode." if components_total >= COMPONENTS_THRESHOLD
                           else "Normal Mode.")

        # 6. New / Unassigned defects, grouped by area.
        d_un = _widget_incidents(c, WIDGET_UNASSIGNED, NQUERY_COMPONENTS, TAB_COMPONENTS)
        buckets: dict[str, list[dict]] = {a: [] for a in AREA_ORDER}
        for row in d_un["rows"]:
            state = row.get("state", "")
            cat = row.get("category") or ""
            comp = row.get("component") or ""
            assigned = row.get("assigned_to") or ""
            take = (state == "UNASSIGNED" and (cat in TEAM_CATEGORIES or comp in COMP_TO_AREA)) \
                or (state == "OPEN" and assigned in TEAM_MANAGERS)
            if take:
                buckets[COMP_TO_AREA.get(comp, "Other")].append(row)

        return {
            "date":                 datetime.now(timezone.utc).strftime("%m/%d/%Y"),
            "team_label":           " + ".join(TEAM_NAMES),
            "mainline_total":       mainline_total,
            "mainline_gt3w":        gt3w_count,
            "mainline_team_count":  team_count,
            "mainline_mode":        mainline_mode,
            "components_total":     components_total,
            "components_threshold": COMPONENTS_THRESHOLD,
            "components_mode":      components_mode,
            "buckets":              buckets,
        }


def incident_url(inc_id: int | str) -> str:
    return f"{DASHBOARD_BASE}/incident/{inc_id}"


# ── Report formatting ─────────────────────────────────────────────────────────

def format_report(data: dict) -> str:
    is_dm = "DEFECT MODE" in data["mainline_mode"].upper()
    status_icon = "🔴" if is_dm else "✅"

    lines = [
        f"*{data['team_label']} Defect Report — {data['date']}*",
        "",
        "*Mainline Defect Mode*",
        f"• Status: {status_icon} {data['mainline_mode']}",
        f"• {data['mainline_total']} total defects | {data['mainline_gt3w']} open > 3 weeks",
        f"• {data['mainline_team_count']} currently assigned to {data['team_label']}",
        "",
        "*Component Areas Defect Mode*",
        f"• Status: {'🔴 ' if 'DEFECT' in data['components_mode'].upper() else '✅ '}"
        f"{data['components_mode']} ({data['components_total']}/{data['components_threshold']})",
        "",
        "*New / Unassigned Defects*",
    ]
    for area in AREAS_SHOW:
        lines.append("")
        lines.append(f"*{area}*")
        for row in data["buckets"].get(area, []):
            inc = row.get("id")
            lines.append(f"[{inc}]({incident_url(inc)}) — {row.get('abstract', '')}")
    return "\n".join(lines)
