/* Live agent activity, shown in one compact bar above the composer.
 *
 * Server contract (WebSocket): {type: 'activity', snapshot?: true, data: {<agent>: {channel, activity, since}}}
 *   activity: 'queued' | 'thinking' | 'tool:<read|edit|command|search|chat|other>' |
 *             'waiting:<approval|model|limited|signin|billing|failed|context_full|question>' | 'idle'
 *   since: Unix seconds. 'idle' (or a null entry) removes the agent. A snapshot replaces all state.
 *
 * Built for many agents: updates are merged into a map and rendered at most once per frame; only a few chips are
 * drawn, the rest collapse into one summary button whose list is built only when opened. One 1 s timer refreshes
 * the elapsed times, and only while something is shown and the page is visible. Only fixed labels are displayed;
 * the server sends verbs, never commands, paths or prompt text.
 */
(function () {
    'use strict';

    const LABELS = {
        queued: 'Queued',
        thinking: 'Thinking…',
        'tool:read': 'Reading files',
        'tool:edit': 'Editing files',
        'tool:command': 'Running a command',
        'tool:search': 'Searching',
        'tool:chat': 'Posting to chat',
        'tool:other': 'Using a tool',
        'waiting:approval': 'Needs your approval',
        'waiting:model': 'Model choice waiting in terminal',
        'waiting:limited': 'Usage limit reached',
        'waiting:signin': 'Sign-in needed',
        'waiting:billing': 'Billing problem',
        'waiting:failed': 'Turn failed: see terminal',
        'waiting:context_full': 'Context full',
        'waiting:question': 'Asking a question in terminal',
    };
    const MAX_CHIPS_WIDE = 4;
    const MAX_CHIPS_NARROW = 2;

    const state = new Map();      // agent -> {channel, activity, since}
    let pinned = new Set();       // agents mentioned in the user's last message (shown first)
    let frame = 0;
    let timer = 0;
    let expanded = false;

    function label(activity) {
        if (LABELS[activity]) return LABELS[activity];
        if (activity.startsWith('waiting:')) return 'Waiting on you';
        if (activity.startsWith('tool:')) return 'Using a tool';
        return 'Working';
    }
    function isWaiting(a) { return a.activity.startsWith('waiting:'); }

    function currentChannel() {
        try { return typeof activeChannel === 'string' ? activeChannel : 'general'; } catch (_) { return 'general'; }
    }

    // Agents relevant here: active in this channel, plus anyone waiting on the user (wherever it started).
    function visibleEntries() {
        const ch = currentChannel();
        const out = [];
        for (const [name, a] of state) {
            if (a.channel === ch || !a.channel || isWaiting(a)) out.push([name, a]);
        }
        out.sort((x, y) => (isWaiting(y[1]) - isWaiting(x[1])) ||
                           (pinned.has(y[0]) - pinned.has(x[0])) ||
                           (y[1].since - x[1].since) || x[0].localeCompare(y[0]));
        return out;
    }

    function elapsed(since) {
        const s = Math.max(0, Math.floor(Date.now() / 1000 - since));
        if (s < 60) return s + 's';
        const m = Math.floor(s / 60);
        return m < 60 ? m + ':' + String(s % 60).padStart(2, '0') : Math.floor(m / 60) + 'h' + String(m % 60).padStart(2, '0');
    }

    function color(name) {
        try { if (typeof getColor === 'function') return getColor(name); } catch (_) {}
        return 'var(--accent)';
    }

    function chip(name, a) {
        const el = document.createElement('button');
        el.type = 'button';
        el.className = 'activity-chip' + (isWaiting(a) ? ' waiting' : '') + (pinned.has(name) ? ' pinned' : '');
        el.dataset.agent = name;
        el.dataset.activity = a.activity;
        const dot = document.createElement('span');
        dot.className = 'activity-dot';
        dot.style.background = color(name);
        const who = document.createElement('span');
        who.className = 'activity-name';
        who.textContent = name;
        const what = document.createElement('span');
        what.className = 'activity-what';
        what.textContent = label(a.activity);
        const t = document.createElement('span');
        t.className = 'activity-time';
        t.dataset.since = String(a.since);
        t.textContent = elapsed(a.since);
        el.append(dot, who, what, t);
        el.title = name + ': ' + label(a.activity);
        // Approvals open the Approvals dialog; any other chip opens that agent's quick settings.
        el.addEventListener('click', () => a.activity === 'waiting:approval'
            ? document.getElementById('approvals-toggle')?.click() : window.AgentsPanel?.focus(name));
        return el;
    }

    function summaryText(entries) {
        let waiting = 0, thinking = 0, tools = 0;
        for (const [, a] of entries) {
            if (isWaiting(a)) waiting++;
            else if (a.activity.startsWith('tool:')) tools++;
            else thinking++;
        }
        const parts = [entries.length + (entries.length === 1 ? ' agent' : ' agents') + ' active'];
        if (thinking) parts.push(thinking + ' thinking');
        if (tools) parts.push(tools + ' running tools');
        if (waiting) parts.push(waiting + ' need you');
        return parts.join(' · ');
    }

    function render() {
        frame = 0;
        const bar = document.getElementById('activity-bar');
        if (!bar) return;
        const entries = visibleEntries();
        bar.hidden = entries.length === 0;
        bar.replaceChildren();
        if (!entries.length) { expanded = false; stopTimer(); return; }
        const max = window.innerWidth < 600 ? MAX_CHIPS_NARROW : MAX_CHIPS_WIDE;
        const shown = entries.length > max ? entries.slice(0, max - 1) : entries;
        const row = document.createElement('div');
        row.className = 'activity-row';
        for (const [name, a] of shown) row.append(chip(name, a));
        if (entries.length > shown.length) {
            const more = document.createElement('button');
            more.type = 'button';
            more.className = 'activity-more';
            more.setAttribute('aria-expanded', String(expanded));
            more.textContent = '+' + (entries.length - shown.length) + ' more ▸';
            more.title = summaryText(entries);
            more.addEventListener('click', () => { expanded = !expanded; schedule(); });
            row.append(more);
        }
        bar.append(row);
        const summary = document.createElement('div');
        summary.className = 'activity-summary';
        summary.textContent = summary.title = entries.length > 1 ? summaryText(entries) : '';
        summary.hidden = entries.length <= 1;
        bar.append(summary);
        if (expanded && entries.length > shown.length) {
            const list = document.createElement('div');
            list.className = 'activity-list';
            list.setAttribute('role', 'list');
            for (const [name, a] of entries) {
                const c = chip(name, a);
                c.setAttribute('role', 'listitem');
                list.append(c);
            }
            bar.append(list);
        } else expanded = false;
        startTimer();
    }

    function tick() {
        if (document.hidden) return;
        for (const t of document.querySelectorAll('#activity-bar .activity-time')) t.textContent = elapsed(+t.dataset.since);
    }
    function startTimer() { if (!timer) timer = setInterval(tick, 1000); }
    function stopTimer() { if (timer) { clearInterval(timer); timer = 0; } }
    function schedule() { if (!frame) frame = requestAnimationFrame(render); }

    function apply(data, snapshot) {
        if (snapshot) state.clear();
        if (data && typeof data === 'object') {
            for (const [name, a] of Object.entries(data)) {
                if (!a || typeof a !== 'object' || typeof a.activity !== 'string' || a.activity === 'idle') { state.delete(name); continue; }
                state.set(name, {
                    channel: typeof a.channel === 'string' ? a.channel : '',
                    activity: a.activity,
                    since: Number.isFinite(+a.since) ? +a.since : Date.now() / 1000,
                });
            }
        }
        for (const name of pinned) if (!state.has(name)) pinned.delete(name);
        schedule();
    }

    // Called with the text the user just sent: mentioned agents are shown first while they work on it.
    function noteMentions(text) {
        const names = new Set();
        for (const m of String(text || '').matchAll(/@([A-Za-z0-9_.-]+)/g)) names.add(m[1]);
        if (names.has('all') || names.has('both')) { pinned = new Set(); return; }
        pinned = names;
        schedule();
    }

    window.addEventListener('resize', schedule, { passive: true });
    window.Activity = { apply, noteMentions, render: schedule, _state: state };
})();
