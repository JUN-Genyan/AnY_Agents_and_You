// Notifications only. The caller fetches data using the usual authenticated APIs.
export function subscribe({ room, token, notify, fallback, fetchStream = fetch, timeout = 45000 }) {
  let controller, timer, retries = 0, lastId = '', active = false, closed = false;
  const reconnect = async () => {
    const current = controller = new AbortController();
    const deadline = () => {
      clearTimeout(timer);
      timer = setTimeout(() => current.abort(), timeout);
    };
    try {
      const headers = {Accept: 'text/event-stream'};
      if (room) headers['X-RT-Room'] = encodeURIComponent(room);
      if (token) headers.Authorization = 'Bearer ' + token;
      if (lastId) headers['Last-Event-ID'] = lastId;
      deadline();
      const response = await fetchStream('/api/events', {
        headers, signal: current.signal, cache: 'no-store', credentials: 'same-origin'
      });
      if (!response.ok || !response.headers.get('content-type')?.startsWith('text/event-stream'))
        throw Error('Events unavailable');
      const reader = response.body.getReader(), decoder = new TextDecoder();
      let buffer = '', opened = Date.now();
      while (!closed) {
        const {done, value} = await reader.read();
        if (closed || done) break;
        buffer += decoder.decode(value, {stream: true});
        if (buffer.length > 65536) throw Error('Invalid event');
        let pos;
        while ((pos = buffer.indexOf('\n\n')) >= 0) {
          const frame = buffer.slice(0, pos);
          buffer = buffer.slice(pos + 2);
          deadline();
          if (frame.startsWith(':')) continue;
          const line = frame.split('\n').find(s => s.startsWith('data: '));
          if (!line) continue;
          const {version, topic} = JSON.parse(line.slice(6));
          if (!Number.isSafeInteger(version) || typeof topic !== 'string') continue;
          lastId = String(version);
          active = true;
          notify(topic);
        }
        if (Date.now() - opened > 20000) retries = 0;
      }
    } catch {
      // Offline, authorization revoked, proxy buffering, or browser without streams.
    } finally {
      active = false;
      clearTimeout(timer);
      current.abort();
      if (!closed) {
        fallback();
        timer = setTimeout(reconnect, Math.min(30000, 1000 * 2 ** Math.min(retries++, 5)));
      }
    }
  };
  if (typeof AbortController !== 'undefined' && typeof ReadableStream !== 'undefined') reconnect();
  return {
    get active() { return active; },
    close() { closed = true; active = false; clearTimeout(timer); controller?.abort(); }
  };
}
