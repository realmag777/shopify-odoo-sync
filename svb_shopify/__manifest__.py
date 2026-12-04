{
    'name': 'San Vicente Bio: Shopify sync',
    'version': '20.0.1.2.0',
    'summary': 'Two-way sync with Shopify: Odoo stock -> Shopify, Shopify orders -> Odoo, through a job queue',
    'description': """
Odoo is the source of truth for stock, Shopify for orders.

* Any stock change in the warehouse (delivery, receipt, inventory adjustment, reservation of a
  confirmed quotation) queues a job that writes the new free quantity to Shopify.
* Shopify orders reach Odoo through a webhook (needs a public URL) or a poll every minute
  (works on a laptop); each one becomes a job that creates the sale.order.
* Jobs retry with a growing pause and stop after 5 attempts in the "Error" state,
  where a person sees them (Inventory -> Shopify -> Sync queue).

Shopify credentials are read from the [svb_shopify] section of odoo.conf;
nothing secret is stored in the database.
""",
    'category': 'Inventory/Inventory',
    'author': 'Rostislav Sofronov (realmag777)',
    'website': 'https://github.com/realmag777/shopify-odoo-sync',
    # MIT, like the repository (Odoo has no "MIT" value in its licence list).
    'license': 'Other OSI approved licence',
    'depends': ['sale_stock'],
    'data': [
        'security/svb_shopify_groups.xml',
        'security/ir.access.csv',
        'data/ir_cron.xml',
        'views/svb_shopify_job_views.xml',
    ],
    'installable': True,
}
