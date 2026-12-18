"""Agent overview and changed files, for the local desktop only."""

import asyncio

from fastapi import APIRouter
from fastapi.requests import Request
from fastapi.responses import JSONResponse, Response

from wingsdesk.server import state
from wingsdesk.server.broadcast import _progress
from wingsdesk.server.security import _overview_local

routes = APIRouter()


@routes.get("/api/changes")
async def folder_changes(request: Request, agent: str, path: str | None = None, status: bool = False, scope: str = "all"):
    from wingsdesk.server import changes
    headers = {"Cache-Control": "no-store"}
    if not _overview_local(request):
        return JSONResponse({"error": "Local desktop required"}, status_code=403, headers=headers)
    try:
        result = await asyncio.to_thread(changes.collect, state.config, state.registry.get_all(), agent, path, status=status, scope=scope)
    except changes.ChangesError as exc:
        return JSONResponse({"error": str(exc)}, status_code=exc.status, headers=headers)
    return JSONResponse(result, headers=headers)


@routes.get("/api/overview")
async def agent_overview(request: Request):
    if not _overview_local(request):
        return Response(status_code=403)
    from wingsdesk.agents import overview
    result = await asyncio.to_thread(overview.collect, state.config, state.registry.get_all(), state.agents.get_status())
    _progress.overview(result["agents"])
    return JSONResponse(result, headers={"Cache-Control": "no-store"})


@routes.post("/api/overview/preset")
async def overview_preset(request: Request):
    if not _overview_local(request):
        return Response(status_code=403)
    from wingsdesk.agents.launch_settings import propose
    result = await asyncio.to_thread(propose, state.config, state.registry.get_all(), await request.json())
    return JSONResponse({"result": result}, status_code=200 if result == "saved" else 409)
