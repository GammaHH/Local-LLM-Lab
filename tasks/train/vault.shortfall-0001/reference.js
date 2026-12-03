'use strict';

// Reference solution. Used only to validate the task (must pass all tests).
// Never shown to a student model.

function expandShortfall(recipes, item, amount, stock) {
  if (amount === 0) return {};

  // Reachable subgraph from item, with cycle detection.
  const reachable = new Set();
  const onPath = new Set();
  function visit(node) {
    if (onPath.has(node)) throw new Error('cycle detected');
    if (reachable.has(node)) return;
    reachable.add(node);
    const recipe = Object.prototype.hasOwnProperty.call(recipes, node) ? recipes[node] : null;
    if (!recipe) return;
    onPath.add(node);
    for (const input of Object.keys(recipe.inputs)) visit(input);
    onPath.delete(node);
  }
  visit(item);

  // Topological demand propagation (parents before children).
  const indeg = new Map();
  for (const n of reachable) indeg.set(n, 0);
  for (const n of reachable) {
    if (!Object.prototype.hasOwnProperty.call(recipes, n)) continue;
    for (const input of Object.keys(recipes[n].inputs)) indeg.set(input, indeg.get(input) + 1);
  }

  const demand = new Map();
  for (const n of reachable) demand.set(n, 0);
  demand.set(item, amount);

  const queue = [];
  for (const n of reachable) if (indeg.get(n) === 0) queue.push(n);
  while (queue.length > 0) {
    const n = queue.shift();
    if (Object.prototype.hasOwnProperty.call(recipes, n)) {
      const recipe = recipes[n];
      const batches = Math.ceil(demand.get(n) / recipe.output);
      for (const [input, q] of Object.entries(recipe.inputs)) {
        demand.set(input, demand.get(input) + batches * q);
      }
      for (const input of Object.keys(recipe.inputs)) {
        indeg.set(input, indeg.get(input) - 1);
        if (indeg.get(input) === 0) queue.push(input);
      }
    }
  }

  const result = {};
  for (const n of reachable) {
    if (Object.prototype.hasOwnProperty.call(recipes, n)) continue; // craftable: stock ignored
    const have = (stock && stock[n]) || 0;
    const short = Math.max(0, demand.get(n) - have);
    if (short > 0) result[n] = short;
  }
  return result;
}

module.exports = { expandShortfall };
