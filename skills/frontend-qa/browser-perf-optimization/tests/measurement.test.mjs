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
  const page = {
    on() {},
    addInitScript() {},
    async goto() { return { status: () => status, ok: () => status < 400 }; },
    async waitForLoadState() {},
    async waitForSelector() {},
    async $(selector) {
      assert.equal(selector, 'body');
      return { isVisible: async () => true };
    },
    async evaluate(callback) { return callback(); },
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
    process: { argv: ['node', script, url], env: { PERF_WAIT_FOR_SELECTOR: 'body', PERF_COOKIE: options.cookie }, exit(code) { exitCode = code; } },
    console: { log: (message) => output.push(message), error: (message, detail) => output.push([message, detail].join(' ')) },
    window: { __perf: { paints: {}, marks: {}, measures: {}, longTasks: [] } },
    location: { href: url },
    performance: { getEntriesByType: (type) => type === 'resource' ? resources : [] },
  });
  return { exitCode, output, closed, cookies };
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
