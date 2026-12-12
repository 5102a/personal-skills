import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';
import vm from 'node:vm';

async function runWithPage(script, status, resources = [], options = {}) {
  const url = options.url ?? 'https://example.invalid/';
  const cookies = [];
  const output = [];
  let exitCode = 0;
  let closed = false;
  let destination = options.destination ?? url;
  let resourceReads = 0;
  const events = {};
  const field = {
    isConnected: true, tagName: 'INPUT', type: 'text', value: 'existing',
    getRootNode: () => ({ activeElement: options.focusLost ? null : field }),
  };
  class PerformanceObserver {
    constructor(callback) { this.callback = callback; }
    observe({ type }) {
      const entries = options.entries?.[type] || [];
      if (entries.length) this.callback({ getEntries: () => entries });
    }
  }
  const page = {
    on(event, handler) { events[event] = handler; },
    addInitScript(callback) { callback(); },
    url: () => destination,
    async waitForFunction(callback, arg) {
      if (!callback(arg)) throw Object.assign(new Error('secret'), { name: 'TimeoutError' });
    },
    async goto() {
      if (options.error) events.pageerror(new Error('secret'));
      return { status: () => status, ok: () => status < 400 };
    },
    async waitForLoadState() {},
    async waitForSelector() {
      if (options.missing) throw new Error('secret');
    },
    locator: () => ({ first: () => ({ isVisible: async () => !options.disappears }) }),
    keyboard: {
      async type(key) {
        if (options.unrelated) field.value += '!';
        else if (!options.swallow) field.value += key;
        destination = options.afterTyping ?? destination;
      },
    },
    async $(selector) {
      assert.equal(selector, options.env?.PERF_VERIFY_SELECTOR ?? 'body');
      return {
        isVisible: async () => true,
        isEditable: async () => !options.readonly,
        async click() {},
        evaluate: async (callback) => callback(field),
      };
    },
    async evaluate(callback, arg) { return callback(arg); },
  };
  const chromium = {
    async launch() {
      return {
        async newContext() { return { newPage: async () => page, addCookies: async (entries) => cookies.push(...entries.map((entry) => ({ ...entry }))) }; },
        async close() { closed = true; },
      };
    },
  };
  const source = await readFile(new URL('../scripts/' + script, import.meta.url), 'utf8');
  await vm.runInNewContext(source.replace(/^import.*$/gm, ''), {
    chromium, URL,
    process: { argv: ['node', script, url], env: { PERF_WAIT_FOR_SELECTOR: 'body', PERF_COOKIE: options.cookie, ...options.env }, exit(code) { exitCode = code; } },
    console: { log: (message) => output.push(message), error: (message, detail) => output.push([message, detail].join(' ')) },
    window: {}, PerformanceObserver, setTimeout, clearTimeout,
    requestAnimationFrame: (callback) => { if (!options.noPaint) callback(); },
    location: { href: url },
    performance: {
      getEntriesByType(type) {
        if (type !== 'resource') return [];
        resourceReads++;
        return resources;
      },
    },
  });
  return { exitCode, output, closed, cookies, resourceReads };
}

for (const script of ['perf-collect.mjs', 'perf-verify.mjs']) {
  test(script + ' rejects an HTTP error page even when the body exists', async () => {
    const result = await runWithPage(script, 503);
    assert.notEqual(result.exitCode, 0);
    assert.match(result.output.join(' '), /HTTP 503/);
    assert.equal(result.closed, true);
  });
}

test('collector counts stylesheets with query strings and excludes other link resources', async () => {
  const result = await runWithPage('perf-collect.mjs', 200, [
    { name: 'https://example.invalid/site.css?v=1', initiatorType: 'link', transferSize: 120 },
    { name: 'https://example.invalid/theme.css?v=2', initiatorType: 'css', transferSize: 30 },
    { name: 'https://example.invalid/main.js', initiatorType: 'link', transferSize: 500 },
  ]);
  assert.equal(result.exitCode, 0);
  assert.equal(JSON.parse(result.output[0]).totalCssBytes, 150);
});

test('verifier still accepts a successful page with a visible body', async () => {
  const result = await runWithPage('perf-verify.mjs', 200);
  assert.equal(result.exitCode, 0);
  assert.equal(JSON.parse(result.output[0]).ok, true);
  assert.equal(result.closed, true);
});

for (const script of ['perf-collect.mjs', 'perf-verify.mjs']) {
  test(script + ' scopes Cookie to the target host', async () => {
    for (const url of [
      'https://a.example.co.uk/app?x=1',
      'http://127.0.0.1:8080/app',
      'http://[::1]:8080/app',
      'http://localhost:8080/app',
    ]) {
      const result = await runWithPage(script, 200, [], { url, cookie: 'session=fake=value' });
      assert.equal(result.exitCode, 0);
      assert.deepEqual(result.cookies, [{ name: 'session', value: 'fake=value', url: new URL('/', url).href }]);
    }
  });
}

