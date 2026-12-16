const assert = require('node:assert/strict');
const flush = () => new Promise(resolve => setImmediate(resolve));

(async () => {
  const {subscribe} = await import('../static/app/events.js');
  const timers = new Map(), requests = [], changes = [];
  global.setTimeout = (fn, ms) => { timers.set(fn, ms); return fn; };
  global.clearTimeout = fn => timers.delete(fn);
  const advance = async ms => {
    const [[fn, delay]] = timers;
    assert.equal(delay, ms);
    timers.delete(fn);
    fn();
    await flush();
  };
  let writer, failures = 0;
  const sub = subscribe({
    room:'会话', token:'private',
    notify: topic => changes.push(topic),
    fallback: () => failures++,
    fetchStream(url, {headers, signal}) {
      requests.push({url, headers, signal});
      return new Response(new ReadableStream({
        start(controller) {
          writer = controller;
          signal.addEventListener('abort', () => controller.error(new Error('aborted')));
        }
      }), {headers:{'content-type':'text/event-stream'}});
    }
  });
  await flush();
  assert.equal(requests[0].url, '/api/events');
  assert.equal(requests[0].headers.Authorization, 'Bearer private');
  assert.equal(requests[0].headers['X-RT-Room'], encodeURIComponent('会话'));
  const send = text => writer.enqueue(new TextEncoder().encode(text));
  send(': ping\n\nid: 7\nda');
  send('ta: {"topic":"rooms","version":7}\n\n');
  await flush();
  assert.equal(sub.active, true);
  writer.close();
  await flush();
  assert.equal(sub.active, false);
  assert.equal(failures, 1);
  await advance(1000);
  assert.equal(requests[1].headers['Last-Event-ID'], '7');
  await advance(45000); // proxy opened the response but buffered all frames
  assert.equal(requests[1].signal.aborted, true);
  assert.equal(failures, 2);
  await advance(2000);
  send('data: {"topic":"rooms","version":8}\n\n');
  await flush();
  assert.equal(sub.active, true);
  assert.deepEqual(changes, ['rooms','rooms']);
  sub.close();
  await flush();
  assert.equal(requests[2].signal.aborted, true);
  assert.equal(timers.size, 0);
  assert.equal(failures, 2);
})().catch(error => { console.error(error); process.exitCode = 1; });
