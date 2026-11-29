"""Pure logic of magento_cart_agent.py: no browser, no LLM, no network."""

import json

import pytest

import magento_cart_agent as m


# ----------------------------------------------------------------------------- input


@pytest.mark.parametrize('line, url', [
    ('raumluft-shop.de', 'https://raumluft-shop.de'),
    ('  semilac.de  ', 'https://semilac.de'),
    ('http://shop.de/kategorie', 'http://shop.de/kategorie'),
    ('https://www.shop.de/', 'https://www.shop.de/'),
])
def test_normalize_url(line, url):
    assert m.normalize_url(line) == url


def test_read_urls_skips_blank_and_comment_lines(tmp_path):
    f = tmp_path / 'urls.txt'
    f.write_text('﻿# shops\n\nrupp-onlineshop.de\n   \n# semilac.de\nhttps://senso-care.de/\n', encoding='utf-8')
    assert m.read_urls(f) == ['https://rupp-onlineshop.de', 'https://senso-care.de/']


def test_sample_urls_file():
    urls = m.read_urls(m.Path(m.__file__).with_name('urls.txt'))
    assert len(urls) == 6 and all(u.startswith('https://') for u in urls)


# ----------------------------------------------------------------------------- site scoping


@pytest.mark.parametrize('url, sites, expected', [
    ('https://www.shop.de/checkout/', ['https://shop.de'], True),          # www.
    ('https://shop.de/cart', ['https://www.shop.de/'], True),
    ('https://checkout.shop.de/x', ['https://shop.de'], True),             # subdomain
    ('https://othershop.de/', ['https://shop.de'], False),                 # not a suffix match on the name
    ('https://shop.de.evil.com/', ['https://shop.de'], False),
    ('https://semilac.de/', ['https://rupp-onlineshop.de', 'https://semilac.de'], True),
    ('about:blank', ['https://shop.de'], False),
])
def test_same_site(url, sites, expected):
    assert m.same_site(url, sites) is expected


def test_screenshot_path():
    p = m.screenshot_path('checkout_screenshots', 3, 'https://www.rupp-onlineshop.de/x')
    assert str(p) == 'checkout_screenshots/03_rupp-onlineshop.de.png'


# ----------------------------------------------------------------------------- options


def test_parse_proxy():
    assert m.parse_proxy(None) is None
    assert m.parse_proxy('http://proxy.local:8080') == {'server': 'http://proxy.local:8080'}
    assert m.parse_proxy('socks5://u%40x:p%3Aw@10.0.0.1:1080') == {
        'server': 'socks5://10.0.0.1:1080', 'username': 'u@x', 'password': 'p:w'}
    assert m.parse_proxy('host.example:3128') == {'server': 'http://host.example:3128'}


def test_parse_viewport():
    assert m.parse_viewport(None) == (1440, 900)
    assert m.parse_viewport('1280x720') == (1280, 720)
    with pytest.raises(ValueError):
        m.parse_viewport('big')


def test_load_cookies_accepts_list_and_storage_state(tmp_path):
    a = tmp_path / 'a.json'
    a.write_text(json.dumps([{'name': 'x', 'value': '1', 'domain': '.shop.de', 'path': '/',
                              'expirationDate': 2000000000, 'hostOnly': False, 'sameSite': 'no_restriction'}]))
    b = tmp_path / 'b.json'
    b.write_text(json.dumps({'cookies': [{'name': 'y', 'value': '2', 'url': 'https://shop.de', 'sameSite': 'lax'}],
                             'origins': []}))
    ca, cb = m.load_cookies(a)[0], m.load_cookies(b)[0]
    assert ca['expires'] == 2000000000 and 'hostOnly' not in ca and ca['sameSite'] == 'None'
    assert cb == {'name': 'y', 'value': '2', 'url': 'https://shop.de', 'sameSite': 'Lax'}


