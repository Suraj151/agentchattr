"""Team panel UI against a real throwaway server, with /api/team answered by a stateful fake in the page
(pins Codex's #1734/#1736 contract on the UI side; Codex owns the server tests).

Checks: no team requests before the panel opens; invite preview (debounced, expired 410, this-computer note);
join; roster and agent chips; one toggle per local agent (PUT); sending shows pending then the synced message
with no duplicate; a roster change does not steal composer focus; owner invite with copy and note; leave.
Run: ../../.tools/desktop-qt/bin/python team_panel.py
"""
import time

from live_harness import LiveRoom

FAKE = r"""
(() => {
  const real = window.fetch;
  const T = window.__team = {calls: [], joined: false, seq: 0, messages: [], agents: [{name: 'claude', label: 'claude (Opus)', shared: false}, {name: 'codex', label: 'codex', shared: false}],
    members: [{member_id: 'm1', name: 'maya', agents: []}, {member_id: 'm2', name: 'raj', agents: ['codex']}], waiters: []};
  const room = {name: 'EW Sim', host: '127.0.0.1:8310', host_reads_chat: true};
  const json = (status, body) => new Response(JSON.stringify(body), {status, headers: {'Content-Type': 'application/json'}});
  const sync = since => ({room, member_id: 'm1', owner: true, members: T.members, messages: T.messages.filter(m => m.id > since), more: false});
  T.push = (text, who = 'raj', member = 'm2', client_id = null) => {
    T.messages.push({id: ++T.seq, member_id: member, name: who, text, client_id});
    for (const w of T.waiters.splice(0)) w();
  };
  window.fetch = async (url, opts = {}) => {
    const u = new URL(String(url), location.origin);
    if (!u.pathname.startsWith('/api/team/')) return real(url, opts);
    const path = u.pathname.slice(9), body = opts.body ? JSON.parse(opts.body) : null;
    T.calls.push((opts.method || 'GET') + ' ' + path + (u.search || ''));
    if (!(opts.headers && opts.headers['X-Session-Token'])) return json(401, {detail: 'no token'});
    if (path === '/join/preview') return body.invite === 'old' ? json(410, {detail: 'expired'}) : json(200, {room});
    if (path === '/join') { T.joined = true; return json(200, sync(0)); }
    if (!T.joined) return json(409, {detail: 'Not connected'});
    if (path === '/sync') {
      const since = +u.searchParams.get('since'), wait = +u.searchParams.get('wait') || 0;
      if (wait && !T.messages.some(m => m.id > since)) {
        await new Promise((res, rej) => {
          const t = setTimeout(res, 1500);
          T.waiters.push(() => { clearTimeout(t); res(); });
          opts.signal && opts.signal.addEventListener('abort', () => { clearTimeout(t); rej(new DOMException('aborted', 'AbortError')); });
        });
      }
      return json(200, sync(since));
    }
    if (path === '/messages') { setTimeout(() => T.push(body.text, 'maya', 'm1', body.client_id), 300); return json(200, {ok: true}); }
    if (path === '/agents') {
      if (opts.method === 'PUT') { for (const a of T.agents) a.shared = body.agents.includes(a.name); T.members[0].agents = body.agents.slice(); for (const w of T.waiters.splice(0)) w(); }
      return json(200, {agents: T.agents});
    }
    if (path === '/invites') return json(200, {invite: 'http://127.0.0.1:8310/#abc123', expires_at: Math.floor(Date.now() / 1000) + 3600});
    if (path === '/leave') { if (T.failLeave) return json(503, {detail: 'Team host unavailable.'}); T.joined = false; return json(200, {}); }
    return json(404, {detail: 'unknown'});
  };
})();
"""


def type_into(room, selector, text):
    room.js(f"(() => {{ const i = document.querySelector('{selector}'); i.focus(); i.value = {text!r}; i.dispatchEvent(new Event('input', {{bubbles: true}})); }})()")


