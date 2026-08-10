# Defect Dashboard MCP

An **[MCP](https://modelcontextprotocol.io) server** that turns a defect‑tracking
dashboard into (a) on‑demand tools an AI assistant can call in plain language, and
(b) an automated daily **Slack digest** — so a team can ask *"are we in defect mode?"*
instead of clicking through dashboard tabs every morning.

> **About this project.** This is a self‑contained, genericized sample inspired by an
> internal tool I built at work. It ships with a **mock API and synthetic data**, so it
> runs end‑to‑end with **no external services and nothing proprietary** — clone it and
> the demo works in two commands.

`Python 3.12` · `MCP SDK` · `httpx` · `asyncio` · `launchd` · `Slack webhooks`

---

## The problem

Many engineering teams gate feature merges on a **"defect mode"** threshold: when the
count of open defects climbs past a limit, merges are restricted until the team burns
the backlog down. Checking that status meant a human opening a dashboard every morning,
reading a few widgets, and eyeballing which new defects belonged to the team.

This project automates that in two ways:

- **On demand** — an MCP server exposes the dashboard as tools, so you can just ask your
  AI assistant *"generate the defect report"* and get a clean summary.
- **On a schedule** — a small script posts the same report to Slack every weekday
  morning via a `launchd` job.

## Example output

```
*Aurora + Borealis Defect Report — 08/10/2026*

*Mainline Defect Mode*
• Status: ✅ Normal Mode. Merges are done by the scrum teams.
• 120 total defects | 40 open > 3 weeks
• 24 currently assigned to Aurora + Borealis

*Component Areas Defect Mode*
• Status: 🔴 Defect Mode. (30/15)

*New / Unassigned Defects*

*Ingest*
[200100](http://127.0.0.1:8765/incident/200100) — Batch ingest stalls when input file is empty

*Query*
[200101](http://127.0.0.1:8765/incident/200101) — Query planner picks full scan for indexed field
[200102](http://127.0.0.1:8765/incident/200102) — Pagination cursor skips last page of results
...
```

*(All numbers above come from the bundled mock API — see [Quick start](#quick-start).)*

## Architecture

```mermaid
flowchart LR
    A["Claude / MCP client"] -->|stdio · MCP| B["MCP server<br/>(server.py)"]
    B --> C["dashboard_client.py<br/>metrics + report"]
    B --> D["tracker_client.py<br/>per-incident detail"]
    C -->|token auth| E[("Defect dashboard<br/>REST API")]
    D -->|session/cookie auth| E
    F["launchd<br/>(weekday 7am)"] --> G["post_to_slack.py"]
    G --> C
    G -->|incoming webhook| H["Slack"]
```

**Two integration styles, deliberately.** Real internal tools rarely talk to one clean
API, so this sample models two:

| Client | Auth | Pattern shown |
|---|---|---|
| `dashboard_client.py` | Token header | A `board → tab → widget` metrics API. Each widget returns rows + a `meta.total`; the report is assembled from several widget reads. |
| `tracker_client.py` | Session cookie | Form `POST /login` → cookie, a long‑lived reusable client, and **transparent re‑auth**: a `401` clears the session and retries once. |

The MCP server itself (`server.py`) stays thin — it registers tools and runs the
synchronous HTTP work off the event loop with `asyncio.to_thread`.

## Quick start

Requires [`uv`](https://docs.astral.sh/uv/) and Python 3.12.

```bash
git clone <your-fork-url> defect-dashboard-mcp
cd defect-dashboard-mcp
uv sync
```

**1. Start the mock dashboard API** (synthetic data, stdlib only, no deps):

```bash
uv run python scripts/mock_dashboard.py
```

**2. In another terminal, generate a report** against it:

```bash
uv run python -c "from defect_dashboard_mcp import dashboard_client as dc; print(dc.format_report(dc.fetch_report_data()))"
```

**3. (Optional) post it to Slack:**

```bash
SLACK_WEBHOOK_URL=https://hooks.slack.com/services/XXX uv run python scripts/post_to_slack.py
```

### Use it from Claude

Add the server to your MCP client config (e.g. Claude Code / Claude Desktop). With no
`DASHBOARD_*` values set it targets the local mock; point it at a real dashboard by
setting the env vars below.

```json
{
  "mcpServers": {
    "defect-dashboard": {
      "command": "uv",
      "args": ["--directory", "/path/to/defect-dashboard-mcp", "run", "defect-dashboard-mcp"],
      "env": {
        "DASHBOARD_BASE_URL": "https://your-dashboard.example.com",
        "DASHBOARD_USER": "your.username",
        "DASHBOARD_TOKEN": "your-api-token",
        "TEAM_NAMES": "Aurora,Borealis",
        "TEAM_CATEGORIES": "AURORA,BOREALIS"
      }
    }
  }
}
```

Then ask: **"Generate the defect report."**

## Tools exposed

| Tool | Description |
|---|---|
| `get_defect_report` | Full formatted report — mainline status, component‑area status, and new/unassigned defects grouped by area. |
| `get_defect_mode_status` | Quick JSON: totals, open‑>3‑weeks, team‑assigned, and defect‑mode flags. |
| `get_unassigned_defects` | New/unassigned defects grouped by area (optionally filtered to one area). |

## Configuration

Everything is env‑driven, so the same server works for any team. Defaults match the mock.

| Env var | Purpose | Default |
|---|---|---|
| `DASHBOARD_BASE_URL` | Metrics API base URL | `http://127.0.0.1:8765` |
| `DASHBOARD_USER` / `DASHBOARD_TOKEN` | Token auth | `demo.user` / `demo-token` |
| `TEAM_NAMES` | Display name(s) in the header | `Aurora,Borealis` |
| `TEAM_CATEGORIES` | Category values that belong to your team | `AURORA,BOREALIS` |
| `AREAS_SHOW` | Areas listed in the unassigned section | `Ingest,Query,Storage,API` |
| `COMPONENTS_DM_THRESHOLD` | Component‑area defect‑mode threshold | `15` |
| `DASHBOARD_WIDGET_*` / `DASHBOARD_TAB_*` | Which widget/tab each number reads from | mock IDs |
| `SLACK_WEBHOOK_URL` | Incoming webhook (Slack script only) | — |

## Project layout

```
src/defect_dashboard_mcp/
  server.py            MCP server — registers tools, runs over stdio
  dashboard_client.py  Metrics API client + report assembly/formatting
  tracker_client.py    Session-auth bug-tracker client (per-incident detail)
scripts/
  mock_dashboard.py    Stdlib mock of the whole API — synthetic data
  post_to_slack.py     Post the report to Slack via webhook
  com.example.defect-dashboard.plist   launchd schedule (weekday 7am)
```

## Case study: a metric that didn't match the dashboard

The most interesting bug in the original tool: the report's **"total defects"** number
didn't match what a human saw on the dashboard tile — it read far too low.

**How I tracked it down**

1. **Reproduced against the live API**, not the UI — called each widget endpoint
   directly and compared its `meta.total`.
2. The dashboard exposes several widgets that *look* interchangeable. The tool was
   reading a narrow **"overview" table** (in this sample, widget `200` → `7`) instead of
   the authoritative **"release health" summary** widget (widget `100` → `120`).
3. Confirmed by inspecting each response's `sql_where` clause — the overview widget
   layered on an extra, much more restrictive filter, which explained the gap.
4. **Fixed** the client to read the summary widget, and — since that widget already
   returns the full population — reused its rows for the *team‑assigned* count too,
   dropping a now‑redundant API call.
5. **Verified** the corrected numbers against the live dashboard before shipping.

The takeaway I kept: when a derived number looks wrong, **go to the source of truth
(the API), compare candidates directly, and read the actual query** — don't guess from
the rendered UI. The mock in this repo reproduces the trap on purpose (widget `100` vs
`200`) so the fix is demonstrable.

## Skills demonstrated

- Building an **MCP server** with the official SDK (tool schemas, stdio transport,
  async/sync bridging).
- Integrating **multiple REST APIs** with different auth models (token vs. session
  cookie) and resilient re‑auth.
- **Configuration‑as‑env** for a reusable, team‑agnostic tool.
- **Automation**: scheduled jobs (`launchd`) and Slack delivery.
- **Debugging discipline**: reproducing against the source of truth and verifying fixes.

## License

[MIT](LICENSE)
