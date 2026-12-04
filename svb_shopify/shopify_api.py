# Minimal Shopify Admin GraphQL client for the module.
# Auth: client credentials grant; the app and the store belong to the same organization, so
# client_id + client_secret are exchanged for a 24 h Admin API token, kept in process memory.
# Settings come from the [svb_shopify] section of odoo.conf (the file Odoo was started with).
import base64
import configparser
import hashlib
import hmac
import time
import uuid

import requests

from odoo.tools import config

TIMEOUT = 20
_token = {'value': None, 'expires': 0}
_cache = {}


class ShopifyError(Exception):
    pass


def settings():
    if 'settings' not in _cache:
        parser = configparser.RawConfigParser()
        parser.read([config['config']])
        _cache['settings'] = dict(parser.items('svb_shopify')) if parser.has_section('svb_shopify') else {}
    return _cache['settings']


def configured():
    s = settings()
    return all(s.get(k) for k in ('store', 'client_id', 'client_secret', 'api_version'))


def _need(key):
    value = settings().get(key)
    if not value:
        raise ShopifyError(f'{key} is empty in the [svb_shopify] section of odoo.conf (add it and restart Odoo)')
    return value


def _access_token():
    if _token['value'] and _token['expires'] > time.time() + 300:
        return _token['value']
    res = requests.post(
        f"https://{_need('store')}/admin/oauth/access_token",
        data={'grant_type': 'client_credentials', 'client_id': _need('client_id'), 'client_secret': _need('client_secret')},
        timeout=TIMEOUT,
    )
    if res.status_code != 200:
        raise ShopifyError(f'Token request failed: HTTP {res.status_code} {res.text[:300]}')
    body = res.json()
    _token.update(value=body['access_token'], expires=time.time() + body.get('expires_in', 86400))
    return _token['value']


def gql(query, variables=None):
    res = requests.post(
        f"https://{_need('store')}/admin/api/{_need('api_version')}/graphql.json",
        json={'query': query, 'variables': variables or {}},
        headers={'X-Shopify-Access-Token': _access_token()},
        timeout=TIMEOUT,
    )
    try:
        body = res.json()
    except ValueError:
        raise ShopifyError(f'GraphQL: HTTP {res.status_code} {res.text[:300]}')
    if res.status_code != 200 or body.get('errors'):
        raise ShopifyError(f"GraphQL: HTTP {res.status_code} {body.get('errors') or body}")
    return body['data']


def check(payload, what):
    errors = (payload or {}).get('userErrors') or []
    if errors:
        raise ShopifyError(f'{what}: {errors}')
    return payload


def idempotency_key():
    return str(uuid.uuid4())


def location():
    """The Shopify location that mirrors the Odoo warehouse: `location` (name) from odoo.conf."""
    if 'location' not in _cache:
        name = settings().get('location')
        if name:
            nodes = gql('{ locations(first: 50) { nodes { id name isActive } } }')['locations']['nodes']
            found = next((n for n in nodes if n['name'] == name and n['isActive']), None)
            if not found:
                raise ShopifyError(f'Active Shopify location "{name}" not found')
        else:
            found = gql('{ location { id name } }')['location']
        _cache['location'] = found
    return _cache['location']


def valid_webhook(raw_body, signature):
    """Shopify signs every webhook body with the app's client secret (HMAC-SHA256, base64)."""
    if not signature or not settings().get('client_secret'):
        return False
    digest = hmac.new(settings()['client_secret'].encode(), raw_body, hashlib.sha256).digest()
    return hmac.compare_digest(base64.b64encode(digest).decode(), signature)
