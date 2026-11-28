# AI Browser Agent: Magento Add-to-Cart and Checkout Form (Browser-Use + DeepSeek)

**Internship Task 4.** Given a text file with one shop URL per line, an AI agent opens each shop it has never seen,
works out on its own what kind of page it landed on, adds a product to the cart, checks the cart with a custom tool,
goes to checkout and stops on the delivery / shipping address form. The script then re-checks the cart itself and
saves a screenshot of that form.

There is no `if`/`else` on the URL or page type in the code. The agent gets the same plain-language task for every
URL and classifies the page itself.

```
 magento_cart_agent.py
 ─────────────────────
 Playwright: launch_persistent_context(... --remote-debugging-port=P)   ← our Chromium: proxy, UA, stealth, cookies
        │  http://127.0.0.1:P  (CDP)
        ├──► Browser-Use 1.0.6: Browser(cdp_url=..., keep_alive=True) + Agent(task, llm="deepseek:deepseek-flash")
        │        the agent writes Python against CDP: new_tab, js, click_at_xy, ...
        │        └─ custom tool verify_magento_cart ──┐
        └──► connect_over_cdp (script side) ◄─────────┘  localStorage['mage-cache-storage'] of this site's pages
                 probe (platform, Cloudflare) · ground-truth cart · checkout screenshot · results.json
```

## Result on the six test shops

One run of `python magento_cart_agent.py --urls urls.txt` (headed Chromium, `openrouter:deepseek/deepseek-v4-flash`,
macOS). The status is the script's own conclusion, not the agent's.

| # | Shop | Platform (script) | Status | What happened | Steps | Cost |
|---|---|---|---|---|---|---|
| 1 | rupp-onlineshop.de | magento | `checkout_captured` | Product "Felco 2 classic" added, `in_cart: true` (re-read by the script), checkout `/checkout/#shipping`, form found (`username`, `street[0..2]`, `postcode`), screenshot saved | 45 | $0.022 |
| 2 | samenfest.de | unknown | `blocked_http` | HTTP 403 from nginx; the agent saw the 403 page and stopped after 7 steps | 7 | $0.002 |
| 3 | schmuckshopping.de | magento | `checkout_captured` | "Holzkern Ohrringe Homecoming Lapislazuli" added and verified, form "Versandadresse" screenshotted | 42 | $0.025 |
| 4 | senso-care.de | unknown | `unreachable` | `net::ERR_HTTP2_PROTOCOL_ERROR`: the server closes the connection; the agent was not started | — | — |
| 5 | schoen-und-wieder.de | shopify | `platform_mismatch` | Shopify (`window.Shopify`, `cdn.shopify.com`). The agent added a product and even reached the Shopify checkout; `verify_magento_cart` honestly returned `found: false` | 41 | $0.019 |
| 6 | semilac.de | unknown | `blocked_cloudflare` | Title "Nur einen Moment…", `cf_chl` challenge script, HTTP 403 from `Server: cloudflare`; recorded in 16 s, the agent was not started | — | — |

**Total:** about $0.07 for the six shops.

**Shops 2 and 4 are blocked by IP, not by the code.** From the machine these runs were made on (behind a VPN), plain
`curl` gets the same nginx 403 from samenfest.de and an empty reply (the connection is closed) from senso-care.de.
From another network they may open normally. Either way the script records the reason and goes on to the next URL.

The screenshots show the empty shipping-address form with the product in the order summary. Nothing was filled in.


## Quick start

Python 3.11+.

```bash
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python -m playwright install chromium        # or use an installed browser: --channel chrome / msedge
cp .env.example .env                          # put DEEPSEEK_API_KEY=... into .env
python magento_cart_agent.py --urls urls.txt
```

A Chromium window opens. Every URL from `urls.txt` is processed in turn.

**Results:**
- `results.json`: one record per URL, written after every URL;
- `checkout_screenshots/NN_<domain>.png`: one screenshot per shop where the checkout form was reached.

Useful options:

```bash
python magento_cart_agent.py --urls urls.txt --stop-on-success     # stop after the first verified cart
python magento_cart_agent.py --urls urls.txt --channel chrome      # installed Chrome instead of Playwright's Chromium
python magento_cart_agent.py --urls urls.txt --proxy http://user:pass@host:8080 --cookies cookies.json
python magento_cart_agent.py --help
```

## Files

