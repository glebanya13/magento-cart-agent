"""The browser side without an LLM: our Chromium over CDP, Browser-Use attached to it, the custom tool, the probe and
the checkout screenshot, against a local test shop (tests/conftest.py)."""

import asyncio
import json
import urllib.request

import pytest

import magento_cart_agent as m

pytestmark = pytest.mark.browser


def _args(tmp_path, *extra):
    return m.build_parser().parse_args(['--headless', '--screenshot-dir', str(tmp_path / 'shots'), *extra])


def _run(coro):
    return asyncio.run(coro)


async def _with_browser(tmp_path, body, *extra):
    from playwright.async_api import async_playwright

    pw = await async_playwright().start()
    port = m.free_port()
    context = None
    try:
        context = await m.launch_browser(pw, _args(tmp_path, *extra), str(tmp_path / 'profile'), port)
        m.STATE.update(pw=pw, cdp_url=f'http://127.0.0.1:{port}', cdp_browser=None)
        return await body(context, port)
    finally:
        if m.STATE.get('cdp_browser') is not None:
            await m.STATE['cdp_browser'].close()
        if context is not None:
            await context.close()
        await pw.stop()
        m.STATE.update(pw=None, cdp_url=None, cdp_browser=None, current_url=None, sites=[])


def _tool():
    return m.make_tools().functions[0].function  # the plain async function behind the Browser-Use tool


def test_cdp_port_answers_and_stealth_applies(tmp_path, shop):
    async def body(context, port):
        info = json.loads(urllib.request.urlopen(f'http://127.0.0.1:{port}/json/version').read())
        page = await context.new_page()
        await page.goto(shop['a'] + '/magento/empty')
        webdriver = await page.evaluate('navigator.webdriver')
        return info, webdriver

    info, webdriver = _run(_with_browser(tmp_path, body))
    assert info['webSocketDebuggerUrl'].startswith('ws://127.0.0.1:')
    assert webdriver is None                                     # hidden by the stealth script


def test_browser_use_attaches_to_the_same_browser_and_leaves_it_running(tmp_path, shop):
    from browser_use import Browser

    async def body(context, port):
        page = await context.new_page()
        await page.goto(shop['a'] + '/magento/product')
        bu = Browser(cdp_url=f'http://127.0.0.1:{port}', keep_alive=True)
        await bu.start()
        # Browser-Use sees our tab: it is one browser.
        tabs = json.loads(urllib.request.urlopen(f'http://127.0.0.1:{port}/json/list').read())
        await bu.stop()
        # Our Chromium is still alive after Browser-Use stopped.
        title = await page.title()
        return tabs, title

    tabs, title = _run(_with_browser(tmp_path, body))
    assert any('/magento/product' in t['url'] for t in tabs)
    assert title == 'Rose Tee'


def test_verify_magento_cart_before_and_after_add(tmp_path, shop):
    async def body(context, port):
        page = await context.new_page()
        await page.goto(shop['a'] + '/magento/product')
        m.STATE.update(current_url=shop['a'], sites=[shop['a']])
        before = json.loads(await _tool()())
        await page.click('#product-addtocart-button')
        after = json.loads(await _tool()())
        return before, after

    before, after = _run(_with_browser(tmp_path, body))
    assert before['in_cart'] is False and before['found'] is False and 'not a Magento shop' in before['note']
    assert after['in_cart'] is True and after['summary_count'] == 1 and after['items_count'] == 1
    assert after['items'] == [{'product_name': 'Rose Tee', 'product_sku': 'RT-1', 'qty': 1}]


def test_cart_of_a_previous_site_does_not_leak(tmp_path, shop):
    """Site A (127.0.0.1) has a full cart in an old tab; site B (localhost) is now current and empty."""
    async def body(context, port):
        a = await context.new_page()
        await a.goto(shop['a'] + '/magento/product')
        await a.click('#product-addtocart-button')
        b = await context.new_page()
        await b.goto(shop['b'] + '/magento/empty')
        m.STATE.update(current_url=shop['b'], sites=[shop['b']])
        current = json.loads(await _tool()())
        m.STATE.update(current_url=shop['a'], sites=[shop['a']])
        previous = json.loads(await _tool()())
        return current, previous

    current, previous = _run(_with_browser(tmp_path, body))
    assert current['found'] is True and current['in_cart'] is False     # not A's cart
    assert previous['in_cart'] is True


def test_probe_detects_cloudflare_and_platforms(tmp_path, shop, monkeypatch):
    monkeypatch.setattr(m, 'CHALLENGE_WAIT_S', 2)

    async def body(context, port):
        return {name: await m.probe(context, shop['a'] + path)
                for name, path in [('cf', '/cf'), ('shopify', '/shopify'), ('magento', '/magento/product')]}

    out = _run(_with_browser(tmp_path, body))
    cf = out['cf']
    blocked, markers = m.detect_cloudflare(cf['signals'], cf['status'], cf['server'], cf['cookies'])
    assert blocked and cf['status'] == 403
    assert any('Just a moment' in x for x in markers) and '#challenge-form / #challenge-running' in markers
    assert 'HTTP 403 from Server: cloudflare' in markers
    assert m.detect_platform(out['shopify']['signals'])[0] == 'shopify'
    assert m.detect_platform(out['magento']['signals'])[0] == 'magento'
    assert not m.detect_cloudflare(out['magento']['signals'], 200, None)[0]


def test_unreachable_site(tmp_path):
    async def body(context, port):
        return await m.probe(context, 'https://does-not-exist.invalid/')

    info = _run(_with_browser(tmp_path, body))
    # ERR_NAME_NOT_RESOLVED, or ERR_CONNECTION_CLOSED behind a VPN/proxy: either way the site is unreachable.
    assert info['error'] and 'net::ERR_' in info['error']
    assert info['final_url'] == 'https://does-not-exist.invalid/'   # not the chrome-error:// page


def test_checkout_screenshot(tmp_path, shop):
    async def body(context, port):
        cart = await context.new_page()
        await cart.goto(shop['a'] + '/magento/product')
        co = await context.new_page()
        await co.goto(shop['a'] + '/checkout/#shipping')
        other = await context.new_page()
        await other.goto(shop['b'] + '/checkout/')                       # another site's checkout: ignored
        path = m.screenshot_path(tmp_path / 'shots', 1, shop['a'])
        return await m.screenshot_checkout([shop['a']], path)

    shot, url, fields = _run(_with_browser(tmp_path, body))
    assert shot and url.startswith(shop['a'] + '/checkout/')
    assert {'postcode', 'username', 'street[0]'} <= set(fields)       # the e-mail input is name="username"
    with open(shot, 'rb') as f:
        assert f.read(8) == b'\x89PNG\r\n\x1a\n'
