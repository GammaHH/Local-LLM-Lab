'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const { expandShortfall } = require('./solution.js');

const T = { timeout: 5000 };

test('raw item with partial stock', T, () => {
  assert.deepEqual(expandShortfall({}, 'ore', 10, { ore: 4 }), { ore: 6 });
});

test('raw item fully covered by stock returns empty object', T, () => {
  assert.deepEqual(expandShortfall({}, 'ore', 3, { ore: 5 }), {});
});

test('amount zero returns empty object', T, () => {
  const recipes = { plate: { output: 1, inputs: { ingot: 2 } } };
  assert.deepEqual(expandShortfall(recipes, 'plate', 0, { ingot: 0 }), {});
});

test('stock of a craftable item does not reduce demand', T, () => {
  const recipes = { plate: { output: 1, inputs: { ingot: 2 } } };
  assert.deepEqual(expandShortfall(recipes, 'plate', 3, { plate: 5, ingot: 0 }), { ingot: 6 });
});

test('aggregation and ceilings with stock', T, () => {
  const recipes = {
    circuit: { output: 2, inputs: { wire: 3, plate: 1 } },
    wire: { output: 4, inputs: { copper: 1 } },
    plate: { output: 1, inputs: { copper: 2 } },
  };
  // circuit x4 -> wire 6, plate 2; wire 6 -> 2 batches -> copper 2; plate 2 -> copper 4; total copper 6
  assert.deepEqual(expandShortfall(recipes, 'circuit', 4, { copper: 4 }), { copper: 2 });
});

test('multiple raw shortfalls, zero shortfalls omitted', T, () => {
  const recipes = {
    gear: { output: 4, inputs: { plate: 1, screw: 2 } },
    plate: { output: 1, inputs: { ingot: 2 } },
  };
  // gear x4 -> 1 batch -> plate 1, screw 2; plate 1 -> ingot 2
  assert.deepEqual(expandShortfall(recipes, 'gear', 4, { ingot: 1, screw: 8 }), { ingot: 1 });
});

test('surplus stock never produces negative shortfalls', T, () => {
  const recipes = { gear: { output: 1, inputs: { plate: 1 } } };
  assert.deepEqual(expandShortfall(recipes, 'gear', 2, { plate: 50 }), {});
});

test('cycle reachable from item throws', T, () => {
  const recipes = {
    a: { output: 1, inputs: { b: 1 } },
    b: { output: 1, inputs: { a: 1 } },
  };
  assert.throws(() => expandShortfall(recipes, 'a', 1, {}), /cycle/);
});

test('cycle not reachable from item is ignored', T, () => {
  const recipes = {
    gear: { output: 1, inputs: { plate: 1 } },
    x: { output: 1, inputs: { y: 1 } },
    y: { output: 1, inputs: { x: 1 } },
  };
  assert.deepEqual(expandShortfall(recipes, 'gear', 2, {}), { plate: 2 });
});

test('does not mutate recipes or stock', T, () => {
  const recipes = { gear: { output: 4, inputs: { plate: 1 } }, plate: { output: 1, inputs: { ingot: 2 } } };
  const stock = { ingot: 1 };
  const recipesBefore = JSON.stringify(recipes);
  const stockBefore = JSON.stringify(stock);
  expandShortfall(recipes, 'gear', 4, stock);
  assert.equal(JSON.stringify(recipes), recipesBefore);
  assert.equal(JSON.stringify(stock), stockBefore);
});
