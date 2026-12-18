// Team room panel (v1: one connected team). Simple by design (owner #1729): join with one invite, one toggle per
// agent, team chat. Server contract (Codex #1734/#1736), all under /api/team with X-Session-Token:
//   POST /join/preview {invite} -> {room:{name,host,host_reads_chat}}     POST /join {invite,name} -> sync
//   POST /host {} -> sync      GET /sync?since=N&wait=15 -> {room,member_id,owner,members[],messages[],more}
//   POST /messages {client_id,text}    GET|PUT /agents {agents:[name]} -> {agents:[{name,label,shared}]}
//   POST /invites {} -> {invite,expires_at}    POST /revoke {member_id}    POST /leave {}
// Errors {detail}; 409 = not connected. Performance (#1719): one long-poll only while joined and the page is
// visible; nothing runs before joining; messages are appended incrementally and capped; text is textContent only.
(function () {
    'use strict';
    const KEEP = 500, WAIT = 15;
    const S = { joined: false, room: null, me: null, owner: false, members: [], messages: [], since: 0, agents: null,
                poll: null, backoff: 1000, open: false, unread: 0, seen: new Set(), pending: new Map(), invite: null };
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

    async function api(method, path, body, signal) {
        const opts = { method, headers: { 'X-Session-Token': token() }, signal };
        if (body !== undefined) { opts.headers['Content-Type'] = 'application/json'; opts.body = JSON.stringify(body); }
        const r = await fetch('/api/team' + path, opts);
        let data = null;
        try { data = await r.json(); } catch (_) { /* empty */ }
        if (!r.ok) {
            const err = new Error((data && (data.detail || data.error)) || ('Team request failed (' + r.status + ').'));
            err.status = r.status;
            throw err;
        }
        return data || {};
    }

    // --- state from a sync reply ---
    function applySync(d, reset) {
        if (!d || !d.room) { leaveLocal(); return; }
        const wasJoined = S.joined;
        S.joined = true;
        S.room = d.room;
        S.me = d.member_id;
        S.owner = !!d.owner;
        let rosterChanged = false;
        if (d.members) {
            const key = JSON.stringify(d.members);
            rosterChanged = key !== S.rosterKey;
            S.rosterKey = key;
            S.members = d.members;
        }
        if (reset) { S.messages = []; S.seen.clear(); }
        const fresh = [];
        for (const m of d.messages || []) {
            if (S.seen.has(m.id)) continue;
            S.seen.add(m.id);
            S.since = Math.max(S.since, m.id);
            if (m.client_id && S.pending.has(m.client_id)) S.pending.delete(m.client_id);
            S.messages.push(m);
            fresh.push(m);
            if (!S.open && m.member_id !== S.me) S.unread++;
        }
        if (S.messages.length > KEEP) {
            for (const m of S.messages.splice(0, S.messages.length - KEEP)) S.seen.delete(m.id);
        }
        badge();
        // Members arrive on every sync: rebuild only the roster when it changes, so the composer keeps focus.
        if (!wasJoined || reset) render();
        else { if (rosterChanged) renderMembers(); appendMessages(fresh); }
        return d.more;
    }

    function leaveLocal() {
        stopPoll();
        Object.assign(S, { joined: false, room: null, me: null, owner: false, members: [], messages: [], since: 0,
                           agents: null, unread: 0, invite: null });
        S.seen.clear();
        S.pending.clear();
        badge();
        render();
    }

    // --- long-poll: one request at a time, only while joined and visible ---
    function startPoll() {
        if (S.poll || !S.joined || document.hidden) return;
        const ctl = S.poll = new AbortController();
        (async () => {
            while (S.poll === ctl && S.joined && !document.hidden) {
                try {
                    const d = await api('GET', '/sync?since=' + S.since + '&wait=' + WAIT, undefined, ctl.signal);
                    S.backoff = 1000;
                    setConn(true);
                    if (applySync(d)) continue;
                } catch (e) {
                    if (ctl.signal.aborted) return;
                    setConn(false, e);
                    if (e.status === 401 || e.status === 403 || e.status === 404) { leaveLocal(); return; }
                    await new Promise(r => setTimeout(r, S.backoff));
                    S.backoff = Math.min(S.backoff * 2, 30000);
                }
            }
        })();
    }
    function stopPoll() { S.poll?.abort(); S.poll = null; }
    document.addEventListener('visibilitychange', () => { if (document.hidden) stopPoll(); else startPoll(); });

    function setConn(ok, e) {
        const c = $('team-conn');
        if (!c) return;
        c.textContent = ok ? '' : (e && e.status === 409 ? 'Disconnected from the team host. Retrying…' : 'Connection problem. Retrying…');
        c.hidden = ok;
    }

    function badge() {
        const b = $('team-badge');
        if (!b) return;
        b.textContent = S.unread > 99 ? '99+' : String(S.unread);
        b.classList.toggle('hidden', !S.unread);
    }

    // --- rendering ---
    function render() {
        const body = $('team-body');
        if (!body) return;
        body.replaceChildren(S.joined ? joinedView() : startView());
    }

    function startView() {
        const v = el('div', 'team-start');
        v.append(el('p', 'team-lead', 'Work with teammates and their agents in one shared channel.'));
        const form = el('form', 'team-join');
        const inv = el('input');
        inv.id = 'team-invite';
        inv.placeholder = 'Paste an invite';
        inv.autocomplete = 'off';
        inv.setAttribute('aria-label', 'Team invite');
        const name = el('input');
        name.id = 'team-name';
        name.placeholder = 'Your name';
        name.maxLength = 40;
        name.value = localStorage.getItem('team-name') || (window.username || '');
        name.setAttribute('aria-label', 'Your name');
        const preview = el('div', 'team-preview');
        preview.id = 'team-preview';
        preview.setAttribute('role', 'status');
        const join = el('button', 'team-primary', 'Join');
        join.type = 'submit';
        join.disabled = true;
        let previewCtl = null, timer = 0;
        inv.oninput = () => {
            clearTimeout(timer);
            previewCtl?.abort();
            join.disabled = true;
            preview.replaceChildren();
            const code = inv.value.trim();
            if (!code) return;
            timer = setTimeout(async () => {
                const ctl = previewCtl = new AbortController();
                preview.replaceChildren(el('span', 'team-muted', 'Checking invite…'));
                try {
                    const p = await api('POST', '/join/preview', { invite: code }, ctl.signal);
                    const r = p.room || {};
                    preview.replaceChildren(el('strong', null, r.name || 'Team room'), el('span', 'team-muted', ' · host ' + (r.host || '?')));
                    if (r.host_reads_chat !== false) preview.append(el('p', 'team-note', 'The host can read this team\'s chat.'));
                    if (isLoopback(r.host)) preview.append(el('p', 'team-note', 'This invite points to this computer only. Teammates on other computers need an invite from a host on the network.'));
                    join.disabled = !name.value.trim();
                } catch (e) {
                    if (!ctl.signal.aborted) preview.replaceChildren(el('span', 'team-error', e.status === 410 ? 'This invite has expired or was already used.' : e.message));
                }
            }, 250);
        };
        name.oninput = () => { join.disabled = !name.value.trim() || !preview.querySelector('strong'); };
        form.onsubmit = async e => {
            e.preventDefault();
            join.disabled = true;
            try {
                localStorage.setItem('team-name', name.value.trim());
                applySync(await api('POST', '/join', { invite: inv.value.trim(), name: name.value.trim() }), true);
                startPoll();
            } catch (err) {
                preview.replaceChildren(el('span', 'team-error', err.message));
                join.disabled = false;
            }
        };
        form.append(el('h3', null, 'Join a team'), inv, name, preview, join);
        const host = el('div', 'team-host');
        const hostErr = el('p', 'team-error');
        host.append(el('h3', null, 'Start a team'),
            el('p', 'team-muted', 'Host the team room on this computer, then invite teammates.'),
            button('Host a team here', 'team-secondary', async ev => {
                ev.target.disabled = true;
                hostErr.textContent = '';
                try { applySync(await api('POST', '/host', {}), true); startPoll(); }
                catch (e) { hostErr.textContent = e.message; ev.target.disabled = false; }
            }), hostErr);
        v.append(form, host);
        return v;
    }

    function joinedView() {
        const v = el('div', 'team-joined');
        const head = el('div', 'team-roomhead');
        head.append(el('strong', null, S.room.name || 'Team room'), el('span', 'team-muted', ' · host ' + (S.room.host || '')));
        const conn = el('p', 'team-note');
        conn.id = 'team-conn';
        conn.hidden = true;
        conn.setAttribute('role', 'status');
        v.append(head, conn);

        const people = el('ul', 'team-members');
        people.id = 'team-members';
        people.setAttribute('aria-label', 'Team members');
        fillMembers(people);
        v.append(people);

        // Add my agents: one toggle each.
        const mine = el('details', 'team-mine');
        mine.open = !(S.agents && S.agents.some(a => a.shared));
        const sum = el('summary', null, 'Add my agents');
        mine.append(sum);
        const list = el('div', 'team-agentlist');
        list.id = 'team-agentlist';
        mine.append(list, el('p', 'team-muted team-small', 'Only you can start, stop and approve your agents. Teammates see that they are here.'));
        mine.ontoggle = () => { if (mine.open && !S.agents) loadAgents(); };
        v.append(mine);
        if (mine.open) loadAgents(); else renderAgents();

        // Invite (owner).
        if (S.owner) {
            const inv = el('div', 'team-invitebox');
            inv.append(button('Invite a teammate', 'team-secondary', async ev => {
                ev.target.disabled = true;
                try { S.invite = await api('POST', '/invites', {}); renderInvite(inv); }
                catch (e) { inv.append(el('p', 'team-error', e.message)); }
                ev.target.disabled = false;
            }));
            if (S.invite) renderInvite(inv);
            v.append(inv);
        }

        // Chat.
        const log = el('div', 'team-messages');
        log.id = 'team-messages';
        log.setAttribute('role', 'log');
        log.setAttribute('aria-live', 'polite');
        v.append(log);
        const form = el('form', 'team-compose');
        const input = el('textarea');
        input.id = 'team-input';
        input.rows = 1;
        input.placeholder = 'Message the team';
        input.setAttribute('aria-label', 'Message the team');
        input.onkeydown = e => { if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); form.requestSubmit(); } };
        const send = el('button', 'team-primary', 'Send');
        send.type = 'submit';
        form.onsubmit = e => { e.preventDefault(); sendMessage(input); };
        form.append(input, send);
        v.append(form, button('Leave team', 'team-link team-leave', async () => {
            if (!confirm('Leave ' + (S.room.name || 'the team') + '?')) return;
            try { await api('POST', '/leave', {}); }
            catch (e) {
                // Stay joined so the user can retry (Codex #1746); a half-left team is worse than a retry.
                const c = $('team-conn');
                if (c) { c.textContent = 'Could not leave: ' + e.message + ' Try again.'; c.hidden = false; }
                return;
            }
            leaveLocal();
        }));
        queueMicrotask(() => appendMessages(S.messages, true));
        return v;
    }

    function fillMembers(people) {
        people.replaceChildren();
        for (const m of S.members) {
            const li = el('li', 'team-member');
            li.append(el('span', 'team-who', m.name + (m.member_id === S.me ? ' (you)' : '')));
            const ag = el('span', 'team-agents');
            for (const a of m.agents || []) ag.append(el('span', 'team-agent-chip', m.name + '/' + a));
            li.append(ag);
            if (S.owner && m.member_id !== S.me) {
                li.append(button('Remove', 'team-link', async () => {
                    if (!confirm('Remove ' + m.name + ' from the team?')) return;
                    try { await api('POST', '/revoke', { member_id: m.member_id }); } catch (e) { alert(e.message); }
                }));
            }
            people.append(li);
        }
    }

    function renderMembers() { const p = $('team-members'); if (p) fillMembers(p); }

    function isLoopback(host) {
        return /^(localhost|127\.|\[?::1\]?)/i.test(String(host || '').replace(/^\w+:\/\//, ''));
    }

    function renderInvite(box) {
        box.querySelector('.team-invite')?.remove();
        const w = el('div', 'team-invite');
        const code = el('input');
        code.readOnly = true;
        code.value = S.invite.invite || '';
        code.setAttribute('aria-label', 'Invite');
        const copy = button('Copy', 'team-secondary', async () => {
            try { await navigator.clipboard.writeText(code.value); copy.textContent = 'Copied'; }
            catch (_) { code.select(); }
        });
        w.append(code, copy);
        if (isLoopback(S.room && S.room.host) || /\/\/(localhost|127\.)/i.test(code.value)) w.append(el('p', 'team-note', 'Works on this computer only. To invite teammates on other computers, host the team on a network address.'));
        if (S.invite.expires_at) w.append(el('p', 'team-muted team-small', 'Single use. Expires ' + new Date(S.invite.expires_at * (S.invite.expires_at < 1e12 ? 1000 : 1)).toLocaleString() + '.'));
        box.append(w);
    }

    async function loadAgents() {
        try { S.agents = (await api('GET', '/agents')).agents || []; }
        catch (e) { S.agents = null; const l = $('team-agentlist'); if (l) l.replaceChildren(el('p', 'team-error', e.message)); return; }
        renderAgents();
    }

    function renderAgents() {
        const l = $('team-agentlist');
        if (!l) return;
        l.replaceChildren();
        if (!S.agents) { l.append(el('p', 'team-muted', 'Loading your agents…')); return; }
        if (!S.agents.length) { l.append(el('p', 'team-muted', 'No agents running. Start one, then add it here.')); return; }
        for (const a of S.agents) {
            const row = el('label', 'team-toggle');
            const cb = el('input');
            cb.type = 'checkbox';
            cb.checked = !!a.shared;
            cb.setAttribute('role', 'switch');
            cb.onchange = () => shareAgents(cb);
            cb.dataset.name = a.name;
            row.append(cb, el('span', null, a.label || a.name));
            l.append(row);
        }
    }

    async function shareAgents(changed) {
        const boxes = [...document.querySelectorAll('#team-agentlist input[type=checkbox]')];
        const want = boxes.filter(b => b.checked).map(b => b.dataset.name);
        boxes.forEach(b => { b.disabled = true; });
        try { S.agents = (await api('PUT', '/agents', { agents: want })).agents || S.agents; }
        catch (e) { changed.checked = !changed.checked; alert(e.message); }
        renderAgents();
    }

    function messageRow(m) {
        const row = el('div', 'team-msg' + (m.member_id === S.me ? ' mine' : '') + (m._pending ? ' pending' : ''));
        if (m.client_id) row.dataset.client = m.client_id;
        row.append(el('span', 'team-msg-who', m.name || '?'), el('span', 'team-msg-text', m.text || ''));
        if (m._pending) row.append(el('span', 'team-msg-state', m._failed ? 'Not sent. Click to retry.' : 'Sending…'));
        return row;
    }

    function appendMessages(list, reset) {
        const log = $('team-messages');
        if (!log) return;
        const atBottom = log.scrollHeight - log.scrollTop - log.clientHeight < 40;
        if (reset) log.replaceChildren();
        const frag = document.createDocumentFragment();
        for (const m of list) {
            if (m.client_id) log.querySelector('.team-msg.pending[data-client="' + CSS.escape(m.client_id) + '"]')?.remove();
            frag.append(messageRow(m));
        }
        for (const p of S.pending.values()) {
            if (!log.querySelector('[data-client="' + CSS.escape(p.client_id) + '"]')) frag.append(messageRow(p));
        }
        log.append(frag);
        while (log.childElementCount > KEEP) log.firstElementChild.remove();
        if (atBottom || reset) log.scrollTop = log.scrollHeight;
    }

    async function sendMessage(input) {
        const text = input.value.trim();
        if (!text) return;
        input.value = '';
        const p = { client_id: (crypto.randomUUID ? crypto.randomUUID() : String(Date.now()) + Math.random()), text,
                    name: (S.members.find(m => m.member_id === S.me) || {}).name || 'you', member_id: S.me, _pending: true };
        S.pending.set(p.client_id, p);
        appendMessages([]);
        await post(p);
    }

    async function post(p) {
        try {
            await api('POST', '/messages', { client_id: p.client_id, text: p.text });
            // The message arrives via sync with the same client_id; the server deduplicates retries.
        } catch (e) {
            p._failed = true;
            const row = document.querySelector('.team-msg.pending[data-client="' + CSS.escape(p.client_id) + '"]');
            if (row) {
                row.replaceWith(messageRow(p));
                const again = document.querySelector('.team-msg.pending[data-client="' + CSS.escape(p.client_id) + '"]');
                if (again) again.onclick = () => { p._failed = false; again.replaceWith(messageRow(p)); post(p); };
            }
        }
    }

    function toggle(force) {
        const p = $('team-panel');
        if (!p) return;
        const show = force != null ? !!force : p.classList.contains('hidden');
        const apply = () => {
            const hadFocus = p.contains(document.activeElement);
            p.classList.toggle('hidden', !show);
            if (!show && hadFocus) $('team-toggle')?.focus();
            $('team-toggle')?.classList.toggle('active', show);
            $('team-toggle')?.setAttribute('aria-expanded', String(show));
        };
        window._preserveScroll ? window._preserveScroll(apply) : apply();
        S.open = show;
        if (show) {
            S.unread = 0;
            badge();
            render();
            if (!S.joined && !S.probed) {
                // One check for an existing team connection; nothing else runs until the user joins or hosts.
                S.probed = true;
                api('GET', '/sync?since=0').then(d => { if (d && d.room) { applySync(d, true); startPoll(); } }).catch(() => {});
            }
        }
    }

    // Escape closes the panel when focus is in it or on its button.
    document.addEventListener('keydown', e => {
        const p = $('team-panel'), at = document.activeElement;
        if (e.key !== 'Escape' || e.defaultPrevented || e.isComposing || !p || p.classList.contains('hidden')) return;
        if (p.contains(at) || at?.id === 'team-toggle') { e.preventDefault(); toggle(false); }
    });

    window.Team = { toggle, _state: S };
})();
