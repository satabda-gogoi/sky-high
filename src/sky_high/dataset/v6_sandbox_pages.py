"""Offline synthetic HTML5 pages and clean workspace fixtures for Sky High v6 dataset collection."""

from __future__ import annotations

from pathlib import Path

_COMMON_SCRIPT = """
<script>
document.querySelectorAll('[data-status]').forEach((el) => {
  el.addEventListener('click', (e) => {
    if (el.tagName === 'A') e.preventDefault();
    const out = document.getElementById('status-banner');
    if (out) out.textContent = 'Selected: ' + el.textContent.trim();
  });
});
</script>
"""

_PAGES: dict[str, str] = {
    "01_saas_dashboard_light.html": f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<title>SkyHigh Workspace Dashboard</title>
<style>
  body {{ margin: 0; font-family: Segoe UI, sans-serif; background: #f8fafc; color: #0f172a; }}
  .layout {{ display: grid; grid-template-columns: 210px 1fr; min-height: 100vh; }}
  aside {{ background: #ffffff; border-right: 1px solid #e2e8f0; padding: 16px; display: flex; flex-direction: column; gap: 10px; }}
  aside a {{ color: #1e293b; text-decoration: none; padding: 8px 10px; border-radius: 6px; font-weight: 500; }}
  aside a.active, aside a:hover {{ background: #e0f2fe; color: #0369a1; }}
  main {{ padding: 18px 22px; }}
  .topbar {{ display: flex; gap: 10px; align-items: center; margin-bottom: 16px; }}
  input[type="search"] {{ flex: 1; padding: 8px 12px; border: 1px solid #cbd5e1; border-radius: 6px; }}
  button {{ padding: 8px 14px; border: 1px solid #cbd5e1; border-radius: 6px; background: #fff; cursor: pointer; font-weight: 600; }}
  button.primary {{ background: #2563eb; border-color: #2563eb; color: #fff; }}
  .filters {{ display: flex; gap: 16px; margin-bottom: 16px; align-items: center; }}
  .cards {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 12px; margin-bottom: 16px; }}
  .card {{ background: #fff; border: 1px solid #e2e8f0; border-radius: 8px; padding: 12px; }}
  table {{ width: 100%; border-collapse: collapse; background: #fff; border: 1px solid #e2e8f0; }}
  th, td {{ text-align: left; padding: 10px 12px; border-bottom: 1px solid #e2e8f0; }}
  a.action {{ color: #2563eb; font-weight: 600; text-decoration: none; }}
</style>
</head>
<body>
<div class="layout">
  <aside>
    <a href="#overview" class="active" data-status>Project Overview</a>
    <a href="#pipelines" data-status>Build Pipelines</a>
    <a href="#datasets" data-status>Dataset Registry</a>
    <a href="#metrics" data-status>Latency Metrics</a>
    <a href="#team" data-status>Team Access</a>
  </aside>
  <main>
    <div class="topbar">
      <input type="search" aria-label="Search workspace items" placeholder="Search builds, datasets, or logs..." />
      <button type="button" data-status>Refresh Data</button>
      <button type="button" class="primary" data-status>New Deployment</button>
    </div>
    <div class="filters">
      <label><input type="checkbox" checked /> Active Workers</label>
      <label><input type="checkbox" /> Include Archived</label>
      <label><input type="checkbox" /> High Priority Only</label>
      <select aria-label="Environment filter">
        <option>Production Cluster</option>
        <option>Staging Cluster</option>
        <option>Local Sandbox</option>
      </select>
    </div>
    <div class="cards">
      <div class="card"><div>Throughput</div><button type="button" data-status>Inspect Throughput</button></div>
      <div class="card"><div>Error Budget</div><button type="button" data-status>Review Alerts</button></div>
      <div class="card"><div>Storage Quota</div><button type="button" data-status>Clean Cache</button></div>
    </div>
    <table>
      <tr><th>Service</th><th>Region</th><th>Owner</th><th>Action</th></tr>
      <tr><td>API Gateway</td><td>us-east</td><td>Core</td><td><a class="action" href="#gw" data-status>Inspect Gateway</a></td></tr>
      <tr><td>Vision Worker</td><td>eu-west</td><td>ML Ops</td><td><a class="action" href="#vw" data-status>Open Worker Logs</a></td></tr>
      <tr><td>Scheduler</td><td>ap-south</td><td>Platform</td><td><a class="action" href="#sch" data-status>Configure Cron</a></td></tr>
    </table>
    <p id="status-banner">Ready</p>
  </main>
</div>
{_COMMON_SCRIPT}
</body>
</html>
""",
    "02_admin_console_dark.html": f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<title>SkyHigh Admin Console</title>
<style>
  body {{ margin: 0; font-family: Segoe UI, sans-serif; background: #0f172a; color: #f1f5f9; padding: 18px 24px; }}
  .tabs {{ display: flex; gap: 10px; border-bottom: 1px solid #334155; padding-bottom: 10px; margin-bottom: 16px; }}
  [role="tab"] {{ background: #1e293b; color: #cbd5e1; border: 1px solid #334155; padding: 8px 14px; border-radius: 6px; cursor: pointer; }}
  [role="tab"][aria-selected="true"] {{ background: #38bdf8; color: #0f172a; font-weight: 700; border-color: #38bdf8; }}
  .panel {{ display: grid; grid-template-columns: 1fr 1fr; gap: 18px; background: #1e293b; border: 1px solid #334155; border-radius: 8px; padding: 16px; }}
  .row {{ margin-bottom: 12px; display: flex; flex-direction: column; gap: 6px; }}
  input, select {{ padding: 8px 10px; background: #0f172a; color: #f8fafc; border: 1px solid #475569; border-radius: 6px; }}
  .actions {{ margin-top: 16px; display: flex; gap: 10px; }}
  button {{ padding: 8px 14px; border-radius: 6px; border: 1px solid #475569; background: #334155; color: #f8fafc; cursor: pointer; }}
  button.save {{ background: #10b981; border-color: #10b981; color: #052e16; font-weight: 700; }}
  button.danger {{ background: #ef4444; border-color: #ef4444; color: #fff; font-weight: 600; }}
  .pager {{ margin-top: 16px; display: flex; gap: 12px; align-items: center; }}
  .pager a {{ color: #38bdf8; text-decoration: none; font-weight: 600; }}
</style>
</head>
<body>
  <div class="tabs" role="tablist">
    <button type="button" role="tab" aria-selected="true" data-status>Cluster Health</button>
    <button type="button" role="tab" aria-selected="false" data-status>Access Keys</button>
    <button type="button" role="tab" aria-selected="false" data-status>Routing Rules</button>
    <button type="button" role="tab" aria-selected="false" data-status>Billing Summary</button>
  </div>
  <div class="panel">
    <div>
      <div class="row">
        <label for="cluster-name">Cluster Display Name</label>
        <input id="cluster-name" type="text" value="prod-grounder-01" />
      </div>
      <div class="row">
        <label for="region-sel">Target Inference Region</label>
        <select id="region-sel">
          <option>Asia South (Mumbai)</option>
          <option>Europe West (Frankfurt)</option>
          <option>US East (Virginia)</option>
        </select>
      </div>
      <label><input type="checkbox" checked /> Enforce TLS 1.3</label>
    </div>
    <div>
      <div class="row">
        <span>Routing Strategy</span>
        <label><input type="radio" name="strat" checked /> Lowest Latency</label>
        <label><input type="radio" name="strat" /> Round Robin</label>
        <label><input type="radio" name="strat" /> Cost Optimized</label>
      </div>
      <label><input type="checkbox" /> Enable Verbose Trace</label>
    </div>
  </div>
  <div class="actions">
    <button type="button" class="save" data-status>Apply Configuration</button>
    <button type="button" data-status>Test Endpoint</button>
    <button type="button" class="danger" data-status>Drain Node</button>
  </div>
  <div class="pager">
    <a href="#prev" data-status>Previous Page</a>
    <a href="#next" data-status>Next Page</a>
    <a href="#docs" data-status>Download Audit CSV</a>
  </div>
  <p id="status-banner">Console Ready</p>
{_COMMON_SCRIPT}
</body>
</html>
""",
    "03_settings_profile_form.html": f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<title>SkyHigh Account Preferences</title>
<style>
  body {{ margin: 0; font-family: Segoe UI, sans-serif; background: #eef2ff; color: #1e1b4b; padding: 20px; }}
  .card {{ max-width: 780px; margin: 0 auto; background: #fff; border-radius: 10px; padding: 20px 24px; box-shadow: 0 2px 8px rgba(0,0,0,.08); }}
  .grid {{ display: grid; grid-template-columns: 1fr 1fr; gap: 14px; }}
  .field {{ display: flex; flex-direction: column; gap: 6px; margin-bottom: 10px; }}
  input[type="text"], input[type="email"], select {{ padding: 8px 10px; border: 1px solid #c7d2fe; border-radius: 6px; }}
  .checks {{ display: flex; gap: 18px; margin: 12px 0; flex-wrap: wrap; }}
  .btns {{ display: flex; gap: 10px; margin-top: 14px; }}
  button {{ padding: 9px 15px; border-radius: 6px; border: 1px solid #94a3b8; background: #f8fafc; cursor: pointer; font-weight: 600; }}
  button.primary {{ background: #4f46e5; border-color: #4f46e5; color: #fff; }}
</style>
</head>
<body>
  <div class="card">
    <div class="grid">
      <div class="field">
        <label for="display-name">Operator Name</label>
        <input id="display-name" type="text" placeholder="Enter operator name" />
      </div>
      <div class="field">
        <label for="work-email">Alert Email</label>
        <input id="work-email" type="email" placeholder="alerts@example.org" />
      </div>
      <div class="field">
        <label for="webhook-url">Notification Webhook</label>
        <input id="webhook-url" type="text" placeholder="https://hooks.example.org/notify" />
      </div>
      <div class="field">
        <label for="tz-select">Timezone Preference</label>
        <select id="tz-select">
          <option>UTC+05:30 IST</option>
          <option>UTC+00:00 GMT</option>
          <option>UTC-08:00 PST</option>
        </select>
      </div>
    </div>
    <div class="checks">
      <label><input type="checkbox" checked /> Daily Digest Report</label>
      <label><input type="checkbox" /> Desktop Sound Chime</label>
      <label><input type="checkbox" checked /> Auto Save Drafts</label>
    </div>
    <div class="checks">
      <label><input type="radio" name="density" checked /> Comfortable Spacing</label>
      <label><input type="radio" name="density" /> Compact Density</label>
      <label><input type="radio" name="density" /> Large Accessibility Text</label>
    </div>
    <div class="btns">
      <button type="button" class="primary" data-status>Save Preferences</button>
      <button type="button" data-status>Reset Defaults</button>
      <button type="button" data-status>Cancel Changes</button>
    </div>
    <p id="status-banner">No unsaved changes</p>
  </div>
{_COMMON_SCRIPT}
</body>
</html>
""",
    "04_search_results_light.html": f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<title>SkyHigh Knowledge Search</title>
<style>
  body {{ margin: 0; font-family: Segoe UI, sans-serif; background: #ffffff; color: #111827; padding: 18px 28px; }}
  .search-row {{ display: flex; gap: 10px; max-width: 720px; margin-bottom: 12px; }}
  input[type="search"] {{ flex: 1; padding: 10px 14px; border: 1px solid #d1d5db; border-radius: 20px; }}
  button {{ padding: 8px 16px; border-radius: 6px; border: 1px solid #d1d5db; background: #f3f4f6; cursor: pointer; font-weight: 600; }}
  button.go {{ background: #0284c7; border-color: #0284c7; color: #fff; }}
  .tabs {{ display: flex; gap: 8px; margin-bottom: 16px; }}
  .result {{ border: 1px solid #e5e7eb; border-radius: 8px; padding: 12px 14px; margin-bottom: 10px; max-width: 720px; }}
  .result a {{ color: #1d4ed8; font-size: 16px; font-weight: 600; text-decoration: none; }}
</style>
</head>
<body>
  <div class="search-row">
    <input type="search" aria-label="Knowledge base query" value="windows ui automation" />
    <button type="button" class="go" data-status>Run Search</button>
    <button type="button" data-status>Clear Query</button>
  </div>
  <div class="tabs" role="tablist">
    <button type="button" role="tab" aria-selected="true" data-status>All Topics</button>
    <button type="button" role="tab" aria-selected="false" data-status>API Docs</button>
    <button type="button" role="tab" aria-selected="false" data-status>Tutorials</button>
    <button type="button" role="tab" aria-selected="false" data-status>Changelog</button>
  </div>
  <div class="result"><a href="#r1" data-status>Getting Started with DXcam Screen Capture</a></div>
  <div class="result"><a href="#r2" data-status>Configuring vLLM Multimodal Endpoints</a></div>
  <div class="result"><a href="#r3" data-status>Understanding Normalized Screen Coordinates</a></div>
  <div class="result"><a href="#r4" data-status>Debugging Cloudflare Tunnel WebSocket Latency</a></div>
  <p id="status-banner">Showing 4 results</p>
{_COMMON_SCRIPT}
</body>
</html>
""",
    "05_kanban_notes_dark.html": f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<title>SkyHigh Sprint Board</title>
<style>
  body {{ margin: 0; font-family: Segoe UI, sans-serif; background: #18181b; color: #f4f4f5; padding: 18px 22px; }}
  .header {{ display: flex; justify-content: space-between; align-items: center; margin-bottom: 16px; gap: 10px; }}
  .cols {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 14px; }}
  .col {{ background: #27272a; border: 1px solid #3f3f46; border-radius: 8px; padding: 12px; display: flex; flex-direction: column; gap: 8px; }}
  button {{ padding: 8px 12px; border-radius: 6px; border: 1px solid #52525b; background: #3f3f46; color: #fff; cursor: pointer; font-weight: 600; }}
  button.add {{ background: #8b5cf6; border-color: #8b5cf6; }}
  input[type="text"] {{ padding: 7px 10px; background: #18181b; color: #fff; border: 1px solid #52525b; border-radius: 6px; }}
</style>
</head>
<body>
  <div class="header">
    <input type="text" aria-label="Quick filter tasks" placeholder="Filter sprint cards..." />
    <div style="display:flex; gap:8px;">
      <button type="button" class="add" data-status>Add New Task</button>
      <button type="button" data-status>Export Sprint JSON</button>
      <button type="button" data-status>Archive Completed</button>
    </div>
  </div>
  <div class="cols">
    <div class="col">
      <button type="button" data-status>Collect Browser Samples</button>
      <button type="button" data-status>Verify Bbox Overlays</button>
      <label><input type="checkbox" checked /> Show Backlog</label>
    </div>
    <div class="col">
      <button type="button" data-status>Balance Per-App Caps</button>
      <button type="button" data-status>Train v6 Adapter</button>
      <label><input type="checkbox" /> Pin Active Milestone</label>
    </div>
    <div class="col">
      <button type="button" data-status>Benchmark vLLM Server</button>
      <button type="button" data-status>Publish Release Notes</button>
      <label><input type="checkbox" /> Auto Refresh Board</label>
    </div>
  </div>
  <p id="status-banner">Sprint 6 Active</p>
{_COMMON_SCRIPT}
</body>
</html>
""",
}


def ensure_v6_sandbox(sandbox_root: Path = Path("data/v6_sandbox")) -> tuple[list[Path], Path]:
    """Create isolated offline HTML UI pages and clean dummy workspace files for v6 collection."""
    sandbox_root = Path(sandbox_root)
    web_dir = sandbox_root / "web"
    ws_dir = sandbox_root / "workspace"
    docs_dir = ws_dir / "docs"
    assets_dir = ws_dir / "assets"

    web_dir.mkdir(parents=True, exist_ok=True)
    docs_dir.mkdir(parents=True, exist_ok=True)
    assets_dir.mkdir(parents=True, exist_ok=True)

    html_paths: list[Path] = []
    for filename, html in _PAGES.items():
        path = web_dir / filename
        path.write_text(html, encoding="utf-8")
        html_paths.append(path.resolve())

    (ws_dir / "README.md").write_text(
        "# SkyHigh Sandbox Project\n\nClean synthetic workspace for UI grounding captures.\n",
        encoding="utf-8",
    )
    (ws_dir / "app.py").write_text(
        "def run_task(name: str) -> str:\n    return f'Completed {name}'\n",
        encoding="utf-8",
    )
    (ws_dir / "notes.txt").write_text(
        "Quarterly checklist:\n- Review latency\n- Export clean splits\n",
        encoding="utf-8",
    )
    (ws_dir / "summary.csv").write_text(
        "module,status,latency_ms\ncapture,ready,22\ngrounder,ready,262\n",
        encoding="utf-8",
    )
    (docs_dir / "guide.md").write_text(
        "# Grounder Usage\n\nSend screenshot and target element prompt.\n",
        encoding="utf-8",
    )
    (assets_dir / "palette.txt").write_text("primary=#2563eb\ndark=#0f172a\n", encoding="utf-8")
    return html_paths, ws_dir.resolve()
