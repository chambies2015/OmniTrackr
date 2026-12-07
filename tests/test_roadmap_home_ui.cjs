const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');

const { safePath } = require(path.join(__dirname, '..', 'app', 'static', 'roadmap-home.js'));

test('roadmap home card only links inside the site', () => {
  assert.equal(safePath('/roadmap#vote'), '/roadmap#vote');
  assert.equal(safePath('/changelog#didnt-finish'), '/changelog#didnt-finish');
  assert.equal(safePath('//evil.example/x'), '/roadmap#vote');
  assert.equal(safePath('https://evil.example/'), '/roadmap#vote');
  assert.equal(safePath('javascript:alert(1)'), '/roadmap#vote');
  assert.equal(safePath('/x" onmouseover="y'), '/roadmap#vote');
  assert.equal(safePath(null), '/roadmap#vote');
});
