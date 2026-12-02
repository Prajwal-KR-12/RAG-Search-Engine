// Model Window.location's non-configurable property; node --check alone misses this collision.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const elements = new Map();
const element = () => ({
  addEventListener() {}, replaceChildren() {}, append() {},
  classList: { toggle() {} }, click() {},
});
const context = vm.createContext({
  document: {
    createElement: element,
    getElementById(id) {
      if (!elements.has(id)) elements.set(id, element());
      return elements.get(id);
    },
    querySelectorAll: () => [],
  },
  fetch: async () => ({ ok: false, status: 401, json: async () => ({detail: 'Sign in'}) }),
});
Object.defineProperty(context, 'location', { get: () => ({}), configurable: false });
new vm.Script(fs.readFileSync('app/static/app.js', 'utf8')).runInContext(context);
assert.equal(typeof context.passageLocation, 'function');
assert.equal(context.passageLocation({page: 2}), 'Page 2');
assert.equal(context.passageLocation({heading: 'Annual leave'}), 'Annual leave');
console.log('Browser-global startup and source labels: PASS');
