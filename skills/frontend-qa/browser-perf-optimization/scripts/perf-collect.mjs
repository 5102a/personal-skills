#!/usr/bin/env node
/**
 * perf-collect.mjs — Playwright performance collector for browser-perf-optimization skill.
 *
 * Usage:
 *   PERF_COOKIE="k=v; k2=v2" PERF_HEADER="x-env-lane: canary" \
 *   PERF_WAIT_FOR_MARK="perf_input_interactive" PERF_WAIT_FOR_SELECTOR="#chat-input" \
 *   PERF_TIMEOUT=90000 PERF_NAV_TIMEOUT=60000 \
 *   node perf-collect.mjs <url>
 *
 * Outputs structured JSON to stdout with TTFB/FP/FCP/LCP/DCL/load/custom marks/longtasks/resources.
 * Exit 0 on success, non-zero on timeout or error.
 */
import { chromium } from 'playwright';

const TARGET_URL = process.argv[2];
if (!TARGET_URL) {
  console.error('Usage: node perf-collect.mjs <url>');
  process.exit(2);
}

const COOKIE = process.env.PERF_COOKIE || '';
const HEADER = process.env.PERF_HEADER || '';  // format: "key: value"
const WAIT_FOR_MARK = process.env.PERF_WAIT_FOR_MARK || '';
const WAIT_FOR_SELECTOR = process.env.PERF_WAIT_FOR_SELECTOR || '';
const TIMEOUT = Number(process.env.PERF_TIMEOUT || 90_000);
const NAV_TIMEOUT = Number(process.env.PERF_NAV_TIMEOUT || 60_000);
const BROWSER_PATH = process.env.PERF_BROWSER_PATH || '';
const BROWSER_CHANNEL = process.env.PERF_BROWSER_CHANNEL || '';

function isIpLiteral(hostname) {
  return /^\d{1,3}(\.\d{1,3}){3}$/.test(hostname) || hostname.includes(':');
}

