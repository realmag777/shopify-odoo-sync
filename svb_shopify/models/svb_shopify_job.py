# The sync queue. Nothing talks to Shopify inside a user's click: changes only create jobs,
# and the cron "Shopify: process the sync queue" runs them. A failed job is retried after
# 1, 2, 4, 8 minutes; after MAX_ATTEMPTS it stays in "Error" with the message, for a person.
import logging
from datetime import datetime, timedelta, timezone

from odoo import Command, api, fields, models
from odoo.exceptions import UserError

from .. import shopify_api as shopify

_logger = logging.getLogger(__name__)

MAX_ATTEMPTS = 5
BATCH = 20
CHECKPOINT = 'svb_shopify.orders_updated_since'
# Spain's general IVA, used only if Shopify sent no tax lines for a taxable product line.
DEFAULT_RATE = 0.21

# Order fields read from the Admin API. No `customer { ... }`: that object needs the
# read_customers scope; the order's own email and shipping address are enough.
ORDER_FIELDS = '''
  id name updatedAt test displayFinancialStatus cancelledAt taxesIncluded email discountCodes
  shippingAddress { name address1 city zip countryCodeV2 phone }
  totalPriceSet { shopMoney { amount currencyCode } }
  shippingLines(first: 10) { nodes { title originalPriceSet { shopMoney { amount } } discountedPriceSet { shopMoney { amount } } taxLines { rate } } }
  lineItems(first: 100) { nodes { sku name quantity originalUnitPriceSet { shopMoney { amount } } totalDiscountSet { shopMoney { amount } }
    discountAllocations { allocatedAmountSet { shopMoney { amount } } discountApplication { __typename ... on DiscountCodeApplication { code } ... on AutomaticDiscountApplication { title } } }
    taxLines { rate } } }'''


def _money(value):
    return float(((value or {}).get('shopMoney') or {}).get('amount') or 0)


def _round2(n):
    return round(n + 1e-9, 2)


