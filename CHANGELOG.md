# Changelog

## 20.0.1.1.0 — 2026-11-03

- Shopify order lines keep the shop's VAT-included prices with an "included" twin of the sale tax: Odoo totals now equal Shopify totals to the cent (1.0 lost a cent per line).
- Licence metadata set to MIT ("Other OSI approved licence"), like the repository.

## 20.0.1.0.0 — 2026-11-03

- First version: stock hook on `stock.quant`, job queue with retries, stock push of the free quantity, order import by webhook (HMAC) or poll, queue screen with buttons.
- Verified on a development store: full stock push, quotation confirm/cancel round trip in about 3 seconds, real test orders imported in 7–11 seconds.
