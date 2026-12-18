"""One fixed, locally confirmed action for an idle managed tmux pane."""
from pathlib import Path
import os
import re
import secrets
import subprocess
import tempfile
import time


def idle(ui, name, token):
    from desktop_agents import live_instances
    row = live_instances(ui.data_dir).get(name, {})
    return (ui.snapshot.ok and row.get("token") == token and row.get("base") in ("codex","claude")
            and any(a.name == name and a.state == "idle" for a in ui.snapshot.agents))


def submit(ui, name, token, ticket, nonce):
    """Run on the API worker, never block the Qt event loop."""
    if not idle(ui, name, token):
        return "busy"
    if ticket.is_symlink() or ticket.read_text("ascii") != nonce:
        return "unavailable"
    key = secrets.token_hex(16)
    request = ticket.with_suffix(".compact")
    reply = ticket.with_suffix("." + key)
    fd, temp = tempfile.mkstemp(dir=ticket.parent)
    try:
        with os.fdopen(fd, "w") as out:
            out.write(nonce + ":" + key)
        os.link(temp, request)
    finally:
        Path(temp).unlink(missing_ok=True)
    try:
        for _ in range(60):
            time.sleep(.1)
            if reply.is_file() and not reply.is_symlink():
                value = reply.read_text("ascii")
                return value if value in ("sent", "busy", "unavailable") else "unconfirmed"
        return "unconfirmed"
    finally:
        if request.exists() and not request.is_symlink():
            if request.read_text("ascii") == nonce + ":" + key:
                request.unlink(missing_ok=True)
        reply.unlink(missing_ok=True)


def consume(ticket, callback):
    request = ticket.with_suffix(".compact")
    if not request.is_file() or request.is_symlink():
        return
    try:
        if request.stat().st_size != 65 or time.time() - request.stat().st_mtime > 4:
            return
        nonce, key = request.read_text("ascii").split(":")
        if nonce != ticket.read_text("ascii") or not re.fullmatch("[0-9a-f]{32}", key):
            return
        outcome = callback()
        with ticket.with_suffix("." + key).open("x", encoding="ascii") as out:
            out.write(outcome)
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    finally:
        request.unlink(missing_ok=True)


def compact_pane(identity, provider):
    """Only a verified empty CLI input. Never submit an existing draft or answer a menu."""
    from wrapper_unix import _owned_pane
    from approvals import parse_prompt
    pane = _owned_pane(identity)
    if not pane or provider not in ("codex", "claude"):
        return "unavailable"

    def tmux(*args):
        return subprocess.run(["tmux", *args], capture_output=True, check=True,
                              timeout=.75).stdout.decode("utf-8", "replace")

    def prompt():
        if _owned_pane(identity) != pane:
            return None
        info = tmux("display-message", "-p", "-t", pane,
                    "#{cursor_x} #{cursor_y} #{pane_in_mode} #{pane_dead} #{pane_current_command}").strip().split()
        if len(info) != 5 or info[2:4] != ["0", "0"] or info[4] != provider:
            return None
        screen = tmux("capture-pane", "-p", "-t", pane)
        lines = screen.splitlines()
        y = int(info[1])
        if (y >= len(lines) or parse_prompt(provider, screen) or
                re.search(r"(?i)esc to (interrupt|cancel)|enter to (select|confirm)", screen[-600:])):
            return None
        marker = "›" if provider == "codex" else "❯"
        line = lines[y]
        if not line.lstrip().startswith(marker):
            return None
        return int(info[0]), line.index(marker) + 2, line.lstrip()[1:].strip()

    before = prompt()
    if not before or before[0] != before[1]:
        return "busy"
    # A placeholder and a draft with the cursor at the start look alike.
    # End moves only within a draft. Never send Enter on text we didn't type.
    tmux("send-keys", "-t", pane, "End")
    time.sleep(.12)
    if prompt() != before:
        return "busy"
    tmux("send-keys", "-t", pane, "-l", "/compact")
    time.sleep(.2)
    after = prompt()
    if not after or after[2] != "/compact" or after[0] != after[1] + len("/compact"):
        return "unconfirmed"
    tmux("send-keys", "-t", pane, "Enter")
    return "sent"
