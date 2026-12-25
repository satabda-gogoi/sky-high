"""Rich offline browser forms, SVG/ARIA icon toolbars, dark media, and modal fixtures for Sky High v7."""

from __future__ import annotations

from pathlib import Path

_SCRIPT = """
<script>
document.querySelectorAll('button, a, [role="tab"]').forEach((el) => {
  el.addEventListener('click', (e) => {
    if (el.tagName === 'A') e.preventDefault();
    const banner = document.getElementById('status-out');
    if (banner) banner.textContent = 'Activated: ' + (el.getAttribute('aria-label') || el.textContent.trim());
  });
});
</script>
"""

_V7_PAGES: dict[str, str] = {
    "07_multi_step_form_portal.html": f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<title>SkyHighV7 Onboarding Application Form</title>
<style>
  body {{ margin: 0; font-family: Segoe UI, sans-serif; background: #f1f5f9; color: #0f172a; padding: 18px 24px; }}
  .wrap {{ max-width: 880px; margin: 0 auto; background: #fff; border: 1px solid #cbd5e1; border-radius: 10px; padding: 20px 24px; }}
  .steps {{ display: flex; gap: 10px; margin-bottom: 16px; }}
  [role="tab"] {{ padding: 7px 14px; border: 1px solid #cbd5e1; border-radius: 999px; background: #f8fafc; cursor: pointer; font-weight: 600; }}
  [role="tab"][aria-selected="true"] {{ background: #1d4ed8; border-color: #1d4ed8; color: #fff; }}
  .grid {{ display: grid; grid-template-columns: 1fr 1fr; gap: 12px 18px; }}
  .fld {{ display: flex; flex-direction: column; gap: 5px; font-size: 13px; font-weight: 600; }}
  input[type="text"], input[type="email"], input[type="tel"], select {{ padding: 8px 10px; border: 1px solid #94a3b8; border-radius: 6px; }}
  .row {{ display: flex; gap: 18px; margin: 14px 0; flex-wrap: wrap; }}
  .actions {{ display: flex; gap: 10px; justify-content: flex-end; margin-top: 14px; }}
  button {{ padding: 8px 16px; border-radius: 6px; border: 1px solid #94a3b8; background: #f8fafc; cursor: pointer; font-weight: 600; }}
  button.primary {{ background: #0f766e; border-color: #0f766e; color: #fff; }}
</style>
</head>
<body>
<div class="wrap">
  <div class="steps" role="tablist">
    <button type="button" role="tab" aria-selected="true">Profile Details</button>
    <button type="button" role="tab" aria-selected="false">Billing Setup</button>
    <button type="button" role="tab" aria-selected="false">Review &amp; Sign</button>
  </div>
  <div class="grid">
    <label class="fld">First Name<input type="text" aria-label="First Name" placeholder="Aarav" /></label>
    <label class="fld">Last Name<input type="text" aria-label="Last Name" placeholder="Sen" /></label>
    <label class="fld">Business Email<input type="email" aria-label="Business Email" placeholder="team@example.org" /></label>
    <label class="fld">Phone Number<input type="tel" aria-label="Phone Number" placeholder="+91 98000 00000" /></label>
    <label class="fld">Country Region
      <select aria-label="Country Region">
        <option>India</option><option>United States</option><option>Germany</option>
      </select>
    </label>
    <label class="fld">Company Size
      <select aria-label="Company Size">
        <option>1-10 Employees</option><option>11-50 Employees</option><option>50+ Employees</option>
      </select>
    </label>
  </div>
  <div class="row">
    <label><input type="radio" name="plan" checked /> Starter Workspace</label>
    <label><input type="radio" name="plan" /> Team Growth</label>
    <label><input type="radio" name="plan" /> Enterprise Grid</label>
  </div>
  <div class="row">
    <label><input type="checkbox" checked /> Accept Terms of Service</label>
    <label><input type="checkbox" /> Subscribe to Release Notes</label>
  </div>
  <div class="actions">
    <button type="button">Previous Step</button>
    <button type="button">Save Draft</button>
    <button type="button" class="primary">Submit Application</button>
  </div>
  <p id="status-out">Form ready</p>
</div>
{_SCRIPT}
</body>
</html>
""",
    "08_webmail_icons_light.html": f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<title>SkyHighV7 Webmail Inbox</title>
<style>
  body {{ margin: 0; font-family: Segoe UI, sans-serif; background: #ffffff; color: #1e293b; }}
  .shell {{ display: grid; grid-template-columns: 190px 1fr; min-height: 100vh; }}
  aside {{ background: #f8fafc; border-right: 1px solid #e2e8f0; padding: 14px; display: flex; flex-direction: column; gap: 8px; }}
  aside a {{ text-decoration: none; color: #334155; padding: 7px 10px; border-radius: 6px; font-weight: 600; }}
  aside a.cur {{ background: #dbeafe; color: #1d4ed8; }}
  .toolbar {{ display: flex; gap: 8px; align-items: center; padding: 12px 16px; border-bottom: 1px solid #e2e8f0; }}
  .icon-btn {{ width: 36px; height: 34px; display: inline-flex; align-items: center; justify-content: center; border: 1px solid #cbd5e1; border-radius: 6px; background: #fff; cursor: pointer; }}
  input[type="search"] {{ flex: 1; padding: 7px 12px; border: 1px solid #cbd5e1; border-radius: 6px; }}
  .mail-row {{ display: flex; justify-content: space-between; align-items: center; padding: 11px 16px; border-bottom: 1px solid #f1f5f9; }}
  .mail-row a {{ color: #0f172a; text-decoration: none; font-weight: 600; }}
</style>
</head>
<body>
<div class="shell">
  <aside>
    <button type="button" style="padding:9px;border-radius:8px;background:#2563eb;color:#fff;border:none;font-weight:700;cursor:pointer;">Compose Mail</button>
    <a href="#inbox" class="cur">Inbox Folder</a>
    <a href="#starred">Starred Items</a>
    <a href="#sent">Sent Messages</a>
    <a href="#drafts">Saved Drafts</a>
  </aside>
  <main>
    <div class="toolbar">
      <button type="button" class="icon-btn" aria-label="Refresh" title="Refresh">&#x21BB;</button>
      <button type="button" class="icon-btn" aria-label="Archive" title="Archive">&#x1F4E5;</button>
      <button type="button" class="icon-btn" aria-label="Delete" title="Delete">&#x1F5D1;</button>
      <button type="button" class="icon-btn" aria-label="Filter" title="Filter">&#x2630;</button>
      <input type="search" aria-label="Search mailbox" placeholder="Search messages..." />
      <button type="button" class="icon-btn" aria-label="Search" title="Search">&#x1F50D;</button>
      <button type="button" class="icon-btn" aria-label="Notifications" title="Notifications">&#x1F514;</button>
      <button type="button" class="icon-btn" aria-label="Settings" title="Settings">&#x2699;</button>
    </div>
    <div class="mail-row"><label><input type="checkbox" /> Select Quarterly Report</label><a href="#m1">Q4 Latency Benchmarks Ready</a></div>
    <div class="mail-row"><label><input type="checkbox" /> Select Build Alert</label><a href="#m2">Nightly Unsloth Export Completed</a></div>
    <div class="mail-row"><label><input type="checkbox" /> Select Team Note</label><a href="#m3">Checklist for Agent Tool Integration</a></div>
    <p id="status-out" style="padding:12px 16px;">Inbox synced</p>
  </main>
</div>
{_SCRIPT}
</body>
</html>
""",
    "09_ecommerce_cart_light.html": f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<title>SkyHighV7 Storefront Cart</title>
<style>
  body {{ margin: 0; font-family: Segoe UI, sans-serif; background: #fafaf9; color: #1c1917; padding: 20px; }}
  .box {{ max-width: 820px; margin: 0 auto; background: #fff; border: 1px solid #e7e5e4; border-radius: 10px; padding: 18px 22px; }}
  .item {{ display: flex; justify-content: space-between; align-items: center; padding: 10px 0; border-bottom: 1px solid #e7e5e4; }}
  button {{ padding: 7px 12px; border-radius: 6px; border: 1px solid #d6d3d1; background: #f5f5f4; cursor: pointer; font-weight: 600; }}
  button.checkout {{ background: #16a34a; border-color: #16a34a; color: #fff; }}
  .bar {{ display: flex; gap: 10px; margin-top: 14px; align-items: center; flex-wrap: wrap; }}
  input[type="text"] {{ padding: 8px 10px; border: 1px solid #d6d3d1; border-radius: 6px; }}
</style>
</head>
<body>
<div class="box">
  <div class="item">
    <span>Wireless Mechanical Keyboard</span>
    <div style="display:flex;gap:8px;">
      <button type="button">Increase Keyboard Qty</button>
      <button type="button">Remove Keyboard</button>
    </div>
  </div>
  <div class="item">
    <span>USB-C Capture Adapter</span>
    <div style="display:flex;gap:8px;">
      <button type="button">Increase Adapter Qty</button>
      <button type="button">Remove Adapter</button>
    </div>
  </div>
  <div class="bar">
    <label><input type="radio" name="delivery" checked /> Standard Shipping</label>
    <label><input type="radio" name="delivery" /> Next-Day Air</label>
    <label><input type="checkbox" /> Add Gift Receipt</label>
  </div>
  <div class="bar">
    <input type="text" aria-label="Discount Code" placeholder="Enter voucher code" />
    <button type="button">Update Totals</button>
    <button type="button">Continue Shopping</button>
    <button type="button" class="checkout">Place Order</button>
  </div>
  <p id="status-out">2 items in cart</p>
</div>
{_SCRIPT}
</body>
</html>
""",
    "10_media_studio_dark.html": f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<title>SkyHighV7 Dark Media Studio</title>
<style>
  body {{ margin: 0; font-family: Segoe UI, sans-serif; background: #09090b; color: #fafafa; padding: 18px 22px; }}
  .top {{ display: flex; gap: 10px; margin-bottom: 14px; align-items: center; }}
  input[type="search"] {{ flex: 1; padding: 8px 12px; border-radius: 8px; border: 1px solid #3f3f46; background: #18181b; color: #fff; }}
  .grid {{ display: grid; grid-template-columns: 1.4fr 1fr; gap: 16px; }}
  .stage {{ background: #18181b; border: 1px solid #27272a; border-radius: 10px; padding: 16px; }}
  .controls {{ display: flex; gap: 8px; margin-top: 14px; flex-wrap: wrap; align-items: center; }}
  button {{ padding: 8px 12px; border-radius: 6px; border: 1px solid #3f3f46; background: #27272a; color: #f4f4f5; cursor: pointer; font-weight: 600; }}
  select {{ padding: 7px 10px; background: #09090b; color: #fff; border: 1px solid #3f3f46; border-radius: 6px; }}
  .playlist {{ background: #18181b; border: 1px solid #27272a; border-radius: 10px; padding: 14px; display: flex; flex-direction: column; gap: 8px; }}
  .playlist a {{ color: #93c5fd; text-decoration: none; padding: 7px 8px; background: #27272a; border-radius: 6px; }}
</style>
</head>
<body>
<div class="top">
  <input type="search" aria-label="Search media clips" placeholder="Search clips or recordings..." />
  <button type="button" aria-label="Upload Clip">Upload Clip</button>
  <button type="button" aria-label="Settings">&#x2699;</button>
</div>
<div class="grid">
  <div class="stage">
    <div style="height:170px;background:linear-gradient(135deg,#1e1b4b,#312e81);border-radius:8px;display:flex;align-items:center;justify-content:center;font-weight:700;">Preview Canvas 1080p</div>
    <div class="controls">
      <button type="button" aria-label="Play">&#x25B6;</button>
      <button type="button" aria-label="Mute">&#x1F507;</button>
      <button type="button" aria-label="Like">&#x2764;</button>
      <button type="button" aria-label="Share">&#x21AA;</button>
      <button type="button" aria-label="Download">&#x2B07;</button>
      <button type="button" aria-label="Fullscreen">&#x26F6;</button>
      <select aria-label="Playback Quality">
        <option>1080p HD</option><option>720p</option><option>480p</option>
      </select>
    </div>
  </div>
  <div class="playlist">
    <a href="#c1">Clip 01: Desktop Automation Demo</a>
    <a href="#c2">Clip 02: Fast Capture Overview</a>
    <a href="#c3">Clip 03: Browser Form Walkthrough</a>
    <label><input type="checkbox" checked /> Autoplay Next Clip</label>
  </div>
</div>
<p id="status-out">Player idle</p>
{_SCRIPT}
</body>
</html>
""",
    "11_cloud_modal_console.html": f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<title>SkyHighV7 Modal Action Console</title>
<style>
  body {{ margin: 0; font-family: Segoe UI, sans-serif; background: #e2e8f0; color: #0f172a; padding: 22px; }}
  .bg {{ opacity: 0.55; display: flex; gap: 14px; margin-bottom: 18px; }}
  .modal {{ max-width: 520px; margin: 24px auto; background: #fff; border: 2px solid #2563eb; border-radius: 12px; padding: 20px 24px; box-shadow: 0 10px 25px rgba(0,0,0,.15); }}
  .mhead {{ display: flex; justify-content: space-between; align-items: center; margin-bottom: 12px; }}
  button {{ padding: 8px 14px; border-radius: 6px; border: 1px solid #cbd5e1; background: #f8fafc; cursor: pointer; font-weight: 600; }}
  button.confirm {{ background: #2563eb; border-color: #2563eb; color: #fff; }}
  input[type="text"], select {{ width: 100%; padding: 8px 10px; border: 1px solid #94a3b8; border-radius: 6px; margin: 6px 0 12px; box-sizing: border-box; }}
</style>
</head>
<body>
<div class="bg">
  <span>Background Node Pool</span>
  <button type="button" disabled>Background Metric</button>
</div>
<div class="modal" role="dialog" aria-label="Scale Worker Pool">
  <div class="mhead">
    <strong>Scale Worker Pool</strong>
    <button type="button" aria-label="Close Dialog">Close Dialog</button>
  </div>
  <label>Target Replicas<input type="text" aria-label="Target Replicas" value="4" /></label>
  <label>Instance Profile
    <select aria-label="Instance Profile">
      <option>T4 Small Worker</option><option>L4 Balanced Worker</option>
    </select>
  </label>
  <label><input type="checkbox" checked /> Drain Existing Connections Gracefully</label>
  <div style="display:flex;gap:10px;justify-content:flex-end;margin-top:16px;">
    <button type="button">Cancel Request</button>
    <button type="button" class="confirm">Confirm Scale</button>
  </div>
  <p id="status-out">Awaiting confirmation</p>
</div>
{_SCRIPT}
</body>
</html>
""",
    "12_docs_inspector_split.html": f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<title>SkyHighV7 API Reference Split</title>
<style>
  body {{ margin: 0; font-family: Segoe UI, sans-serif; background: #f8fafc; color: #0f172a; }}
  .nav {{ display: flex; gap: 10px; padding: 10px 16px; background: #0f172a; color: #fff; align-items: center; }}
  .nav a {{ color: #93c5fd; text-decoration: none; font-weight: 600; }}
  .nav input {{ margin-left: auto; padding: 6px 10px; border-radius: 6px; border: 1px solid #475569; background: #1e293b; color: #fff; }}
  .split {{ display: grid; grid-template-columns: 220px 1fr; padding: 16px; gap: 16px; }}
  .toc {{ display: flex; flex-direction: column; gap: 8px; background: #fff; border: 1px solid #e2e8f0; border-radius: 8px; padding: 12px; }}
  .toc a {{ color: #1d4ed8; text-decoration: none; }}
  .doc {{ background: #fff; border: 1px solid #e2e8f0; border-radius: 8px; padding: 16px; }}
  button {{ padding: 7px 12px; border-radius: 6px; border: 1px solid #cbd5e1; background: #f1f5f9; cursor: pointer; font-weight: 600; }}
</style>
</head>
<body>
<div class="nav">
  <a href="#home">SDK Home</a>
  <a href="#ground">Ground Endpoint</a>
  <a href="#ws">WebSocket Protocol</a>
  <input type="search" aria-label="Filter docs" placeholder="Filter endpoints..." />
</div>
<div class="split">
  <div class="toc">
    <a href="#auth">Bearer Authentication</a>
    <a href="#coords">Normalized Coordinates</a>
    <a href="#errors">Error Payloads</a>
    <a href="#limits">Rate Limits</a>
  </div>
  <div class="doc">
    <div style="display:flex;gap:8px;margin-bottom:12px;">
      <button type="button">Copy Snippet</button>
      <button type="button">Download OpenAPI</button>
      <button type="button">Toggle Example JSON</button>
    </div>
    <label><input type="checkbox" checked /> Include Response Headers</label>
    <p id="status-out">Reference ready</p>
  </div>
</div>
{_SCRIPT}
</body>
</html>
""",
}


def ensure_v7_sandbox(sandbox_root: Path = Path("data/v7_sandbox")) -> list[Path]:
    """Create 6 rich offline HTML5 web fixtures for Sky High v7 browser/icon training."""
    web_dir = Path(sandbox_root) / "web"
    web_dir.mkdir(parents=True, exist_ok=True)
    paths: list[Path] = []
    for filename, content in _V7_PAGES.items():
        path = web_dir / filename
        path.write_text(content, encoding="utf-8")
        paths.append(path.resolve())
    return paths
