'use strict';
function secondLargestDistinct(nums) {
  if (new Set(nums).size < 2) return null;
  let m = -Infinity;
  for (const n of nums) if (n > m) m = n;
  return m;
}
module.exports = { secondLargestDistinct };
