'use strict';
// MUTANT: subtracts stock without clamping at zero, so surplus gives negative shortfalls.
const { expandShortfall: ref } = require('../reference.js');
function expandShortfall(recipes, item, amount, stock) {
  const full = ref(recipes, item, amount, {});
  const result = {};
  for (const k of Object.keys(full)) {
    const v = full[k] - ((stock && stock[k]) || 0);
    if (v !== 0) result[k] = v;
  }
  return result;
}
module.exports = { expandShortfall };
