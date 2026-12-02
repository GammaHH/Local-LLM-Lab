'use strict';
function expandMaterials(recipes, item, amount) {
  if (amount === 0) return {};
  const has = (id) => Object.prototype.hasOwnProperty.call(recipes, id);
  if (!has(item)) return { [item]: amount };
  const order = []; const done = new Set();
  const visit = (id) => {
    if (!has(id) || done.has(id)) return;
    for (const dep of Object.keys(recipes[id].inputs || {})) visit(dep);
    done.add(id); order.push(id);
  };
  visit(item);
  const demand = new Map([[item, amount]]); const raw = {};
  for (let i = order.length - 1; i >= 0; i--) {
    const id = order[i]; const d = demand.get(id) || 0; if (d === 0) continue;
    const r = recipes[id]; const batches = Math.ceil(d / r.output);
    for (const [dep, q] of Object.entries(r.inputs || {})) {
      const need = batches * q;
      if (has(dep)) demand.set(dep, (demand.get(dep) || 0) + need); else raw[dep] = (raw[dep] || 0) + need;
    }
  }
  return raw;
}
module.exports = { expandMaterials };
