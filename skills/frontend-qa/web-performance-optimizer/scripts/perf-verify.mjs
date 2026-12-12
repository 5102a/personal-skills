#!/usr/bin/env node
/**
 * perf-verify.mjs — Functional bottom-line verifier for web-performance-optimizer skill.
 *
 * Usage:
 *   PERF_COOKIE="..." PERF_HEADER="..." PERF_VERIFY_SELECTOR="#chat-input"
 *   PERF_VERIFY_INTERACT=true   # check focus and insertion of x in a text field
 *   PERF_TIMEOUT=60000
 *   node perf-verify.mjs <url>
 *
 * Exit 0 = page loads, selector visible, no uncaught errors, optional interaction succeeds.
 * Exit non-zero = prints failure reason.
 */
import { chromium } from 'playwright';

const TARGET_URL = process.argv[2];
if (!TARGET_URL) {
  console.error('Usage: node perf-verify.mjs <url>');
  process.exit(2);
}

const COOKIE = process.env.PERF_COOKIE || '';
const HEADER = process.env.PERF_HEADER || '';
const SELECTOR = process.env.PERF_VERIFY_SELECTOR || 'body';
const EXPECT_URL = process.env.PERF_VERIFY_EXPECT_URL || '';
const READY_SELECTOR = process.env.PERF_VERIFY_READY_SELECTOR || '';
const DO_INTERACT = process.env.PERF_VERIFY_INTERACT === 'true';
const TIMEOUT = Number(process.env.PERF_TIMEOUT || 60_000);
const BROWSER_PATH = process.env.PERF_BROWSER_PATH || '';
const BROWSER_CHANNEL = process.env.PERF_BROWSER_CHANNEL || '';

function parseCookies(str, urlObj) {
  const url = new URL('/', urlObj).href;
  return str.split(';').map((part) => {
    const idx = part.indexOf('=');
    if (idx < 0) return null;
    const name = part.slice(0, idx).trim();
    const value = part.slice(idx + 1).trim();
    if (!name) return null;
    return { name, value, url };
  }).filter(Boolean);
}

function parseHeader(str) {
  if (!str) return {};
  const idx = str.indexOf(':');
  if (idx < 0) return {};
  return { [str.slice(0, idx).trim()]: str.slice(idx + 1).trim() };
}

async function main() {
  const urlObj = new URL(TARGET_URL);
  const launchOpts = {};
  if (BROWSER_PATH) launchOpts.executablePath = BROWSER_PATH;
  else if (BROWSER_CHANNEL) launchOpts.channel = BROWSER_CHANNEL;
  const browser = await chromium.launch(launchOpts);
  let result;
  try {
    result = await run(browser, urlObj);
  } finally {
    await browser.close();
  }
  console.log(JSON.stringify(result, null, 2));
}

async function run(browser, urlObj) {
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, serviceWorkers: 'block' });
  if (COOKIE) {
    await context.addCookies(parseCookies(COOKIE, urlObj));
  }
  const page = await context.newPage();
  const headers = parseHeader(HEADER);
  if (Object.keys(headers).length) {
    // Only apply lane/env headers to same-origin requests to avoid CORS issues on CDN scripts.
    const targetOrigin = urlObj.origin;
    await page.route('**/*', (route) => {
      const req = route.request();
      const reqUrl = new URL(req.url());
      const merged = { ...req.headers() };
      if (reqUrl.origin === targetOrigin) Object.assign(merged, headers);
      return route.continue({ headers: merged });
    });
  }

  let errors = 0;
  page.on('pageerror', () => { errors++; });
  page.on('console', (msg) => {
    if (msg.type() === 'error') errors++;
  });

  const expected = new URL(EXPECT_URL || TARGET_URL, urlObj);
  function checkDestination() {
    const current = new URL(page.url());
    // Explicit expectations include query and fragment. Otherwise allow tracking
    // parameters, trailing slashes and ordinary in-page anchors.
    const path = (url) => url.pathname.replace(/\/$/, '');
    const route = (url) => /^#!?\//.test(url.hash) ? url.hash.split('?')[0] : '';
    const matches = EXPECT_URL ? current.href === expected.href :
      current.origin === expected.origin && path(current) === path(expected) && route(current) === route(expected);
    if (!matches) throw new CheckFailure('Unexpected destination URL', 7);
  }

  const response = await page.goto(TARGET_URL, { waitUntil: 'domcontentloaded', timeout: TIMEOUT });
  if (!response || !response.ok()) {
    throw new CheckFailure(response ? 'HTTP ' + response.status() : 'Navigation returned no HTTP response');
  }
  await page.waitForLoadState('networkidle', { timeout: TIMEOUT }).catch(() => {});

  if (READY_SELECTOR) {
    try {
      await page.waitForSelector(READY_SELECTOR, { state: 'visible', timeout: TIMEOUT });
    } catch {
      throw new CheckFailure('Required application state not visible', 8);
    }
  }
  checkDestination();
  const el = await page.$(SELECTOR);
  if (!el) throw new CheckFailure('Target not found', 3);
  if (!await el.isVisible()) throw new CheckFailure('Target not visible', 4);

  if (DO_INTERACT) {
    try {
      if (!await el.isEditable()) throw new Error();
      await el.click({ timeout: Math.min(5000, TIMEOUT) });
      checkDestination();
      const readText = (node) => {
        if (!node.isConnected || node.getRootNode().activeElement !== node) throw new Error();
        if (node.isContentEditable) return node.textContent;
        if (node.tagName === 'TEXTAREA' ||
            (node.tagName === 'INPUT' && ['text', 'search', 'tel', 'email', 'url'].includes(node.type))) {
          return node.value;
        }
        throw new Error();
      };
      const before = await el.evaluate(readText);
      await page.keyboard.type('x', { delay: 10 });
      await page.evaluate((timeout) => new Promise((resolve, reject) => {
        const timer = setTimeout(() => reject(new Error('No paint')), timeout);
        requestAnimationFrame(() => requestAnimationFrame(() => {
          clearTimeout(timer);
          resolve();
        }));
      }), TIMEOUT);
      const after = await el.evaluate(readText);
      // A pre-existing x plus an unrelated value change is insufficient.
      let index = 0;
      while (index < before.length && before[index] === after[index]) index++;
      if (after.length !== before.length + 1 || after[index] !== 'x' ||
          after.slice(index + 1) !== before.slice(index)) throw new Error();
    } catch (e) {
      if (e instanceof CheckFailure) throw e;
      throw new CheckFailure('Target did not accept text input', 5);
    }
  }

  if (READY_SELECTOR && !await page.locator(READY_SELECTOR).first().isVisible()) {
    throw new CheckFailure('Required application state disappeared', 8);
  }
  checkDestination();
  if (errors) throw new CheckFailure(errors + ' page error(s)', 6);
  return { ok: true, selector: SELECTOR, interacted: DO_INTERACT };
}

// Browser exceptions may contain URLs, selector values or page content.
class CheckFailure extends Error {
  constructor(message, code = 1) {
    super(message);
    this.code = code;
  }
}

main().catch((e) => {
  const known = e instanceof CheckFailure;
  console.error('perf-verify failed:', known ? e.message : e?.name === 'TimeoutError' ? 'Timeout' : 'Browser or configuration error');
  process.exit(known ? e.code : 1);
});
