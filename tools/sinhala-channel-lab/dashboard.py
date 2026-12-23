"""Private read-only status surface for the Sinhala publication pilot."""

from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from pilot import read


def snapshot(root):
    probe = root / "connections.json"
    status = read(probe) if probe.is_file() else {}
    jobs = [read(p) for p in sorted((root / "jobs").glob("*/state.json"))]
    return status, sorted(jobs, key=lambda job: job["job_id"], reverse=True)


STYLES = """
:root{color-scheme:dark;--ink:#f6efe4;--muted:#c0ac9c;--card:#201818;--line:#3d302e;
--accent:#f2af80;--good:#a5d4af;--hold:#ffb894;background:#151112;color:var(--ink);
font:15px/1.55 'Noto Sans Sinhala',system-ui,sans-serif}
*{box-sizing:border-box}main{max-width:1120px;margin:0 auto;padding:clamp(20px,5vw,64px)}
header{display:flex;justify-content:space-between;align-items:flex-start;gap:16px;flex-wrap:wrap;margin-bottom:32px}
header p,.muted{color:var(--muted);margin:6px 0 0}h1{font-size:clamp(30px,5vw,49px);line-height:1.35;color:var(--accent);margin:0}
h2{font-size:21px;margin:0 0 14px}p{margin:0}.badge{display:inline-block;border:1px solid var(--line);
padding:3px 10px;border-radius:20px;font-weight:650;color:var(--muted);font-size:13px}
.ok{color:var(--good);border-color:#435d49}.hold{color:var(--hold);border-color:#6d4739}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(242px,1fr));gap:14px;margin-bottom:30px}
.card{background:var(--card);border:1px solid var(--line);border-radius:15px;padding:18px}
.card h3{margin:0 0 8px}.metrics{display:flex;gap:22px;flex-wrap:wrap;margin:16px 0 0}
.metrics dt{color:var(--muted);font-size:12px}.metrics dd{margin:0;font-size:22px;font-weight:700}
.job{display:grid;grid-template-columns:1fr auto;gap:12px;margin-bottom:10px}.job h3{overflow-wrap:anywhere}
.job time{color:var(--muted)}footer{margin-top:22px;color:var(--muted);font-size:13px}
a{color:var(--accent)}a:focus-visible{outline:2px solid var(--accent)}@media(max-width:450px){.job{grid-template-columns:1fr}}
"""

LABELS = {
    "queued": "Queued", "upload_started": "Upload reconciliation", "uploaded": "YouTube processing",
    "caption_started": "Caption reconciliation", "caption_wait": "Caption processing",
    "private_verified": "Private review ready", "scheduled": "Scheduled", "native_scheduled": "Scheduled on both platforms", "publish_started": "Publishing",
    "facebook_started": "Page verification", "facebook_video_starting": "Facebook upload reconciliation",
    "facebook_video_transfer": "Uploading to Facebook", "facebook_video_processing": "Facebook processing", "done": "Published", "held": "Held",
}
FB_DRAFT = {
    "pending": "Waiting", "started": "Needs reconciliation", "readback": "Verifying",
    "verified": "Verified unpublished",
}


def esc(value):
    return escape(str(value if value is not None else ""), quote=True)


def connection(label, data):
    ok = data.get("ok") is True
    state = "Verified" if ok else "Check required"
    identity = data.get("identity") or {}
    detail = identity.get("handle") or identity.get("name") or data.get("detail") or "Awaiting busbar connection check"
    return (f'<h3>{esc(label)}</h3><span class="badge {"ok" if ok else "hold"}">{state}</span>'
            f'<p class="muted">{esc(detail)}</p>')


def watch_link(job):
    import re

    video = job.get("video_id", "")
    if not isinstance(video, str) or not re.fullmatch(r"[A-Za-z0-9_-]{11}", video):
        return ""
    return f'<p><a href="https://www.youtube.com/watch?v={video}" rel="noreferrer">Open on YouTube</a></p>'


def dashboard(root):
    status, jobs = snapshot(root)
    yt = status.get("youtube") or {}
    fb = status.get("facebook") or {}
    metrics = (yt.get("identity") or {}).get("statistics", {})
    metric_html = "".join(
        f"<div><dt>{label}</dt><dd>{esc(metrics.get(key) or '—')}</dd></div>"
        for label, key in (("Subscribers", "subscriberCount"), ("Videos", "videoCount"), ("Views", "viewCount"))
    )
    cards = []
    for job in jobs:
        state = job.get("state")
        class_name = "ok" if state in ("private_verified", "done") else ("hold" if state == "held" else "")
        release = job.get("release") or {}
        when = f'<p>Release <time>{esc(release["at"])}</time></p>' if "at" in release else ""
        draft = FB_DRAFT.get(job.get("facebook_draft"))
        page = f'<p class="muted">Sinhala SignalBrief draft · {draft}</p>' if draft else ""
        cover = '<p class="muted">Custom YouTube thumbnail verified</p>' if job.get("thumbnail_status") == "verified" else ""
        facebook_video = job.get("facebook_video_url", "")
        facebook = (f'<p><a href="{esc(facebook_video)}" rel="noreferrer">Open on Facebook</a></p>'
                    if facebook_video.startswith("https://www.facebook.com/") else "")
        cards.append(
            f'<article class="card job"><div><h3>{esc(job.get("title"))}</h3>{page}{cover}{when}'
            f'<p class="muted">{esc(job.get("detail") or "Waiting for the worker")}</p>{watch_link(job)}{facebook}</div>'
            f'<div><span class="badge {class_name}">{esc(LABELS.get(state, state))}</span></div></article>'
        )
    listing = "".join(cards) or '<div class="card"><p>No episodes have been queued.</p></div>'
    return f"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>සාමා අමර කතා · Channel dashboard</title><style>{STYLES}</style>
<main><header><div><h1 lang="si">සාමා අමර කතා</h1><p>Channel dashboard · Busbar pilot</p></div>
<span class="badge">Private owner view</span></header>
<section class="grid" aria-label="Channel connections"><article class="card">
{connection("YouTube", yt)}<dl class="metrics">{metric_html}</dl></article>
<article class="card">{connection("Sinhala SignalBrief", fb)}</article></section>
<section aria-label="Episodes"><h2>Episodes</h2>{listing}</section>
<footer>Last provider check {esc(status.get("checked_at") or "pending")}. Reload to refresh.</footer></main></html>"""


def serve(root, port):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path.split("?", 1)[0] not in ("/", "/saama-amara-lab", "/saama-amara-lab/"):
                self.send_error(404)
                return
            body = dashboard(root).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", port), Handler) as server:
        server.serve_forever()
