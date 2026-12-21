const { test } = require('node:test');
const assert = require('node:assert/strict');
const { buildWaterfallSummary } = require('../web/assets/trace_waterfall.js');

test('buildWaterfallSummary returns null for empty input', () => {
  assert.equal(buildWaterfallSummary([]), null);
  assert.equal(buildWaterfallSummary(null), null);
});

test('buildWaterfallSummary orders chronologically, marks slowest call, and preserves bounds', () => {
  const calls = [
    { id: 'c3', role: 'main', model: 'm-fast', status: '完成', started: 3000, duration: 1000, usage: { total_tokens: 400 } },
    { id: 'c1', role: 'main', model: 'm-fast', status: '完成', started: 1000, duration: 1500, usage: { input_tokens: 300, output_tokens: 200 } },
    { id: 'c2', role: 'verify', model: 'm-strong', status: '完成', started: 2000, duration: 7500, usage: { total_tokens: 1800 } },
  ];
  const wf = buildWaterfallSummary(calls);
  assert.equal(wf.count, 3);
  assert.equal(wf.shown, 3);
  assert.equal(wf.totalDurationMs, 10000);
  assert.equal(wf.totalTokens, 2700);
  assert.equal(wf.hasTiming, true);
  assert.equal(wf.slowestIndex, 1);
  assert.deepEqual(wf.rows.map(r => r.id), ['c1', 'c2', 'c3']);
  assert.equal(wf.rows[1].isSlowest, true);
  assert.equal(wf.rows[0].isSlowest, false);
  for (const r of wf.rows) {
    assert.ok(r.offsetPct >= 0 && r.widthPct >= 4);
    assert.ok(r.offsetPct + r.widthPct <= 100.01);
  }
});

test('buildWaterfallSummary falls back to token ratio when duration is absent and tracks retry/error flags', () => {
  const calls = [
    { id: 'f1', role: 'plan', model: 'm-1', status: '失败', started: 1000, usage: { total_tokens: 1000 } },
    { id: 'r1', role: 'plan', model: 'm-1', status: '完成', started: 2000, is_retry: true, usage: { total_tokens: 3000 } },
  ];
  const wf = buildWaterfallSummary(calls);
  assert.equal(wf.hasTiming, false);
  assert.equal(wf.slowestIndex, -1);
  assert.equal(wf.rows[0].isError, true);
  assert.equal(wf.rows[1].isRetry, true);
  assert.equal(wf.rows[0].widthPct, 25);
  assert.equal(wf.rows[1].widthPct, 75);
});
