import json
import logging

from odoo import http
from odoo.http import request

from .. import shopify_api as shopify

_logger = logging.getLogger(__name__)


class ShopifyWebhook(http.Controller):
    """Webhook orders/create (or orders/paid) from Shopify.

    Shopify waits only a few seconds and retries on errors, so the handler does the minimum:
    checks the HMAC signature, queues a job with the order id and answers 200 at once.
    The order itself is read later by the job from the API (the body is not trusted for content).
    Needs a public HTTPS URL: https://<odoo>/svb_shopify/webhook/orders
    """

    @http.route('/svb_shopify/webhook/orders', type='http', methods=['POST'], auth='public', csrf=False)
    def orders(self):
        raw = request.httprequest.get_data()
        if not shopify.valid_webhook(raw, request.httprequest.headers.get('X-Shopify-Hmac-Sha256')):
            _logger.warning('Shopify webhook with a bad signature rejected')
            return request.make_response('bad signature', status=401)
        body = json.loads(raw or b'{}')
        gid = body.get('admin_graphql_api_id')
        if not gid:
            return request.make_response('no order id', status=400)
        request.env['svb.shopify.job'].sudo().queue_order(gid, body.get('name'), source='webhook')
        return request.make_response('ok')
