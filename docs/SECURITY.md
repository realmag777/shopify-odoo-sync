# Security

The integration was attacked on its own test bench (local Odoo 20, a Shopify development store, the owner's permission) before publishing. This page lists what was tried, what held, and what to do on a live system.

## Results

| # | Attack | Result | Evidence |
|---|---|---|---|
| 1 | Webhook with no signature, an empty one, a random one, one made with another secret, a body changed after signing, the signature of another body | **Protected** | all six → `401 bad signature`, no job created |
| 2 | Replaying a real signed webhook (3 times) | **Protected** | every reply `200`, zero new jobs, still one sale order; also checked for an order not yet in Odoo: first call creates the job, repeats are ignored |
| 3 | Signed webhook whose body says the total is `0.01` | **Protected** | the handler takes only the order ID; the job read the order from the Admin API and created it with the real total (40.62 €, difference 0.00) |
| 4 | Odoo API calls without a key or with a wrong key | **Protected** | JSON-2 API `401`; legacy `/jsonrpc` with a wrong password `Access Denied` |
| 5 | A restricted Odoo user trying to change prices, delete records, touch the queue, make itself admin | **Protected since 20.0.1.2.0** (a gap in 1.1.0) | see below |
| 6 | Odoo database manager `/web/database/manager` | **Protected after `list_db = False`** | page shows "The database manager has been disabled"; list → `Access Denied`; backup and drop → `403` |

Run checks 1–3 yourself: `node tools/security-check.mjs <order GID> "<name>"` (see [USAGE.md](USAGE.md)).

### Point 5 in detail

The test user was an "API, read-only + draft purchases" account built from standard groups: *Internal user*, *Inventory / User*, *Purchase / User*, *Sales / User: all documents*.

Denied, as expected: change a product's price or cost, delete a product, a sale order or a customer, create invoices, create or change sync jobs, press "push all stock", add itself to the admin group, create users, read system parameters, change the company.

**Allowed, although the account was meant to be read-only:**

| Action | Effect |
|---|---|
| change the unit price on a confirmed sale order | the order total became negative |
| cancel a paid sale order imported from Shopify | Odoo delivery cancelled, Shopify order still paid |
| apply an inventory adjustment | stock 17 → 999, and this module queued the push of 999 to Shopify |

The cause is not the sync code: the standard Odoo groups *Sales / User* and *Inventory / User* include those rights, and *Purchase / User* can validate any delivery or receipt. But the module makes it matter more: **whoever can change stock in Odoo also sets the available quantity in Shopify** (overselling, or products shown as sold out).

**Fix (20.0.1.2.0).** The module now ships a group **Shopify sync: integración (solo lectura)** (`svb_shopify.group_integration_readonly`): internal user plus read-only access to products, stock (quants, locations, warehouses, moves), sale orders and lines, and the sync queue. Give integration and API accounts this group *instead of* the Sales / Inventory / Purchase user groups. If an account must also create draft purchase orders, give it a narrow group of your own with create/update rights on `purchase.order` and `purchase.order.line` limited by the domain `[('state', '=', 'draft')]` (in Odoo 20 the domain goes straight into `ir.access.csv`), not *Purchase / User*.

Re-test after the fix, same user, same 24 actions, everything rolled back:

| Action | 1.1.0 (standard groups) | 1.2.0 (read-only group + draft purchases) |
|---|---|---|
| read products, stock, sale orders, sync queue | allowed | allowed |
| create a draft purchase order | allowed | allowed |
| change the line price on a confirmed sale order | **allowed** | denied |
| cancel a confirmed sale order | **allowed** | denied |
| create a sale order | **allowed** | denied |
| set an inventory quantity / apply the adjustment | **allowed** | denied |
| validate a delivery or receipt | **allowed** | denied |
| confirm a purchase order, change a confirmed one | **allowed** | denied |
| everything else in the list above | denied | denied |

Run the same check for your own API user: set `LOGIN` and `SKU` at the top of `tools/rights-check.py`, then `odoo shell -d <database> --no-http < tools/rights-check.py`. It prints `HOLE` for every action whose outcome is not what a read-only integration user should get, and rolls everything back.

## Design choices that keep it safe

- HMAC-SHA256 over the raw body with the app's client secret, compared in constant time (`hmac.compare_digest`). An empty secret in the configuration rejects every webhook.
- The webhook body is used only for the order ID and name; content is read from the Admin API with the app's own token.
- Idempotency by Shopify order GID and by `client_order_ref`, so replays cannot duplicate orders or stock reservations.
- The webhook only queues work and answers at once: no heavy processing on an unauthenticated, public route.
- No credentials in the database: they live in `odoo.conf`; the Admin API token lives only in process memory.
- Queue records can be created or changed only by Inventory managers; the cron runs as the superuser.

## Hardening a live Odoo

1. **Close the database manager.** In `odoo.conf`, section `[options]`:

   ```ini
   list_db = False
   ```

   Data is not touched; the pages under `/web/database/` stop working (so backups through that page stop too: back up with `pg_dump` plus the filestore). With several databases on one server also set `dbfilter` (`^%d$` picks the database by subdomain); a wrong pattern makes Odoo find no database, so test it.
2. **Strong master password** (`admin_passwd`): long and random, e.g. `openssl rand -base64 32`.
3. **Block `/web/database` in the reverse proxy** as a second lock:

   ```nginx
   location ~* ^/web/database { deny all; }
   ```

4. **HTTPS only**, `proxy_mode = True` behind the proxy, and rate limits on `/web/login` and the webhook URL.
5. **Least privilege for integration users**: the read-only group from point 5, checked with `tools/rights-check.py`.

Safe way to change `odoo.conf` on a server: copy it first (`cp odoo.conf odoo.conf.bak`), change one line, restart (`systemctl restart odoo`), check that login and daily work still function; if not, put the copy back and restart.
