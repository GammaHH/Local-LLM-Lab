'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const { secondLargestDistinct } = require('./solution.js');

const T = { timeout: 5000 };

test('empty array returns null', T, () => {
  assert.equal(secondLargestDistinct([]), null);
});

test('single element returns null', T, () => {
  assert.equal(secondLargestDistinct([7]), null);
});

test('all equal values return null', T, () => {
  assert.equal(secondLargestDistinct([5, 5, 5]), null);
});

test('basic unsorted input', T, () => {
  assert.equal(secondLargestDistinct([3, 1, 3, 2]), 2);
});

test('duplicates of the maximum are ignored', T, () => {
  assert.equal(secondLargestDistinct([9, 9, 4, 9]), 4);
});

test('negative values', T, () => {
  assert.equal(secondLargestDistinct([-1, -2]), -2);
  assert.equal(secondLargestDistinct([-5, -3, -3, -9]), -5);
});

test('zero mixed with negatives', T, () => {
  assert.equal(secondLargestDistinct([0, -1, 0]), -1);
});

test('multi-digit values are compared numerically', T, () => {
  assert.equal(secondLargestDistinct([10, 9, 2]), 9);
  assert.equal(secondLargestDistinct([100, 25, 3, 100]), 25);
});

test('does not mutate the input array', T, () => {
  const input = [4, 1, 3, 2, 4];
  const copy = input.slice();
  secondLargestDistinct(input);
  assert.deepEqual(input, copy);
});

test('large input (200,000 elements)', T, () => {
  let x = 123456789;
  const nums = new Array(200000);
  for (let i = 0; i < nums.length; i++) {
    x = (x * 1103515245 + 12345) % 2147483648;
    nums[i] = (x % 2000001) - 1000000;
  }
  let a = -Infinity;
  let b = -Infinity;
  for (const n of nums) {
    if (n > a) { b = a; a = n; } else if (n < a && n > b) { b = n; }
  }
  assert.equal(secondLargestDistinct(nums), b === -Infinity ? null : b);
});
