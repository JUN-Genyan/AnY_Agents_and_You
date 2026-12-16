// Runs in a real renderer connected to an isolated test core. Never use a user profile.
module.exports = async function workspaceFlow(workdir) {
  const check = (condition, step) => { if (!condition) throw Error(step); };
  async function request(url, body) {
    const [ok, result] = await post(url, body);
    check(ok, url + ' ' + result.error);
    return result;
  }
  const project = (await request('/api/projects/new', {name:'Module test',workdir})).project;
  const {id} = await request('/api/rooms/new', {title:'Event test', project:project.id, participants:[]});
  switchRoom(id);
  const abort = new AbortController();
  const timeout = setTimeout(() => abort.abort(), 10000);
  try {
    const response = await fetch('/api/events', {headers:{'X-RT-Room':encodeURIComponent(id)},signal:abort.signal});
    check(response.ok && response.headers.get('content-type').startsWith('text/event-stream'), 'stream');
    const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
    await request(api('send'), {text:'quoted message'});
    let buffer = '';
    while (!buffer.includes('room:' + id + ':msg')) {
      const {done,value} = await reader.read();
      check(!done, 'early close');
      buffer += value;
    }
  } finally {
    clearTimeout(timeout);
    abort.abort();
  }
  const messages = async () => (await (await fetch(api('messages')+'?since=0')).json()).messages;
  const original = (await messages()).find(m => m.text === 'quoted message');
  const file = await fetch(api('upload') + '?name=sample.txt', {method:'POST',body:'sample'});
  check(file.ok, 'upload');
  const {path,kind} = await file.json();
  await request(api('send'), {text:'reply',reply_to:original.id,attachments:[{path,kind}]});
  const reply = (await messages()).find(m => m.text === 'reply');
  check(reply && reply.attachments.length && reply.reply_to.id === original.id, 'quote with attachment');
  await request(api('recall'), {id:reply.id});
  await request(api('board'), {op:'add',kind:'todo',text:'<img onerror=x> board'});
  const base = 'http://192.168.1.9:8766';
  const invitation = await request('/api/invites', {room:id,label:'visitor',base});
  check(invitation.url.includes('/join#invite='), 'invite');
  await request('/api/invites/revoke', {id:invitation.invite.id});
  const issued = await request('/api/devices/code', {label:'phone',base});
  const enrolled = await request('/api/devices/enroll', {code:issued.code,label:'phone'});
  await request('/api/devices/revoke', {id:enrolled.device.id});
  await loadState();
  check(JSON.stringify(S.board).includes('board') && !document.querySelector('img[onerror]'), 'board');
  openAppSettings('general');
  check(!modal.hidden, 'settings');
  hideModal();
  return id;
};
