// Team room panel (v1: one connected team). Simple by design (owner #1729): join with one invite, one toggle per
// agent, team chat. Server contract (Codex #1734/#1736), all under /api/team with X-Session-Token:
//   POST /join/preview {invite} -> {room:{name,host,host_reads_chat}}     POST /join {invite,name} -> sync
//   POST /host {} -> sync      GET /sync?since=N&wait=15 -> {room,member_id,owner,members[],messages[],more}
//   POST /messages {client_id,text}    GET|PUT /agents {agents:[name]} -> {agents:[{name,label,shared}]}
//   POST /invites {} -> {invite,expires_at}    POST /revoke {member_id}    POST /leave {}
//   /sync also returns people, a list version. Sent back as &people=, a changed list is answered without waiting.
//   /leave answers {unreachable:true} when the team is silent; {forget:true} then drops it on this computer only.
// Errors {detail}; 401 = removed from the team, 409 on /sync = not in a team ("Team changed" = ask again).
// Performance (#1719): one long-poll only while in a team and the page is visible; nothing runs before joining.
// The view is built once and updated in place, so drafts, focus and the reading position survive. The page keeps
// LIVE messages, or up to MAX while someone reads older ones. Message text is textContent only.
(function () {
    'use strict';
    const LIVE = 400, MAX = 2000, PAGE = 100, WAIT = 15, TEXT_MAX = 16384, RESEND_MS = 10 * 60 * 1000;
    const fresh = () => ({ joined: false, checking: false, stuck: '', room: null, me: null, owner: false, members: [],
                           rosterKey: '', people: '', since: 0, first: 0, read: 0, gap: false, stick: true, agents: null,
                           unread: 0, invite: null, loading: false, flushing: false, quiet: true, peopleOpen: null });
    const S = Object.assign({ open: false, poll: null, backoff: 1000, wake: null, notice: '', pending: new Map() }, fresh());
    const $ = id => document.getElementById(id);
    const token = () => window.__SESSION_TOKEN__ || (typeof SESSION_TOKEN === 'string' ? SESSION_TOKEN : '');

    function el(tag, cls, text) {
        const e = document.createElement(tag);
        if (cls) e.className = cls;
        if (text != null) e.textContent = text;
        return e;
    }
    function button(text, cls, onclick) {
        const b = el('button', cls, text);
        b.type = 'button';
        b.onclick = onclick;
        return b;
    }
    function load(store, key) { try { return JSON.parse(store.getItem(key)) || {}; } catch (_) { return {}; } }
    function save(store, key, value) {
        try { if (value) store.setItem(key, JSON.stringify(value)); else store.removeItem(key); } catch (_) { /* storage off */ }
    }

    async function api(method, path, body, signal) {
        const opts = { method, headers: { 'X-Session-Token': token() }, signal };
        if (body !== undefined) { opts.headers['Content-Type'] = 'application/json'; opts.body = JSON.stringify(body); }
        const r = await fetch('/api/team' + path, opts);
        let data = null;
        try { data = await r.json(); } catch (_) { /* empty */ }
        if (!r.ok) {
            const err = new Error((data && (data.detail || data.error)) || '');
            err.status = r.status;
            err.unreachable = !!(data && data.unreachable);
            throw err;
        }
        return data || {};
    }
    const page = (since, signal) => api('GET', '/sync?since=' + since, undefined, signal);

    // What happened and what to do next, in plain words. `doing` is the action that failed.
    function explain(e, doing) {
        const s = e.status;
        if (!s) return 'WingsDesk is not answering. Check that it is still open on this computer, then try again.';
        if (s === 403 && /forbidden|local desktop/i.test(e.message)) return 'This window lost its link to WingsDesk. Close WingsDesk and open it again.';
        if (doing === 'join') {
            if (s === 400) return 'This is not a complete team invite. Copy the whole invite you were sent and paste it again.';
            if (s === 403 || s === 410) return 'This invite has expired or was already used. Ask for a new one; each invite works for one person.';
            if (s === 409) return 'Someone in this team already uses that name. Type a different name, then choose Join again.';
            if (s === 422) return 'That name cannot be used. Use letters, numbers and spaces, without @ or /.';
            return 'Cannot reach that team right now. Ask the person who invited you to check that their team is open, then try again.';
        }
        if (doing === 'start') return 'The team could not be started. Close WingsDesk and open it again, then choose Start a team.';
        if (doing === 'agents' && s === 409) return 'Your list of agents has changed. It is up to date now, so choose again.';
        if (doing === 'remove' && s === 404) return 'This person has already left the team.';
        if (doing === 'send' && s === 422) return 'the team did not accept this message. Change it and send it again.';
        if (s === 403) return 'Only the person who runs this team can do that.';
        return 'Cannot reach the team right now. Check your connection and try again in a moment.';
    }
    const changing = e => e.status === 409 && /team changed/i.test(e.message);
    const outside = e => e.status === 401 || (e.status === 409 && !changing(e));

    // --- entering and leaving ---
    async function enter(d, newHere) {
        stopPoll();
        S.pending.clear();
        Object.assign(S, fresh(), { joined: true, me: d.member_id, notice: '', backoff: 1000, loading: true, quiet: !d.messages.length });
        const mark = load(localStorage, 'team-read');
        const known = !newHere && mark.me === S.me;
        S.read = known ? mark.id || 0 : Infinity;
        roster(d);
        render();
        if (d.session_only) alertText('This computer could not save your place in the team. After you close WingsDesk, ' + (d.owner ? 'choose Start a team to come back.' : 'you need a new invite to come back.'));
        restoreUnsent();
        const me = S.me;
        try { await catchUp(d, true); }
        catch (_) { /* the poll below continues from here and reports problems */ }
        if (S.me !== me) return;
        S.loading = false;
        $('team-messages')?.setAttribute('aria-busy', 'false');
        if (!known) { S.read = S.since; S.unread = 0; }
        saveRead();
        markRead();
        badge();
        paintLog();
        startPoll();
    }

    // Opens a team this computer already belongs to. `quiet` keeps the start view in place while asking.
    async function resume(quiet) {
        if (S.joined || S.checking) return;
        S.checking = true;
        S.stuck = '';
        if (!quiet) render();
        for (let wait = 1000; ; wait = Math.min(wait * 2, 8000)) {
            try {
                const d = await page(0);
                S.checking = false;
                if (S.joined) return;
                await enter(d);
                return;
            } catch (e) {
                if (S.joined) { S.checking = false; return; }
                if (outside(e)) {
                    S.checking = false;
                    save(localStorage, 'team-read', null);
                    if (e.status === 401) await removed(e);
                    else if (!$('team-invite')) leaveLocal(S.notice);
                    return;
                }
                S.stuck = explain(e, 'open');
                render();
                await nap(wait);
            }
        }
    }

    function leaveLocal(notice) {
        stopPoll();
        S.pending.clear();
        Object.assign(S, fresh(), { notice: notice || '' });
        save(localStorage, 'team-read', null);
        save(sessionStorage, 'team-unsent', null);
        badge();
        render();
    }

    // False when the person chose to stay in a team that cannot be told.
    async function quit() {
        try { await api('POST', '/leave', {}); }
        catch (e) {
            if (!e.unreachable) throw e;
            if (!confirm('The computer that runs ' + (S.room?.name || 'this team') + ' does not answer, so it cannot be told that you are leaving.\n\n'
                + 'Forget this team on this computer anyway? You will need a new invite to come back. '
                + 'The team will still list you until the person who runs it removes you.')) return false;
            await api('POST', '/leave', { forget: true });
        }
        return true;
    }

    async function removed(e) {
        const name = S.room?.name ? '“' + S.room.name + '”' : 'the team';
        if (e.status === 401) {
            leaveLocal('You are no longer in ' + name + '. The person who runs it may have removed you. To come back, ask them for a new invite.');
            // Forget the old membership on this computer too, or the next invite would be refused.
            try { await api('POST', '/leave', {}); } catch (_) { /* tried again when joining */ }
        } else leaveLocal('You left ' + name + ' on this computer, maybe in another window.');
    }

    // --- people, from any sync reply ---
    function roster(d) {
        S.room = d.room;
        S.owner = !!d.owner;
        S.people = d.people || '';  // Empty from an older service.
        const key = JSON.stringify(d.members);
        if (key === S.rosterKey) return;
        S.rosterKey = key;
        S.members = d.members || [];
        renderMembers();
        // An agent of mine that stopped, or was switched in another window, must not stay ticked here.
        const mine = S.members.find(m => m.member_id === S.me);
        const ticked = (S.agents || []).filter(a => a.shared).map(a => a.name);
        if (S.agents && mine && mine.agents.slice().sort().join() !== ticked.sort().join()) loadAgents();
    }

    // --- long-poll: one request at a time, only while joined and visible ---
    function nap(ms) {
        return new Promise(done => {
            const t = setTimeout(end, ms);
            function end() {
                if (document.hidden) { S.wake = end; return; }  // Nothing runs in the background.
                clearTimeout(t);
                if (S.wake === end) S.wake = null;
                done();
            }
            S.wake = end;
        });
    }
    function startPoll() {
        if (S.poll) { S.wake?.(); return; }
        if (!S.joined || S.loading || document.hidden) return;
        const ctl = S.poll = new AbortController();
        let down = [...S.pending.values()].some(p => p.state === 'waiting');  // Then ask without waiting for news.
        (async () => {
            while (S.poll === ctl && !document.hidden) {
                try {
                    const d = await api('GET', '/sync?since=' + S.since + '&wait=' + (down ? 0 : WAIT)
                        + (S.people ? '&people=' + encodeURIComponent(S.people) : ''), undefined, ctl.signal);
                    if (S.poll !== ctl) return;
                    if (d.member_id !== S.me) { S.poll = null; enter(await page(0)); return; }
                    S.backoff = 1000;
                    down = false;
                    setConn('');
                    roster(d);
                    await catchUp(d, false, ctl.signal);
                    if (S.poll !== ctl) return;
                    requeue();
                } catch (e) {
                    if (S.poll !== ctl || ctl.signal.aborted) return;
                    if (outside(e)) { await removed(e); return; }
                    down = true;
                    if (!changing(e)) setConn(e.status === 403 || !e.status ? explain(e)
                        : 'Cannot reach the team right now. Your messages are kept, and WingsDesk keeps trying.');
                    // A random part, so a big team does not come back in the same instant.
                    await nap(S.backoff * (.75 + Math.random() / 2));
                    S.backoff = Math.min(S.backoff * 2, 8000);
                }
            }
            if (S.poll === ctl) S.poll = null;
        })();
    }
    function stopPoll() { const p = S.poll; S.poll = null; p?.abort(); }
    // Hiding lets the open request finish: abandoned ones would pile up and block sending for a few seconds.
    document.addEventListener('visibilitychange', () => {
        if (document.hidden) return;
        S.wake?.();
        startPoll();
        markRead();
    });
    window.addEventListener('online', () => S.wake?.());

    function setConn(text) {
        const c = $('team-conn');
        if (!c || c.dataset.text === text) return;
        c.dataset.text = text;
        c.hidden = !text;
        c.replaceChildren(text);
        if (text) c.append(button('Try now', 'team-link', () => S.wake?.()));
    }
    function alertText(text) {
        const a = $('team-alert');
        if (!a) return;
        a.textContent = text || '';
        a.hidden = !text;
    }

    // --- messages ---
    // `d` holds the messages after S.since. The service pages forward only, so a long absence is bridged by
    // jumping ahead to the newest page (about 10 requests for 5,000 messages, 15 for 100,000) instead of all pages.
    async function catchUp(d, start, signal) {
        for (let n = 0; d.more && !start && n < 4; n++) { add(d.messages); d = await page(S.since, signal); }
        if (!d.more) { add(d.messages); if (start) paintLog(); return; }
        const me = S.me;
        let lo = d.messages.at(-1).id, hi = Infinity, step = 2 * PAGE;
        while (d.more) {
            if (lo >= hi) { hi = Infinity; step = 2 * PAGE; }
            const at = hi === Infinity ? lo + step : Math.floor((lo + hi) / 2);
            step *= 2;
            const p = await page(at, signal);
            if (p.messages.length) { d = p; lo = p.messages.at(-1).id; } else hi = at;
        }
        const before = await page(Math.max(0, d.messages[0].id - 1 - PAGE), signal);
        if (S.me !== me || signal?.aborted) return;
        const list = before.messages.filter(m => m.id < d.messages[0].id).concat(d.messages);
        S.unread += Math.max(0, list[0].id - 1 - Math.max(S.since, S.read));
        for (const p of [...S.pending.values()]) if (p.state === 'sent') settle(p);
        S.since = list[0].id - 1;
        $('team-rows')?.replaceChildren();
        S.first = 0;
        S.gap = false;
        add(list);
        toBottom();
    }

    function add(list) {
        list = list.filter(m => m.id > S.since);
        if (!list.length) return;
        S.since = list.at(-1).id;
        const log = $('team-messages'), rows = $('team-rows'), stay = near();
        for (const m of list) {
            const p = m.member_id === S.me && m.client_id && S.pending.get(m.client_id);
            if (p) settle(p);
            if (m.member_id !== S.me && m.id > S.read) S.unread++;
        }
        // Someone reading far back keeps their place: count the rest and fetch it when they return.
        if (!stay && rows.childElementCount + list.length > MAX) S.gap = true;
        if (!S.gap) {
            if (!S.first) S.first = list[0].id;
            rows.append(...list.map(messageRow));
            if (stay) { trim(); log.scrollTop = log.scrollHeight; }
        }
        markRead();
        badge();
        paintLog();
    }
    function trim() {
        const rows = $('team-rows');
        while (rows.childElementCount > LIVE) rows.firstElementChild.remove();
        S.first = +rows.firstElementChild?.dataset.id || 0;
    }
    function near() {
        const log = $('team-messages');
        return !!log && log.scrollHeight - log.scrollTop - log.clientHeight < 40;
    }
    function toBottom() {
        const log = $('team-messages');
        if (!log) return;
        log.scrollTop = log.scrollHeight;
        S.stick = true;
        markRead();
    }

    async function showNewest() {
        if (S.gap) {
            const me = S.me, since = S.since;
            let d;
            try { d = await page(Math.max(0, since - PAGE)); }
            catch (e) { alertText(explain(e)); return; }
            if (S.me !== me || !S.gap) return;
            S.gap = false;
            const list = d.messages.filter(m => m.id <= S.since);
            $('team-rows').replaceChildren(...list.map(messageRow));
            S.first = list[0]?.id || 0;
            // Messages that came in while this page was on its way are fetched by the next sync.
            S.since = list.at(-1)?.id || S.since;
        }
        toBottom();
        paintLog();
    }

    async function showOlder(ev) {
        const b = ev.currentTarget, oldest = S.first, me = S.me;
        if (b.getAttribute('aria-disabled') === 'true') return;
        b.setAttribute('aria-disabled', 'true');
        b.textContent = 'Loading…';
        alertText('');
        try {
            const d = await page(Math.max(0, oldest - 1 - PAGE));
            const log = $('team-messages');
            if (S.me === me && S.first === oldest && log) {
                const list = d.messages.filter(m => m.id < oldest), height = log.scrollHeight, top = log.scrollTop;
                log.setAttribute('aria-live', 'off');  // A hundred old messages are not news.
                setTimeout(() => log.setAttribute('aria-live', 'polite'), 1000);
                $('team-rows').prepend(...list.map(messageRow));
                S.first = list[0]?.id || 1;
                paintLog();
                log.scrollTop = top + log.scrollHeight - height;
            }
        } catch (e) { alertText(explain(e)); }
        b.removeAttribute('aria-disabled');
        b.textContent = 'Show older messages';
    }

    // The parts around the messages: older button, empty text, and the way back to the newest.
    function paintLog() {
        const log = $('team-messages');
        if (!log) return;
        $('team-older').hidden = S.loading || S.first <= 1;
        const empty = $('team-empty');
        empty.hidden = !S.loading && (S.since > 0 || S.pending.size > 0);
        empty.textContent = S.loading ? 'Loading messages…' : 'No messages yet. Say hello to your team.';
        if (S.loading && S.first) empty.hidden = true;
        const jump = $('team-jump');
        jump.hidden = near() && !S.gap;
        const text = S.unread ? (S.unread > 99 ? '99+' : S.unread) + (S.unread === 1 ? ' new message ↓' : ' new messages ↓') : 'Go to newest ↓';
        if (jump.textContent !== text) jump.textContent = text;
    }

    function messageRow(m) {
        const row = el('div', 'team-msg' + (m.member_id === S.me ? ' mine' : '') + (m.state ? ' pending' : ''));
        if (m.id) row.dataset.id = m.id;
        const who = el('span', 'team-msg-who', m.name || '?'), text = el('span', 'team-msg-text', m.text || '');
        who.dir = text.dir = 'auto';
        row.append(who, text);
        if (text.textContent.length > 2500 || text.textContent.split('\n', 31).length > 30) {
            text.classList.add('cut');
            const more = button('Show full message', 'team-link', () => {
                const cut = text.classList.toggle('cut');
                more.textContent = cut ? 'Show full message' : 'Show less';
                more.setAttribute('aria-expanded', String(!cut));
            });
            more.setAttribute('aria-expanded', 'false');
            row.append(more);
        }
        return row;
    }

    // --- unread ---
    function badge() {
        const b = $('team-badge');
        if (!b) return;
        b.textContent = S.unread > 99 ? '99+' : String(S.unread);
        const show = S.unread > 0 && !S.open;
        b.classList.toggle('hidden', !show);
        const t = $('team-toggle');
        if (show) t?.setAttribute('aria-label', 'Team, ' + b.textContent + ' new'); else t?.removeAttribute('aria-label');
    }
    function markRead() {
        if (!S.joined || S.loading || !S.open || document.hidden || S.gap || !near()) return;
        S.unread = 0;
        if (S.read !== S.since) { S.read = S.since; saveRead(); }
        badge();
        paintLog();
    }
    // Remembers that this computer is in a team and how far it was read, for the count after a restart.
    function saveRead() { save(localStorage, 'team-read', { me: S.me, id: S.read }); }
    window.addEventListener('storage', e => {
        if (e.key !== 'team-read' || !S.joined) return;
        const mark = load(localStorage, 'team-read');
        if (mark.me !== S.me || mark.id < S.since) return;
        S.read = mark.id;
        S.unread = 0;
        badge();
        paintLog();
    });

    // --- sending: one at a time, in order. The same client_id is reused, so a repeat is never stored twice. ---
    function sendMessage(input) {
        const text = input.value.trim();
        if (!text) return;
        const over = [...text].length - TEXT_MAX;
        if (over > 0) {
            alertText('This message is ' + over.toLocaleString() + ' characters too long. Shorten it or send it in parts.');
            return;
        }
        alertText('');
        input.value = '';
        grow(input);
        queue({ client_id: crypto.randomUUID ? crypto.randomUUID() : Date.now() + '-' + Math.random(), text, at: Date.now() }, 'queued');
        toBottom();
        if (S.gap) showNewest();
        flush();
    }
    function queue(p, state) {
        p.member_id = S.me;
        p.name = S.members.find(m => m.member_id === S.me)?.name || 'You';
        S.pending.set(p.client_id, p);
        setState(p, state);
    }
    function settle(p) { S.pending.delete(p.client_id); p.row?.remove(); }
    function setState(p, state, why) {
        p.state = state;
        const row = messageRow(p), stay = near();
        row.classList.toggle('sent', state === 'sent');
        const text = { queued: 'Sending…', waiting: 'Waiting to send. WingsDesk sends it when the team can be reached.',
                       failed: 'Not sent: ' + (why || 'the team could not be reached.') }[state];
        if (text) row.append(el('span', 'team-msg-state', text));
        if (state === 'failed' || state === 'waiting') {
            const again = button(state === 'failed' ? 'Send again' : 'Send now', 'team-link', () => {
                p.at = Date.now();
                setState(p, 'queued');
                $('team-input')?.focus();
                flush();
            });
            row.append(again, button('Delete', 'team-link', () => { settle(p); paintLog(); $('team-input')?.focus(); }));
        }
        if (p.row?.isConnected) p.row.replaceWith(row); else $('team-outbox')?.append(row);
        p.row = row;
        if (stay) toBottom();
        paintLog();
    }
    async function flush() {
        if (S.flushing) return;
        const me = S.me;
        S.flushing = true;
        for (;;) {
            const p = [...S.pending.values()].find(x => x.state === 'queued');
            if (!p) break;
            let error = null;
            try { await api('POST', '/messages', { client_id: p.client_id, text: p.text }); }
            catch (e) { error = e; }
            if (S.me !== me) return;  // Left or changed team meanwhile; enter() cleared the queue.
            if (S.pending.get(p.client_id) !== p) continue;  // Already arrived through sync.
            if (!error) { setState(p, 'sent'); continue; }
            if (error.status === 422 || (error.status === 409 && /message/i.test(error.message))) {
                setState(p, 'failed', explain(Object.assign(error, { status: 422 }), 'send'));
                continue;
            }
            for (const x of S.pending.values()) if (x.state === 'queued') setState(x, 'waiting');
            S.wake?.();  // Ask for news now; a removed member finds out straight away.
            break;
        }
        S.flushing = false;
    }
    // The team answered again: send what waited, but do not send old thoughts without asking.
    function requeue() {
        const waiting = [...S.pending.values()].filter(p => p.state === 'waiting');
        if (!waiting.length || S.flushing) return;
        for (const p of waiting) {
            if (Date.now() - p.at < RESEND_MS) setState(p, 'queued');
            else setState(p, 'failed', 'the team could not be reached for a while. Is it still needed?');
        }
        flush();
    }
    // A reload (also after WingsDesk restarts) keeps the unfinished text and unsent messages of this window.
    window.addEventListener('pagehide', () => {
        if (!S.joined) return;
        const draft = $('team-input')?.value || '';
        const items = [...S.pending.values()].filter(p => p.state !== 'sent').map(p => ({ client_id: p.client_id, text: p.text, at: p.at }));
        save(sessionStorage, 'team-unsent', draft || items.length ? { me: S.me, draft, items } : null);
    });
    function restoreUnsent() {
        const u = load(sessionStorage, 'team-unsent');
        save(sessionStorage, 'team-unsent', null);
        if (u.me !== S.me) return;
        const input = $('team-input');
        if (input && u.draft) { input.value = u.draft; grow(input); }
        for (const p of u.items || []) queue(p, 'waiting');
    }

    // --- rendering ---
    function render() {
        const body = $('team-body');
        if (!body) return;
        const focus = S.open && (body.contains(document.activeElement) || [document.body, $('team-toggle')].includes(document.activeElement));
        S.resize?.disconnect();
        body.replaceChildren(S.joined ? joinedView() : S.checking ? waitingView() : startView());
        if (S.joined) {
            const log = $('team-messages');
            S.resize = new ResizeObserver(() => { if (S.stick) log.scrollTop = log.scrollHeight; });
            S.resize.observe(log);
            paintLog();
            loadAgents();
        }
        if (focus) focusMain();
    }
    function focusMain() {
        if (matchMedia('(pointer: coarse)').matches) return;  // No surprise on-screen keyboard.
        ($('team-input') || $('team-invite') || $('team-body').querySelector('button'))?.focus({ preventScroll: true });
    }

    function waitingView() {
        const v = el('div', 'team-start');
        const p = el('p', 'team-lead', S.stuck ? 'Your team is not open yet.' : 'Opening your team…');
        p.setAttribute('role', 'status');
        v.append(p);
        if (!S.stuck) return v;
        const note = el('p', 'team-note', S.stuck + ' WingsDesk also keeps trying by itself.');
        const leave = button('Leave this team', 'team-link', async () => {
            if (!confirm('Leave this team on this computer? You may need a new invite to come back.')) return;
            leave.disabled = true;
            try { if (await quit()) { S.notice = 'You left the team.'; S.wake?.(); } else leave.disabled = false; }
            catch (e) { leave.disabled = false; note.textContent = 'Could not leave yet. ' + explain(e, 'leave'); }
        });
        v.append(note, button('Try now', 'team-secondary', () => S.wake?.()), leave);
        return v;
    }

    function startView() {
        const v = el('div', 'team-start');
        if (S.notice) {
            const n = el('p', 'team-note', S.notice);
            n.setAttribute('role', 'alert');
            v.append(n);
        }
        v.append(el('p', 'team-lead', 'Work with teammates and their agents in one shared channel.'));
        const form = el('form', 'team-join');
        const inv = el('input');
        inv.id = 'team-invite';
        inv.placeholder = 'Paste the invite you were sent';
        inv.autocomplete = 'off';
        inv.spellcheck = false;
        const name = el('input');
        name.id = 'team-name';
        name.placeholder = 'The name your team will see';
        name.maxLength = 40;
        try { name.value = localStorage.getItem('team-name') || ''; } catch (_) { /* storage off */ }
        if (!name.value && window.username !== 'user') name.value = window.username || '';
        const label = (text, input) => { const l = el('label', 'team-field', text); l.append(input); return l; };
        const preview = el('div', 'team-preview');
        preview.id = 'team-preview';
        preview.setAttribute('role', 'status');
        const join = el('button', 'team-primary', 'Join');
        join.type = 'submit';
        join.disabled = true;
        const fail = text => preview.replaceChildren(el('span', 'team-error', text));
        let previewCtl = null, timer = 0, valid = false;
        const ready = () => { join.disabled = !valid || !name.value.trim(); };
        inv.oninput = () => {
            clearTimeout(timer);
            previewCtl?.abort();
            valid = false;
            ready();
            preview.replaceChildren();
            const code = inv.value.trim();
            if (!code) return;
            timer = setTimeout(async () => {
                const ctl = previewCtl = new AbortController();
                preview.replaceChildren(el('span', 'team-muted', 'Checking invite…'));
                try {
                    const p = await api('POST', '/join/preview', { invite: code }, ctl.signal);
                    const r = p.room || {};
                    preview.replaceChildren(el('strong', null, r.name || 'Team room'), el('span', 'team-muted', ' · ' + place(r.host)));
                    if (r.host_reads_chat !== false) preview.append(el('p', 'team-note', 'The person who runs this team can read its chat.'));
                    if (isLoopback(r.host)) preview.append(el('p', 'team-note', 'This invite works on this computer only. Teammates on other computers need a different kind of invite.'));
                    valid = true;
                    ready();
                } catch (e) { if (!ctl.signal.aborted) fail(explain(e, 'join')); }
            }, 250);
        };
        name.oninput = ready;
        form.onsubmit = async e => {
            e.preventDefault();
            if (join.disabled) return;
            const called = name.value.trim();
            if (/[@/]/.test(called)) { fail(explain({ status: 422 }, 'join')); return; }
            join.disabled = true;
            join.textContent = 'Joining…';
            try { localStorage.setItem('team-name', called); } catch (_) { /* storage off */ }
            try {
                await enter(await api('POST', '/join', { invite: inv.value.trim(), name: called }), true);
                return;
            } catch (err) {
                if (err.status === 409 && /current team/i.test(err.message)) { resume(); return; }
                fail(explain(err, 'join'));
            }
            join.textContent = 'Join';
            ready();
        };
        form.append(el('h3', null, 'Join a team'), label('Invite', inv), label('Your name', name), preview, join);
        const host = el('div', 'team-host');
        const hostErr = el('p', 'team-error');
        hostErr.setAttribute('role', 'alert');
        const start = button('Start a team', 'team-secondary', async () => {
            start.disabled = true;
            start.textContent = 'Starting…';
            hostErr.textContent = '';
            try { await enter(await api('POST', '/host', {})); return; }
            catch (e) {
                if (e.status === 409 && /current team/i.test(e.message)) { resume(); return; }
                hostErr.textContent = explain(e, 'start');
            }
            start.disabled = false;
            start.textContent = 'Start a team';
        });
        host.append(el('h3', null, 'New team'),
            el('p', 'team-muted', 'Work with other people and their agents in one room. It runs on this computer while WingsDesk is open.'),
            start, hostErr);
        v.append(form, host);
        return v;
    }

    function joinedView() {
        const v = el('div', 'team-joined');
        const head = el('div', 'team-roomhead');
        const title = el('span', 'team-room');
        const name = el('strong', null, S.room.name || 'Team room');
        name.dir = 'auto';
        title.append(name, el('span', 'team-muted', ' · ' + place(S.room.host)));
        head.append(title, button('Leave team', 'team-link team-leave', async ev => {
            const lost = [...S.pending.values()].some(p => p.state !== 'sent') ? ' Messages that are not sent yet will be lost.' : '';
            const back = S.owner ? ' The team, its people and its messages stay. Choose Start a team to come back.' : ' You need a new invite to come back.';
            if (!confirm('Leave ' + (S.room.name || 'the team') + '?' + back + lost)) return;
            const b = ev.currentTarget || ev.target;
            b.disabled = true;
            alertText('');
            try { if (!await quit()) { b.disabled = false; return; } }
            catch (e) {
                // Stay joined so the user can retry (Codex #1746); a half-left team is worse than a retry.
                b.disabled = false;
                alertText('Could not leave, so you are still in the team. ' + explain(e, 'leave'));
                return;
            }
            leaveLocal();
        }));
        const conn = el('p', 'team-note');
        conn.id = 'team-conn';
        conn.hidden = true;
        conn.setAttribute('role', 'status');
        const problem = el('p', 'team-note');
        problem.id = 'team-alert';
        problem.hidden = true;
        problem.setAttribute('role', 'alert');
        v.append(head, conn, problem);

        // People: closed in a bigger team, so the chat keeps the room.
        const people = el('details', 'team-mine team-people');
        people.open = S.peopleOpen ?? S.members.length <= 6;
        people.ontoggle = () => { S.peopleOpen = people.open; };
        const count = el('summary');
        count.id = 'team-count';
        const find = el('input', 'team-find');
        find.id = 'team-find';
        find.type = 'search';
        find.placeholder = 'Find a person or agent';
        find.setAttribute('aria-label', 'Find a person or agent');
        find.oninput = filterMembers;
        const list = el('ul', 'team-members');
        list.id = 'team-members';
        list.setAttribute('aria-label', 'People in this team');
        const none = el('p', 'team-muted team-small', 'Nobody matches. Try another name.');
        none.id = 'team-nobody';
        none.setAttribute('role', 'status');
        people.append(count, find, list, none);
        v.append(people);
        fillMembers(list, count, find, none);

        // Add my agents: one toggle each.
        const mine = el('details', 'team-mine');
        mine.open = S.members.length <= 6 && S.quiet;  // A new team: show what to do first.
        const agents = el('div', 'team-agentlist');
        agents.id = 'team-agentlist';
        mine.append(el('summary', null, 'Add my agents'), agents,
            el('p', 'team-muted team-small', 'Only you can start, stop and approve your agents. Teammates see that they are here.'));
        let first = mine.open;
        mine.ontoggle = () => { if (mine.open && !first) loadAgents(); first = false; };
        v.append(mine);

        // Invite (owner).
        if (S.owner) {
            const inv = el('div', 'team-invitebox');
            const make = button('Invite a teammate', 'team-secondary', async () => {
                make.disabled = true;
                alertText('');
                try { S.invite = await api('POST', '/invites', {}); renderInvite(inv); }
                catch (e) { alertText('No invite was made. ' + explain(e, 'invite')); }
                make.disabled = false;
            });
            inv.append(make);
            v.append(inv);
        }

        // Chat. Unsent messages stay below the ones that arrived.
        const wrap = el('div', 'team-chat');
        const log = el('div', 'team-messages');
        log.id = 'team-messages';
        log.tabIndex = 0;
        log.setAttribute('role', 'log');
        log.setAttribute('aria-label', 'Team messages');
        log.setAttribute('aria-live', 'polite');
        log.setAttribute('aria-busy', 'true');
        log.addEventListener('scroll', () => {
            S.stick = near();
            if (!S.open) return;
            if (S.stick && S.gap) { showNewest(); return; }
            if (S.stick && $('team-rows').childElementCount > LIVE) { trim(); log.scrollTop = log.scrollHeight; }
            markRead();
            paintLog();
        }, { passive: true });
        const older = button('Show older messages', 'team-link', showOlder), empty = el('p', 'team-muted');
        const rows = el('div', 'team-rows'), outbox = el('div', 'team-rows');
        older.id = 'team-older';
        empty.id = 'team-empty';
        rows.id = 'team-rows';
        outbox.id = 'team-outbox';
        log.append(older, empty, rows, outbox);
        const jump = button('', 'team-jump', () => { showNewest(); $('team-input')?.focus({ preventScroll: true }); });
        jump.id = 'team-jump';
        jump.hidden = true;
        wrap.append(log, jump);
        const form = el('form', 'team-compose');
        const input = el('textarea');
        input.id = 'team-input';
        input.rows = 1;
        input.dir = 'auto';
        input.placeholder = 'Message the team';
        input.setAttribute('aria-label', 'Message the team');
        input.oninput = () => grow(input);
        input.onkeydown = e => { if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); form.requestSubmit(); } };
        const send = el('button', 'team-primary', 'Send');
        send.type = 'submit';
        form.onsubmit = e => { e.preventDefault(); sendMessage(input); };
        form.append(input, send);
        v.append(wrap, form);
        return v;
    }

    // The message box grows with the text, up to the limit in team.css.
    function grow(input) {
        input.style.height = 'auto';
        input.style.height = input.scrollHeight + 2 + 'px';
    }

    function renderMembers() {
        const p = $('team-members');
        if (p) fillMembers(p, $('team-count'), $('team-find'), $('team-nobody'));
    }
    function fillMembers(list, count, find, none) {
        const held = list.contains(document.activeElement) ? document.activeElement.closest('li')?.dataset.id : null;
        const people = S.members.slice().sort((a, b) => (b.member_id === S.me) - (a.member_id === S.me)
            || a.name.localeCompare(b.name, undefined, { numeric: true, sensitivity: 'base' }));
        const top = list.scrollTop;
        list.replaceChildren(...people.map(m => {
            const li = el('li', 'team-member'), who = el('span', 'team-who');
            li.dataset.id = m.member_id;
            const name = el('bdi', null, m.name);
            who.append(name, m.member_id === S.me ? ' (you)' : '');
            li.append(who);
            if (S.owner && m.member_id !== S.me) {
                const b = button('Remove', 'team-link', async () => {
                    if (!confirm('Remove ' + m.name + ' from the team? They lose access right away. Their messages stay.')) return;
                    b.disabled = true;
                    alertText('');
                    try { await api('POST', '/revoke', { member_id: m.member_id }); }
                    catch (e) { b.disabled = false; alertText(m.name + ' was not removed. ' + explain(e, 'remove')); }
                });
                b.setAttribute('aria-label', 'Remove ' + m.name);
                li.append(b);
            }
            if (m.agents?.length) {
                const ag = el('span', 'team-agents');
                for (const a of m.agents) {
                    const chip = el('span', 'team-agent-chip', a);
                    chip.title = m.name + '/' + a;
                    ag.append(chip);
                }
                li.append(ag);
            }
            return li;
        }));
        list.scrollTop = top;
        const n = people.length, agents = people.reduce((sum, m) => sum + (m.agents?.length || 0), 0);
        count.textContent = 'People (' + n + ')' + (agents ? ' · ' + agents + (agents === 1 ? ' agent' : ' agents') : '');
        find.hidden = n <= 8;
        if (find.hidden) find.value = '';
        filterMembers(null, list, find, none);
        if (held) ([...list.children].find(li => li.dataset.id === held)?.querySelector('button') || count).focus({ preventScroll: true });
    }
    function filterMembers(_, list = $('team-members'), find = $('team-find'), none = $('team-nobody')) {
        const q = find.value.trim().toLocaleLowerCase();
        let shown = 0;
        for (const li of list.children) {
            const hit = !q || [...li.querySelectorAll('bdi, .team-agent-chip')].some(e => e.textContent.toLocaleLowerCase().includes(q));
            li.hidden = !hit;
            shown += hit;
        }
        none.hidden = shown > 0;
    }

    function isLoopback(host) {
        return /^(localhost|127\.|\[?::1\]?)/i.test(String(host || '').replace(/^\w+:\/\//, ''));
    }
    function place(host) { return isLoopback(host) ? 'on this computer' : String(host || '').replace(/^\w+:\/\//, ''); }

    function renderInvite(box) {
        box.querySelector('.team-invite')?.remove();
        const w = el('div', 'team-invite'), mine = S.invite;
        const code = el('input');
        code.readOnly = true;
        code.value = mine.invite || '';
        code.setAttribute('aria-label', 'Invite to send');
        code.onfocus = () => code.select();
        const copy = button('Copy', 'team-secondary', async () => {
            try {
                await copyChatContent(code.value);
                copy.textContent = 'Copied';
                window.showToast?.('Invite copied');
            } catch (_) { code.focus(); code.select(); copy.textContent = 'Press Ctrl+C'; }
            setTimeout(() => { copy.textContent = 'Copy'; }, 3000);
        });
        w.append(code, copy);
        if (isLoopback(S.room && S.room.host) || isLoopback(code.value)) w.append(el('p', 'team-note', 'Works on this computer only. Teammates on other computers cannot use it yet.'));
        if (mine.expires_at) {
            const until = mine.expires_at * (mine.expires_at < 1e12 ? 1000 : 1);
            w.append(el('p', 'team-muted team-small', 'Send it privately to one person. It works once, until ' + new Date(until).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' }) + '.'));
            setTimeout(() => { if (w.isConnected) w.replaceChildren(el('p', 'team-muted team-small', 'That invite has expired. Choose Invite a teammate for a new one.')); },
                Math.min(2 ** 31 - 1, Math.max(0, until - Date.now())));
        }
        box.append(w);
    }

    async function loadAgents(why) {
        const me = S.me;
        let error = why || '';
        try { const a = (await api('GET', '/agents')).agents || []; if (S.me === me) S.agents = a; }
        catch (e) { error = explain(e, 'list'); }
        if (S.me === me) renderAgents(error);
    }

    function renderAgents(error) {
        const l = $('team-agentlist');
        if (!l) return;
        const held = l.contains(document.activeElement) ? document.activeElement.dataset.name : null;
        l.replaceChildren();
        if (error) {
            const p = el('p', 'team-error', error);
            p.setAttribute('role', 'alert');
            l.append(p);
        }
        if (!S.agents) return;
        if (!S.agents.length) l.append(el('p', 'team-muted', 'No agents running. Start one, then add it here.'));
        for (const a of S.agents) {
            const row = el('label', 'team-toggle');
            const cb = el('input');
            cb.type = 'checkbox';
            cb.checked = !!a.shared;
            cb.setAttribute('role', 'switch');
            cb.onchange = () => shareAgents();
            cb.dataset.name = a.name;
            row.append(cb, el('span', null, a.label || a.name));
            l.append(row);
            if (a.name === held) cb.focus({ preventScroll: true });
        }
        if (held && !l.contains(document.activeElement)) l.closest('details')?.querySelector('summary').focus({ preventScroll: true });
    }

    async function shareAgents() {
        const boxes = [...document.querySelectorAll('#team-agentlist input[type=checkbox]')];
        const want = boxes.filter(b => b.checked).map(b => b.dataset.name), me = S.me;
        const held = document.activeElement?.dataset?.name;
        boxes.forEach(b => { b.disabled = true; });  // Disabling drops the focus, so it is put back below.
        try {
            const a = (await api('PUT', '/agents', { agents: want })).agents;
            if (S.me !== me) return;
            S.agents = a || S.agents;
            renderAgents();
        } catch (e) { await loadAgents(explain(e, 'agents')); }
        if (held && [document.body, null].includes(document.activeElement))
            [...document.querySelectorAll('#team-agentlist input')].find(b => b.dataset.name === held)?.focus({ preventScroll: true });
    }

    function toggle(force) {
        const p = $('team-panel');
        if (!p) return;
        const show = force != null ? !!force : p.classList.contains('hidden');
        if (show === S.open && show !== p.classList.contains('hidden')) return;
        const apply = () => {
            const hadFocus = p.contains(document.activeElement);
            p.classList.toggle('hidden', !show);
            if (!show && hadFocus) $('team-toggle')?.focus();
            $('team-toggle')?.classList.toggle('active', show);
            $('team-toggle')?.setAttribute('aria-expanded', String(show));
        };
        window._preserveScroll ? window._preserveScroll(apply) : apply();
        S.open = show;
        badge();
        if (!show) return;
        if (S.joined) { markRead(); paintLog(); loadAgents(); }
        else {
            // One check for an existing team; nothing else runs until the user joins or starts one.
            if (S.checking) { if (!$('team-body').firstChild) render(); } else resume(!!$('team-invite'));
        }
        focusMain();
    }

    // Escape closes the panel when focus is in it or on its button.
    document.addEventListener('keydown', e => {
        const p = $('team-panel'), at = document.activeElement;
        if (e.key !== 'Escape' || e.defaultPrevented || e.isComposing || !p || p.classList.contains('hidden')) return;
        if (at?.id === 'team-find' && at.value) return;  // Clears the search first.
        if (p.contains(at) || at?.id === 'team-toggle') { e.preventDefault(); toggle(false); }
    });

    // Someone already in a team gets their unread count without opening the panel first.
    if (load(localStorage, 'team-read').me) setTimeout(() => resume(true), 1500);

    window.Team = { toggle, _state: S };
})();
