'use strict';

function expandMaterials(recipes, item, amount) {
  if (amount === 0) return {};
  const has = (id) => Object.prototype.hasOwnProperty.call(recipes, id);
  if (!has(item)) return { [item]: amount };

  // Depth-first post-order: dependencies are pushed before their consumers.
  const order = [];
  const state = new Map(); // 1 = visiting, 2 = done
  const visit = (id) => {
    if (!has(id)) return;
    const s = state.get(id);
    if (s === 2) return;
    if (s === 1) throw new Error(`cycle detected at ${id}`);
    state.set(id, 1);
    for (const dep of Object.keys(recipes[id].inputs || {})) visit(dep);
    state.set(id, 2);
    order.push(id);
  };
  visit(item);

  // Reverse post-order is a topological order (consumers first),
  // so each item's demand is complete before it is batched.
  const demand = new Map([[item, amount]]);
  const raw = {};
  for (let i = order.length - 1; i >= 0; i--) {
    const id = order[i];
    const d = demand.get(id) || 0;
    if (d === 0) continue;
    const recipe = recipes[id];
    const batches = Math.ceil(d / recipe.output);
    for (const [dep, qty] of Object.entries(recipe.inputs || {})) {
      const need = batches * qty;
      if (has(dep)) demand.set(dep, (demand.get(dep) || 0) + need);
      else raw[dep] = (raw[dep] || 0) + need;
    }
  }
  for (const k of Object.keys(raw)) if (raw[k] === 0) delete raw[k];
  return raw;
}

module.exports = { expandMaterials };
