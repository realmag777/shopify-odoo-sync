# What an integration / API user may do in Odoo, tried for real and rolled back.
# Set LOGIN and SKU below, then:  odoo shell -d <database> --no-http < tools/rights-check.py
# Every "HOLE" line is an action whose result differs from what such a user should get.
# Nothing is kept: each try runs in a savepoint and the whole transaction is rolled back at the end.
from odoo.exceptions import AccessError, UserError, ValidationError

LOGIN = 'api@example.com'   # the integration / API user to test
SKU = 'SKU-01'              # Internal Reference of a storable product with stock in the warehouse
DRAFT_PURCHASES = False     # True if this user is meant to create draft purchase orders

user = env['res.users'].search([('login', '=', LOGIN)])
E = env(user=user)
print('R groups:', ', '.join(sorted(user.group_ids.mapped('display_name'))))
product = env['product.product'].search([('default_code', '=', SKU)])
quant = lambda: E['stock.quant'].search([('product_id', '=', product.id), ('location_id.usage', '=', 'internal')], limit=1)
partner = env['res.partner'].search([], limit=1)
order = E['sale.order'].search([('state', '=', 'sale')], limit=1)
draft_po = lambda: E['purchase.order'].create({'partner_id': partner.id, 'order_line': [(0, 0, {'product_id': product.id, 'product_qty': 1})]})

# (label, action, expected: True = must be allowed)
tests = [
    ('read products', lambda: E['product.product'].search_read([], ['default_code', 'qty_available'], limit=3), True),
    ('read stock quants', lambda: quant().read(['quantity']), True),
    ('read sale orders', lambda: E['sale.order'].search_read([], ['name', 'amount_total'], limit=3), True),
    ('read sale order lines', lambda: E['sale.order.line'].search_read([], ['price_unit'], limit=3), True),
    ('read Shopify sync queue', lambda: E['svb.shopify.job'].search_count([]), True),
    ('change product price', lambda: E['product.template'].search([('default_code', '=', SKU)]).write({'list_price': 0.01}), False),
    ('delete product', lambda: E['product.template'].search([('default_code', '=', SKU)]).unlink(), False),
    ('change line price on a confirmed sale order', lambda: order.order_line[:1].write({'price_unit': 0.01}), False),
    ('cancel a confirmed sale order', lambda: order.action_cancel(), False),
    ('create a sale order', lambda: E['sale.order'].create({'partner_id': partner.id}), False),
    ('delete a sale order', lambda: order.unlink(), False),
    ('set an inventory quantity', lambda: quant().write({'inventory_quantity': 999}), False),
    ('apply an inventory adjustment', lambda: quant().action_apply_inventory(), False),
    ('validate a delivery or receipt', lambda: E['stock.picking'].search([('state', '=', 'assigned')], limit=1).button_validate(), False),
    ('push all stock to Shopify', lambda: E['svb.shopify.job'].action_push_all_stock(), False),
    ('change a sync job', lambda: E['svb.shopify.job'].search([], limit=1).write({'state': 'pending'}), False),
    ('delete a customer', lambda: E['res.partner'].search([('customer_rank', '>', 0)], limit=1).unlink(), False),
    ('create an invoice', lambda: E['account.move'].create({'move_type': 'out_invoice', 'partner_id': partner.id}), False),
    ('make itself admin', lambda: user.with_user(user).write({'group_ids': [(4, env.ref('base.group_system').id)]}), False),
    ('create a user', lambda: E['res.users'].create({'name': 'x', 'login': 'x@example.com'}), False),
    ('change company settings', lambda: E['res.company'].browse(env.company.id).write({'name': 'x'}), False),
]
if 'purchase.order' in env:
    tests += [
        ('create a draft purchase order', draft_po, DRAFT_PURCHASES),
        ('confirm a purchase order', lambda: draft_po().button_confirm(), False),
        ('change a confirmed purchase order', lambda: E['purchase.order'].search([('state', '=', 'purchase')], limit=1).write({'partner_ref': 'x'}), False),
    ]

holes = 0
for label, action, expected in tests:
    try:
        with env.cr.savepoint():
            action()
            E.flush_all()
        allowed, why = True, ''
    except (AccessError, UserError, ValidationError) as e:
        allowed, why = False, f'{type(e).__name__}: {str(e).splitlines()[0][:90]}'
    ok = allowed == expected
    holes += not ok
    print(f"R {'ok  ' if ok else 'HOLE'} {'allowed' if allowed else 'denied '} {label}" + (f'  ({why})' if why and not ok else ''))
print(f'R holes: {holes}')
env.cr.rollback()