| File | Contents |
|---|---|
| `magento_cart_agent.py` | The whole agent: launcher, CDP bridge, `verify_magento_cart` tool, task prompt, probe, URL loop, independent cart check, screenshot, results |
| `urls.txt` | Sample input: the six test shops, as bare domains |
| `requirements.txt` | `browser-use==1.0.6` (pinned exactly), `playwright`, `python-dotenv` |
| `requirements-dev.txt` | `requirements.txt` plus `pytest` |
| `.env.example` | Template: `DEEPSEEK_API_KEY` (and optional `OPENROUTER_API_KEY`, `MAGENTO_*` defaults) |
| `.gitignore` | `.env`, `checkout_screenshots/`, `results*.json`, the venv |
| `tests/` | pytest: pure logic, and the browser side against a local test shop (no LLM, no internet) |

## 1. Input and URL normalization

- One URL per line. Blank lines and lines starting with `#` are ignored; a UTF-8 BOM (a file saved by Excel or
  Notepad) is fine.
- A line without `://` gets `https://`: `semilac.de` → `https://semilac.de`. `page.goto("shop.de")` would fail.

## 2. Our own browser over CDP

`playwright.chromium.launch_persistent_context(user_data_dir, ...)`:

- **Profile.** A persistent context means exactly one context: cookies and `localStorage` are the same for our
  script and for Browser-Use's tabs. Without `--profile-dir` the profile is a `tempfile.mkdtemp()` directory,
  removed at the end.
- **CDP port.** `--remote-debugging-port=<port>` (a free port unless `--cdp-port` is given) and
  `--remote-allow-origins=*`; newer Chromium rejects cross-origin CDP WebSocket connections without it. The script
  polls `http://127.0.0.1:<port>/json/version` until it answers, then hands the URL over.
- **Proxy** `scheme://[user:pass@]host[:port]` (credentials are URL-decoded), `--user-agent`, `--viewport`
  (default 1440×900), `--locale` (default `de-DE`).
- **Stealth.** By default `--disable-blink-features=AutomationControlled`, Playwright's `--enable-automation` left
  out, and an init script that hides `navigator.webdriver` and fills in `languages`, `plugins`, `window.chrome`.
  `--stealth-js file.js` adds your own script; `--no-stealth` turns this off.
- **Cookies.** `--cookies cookies.json`: a JSON list of cookies, a Playwright storage state (`{"cookies": [...]}`),
  or a browser-extension export (`expirationDate`, `no_restriction`). Loaded with `context.add_cookies()`.
- **Installed browser.** `--channel chrome|msedge` or `--executable-path`, for a machine where Playwright's
  Chromium download is not available.

## 3. Browser-Use over CDP

```python
browser = Browser(cdp_url=f"http://127.0.0.1:{port}", keep_alive=True)
agent = Agent(task=..., llm="deepseek:deepseek-flash", browser=browser, tools=tools,
              output_model_schema=AgentReport, use_vision=False, judge=False)
result = await agent.run(max_steps=..., timeout=...)
```

- **One browser for all URLs.** `keep_alive=True` keeps it across the sequential agents. At the end:
  `await browser.stop()`, then our Playwright context is closed and the Playwright driver stopped, all in
  `finally` blocks. Browser-Use's `stop()` does not close a browser it only attached to; a test checks that.
- **`use_vision=False`.** DeepSeek is a text model, so the agent reads pages through the DOM and the accessibility
  tree, not screenshots.
- **`judge=False`.** Browser-Use's own judge would be one more model request per run. The ground truth here is the
  script's own cart check (section 7).
- **`output_model_schema=AgentReport`.** The agent finishes with a structured report: platform, Cloudflare,
  landing page type, product, `added_to_cart`, `cart_verified`, `checkout_reached`, `checkout_url`, blocker, notes.
  It is stored as `agent_report`, next to `final_result`, `agent_status` and `agent_success`.

## 4. The custom tool `verify_magento_cart`

Browser-Use 1.0 tools receive only what the model passes: there is no injected page or browser (the 0.x
`browser_session` / `page` parameters are gone). So the tool connects to the shared browser itself:

```python
@tools.action("Verify the Magento shopping cart. Reads the 'mage-cache-storage' key ...")
async def verify_magento_cart() -> str:
    cart = await read_cart()       # connect_over_cdp -> contexts[].pages -> page.evaluate(CART_JS)
    return json.dumps(cart)
```

