'use strict';
function secondLargestDistinct(nums) {
  if (nums.length === 0) throw new Error('empty input');
  let first = null;
  let second = null;
  for (const n of nums) {
    if (first === null || n > first) { second = first; first = n; }
    else if (n < first && (second === null || n > second)) second = n;
  }
  return second;
}
module.exports = { secondLargestDistinct };