test('observer preserves mark timestamps, measure starts, durations and completion times', async () => {
  const entries = {
    mark: [{ name: 'ready', startTime: 50 }],
    measure: [
      { name: 'ready', startTime: 0, duration: 70 },
      { name: 'load', startTime: 15, duration: 20 },
    ],
  };
  const result = await runWithPage('perf-collect.mjs', 200, [], { entries });
  const m = JSON.parse(result.output[0]);
  assert.deepEqual(m.marks, { ready: 50, load: 35 });
  assert.deepEqual(m.rawMarks, { ready: 50 });
  assert.deepEqual(m.rawMeasures, { ready: 0, load: 15 });
  assert.deepEqual(m.measureDetails.ready, { startTime: 0, duration: 70, endTime: 70 });
});

test('exact waits reject loose matches and legacy retains original matching', async () => {
  for (const name of ['__readyLater__', '__ready__', 'ready:ok', 'ready']) {
    for (const mode of ['legacy', 'exact']) {
      for (const type of ['mark', 'measure']) {
        const entries = { [type]: [{ name, startTime: 0, duration: 10 }] };
        const env = { PERF_WAIT_FOR_MARK: 'ready', PERF_MARK_MATCH: mode === 'legacy' ? undefined : mode };
        const result = await runWithPage('perf-collect.mjs', 200, [], { entries, env });
        assert.equal(result.exitCode, mode === 'legacy' || name === 'ready' ? 0 : 1);
        assert.equal(result.closed, true);
        assert.doesNotMatch(result.output.join(' '), /secret/);
      }
    }
  }
});

test('collector uses one resource snapshot and omits credentials, queries and fragments', async () => {
  const url = 'https://user:secret@example.invalid/site.js?secret#secret';
  const result = await runWithPage('perf-collect.mjs', 200, [
    { name: url, initiatorType: 'script', transferSize: 15 },
    { name: 'data:text/css,secret', initiatorType: 'link', transferSize: 1 },
  ], { url, error: true });
  assert.equal(result.resourceReads, 1);
  assert.deepEqual(JSON.parse(result.output[0]).errors, ['pageerror']);
  assert.equal(JSON.parse(result.output[0]).totalJsBytes, 15);
  assert.doesNotMatch(result.output.join(' '), /secret/);
});

const interact = { PERF_TIMEOUT: '50', PERF_VERIFY_SELECTOR: '#editor', PERF_VERIFY_INTERACT: 'true' };
test('interaction requires focus, editability and a retained change', async () => {
  for (const option of ['readonly', 'swallow', 'focusLost', 'unrelated', 'noPaint', 'success']) {
    const result = await runWithPage('perf-verify.mjs', 200, [], { env: interact, [option]: true });
    assert.equal(result.exitCode, option === 'success' ? 0 : 5);
    assert.equal(result.closed, true);
    assert.doesNotMatch(result.output.join(' '), /existing/);
  }
});

test('check destination before and after typing and permit deliberate redirects', async () => {
  for (const destination of ['https://example.invalid/login?secret', 'https://example.invalid/#/login', 'https://other.invalid/']) {
    for (const stage of ['destination', 'afterTyping']) {
      const result = await runWithPage('perf-verify.mjs', 200, [], { env: interact, [stage]: destination });
      assert.equal(result.exitCode, 7);
      assert.equal(result.closed, true);
      assert.doesNotMatch(result.output.join(' '), /secret/);
    }
  }
  const destination = 'https://example.invalid/app?secret';
  const env = { PERF_VERIFY_EXPECT_URL: '/app?secret' };
  assert.equal((await runWithPage('perf-verify.mjs', 200, [], { destination, env })).exitCode, 0);
  assert.equal((await runWithPage('perf-verify.mjs', 200, [], { destination, env: { PERF_VERIFY_EXPECT_URL: '/app' } })).exitCode, 7);
});

test('require requested app state even on HTTP 200 and suppress raw errors', async () => {
  const env = { PERF_VERIFY_READY_SELECTOR: '#application' };
  for (const [option, code] of [['missing', 8], ['disappears', 8], ['error', 6], ['success', 0]]) {
    const result = await runWithPage('perf-verify.mjs', 200, [], { env, [option]: true });
    assert.equal(result.exitCode, code);
    assert.equal(result.closed, true);
    assert.doesNotMatch(result.output.join(' '), /secret/);
  }
});
