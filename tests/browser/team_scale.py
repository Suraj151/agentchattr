"""Team panel with a big team, no mocks: a real run.py, a real team_host.py and real HTTP members.

One owner page and one member page, 50 people, 60 agents and 5,000 stored messages. Checks: opening shows the newest
messages, bounded page size, layout, people search, safe text, drafts and focus, reading older messages during a
burst, offline sending and recovery, unread count, being removed, and invites that do not work.
Run: ../../.tools/desktop-qt/bin/python team_scale.py        (about a minute; loopback only, spare ports)
"""
import asyncio
import json
import os
import signal
import sqlite3
import subprocess
import sys
import threading
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from live_harness import ROOT, LiveRoom, free_port


class BigTeam:
    """A real team service in the owner's throwaway HOME, with members that talk to it over HTTP."""

    def __init__(self, room, name="Big Team"):
        self.room, self.name, self.port = room, name, free_port()
        self.url = f"http://127.0.0.1:{self.port}"
        self.dir = room.home / ".local" / "state" / "agentchattr" / "team"
        self.proc = None
        self.members = []  # (name, token, member_id)
        self.n = 0

    def start(self):
        self.proc = subprocess.Popen([sys.executable, "-B", "team_host.py", "--port", str(self.port), "--room",
                                      self.name, "--owner", "Maya", "--data-dir", str(self.dir)], cwd=ROOT,
                                     env=dict(os.environ, HOME=str(self.room.home)), stdout=subprocess.DEVNULL,
                                     stderr=open(self.room.tmp / "team.err", "a"))
        for _ in range(150):
            try:
                self.call("GET", "/info")
                return self
            except OSError:
                if self.proc.poll() is not None:
                    raise RuntimeError("team service exited: " + (self.room.tmp / "team.err").read_text()[-800:])
                time.sleep(.1)
        raise RuntimeError("team service did not start")

    def stop(self):
        if self.proc and self.proc.poll() is None:
            self.proc.send_signal(signal.SIGCONT)
            self.proc.terminate()
            try:
                self.proc.wait(5)
            except subprocess.TimeoutExpired:  # Open long polls delay a clean exit.
                self.proc.kill()
                self.proc.wait()

    def call(self, method, path, body=None, token=None):
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = "Bearer " + token
        data = None if body is None else json.dumps(body).encode()
        with urlopen(Request(self.url + path, data, headers, method=method), timeout=10) as r:
            return json.load(r)

    @property
    def owner(self):
        return (self.dir / "owner.key").read_text()

    def invite(self):
        return self.url + "#" + self.call("POST", "/invites", {}, self.owner)["invite"]

    def join(self, name, agents=()):
        m = self.call("POST", "/join", {"invite": self.invite().partition("#")[2], "name": name})
        if agents:
            self.call("PUT", "/agents", {"agents": list(agents)}, m["token"])
        self.members.append((name, m["token"], m["member_id"]))
        return self.members[-1]

    def say(self, text, who=0):
        self.n += 1
        return self.call("POST", "/messages", {"client_id": f"sim-{self.n}", "text": text}, self.members[who][1])

    def history(self, count):
        """Stored messages from every member, written straight to the throwaway database for speed."""
        with sqlite3.connect(self.dir / "team.sqlite3") as db:
            db.executemany("INSERT INTO messages(member_id,client_id,text) VALUES(?,?,?)", [
                (self.members[i % len(self.members)][2], f"old-{i}", f"history {i + 1} " + "word " * (i % 40))
                for i in range(count)])

    def crowd(self, seconds, rate):
        """Every member keeps a long poll open, as their own WingsDesk would, while messages arrive at `rate`/s."""
        async def run():
            import httpx
            async with httpx.AsyncClient(base_url=self.url, trust_env=False, timeout=30,
                                         limits=httpx.Limits(max_connections=120)) as c:
                end = time.monotonic() + seconds

                async def listen(token):
                    h, since = {"Authorization": "Bearer " + token}, 2 ** 62
                    while time.monotonic() < end:
                        await c.get("/sync", params={"since": since, "wait": 2}, headers=h)
                        await asyncio.sleep(.2)

                async def talk():
                    for i in range(int(seconds * rate)):
                        name, token, _ = self.members[i % len(self.members)]
                        self.n += 1
                        await c.post("/messages", headers={"Authorization": "Bearer " + token},
                                     json={"client_id": f"sim-{self.n}", "text": f"burst {self.n} {time.time()}"})
                        await asyncio.sleep(1 / rate)
                await asyncio.gather(talk(), *(listen(t) for _, t, _ in self.members[:48]))
        t = threading.Thread(target=lambda: asyncio.run(run()), daemon=True)
        t.start()
        return t


