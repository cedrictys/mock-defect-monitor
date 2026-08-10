#!/usr/bin/env python3
"""A tiny mock of the defect-tracking dashboard + bug-tracker API.

Stdlib only — no dependencies. Serves deterministic, entirely synthetic data so
the MCP server and Slack script run end-to-end with no external system.

    uv run python scripts/mock_dashboard.py      # serves on http://127.0.0.1:8765

Endpoints:
    GET  /api/v1/widget/<wid>/query/<nq>/data/incidents/   widget rows + meta.total
    GET  /api/v1/widget/<wid>/data/incidents/              (no named query)
    GET  /api/v1/board/<bid>/tabs/                         tab/widget settings
    POST /login                                            sets a session cookie
    GET  /api/v1/incidents/<id>                            401 unless logged in
"""
import json
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

HOST, PORT = "127.0.0.1", 8765

TEAM_CATS = ["AURORA", "BOREALIS"]
OTHER_CATS = ["ATLAS", "NIMBUS", "VECTOR", "HELIX", "ORION"]
AREAS = {
    "svc-ingest": "Ingest", "svc-query": "Query",
    "svc-storage": "Storage", "svc-api": "API",
}


def _mainline_rows() -> list[dict]:
    """120 synthetic mainline defects; 24 belong to the team (12 each)."""
    rows = []
    comps = list(AREAS.keys())
    for i in range(120):
        if i % 10 == 0:
            cat = "AURORA"
        elif i % 10 == 1:
            cat = "BOREALIS"
        else:
            cat = OTHER_CATS[i % len(OTHER_CATS)]
        rows.append({
            "id": 100000 + i,
            "abstract": f"Synthetic defect #{i} in {comps[i % len(comps)]}",
            "category": cat,
            "component": comps[i % len(comps)],
            "state": "OPEN",
            "assigned_to": "someone" if i % 3 else "",
        })
    return rows


def _unassigned_rows() -> list[dict]:
    """A handful of new/unassigned defects across areas."""
    data = [
        ("svc-ingest", "AURORA", "Batch ingest stalls when input file is empty"),
        ("svc-query", "BOREALIS", "Query planner picks full scan for indexed field"),
        ("svc-query", "AURORA", "Pagination cursor skips last page of results"),
        ("svc-storage", "BOREALIS", "Compaction leaves orphaned segment files"),
        ("svc-api", "AURORA", "429 returned without Retry-After header"),
    ]
    return [{
        "id": 200100 + i,
        "abstract": ab,
        "category": cat,
        "component": comp,
        "state": "UNASSIGNED",
        "assigned_to": "",
    } for i, (comp, cat, ab) in enumerate(data)]


# widget_id -> (base_total, total_when_older_than_21d, rows)
WIDGETS = {
    100: (120, 40, _mainline_rows()),   # authoritative "release health" summary
    200: (7,  5,  _mainline_rows()[:7]),  # narrower "overview" table (the wrong one)
    300: (120, 40, []),                  # threshold tile (drives mode text)
    400: (30, 12, []),                   # component-areas gauge (>=15 => defect mode)
    500: (5,  5,  _unassigned_rows()),   # all-defects list for unassigned section
}

TABS = [{
    "id": 10,
    "widgets": [{
        "id": 300,
        "settings": {
            "upper": 200, "middle": 50,
            "all_clear_description": "Normal Mode.",
            "warning_description": "Normal Mode. Merges are done by the scrum teams.",
            "critical_description": "Defect Mode. Merges gated by the defect owner.",
        },
    }],
}, {"id": 20, "widgets": []}]

INCIDENTS = {r["id"]: r for r in _mainline_rows() + _unassigned_rows()}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):  # quiet
        pass

    def _json(self, obj, status=200, headers=None):
        body = json.dumps(obj).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        if urlparse(self.path).path == "/login":
            self._json({"ok": True}, headers={"Set-Cookie": "session=ok; Path=/"})
        else:
            self._json({"error": "not found"}, status=404)

    def do_GET(self):
        parsed = urlparse(self.path)
        path, qs = parsed.path, parse_qs(parsed.query)

        m = re.match(r"^/api/v1/widget/(\d+)(?:/query/(\d+))?/data/incidents/?$", path)
        if m:
            wid = int(m.group(1))
            base_total, old_total, rows = WIDGETS.get(wid, (0, 0, []))
            total = old_total if "open_defects_older_no_days" in qs else base_total
            limit = int(qs.get("limit", ["5000"])[0])
            self._json({
                "meta": {
                    "total": total,
                    "sql_where": f"STATE IN (...) AND widget_id={wid} "
                                 f"{'AND age_days>21' if 'open_defects_older_no_days' in qs else ''}",
                },
                "rows": rows[:limit],
            })
            return

        m = re.match(r"^/api/v1/board/(\d+)/tabs/?$", path)
        if m:
            self._json(TABS)
            return

        m = re.match(r"^/api/v1/incidents/(\d+)/?$", path)
        if m:
            if "session=ok" not in self.headers.get("Cookie", ""):
                self._json({"error": "unauthenticated"}, status=401)
                return
            inc = INCIDENTS.get(int(m.group(1)))
            self._json(inc or {"error": "not found"}, status=200 if inc else 404)
            return

        if path.rstrip("/") == "/api/v1/incidents":
            if "session=ok" not in self.headers.get("Cookie", ""):
                self._json({"error": "unauthenticated"}, status=401)
                return
            self._json({"incidents": list(INCIDENTS.values())[:20]})
            return

        self._json({"error": "not found"}, status=404)


def main():
    print(f"Mock dashboard API listening on http://{HOST}:{PORT} (Ctrl-C to stop)")
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
