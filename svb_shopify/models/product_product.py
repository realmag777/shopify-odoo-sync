from odoo import fields, models


class ProductProduct(models.Model):
    _inherit = 'product.product'

    # Filled on the first stock push: Shopify's inventory item of the variant with the same SKU.
    svb_shopify_inventory_item = fields.Char(string='Shopify inventory item', copy=False, readonly=True)