class SvbShopifyJob(models.Model):
    _name = 'svb.shopify.job'
    _description = 'Shopify sync job'
    _order = 'id desc'

    kind = fields.Selection(
        [('stock', 'Stock Odoo → Shopify'), ('order', 'Pedido Shopify → Odoo')],
        required=True, readonly=True)
    state = fields.Selection(
        [('pending', 'En cola'), ('done', 'Hecho'), ('failed', 'Error')],
        default='pending', required=True, index=True)
    source = fields.Selection(
        [('odoo', 'Cambio en Odoo'), ('webhook', 'Webhook'), ('poll', 'Sondeo'), ('manual', 'Manual')],
        readonly=True)
    product_id = fields.Many2one('product.product', readonly=True, index=True)
    shopify_ref = fields.Char('Shopify', readonly=True, index=True,
                              help='Order GID (gid://shopify/Order/...) for order jobs.')
    shopify_name = fields.Char('Pedido Shopify', readonly=True)
    sale_order_id = fields.Many2one('sale.order', string='Pedido Odoo', readonly=True)
    attempts = fields.Integer(readonly=True)
    next_try = fields.Datetime('Próximo intento', default=fields.Datetime.now, index=True)
    done_at = fields.Datetime('Hecho el', readonly=True)
    result = fields.Char(readonly=True)
    last_error = fields.Text('Último error', readonly=True)

    @api.depends('kind', 'product_id', 'shopify_name')
    def _compute_display_name(self):
        for job in self:
            subject = job.product_id.default_code if job.kind == 'stock' else job.shopify_name or job.shopify_ref
            job.display_name = f'{dict(self._fields["kind"].selection)[job.kind]}: {subject}'

    # ------------------------------------------------------------------ queueing

    @api.model
    def queue_stock(self, products, source='odoo'):
        """One pending job per product: the quantity is read when the job runs, so ten stock
        moves in a row still produce a single write to Shopify."""
        if not shopify.configured():
            return
        waiting = self.search([('kind', '=', 'stock'), ('state', '=', 'pending'),
                               ('product_id', 'in', products.ids)]).product_id
        new = products.filtered(lambda p: p.default_code) - waiting
        if new:
            self.create([{'kind': 'stock', 'product_id': p.id, 'source': source} for p in new])
            self._wake_up()

    @api.model
    def queue_order(self, gid, name=None, source='poll'):
        """Idempotent: the same Shopify order never gets a second job (webhooks may repeat)."""
        if self.search_count([('kind', '=', 'order'), ('shopify_ref', '=', gid), ('state', '!=', 'failed')]):
            return False
        if name and self.env['sale.order'].sudo().search_count([('client_order_ref', '=', f'Shopify {name}')]):
            return False
        job = self.create({'kind': 'order', 'shopify_ref': gid, 'shopify_name': name, 'source': source})
        self._wake_up()
        return job

    def _wake_up(self):
        # Runs the queue cron as soon as this transaction commits instead of waiting for its minute.
        self.env.ref('svb_shopify.cron_process_jobs').sudo()._trigger()

    # ------------------------------------------------------------------ cron entry points

    @api.model
    def _cron_process(self):
        jobs = self.search([('state', '=', 'pending'), ('next_try', '<=', fields.Datetime.now())],
                           order='id', limit=BATCH)
        for job in jobs:
            job._run()
            # Commit after each job: what was already written to Shopify must not be rolled back here.
            self.env['ir.cron']._commit_progress(1)
        if len(jobs) == BATCH:
            self._wake_up()

    @api.model
    def _cron_pull_orders(self):
        """Safety net and laptop mode: asks Shopify for orders changed since the last check.
        In production the webhook brings them in seconds and this poll only catches lost ones."""
        if not shopify.configured():
            return
        params = self.env['ir.config_parameter'].sudo()
        # Odoo 20: typed get_str/set_str replace get_param/set_param.
        since = params.get_str(CHECKPOINT)
        if not since:
            # First run: start from now; an older order is imported by sending its webhook by hand.
            params.set_str(CHECKPOINT, datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'))
            return
        data = shopify.gql(
            'query ($q: String) { orders(first: 50, sortKey: UPDATED_AT, query: $q) { nodes { id name updatedAt } } }',
            {'q': f"updated_at:>'{since}'"})
        nodes = data['orders']['nodes']
        for node in nodes:
            self.queue_order(node['id'], node['name'], source='poll')
        if nodes:
            params.set_str(CHECKPOINT, max(n['updatedAt'] for n in nodes))

    # ------------------------------------------------------------------ buttons

    def action_retry(self):
        self.filtered(lambda j: j.state != 'done').write(
            {'state': 'pending', 'attempts': 0, 'next_try': fields.Datetime.now()})
        self._wake_up()

    @api.model
    def action_push_all_stock(self):
        products = self.env['product.product'].search([('default_code', '!=', False), ('is_storable', '=', True)])
        self.queue_stock(products, source='manual')
        return self._notify(f'{len(products)} productos en cola')

    @api.model
    def action_pull_orders_now(self):
        self._cron_pull_orders()
        return self._notify('Pedidos consultados en Shopify')

    def _notify(self, message):
        return {'type': 'ir.actions.client', 'tag': 'display_notification',
                'params': {'message': message, 'type': 'success', 'next': {'type': 'ir.actions.client', 'tag': 'soft_reload'}}}

    # ------------------------------------------------------------------ running one job

    def _run(self):
        self.ensure_one()
        try:
            with self.env.cr.savepoint():
                result = self._run_stock() if self.kind == 'stock' else self._run_order()
            self.write({'state': 'done', 'result': result, 'last_error': False, 'done_at': fields.Datetime.now()})
        except Exception as e:  # noqa: BLE001 - every failure must end up in the job, not in the cron log only
            attempts = self.attempts + 1
            _logger.warning('Shopify job %s failed (attempt %s): %s', self.id, attempts, e)
            self.write({
                'attempts': attempts,
                'last_error': str(e)[:2000],
                'state': 'failed' if attempts >= MAX_ATTEMPTS else 'pending',
                'next_try': fields.Datetime.now() + timedelta(minutes=2 ** (attempts - 1)),
            })

    def _run_stock(self):
        product = self.product_id
        warehouse = self.env['stock.warehouse'].search([('company_id', '=', self.env.company.id)], limit=1)
        # Free quantity = on hand minus what confirmed orders have reserved: what is left to sell.
        target = max(0, int(product.with_context(warehouse_id=warehouse.id).free_qty))
        location = shopify.location()
        item = self._inventory_item(product)
        level = shopify.gql(
            '''query ($item: ID!, $loc: ID!) { inventoryItem(id: $item) {
                 inventoryLevel(locationId: $loc) { quantities(names: ["available"]) { quantity } } } }''',
            {'item': item, 'loc': location['id']})['inventoryItem']['inventoryLevel']
        if not level:
            data = shopify.gql(
                '''mutation ($item: ID!, $loc: ID!, $key: String!) {
                     inventoryActivate(inventoryItemId: $item, locationId: $loc) @idempotent(key: $key) { userErrors { field message } } }''',
                {'item': item, 'loc': location['id'], 'key': shopify.idempotency_key()})
            shopify.check(data['inventoryActivate'], 'inventoryActivate')
        current = level['quantities'][0]['quantity'] if level else None
        if current == target:
            return f'{product.default_code}: ya {target} en Shopify'
        data = shopify.gql(
            '''mutation ($input: InventorySetQuantitiesInput!, $key: String!) {
                 inventorySetQuantities(input: $input) @idempotent(key: $key) { userErrors { code field message } } }''',
            {'input': {
                'name': 'available',
                'reason': 'correction',
                # Shown in Shopify's inventory history next to the change.
                'referenceDocumentUri': f'logistics://odoo.svb/svb.shopify.job/{self.id}',
                # changeFromQuantity null = overwrite without the concurrency check: Odoo is the authority.
                'quantities': [{'inventoryItemId': item, 'locationId': location['id'],
                                'quantity': target, 'changeFromQuantity': None}],
            }, 'key': shopify.idempotency_key()})
        shopify.check(data['inventorySetQuantities'], 'inventorySetQuantities')
        return f'{product.default_code}: Shopify {current if current is not None else "—"} → {target}'

    def _inventory_item(self, product):
        if not product.svb_shopify_inventory_item:
            sku = product.default_code.replace("'", "\\'")
            nodes = shopify.gql(
                'query ($q: String) { productVariants(first: 2, query: $q) { nodes { sku inventoryItem { id } } } }',
                {'q': f"sku:'{sku}'"})['productVariants']['nodes']
            match = [n for n in nodes if n['sku'] == product.default_code]
            if not match:
                raise UserError(f'SKU {product.default_code} no existe en Shopify')
            product.svb_shopify_inventory_item = match[0]['inventoryItem']['id']
        return product.svb_shopify_inventory_item

    # ------------------------------------------------------------------ Shopify order -> sale.order

    def _run_order(self):
        # The webhook body is not trusted for content: the order is always read again from the API.
        order = shopify.gql(f'query ($id: ID!) {{ order(id: $id) {{ {ORDER_FIELDS} }} }}', {'id': self.shopify_ref})['order']
        if not order:
            raise UserError(f'Order {self.shopify_ref} not found in Shopify')
        self.shopify_name = order['name']
        ref = f"Shopify {order['name']}"
        SaleOrder = self.env['sale.order'].sudo()
        existing = SaleOrder.search([('client_order_ref', '=', ref)], limit=1)
        if existing:
            self.sale_order_id = existing
            return f'ya estaba en Odoo: {existing.name}'
        if order.get('cancelledAt'):
            return 'cancelado en Shopify, no se importa'

        # Prices go in exactly as Shopify shows them. When the shop's prices include IVA, the lines get
        # the "IVA included" twin of the sale tax, so Odoo splits base and tax the same way Shopify did
        # (dividing by 1.21 and rounding to the cent lost a cent per line).
        lines, discounts = [], {}
        incl = order['taxesIncluded']
        for li in order['lineItems']['nodes']:
            rate = sum(float(t['rate']) for t in li['taxLines']) if li['taxLines'] else (DEFAULT_RATE if incl else 0)
            gross = _money(li['originalUnitPriceSet'])
            product = self._product(li['sku'], li['name'], gross, rate)
            lines.append(Command.create({
                'product_id': product.id, 'product_uom_qty': li['quantity'], 'price_unit': gross,
                'tax_ids': [Command.set(self._tax(rate, 'consu', incl).ids)],
            }))
            # Discount Functions and codes live in discountAllocations; totalDiscountSet can be 0.
            allocations = li.get('discountAllocations') or []
            if allocations:
                for a in allocations:
                    app = a.get('discountApplication') or {}
                    code = app.get('code') or app.get('title') or 'automático'
                    discounts[(code, rate)] = discounts.get((code, rate), 0) + _money(a['allocatedAmountSet'])
            elif _money(li['totalDiscountSet']):
                code = ', '.join(order.get('discountCodes') or []) or 'automático'
                discounts[(code, rate)] = discounts.get((code, rate), 0) + _money(li['totalDiscountSet'])

        # One negative line per code and tax rate, so the IVA of the discount is reduced correctly.
        if discounts:
            disc_product = self._service('SHOPIFY-DESCUENTO', 'Descuento Shopify')
            for (code, rate), gross in discounts.items():
                lines.append(Command.create({
                    'product_id': disc_product.id, 'name': f'Descuento Shopify ({code})', 'product_uom_qty': 1,
                    'price_unit': -_round2(gross),
                    'tax_ids': [Command.set(self._tax(rate, 'consu', incl).ids)],
                }))

        ship_product = self._service('SHOPIFY-ENVIO', 'Envío Shopify')
        for sl in order['shippingLines']['nodes']:
            rate = sum(float(t['rate']) for t in sl['taxLines'])
            tax = self._tax(rate, 'service', incl)
            original, paid = _money(sl['originalPriceSet']), _money(sl['discountedPriceSet'])
            lines.append(Command.create({'product_id': ship_product.id, 'name': f"Envío: {sl['title']}",
                                         'product_uom_qty': 1, 'price_unit': original, 'tax_ids': [Command.set(tax.ids)]}))
            if paid < original:
                lines.append(Command.create({'product_id': ship_product.id, 'name': 'Descuento de envío',
                                             'product_uom_qty': 1, 'price_unit': -_round2(original - paid),
                                             'tax_ids': [Command.set(tax.ids)]}))

        so = SaleOrder.create({
            'partner_id': self._partner(order).id,
            'client_order_ref': ref,
            'origin': f"Shopify {order['id'].split('/')[-1]}{' (test)' if order.get('test') else ''}",
            'order_line': lines,
        })
        # A paid order is confirmed: stock gets reserved, the delivery is created, and the
        # reservation queues a stock job, so Shopify gets Odoo's free quantity back.
        if order['displayFinancialStatus'] in ('PAID', 'PARTIALLY_PAID', 'AUTHORIZED'):
            so.action_confirm()
        self.sale_order_id = so
        diff = so.amount_total - float(order['totalPriceSet']['shopMoney']['amount'])
        return f'{so.name} ({so.state}), {so.amount_total:.2f} €, diferencia {diff:+.2f}'

    def _product(self, sku, name, gross, rate):
        Product = self.env['product.product'].sudo()
        found = sku and Product.search([('default_code', '=', sku)], limit=1)
        if found:
            return found
        return Product.create({'name': name, 'default_code': sku or False, 'type': 'consu', 'is_storable': True,
                               'list_price': _round2(gross / (1 + rate))})

    def _service(self, code, name):
        Product = self.env['product.product'].sudo()
        return Product.search([('default_code', '=', code)], limit=1) or Product.create(
            {'name': name, 'default_code': code, 'type': 'service', 'sale_ok': True, 'purchase_ok': False, 'list_price': 0})

    def _tax(self, rate, scope, included=False):
        if not rate:
            return self.env['account.tax']
        Tax = self.env['account.tax'].sudo()
        domain = [('type_tax_use', '=', 'sale'), ('amount_type', '=', 'percent'), ('amount', '=', _round2(rate * 100)),
                  ('tax_scope', 'in', [scope, False]), ('company_id', '=', self.env.company.id)]
        tax = Tax.search(domain + [('price_include', '=', included)], limit=1)
        if not tax and included:
            # The localization ships only tax-excluded sale taxes. The "IVA included" twin is a copy with the
            # same accounts and tax grids, so reports and the IVA return see it as the same tax.
            base = Tax.search(domain + [('price_include', '=', False)], limit=1)
            if base:
                tax = base.copy({'name': f'{base.name} (IVA incl.)', 'price_include_override': 'tax_included'})
        if not tax:
            raise UserError(f'No Odoo sale tax of {rate * 100:g} % ({scope})')
        return tax

    def _partner(self, order):
        Partner = self.env['res.partner'].sudo()
        email = order.get('email')
        found = email and Partner.search([('email', '=ilike', email)], limit=1)
        if found:
            return found
        a = order.get('shippingAddress') or {}
        country = a.get('countryCodeV2') and self.env['res.country'].search([('code', '=', a['countryCodeV2'])], limit=1)
        return Partner.create({
            'name': a.get('name') or email or f"Cliente Shopify {order['name']}",
            'email': email or False, 'street': a.get('address1') or False, 'city': a.get('city') or False,
            'zip': a.get('zip') or False, 'phone': a.get('phone') or False, 'country_id': country.id if country else False,
        })
