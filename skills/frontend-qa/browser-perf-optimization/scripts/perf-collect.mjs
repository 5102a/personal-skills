#!/usr/bin/env node
/**
 * perf-collect.mjs — Playwright performance collector for browser-perf-optimization skill.
 *
 * Usage:
 *   PERF_COOKIE="k=v; k2=v2" PERF_HEADER="x-env-lane: canary" \
 *   PERF_WAIT_FOR_MARK="perf_input_interactive" PERF_MARK_MATCH=exact \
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
const MARK_MATCH = process.env.PERF_MARK_MATCH || 'legacy';
const WAIT_FOR_SELECTOR = process.env.PERF_WAIT_FOR_SELECTOR || '';
const TIMEOUT = Number(process.env.PERF_TIMEOUT || 90_000);
const NAV_TIMEOUT = Number(process.env.PERF_NAV_TIMEOUT || 60_000);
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
  // Accept both "k:v" and "k: v" (extra headers are passed as single env string)
  const idx = str.indexOf(':');
  if (idx < 0) return {};
  return { [str.slice(0, idx).trim()]: str.slice(idx + 1).trim() };
}

async function main() {
  if (!['legacy', 'exact'].includes(MARK_MATCH)) {
    throw new CheckFailure('PERF_MARK_MATCH must be legacy or exact', 2);
  }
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
      return route.continue({ headers });
    });
  }

  // Collect errors
  const errors = [];
  page.on('pageerror', () => errors.push('pageerror'));

  // Inject observers
  await page.addInitScript(() => {
    window.__perf = { marks: Object.create(null), paints: {}, measures: Object.create(null), measureDetails: Object.create(null), lcp: 0, longTasks: [] };
    new PerformanceObserver((list) => {
      for (const e of list.getEntries()) window.__perf.marks[e.name] = e.startTime;
    }).observe({ type: 'mark', buffered: true });
    new PerformanceObserver((list) => {
      for (const { name, startTime, duration } of list.getEntries()) {
        window.__perf.measures[name] = startTime;
        window.__perf.measureDetails[name] = { startTime, duration, endTime: startTime + duration };
      }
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
  const response = await page.goto(TARGET_URL, { waitUntil: 'domcontentloaded', timeout: NAV_TIMEOUT });
  if (!response || !response.ok()) {
    throw new CheckFailure(response ? 'HTTP ' + response.status() : 'Navigation returned no HTTP response');
  }

  // Wait for readiness condition
  if (WAIT_FOR_MARK) {
    await page.waitForFunction(
      ({ markName, mode }) => {
        const perf = window.__perf;
        if (!perf) return false;
        const hasMatch = (obj) => {
          if (!obj) return false;
          return Object.keys(obj).some((k) => {
            if (mode === 'exact') return k === markName;
            if (k === markName || k === `__${markName}__`) return true;
            if (k.startsWith(markName + ':')) return true;
            if (k.startsWith('__' + markName)) return true;
            return false;
          });
        };
        return hasMatch(perf.marks) || hasMatch(perf.measures);
      },
      { markName: WAIT_FOR_MARK, mode: MARK_MATCH },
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
    function cleanUrl(value) {
      const url = new URL(value);
      return ['http:', 'https:'].includes(url.protocol) ? url.origin + url.pathname : url.protocol;
    }
    let totalJsBytes = 0;
    let totalCssBytes = 0;
    const resources = performance.getEntriesByType('resource').map((r) => {
      const url = cleanUrl(r.name);
      if (r.initiatorType === 'script') totalJsBytes += r.transferSize || 0;
      // Extensionless stylesheets require a separate MIME-based check.
      if (url.toLowerCase().endsWith('.css')) totalCssBytes += r.transferSize || 0;
      return {
        name: url.split('/').pop() || url,
        url: url.length > 120 ? url.slice(0, 120) + '...' : url,
        initiatorType: r.initiatorType,
        startTime: Math.round(r.startTime),
        duration: Math.round(r.duration),
        size: r.transferSize,
      };
    });
    const measureEnds = Object.fromEntries(
      Object.entries(window.__perf.measureDetails).map(([name, entry]) => [name, entry.endTime]),
    );
    const paintByName = {};
    for (const p of performance.getEntriesByType('paint')) {
      paintByName[p.name] = p.startTime;
    }
    return {
      url: cleanUrl(location.href),
      elapsedMs: 0,
      ttfb: Math.round(nav.responseStart - nav.requestStart),
      domContentLoaded: Math.round(nav.domContentLoadedEventEnd - nav.startTime),
      loadEvent: Math.round(nav.loadEventEnd - nav.startTime || 0),
      firstPaint: Math.round(window.__perf.paints['first-paint'] || paintByName['first-paint'] || 0),
      fcp: Math.round(window.__perf.paints['first-contentful-paint'] || paintByName['first-contentful-paint'] || 0),
      lcp: Math.round(window.__perf.lcp || 0),
      marks: { ...measureEnds, ...window.__perf.marks },
      measureDetails: window.__perf.measureDetails,
      rawMarks: window.__perf.marks,
      rawMeasures: window.__perf.measures,
      longTasks: window.__perf.longTasks,
      resourceCount: resources.length,
      totalJsBytes,
      totalCssBytes,
      resources,
    };
  });

  metrics.markMatch = WAIT_FOR_MARK ? MARK_MATCH : null;
  metrics.elapsedMs = elapsed;
  metrics.errors = errors;

  return metrics;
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
  console.error('perf-collect failed:', known ? e.message : e?.name === 'TimeoutError' ? 'Timeout' : 'Browser or configuration error');
  process.exit(known ? e.code : 1);
});
