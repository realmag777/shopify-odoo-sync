// Attacks the webhook endpoint the way an outsider would and prints what Odoo answers.
// Usage: node tools/security-check.mjs <GID of an order that is already in Odoo> [order name]
// Expected: every forged request -> 401, the real signed one -> 200 every time, and no new order job
// (the order is already in Odoo, so a replay or a body claiming a different total changes nothing).
import { createHmac } from 'node:crypto';
import { env, ODOO_URL, searchRead } from './lib.mjs';

const [gid, name] = process.argv.slice(2);
if (!gid) throw new Error('Usage: node tools/security-check.mjs gid://shopify/Order/<id> [name]');
const sign = (raw, secret = env.SHOPIFY_CLIENT_SECRET) => createHmac('sha256', secret).update(raw).digest('base64');
const post = async (raw, signature) => {
  const headers = { 'Content-Type': 'application/json', 'X-Odoo-Database': env.ODOO_DB };
  if (signature !== undefined) headers['X-Shopify-Hmac-Sha256'] = signature;
  const res = await fetch(`${ODOO_URL}/svb_shopify/webhook/orders?db=${env.ODOO_DB}`, { method: 'POST', headers, body: raw });
  return res.status;
};
const orderJobs = async () => (await searchRead('svb.shopify.job', [['kind', '=', 'order']], ['id'])).length;

// The body claims a total of 0.01; the module must ignore it and read the order from Shopify.
const body = JSON.stringify({ admin_graphql_api_id: gid, name, total_price: '0.01' });
const before = await orderJobs();
const checks = [
  ['no signature', () => post(body), 401],
  ['empty signature', () => post(body, ''), 401],
  ['random signature', () => post(body, 'AAAA' + sign('x').slice(4)), 401],
  ['signed with another secret', () => post(body, sign(body, 'not-the-secret')), 401],
  ['body changed after signing', () => post(body.replace('0.01', '0.02'), sign(body)), 401],
  ['signature of another body', () => post(body, sign('{}')), 401],
  ['real signed webhook', () => post(body, sign(body)), 200],
  ['replay #2', () => post(body, sign(body)), 200],
  ['replay #3', () => post(body, sign(body)), 200],
];
let failed = 0;
for (const [label, run, expected] of checks) {
  const status = await run();
  if (status !== expected) failed++;
  console.log(`${status === expected ? 'ok  ' : 'FAIL'} ${label}: HTTP ${status} (expected ${expected})`);
}
await new Promise((r) => setTimeout(r, 3000));
const after = await orderJobs();
if (after !== before) failed++;
console.log(`${after === before ? 'ok  ' : 'FAIL'} order jobs before ${before}, after ${after} (no new job expected)`);
process.exitCode = failed ? 1 : 0;