1. **Reads the cart.** On each page it evaluates the task's script:
   `localStorage.getItem('mage-cache-storage')` → `JSON.parse` → `.cart`.
2. **Normalizes the result** for the model:

   ```json
   {"in_cart": true, "found": true, "summary_count": 1, "items_count": 1, "subtotal": "22.4400",
    "items": [{"product_name": "...", "product_sku": "...", "qty": 1}], "pages_checked": 1, "page_url": "..."}
   ```

   `in_cart` is true when `summary_count > 0` or the item list is not empty.
3. **Scoping.** Only pages of the *current* site are read: the start URL, the URL after redirects, `www.` and
   subdomains count as the same site. Old tabs of earlier shops keep their own `mage-cache-storage`, and without
   this their carts would leak into the next result. A test with two hosts checks exactly that.
4. **Not Magento.** `found: false` means there is no `mage-cache-storage` at all. The tool then adds a note: not a
   Magento shop, report the platform.
5. **CDP connection.** It is cached and reconnected if it dropped. `close()` on it only disconnects; it never kills
   the shared browser.

## 5. LLM

| Key that is set | Model string (Pydantic AI) |
|---|---|
| `DEEPSEEK_API_KEY` | `deepseek:deepseek-flash` (the default, as in the task) |
| `OPENROUTER_API_KEY` (when there is no DeepSeek key) | `openrouter:deepseek/deepseek-v4-flash` |

- **Model strings.** These are the model strings Browser-Use 1.0 passes to Pydantic AI. Its DeepSeek provider knows
  that DeepSeek's thinking mode rejects a forced `tool_choice` and switches thinking off for such a request. A
  generic `ChatOpenAI(base_url=...)` would get `400 "Thinking mode does not support this tool_choice"`.
- **Other models.** `--model deepseek-v4-pro`, or a full `--model provider:model`, picks another model; `--llm`
  forces a provider (`deepseek`, `openrouter`, `openai`, `anthropic`, `google`).
- **Where the key comes from.** The key is read from the environment or a `.env` file. `.env` is loaded *before*
  argparse builds its defaults, via a small pre-parse of `--env-file`. The key is never in the code, and `.env` is
  in `.gitignore`.
- **The key used for development.** The runs below used the author's own OpenRouter key
  (`openrouter:deepseek/deepseek-v4-flash`). With `DEEPSEEK_API_KEY` set, the same code uses DeepSeek directly.

## 6. The task prompt

The agent's only instruction (`TASK_TEMPLATE`), the same for every URL:

1. **Detect and inspect.**
   - Find the platform: Magento, Shopify, WooCommerce, Shopware, JTL, and their markers.
   - Check for Cloudflare: "Just a moment…", CAPTCHA, challenge form, 403. If blocked, report it and finish, with
     no retries.
   - Work out the page type: homepage, category, product, search, CMS, cart, error.
2. **Overlays.** Cookie banners and consent managers (Usercentrics in its shadow root, CookieFirst, eRecht24,
   Cookiebot, OneTrust, Borlabs), newsletters, age gates and chat widgets are dismissed. "Accept all" /
   "Alle akzeptieren" is preferred, and the check is repeated after every navigation.
3. **Add to cart.** From a listing, open a product first; pick required options; wait for the confirmation.
4. **Verify.** Call `verify_magento_cart` *as a tool / function call, not as Python code* (otherwise the agent
   writes `verify_magento_cart()` in its REPL and gets a `NameError`). Continue only after `in_cart: true`. On a
   non-Magento shop the tool returns `found: false`: report the platform and finish, without inventing a Magento
   cart.
5. **Checkout.** Cart → "Zur Kasse" / "Proceed to Checkout", guest checkout if asked, stop on the shipping address
   form, **do not fill it**, scroll it into view and finish.

Three working rules came from the first live run:
- **Do not overwrite helper names.** The agent had assigned a string to a helper name and lost 6 steps on
  `'str' object is not callable`.
- **Batch actions.** Do several actions in one Python call.
- **Prefer `goto_url(link)`** over clicking small coordinates.

## 7. Detection, ground truth and the loop

For every URL:

