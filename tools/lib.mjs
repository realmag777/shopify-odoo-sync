// Tiny helpers for the scripts in tools/: reads tools/.env and calls the Odoo JSON-2 API.
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, join } from 'node:path';

const here = dirname(fileURLToPath(import.meta.url));

export const env = (() => {
  let text = '';
  try { text = readFileSync(join(here, '.env'), 'utf8'); } catch { /* environment variables only */ }
  const vals = Object.fromEntries(text.split(/\r?\n/).map((l) => l.match(/^([A-Z0-9_]+)=(.*)$/)).filter(Boolean).map((m) => [m[1], m[2].trim()]));
  return { ...vals, ...Object.fromEntries(Object.entries(process.env).filter(([k]) => k in vals || /^(ODOO|SHOPIFY)_/.test(k))) };
})();

export const ODOO_URL = env.ODOO_URL || 'http://127.0.0.1:8069';

// POST /json/2/<model>/<method> with a bearer API key (Odoo 19+).
export async function odoo(model, method, params = {}, key = env.ODOO_API_KEY) {
  const res = await fetch(`${ODOO_URL}/json/2/${model}/${method}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Authorization: `bearer ${key}`, 'X-Odoo-Database': env.ODOO_DB },
    body: JSON.stringify(params),
  });
  const body = await res.json().catch(() => null);
  if (!res.ok) throw new Error(`Odoo ${model}.${method}: HTTP ${res.status} ${body?.message ?? JSON.stringify(body)}`);
  return body;
}

export const searchRead = (model, domain, fields, extra = {}) => odoo(model, 'search_read', { domain, fields, ...extra });