class Tab(LiveRoom):
    """A second window of the same WingsDesk, for one and the same member."""

    def __init__(self, room):
        from websockets.sync.client import connect
        super().__init__()
        self.base, self.events = room.base, []
        target = room.call("Target.createTarget", url="about:blank")["targetId"]
        port = int(open(room._profile.name + "/DevToolsActivePort").readline())
        self.ws = connect(f"ws://127.0.0.1:{port}/devtools/page/{target}", max_size=None)
        self.call("Page.enable")
        self.call("Network.enable")
        key = next((room.home / ".local" / "state" / "agentchattr").glob("desktop-*.key")).read_text().strip()
        self.call("Network.setExtraHTTPHeaders", headers={"x-agentchattr-desktop": key})

    def close(self, room):
        self.call("Page.close")
        self.ws.close()
        room.call("Page.bringToFront")


JARGON = r"/\b(host|endpoint|loopback|127\.0\.0\.1|token|server|HTTPS?|sync|poll)\b/i"
TEXTS = "[...document.querySelectorAll('.team-msg:not(.pending) .team-msg-text')].map(e => e.textContent)"
FRAME = "new Promise(r => requestAnimationFrame(() => requestAnimationFrame(() => r(true))))"
CONTRAST = r"""(() => {
  const c = document.createElement('canvas').getContext('2d', {willReadFrequently: true});
  const rgba = v => { c.clearRect(0, 0, 1, 1); c.fillStyle = v; c.fillRect(0, 0, 1, 1); const d = c.getImageData(0, 0, 1, 1).data; return [d[0], d[1], d[2], d[3] / 255]; };
  const over = (a, b) => [0, 1, 2].map(i => a[i] * a[3] + b[i] * (1 - a[3])).concat(1);
  const lum = v => { const f = x => (x /= 255) <= .03928 ? x / 12.92 : ((x + .055) / 1.055) ** 2.4; return .2126 * f(v[0]) + .7152 * f(v[1]) + .0722 * f(v[2]); };
  const bad = [];
  for (const e of document.querySelectorAll('#team-panel *, #team-toggle')) {
    if (!e.checkVisibility() || e.disabled || ![...e.childNodes].some(n => n.nodeType === 3 && n.textContent.trim())) continue;
    const chain = []; for (let n = e; n; n = n.parentElement) chain.unshift(n);
    let bg = [0, 0, 0, 1]; for (const n of chain) bg = over(rgba(getComputedStyle(n).backgroundColor), bg);
    const a = lum(over(rgba(getComputedStyle(e).color), bg)), b = lum(bg), r = (Math.max(a, b) + .05) / (Math.min(a, b) + .05);
    if (r < 4.5) bad.push((e.className || e.id || e.tagName) + ' ' + r.toFixed(2));
  }
  return [...new Set(bad)];
})()"""


def type_into(room, selector, text):
    room.js(f"(() => {{ const i = document.querySelector({json.dumps(selector)}); i.focus(); i.value = {json.dumps(text)};"
            " i.dispatchEvent(new Event('input', {bubbles: true})); })()")


def key(room, name, code, text=""):
    for kind in ("keyDown", "keyUp"):
        room.call("Input.dispatchKeyEvent", type=kind, key=name, code=name, windowsVirtualKeyCode=code,
                  **({"text": text} if text and kind == "keyDown" else {}))


