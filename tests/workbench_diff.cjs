// Run with node tests/workbench_diff.cjs. Exercise the sibling traversal without a browser.
const assert = require('node:assert/strict');
const source = require('node:fs').readFileSync(require('node:path').join(__dirname,'../workbench.js'),'utf8');
const same = Function(source.slice(source.indexOf('function sameChildren'),source.indexOf('function patch('))+';return sameChildren')();
function container(...values) {
  let firstChild=null;
  for(const value of values.reverse()) {
    firstChild={value,nextSibling:firstChild,isEqualNode(other){return value===other.value}};
  }
  return {firstChild,get innerHTML(){throw Error('unexpected serialization')}};
}
assert(same(container(),container()));
assert(same(container('log','status'),container('log','status')));
assert(!same(container('log','status'),container('log','changed')));
assert(!same(container('log'),container('log','next')));
assert(!same(container('log','next'),container('log')));
