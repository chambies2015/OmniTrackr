// Nov 29 2026 sweep of the phone speed pass (#363). A title page poster from Wikimedia Commons
// is a 500-pixel thumbnail on a computer and sits inside <picture> with a 250-pixel copy for
// phones. #363 only handled a failed <source>, so a failed computer thumbnail, or a phone whose
// <source> and then <img> thumbnail both failed, left an empty poster.
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const source = fs.readFileSync(path.join(__dirname, '..', 'app', 'static', 'site.js'), 'utf8');
const block = source.slice(source.indexOf('/* Wikipedia posters arrive as Wikimedia thumbnails'));

const ORIGINAL = 'https://upload.wikimedia.org/wikipedia/commons/b/b3/CasablancaPoster-Gold.jpg';
const DESKTOP = 'https://upload.wikimedia.org/wikipedia/commons/thumb/b/b3/CasablancaPoster-Gold.jpg/500px-CasablancaPoster-Gold.jpg';
const PHONE = 'https://upload.wikimedia.org/wikipedia/commons/thumb/b/b3/CasablancaPoster-Gold.jpg/250px-CasablancaPoster-Gold.jpg';

// A browser-like <picture>: with its <source> the phone shows PHONE, without it the <img>'s own file.
function poster({ phone, failed = false, loaded = false }) {
  const picture = { tagName: 'PICTURE', sources: [{}] };
  picture.querySelectorAll = () => picture.sources.map((s, i) => ({ remove() { picture.sources.splice(i, 1); } }));
  const img = {
    tagName: 'IMG', dataset: {}, parentElement: picture, attrs: { src: DESKTOP },
    getAttribute(name) { return this.attrs[name] || null; },
    get src() { return this.attrs.src; },
    set src(value) { this.attrs.src = value; },
    get currentSrc() { return phone && picture.sources.length ? PHONE : this.attrs.src; },
    get complete() { return failed || loaded; },
    get naturalWidth() { return loaded ? 250 : 0; },
  };
  return { img, picture };
}

function run(images) {
  const listeners = {};
  const document = {
    addEventListener(type, fn) { listeners[type] = fn; },
    querySelectorAll: selector => (selector.includes('picture > img') ? images : []),
  };
  vm.runInContext(block, vm.createContext({ document }));
  return listeners;
}

test('a computer whose Commons thumbnail fails gets the original upload', () => {
  const { img, picture } = poster({ phone: false });
  run([]).error({ target: img });
  assert.equal(img.src, ORIGINAL);
  assert.equal(picture.sources.length, 1, 'the phone copy is left for phones');
});

test('a phone whose small copy and then thumbnail both fail ends on the original', () => {
  const { img, picture } = poster({ phone: true });
  const listeners = run([]);
  listeners.error({ target: img });  // the 250-pixel <source>
  assert.equal(picture.sources.length, 0);
  assert.equal(img.src, DESKTOP, 'the browser tries the <img> file next');
  listeners.error({ target: img });  // the 500-pixel <img> file
  assert.equal(img.src, ORIGINAL);
  img.attrs.src = ORIGINAL;
  listeners.error({ target: img });  // the original itself
  assert.equal(img.src, ORIGINAL, 'never loops');
});

test('a computer thumbnail that failed before site.js ran is fixed straight away', () => {
  const broken = poster({ phone: false, failed: true });
  const fine = poster({ phone: false, loaded: true });
  run([broken.img, fine.img]);
  assert.equal(broken.img.src, ORIGINAL);
  assert.equal(fine.img.src, DESKTOP);
});

test('a <picture> whose <img> is not a thumbnail is left alone', () => {
  const { img, picture } = poster({ phone: false });
  img.attrs.src = 'https://media.rawg.io/media/resize/640/-/games/4cf/4cfc6b7f1850590a4634b08bfab308ab.jpg';
  run([]).error({ target: img });
  assert.equal(img.src, 'https://media.rawg.io/media/resize/640/-/games/4cf/4cfc6b7f1850590a4634b08bfab308ab.jpg');
  assert.equal(picture.sources.length, 1);
  assert.equal(img.dataset.thumbFailed, undefined);
});
