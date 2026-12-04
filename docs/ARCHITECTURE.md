# Architecture

```
svb_shopify/
  __manifest__.py            depends on sale_stock (Sales + Inventory)
  shopify_api.py             GraphQL client: token by client credentials, webhook signature check, location
  models/stock_quant.py      catches every stock change -> queues a stock job
  models/svb_shopify_job.py  the queue: job model, cron entry points, retries, stock push, order import
  models/product_product.py  cached Shopify inventory item ID per product (so a SKU is looked up once)
  controllers/main.py        webhook endpoint /svb_shopify/webhook/orders
  data/ir_cron.xml           two crons: process the queue, poll new orders (every minute)
  security/                  read-only integration group; Inventory users read the queue, Inventory managers manage it
  views/…                    queue list, form, search filters, menu Inventory -> Shopify
```

## Odoo → Shopify: stock

Every change of on-hand or reserved quantity in Odoo goes through two methods of `stock.quant`:

- `_update_available_quantity` — deliveries, receipts, inventory adjustments, Point of Sale;
- `_update_reserved_quantity` — reservations when a quotation is confirmed, unreservations on cancel.

The module overrides both: Odoo does its work first, then a job is queued for the product (only for products with a SKU, only for locations inside a warehouse). Nothing is sent to Shopify inside the user's transaction.

`queue_stock` keeps **one pending job per product**. When the job runs it reads the product's `free_qty` in the warehouse at that moment, so a burst of moves collapses into a single write.

The job (`_run_stock`):

1. finds the Shopify inventory item by SKU (cached in `product.product.svb_shopify_inventory_item`);
2. reads the current `available` quantity at the mirrored location; activates the item at that location if needed;
3. if the numbers differ, calls `inventorySetQuantities` with `changeFromQuantity: null` (Odoo is the authority, no compare-and-set) and an `@idempotent` key, and a `referenceDocumentUri` pointing to the job, which Shopify shows in the inventory history.

The result is written to the job: `SKU: Shopify 22 → 20` or `SKU: ya 20 en Shopify` (already equal; typical after a Shopify sale, because Shopify lowered its own number first).

## Shopify → Odoo: orders

Two ways in, one queue:

- **Webhook** `POST /svb_shopify/webhook/orders` (`auth='public'`, no CSRF). Checks the `X-Shopify-Hmac-Sha256` header (HMAC-SHA256 of the raw body with the client secret, constant-time compare), takes `admin_graphql_api_id` and `name` from the body, queues a job and answers `200` at once (Shopify waits only a few seconds).
- **Poll** (cron every minute): `orders(query: "updated_at:>'<checkpoint>'")`, then moves the checkpoint (`ir.config_parameter` `svb_shopify.orders_updated_since`).

`queue_order` is idempotent: no job if a non-failed job for the same order GID exists, or if a sale order with `client_order_ref = "Shopify <name>"` exists.

The job (`_run_order`) **always reads the order again from the Admin API** and ignores the webhook body. Then:

1. skips it if the sale order already exists or the order is cancelled;
2. builds lines: product by SKU (created if missing), quantity, Shopify's gross unit price, tax by rate;
3. discounts: one negative line per discount code and tax rate (from `discountAllocations`), so the VAT of the discount is reduced correctly;
4. shipping: a service line per shipping line, plus a negative line if shipping was discounted;
5. customer: found by e-mail or created from the shipping address;
6. creates the `sale.order`; if the order is `PAID`, `PARTIALLY_PAID` or `AUTHORIZED` it is confirmed: stock is reserved, the delivery is created, and the reservation queues stock jobs, so Shopify gets Odoo's free quantity back;
7. writes the difference between the Odoo total and the Shopify total into the job result (`diferencia +0.00`).

## Taxes: why totals match to the cent

Shopify stores in Europe usually show prices with VAT. Odoo companies are usually configured with prices without tax. Converting each line (17.95 / 1.21 = 14.83 → × 1.21 = 17.94) loses a cent per line.

So when Shopify says `taxesIncluded`, the lines keep Shopify's gross price and get an **included twin** of the sale tax: a copy of the normal tax with `price_include_override = 'tax_included'`, the same accounts and the same tax grids, named "<tax> (IVA incl.)". `_tax()` creates the twin the first time it is needed. Odoo then computes base and tax from the gross price exactly like Shopify, and the VAT reports see the same tax accounts. The company setting stays "prices without tax", so price lists, purchases and manual orders are not affected.

The same twins serve a Point of Sale whose product prices are gross: a fiscal position "shop (VAT included)" that maps each tax to its twin.

## The queue and retries

`svb.shopify.job` fields: `kind` (stock / order), `state` (pending / done / failed), `source` (Odoo change / webhook / poll / manual), product or Shopify order reference, sale order, attempts, next try, result, last error.

- The cron *Shopify: procesar la cola de sincronización* runs every minute, and right after a job is queued (`ir.cron._trigger()` fires after commit), which is why a stock change reaches Shopify in about 3 seconds.
- Each job runs inside a savepoint; after each job the cron commits (`_commit_progress`), so what was already written to Shopify is never rolled back on the Odoo side.
- On failure: attempts + 1, next try after 1, 2, 4, 8 minutes; after `MAX_ATTEMPTS = 5` the job stays `failed` with the error text until someone presses **Retry**.
- 20 jobs per run (`BATCH`); if the batch was full the cron wakes itself again.

## Secrets

`shopify_api.settings()` reads the `[svb_shopify]` section of the file Odoo was started with (`config['config']`). The token is kept in process memory only. The database holds no credentials, so a database backup or a database copy given to a developer does not leak the Shopify secret.

## Odoo 20 notes (things that changed and bit us)

- `ir.config_parameter.get_param/set_param` are gone: typed `get_str/set_str` (and `get_bool`, `get_int`…).
- Access rights file is `security/ir.access.csv` with columns `id,name,model_id,group_id/id,operation,domain`; `model_id` is the model name as a string.
- `price_include` on a tax is computed; the writable field is `price_include_override`.
- `ir.cron._commit_progress(n)` replaces `_notify_progress`.
- After changing Python code: restart Odoo, then upgrade the module (the version is re-read only after a restart).
