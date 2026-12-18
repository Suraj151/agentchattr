"""Create a private Python environment and an app shortcut for this installation."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import plistlib
import shlex
import subprocess
import sys
import venv

ROOT = Path(__file__).resolve().parent
ENV = ROOT / ".tools" / "desktop-qt"


def desktop_arg(value):
    # Desktop entry Exec fields have two levels of escaping, plus % field codes.
    text = str(value)
    if any(c in text for c in "\r\n"):
        raise ValueError("Move AgentChattr to a path without line breaks")
    for ch in ('\\', '"', '$', chr(96)):
        text = text.replace(ch, '\\' + ch)
    return '"' + text.replace('\\', '\\\\').replace('%', '%%') + '"'


def shortcut(python, *, services=False, extra=()):
    args = [str(python), str(ROOT / "desktop.py"), *extra]
    if services:
        args.append("--user-services")
    if sys.platform == "darwin":
        bundle = Path.home() / "Applications/AgentChattr Desktop.app"
        mac = bundle / "Contents/MacOS"
        mac.mkdir(parents=True, exist_ok=True)
        (mac.parent / "Info.plist").write_bytes(plistlib.dumps({
            "CFBundleName": "AgentChattr Desktop", "CFBundleExecutable": "AgentChattr",
            "CFBundleIdentifier": "org.agentchattr.desktop", "CFBundlePackageType": "APPL",
            "NSHighResolutionCapable": True,
        }))
        script = mac / "AgentChattr"
        script.write_text("#!/bin/sh\nexec " + shlex.join(args) + "\n", encoding="utf-8")
        script.chmod(0o755)
        return bundle
    if sys.platform == "win32":
        path = Path(os.environ["APPDATA"]) / "Microsoft/Windows/Start Menu/Programs/AgentChattr Desktop.lnk"
        path.parent.mkdir(parents=True, exist_ok=True)
        # Keep all executable paths out of the PowerShell program.
        env = dict(os.environ, AC_LINK=str(path), AC_EXE=str(python.with_name("pythonw.exe")),
                   AC_ARGS=subprocess.list2cmdline(args[1:]), AC_ROOT=str(ROOT))
        subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                        "$ErrorActionPreference='Stop';"
                        "$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:AC_LINK);"
                        "$s.TargetPath=$env:AC_EXE; $s.Arguments=$env:AC_ARGS;"
                        "$s.WorkingDirectory=$env:AC_ROOT; $s.IconLocation=$env:AC_ROOT+'\\static\\favicon.ico';"
                        "$s.Save()"], check=True, env=env)
        return path
    home = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    path = home / "applications/agentchattr-desktop.desktop"
    path.parent.mkdir(parents=True, exist_ok=True)
    command = " ".join(map(desktop_arg, args))
    path.write_text("[Desktop Entry]\nType=Application\nName=AgentChattr Desktop\n"
                    f"Exec={command}\nIcon={ROOT / 'static/logo.png'}\n"
                    "Terminal=false\nCategories=Network;Chat;\n", encoding="utf-8")
    path.chmod(0o755)
    return path


def dedicated_room():
    """Fresh installs run agents in data/desktop-room instead of the parent folder (often
    Documents). Existing installs (a data folder already present) keep their room paths."""
    data = ROOT / "data"
    if data.exists() or data.is_symlink():
        return False
    (data / "desktop-room").mkdir(mode=0o700, parents=True)
    (data / "desktop-install.json").write_text('{"dedicated_room": true}\n', encoding="utf-8")
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--shortcut-only", action="store_true", help="Use the existing desktop environment")
    parser.add_argument("--user-services", action="store_true", help="Use an existing AgentChattr Linux service launcher")
    parser.add_argument("--no-launch", action="store_true", help="Verify existing tools and install without opening windows")
    args = parser.parse_args()
    if sys.version_info < (3, 11):
        parser.error("Use Python 3.11 or newer")
    if args.user_services and (not sys.platform.startswith("linux") or
                               not (Path.home() / ".local/bin/agentchattr").is_file()):
        parser.error("--user-services requires the existing Linux agentchattr service launcher")
    python = ENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not args.shortcut_only:
        from desktop_sandbox import check_codex
        check_codex(interactive=not args.no_launch)
        dedicated_room()
        if not python.exists():
            venv.create(ENV, with_pip=True)
        elif subprocess.run([str(python), "-m", "pip", "--version"], stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL).returncode:
            # Environments created by uv may have no pip. Seed only this private environment.
            subprocess.run([str(python), "-m", "ensurepip", "--upgrade"], check=True)
        requirements = str(ROOT / "requirements-desktop.txt")
        uv = Path.home() / ".local/share/agentchattr/.tools/bin/uv"
        # Reuse cached Qt packages when available. A new machine only needs pip.
        cached = False
        if uv.is_file() and os.access(uv, os.X_OK):
            wheels = uv.parent.parent / "qt-wheels"
            local = sorted(str(w) for w in wheels.glob("pyside6_*.whl"))
            cmd = [str(uv), "pip", "install", "--offline", "--python", str(python), "-r", requirements]
            result = subprocess.run(cmd + local, cwd=ROOT, capture_output=True)
            cached = result.returncode == 0
            if not cached:
                print("Local package cache incomplete. Continuing with pip.", flush=True)
        if not cached:
            subprocess.run([str(python), "-m", "pip", "install", "-r", requirements],
                           check=True, cwd=ROOT)
        if subprocess.run([str(python), str(ROOT / "voice_engine.py")], cwd=ROOT).returncode:
            print("Browser dictation remains available in supported browsers.", file=sys.stderr)
    subprocess.run([str(python), str(ROOT / "desktop.py"), "--check"], check=True, cwd=ROOT)
    if not args.shortcut_only:
        if not args.no_launch and sys.platform.startswith("linux"):
            from desktop_setup import refresh_alerts
            try:
                if refresh_alerts():
                    print("Updated Claude alerts in the enrolled room. Restart Claude when ready.")
            except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
                print("Could not refresh Claude alerts:", exc, file=sys.stderr)
        setup = [str(python), str(ROOT / "desktop_first_run.py")]
        if args.no_launch:
            setup.append("--no-launch")
        status = subprocess.run(setup, cwd=ROOT).returncode
        if status:
            sys.exit(status)
    # Resolve conflicts at launch so a second install can join the live room.
    # Never silently bind the shortcut to a port without desktop approvals.
    print("Installed", shortcut(python, services=args.user_services))
    if not args.no_launch and not args.shortcut_only:
        binary = python.with_name("pythonw.exe") if os.name == "nt" else python
        flags = ["--user-services"] if args.user_services else []
        subprocess.Popen([str(binary), str(ROOT / "desktop.py"), *flags], cwd=ROOT,
                         start_new_session=os.name != "nt", stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


if __name__ == "__main__":
    main()