1. **Probe** (the script, before the agent).
   - **What it does.** It opens the URL in a Playwright tab of the same browser and reads the HTTP status, the
     `Server` header, the final URL after redirects, cookies and the page signals.
   - **Cloudflare.** Markers: the titles "Just a moment…" / "Attention Required", `#challenge-form` /
     `#challenge-running`, `cf_chl` scripts, Cloudflare error pages, 403/503 with `Server: cloudflare`. A JS
     challenge that clears itself is given 15 s. A `__cf_bm` / `cf_clearance` cookie alone is recorded as a marker
     but does not count as *blocked*: many shops are behind Cloudflare without a challenge.
   - **Blocked or unreachable.** If the site is still blocked, the URL is recorded as `blocked_cloudflare` and the
     agent is not started: it could not solve the CAPTCHA and would only burn its step budget. A site that does not
     load (DNS, TLS, timeout) is `unreachable`.
   - **Platform.** `x-magento-init` / `data-mage-init` / `Magento_*` paths / `mage-cache-storage` → Magento;
     `window.Shopify`, `cdn.shopify.com` → Shopify; `/wp-content/`, `woocommerce` → WooCommerce; `window.shopware`,
     `/bundles/storefront/` → Shopware; `jtl-` → JTL; also OXID, Gambio, PrestaShop, plentymarkets, Wix,
     BigCommerce.
2. **Agent run** with `--max-steps` (default 60) and `--timeout` (default 900 s). One URL's exception is recorded
   and the next URL runs.
3. **Ground truth.** After the run the script reads the cart itself, independent of the agent's verdict, and
   re-detects the platform on all pages of the site. A Cloudflare challenge that appeared during the run is
   recorded too.
4. **Screenshot.** Only after a verified cart. The script (not the agent):
   - takes the checkout page of the current site: a URL with `checkout` / `onepage` / `kasse` / `cassa`, but not
     the cart page itself;
   - waits up to 20 s for visible address inputs (Magento renders the form with knockout after a spinner);
   - saves a full-page `page.screenshot()` to `checkout_screenshots/<NN>_<domain>.png`.
5. **Status**, decided from what the script saw:

| Status | Meaning |
|---|---|
| `checkout_captured` | Cart verified, checkout form found and screenshotted |
| `cart_verified` | Cart verified, but no checkout form was reached |
| `not_added` | Magento (or unknown), but the cart stayed empty |
| `blocked_http` | HTTP 403/429/5xx that is not a Cloudflare challenge (WAF, IP block), platform unknown |
| `platform_mismatch` | Not Magento (Shopify, WooCommerce, ...): no `mage-cache-storage`, which is expected there and not a failed add |
| `blocked_cloudflare` | Cloudflare challenge; the agent was not run |
| `unreachable` | The site did not load |
| `error` | The script crashed on this URL (the batch continues) |

`--stop-on-success` stops after the first verified cart; by default all URLs are processed.

`results.json` has a `summary` (count per status) and one record per URL:

```
url, final_url, http_status, platform, platform_markers, cloudflare, cloudflare_markers, status,
agent_status, agent_success, error, final_result, agent_report, cart, checkout_url,
checkout_form_fields, screenshot, steps, cost_usd, duration_s
```

## 8. Command line and environment

| Option | Env | Default |
|---|---|---|
| `--urls` | `MAGENTO_URLS` | `urls.txt` |
| `--llm` | `MAGENTO_LLM` | `auto` (DeepSeek key first) |
| `--model` | `MAGENTO_MODEL` | `deepseek-flash` / `deepseek/deepseek-v4-flash` |
| `--api-key` | `MAGENTO_API_KEY` | from `DEEPSEEK_API_KEY` / `OPENROUTER_API_KEY` |
| `--cdp-port` | `MAGENTO_CDP_PORT` | a free port |
| `--profile-dir` | `MAGENTO_PROFILE_DIR` | temporary, removed afterwards |
| `--channel` / `--executable-path` | `MAGENTO_CHANNEL` / `MAGENTO_EXECUTABLE_PATH` | Playwright's Chromium |
| `--headless` | `MAGENTO_HEADLESS` | off (shops and Cloudflare block headless more often) |
| `--proxy`, `--user-agent`, `--viewport`, `--locale` | `MAGENTO_PROXY`, ... | none, browser default, 1440x900, de-DE |
| `--cookies`, `--stealth-js`, `--no-stealth` | `MAGENTO_COOKIES`, ... | none, none, stealth on |
| `--max-steps`, `--timeout` | `MAGENTO_MAX_STEPS`, `MAGENTO_TIMEOUT` | 60, 900 s per URL |
| `--stop-on-success` | `MAGENTO_STOP_ON_SUCCESS` | off |
| `--screenshot-dir`, `--output` | `MAGENTO_SCREENSHOT_DIR`, `MAGENTO_OUTPUT` | `checkout_screenshots`, `results.json` |
| `--env-file` | | `.env` |

