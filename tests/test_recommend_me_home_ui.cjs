const { test } = require('node:test');
const assert = require('node:assert/strict');
const card = require('../app/static/recommend-me-home.js');

test('the headline names one sender, two senders, or counts', () => {
  assert.equal(card.headline({ waiting: 1, picks: [{ from: 'Jo', title: 'Arrival' }] }), 'Jo picked Arrival for you');
  assert.equal(card.headline({ waiting: 2, picks: [{ from: 'Jo', title: 'A' }, { from: 'Sam', title: 'B' }] }),
    'Jo and Sam picked 2 things for you');
  assert.equal(card.headline({ waiting: 7, picks: [{ from: 'Jo', title: 'A' }, { from: 'Sam', title: 'B' }] }),
    '7 picks are waiting for you');
});

test('newest pick time and only real link paths', () => {
  assert.equal(card.newest({ picks: [{ at: '2026-12-10T10:00:00Z' }, { at: '2026-12-10T12:00:00Z' }, {}] }), '2026-12-10T12:00:00Z');
  assert.equal(card.safeLink('/recommend/abcdefghijklmnopqrstuvwxyz012345'), '/recommend/abcdefghijklmnopqrstuvwxyz012345');
  assert.equal(card.safeLink('https://evil.example/recommend/abcdefghijklmnop'), null);
  assert.equal(card.safeLink('/recommend/short'), null);
});
