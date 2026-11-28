import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

MAGENTO_HEAD = """<script type="text/x-magento-init">{"*": {"Magento_Ui/js/core/app": {}}}</script>"""

PAGES = {
    # A Magento-like product page: "Add to Cart" writes the customer-data cart like Magento does.
    '/magento/product': (200, {}, f"""<html><head><title>Rose Tee</title>{MAGENTO_HEAD}</head><body>
        <h1>Rose Tee</h1>
        <button id="product-addtocart-button" onclick="
          localStorage.setItem('mage-cache-storage', JSON.stringify({{cart: {{summary_count: 1,
            subtotalAmount: '19.90', items: [{{product_name: 'Rose Tee', product_sku: 'RT-1', qty: 1}}]}}}}));
          document.title = 'added';">In den Warenkorb</button></body></html>"""),
    '/magento/empty': (200, {}, f"""<html><head><title>Empty cart</title>{MAGENTO_HEAD}</head><body>
        <script>localStorage.setItem('mage-cache-storage', JSON.stringify({{cart: {{summary_count: 0, items: []}}}}));
        </script></body></html>"""),
    '/checkout/': (200, {}, f"""<html><head><title>Checkout</title>{MAGENTO_HEAD}</head><body>
        <h1>Versandadresse</h1><form id="co-shipping-form">
        <input id="customer-email" type="email" name="username"><input name="firstname">
        <input name="street[0]"><input name="postcode"><input name="city"></form></body></html>"""),
    '/shopify': (200, {}, """<html><head><title>Shopify shop</title>
        <script>window.Shopify = {shop: 'demo.myshopify.com'};</script>
        <link rel="stylesheet" href="https://cdn.shopify.com/s/files/theme.css"></head><body>Powered by Shopify</body></html>"""),
    '/cf': (403, {'Server': 'cloudflare'}, """<html><head><title>Just a moment...</title></head><body>
        <form id="challenge-form" action="/cdn-cgi/challenge-platform/h/b/orchestrate/chl_page/v1"></form>
        <div id="challenge-running">Checking your browser</div></body></html>"""),
}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        path = self.path.split('?')[0]
        status, headers, body = PAGES.get(path, (404, {}, '<html><title>404</title></html>'))
        data = body.encode()
        self.send_response(status)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.send_header('Content-Length', str(len(data)))
        for k, v in headers.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


@pytest.fixture(scope='session')
def shop():
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_address[1]
    # Two hosts for the same server: they are two different sites for the cart scoping.
    yield {'a': f'http://127.0.0.1:{port}', 'b': f'http://localhost:{port}'}
    server.shutdown()
