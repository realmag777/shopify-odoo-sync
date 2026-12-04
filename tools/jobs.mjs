// Shows the sync queue (latest jobs first) and can trigger the two manual actions.
// Usage: node tools/jobs.mjs [list|push|pull] [how many]
//   push = queue every product with a SKU for a stock push, pull = ask Shopify for new orders now.
import { odoo, searchRead } from './lib.mjs';

const cmd = process.argv[2] || 'list';
if (cmd === 'push') console.log(await odoo('svb.shopify.job', 'action_push_all_stock', {}));
if (cmd === 'pull') console.log(await odoo('svb.shopify.job', 'action_pull_orders_now', {}));
const rows = await searchRead('svb.shopify.job', [],
  ['id', 'kind', 'source', 'state', 'attempts', 'result', 'last_error', 'shopify_name', 'product_id'],
  { limit: Number(process.argv[3] || 30), order: 'id desc' });
for (const r of rows) {
  console.log(r.id, r.kind, r.source, r.state, r.attempts, r.shopify_name || r.product_id?.[1] || '', '|',
    r.result || '', r.last_error ? 'ERR ' + r.last_error.slice(0, 200) : '');
}
