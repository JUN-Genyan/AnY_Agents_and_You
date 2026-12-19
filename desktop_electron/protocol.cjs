const AUTH_PROTOCOL = 'any';
const ATTEMPT_PATTERN = /^[\w-]{16,64}$/;
const ALLOWED_STATUSES = new Set(['ok', 'cancelled', 'failed']);

function parseAuthReturnUrl(rawUrl) {
  if (typeof rawUrl !== 'string' || !rawUrl.trim()) return null;
  let parsed;
  try {
    parsed = new URL(rawUrl.trim());
  } catch {
    return null;
  }
  if (
    parsed.protocol.toLowerCase() !== `${AUTH_PROTOCOL}:` ||
    parsed.hostname.toLowerCase() !== 'auth' ||
    parsed.pathname !== '/return' ||
    parsed.username ||
    parsed.password
  ) {
    return null;
  }
  const rawAttempt = parsed.searchParams.get('attempt') || '';
  const attempt = ATTEMPT_PATTERN.test(rawAttempt) ? rawAttempt : '';
  const rawStatus = (parsed.searchParams.get('status') || '').toLowerCase();
  const status = ALLOWED_STATUSES.has(rawStatus) ? rawStatus : 'ok';
  return { attempt, status };
}

function findAuthReturnInArgv(argv) {
  if (!Array.isArray(argv)) return null;
  for (const arg of argv) {
    const parsed = parseAuthReturnUrl(arg);
    if (parsed) return parsed;
  }
  return null;
}

function isProtocolReturnEligible({
  isPackaged = false,
  platform = process.platform,
  distribution = null,
  isMsix = false,
  disableEnv = '',
} = {}) {
  if (!isPackaged) return false;
  if (String(disableEnv || '').trim() === '1') return false;
  if (platform === 'darwin') return true;
  if (platform === 'win32') {
    if (isMsix || distribution?.channel === 'microsoft_store') return true;
    if (distribution?.channel === 'inno_setup') return true;
    return false;
  }
  return false;
}

function shouldRegisterProtocolAtRuntime(options = {}) {
  if (!isProtocolReturnEligible(options)) return false;
  const { platform = process.platform, distribution = null, isMsix = false } = options;
  return platform === 'win32' && !isMsix && distribution?.channel === 'inno_setup';
}

module.exports = {
  AUTH_PROTOCOL,
  findAuthReturnInArgv,
  isProtocolReturnEligible,
  parseAuthReturnUrl,
  shouldRegisterProtocolAtRuntime,
};
