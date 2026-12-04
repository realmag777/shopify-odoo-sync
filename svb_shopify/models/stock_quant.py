from odoo import models


class StockQuant(models.Model):
    _inherit = 'stock.quant'

    # Every change of on-hand or reserved quantity goes through these two methods: deliveries,
    # receipts, inventory adjustments, and reservations when a quotation becomes an order.
    # Each one only queues a job; Shopify is called later by the cron, outside the user's transaction.

    def _update_available_quantity(self, product_id, location_id, *args, **kwargs):
        result = super()._update_available_quantity(product_id, location_id, *args, **kwargs)
        self._svb_shopify_queue(product_id, location_id)
        return result

    def _update_reserved_quantity(self, product_id, location_id, *args, **kwargs):
        result = super()._update_reserved_quantity(product_id, location_id, *args, **kwargs)
        self._svb_shopify_queue(product_id, location_id)
        return result

    def _svb_shopify_queue(self, product, location):
        if product.default_code and location.warehouse_id:
            self.env['svb.shopify.job'].sudo().queue_stock(product)
