"""Shared rules."""

import json

from fastapi import APIRouter
from fastapi.requests import Request
from fastapi.responses import JSONResponse

from wingsdesk.server import state

routes = APIRouter()


@routes.get("/api/rules")
async def get_rules():
    """Get all rules (all states)."""
    return JSONResponse(state.rules.list_all())


@routes.get("/api/rules/active")
async def get_active_rules():
    """Get compact active rules for agent injection."""
    data = state.rules.active_list()
    data["refresh_interval"] = state.room_settings.get("rules_refresh_interval", 1)
    return JSONResponse(data)


@routes.post("/api/rules/remind")
async def remind_agents():
    """Set remind flag — agents get rules on next trigger."""
    state.rules.set_remind()
    remind_data = json.dumps({"type": "rules_remind", "data": {}})
    for client in list(state.ws_clients):
        try:
            await client.send_text(remind_data)
        except Exception:
            pass
    return JSONResponse({"ok": True})


@routes.post("/api/rules/agent_sync/{agent_name}")
async def report_rule_sync(agent_name: str, request: Request):
    """Wrapper reports that an agent has seen rules at a given epoch."""
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "invalid json"}, status_code=400)
    epoch = body.get("epoch", 0)
    state.rules.report_agent_sync(agent_name, epoch)
    # Clear remind flag once any agent has seen the updated rules
    state.rules.clear_remind()
    return JSONResponse({"ok": True})


@routes.get("/api/rules/freshness")
async def get_rules_freshness():
    """Get per-agent sync status."""
    return JSONResponse(state.rules.agent_freshness())