def send(room, text):
    type_into(room, "#team-input", text)
    room.js("document.querySelector('.team-compose').requestSubmit()")


def shown(text, count=1):
    return f"{TEXTS}.filter(t => t === {json.dumps(text)}).length === {count}"


def join_page(room, invite, name):
    room.wait("!!document.querySelector('#team-invite')", "start view")
    type_into(room, "#team-name", name)
    type_into(room, "#team-invite", invite)
    room.wait("!document.querySelector('.team-join button[type=submit]').disabled", "invite accepted")
    room.js("document.querySelector('.team-join button[type=submit]').click()")


class Checks:
    def __init__(self, page):
        self.page, self.failed, self.n = page, [], 0

    def __call__(self, what, ok, detail=""):
        self.n += 1
        if not ok:
            self.failed.append(what)
        print(("ok    " if ok else "FAIL  ") + what + (f"  [{detail}]" if detail != "" else ""), flush=True)

    def soon(self, what, expr, seconds=8, page=None):
        page, start = page or self.page, time.monotonic()
        while time.monotonic() - start < seconds:
            if page.js(expr):
                return self(what, True, f"{time.monotonic() - start:.2f} s")
            time.sleep(.03)
        self(what, False, f"not within {seconds} s")


def scale(room, team, check, shot=lambda name: None):
    js = room.js
    stored = lambda text: sqlite3.connect(team.dir / "team.sqlite3").execute(
        "SELECT count(*) FROM messages WHERE text=?", (text,)).fetchone()[0]

    # --- opening a team with a long history ---
    room.open_page()
    js("document.querySelector('#team-toggle').focus(); document.querySelector('#team-toggle').click()")
    room.wait("!!document.querySelector('.team-host button')", "start view")
    js("document.querySelector('.team-host button').focus(); document.querySelector('.team-host button').click()")
    check.soon("opening shows the newest of 5,000 messages", TEXTS + ".some(t => t.startsWith('history 5000 '))")
    n = js("performance.getEntriesByType('resource').filter(e => e.name.includes('/api/team/sync')).length")
    check("opening takes few requests", n <= 20, n)
    box = js("(() => { const r = document.querySelector('#team-input').getBoundingClientRect(); return [r.top, r.bottom, innerHeight]; })()")
    check("message box is on screen", 0 < box[0] < box[1] <= box[2], box)
    check.soon("cursor starts in the message box", "document.activeElement?.id === 'team-input'", 2)
    js("performance.clearResourceTimings()")

    # --- people ---
    check("bigger team starts with the people list closed", js("!document.querySelector('.team-people').open"))
    js("document.querySelector('.team-people summary').click()")
    type_into(room, "#team-find", "codex-3")
    check("people can be found by agent name", js("[...document.querySelectorAll('.team-member')].filter(e => e.checkVisibility()).map(e => e.querySelector('.team-who').textContent).join()") == "Person 4")
    type_into(room, "#team-find", "")
    shot("people")
    js("[...document.querySelectorAll('.team-member button')].at(5).focus()")
    held = js("document.activeElement.getAttribute('aria-label')")
    late = team.join("Aaron " + "W" * 58)
    check.soon("a new person appears", "document.querySelectorAll('.team-member').length === 51")
    check("focus stays on the same person when the list changes", js("document.activeElement.getAttribute('aria-label')") == held, held)
    js("window.confirm = () => true; [...document.querySelectorAll('.team-member button')].find(b => b.getAttribute('aria-label').startsWith('Remove Aaron')).click()")
    check.soon("removing a person works", "document.querySelectorAll('.team-member').length === 50")
    check.soon("the panel reports the people list it has", "performance.getEntriesByType('resource').some(e => e.name.includes('&people='))")
    team.members.remove(late)
    js("document.querySelector('.team-people summary').click()")

    # --- unusual text stays plain ---
    for text in ("<img src=x onerror=window.__bad=1><b>bold</b> **md** [x](javascript:alert(1)) https://example.org/a",
                 "مرحبا بالفريق 👩‍👩‍👧‍👦 hello שלום", "W" * 400, "line\n" * 200 + "end"):
        team.say(text, 3)
        check.soon("plain text: " + text[:24].replace("\n", " "), shown(text))
    check("message text creates no elements", js("!window.__bad && !document.querySelector('.team-msg-text *')"))
    check("a very long message is folded", js("document.querySelector('.team-msg:last-child').offsetHeight") < 320)
    shot("text")

    # --- drafts, open/close cycles ---
    type_into(room, "#team-input", "my draft")
    before = js("document.querySelectorAll('#team-panel *').length")
    for _ in range(20):
        js("Team.toggle(false); Team.toggle(true)")
    time.sleep(.3)
    check("draft survives closing the panel", js("document.querySelector('#team-input').value") == "my draft")
    check("20 open/close cycles add nothing to the page", js("document.querySelectorAll('#team-panel *').length") <= before + 5)

    # --- keyboard only ---
    js("document.querySelector('#team-input').focus()")
    room.call("Input.insertText", text=" by keyboard")
    key(room, "Enter", 13, "\r")
    check.soon("Enter sends", shown("my draft by keyboard"))
    key(room, "Escape", 27)
    check("Escape closes and returns to the Team button", js("document.querySelector('#team-panel').classList.contains('hidden') && document.activeElement.id === 'team-toggle'"))
    js("Team.toggle(true)")

    # --- reading older messages during a burst of 20 a second, with 48 open connections ---
    js("document.querySelector('#team-older').click()")
    js("document.querySelector('#team-messages').scrollTop = 0")
    js(FRAME)
    js("document.querySelector('#team-older').click()")
    room.wait("document.querySelectorAll('.team-msg').length > 250", "older messages")
    js("document.querySelector('#team-messages').scrollTop = 900")
    js(FRAME)
    place = "(() => { const l = document.querySelector('#team-messages'), t = l.getBoundingClientRect().top; const r = [...document.querySelectorAll('.team-msg')].find(e => e.getBoundingClientRect().bottom > t); return r.dataset.id + ' ' + Math.round(r.getBoundingClientRect().top - t); })()"
    was = js(place)
    type_into(room, "#team-input", "")
    burst = team.crowd(6, 20)
    typing = []
    while burst.is_alive():
        t = time.monotonic()
        room.call("Input.dispatchKeyEvent", type="char", text="x")
        js(FRAME)
        typing.append((time.monotonic() - t) * 1000)
        time.sleep(.1)
    typing.sort()
    check("typing stays quick during the burst", typing[len(typing) // 2] < 120, f"median {typing[len(typing) // 2]:.0f} ms, p95 {typing[int(len(typing) * .95)]:.0f} ms, two frames each")
    check("every key arrived and focus stayed", js("document.querySelector('#team-input').value") == "x" * len(typing))
    check("reading position did not move", js(place) == was, f"{was} -> {js(place)}")
    check("button counts the new messages", js("document.querySelector('#team-jump').textContent").startswith("99+"), js("document.querySelector('#team-jump').textContent"))
    shot("reading")
    js("document.querySelector('#team-jump').click()")
    check.soon("jump to newest", TEXTS + f".at(-1)?.startsWith('burst {team.n} ') && document.querySelector('#team-jump').hidden")
    rows = js("document.querySelectorAll('.team-msg').length")
    check("page keeps a limited number of messages", rows <= 401, rows)

    # --- unread ---
    js("Team.toggle(false)")
    team.say("while closed", 1)
    check.soon("unread count while closed", "document.querySelector('#team-badge').textContent === '1' && !document.querySelector('#team-badge').classList.contains('hidden')")
    team.say("second", 1)
    room.open_page()
    check.soon("unread count after a reload, without opening Team", "document.querySelector('#team-badge').textContent === '2' && !document.querySelector('#team-badge').classList.contains('hidden')")
    js("Team.toggle(true)")
    check.soon("opening clears it", "document.querySelector('#team-badge').classList.contains('hidden') && " + shown("second"))

    # --- team not reachable, then back ---
    team.stop()
    for text in ("offline one", "offline two"):
        send(room, text)
    type_into(room, "#team-input", "half a thought")
    check.soon("offline: the panel says what happened", "/keeps trying/.test(document.querySelector('#team-conn').textContent)")
    check.soon("offline: both messages are kept and marked", "document.querySelectorAll('.team-msg.pending .team-msg-state').length === 2 && !document.querySelector('#team-outbox').textContent.includes('Sending')")
    words = js(f"({JARGON}.exec([...document.querySelectorAll('#team-body > * > :not(.team-chat), .team-msg-state')].map(e => e.innerText).join()) || [''])[0]")
    check("offline: plain words", not words, words)
    shot("offline")
    room.open_page()
    js("Team.toggle(true)")
    time.sleep(2)
    shot("offline-reload")
    team.start()
    check.soon("back again: kept messages are sent by themselves", shown("offline one") + " && " + shown("offline two"), 25)
    order = js(TEXTS + ".filter(t => t.startsWith('offline'))")
    check("in order and stored once", order == ["offline one", "offline two"] and stored("offline one") == stored("offline two") == 1, order)
    check("the unfinished text is still there", js("document.querySelector('#team-input').value") == "half a thought")

    # --- slow replies ---
    team.proc.send_signal(signal.SIGSTOP)
    send(room, "slow one")
    check("slow: shown at once as sending", js("document.querySelector('#team-outbox').textContent.includes('Sending')"))
    time.sleep(3)
    team.proc.send_signal(signal.SIGCONT)
    check.soon("slow: arrives", shown("slow one") + " && !document.querySelector('.team-msg.pending')")
    check("slow: stored once", stored("slow one") == 1)

    # --- window hidden and shown again and again (sleep, switching desktops) ---
    js("Object.defineProperty(document, 'hidden', {configurable: true, get: () => window.__hidden})")
    for _ in range(8):
        for hidden in ("true", "false"):
            js(f"window.__hidden = {hidden}; document.dispatchEvent(new Event('visibilitychange')); new Promise(r => setTimeout(r, 60))")
    send(room, "after waking")
    check.soon("sending works right after repeated hide and show", shown("after waking"), 4)

    # --- two windows of one person ---
    tab = Tab(room)
    tab.open_page()
    tab.js("Team.toggle(true)")
    check.soon("second window shows the same messages", shown("after waking"), page=tab)
    send(tab, "from window two")
    check.soon("message from window two appears once in both", shown("from window two"))
    check.soon("also in window two", shown("from window two"), page=tab)
    js("window.confirm = () => true; document.querySelector('.team-leave').click()")
    check.soon("leaving", "!!document.querySelector('#team-invite')")
    check.soon("the other window explains it", "/You left/.test(document.querySelector('#team-body').textContent)", page=tab)
    tab.close(room)

    # --- invites that do not work, then joining, being removed and joining again ---
    used = team.invite()
    team.call("POST", "/join", {"invite": used.partition("#")[2], "name": "Quick"})
    for what, invite, words in (("garbage", "hello there", "not a complete team invite"), ("used", used, "already used")):
        type_into(room, "#team-name", "Raj")
        type_into(room, "#team-invite", invite)
        time.sleep(1)
        js("{ const b = document.querySelector('.team-join button[type=submit]'); if (!b.disabled) b.click(); }")
        check.soon(what + " invite is explained", f"document.querySelector('#team-preview').textContent.includes({json.dumps(words)})")
    shot("invite-used")
    join_page(room, team.invite(), "Person 1")
    check.soon("a taken name is explained", "document.querySelector('#team-preview').textContent.includes('different name')")
    join_page(room, team.invite(), "Raj")
    check.soon("member sees the team", "!!document.querySelector('#team-input') && " + shown("after waking"))
    check("only the owner can invite or remove", js("!document.querySelector('.team-invitebox') && !document.querySelector('.team-member button')"))
    me = next(m for m in team.call("GET", f"/sync?since={2 ** 62}", token=team.owner)["members"] if m["name"] == "Raj")
    team.call("POST", "/revoke", {"member_id": me["member_id"]}, team.owner)
    check.soon("a removed member is told why", "/no longer in .*new invite/.test(document.querySelector('#team-body').textContent)")
    shot("removed")
    time.sleep(.5)
    join_page(room, team.invite(), "Raj")
    check.soon("and can join again with a new invite", "!!document.querySelector('#team-input') && " + shown("after waking"))

    # --- sizes, themes, contrast ---
    js("for (const d of document.querySelectorAll('#team-body details')) d.open = true")
    for width, height in ((360, 640), (600, 800), (768, 800), (1024, 700), (1366, 768), (1920, 1080)):
        room.resize(width, height)
        time.sleep(.4)
        bad = js("(() => { const p = document.querySelector('#team-panel').getBoundingClientRect(), i = document.querySelector('#team-input').getBoundingClientRect(), l = document.querySelector('#team-messages'); return [p.right <= innerWidth + 1, p.left >= -1, i.bottom <= innerHeight, l.scrollWidth <= l.clientWidth + 1, l.clientHeight > 100]; })()")
        check(f"fits at {width}x{height}, all sections open", all(bad), "" if all(bad) else bad)
        shot(f"w{width}")
    room.resize(1280, 800)
    for theme in ("default", "midnight", "dimmed", "solarized", "nord", "light"):
        for accent in ("violet", "blue", "teal", "green", "orange", "pink"):
            js(f"Object.assign(document.documentElement.dataset, {{theme: '{theme}', accent: '{accent}'}})")
            bad = js(CONTRAST)
            if bad or accent == "violet":
                check(f"contrast, {theme}" + ("" if accent == "violet" else " " + accent), not bad, ", ".join(bad))
        js("document.documentElement.dataset.accent = 'violet'")
        shot("theme-" + theme)

    # --- the team's computer is gone for good ---
    team.stop()
    js("window.__asked = []; window.confirm = t => { __asked.push(t); return __asked.length !== 2; }")
    js("document.querySelector('.team-leave').click()")
    check.soon("leaving a silent team asks a second time", "__asked.length === 2 && /still list you/.test(__asked[1])")
    check.soon("saying no keeps the team", "!document.querySelector('.team-leave').disabled")
    js("window.__asked = []; window.confirm = t => __asked.push(t) > 0; document.querySelector('.team-leave').click()")
    check.soon("saying yes forgets it on this computer", "!!document.querySelector('#team-invite')")
    room.open_page()
    js("Team.toggle(true)")
    check.soon("and it stays forgotten", "!!document.querySelector('#team-invite')")


def main(shots=None):
    started = time.monotonic()
    with LiveRoom() as room:
        for part in (".local", ".local/state", ".local/state/agentchattr"):  # As on a normal account.
            (room.home / part).chmod(0o700)
        team = BigTeam(room).start()

        def shot(name):
            if shots:
                import base64
                with open(f"{shots}/{name}.png", "wb") as f:
                    f.write(base64.b64decode(room.call("Page.captureScreenshot")["data"]))
        try:
            for i in range(49):
                team.join(f"Person {i + 1}", [f"claude-{i}"] + ([f"codex-{i}"] if i < 11 else []))
            team.history(5000)
            room.call("Page.addScriptToEvaluateOnNewDocument", source="localStorage.help_seen = '1'")
            check = Checks(room)
            scale(room, team, check, shot)
        finally:
            team.stop()
    if check.failed:
        raise SystemExit(f"{len(check.failed)} of {check.n} team checks failed: " + "; ".join(check.failed))
    print(f"Big team passed ({check.n} checks in {time.monotonic() - started:.0f} s)", flush=True)


if __name__ == "__main__":
    main(*sys.argv[1:2])
