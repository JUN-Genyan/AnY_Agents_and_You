// HTTP API client for AnY Engineering Space (/api/arch/*) with 409 conflict & request_id support.

export function makeRequestId(prefix = 'arch') {
  try {
    if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
      return `${prefix}-${crypto.randomUUID()}`;
    }
  } catch (_e) {}
  return `${prefix}-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
}

async function requestJson(url, options = {}) {
  const res = await fetch(url, {
    cache: 'no-store',
    ...options,
    headers: {
      ...(options.body ? { 'Content-Type': 'application/json' } : {}),
      ...(options.headers || {}),
    },
  });
  let data = {};
  try {
    data = await res.json();
  } catch (_e) {
    data = { error: `HTTP ${res.status}` };
  }
  if (!res.ok) {
    const err = new Error(data.error || `请求失败 (${res.status})`);
    err.status = res.status;
    err.payload = data;
    throw err;
  }
  return data;
}

export function fetchWorkspaces() {
  return requestJson('/api/arch/workspaces');
}

export function fetchGraph({ project, workdir = '', parent = '', mode = 'arch', roles = [], q = '' }) {
  const params = new URLSearchParams();
  if (project) params.set('project', project);
  if (workdir) params.set('workdir', workdir);
  if (parent) params.set('parent', parent);
  if (mode) params.set('mode', mode);
  if (roles && roles.length) params.set('roles', roles.join(','));
  if (q) params.set('q', q);
  return requestJson('/api/arch/graph?' + params.toString());
}

export function fetchNodeDetail({ project, workdir = '', id }) {
  const params = new URLSearchParams({ id });
  if (project) params.set('project', project);
  if (workdir) params.set('workdir', workdir);
  return requestJson('/api/arch/node?' + params.toString());
}

export function fetchReverse({ project, workdir = '', id }) {
  const params = new URLSearchParams({ id });
  if (project) params.set('project', project);
  if (workdir) params.set('workdir', workdir);
  return requestJson('/api/arch/reverse?' + params.toString());
}

export function triggerScan({ project, workdir = '', force = false, focus_prefixes = null }) {
  return requestJson('/api/arch/scan', {
    method: 'POST',
    body: JSON.stringify({ project, workdir, force, ...(focus_prefixes ? { focus_prefixes } : {}) }),
  });
}

export function editArch(payload) {
  const body = {
    request_id: payload.request_id || makeRequestId(payload.action || 'edit'),
    ...payload,
  };
  return requestJson('/api/arch/edit', {
    method: 'POST',
    body: JSON.stringify(body),
  });
}

export function saveArchView(payload) {
  return requestJson('/api/arch/view', {
    method: 'POST',
    keepalive: true,
    body: JSON.stringify(payload),
  });
}

export function commitArch(payload) {
  const body = {
    request_id: payload.request_id || makeRequestId('commit'),
    ...payload,
  };
  return requestJson('/api/arch/commit', {
    method: 'POST',
    body: JSON.stringify(body),
  });
}
