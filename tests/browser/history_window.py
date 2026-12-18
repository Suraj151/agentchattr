"""Run with the desktop Python and Chrome. Only synthetic messages are used.

Older history waits in a hidden box (#history-older) so only recent rows are rendered.
Checks: rows stay in the document, scrolling up brings older rows back without moving
the view, jumping to a parked message works, replies quote parents from the same batch,
channel switch, rename and per-channel clear reach parked rows."""
import json
import time
import overview


def exercise(ws, url):
    seq = 0
    def call(method, **params):
        nonlocal seq
        seq += 1
        ws.send(json.dumps(dict(id=seq, method=method, params=params)))
        while True:
            r = json.loads(ws.recv(timeout=15))
            if r.get('id') == seq:
                return r['result']

    def js(expr):
        r = call('Runtime.evaluate', expression=expr, returnByValue=True)
        assert 'exceptionDetails' not in r, r
        return r['result'].get('value')

    def wait(expr):
        for _ in range(200):
            if js(expr):
                return
            time.sleep(.05)
        raise AssertionError((expr, js("window.testErrors")))

    call("Page.enable")
    call('Page.addScriptToEvaluateOnNewDocument', source="""
        window.testErrors = []; window.addEventListener("error",e=>testErrors.push(e.message));
        window.WebSocket = class {
            static OPEN = 1;
            constructor() { window.testWS = this; }
            send() {}
        };
        window.deliver = e => testWS.onmessage({data:JSON.stringify(e)});
    """)
    call('Page.navigate', url=url + '/?desktop=1')
    wait("!!window.testWS?.onmessage")
    js("""
        deliver({type:'settings',data:{channels:['general','side'],username:'user',title:'t'}});
        // 1000 general rows; 'side' only has rows among the oldest; every row after
        // the first replies to the one before it (same history batch, mostly).
        window.message = (id, channel='general') => ({id, channel, type:'chat', sender:'test',
            timestamp:1700000000 + id * 600, time:'12:00', text:'row ' + id + ' ' + 'word '.repeat(10 + id % 40),
            reply_to: id > 1 ? id - 1 : null});
        const rows = [];
        for (let i = 1; i <= 1000; i++) rows.push(message(i, i <= 300 && i % 10 === 0 ? 'side' : 'general'));
        deliver({type:'history', messages: rows});
        deliver({type:'history_complete'});
    """)
    wait("!historyLoading && !!document.querySelector('#history-older')")
    time.sleep(.3)
    assert not js("window.testErrors.length"), js("window.testErrors")
    parked = js("document.querySelectorAll('#history-older .message').length")
    shown = js("[...document.querySelectorAll('#messages > .message')].filter(e=>e.dataset.channel==='general').length")
    assert parked > 700 and 140 <= shown <= 160, (parked, shown)
    # Every row is still in the document; lookups by id work for parked rows.
    assert js("!!document.getElementById('message-3') && document.querySelectorAll('.message[data-id]').length") == 1000
    # Replies in history quote their parent, including parents built in the same batch.
    assert js("document.querySelector('#message-52 .reply-quote')?.textContent.includes('row 51')"), js("document.querySelector('#message-52').innerHTML.slice(0,300)")
    assert js("document.querySelector('#message-1000 .reply-quote')?.textContent.includes('row 999')")
    assert js("(()=>{const t=document.querySelector('#timeline'); return t.scrollHeight - t.clientHeight - t.scrollTop})()") <= 2
    print('PASS parked older rows, visible tail and reply quotes', flush=True)

    # Scroll to the top: older rows come back and the row in view does not move.
    js("""window.firstShown = document.querySelector('#history-older').nextElementSibling;
          while (!firstShown.classList.contains('message')) firstShown = firstShown.nextElementSibling;
          const t = document.querySelector('#timeline');
          t.dispatchEvent(new WheelEvent('wheel', {deltaY: -100}));
          t.scrollTo({top: 0, behavior: 'instant'});
          window.before = firstShown.getBoundingClientRect().top - t.getBoundingClientRect().top;""")
    time.sleep(.2)
    wait("document.querySelectorAll('#history-older .message').length < %d" % parked)
    time.sleep(.2)
    top = js("firstShown.getBoundingClientRect().top - document.querySelector('#timeline').getBoundingClientRect().top - before")
    assert abs(top) < 4, top
    assert js("[...document.querySelectorAll('#messages > *')].map(e=>+e.dataset.id).filter(Boolean).every((v,i,a)=>!i||a[i-1]<v)"), 'rows out of order'
    print('PASS scrolling up reveals older rows in order, view kept', flush=True)

    # Jump to a parked message (reply quote click).
    assert js("!!document.querySelector('#history-older #message-151')")
    js("scrollToMessage(151)")
    time.sleep(.6)
    assert js("!document.querySelector('#history-older #message-151') && document.querySelector('#message-151').offsetHeight > 0")
    assert js("(()=>{const r=document.querySelector('#message-151').getBoundingClientRect(), t=document.querySelector('#timeline').getBoundingClientRect(); return r.bottom > t.top && r.top < t.bottom})()")
    assert js("[...document.querySelectorAll('#messages > *')].map(e=>+e.dataset.id).filter(Boolean).every((v,i,a)=>!i||a[i-1]<v)"), 'rows out of order'
    print('PASS jump to parked message', flush=True)

    # Fresh page: channel switch to a channel whose rows are all parked.
    call('Page.reload', ignoreCache=True)
    wait("!!window.testWS?.onmessage && typeof deliver === 'function'")
    js("""
        deliver({type:'settings',data:{channels:['general','side'],username:'user',title:'t'}});
        window.message = (id, channel='general') => ({id, channel, type:'chat', sender:'test',
            timestamp:1700000000 + id * 600, time:'12:00', text:'row ' + id});
        const rows = [];
        for (let i = 1; i <= 1000; i++) rows.push(message(i, i <= 300 && i % 10 === 0 ? 'side' : 'general'));
        deliver({type:'history', messages: rows});
        deliver({type:'history_complete'});
    """)
    wait("!historyLoading && !!document.querySelector('#history-older')")
    assert js("document.querySelectorAll('#history-older .message[data-channel=side]').length") == 30
    js("switchChannel('side')")
    time.sleep(.3)
    assert js("[...document.querySelectorAll('#messages > .message')].filter(e=>e.dataset.channel==='side' && e.offsetHeight>0).length") == 30
    assert js("[...document.querySelectorAll('#messages > .message')].filter(e=>e.dataset.channel==='general' && e.offsetHeight>0).length") == 0
    js("switchChannel('general')")
    time.sleep(.3)
    assert js("[...document.querySelectorAll('#messages > .message')].filter(e=>e.dataset.channel==='side' && e.offsetHeight>0).length") == 0
    # Back on general, older rows are parked again: only the newest are rendered.
    assert 140 <= js("[...document.querySelectorAll('#messages > .message')].filter(e=>e.dataset.channel==='general').length") <= 160
    assert js("document.querySelectorAll('.message[data-id]').length") == 1000
    print('PASS channel switch fills from parked rows', flush=True)

    # Re-park state for rename and clear: reload once more.
    call('Page.reload', ignoreCache=True)
    wait("!!window.testWS?.onmessage && typeof deliver === 'function'")
    js("""
        deliver({type:'settings',data:{channels:['general','side'],username:'user',title:'t'}});
        const rows = [];
        for (let i = 1; i <= 1000; i++) rows.push({id:i, channel: i <= 300 && i % 10 === 0 ? 'side' : 'general',
            type:'chat', sender:'test', timestamp:1700000000 + i * 600, time:'12:00', text:'row ' + i});
        deliver({type:'history', messages: rows});
        deliver({type:'history_complete'});
    """)
    wait("!historyLoading && !!document.querySelector('#history-older')")
    js("deliver({type:'channel_renamed', old_name:'side', new_name:'side2'})")
    assert js("document.querySelectorAll('.message[data-channel=side]').length") == 0
    assert js("document.querySelectorAll('#history-older .message[data-channel=side2]').length") == 30
    js("deliver({type:'clear', channel:'side2'})")
    assert js("document.querySelectorAll('.message[data-channel=side2]').length") == 0
    assert js("document.querySelectorAll('.message[data-id]').length") == 970
    assert not js("window.testErrors.length"), js("window.testErrors")
    print('PASS rename and per-channel clear reach parked rows', flush=True)


if __name__ == '__main__':
    overview.exercise = exercise
    overview.main()
