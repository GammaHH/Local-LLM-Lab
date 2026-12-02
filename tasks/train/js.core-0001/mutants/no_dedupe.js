'use strict';
function secondLargestDistinct(nums) {
  const s = [...nums].sort((a, b) => b - a);
  return s.length < 2 ? null : s[1];
}
module.exports = { secondLargestDistinct };
