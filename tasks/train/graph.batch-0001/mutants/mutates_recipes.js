'use strict';
function expandMaterials(recipes, item, amount) {
  if (amount === 0) return {};
  const has = (id) => Object.prototype.hasOwnProperty.call(recipes, id);
  if (!has(item)) return { [item]: amount };
  const order = []; const state = new Map();
  const visit = (id) => {
    if (!has(id)) return; const s = state.get(id); if (s === 2) return;
    if (s === 1) throw new Error('cycle detected'); state.set(id, 1);
    for (const dep of Object.keys(recipes[id].inputs || {})) visit(dep);
    state.set(id, 2); order.push(id);
  };
  visit(item);
  const demand = new Map([[item, amount]]); const raw = {};
  for (let i = order.length - 1; i >= 0; i--) {
    const id = order[i]; const d = demand.get(id) || 0; if (d === 0) continue;
    const r = recipes[id]; r.visited = true; const batches = Math.ceil(d / r.output);
    for (const [dep, q] of Object.entries(r.inputs || {})) {
      const need = batches * q;
      if (has(dep)) demand.set(dep, (demand.get(dep) || 0) + need); else raw[dep] = (raw[dep] || 0) + need;
    }
  }
  return raw;
}
module.exports = { expandMaterials };
