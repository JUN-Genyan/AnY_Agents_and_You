import { createRelayServer } from './server.mjs';

const baseDomain = (process.env.ANY_RELAY_BASE_DOMAIN || '').trim();
const signingSecret = (process.env.ANY_RELAY_SIGNING_SECRET || '').trim();
const region = (process.env.ANY_RELAY_REGION || 'tw-asia-east1').trim();
const publicPort = Number(process.env.ANY_RELAY_PUBLIC_PORT || 8080);
const internalPort = Number(process.env.ANY_RELAY_INTERNAL_PORT || 8081);
const bindHost = (process.env.ANY_RELAY_BIND_HOST || '127.0.0.1').trim();
const maxHosts = Number(process.env.ANY_RELAY_MAX_HOSTS || 500);
const trustProxy = process.env.ANY_RELAY_TRUST_PROXY !== '0';

const server = createRelayServer({
  baseDomain,
  signingSecret,
  region,
  maxHosts,
  trustProxy,
});

await server.listen(publicPort, internalPort, bindHost);
console.log(`any-relay listening on ${bindHost}:${publicPort} (internal 127.0.0.1:${internalPort}, domain=${baseDomain}, region=${region})`);

const shutdown = async () => {
  await server.close();
  process.exit(0);
};
process.on('SIGINT', shutdown);
process.on('SIGTERM', shutdown);
