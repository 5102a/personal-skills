#!/usr/bin/env node
/**
 * perf-verify.mjs — Functional bottom-line verifier for browser-perf-optimization skill.
 *
 * Usage:
 *   PERF_COOKIE="..." PERF_HEADER="..." PERF_VERIFY_SELECTOR="#chat-input"
 *   PERF_VERIFY_INTERACT=true   # also try clicking/focusing the selector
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
const DO_INTERACT = process.env.PERF_VERIFY_INTERACT === 'true';
const TIMEOUT = Number(process.env.PERF_TIMEOUT || 60_000);
const BROWSER_PATH = process.env.PERF_BROWSER_PATH || '';
const BROWSER_CHANNEL = process.env.PERF_BROWSER_CHANNEL || '';

function isIpLiteral(hostname) {
  return /^\d{1,3}(\.\d{1,3}){3}$/.test(hostname) || hostname.includes(':');
}

function parentDomain(hostname) {
  if (isIpLiteral(hostname)) return hostname;
  const parts = hostname.split('.');
  if (parts.length <= 2) return hostname;
  return '.' + parts.slice(-2).join('.');
}

function parseCookies(str, urlObj) {
  const domain = parentDomain(urlObj.hostname);
  return str.split(';').map((part) => {
    const idx = part.indexOf('=');
    if (idx < 0) return null;
    const name = part.slice(0, idx).trim();
    const value = part.slice(idx + 1).trim();
    if (!name) return null;
    return { name, value, domain, path: '/' };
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
      route.continue({ headers: merged });
    });
  }

  const errors = [];
  page.on('pageerror', (e) => errors.push(String(e.message || e)));
  page.on('console', (msg) => {
    if (msg.type() === 'error') errors.push(`console.error: ${msg.text()}`);
  });

  await page.goto(TARGET_URL, { waitUntil: 'domcontentloaded', timeout: TIMEOUT });
  await page.waitForLoadState('networkidle', { timeout: TIMEOUT }).catch(() => {});

  // Check selector
  const el = await page.$(SELECTOR);
  if (!el) {
    console.error(`FAIL: selector "${SELECTOR}" not found`);
    await browser.close();
    process.exit(3);
  }
  const visible = await el.isVisible().catch(() => false);
  if (!visible) {
    console.error(`FAIL: selector "${SELECTOR}" not visible`);
    await browser.close();
    process.exit(4);
  }

  // Optional interaction: click/focus and type a character
  if (DO_INTERACT) {
    try {
      await el.click({ timeout: 5000 });
      await el.focus();
      await page.keyboard.type('x', { delay: 10 });
    } catch (e) {
      console.error(`FAIL: could not interact with "${SELECTOR}": ${e.message}`);
      await browser.close();
      process.exit(5);
    }
  }

  if (errors.length > 0) {
    console.error(`FAIL: ${errors.length} page error(s):\n  ${errors.slice(0, 5).join('\n  ')}`);
    await browser.close();
    process.exit(6);
  }

  console.log(JSON.stringify({ ok: true, selector: SELECTOR, interacted: DO_INTERACT }, null, 2));
  await browser.close();
}

main().catch((e) => {
  console.error('perf-verify failed:', e.message || e);
  process.exit(1);
});
