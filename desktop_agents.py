"""Native-only agent launch commands. Never exposed through the webview JS API."""
from __future__ import annotations

import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
from urllib.parse import urlsplit

from config_loader import load_config, desktop_tools

ROOT = Path(__file__).resolve().parent
PROVIDERS = ("codex", "claude")


def plan(provider, data_dir, server_url):
    if provider not in PROVIDERS:
        raise ValueError("Unknown agent")
    config = load_config(ROOT)
    cfg = config.get("agents", {}).get(provider)
    if not cfg or Path(cfg.get("command", "")).stem.lower() != provider:
        raise ValueError(f"Check the {provider} entry in config.toml.")
    server = config.get("server", {})
    if (ROOT / server.get("data_dir", "./data")).resolve() != data_dir or \
            urlsplit(server_url).port != server.get("port", 8300):
        raise ValueError("Room settings changed. Restart AgentChattr Desktop first.")
    folder = (ROOT / cfg.get("cwd", ".")).resolve()
    if not folder.is_dir():
        raise ValueError(f"Agent folder does not exist.\n{folder}")
    if not (desktop_tools().get(cfg["command"]) or shutil.which(cfg["command"])):
        raise ValueError(f"{provider} was not found. Install it and sign in, then restart the desktop "
                         "from a terminal where the CLI is on PATH.")
    from launch_settings import read
    preset = read(data_dir, provider)
    return folder, preset["preset"], preset["nextModel"]


def terminal(provider):
    if provider not in PROVIDERS:
        raise ValueError("Unknown agent")
    python = Path(sys.executable)
    if os.name == "nt":
        python = python.with_name("python.exe")
    cmd = [str(python), str(ROOT / "wrapper.py"), provider]
    if os.name == "nt":
        return cmd, subprocess.CREATE_NEW_CONSOLE
    if not (desktop_tools().get("tmux") or shutil.which("tmux")):
        raise ValueError("Run the desktop installer again to repair tmux.")
    # Preserve explicit room overrides when the terminal is started by a separate service.
    from config_loader import CLI_OVERRIDE_FLAGS
    for option, env in CLI_OVERRIDE_FLAGS:
        if os.environ.get(env):
            cmd.extend((option, os.environ[env]))
    if sys.platform == "darwin":
        applescript = ('on run argv\n'
                       'tell application "Terminal"\n'
                       'activate\n'
                       'do script (item 1 of argv)\n'
                       'end tell\n'
                       'end run')
        return ["osascript", "-e", applescript, "cd " + shlex.quote(str(ROOT)) + " && " + shlex.join(cmd)], 0
    for program, flag in (("gnome-terminal", "--"), ("konsole", "-e"),
                          ("xterm", "-e"), ("x-terminal-emulator", "-e")):
        if shutil.which(program):
            return [program, flag, *cmd], 0
    raise ValueError(f"Open a terminal and run {shlex.join(cmd)}")


def add_agents(menu, ui):
    from qtpy import QtCore, QtWidgets

    def launch(provider):
        parent = ui.window.native
        try:
            if not ui.snapshot.ok:
                raise ValueError("Waiting for the local room. Check the connection and try again.")
            folder, preset, model = plan(provider, ui.data_dir, ui.server_url)
            cmd, flags = terminal(provider)
            box = QtWidgets.QMessageBox(parent)
            box.setTextFormat(QtCore.Qt.TextFormat.PlainText)
            box.setWindowTitle("Start an agent")
            box.setText(f"Start {provider.capitalize()} in a new terminal?")
            duplicate = any(a.name == provider and a.state != "offline" for a in ui.snapshot.agents)
            details = (f"Folder    {folder}\nModel    {model}\nPermissions    {preset}\n\n"
                       "The CLI opens in a separate terminal. Review its trust and sign-in prompts there.")
            if duplicate:
                details += "\n\nThis agent is already connected. This starts a second instance."
            box.setInformativeText(details)
            start = box.addButton("Start agent", QtWidgets.QMessageBox.ButtonRole.AcceptRole)
            cancel = box.addButton(QtWidgets.QMessageBox.StandardButton.Cancel)
            box.setDefaultButton(cancel)
            box.exec()
            if box.clickedButton() is not start:
                return
            if plan(provider, ui.data_dir, ui.server_url) != (folder, preset, model):
                raise ValueError("Agent settings changed. Review them before starting again.")
            subprocess.Popen(cmd, cwd=ROOT, creationflags=flags)
        except (ValueError, OSError, KeyError) as exc:
            QtWidgets.QMessageBox.warning(parent, "Agent unavailable", str(exc))

    for name in PROVIDERS:
        action = menu.addAction(f"Start {name.capitalize()}…")
        action.triggered.connect(lambda checked=False, provider=name: launch(provider))
