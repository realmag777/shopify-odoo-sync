# Shopify ↔ Odoo sync

An Odoo 20 module (`svb_shopify`) that keeps a Shopify store and an Odoo warehouse in step:

| Direction | What happens | How fast |
|---|---|---|
| Odoo → Shopify | Any stock change in Odoo (delivery, receipt, inventory adjustment, reservation of a confirmed order, Point of Sale sale, cancellation) writes the product's **free quantity** (on hand minus reserved) to Shopify | ~3 seconds |
| Shopify → Odoo | A new Shopify order becomes a `sale.order`; a paid order is confirmed at once, the stock is reserved, and the new free quantity goes back to Shopify | seconds (webhook) or up to 1 minute (poll) |

**Who is the authority:** Odoo for stock, Shopify for orders. Odoo never creates orders in Shopify: a manual order in Odoo only lowers the stock, and Shopify gets the new number.

It lives entirely inside Odoo, in Python. No middleware server, no paid connector, no secrets in the database.

## Why it is built this way

- **A queue, not live calls.** A user's click never waits for Shopify and never fails because Shopify is down. Stock changes only create jobs; a cron runs them right after the transaction commits.
- **One job per product while it waits.** Ten stock moves in a row produce one write to Shopify: the quantity is read when the job runs, not when the event happened.
- **Retries you can see.** A failed job is retried after 1, 2, 4 and 8 minutes; after the 5th attempt it stays in **Error** with the message, in a list a person reads (*Inventory → Shopify → Cola de sincronización*), with a **Retry** button.
- **The webhook body is not trusted.** The webhook is checked with HMAC-SHA256 (the app's client secret), and only the order ID is taken from it. The order itself is always read again from the Shopify Admin API, so a forged or altered body cannot change prices or totals.
- **Idempotent.** An order is matched by its Shopify ID and by `client_order_ref = "Shopify #1001"`: repeated webhooks, a webhook and the poll at the same time, or a manual re-run never create a second order.
- **Least privilege for integrations.** Whoever can change stock in Odoo also sets the stock in Shopify, so API accounts get the module's read-only group (*Shopify sync: integración (solo lectura)*) instead of the Sales / Inventory / Purchase user groups. `tools/rights-check.py` proves it for your own user.
- **Totals match to the cent.** When the shop's prices include VAT, the order lines go into Odoo with the shop's gross prices and an "included" twin of the sale tax (same accounts and tax grids), so Odoo splits base and tax exactly like Shopify did. Dividing by 1.21 and rounding lost a cent per line.

## Requirements

- Odoo **20** (Community or Enterprise), module `sale_stock` (Sales + Inventory). Tested with the official Docker image `odoo:20.0-20261015` and PostgreSQL 17.
- Python package `requests` (already in the official Odoo image).
- A Shopify store and an app created in the **Shopify Dev Dashboard** in the **same organization** as the store, so the module can use the *client credentials* grant (client ID + secret → a 24-hour Admin API token, kept in memory).
- App scopes: `read_orders`, `read_products`, `read_inventory`, `write_inventory`, `read_locations`.
- Products are matched by **SKU**: Shopify variant SKU = Odoo *Internal Reference* (`default_code`). Products without a SKU are ignored.

## Quick start

1. Copy the `svb_shopify` folder into a directory on Odoo's `addons_path`.
2. Add a section to `odoo.conf` (keep the file out of git, it holds the secret):

   ```ini
   [svb_shopify]
   store = your-store.myshopify.com
   api_version = 2026-10
   client_id = <app client ID>
   client_secret = <app client secret>
   ; Name of the Shopify location that mirrors the Odoo warehouse (empty = the shop's primary location)
   location = My warehouse
   ```

3. Restart Odoo, then *Apps → Update Apps List*, find **San Vicente Bio: Shopify sync** and install it.
4. *Inventory → Shopify → Cola de sincronización* → **Enviar todo el stock a Shopify** — pushes every product with a SKU once. From now on every stock change is synced by itself.
5. Orders: on a laptop the poll (every minute) is enough. In production register a webhook, see [docs/SETUP.md](docs/SETUP.md#5-webhook-production).

Full step-by-step instructions: [docs/SETUP.md](docs/SETUP.md).

## Documentation

| File | What is inside |
|---|---|
| [docs/SETUP.md](docs/SETUP.md) | Shopify app, odoo.conf, installation, first sync, webhook, production checklist |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | How the module works inside: the stock hook, the queue, order import, taxes, files |
| [docs/USAGE.md](docs/USAGE.md) | Day-to-day: the queue screen, buttons, what errors mean, how to test it by hand |
| [docs/SECURITY.md](docs/SECURITY.md) | What was attacked and how it held, the hardening advice for a live Odoo |
| [CHANGELOG.md](CHANGELOG.md) | Versions |
| [tools/](tools/) | Node.js helper scripts (queue viewer, signed webhook sender, webhook security check) and `rights-check.py` for Odoo user rights |

## Limitations

- **Spain-flavoured defaults.** The interface strings are in Spanish, the fallback VAT rate is 21 % (`DEFAULT_RATE`), the tax twin is named "(IVA incl.)" and the result messages print €. Change them in `models/svb_shopify_job.py` for another country.
- **One warehouse ↔ one Shopify location.** The first warehouse of the company is mirrored to one location.
- **Not synced yet:** order cancellations and refunds (Shopify → Odoo), fulfilment with tracking number (Odoo → Shopify), prices and new products, marketplace (third-party seller) lines.
- **Errors of the poll itself** (for example Shopify unreachable) are only in the Odoo log, not in the queue.
- Webhook registration is manual (one GraphQL call, shown in the setup guide).

## Origin

Built for the *San Vicente Bio* demo (a fictional organic-food shop on Shopify Plus with Odoo as the ERP) and verified on real test orders there: totals equal to Shopify to the cent, stock round trips in about 3 seconds.

## Licence

MIT, see [LICENSE](LICENSE). Author: Rostislav Sofronov ([realmag777](https://github.com/realmag777)).
