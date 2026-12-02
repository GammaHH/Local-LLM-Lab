'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const { expandMaterials } = require('./solution.js');

const T = { timeout: 5000 };

test('raw item requested directly', T, () => {
  assert.deepEqual(expandMaterials({}, 'ore', 3), { ore: 3 });
});

test('amount zero returns empty object', T, () => {
  const recipes = { plate: { output: 1, inputs: { ingot: 2 } } };
  assert.deepEqual(expandMaterials(recipes, 'plate', 0), {});
});

test('single recipe with exact batches', T, () => {
  const recipes = { plate: { output: 1, inputs: { ingot: 2 } } };
  assert.deepEqual(expandMaterials(recipes, 'plate', 3), { ingot: 6 });
});

test('batch ceiling: need 10, output 4 -> 3 batches', T, () => {
  const recipes = { gear: { output: 4, inputs: { plate: 1 } } };
  assert.deepEqual(expandMaterials(recipes, 'gear', 10), { plate: 3 });
});

test('multi-level recipe with ceilings at each level', T, () => {
  const recipes = {
    circuit: { output: 2, inputs: { wire: 3, plate: 1 } },
    wire: { output: 4, inputs: { copper: 1 } },
    plate: { output: 1, inputs: { iron: 2 } },
  };
  assert.deepEqual(expandMaterials(recipes, 'circuit', 5), { copper: 3, iron: 6 });
});

test('shared intermediate demand is summed before batching (diamond)', T, () => {
  const recipes = {
    root: { output: 1, inputs: { a: 1, b: 1 } },
    a: { output: 1, inputs: { p: 1 } },
    b: { output: 1, inputs: { p: 1 } },
    p: { output: 2, inputs: { dust: 1 } },
  };
  assert.deepEqual(expandMaterials(recipes, 'root', 1), { dust: 1 });
});

test('shared demand arriving at different depths is summed', T, () => {
  const recipes = {
    root: { output: 1, inputs: { p: 1, a: 1 } },
    a: { output: 1, inputs: { p: 1 } },
    p: { output: 2, inputs: { dust: 1 } },
  };
  assert.deepEqual(expandMaterials(recipes, 'root', 1), { dust: 1 });
});

test('reachable cycle throws an error mentioning cycle', T, () => {
  const recipes = {
    a: { output: 1, inputs: { b: 1 } },
    b: { output: 1, inputs: { a: 1 } },
  };
  assert.throws(() => expandMaterials(recipes, 'a', 1), /cycle/i);
});

test('unreachable cycle is ignored', T, () => {
  const recipes = {
    x: { output: 1, inputs: { y: 1 } },
    y: { output: 1, inputs: { x: 1 } },
    z: { output: 3, inputs: { sand: 2 } },
  };
  assert.deepEqual(expandMaterials(recipes, 'z', 4), { sand: 4 });
});

test('does not mutate recipes', T, () => {
  const recipes = {
    circuit: { output: 2, inputs: { wire: 3, plate: 1 } },
    wire: { output: 4, inputs: { copper: 1 } },
    plate: { output: 1, inputs: { iron: 2 } },
  };
  const before = JSON.stringify(recipes);
  expandMaterials(recipes, 'circuit', 5);
  assert.equal(JSON.stringify(recipes), before);
});

test('deep chain of 300 levels', T, () => {
  const recipes = {};
  for (let i = 0; i < 300; i++) {
    recipes['n' + i] = { output: 1, inputs: { ['n' + (i + 1)]: 1 } };
  }
  assert.deepEqual(expandMaterials(recipes, 'n0', 2), { n300: 2 });
});
