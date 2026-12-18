"""Owner-selected live permissions for the verified Codex terminal only."""
import re
import subprocess
import time

MODES = {
    "ask": "Ask for approval",
    "auto": "Approve for me",
    "full": "Full Access",
    "read": "Read Only",
}


def choose(parent, name):
    from qtpy import QtWidgets
    dialog = QtWidgets.QDialog(parent)
    dialog.setWindowTitle(f"Current session permissions · @{name}")
    layout = QtWidgets.QVBoxLayout(dialog)
    layout.addWidget(QtWidgets.QLabel("Only this running Codex session changes. Next launch stays unchanged."))
    group = QtWidgets.QButtonGroup(dialog)
    buttons = {}
    for mode, detail in zip(MODES, (
        "Workspace edits and commands. Ask for network or outside access.",
        "Codex decides when to ask about potentially unsafe actions.",
        "Can edit files outside the workspace and use the network without approval.\n"
        "Only use with trusted inputs. Confirm the warning in the Codex terminal.",
        "Ask before editing files or accessing the network.",
    )):
        button = QtWidgets.QRadioButton(MODES[mode])
        buttons[button] = mode
        group.addButton(button)
        layout.addWidget(button)
        label = QtWidgets.QLabel(detail)
        label.setIndent(24)
        layout.addWidget(label)
    actions = QtWidgets.QDialogButtonBox()
    apply = actions.addButton("Request change", actions.ButtonRole.AcceptRole)
    apply.setEnabled(False)
    cancel = actions.addButton(actions.StandardButton.Cancel)
    cancel.setDefault(True)
    group.buttonClicked.connect(lambda _: apply.setEnabled(True))
    actions.accepted.connect(dialog.accept)
    actions.rejected.connect(dialog.reject)
    layout.addWidget(actions)
    return buttons.get(group.checkedButton()) if dialog.exec() else None


def menu_open(screen):
    tail = screen[-2400:]
    return bool(re.search(r"(?m)^[ \t]*(?:Enable full access\?|Update Model Permissions)[ \t]*$", tail)
                or re.search(r"(?m)^[ \t›>]*1\. +Yes, continue anyway.*Apply full access", tail))


def selection(screen, mode):
    if mode not in MODES or not screen.rstrip().endswith("esc back"):
        return None
    _, title, menu = screen[-2400:].rpartition("Update Model Permissions")
    if not title or "Enable full access?" in menu:
        return None
    rows = re.findall(r"(?m)^[ \t›>]*([1-9])\. +([^\n]+)", menu)
    if len(rows) != len(MODES) or len(set(n for n, _ in rows)) != len(rows):
        return None
    keys = {}
    for number, text in rows:
        for key, label in MODES.items():
            if text == label or text.startswith((label + "  ", label + " (current)")):
                keys[key] = number
    return keys.get(mode) if keys.keys() == MODES.keys() else None


def apply_mode(identity, mode):
    from desktop_compact import send_slash
    from wrapper_unix import _owned_pane
    if mode not in MODES:
        return "unavailable"
    pane = _owned_pane(identity)
    if not pane:
        return "unavailable"
    result = send_slash(identity, "codex", "/permissions")
    if result != "sent":
        return result

    def screen():
        if _owned_pane(identity) != pane:
            return ""
        state = subprocess.check_output(["tmux", "display-message", "-p", "-t", pane,
                                         "#{pane_current_command} #{pane_in_mode} #{pane_dead}"], timeout=.75)
        if state.strip() != b"codex 0 0":
            return ""
        return subprocess.check_output(["tmux", "capture-pane", "-p", "-t", pane],
                                       timeout=.75).decode("utf8", "replace")

    for _ in range(12):
        time.sleep(.08)
        key = selection(screen(), mode)
        if key:
            if selection(screen(), mode) != key:
                return "unconfirmed"
            # A digit selects the option. Never accept a subsequent CLI warning.
            subprocess.run(["tmux", "send-keys", "-t", pane, "-l", key], check=True, timeout=.75)
            for _ in range(12):
                time.sleep(.08)
                tail = screen()[-1600:]
                if "Enable full access?" in tail:
                    return "confirm"
                if "Update Model Permissions" not in tail and "Permission selection requested: " + MODES[mode] in tail:
                    return "sent"
            break
    return "unconfirmed"