def test_env_file_is_loaded_before_the_defaults(tmp_path, monkeypatch):
    env = tmp_path / 'my.env'
    env.write_text('MAGENTO_MAX_STEPS=7\nMAGENTO_URLS=shops.txt\nDEEPSEEK_API_KEY=sk-test\n')
    for name in ('MAGENTO_MAX_STEPS', 'MAGENTO_URLS', 'DEEPSEEK_API_KEY'):
        monkeypatch.delenv(name, raising=False)
    args = m.parse_args(['--env-file', str(env)])
    assert args.max_steps == 7 and args.urls == 'shops.txt'
    assert not args.stop_on_success                                # all URLs by default
    assert m.choose_llm(args.llm, args.model)[0] == 'deepseek:deepseek-flash'


# ----------------------------------------------------------------------------- LLM choice


def test_choose_llm_prefers_deepseek():
    env = {'DEEPSEEK_API_KEY': 'a', 'OPENROUTER_API_KEY': 'b'}
    assert m.choose_llm('auto', None, env) == ('deepseek:deepseek-flash', 'deepseek')


def test_choose_llm_falls_back_to_openrouter_deepseek():
    assert m.choose_llm('auto', None, {'OPENROUTER_API_KEY': 'b'}) == (
        'openrouter:deepseek/deepseek-v4-flash', 'openrouter')


def test_choose_llm_explicit_and_full_model_string():
    assert m.choose_llm('deepseek', 'deepseek-v4-pro', {}) == ('deepseek:deepseek-v4-pro', 'deepseek')
    assert m.choose_llm('auto', 'openrouter:deepseek/deepseek-v3.2', {}) == (
        'openrouter:deepseek/deepseek-v3.2', 'openrouter')
    with pytest.raises(ValueError, match='DEEPSEEK_API_KEY'):
        m.choose_llm('auto', None, {})


# ----------------------------------------------------------------------------- cart


def test_summarize_magento_cart():
    raw = {'found': True, 'cart': {'summary_count': 2, 'subtotalAmount': '<span class="price">39,80 €</span>',
                                   'items': [{'product_name': 'Rose Tee', 'qty': 2, 'item_id': '9'}]}}
    c = m.summarize_cart(raw)
    assert c == {'in_cart': True, 'found': True, 'summary_count': 2, 'items_count': 1, 'subtotal': '39,80 €',
                 'items': [{'product_name': 'Rose Tee', 'qty': 2}]}


@pytest.mark.parametrize('raw, in_cart, found', [
    (None, False, False),
    ({'found': False}, False, False),                                       # no mage-cache-storage: not Magento
    ({'found': True, 'cart': None}, False, True),                           # storage without a cart section yet
    ({'found': True, 'cart': {'summary_count': 0, 'items': []}}, False, True),
    ({'found': True, 'cart': {'summary_count': '1'}}, True, True),          # count as a string
    ({'found': True, 'cart': {'summary_count': 0, 'items': [{'x': 1}]}}, True, True),  # items without a count
])
def test_in_cart_rules(raw, in_cart, found):
    c = m.summarize_cart(raw)
    assert (c['in_cart'], c['found']) == (in_cart, found)


def test_merge_carts_prefers_a_filled_cart():
    empty = m.summarize_cart({'found': True, 'cart': {'summary_count': 0}})
    full = m.summarize_cart({'found': True, 'cart': {'summary_count': 1}})
    merged = m.merge_carts([('https://shop.de/', empty), ('https://shop.de/p', full)])
    assert merged['in_cart'] and merged['page_url'] == 'https://shop.de/p' and merged['pages_checked'] == 2
    assert m.merge_carts([])['pages_checked'] == 0


# ----------------------------------------------------------------------------- detection


def _signals(title='Shop', challenge=None, **platform):
    return {'title': title, 'generator': '', 'ls_keys': [], 'challenge': challenge or {}, 'platform': platform}


