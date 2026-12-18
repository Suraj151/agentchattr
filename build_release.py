#!/usr/bin/env python3
"""Build a clean release zip for WingsDesk.

Packages only user-facing files — no .git, no dev files, no logs, no caches.
Output: wingsdesk-{version}.zip in the repo root.
"""

import shutil
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).parent
VERSION = (ROOT / "VERSION").read_text().strip()
OUT_NAME = f"wingsdesk-{VERSION}"

# Files and dirs to include (relative to repo root)
INCLUDE_FILES = [
    "app.py", "desktop_updates.py", "voice_engine.py", "BUILD_COMMIT", "archive.py", "desktop_gate.py",
    "desktop.py", "desktop_rooms.py", "desktop_review.py", "desktop_ui.py", "desktop_actions.py", "desktop_agents.py", "desktop_deps.py", "desktop_first_run.py", "install_desktop.py", "requirements-desktop.txt", "DESKTOP.md",
    "desktop_tests.py", "desktop_workspaces.py",
    "desktop_editor.py", "desktop_peek.py", "desktop_search.py",
    "claude_account.py", "desktop_accounts.py", "claude_live_permissions.py", "codex_live_permissions.py", "desktop_compact.py", "desktop_sessions.py", "codex_sessions.py", "claude_sessions.py", "desktop_sandbox.py",
    "approvals.py", "changes.py", "overview.py", "overview_preview.py", "launch_settings.py",
    "claude_launch.py", "claude_overview.py", "claude_permission_hook.py",
    "claude_telemetry_hook.py", "codex_overview.py", "desktop_setup.py",
    "owner_setup.py", "owner_panel.py", "org.agentchattr.pair.policy", "AGENT_OVERVIEW.md",
    "TEAM_ROOMS.md", "team_bridge.py", "team_agents.py", "team_credentials.py", "team_host.py", "team_service.py",
    "agents.py", "channel_activity.py",
    "config_loader.py",
    "jobs.py",
    "mcp_bridge.py",
    "mcp_proxy.py",
    "registry.py",
    "router.py",
    "rules.py",
    "run.py",
    "session_engine.py",
    "session_store.py",
    "store.py",
    "schedules.py",
    "summaries.py",
    "wrapper.py",
    "wrapper_api.py",
    "wrapper_unix.py",
    "wrapper_windows.py",
    "open_chat.html",
    "config.toml",
    "config.local.toml.example",
    "requirements.txt",
    "README.md",
    "update.py",
    "GUIDE.md",
    "LICENSE",
    "VERSION",
    "screenshot.png",
    "gang.gif",
]

INCLUDE_DIRS = [
    "static",
    "docs/images",
    "windows",
    "macos-linux",
    "session_templates",
]


def build():
    if not (ROOT / ".git").exists():
        raise RuntimeError("Build from a Git checkout to include the tracked config template.")
    with tempfile.TemporaryDirectory() as tmp:
        dest = Path(tmp) / OUT_NAME
        dest.mkdir()

        for f in INCLUDE_FILES:
            src = ROOT / f
            if f == "config.toml":
                template = subprocess.check_output(["git", "show", "HEAD:config.toml"], cwd=ROOT)
                (dest / f).write_bytes(template)
            else:
                shutil.copy2(src, dest / f)

        for d in INCLUDE_DIRS:
            src = ROOT / d
            shutil.copytree(src, dest / d, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store"))

        out_path = ROOT / OUT_NAME
        if (ROOT / ".git").exists():
            revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True)
            (dest / "BUILD_COMMIT").write_text(revision.strip() + "\n", encoding="ascii")
        shutil.make_archive(str(out_path), "zip", tmp, OUT_NAME)

    print(f"Built {out_path}.zip")
    return f"{out_path}.zip"


if __name__ == "__main__":
    build()
