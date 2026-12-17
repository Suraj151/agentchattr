"""Local read-only preview beside an existing installation. No chat or agent launch."""
import argparse
import secrets
from pathlib import Path

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response

from config_loader import load_config
from overview import collect

STATIC = Path(__file__).resolve().parent / "static"


def create_preview(root, port):
    cfg = load_config(root)
    for agent in cfg.get("agents", {}).values():
        agent["cwd"] = str((root / agent.get("cwd", ".")).resolve())
    cfg["server"]["data_dir"] = str(root / cfg["server"].get("data_dir", "data"))
    token = secrets.token_hex(32)
    nonce = secrets.token_hex(20)
    preview = FastAPI(openapi_url=None)
    origin = f"http://127.0.0.1:{port}"

    @preview.middleware("http")
    async def local(request: Request, call_next):
        if (request.headers.get("host") != origin[7:] or
                request.headers.get("origin", origin) != origin):
            return Response(status_code=403)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; connect-src 'self' http://127.0.0.1:8312; frame-src http://127.0.0.1:8312 http://127.0.0.1:8300; frame-ancestors 'none'; object-src 'none'; "
            "script-src 'self' 'nonce-" + nonce + "'")
        return response

    @preview.get("/")
    def home():
        html = (STATIC / "index.html").read_text()
        def section(element, name):
            start = html.rindex(f'<{element} ', 0, html.index(f'id="{name}"'))
            end = f'</{element}>'
            return html[start:html.index(end, start) + len(end)]
        dialog = section('dialog', 'agent-overview') + section('dialog', 'approvals-dialog')
        toggles = section('button', 'approvals-toggle') + section('button', 'overview-toggle')
        return HTMLResponse(f"""<!DOCTYPE html><html><head><title>AgentChattr · Live</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="stylesheet" href="/static/style.css"><link rel="stylesheet" href="/static/overview.css">
</head><body><div id="app"><header>{toggles}<nav id="ov-names" aria-label="Agent details"></nav></header>
<iframe title="Live AgentChattr" id="live-room" src="http://127.0.0.1:8300/"></iframe></div>{dialog}
<script nonce="{nonce}">window.__SESSION_TOKEN__="{token}";window.overviewPreview=true;</script>
<script src="/static/overview.js"></script>
</body></html>""")

    @preview.get("/static/{name}")
    def asset(name: str):
        if name not in ("style.css", "overview.css", "overview.js"):
            return Response(status_code=404)
        return FileResponse(STATIC / name)

    @preview.post("/api/overview/preset")
    async def configure_next(request: Request, body: dict):
        import asyncio
        from launch_settings import propose
        if request.headers.get("origin") != origin or request.headers.get("x-session-token") != token:
            return Response(status_code=403)
        instances = {n: {"base": n} for n in cfg.get("agents", {})}
        outcome = await asyncio.to_thread(propose, cfg, instances, body)
        return JSONResponse({"result": outcome}, status_code=200 if outcome == "saved" else 409)

    @preview.get("/api/overview")
    def summary(request: Request):
        if request.headers.get("x-session-token") != token:
            return Response(status_code=403)
        agents = cfg.get("agents", {})
        result = collect(cfg, {n: {"base": n} for n in agents},
                         {n: {"available": True, "label": a.get("label", n)} for n, a in agents.items()})
        return JSONResponse(result)

    return preview


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("installation", type=Path)
    parser.add_argument("--port", type=int, default=8311)
    args = parser.parse_args()
    uvicorn.run(create_preview(args.installation.resolve(), args.port),
                host="127.0.0.1", port=args.port, access_log=False)
