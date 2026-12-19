const assert = require('node:assert/strict');
const {
  AUTH_PROTOCOL,
  findAuthReturnInArgv,
  isProtocolReturnEligible,
  parseAuthReturnUrl,
  shouldRegisterProtocolAtRuntime,
} = require('../protocol.cjs');

assert.equal(AUTH_PROTOCOL, 'any');

// Valid URLs
assert.deepEqual(
  parseAuthReturnUrl('any://auth/return?attempt=abcDEF_0123456789-xyz&status=ok'),
  { attempt: 'abcDEF_0123456789-xyz', status: 'ok' },
);
assert.deepEqual(
  parseAuthReturnUrl('ANY://AUTH/return?attempt=abcDEF_0123456789-xyz&status=cancelled&code=LEAK&token=SECRET'),
  { attempt: 'abcDEF_0123456789-xyz', status: 'cancelled' },
);
assert.deepEqual(
  parseAuthReturnUrl('any://auth/return?attempt=abcDEF_0123456789-xyz&status=failed'),
  { attempt: 'abcDEF_0123456789-xyz', status: 'failed' },
);
assert.deepEqual(
  parseAuthReturnUrl('any://auth/return?attempt=../../etc/passwd&status=weird'),
  { attempt: '', status: 'ok' },
);
assert.deepEqual(
  parseAuthReturnUrl('any://auth/return?attempt=' + 'a'.repeat(100)),
  { attempt: '', status: 'ok' },
);

// Rejected / adversarial URLs
for (const bad of [
  null,
  undefined,
  '',
  'http://auth/return?attempt=abcDEF_0123456789-xyz',
  'https://auth/return?attempt=abcDEF_0123456789-xyz',
  'any-desktop://app/',
  'any://evil/return?attempt=abcDEF_0123456789-xyz',
  'any://auth/other?attempt=abcDEF_0123456789-xyz',
  'any://user:pass@auth/return?attempt=abcDEF_0123456789-xyz',
  'any://auth/return/extra?attempt=abcDEF_0123456789-xyz',
]) {
  assert.equal(parseAuthReturnUrl(bad), null, `Expected rejection for ${String(bad)}`);
}

// argv scanning
assert.deepEqual(
  findAuthReturnInArgv(['AnY.exe', '--flag', 'any://evil/path', 'any://auth/return?attempt=valid_attempt_id_12345&status=failed']),
  { attempt: 'valid_attempt_id_12345', status: 'failed' },
);
assert.equal(findAuthReturnInArgv(['AnY.exe', '--flag']), null);
assert.equal(findAuthReturnInArgv(null), null);

// Dynamic runtime eligibility & runtime registration matrix
const inno = { isPackaged: true, platform: 'win32', distribution: { channel: 'inno_setup', protocol: 'any' }, isMsix: false, disableEnv: '' };
assert.equal(isProtocolReturnEligible(inno), true);
assert.equal(shouldRegisterProtocolAtRuntime(inno), true);

const msix = { isPackaged: true, platform: 'win32', distribution: { channel: 'microsoft_store' }, isMsix: true, disableEnv: '' };
assert.equal(isProtocolReturnEligible(msix), true);
assert.equal(shouldRegisterProtocolAtRuntime(msix), false);

const portableZip = { isPackaged: true, platform: 'win32', distribution: null, isMsix: false, disableEnv: '' };
assert.equal(isProtocolReturnEligible(portableZip), false);
assert.equal(shouldRegisterProtocolAtRuntime(portableZip), false);

const macPackaged = { isPackaged: true, platform: 'darwin', distribution: null, isMsix: false, disableEnv: '' };
assert.equal(isProtocolReturnEligible(macPackaged), true);
assert.equal(shouldRegisterProtocolAtRuntime(macPackaged), false);

const linuxPackaged = { isPackaged: true, platform: 'linux', distribution: null, isMsix: false, disableEnv: '' };
assert.equal(isProtocolReturnEligible(linuxPackaged), false);
assert.equal(shouldRegisterProtocolAtRuntime(linuxPackaged), false);

const devMode = { isPackaged: false, platform: 'win32', distribution: { channel: 'inno_setup' }, isMsix: false, disableEnv: '' };
assert.equal(isProtocolReturnEligible(devMode), false);
assert.equal(shouldRegisterProtocolAtRuntime(devMode), false);

const disabled = { ...inno, disableEnv: '1' };
assert.equal(isProtocolReturnEligible(disabled), false);
assert.equal(shouldRegisterProtocolAtRuntime(disabled), false);

console.log('protocol-return tests passed');
