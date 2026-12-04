// Sends an orders/create webhook to Odoo the way Shopify does: body signed with the app's client secret.
// Usage: node tools/send-webhook.mjs <order GID> [order name]
//   e.g. node tools/send-webhook.mjs gid://shopify/Order/1234567890 "#1001"
// First a request with a wrong signature (must be 401), then the signed one (200). Safe to repeat:
// an order already in Odoo is not imported twice.
import { createHmac } from 'node:crypto';
import { env, ODOO_URL } from './lib.mjs';

const [gid, name] = process.argv.slice(2);
if (!gid?.startsWith('gid://shopify/Order/')) throw new Error('Usage: node tools/send-webhook.mjs gid://shopify/Order/<id> [name]');
const body = JSON.stringify({ admin_graphql_api_id: gid, name });
const send = async (signature) => {
  const res = await fetch(`${ODOO_URL}/svb_shopify/webhook/orders?db=${env.ODOO_DB}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-Shopify-Hmac-Sha256': signature, 'X-Odoo-Database': env.ODOO_DB },
    body,
  });
  return `${res.status} ${await res.text()}`;
};
console.log('wrong signature:', await send('AAAA'));
console.log('signed         :', await send(createHmac('sha256', env.SHOPIFY_CLIENT_SECRET).update(body).digest('base64')));
