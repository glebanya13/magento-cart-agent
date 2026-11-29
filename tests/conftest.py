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
    # An open shop behind Cloudflare: JavaScript Detections (jsd) is injected into normal pages. Not a challenge.
    '/cf-open': (200, {'Server': 'cloudflare'}, f"""<html><head><title>Shop</title>{MAGENTO_HEAD}</head><body>
        <script>window.__CF$cv$params={{r:'1'}};var u='/cdn-cgi/challenge-platform/scripts/jsd/main.js';</script>
        </body></html>"""),
    # A JS challenge that clears itself: 403 first, then the real page.
    '/cf-clears': (403, {'Server': 'cloudflare'}, """<html><head><title>Just a moment...</title></head><body>
        <div id="challenge-running"></div><script>setTimeout(() => location.href = '/cf-open', 1500)</script>
        </body></html>"""),
    '/checkout/cart/': (200, {}, '<html><body><input name="postcode"></body></html>'),
    '/checkout/consent': (200, {}, '''<html><body><input name="postcode"><div id="u"></div><script>
        const r = document.getElementById('u').attachShadow({mode: 'open'});
        r.innerHTML = '<div style="position:fixed;inset:0;background:#888"><button>Alles akzeptieren</button></div>';
        r.querySelector('button').onclick = () => document.getElementById('u').remove();</script></body></html>'''),
    '/checkout/covered': (200, {}, '''<html><body><input name="postcode">
        <div style="position:fixed;inset:0;background:#888">wall</div></body></html>'''),
    '/checkout/stuck': (200, {}, '''<html><body><input name="postcode"><div class="loading-mask"
        style="position:fixed;inset:0;background:#888"></div><script>if (sessionStorage.seen)
        document.querySelector('.loading-mask').remove(); sessionStorage.seen = 1;</script></body></html>'''),
    '/checkout/newsletter': (200, {}, '<html><body><input type="email" name="email"></body></html>'),
    '/customer/section/load/': (200, {}, '{"cart": {"summary_count": 1, "items": [{"product_name": "Rose Tee"}]}}'),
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
