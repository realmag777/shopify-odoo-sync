# Usage

## The queue screen

*Inventory → Shopify → Cola de sincronización.* One row per job, newest first.

| Column | Meaning |
|---|---|
| Kind | `Stock Odoo → Shopify` or `Pedido Shopify → Odoo` |
| Source | `Cambio en Odoo` (a stock move), `Webhook`, `Sondeo` (found by the poll), `Manual` (a button) |
| State | `En cola` waiting, `Hecho` done, `Error` gave up after 5 attempts |
| Result | what was done, e.g. `SKU-03: Shopify 22 → 20`, `S00017 (sale), 40.62 €, diferencia +0.00` |
| Last error | hidden column; the message of the last failure |

Buttons above the list:

- **Enviar todo el stock a Shopify** — queue every product with a SKU (a full reconciliation; safe to press any time).
- **Traer pedidos ahora** — ask Shopify for new orders now instead of waiting for the poll.
- **Reintentar** — retry the selected jobs (also on the form of a failed job).

Filters: *En cola*, *Error*, *Stock*, *Pedidos*.

## What the errors mean

| Error text | Cause | Fix |
|---|---|---|
| `SKU … no existe en Shopify` | the Odoo Internal Reference has no matching variant SKU in Shopify | fix the SKU on either side, press **Reintentar** |
| `Active Shopify location "…" not found` | `location` in odoo.conf does not match an active location name | fix odoo.conf, restart Odoo, retry |
| `Token request failed: HTTP 400/401` | wrong client ID or secret, or the app is not installed on the store | check odoo.conf and the app installation |
| `… is empty in the [svb_shopify] section of odoo.conf` | the section is missing or incomplete | add it, restart Odoo |
| `GraphQL: … ACCESS_DENIED` | a scope is missing | add the scope in the Dev Dashboard, release, reinstall |
| `No Odoo sale tax of 21 % (consu)` | the order's VAT rate has no sale tax in Odoo | install the localization's taxes or create the tax |

If the module is installed but the `[svb_shopify]` section is missing, stock changes do not even create jobs (nothing to send them with).

## Try it by hand

1. **Stock.** Create a quotation in Odoo for a product with a SKU and confirm it. Within seconds a job appears and the product's available quantity in the Shopify admin goes down. Cancel the order: the number comes back.
2. **Order.** Place a test order in the store (Bogus gateway or test mode). Within a minute it appears in *Sales → Orders* with customer reference `Shopify #100x`, and the queue shows a `Pedido Shopify → Odoo` job with `diferencia +0.00`.
3. **Error and retry.** Change a product's Internal Reference to something Shopify does not know and confirm an order with it: the job retries (1, 2, 4, 8 min) and ends in `Error` with `SKU … no existe en Shopify`. Put the SKU back and press **Reintentar**.

## Helper scripts (tools/)

Node.js 20+, no dependencies. Copy `tools/.env.example` to `tools/.env` and fill it in (Odoo URL, database, an API key of an Odoo user with Inventory administrator rights, and the Shopify client secret for the webhook scripts).

```bash
node tools/jobs.mjs              # last 30 jobs
node tools/jobs.mjs push         # queue a full stock push, then list
node tools/jobs.mjs pull         # poll Shopify for new orders now, then list
node tools/send-webhook.mjs gid://shopify/Order/1234567890 "#1001"   # import one order through a signed webhook
node tools/security-check.mjs gid://shopify/Order/1234567890 "#1001" # forged/replayed webhooks, must all be rejected or ignored
```

`security-check.mjs` needs an order that is already in Odoo: it then proves that forged requests get `401` and that the real signed webhook, repeated, creates nothing new.

## Checking an API user's rights

`tools/rights-check.py` runs inside Odoo (not Node): set `LOGIN`, `SKU` and `DRAFT_PURCHASES` at the top, then

```bash
odoo shell -d <database> --no-http < tools/rights-check.py
```

With the official Docker image, copy the file into the container first and add the database connection options (`--db_host`, `--db_user`, `--db_password`). Every try is rolled back; the last line says how many holes were found.
