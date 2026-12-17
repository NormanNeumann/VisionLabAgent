const test = require('node:test');
const assert = require('node:assert/strict');
const { fmtDate, fmtNum, fmtKTokens } = require('../web/assets/markdown.js');

test('fmtDate formats both seconds and milliseconds consistently as YYYY/MM/DD HH:mm:ss', () => {
  const sec = 1797480000;
  const a = fmtDate(sec);
  const b = fmtDate(sec * 1000);
  assert.equal(a, b);
  assert.match(a, /^\d{4}\/\d{2}\/\d{2} \d{2}:\d{2}:\d{2}$/);
  assert.equal(fmtDate(0), '—');
});

test('fmtNum trims floating noise while preserving integers and precision', () => {
  assert.equal(fmtNum(54.443333333, 2), '54.44');
  assert.equal(fmtNum(45, 2), '45');
  assert.equal(fmtNum(null), '—');
  assert.equal(fmtNum(0.123456, 4), '0.1235');
});

test('fmtKTokens formats token totals clearly in k tokens', () => {
  assert.equal(fmtKTokens(4197), '4.20 k (4,197)');
  assert.equal(fmtKTokens(0), '0.00 k (0)');
  assert.equal(fmtKTokens(null), '—');
});
