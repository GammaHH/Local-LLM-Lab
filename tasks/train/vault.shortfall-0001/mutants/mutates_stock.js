'use strict';
// MUTANT: correct result, but zeroes the caller's stock object as a side effect.
const { expandShortfall: ref } = require('../reference.js');
function expandShortfall(recipes, item, amount, stock) {
  const result = ref(recipes, item, amount, stock);
  if (stock) for (const k of Object.keys(stock)) stock[k] = 0;
  return result;
}
module.exports = { expandShortfall };
