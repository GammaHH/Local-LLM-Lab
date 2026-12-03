'use strict';
// MUTANT: returns the full raw demand and never subtracts stock.
const { expandShortfall: ref } = require('../reference.js');
function expandShortfall(recipes, item, amount, stock) {
  return ref(recipes, item, amount, {});
}
module.exports = { expandShortfall };