def test_detect_platform():
    assert m.detect_platform(_signals(magento=True)) == ('magento', ['magento'])
    assert m.detect_platform(_signals(shopify=True))[0] == 'shopify'
    assert m.detect_platform(_signals(woocommerce=True, wordpress=True)) == ('woocommerce', ['woocommerce'])
    assert m.detect_platform(_signals(wordpress=True)) == ('wordpress', ['wordpress'])
    assert m.detect_platform(_signals(shopware_generator=True))[0] == 'shopware'
    assert m.detect_platform(_signals()) == ('unknown', [])
    # The Magento customer-data storage settles it.
    assert m.detect_platform(_signals(), cart_found=True)[0] == 'magento'
    assert m.detect_platform({**_signals(), 'generator': 'Shopware 6'})[0] == 'shopware'


@pytest.mark.parametrize('kwargs, blocked', [
    (dict(signals=_signals('Just a moment...')), True),
    (dict(signals=_signals('Attention Required! | Cloudflare')), True),
    (dict(signals=_signals('Shop', {'form': True})), True),
    (dict(signals=_signals('Shop', {'cf_chl': True})), True),
    (dict(signals=_signals('Forbidden'), status=403, server='cloudflare'), True),
    (dict(signals=_signals('Shop'), status=200, server='cloudflare', cookies=['__cf_bm']), False),  # just behind CF
    (dict(signals=_signals('Shop'), status=403, server='nginx'), False),
])
def test_detect_cloudflare(kwargs, blocked):
    b, markers = m.detect_cloudflare(**kwargs)
    assert b is blocked
    if 'cookies' in kwargs:
        assert '__cf_bm cookie' in markers and 'Server: cloudflare' in markers


# ----------------------------------------------------------------------------- status


@pytest.mark.parametrize('args, status', [
    ((False, 'magento', {'in_cart': True, 'found': True}, 'shot.png', ['postcode']), 'checkout_captured'),
    ((False, 'magento', {'in_cart': True, 'found': True}, None, []), 'cart_verified'),
    ((False, 'magento', {'in_cart': False, 'found': True}, None, []), 'not_added'),
    ((False, 'shopify', {'in_cart': False, 'found': False}, None, []), 'platform_mismatch'),
    ((False, 'unknown', {'in_cart': False, 'found': False}, None, []), 'not_added'),
    ((True, 'unknown', {'in_cart': False, 'found': False}, None, []), 'blocked_cloudflare'),
    ((True, 'magento', {'in_cart': True, 'found': True}, None, []), 'cart_verified'),
])
def test_classify(args, status):
    assert m.classify(*args) == status


def test_classify_http_block_and_agent_platform():
    empty = {'in_cart': False, 'found': False}
    assert m.classify(False, 'unknown', empty, None, [], http_status=403) == 'blocked_http'   # nginx 403, not CF
    assert m.classify(False, 'unknown (agent)', empty, None, [], http_status=200) == 'not_added'
    assert m.classify(False, 'shopware (agent)', empty, None, [], http_status=200) == 'platform_mismatch'
    assert m.classify(False, 'magento', {'in_cart': True}, None, [], http_status=403) == 'cart_verified'


# ----------------------------------------------------------------------------- the task prompt


def test_task_prompt_has_the_five_steps_and_no_url_branching():
    task = m.build_task('https://semilac.de')
    assert 'new_tab("https://semilac.de")' in task
    for step in ('DETECT AND INSPECT', 'OVERLAYS', 'ADD TO CART', 'VERIFY', 'CHECKOUT'):
        assert step in task
    assert 'Alle akzeptieren' in task and 'Accept all' in task
    assert 'tool / function call, NOT as Python code' in task
    assert 'Do NOT fill in' in task
    assert 'Just a moment' in task and 'Do not retry' in task
    # The script itself never branches on the URL or page type: the same task for every URL.
    assert m.build_task('https://a.de').replace('https://a.de', 'X') == m.build_task('https://b.de').replace(
        'https://b.de', 'X')


def test_custom_tool_is_registered():
    tools = m.make_tools()
    names = [getattr(f, 'name', None) or getattr(f, '__name__', None) for f in tools.functions]
    assert names == ['verify_magento_cart']
