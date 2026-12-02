'use strict';
function secondLargestDistinct(nums) {
  nums.sort((a, b) => b - a);
  for (let i = 1; i < nums.length; i++) if (nums[i] < nums[0]) return nums[i];
  return null;
}
module.exports = { secondLargestDistinct };