function parentDomain(hostname) {
  // e.g. app.example.com -> .example.com so cookies work across auth.example.com etc.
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
  // Accept both "k:v" and "k: v" (extra headers are passed as single env string)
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
  const context = await browser.newContext({
    viewport: { width: 1440, height: 900 },
    serviceWorkers: 'block',
  });
  if (COOKIE) {
    await context.addCookies(parseCookies(COOKIE, urlObj));
  }
  const page = await context.newPage();
  const extraHeaders = parseHeader(HEADER);
  const extraHeaderKeys = Object.keys(extraHeaders);
  if (extraHeaderKeys.length) {
    // IMPORTANT: only apply lane/env headers to same-origin (page) requests.
    // Applying them to cross-origin CDN scripts triggers CORS preflight failures
    // because CDNs typically don't allow custom lane headers (e.g. x-env-lane)
    // in Access-Control-Allow-Headers.
    const targetOrigin = urlObj.origin;
    await page.route('**/*', (route) => {
      const req = route.request();
      const reqUrl = new URL(req.url());
      const headers = { ...req.headers() };
      if (reqUrl.origin === targetOrigin) {
        Object.assign(headers, extraHeaders);
      }
      route.continue({ headers });
    });
  }

  // Collect errors
  const errors = [];
  page.on('pageerror', (e) => errors.push(String(e.message || e)));

  // Inject observers
  await page.addInitScript(() => {
    window.__perf = { marks: {}, paints: {}, measures: {}, lcp: 0, longTasks: [] };
    new PerformanceObserver((list) => {
      for (const e of list.getEntries()) window.__perf.marks[e.name] = e.startTime;
    }).observe({ type: 'mark', buffered: true });
    new PerformanceObserver((list) => {
      for (const e of list.getEntries()) window.__perf.measures[e.name] = e.startTime;
    }).observe({ type: 'measure', buffered: true });
    new PerformanceObserver((list) => {
      for (const e of list.getEntries()) window.__perf.paints[e.name] = e.startTime;
    }).observe({ type: 'paint', buffered: true });
    new PerformanceObserver((list) => {
      const entries = list.getEntries();
      window.__perf.lcp = entries[entries.length - 1].startTime;
    }).observe({ type: 'largest-contentful-paint', buffered: true });
    new PerformanceObserver((list) => {
      for (const e of list.getEntries()) window.__perf.longTasks.push({ at: e.startTime, dur: e.duration });
    }).observe({ type: 'longtask', buffered: true });
  });

  // Navigate
  const start = Date.now();
  await page.goto(TARGET_URL, { waitUntil: 'domcontentloaded', timeout: NAV_TIMEOUT });

  // Wait for readiness condition
  if (WAIT_FOR_MARK) {
    // Flexible matching:
    //  - accepts plain name (e.g. perf_input_interactive)
    //  - matches wrapped measure name __<name>__ (common telemetry wrapper convention)
    //  - matches colon-suffixed marks (e.g. perf_input_interactive:accepted)
    //  - prefix match across marks and measures
    const candidates = (n) => {
      const bare = n;
      const wrapped = `__${n}__`;
      return [bare, wrapped];
    };
    await page.waitForFunction(
      (markName) => {
        const perf = window.__perf;
        if (!perf) return false;
        const hasMatch = (obj) => {
          if (!obj) return false;
          return Object.keys(obj).some((k) => {
            if (k === markName || k === `__${markName}__`) return true;
            if (k.startsWith(markName + ':')) return true;
            if (k.startsWith('__' + markName)) return true;
            return false;
          });
        };
        return hasMatch(perf.marks) || hasMatch(perf.measures);
      },
      WAIT_FOR_MARK,
      { timeout: TIMEOUT },
    );
  } else if (WAIT_FOR_SELECTOR) {
    await page.waitForSelector(WAIT_FOR_SELECTOR, { timeout: TIMEOUT });
  } else {
    await page.waitForLoadState('networkidle', { timeout: TIMEOUT }).catch(() => {});
    await page.evaluate(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)))).catch(() => {});
  }
  const elapsed = Date.now() - start;

  // Collect metrics
  const metrics = await page.evaluate(() => {
    const nav = performance.getEntriesByType('navigation')[0] || {};
    const resources = performance.getEntriesByType('resource').map((r) => ({
      name: r.name.split('/').pop()?.split('?')[0] || r.name,
      url: r.name.length > 120 ? r.name.slice(0, 120) + '...' : r.name,
      initiatorType: r.initiatorType,
      startTime: Math.round(r.startTime),
      duration: Math.round(r.duration),
      size: r.transferSize,
    }));
    const totalJsBytes = performance.getEntriesByType('resource')
      .filter((r) => r.initiatorType === 'script')
      .reduce((sum, r) => sum + (r.transferSize || 0), 0);
    const totalCssBytes = performance.getEntriesByType('resource')
      .filter((r) => r.initiatorType === 'link' || r.name.endsWith('.css'))
      .reduce((sum, r) => sum + (r.transferSize || 0), 0);
    const paintByName = {};
    for (const p of performance.getEntriesByType('paint')) {
      paintByName[p.name] = p.startTime;
    }
    return {
      url: location.href,
      elapsedMs: 0,
      ttfb: Math.round(nav.responseStart - nav.requestStart),
      domContentLoaded: Math.round(nav.domContentLoadedEventEnd - nav.startTime),
      loadEvent: Math.round(nav.loadEventEnd - nav.startTime || 0),
      firstPaint: Math.round(window.__perf.paints['first-paint'] || paintByName['first-paint'] || 0),
      fcp: Math.round(window.__perf.paints['first-contentful-paint'] || paintByName['first-contentful-paint'] || 0),
      lcp: Math.round(window.__perf.lcp || 0),
      marks: { ...window.__perf.marks, ...window.__perf.measures },
      rawMarks: window.__perf.marks,
      rawMeasures: window.__perf.measures,
      longTasks: window.__perf.longTasks,
      resourceCount: resources.length,
      totalJsBytes,
      totalCssBytes,
      resources,
    };
  });

  metrics.elapsedMs = elapsed;
  metrics.errors = errors;

  console.log(JSON.stringify(metrics, null, 2));
  await browser.close();
}

main().catch((e) => {
  console.error('perf-collect failed:', e.message || e);
  process.exit(1);
});
