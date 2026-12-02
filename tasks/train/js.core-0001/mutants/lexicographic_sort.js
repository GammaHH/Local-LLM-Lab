'use strict';
function secondLargestDistinct(nums) {
  const u = [...new Set(nums)].sort().reverse();
  return u.length < 2 ? null : u[1];
}
module.exports = { secondLargestDistinct };
