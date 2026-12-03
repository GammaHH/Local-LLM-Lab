'use strict';
// MUTANT: lets stock of craftable items reduce their demand before propagation.
// Implemented as: reduce the amount requested for craftable items by their stock.
const { expandShortfall: ref } = require('../reference.js');
function expandShortfall(recipes, item, amount, stock) {
  if (stock && Object.prototype.hasOwnProperty.call(recipes, item)) {
    const reduced = Math.max(0, amount - (stock[item] || 0));
    return ref(recipes, item, reduced, stock);
  }
  return ref(recipes, item, amount, stock);
}
module.exports = { expandShortfall };