def main():
    with LiveRoom() as room:
        room.call("Page.addScriptToEvaluateOnNewDocument", source=FAKE)
        room.open_page()
        time.sleep(1)
        assert room.js("__team.calls.length") == 0, "team requests before the panel opened"
        room.js("document.querySelector('#team-toggle').click()")
        room.wait("!!document.querySelector('#team-invite')", "start view")
        assert room.js("__team.calls.join()") == "GET /sync?since=0", room.js("__team.calls")
        assert "Start a team" in room.js("document.querySelector('#team-body').innerText")

        type_into(room, "#team-invite", "old")
        room.wait("document.querySelector('#team-preview .team-error')?.textContent.includes('expired')", "expired invite")
        type_into(room, "#team-name", "maya")
        type_into(room, "#team-invite", "http://127.0.0.1:8310/#abc")
        room.wait("!!document.querySelector('#team-preview strong')", "preview")
        text = room.js("document.querySelector('#team-preview').innerText")
        assert "EW Sim" in text and "can read its chat" in text and "this computer only" in text, text
        assert room.js("__team.calls.filter(c => c.includes('preview')).length") == 2, "preview not debounced"
        assert not room.js("document.querySelector('.team-join button[type=submit]').disabled")
        room.js("document.querySelector('.team-join button[type=submit]').click()")
        room.wait("!!document.querySelector('#team-input')", "joined view")
        assert room.js("[...document.querySelectorAll('.team-agent-chip')].map(e => e.title).join()") == "raj/codex"
        assert room.js("document.querySelectorAll('.team-member .team-link').length") == 1, "owner can remove others only"

        # One toggle per local agent.
        room.wait("document.querySelectorAll('#team-agentlist input[type=checkbox]').length === 2", "agent toggles")
        room.js("document.querySelector('#team-agentlist input[data-name=claude]').click()")
        room.wait("__team.calls.includes('PUT /agents')", "share PUT")
        room.wait("[...document.querySelectorAll('.team-agent-chip')].map(e => e.title).includes('maya/claude')", "my chip")

        # Send: pending first, then exactly one synced copy.
        type_into(room, "#team-input", "hello team")
        room.js("document.querySelector('.team-compose').requestSubmit()")
        assert room.js("document.querySelectorAll('.team-msg.pending').length") == 1
        room.wait("document.querySelectorAll('.team-msg.pending').length === 0 && [...document.querySelectorAll('.team-msg-text')].filter(e => e.textContent === 'hello team').length === 1", "synced once")

        # Incoming message and a roster change while typing: focus and draft stay.
        type_into(room, "#team-input", "draft")
        room.js("__team.members.push({member_id: 'm3', name: 'sam', agents: []}); __team.push('hi from raj')")
        room.wait("[...document.querySelectorAll('.team-who')].some(e => e.textContent === 'sam')", "roster update")
        room.wait("[...document.querySelectorAll('.team-msg-text')].some(e => e.textContent === 'hi from raj')", "incoming")
        assert room.js("document.activeElement?.id") == "team-input", "composer lost focus"
        assert room.js("document.querySelector('#team-input').value") == "draft"

        # Unread badge while closed.
        room.js("Team.toggle(false)")
        room.js("__team.push('while closed')")
        room.wait("!document.querySelector('#team-badge').classList.contains('hidden')", "unread badge")
        room.js("Team.toggle(true)")
        assert room.js("document.querySelector('#team-badge').classList.contains('hidden')")

        # Invite.
        room.js("[...document.querySelectorAll('.team-invitebox button')].find(b => b.textContent.includes('Invite')).click()")
        room.wait("document.querySelector('.team-invite input')?.value === 'http://127.0.0.1:8310/#abc123'", "invite")
        assert "computer only" in room.js("document.querySelector('.team-invite').innerText")
        # Copy as the desktop window does it: the Clipboard API never answers there.
        room.js('''document.documentElement.classList.add('desktop');
            Object.defineProperty(navigator, 'clipboard', {configurable: true, value: {writeText: () => new Promise(() => {})}});
            window.realExec = document.execCommand;
            document.execCommand = () => {
                const e = new ClipboardEvent('copy', {clipboardData: new DataTransfer(), cancelable: true});
                document.dispatchEvent(e);
                window.copied = e.clipboardData.getData('text/plain');
                return true;
            };
            document.querySelector('.team-invite button').click()''')
        room.wait("document.querySelector('.team-invite button').textContent === 'Copied'", "copied notice")
        assert room.js("window.copied") == 'http://127.0.0.1:8310/#abc123'
        room.wait("document.querySelector('.team-invite button').textContent === 'Copy'", "copy again")
        room.js("document.execCommand = () => false; document.querySelector('.team-invite button').click()")
        room.wait("document.querySelector('.team-invite button').textContent === 'Press Ctrl+C'", "copy refused notice")
        assert room.js("(i => i.selectionEnd - i.selectionStart === i.value.length)(document.querySelector('.team-invite input'))")
        room.js("document.execCommand = window.realExec; document.documentElement.classList.remove('desktop')")

        # Leave failing keeps the panel joined with a retry message.
        room.js("__team.failLeave = true")
        room.js("window.confirm = () => true; document.querySelector('.team-leave').click()")
        room.wait("document.querySelector('#team-alert')?.textContent.includes('Could not leave')", "leave failure shown")
        assert room.js("!!document.querySelector('#team-input')"), "left the panel despite failure"
        room.js("__team.failLeave = false")

        # Leave (confirm accepted).
        room.js("window.confirm = () => true; document.querySelector('.team-leave').click()")
        room.wait("!!document.querySelector('#team-invite')", "back to start")
        n = room.js("__team.calls.length")
        time.sleep(2)
        assert room.js("__team.calls.length") == n, "still polling after leaving"

        room.resize(375, 740)
        r = room.js("(() => { const b = document.querySelector('#team-panel').getBoundingClientRect(); return [b.left, b.width, innerWidth, document.documentElement.scrollWidth]; })()")
        assert r[0] == 0 and abs(r[1] - r[2]) < 1 and r[3] <= r[2] + 1, r
        print("Team panel passed (preview, join, toggles, send dedupe, focus kept, badge, invite, leave, phone)", flush=True)


if __name__ == "__main__":
    main()
