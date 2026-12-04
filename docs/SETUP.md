# Setup

From an empty Shopify app to a store and an Odoo that stay in step. About 20 minutes.

## 1. Shopify app

1. Open the [Shopify Dev Dashboard](https://dev.shopify.com/dashboard) in the organization that owns the store and create an app.
2. In the app's **Access** settings give it these Admin API scopes:

   | Scope | Used for |
   |---|---|
   | `read_orders` | reading orders (poll, webhook, import) |
   | `read_products` | finding a variant by SKU |
   | `write_inventory` (includes `read_inventory`) | reading and setting available quantities |
   | `read_locations` | finding the location that mirrors the Odoo warehouse |

3. Release a version of the app and install it on the store.
4. Copy the **client ID** and **client secret** from the app's settings.

The module uses the *client credentials* grant: it exchanges the client ID and secret for an Admin API token valid for 24 hours and keeps it in memory. This only works when the app and the store are in the same organization (a custom app of your own store). A public app distributed to other merchants would need the OAuth flow instead.

## 2. Products

Products are matched by SKU. For every product that must be synced:

- Shopify: the variant's **SKU**;
- Odoo: the product's **Internal Reference** (`default_code`), the same string; the product type must be *Goods* with *Track Inventory* on (`is_storable`).

Products without a SKU are ignored in both directions. A Shopify order line whose SKU does not exist in Odoo creates the product in Odoo (net price = Shopify price / (1 + VAT)).

## 3. odoo.conf

Add a section of its own to the Odoo configuration file (not to `[options]`: Odoo warns about unknown options there on every start):

```ini
[svb_shopify]
store = your-store.myshopify.com
api_version = 2026-10
client_id = <app client ID>
client_secret = <app client secret>
; Shopify location that mirrors the Odoo warehouse, by name. Empty = the shop's primary location.
location = My warehouse
```

The file holds the client secret: keep it out of git, readable only by the Odoo user. Nothing secret goes into the database.

Where the file usually is:

| Installation | Path |
|---|---|
| Debian / Ubuntu package | `/etc/odoo/odoo.conf` |
| Official Docker image | `/etc/odoo/odoo.conf` inside the container (usually mounted from the host) |
| Source install | the file given with `-c`, or `~/.odoorc` |

## 4. Install the module

1. Copy the `svb_shopify` folder into a directory listed in `addons_path`.
2. Restart Odoo (it reads `odoo.conf` and the Python code only at start).
3. *Apps → Update Apps List*, search for **Shopify sync**, **Activate**.
4. Open *Inventory → Shopify → Cola de sincronización* and press **Enviar todo el stock a Shopify**. One job per product with a SKU; within a minute each one shows `Hecho` with a result such as `SKU-01: Shopify 18 → 48` or `SKU-01: ya 22 en Shopify` (already equal).

From now on every stock change in Odoo is pushed by itself.

**Orders.** The cron *Shopify: traer pedidos nuevos* asks Shopify every minute for orders changed since the last check. On its first run it only records "now" as the starting point: older orders are not imported. To import an older order once, send its webhook by hand (`tools/send-webhook.mjs`, see [USAGE.md](USAGE.md)).

## 5. Webhook (production)

The poll works anywhere, even on a laptop. In production let Shopify call Odoo directly, so orders arrive in seconds, and keep the poll as a safety net (set the cron to every 15 minutes).

The endpoint is `https://<your-odoo>/svb_shopify/webhook/orders`. Odoo must be reachable over HTTPS. If the Odoo server hosts several databases, add `?db=<name>` or set `dbfilter`.

Register it once with the app's token (GraphQL Admin API):

```graphql
mutation {
  webhookSubscriptionCreate(
    topic: ORDERS_CREATE
    webhookSubscription: { uri: "https://your-odoo.example.com/svb_shopify/webhook/orders", format: JSON }
  ) {
    webhookSubscription { id }
    userErrors { field message }
  }
}
```

`ORDERS_PAID` works as well (the handler only needs the order ID). Order topics carry customer data: Shopify may ask you to request *protected customer data* access for the app in the Dev Dashboard before it accepts the subscription.

Every webhook is checked with HMAC-SHA256 and the client secret; a wrong or missing signature gets `401`.

## 6. Production checklist

- [ ] `odoo.conf` outside the web root and out of git; `client_secret` only there.
- [ ] Database manager closed: `list_db = False` (see [SECURITY.md](SECURITY.md#hardening-a-live-odoo)).
- [ ] Odoo behind HTTPS (nginx or similar) with `proxy_mode = True`.
- [ ] Poll cron moved to every 15 minutes once the webhook is registered.
- [ ] Integration / API users get the group **Shopify sync: integración (solo lectura)** instead of Sales / Inventory / Purchase user groups: whoever can adjust stock in Odoo also sets the stock in Shopify. Check with `tools/rights-check.py` (see [SECURITY.md](SECURITY.md)).
- [ ] Someone watches the queue for `Error` jobs (filter *Error* in the queue list).
- [ ] A backup of the database before the first full stock push.