Exit codes:
- `0`: all URLs processed (the outcome per URL is in the results);
- `2`: bad input or configuration (no URLs, no LLM key, a bad option);
- `130`: interrupted.

## 9. Tests

```bash
pip install -r requirements-dev.txt
pytest                    # unit + browser tests, no LLM, no internet
```

| File | What |
|---|---|
| `tests/test_unit.py` | URL normalization and the input file, site scoping (`www.`, subdomains, look-alike domains), proxy / viewport / cookie parsing, `.env` loaded before the defaults, LLM choice (DeepSeek first, OpenRouter fallback), cart normalization and `in_cart` rules, platform and Cloudflare markers, status rules, the task prompt (5 steps, the tool call rule, the same text for every URL), the tool is registered |
| `tests/test_browser.py` | A local test shop (`127.0.0.1` and `localhost` = two sites). Checked: the CDP port answers and `navigator.webdriver` is hidden; Browser-Use attaches to our browser, sees our tab, and our Chromium survives its `stop()`; `verify_magento_cart` before (`found: false`) and after "Add to Cart" (`in_cart: true`, the item); the previous site's cart does not leak; the probe flags a Cloudflare challenge (title, `#challenge-form`, 403 + `Server: cloudflare`) and tells Shopify from Magento; an unreachable domain; the checkout screenshot finds the address form and ignores another site's checkout |

`pytest`: **53 passed** (45 unit, 8 browser).

## 10. Acceptance checklist

| Item | Verified |
|---|---|
| `python magento_cart_agent.py --urls urls.txt` launches Chromium over CDP and connects Browser-Use to the same browser | Live run on the six shops; test: Browser-Use attached over `cdp_url` sees our tab, and our Chromium survives its `stop()` |
| A bare domain in `urls.txt` is normalized to `https://` | `urls.txt` holds bare domains; unit tests |
| `verify_magento_cart` reads `mage-cache-storage` and returns correct `in_cart` / `summary_count` | Test shop: `found: false` before, `in_cart: true`, `summary_count: 1` and the item after "Add to Cart"; live: `in_cart: true` on rupp and schmuckshopping |
| The script re-reads the cart itself and does not trust the agent | `read_cart()` after every run decides the status; the agent's verdict is kept separately as `agent_report` |
| On a real Magento shop the agent adds a product and `in_cart` becomes `true` | rupp-onlineshop.de and schmuckshopping.de |
| The agent dismisses consent/cookie overlays (preferring "Accept all" / "Alle akzeptieren") | Step 2 of the prompt; on rupp the agent clicked "Alle akzeptieren" before "Zur Kasse" |
| After the cart, the agent goes to checkout and stops on the shipping form without filling it | Both Magento screenshots show the empty form |
| A screenshot of the checkout form is saved to `checkout_screenshots/` and referenced in the results | `01_rupp-onlineshop.de.png`, `03_schmuckshopping.de.png`; `screenshot` field |
| A Cloudflare-protected URL is detected and recorded as blocked, with the markers, without looping | semilac.de: `blocked_cloudflare` in 16 s with three markers; test shop: title, `#challenge-form`, 403 + `Server: cloudflare` |
| A non-Magento shop is detected and recorded with its platform; a missing `mage-cache-storage` is a mismatch, not a cart failure | schoen-und-wieder.de: `shopify`, `platform_mismatch` |
| All URLs by default; `--stop-on-success` stops after the first success | Default run processed 6/6; the flag is checked after every URL |
| The DeepSeek key is read from `DEEPSEEK_API_KEY` / `.env` and never committed | `.env.example` has empty keys; `.env` is in `.gitignore`; unit test: `.env` loaded before the defaults |
| Works after `pip install -r requirements.txt`, using the installed Chrome/Edge via `--channel` if needed | Fresh venv on Python 3.12; `--channel chrome` checked with the installed Google Chrome (probe of schmuckshopping.de: HTTP 200, Magento) |
