"""Team room end to end, no mocks: two isolated installations (host and guest, each its own temp HOME, data and
run.py) and a real team_host.py, driven through the Team panel in two headless Chromes.

Host: Team -> Host a team here -> Invite. Guest: Team -> paste invite -> name -> Join. Then: both rosters show both
people; guest shares a running agent with one toggle and the host sees guest/claude; messages flow both ways
exactly once; guest leaves and drops from the host's roster.
Run: ../../.tools/desktop-qt/bin/python team_live.py
"""
import json
import os
import subprocess
import sys
import time
from urllib.request import urlopen

from live_harness import ROOT, LiveRoom, free_port


def wait_http(url, proc, what):
    for _ in range(150):
        try:
            with urlopen(url, timeout=1) as r:
                return json.load(r)
        except OSError:
            if proc.poll() is not None:
                raise RuntimeError(what + " exited")
            time.sleep(.2)
    raise RuntimeError(what + " did not start")


def type_into(room, selector, text):
    room.js(f"(() => {{ const i = document.querySelector('{selector}'); i.focus(); i.value = {json.dumps(text)};"
            " i.dispatchEvent(new Event('input', {bubbles: true})); })()")


def texts(room, selector):
    return room.js(f"[...document.querySelectorAll('{selector}')].map(e => e.textContent)")


def main():
    with LiveRoom() as host, LiveRoom() as guest:
        port = free_port()
        team = subprocess.Popen([sys.executable, "-B", "team_host.py", "--host", "127.0.0.1", "--port", str(port),
                                 "--room", "Test Team", "--owner", "Maya"], cwd=ROOT,
                                env=dict(os.environ, HOME=str(host.home)), stdout=subprocess.DEVNULL,
                                stderr=open(host.tmp / "team.err", "w"))
        try:
            info = wait_http(f"http://127.0.0.1:{port}/info", team, "team host")
            assert info.get("room") == "Test Team", info

            host.open_page()
            host.js("Team.toggle(true)")
            host.wait("!!document.querySelector('.team-host button')", "host start view")
            host.js("document.querySelector('.team-host button').click()")
            host.wait("!!document.querySelector('#team-input')", "host joined")
            host.js("[...document.querySelectorAll('.team-invitebox button')].find(b => b.textContent.includes('Invite')).click()")
            host.wait("!!document.querySelector('.team-invite input')?.value", "invite")
            invite = host.js("document.querySelector('.team-invite input').value")

            guest.open_page()
            name, _token = guest.register("claude")
            guest.wait(f"!!document.querySelector('#status-{name}')", "guest agent pill")
            guest.js("Team.toggle(true)")
            guest.wait("!!document.querySelector('#team-invite')", "guest start view")
            type_into(guest, "#team-name", "Raj")
            type_into(guest, "#team-invite", invite)
            guest.wait("!!document.querySelector('#team-preview strong')", "invite preview")
            assert "Test Team" in guest.js("document.querySelector('#team-preview').innerText")
            guest.wait("!document.querySelector('.team-join button[type=submit]').disabled", "join enabled")
            guest.js("document.querySelector('.team-join button[type=submit]').click()")
            guest.wait("!!document.querySelector('#team-input')", "guest joined")

            for room in (host, guest):
                room.wait("(() => { const w = [...document.querySelectorAll('.team-who')].map(e => e.textContent).join(); return w.includes('Maya') && w.includes('Raj'); })()", "roster")

            # Guest shares its running agent with one toggle; the host sees Raj/<agent>.
            guest.wait("document.querySelectorAll('#team-agentlist input[type=checkbox]').length >= 1", "guest agent toggles")
            guest.js("document.querySelector('#team-agentlist input[type=checkbox]').click()")
            host.wait("[...document.querySelectorAll('.team-agent-chip')].some(e => e.textContent.startsWith('Raj/'))", "shared agent on host", tries=400)

            # Messages both ways, exactly once.
            type_into(guest, "#team-input", "hello from raj")
            guest.js("document.querySelector('.team-compose').requestSubmit()")
            host.wait("[...document.querySelectorAll('.team-msg-text')].some(e => e.textContent === 'hello from raj')", "guest -> host", tries=400)
            type_into(host, "#team-input", "hi raj")
            host.js("document.querySelector('.team-compose').requestSubmit()")
            guest.wait("[...document.querySelectorAll('.team-msg-text')].some(e => e.textContent === 'hi raj')", "host -> guest", tries=400)
            time.sleep(1)
            for room in (host, guest):
                t = texts(room, ".team-msg-text")
                assert t.count("hello from raj") == 1 and t.count("hi raj") == 1, t
                assert not room.js("document.querySelectorAll('.team-msg.pending').length"), "stuck pending"

            # Guest leaves; host roster drops Raj.
            guest.js("window.confirm = () => true; document.querySelector('.team-leave').click()")
            guest.wait("!!document.querySelector('#team-invite')", "guest left")
            host.wait("![...document.querySelectorAll('.team-who')].some(e => e.textContent.startsWith('Raj'))", "roster after leave", tries=400)
            print("Team end-to-end passed (host, invite, join, roster, shared agent, messages both ways once, leave)", flush=True)
        finally:
            team.terminate()
            try:
                team.wait(timeout=10)
            except subprocess.TimeoutExpired:
                team.kill()


if __name__ == "__main__":
    main()
