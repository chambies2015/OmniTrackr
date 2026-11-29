// "Keep this look" on /supporters and in Settings → Supporter, and the badge preview on the dashboard note.
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const page = require('../app/static/supporters-page.js');
const ask = require('../app/static/support-ask.js');

function settingsScript() {
  const sandbox = { window: {}, document: { getElementById: () => null, addEventListener() {} }, module: { exports: {} } };
  vm.createContext(sandbox);
  vm.runInContext(fs.readFileSync(path.join(__dirname, '../app/static/supporter.js'), 'utf8'), sandbox);
  return sandbox.module.exports;
}

test('the try-on look reads back as one sentence', () => {
  assert.equal(page.lookSummary({ theme: 'sakura', accent: 'gold', banner: 'filmstrip', frame: 'halo' }),
    'Your look: the Sakura theme, gold, the film strip banner and the halo frame.');
  assert.equal(page.lookSummary({ theme: 'default', accent: 'teal', banner: 'none', frame: 'none' }), 'Your look: teal.');
  assert.equal(page.lookSummary({}), '');
});

test('the button sells only what the payment switches on', () => {
  const coffee = page.keepPlan({ theme: 'sakura', accent: 'teal', banner: 'aurora', frame: 'halo' }, true);
  assert.equal(coffee.place, 'kofi');
  assert.equal(coffee.need, '');
  const member = page.keepPlan({ theme: 'midnight', accent: 'teal', banner: 'neon', frame: 'halo' }, true);
  assert.equal(member.place, 'tiers');
  assert.match(member.label, /Popcorn, \$3 a month/);
  assert.equal(member.need, 'The Midnight theme and neon banner come with a monthly membership. Popcorn, the first tier, has them.');
  const one = page.keepPlan({ theme: 'default', accent: 'teal', banner: 'aurora', frame: 'orbit' }, true);
  assert.match(one.need, /^The orbit frame comes with a monthly membership\. Popcorn, the first tier, has it\.$/);
  // Gold is free for founding supporters in December and needs Director's Cut after.
  assert.match(page.keepPlan({ theme: 'default', accent: 'gold' }, true).need, /founding supporter/);
  const gold = page.keepPlan({ theme: 'gilded', accent: 'violet' }, false);
  assert.equal(gold.place, 'tiers');
  assert.match(gold.label, /Director's Cut/);
});

test('a saved look keeps known-looking names and falls back to the defaults', () => {
  assert.deepEqual(page.readLook({ theme: 'sakura', accent: 'gold' }),
    { theme: 'sakura', accent: 'gold', banner: 'aurora', frame: 'halo' });
  assert.deepEqual(page.readLook({ theme: '<b>', accent: 7, frame: 'x'.repeat(17) }),
    { theme: 'default', accent: 'violet', banner: 'aurora', frame: 'halo' });
  assert.deepEqual(page.readLook(null), { theme: 'default', accent: 'violet', banner: 'aurora', frame: 'halo' });
});

test('the code shown after the Ko-fi press must look like a supporter code', () => {
  assert.deepEqual(page.codeWords({ code: 'OT-12-a1b2c3', email: 'maya@example.com' }), { email: 'maya@example.com', code: 'OT-12-a1b2c3' });
  assert.deepEqual(page.codeWords({ code: 'OT-12-a1b2c3', email: 'nope' }), { email: '', code: 'OT-12-a1b2c3' });
  assert.equal(page.codeWords({ code: 'OT-12-<img>' }), null);
  assert.equal(page.codeWords(null), null);
  assert.equal(ask.validCode('OT-4-0f0f0f'), 'OT-4-0f0f0f');
  assert.equal(ask.validCode('javascript:1'), null);
});

test('the note links only to /supporters and names the email a payment finds', () => {
  assert.equal(ask.safePath('/supporters?from=ask#try-heading'), '/supporters?from=ask#try-heading');
  assert.equal(ask.safePath('//evil.example/supporters'), null);
  assert.equal(ask.safePath('/supporters"><script>'), null);
  assert.equal(ask.thankYouNote({ email: 'maya@example.com' }),
    'Ko-fi opened in a new tab. Pay with maya@example.com and your supporter perks switch on by themselves, usually within a minute.');
  assert.match(ask.thankYouNote({}), /Use the same email there as here/);
});

test('Settings → Supporter offers the right way to keep a previewed theme', () => {
  const { tryKeepPlan } = settingsScript();
  const status = { member_themes: ['midnight', 'matinee'], gold_themes: ['gilded'], founding_open: false };
  assert.equal(tryKeepPlan(status, null), null);
  assert.equal(tryKeepPlan(status, 'sakura').place, 'kofi');
  assert.match(tryKeepPlan(status, 'sakura').label, /^Keep Sakura: buy a \$3 coffee/);
  assert.equal(tryKeepPlan(status, 'midnight').place, 'tiers');
  assert.match(tryKeepPlan(status, 'gilded').label, /Director's Cut/);
  assert.equal(tryKeepPlan({ ...status, founding_open: true }, 'gilded').place, 'kofi');
});
